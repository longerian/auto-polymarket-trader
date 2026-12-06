#!/usr/bin/env python3
"""Post-run judge spawn audit (Issue #195 item 2).

Turns the sidecar prompt's "最高优先级强制" delivery-gate prose into an
auditable fact: for every collected judge output, read the OpenClaw session
trajectory for the judge sub-agent session and verify — deterministically,
from logs — that:

1. the session exists and ran to completion (started + ended events);
2. the judge session performed **no channel delivery** (every event's
   ``messagingToolSentTargets`` / ``messagingToolSentMediaUrls`` are empty);
3. the session is an isolated sub-agent session (session_key prefix
   ``agent:<agent_id>:subagent:`` — no channel/thread binding, mode=run).

Failures are reported per case/judge as a JSON verdict on stdout; exit code
0 = all audited clean, 1 = at least one violation (audit verdict, not a
crash).  Missing sessions are FAIL, not SKIP — unauditable == unverified.

Usage::

    python scripts/audit_judge_spawns.py \
        --inputs data/research-bench/judge-outputs-collected.json

    # non-default OpenClaw root:
    python scripts/audit_judge_spawns.py --inputs ... \
        --agents-root ~/.openclaw/agents

Inputs shape: same collected-outputs list consumed by finalize_dual_judge
(case_id / judge_id / output / provenance{session_key, run_id, model}).
"""
from __future__ import annotations

import argparse
import json as _json
import os
import shutil
import sqlite3
import tempfile
import json
import re
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_AGENTS_ROOT = Path.home() / ".openclaw" / "agents"

# session_key shape: agent:<agent-id>:subagent:<session-id>
_SESSION_KEY_RE = re.compile(r"^agent:(?P<agent>[^:]+):subagent:[0-9a-fA-F-]+$")
_TRAJECTORY_SUFFIX = ".trajectory.jsonl"

# Issue #218 (2026-09-13 #evolve leak): OpenClaw sessions_spawn's
# attachments parameter materializes files under
# ``.openclaw/attachments/<uuid>/...`` and injects a PATH reference into the
# spawned session — the content is NOT inlined.  Judge agents (tools policy
# forbids read/exec) cannot read such a file, so a task message that carries
# an attachments path WITHOUT the inline packet body (anchor: the
# ``**Packet Digest:**`` header line every formatted packet carries) is a
# guaranteed judge-starvation incident.
_ATTACHMENT_PATH_RE = re.compile(r"\.openclaw/attachments/[^\s\"'\]\)]*")
_PACKET_DIGEST_ANCHOR_RE = re.compile(
    r"\*\*Packet Digest:\*\*\s*sha256:[0-9a-f]{64}"
)
ATTACHMENT_DELIVERY_VIOLATION = (
    "BLIND_PACKET_ATTACHMENT_PATH_DELIVERY: judge task/output references a "
    ".openclaw/attachments/ path instead of inlining the blind packet body "
    "(no '**Packet Digest:** sha256:<64-hex>' anchor in the same message).  Issue #218: the "
    "sessions_spawn attachments parameter degrades to a disk path reference; "
    "no-tool judges cannot read it.  Blind packets must travel inline in the "
    "task message (spawn_task_text verbatim)."
)

# Event payload fields that may carry the task message / visible output text.
_MESSAGE_TEXT_FIELDS = ("text", "content", "message", "body", "task", "prompt")


def _extract_event_texts(event: dict[str, Any]) -> list[str]:
    """Best-effort extraction of human/LLM visible text from one event.

    Trajectory schemas vary across OpenClaw versions; rather than pin one,
    collect any string-bearing field on the event itself and in its
    ``data`` (including nested ``message``/``user_message`` dicts).
    """
    texts: list[str] = []
    containers: list[Any] = [event, event.get("data") or {}]
    for key in ("message", "user_message"):
        nested = (event.get("data") or {}).get(key)
        if isinstance(nested, dict):
            containers.append(nested)
    for container in containers:
        if not isinstance(container, dict):
            continue
        for field in _MESSAGE_TEXT_FIELDS:
            value = container.get(field)
            if isinstance(value, str) and value:
                texts.append(value)
    return texts


