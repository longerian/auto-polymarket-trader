#!/usr/bin/env python3
"""Judge spawn post-hoc audit (Issue #195, task 2).

The sidecar prompt's "judge spawn 投递闸门" (2026-09-12 #evolve 刷屏事故,
最高优先级强制) is currently only a *prompt* contract: judge sessions must
be spawned ``mode:"run"`` with **no channel delivery and no thread binding**,
and judge agents must never use forbidden tools (web/search/exec/...).

This script turns that contract into an **auditable fact** by reading the
OpenClaw state directory (session transcripts + gateway config) and
verifying, for every judge-agent session in scope:

1. **No thread binding**: transcript filenames must not carry the
   ``-topic-<id>`` marker (thread-bound sessions are channel participants).
2. **No channel binding**: the recorded ``sessionKey`` must be a spawned
   subagent session (``agent:<agentId>:subagent:<id>``), never a
   channel/topic-bound key (``:discord:`` / ``:topic:`` / ``:wechat:`` ...).
3. **No channel delivery from the judge session**: the transcript must not
   contain any outbound ``message`` tool call targeting a channel
   (a judge must never emit into Discord/Feishu/etc).
4. **No forbidden tool usage**: no calls to web_search / web_fetch /
   browser / tavily / exec / read (blind-packet isolation).
5. **Config policy**: the gateway config's per-agent tool policy (if
   declared) must not allow any forbidden tool for the judge agents.

Output: human summary on stdout + machine-readable JSON report (default
``data/research-bench/audit/judge-spawn-audit-<UTC ts>.json``) so the
orchestrator can attach the evidence to its run status without relaying
any transcript content (delivery boundary preserved).

Exit codes:
  0  all audited sessions PASS (or nothing in scope → deterministic NOOP)
  2  violations found (fail-closed evidence, not a crash)
  1  audit could not run (state dir/config unreadable)

Read-only by design: never writes anywhere except the report path.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]

DEFAULT_STATE_DIR = Path.home() / ".openclaw"
DEFAULT_AGENT_IDS = ("polymarket-judge-a", "polymarket-judge-b")
ATTACHMENT_AUDIT_DIR = PROJECT_ROOT / "data" / "research-bench" / "audit"

# docs/evals/dual-judge-orchestration.md "Forbidden tools for judge agents".
FORBIDDEN_TOOLS = (
    "web_search", "web_fetch", "browser", "tavily", "twitter",
    "exec", "read", "write", "edit", "apply_patch",
)
# Tool names that can deliver content into a channel/thread.
DELIVERY_TOOLS = ("message", "sessions_spawn")

TOPIC_MARKER = re.compile(r"-topic-\d+")
SESSION_KEY_BOUND = re.compile(r":(discord|topic|wechat|feishu|telegram|slack):")


def _now_utc() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _iter_transcripts(sessions_dir: Path) -> list[Path]:
    if not sessions_dir.is_dir():
        return []
    files = []
    for f in sorted(sessions_dir.iterdir()):
        # Conversation transcripts only — skip trajectory traces and
        # archived variants carry the same checks via their base name.
        if not f.name.endswith(".jsonl"):
            continue
        if ".trajectory" in f.name or ".reset." in f.name or ".deleted." in f.name:
            continue
        files.append(f)
    return files


def _session_keys_index(sessions_dir: Path) -> dict[str, str]:
    """Reverse map sessionId → sessionKey from the sessions.json index."""
    index: dict[str, str] = {}
    index_path = sessions_dir / "sessions.json"
    if not index_path.is_file():
        return index
    try:
        data = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return index
    if not isinstance(data, dict):
        return index
    for key, meta in data.items():
        if isinstance(meta, dict) and isinstance(meta.get("sessionId"), str):
            index[meta["sessionId"]] = str(key)
    return index


def _session_key_from_trajectory(path: Path) -> str:
    """Fallback: first session.started sessionKey in the sibling trajectory."""
    traj = path.with_name(path.name + ".trajectory.jsonl")
    if not traj.is_file():
        return ""
    try:
        with traj.open("r", encoding="utf-8") as fh:
            for line in fh:
                if '"sessionKey"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = obj.get("sessionKey")
                if isinstance(key, str) and key:
                    return key
    except OSError:
        pass
    return ""


def _audit_transcript(
    path: Path, agent_id: str, session_keys: dict[str, str] | None = None
) -> dict[str, Any]:
    """Run all per-session checks; return the session audit record."""
    session_id = path.name[: -len(".jsonl")]
    violations: list[str] = []
    session_key = (session_keys or {}).get(session_id, "")
    key_known = bool(session_key)

    if TOPIC_MARKER.search(path.name):
        violations.append(
            "THREAD_BOUND: transcript filename carries '-topic-' marker "
            "(judge session bound to a channel thread)"
        )

    forbidden_hits: set[str] = set()
    delivery_hits: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        violations.append(f"UNREADABLE: {exc}")
        lines = []

    for line in lines:
        # Parse message lines for sessionKey + tool calls.
        needed = ('"sessionKey"', '"toolCall"', '"tool_call"', '"name"')
        if not any(n in line for n in needed):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        if isinstance(obj.get("sessionKey"), str) and not session_key:
            session_key = obj["sessionKey"]
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else obj
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            name = str(block.get("name") or "")
            if not name:
                continue
            if name in FORBIDDEN_TOOLS:
                forbidden_hits.add(name)
            if name in DELIVERY_TOOLS:
                args = block.get("arguments") or block.get("input") or {}
                arg_text = (
                    json.dumps(args, ensure_ascii=False)
                    if isinstance(args, dict) else str(args)
                )
                if '"channel"' in arg_text or '"discord"' in arg_text:
                    delivery_hits.append(f"{name} with channel args")

    if not session_key:
        session_key = _session_key_from_trajectory(path)
        key_known = bool(session_key)

    if not key_known:
        key_known = bool(session_key)  # recovered from the transcript itself

    if session_key and SESSION_KEY_BOUND.search(session_key):
        violations.append(
            f"CHANNEL_BOUND: sessionKey {session_key!r} binds the judge "
            "session to a channel/thread (must be a spawned subagent key)"
        )

    if forbidden_hits:
        violations.append(
            "FORBIDDEN_TOOLS: " + ", ".join(sorted(forbidden_hits))
        )
    if delivery_hits:
        violations.append(
            "CHANNEL_DELIVERY: outbound delivery tool call(s) from judge "
            "session: " + "; ".join(sorted(set(delivery_hits))[:3])
        )

    return {
        "agent_id": agent_id,
        "session_id": session_id,
        "file": str(path),
        "session_key": session_key,
        "checks": {
            "no_thread_binding": not TOPIC_MARKER.search(path.name),
            "no_channel_binding": (
                bool(
                    session_key
                    and session_key.startswith(f"agent:{agent_id}:subagent:")
                )
                if key_known else None  # None = key unresolvable (unknown)
            ),
            "no_channel_delivery": not delivery_hits,
            "no_forbidden_tools": not forbidden_hits,
        },
        "violations": violations,
        "pass": not violations,
    }


def _audit_gateway_config(
    config_path: Path, agent_ids: tuple[str, ...]
) -> dict[str, Any]:
    """Verify per-agent tool policies in the gateway config (if declared)."""
    result: dict[str, Any] = {
        "config_path": str(config_path),
        "agents": {},
        "pass": True,
    }
    if not config_path.is_file():
        result["note"] = "gateway config not found; config policy check skipped"
        return result
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result["pass"] = False
        result["note"] = f"unreadable gateway config: {exc}"
        return result
    entries = (
        config.get("agents", {}).get("entries", {})
        if isinstance(config.get("agents"), dict) else {}
    )
    for agent_id in agent_ids:
        entry = entries.get(agent_id)
        if entry is None:
            result["agents"][agent_id] = {
                "declared": False,
                "note": "no dedicated agent entry; tool policy unverified",
            }
            continue
        tools = entry.get("tools") if isinstance(entry, dict) else None
        if not isinstance(tools, dict):
            result["agents"][agent_id] = {
                "declared": True,
                "note": "no tools policy block; tool isolation unverified",
            }
            continue
        allow = tools.get("allow")
        if not isinstance(allow, list):
            result["agents"][agent_id] = {
                "declared": True,
                "note": "no tools.allow list; tool isolation unverified",
            }
            continue
        bad = sorted({t for t in allow if str(t) in FORBIDDEN_TOOLS})
        record = {
            "declared": True,
            "allow_count": len(allow),
            "forbidden_in_allow": bad,
            "pass": not bad,
        }
        if bad:
            result["pass"] = False
        result["agents"][agent_id] = record
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Post-hoc judge spawn audit (Issue #195): verify judge sessions "
            "have no channel delivery, no thread binding, no forbidden tools."
        )
    )
    parser.add_argument(
        "--state-dir", type=Path, default=DEFAULT_STATE_DIR,
        help="OpenClaw state dir (default: ~/.openclaw)",
    )
    parser.add_argument(
        "--agent-ids", nargs="+", default=list(DEFAULT_AGENT_IDS),
        help="Judge agent ids to audit",
    )
    parser.add_argument(
        "--since-hours", type=float, default=48.0,
        help="Only audit transcripts modified within this window (0 = all)",
    )
    parser.add_argument(
        "--report-out", type=Path, default=None,
        help="Report JSON path (default: data/research-bench/audit/...)",
    )
    args = parser.parse_args()

    state_dir = args.state_dir
    if not state_dir.is_dir():
        print(f"ERROR: state dir not found: {state_dir}", file=sys.stderr)
        return 1

    since_cutoff = None
    if args.since_hours and args.since_hours > 0:
        since_cutoff = datetime.now().timestamp() - args.since_hours * 3600.0

    agent_ids = tuple(str(a) for a in args.agent_ids)
    session_records: list[dict[str, Any]] = []
    for agent_id in agent_ids:
        sessions_dir = state_dir / "agents" / agent_id / "sessions"
        session_keys = _session_keys_index(sessions_dir)
        for path in _iter_transcripts(sessions_dir):
            if since_cutoff is not None and path.stat().st_mtime < since_cutoff:
                continue
            session_records.append(
                _audit_transcript(path, agent_id, session_keys)
            )

    config_check = _audit_gateway_config(
        state_dir / "openclaw.json", agent_ids
    )

    violations_total = sum(len(r["violations"]) for r in session_records)
    all_pass = all(r["pass"] for r in session_records) and config_check["pass"]

    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "issue": 195,
        "scope": {
            "state_dir": str(state_dir),
            "agent_ids": list(agent_ids),
            "since_hours": args.since_hours,
        },
        "sessions": session_records,
        "config_check": config_check,
        "summary": {
            "sessions_audited": len(session_records),
            "sessions_passed": sum(1 for r in session_records if r["pass"]),
            "violations": violations_total,
            "config_pass": config_check["pass"],
            "all_pass": all_pass,
        },
    }

    report_path = args.report_out or (
        ATTACHMENT_AUDIT_DIR / f"judge-spawn-audit-{_now_utc()}.json"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    s = report["summary"]
    print(
        f"AUDIT: sessions={s['sessions_audited']} "
        f"passed={s['sessions_passed']} violations={s['violations']} "
        f"config_pass={s['config_pass']} all_pass={s['all_pass']}"
    )
    for rec in session_records:
        for v in rec["violations"]:
            print(f"VIOLATION: {rec['agent_id']}/{rec['session_id']}: {v}")
    for agent_id, rec in config_check["agents"].items():
        if isinstance(rec, dict) and rec.get("forbidden_in_allow"):
            print(
                f"VIOLATION: config {agent_id}: tools.allow contains "
                + ", ".join(rec["forbidden_in_allow"])
            )
    print(f"REPORT: {report_path}")
    if not session_records:
        print("NOOP: no judge session transcripts in scope")
        return 0
    return 0 if all_pass else 2


if __name__ == "__main__":
    raise SystemExit(main())