def _check_inline_delivery(texts: list[str], violations: list[str]) -> None:
    """Fail when a message carries an attachments path but no packet body."""
    seen = False
    for text in texts:
        if _ATTACHMENT_PATH_RE.search(text) and not _PACKET_DIGEST_ANCHOR_RE.search(text):
            seen = True
    if seen:
        violations.append(ATTACHMENT_DELIVERY_VIOLATION)


def _find_trajectory(agents_root: Path, session_key: str) -> Path | None:
    """Resolve the trajectory file for a session key by content scan.

    OpenClaw names trajectory files by traceId, NOT by the sub-agent id in
    the session_key (verified against real data: 0/153 filename matches),
    so filename-based resolution is useless.  Instead, scan the agent's
    sessions directory for the trajectory whose events carry this exact
    ``sessionKey``.  First match wins; returns ``None`` when not found.
    """
    match = _SESSION_KEY_RE.match(session_key)
    if not match:
        return None
    sessions_dir = agents_root / match.group("agent") / "sessions"
    if not sessions_dir.is_dir():
        return None
    # Tolerate both compact ("sessionKey":"k" — real OpenClaw logs) and
    # default ("sessionKey": "k" — json.dumps defaults) JSON separators.
    needle = session_key
    for candidate in sorted(sessions_dir.glob("*" + _TRAJECTORY_SUFFIX)):
        try:
            text = candidate.read_text(encoding="utf-8")
        except OSError:
            continue
        if f'"sessionKey":"{needle}"' in text or f'"sessionKey": "{needle}"' in text:
            return candidate
    return None


def _find_trajectory_sqlite(agents_root, session_key):
    """2026-12-06: OpenClaw >= 2026.11.12 stores subagent trajectories in the
    agent database (agent/openclaw-agent.sqlite), not the sessions dir. The
    file-system scan misses them. This fallback reads a private copy of the
    agent DB and returns raw trajectory event dicts, or None."""
    m = re.match(r"agent:([^:]+):subagent:", session_key)
    if not m:
        return None
    db = agents_root / m.group(1) / "agent" / "openclaw-agent.sqlite"
    if not db.is_file():
        return None
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        shutil.copyfile(db, tmp)
        for suffix in ("-wal", "-shm"):
            side = Path(str(db) + suffix)
            if side.is_file():
                shutil.copyfile(side, tmp + suffix)
        con = sqlite3.connect("file:" + tmp + "?mode=ro", uri=True)
        row = con.execute(
            "select current_session_id from session_nodes where session_key = ?",
            (session_key,),
        ).fetchone()
        if not row:
            con.close()
            return None
        session_id = row[0]
        # 2026-12-06: middle events are brotli-compressed (event_codec=br,
        # event_json NULL); audit-relevant started/ended rows are uncompressed.
        events = []
        for r in con.execute(
                "select seq, event_json from trajectory_runtime_events"
                " where session_id = ? and event_json is not null"
                " order by seq",
                (session_id,),
        ):
            try:
                events.append(_json.loads(r[1]))
            except Exception:
                continue
        con.close()
        return events or None
    except Exception:
        return None
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def audit_session(
    agents_root: Path,
    session_key: str,
    run_id: str | None,
) -> dict[str, Any]:
    """Audit one judge sub-agent session from its trajectory log."""
    key_match = _SESSION_KEY_RE.match(session_key)
    if key_match is None:
        return {
            "session_key": session_key,
            "ok": False,
            "violations": [
                "SESSION_KEY_NOT_ISOLATED_SUBAGENT: session_key does not "
                "match agent:<id>:subagent:<uuid> (channel/thread binding?)"
            ],
        }
    trajectory = _find_trajectory(agents_root, session_key)
    events = None
    if trajectory is None:
        # 2026-12-06 fallback: OpenClaw >= 2026.11.12 stores subagent
        # trajectories in the agent sqlite DB; scan there before failing.
        events = _find_trajectory_sqlite(agents_root, session_key)
    if trajectory is None and events is None:
        return {
            "session_key": session_key,
            "ok": False,
            "violations": ["SESSION_LOG_MISSING: no trajectory event-file carries "
                            "this sessionKey under the agent's sessions dir"],
        }

    violations: list[str] = []
    started = False
    ended = False
    message_texts: list[str] = []
    if events is not None:
        event_iter = [json.dumps(e) for e in events]
    else:
        with trajectory.open(encoding="utf-8") as fh:
            event_iter = list(fh)
    for line in event_iter:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            violations.append("SESSION_LOG_UNPARSEABLE_LINE: trajectory has corrupt lines")
            continue
        etype = str(event.get("type", ""))
        if etype == "session.started":
            started = True
        if etype == "session.ended":
            ended = True
            status = str((event.get("data") or {}).get("status", ""))
            if status and status not in ("success", "completed"):
                violations.append(
                    f"SESSION_ENDED_ABNORMAL: status={status!r}"
                )
        data = event.get("data") or {}
        message_texts.extend(_extract_event_texts(event))
        targets = list(data.get("messagingToolSentTargets") or [])
        media = list(data.get("messagingToolSentMediaUrls") or [])
        if targets or media:
            violations.append(
                "CHANNEL_DELIVERY_DETECTED: judge session sent a message "
                f"to targets={targets} media={media}"
            )

    if not started:
        violations.append("SESSION_START_EVENT_MISSING")
    if not ended:
        violations.append("SESSION_END_EVENT_MISSING")

    # Issue #218 attachment-path delivery check: applies to the first task
    # message AND any visible output the judge produced.
    _check_inline_delivery(message_texts, violations)

    return {
        "session_key": session_key,
        "run_id": run_id,
        "ok": not violations,
        "violations": violations,
    }


def audit_collected_inputs(
    agents_root: Path, judge_inputs: list[dict[str, Any]]
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for item in judge_inputs:
        if not isinstance(item, dict):
            continue
        case_id = str(item.get("case_id", ""))
        judge_id = str(item.get("judge_id", ""))
        provenance = item.get("provenance") or {}
        session_key = str(provenance.get("session_key", ""))
        run_id = provenance.get("run_id")
        if not session_key:
            entries.append({
                "case_id": case_id,
                "judge_id": judge_id,
                "ok": False,
                "violations": ["PROVENANCE_SESSION_KEY_MISSING"],
            })
            continue
        verdict = audit_session(agents_root, session_key, str(run_id) if run_id else None)
        verdict.update({"case_id": case_id, "judge_id": judge_id})
        entries.append(verdict)
    return {
        "audited": len(entries),
        "clean": sum(1 for e in entries if e.get("ok")),
        "violations_total": sum(len(e.get("violations", [])) for e in entries),
        "entries": entries,
        "ok": all(e.get("ok") for e in entries),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True,
                        help="collected judge outputs JSON (finalize inputs shape)")
    parser.add_argument("--agents-root", type=Path, default=DEFAULT_AGENTS_ROOT,
                        help="OpenClaw agents root (default ~/.openclaw/agents)")
    parser.add_argument("--out", type=Path, default=None,
                        help="optional path to write the verdict JSON")
    args = parser.parse_args(argv)

    judge_inputs = json.loads(args.inputs.read_text(encoding="utf-8"))
    if not isinstance(judge_inputs, list):
        print("ERROR: inputs must be a JSON list", file=sys.stderr)
        return 2

    report = audit_collected_inputs(args.agents_root, judge_inputs)
    rendered = json.dumps(report, ensure_ascii=False, indent=2)
    print(rendered)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(rendered + "\n", encoding="utf-8")

    print(
        f"AUDIT: {report['clean']}/{report['audited']} judge sessions clean "
        f"({report['violations_total']} violations)",
        file=sys.stderr,
    )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
