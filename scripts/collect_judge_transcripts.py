#!/usr/bin/env python3
"""Deterministic Dual-Judge transcript collector (Issue #226 plan B, run 2).

Reads polymarket-judge-{a,b} subagent session transcripts from the OpenClaw
sessions tree, extracts each judge's final JSON output, binds orchestrator-
attested provenance (session_key / run_id / model — never model self-report),
and writes judge-outputs-collected.json in finalize_dual_judge's --inputs
schema. No validation / no adjudication — that stays in finalize_dual_judge.py.

Rationale: cron isolated runs cannot wake on sessions_yield completion events
(2026-09-15 21:30 incident). Plan B splits the pipeline: run 1 (21:30) does
prepare+spawn only; run 2 (22:15) collects outputs from the transcripts the
judges already wrote to disk, then finalizes. This script is the deterministic
collection adapter for run 2 — the LLM orchestrator must call this CLI instead
of hand-parsing transcripts (D4 defensive orchestration ban).

Exit codes: 0 = collection done (possibly partial; per-case gaps stay
retryable and are reported on stdout). Missing judges are NOT an error here —
finalize treats them as retryable case errors.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CASE_ID_RE = re.compile(r"\*\*Case ID:\*\*\s*(\S+)")
FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```")
UUID_STEM_RE = re.compile(r"^[0-9a-fA-F-]{8,}$")
SESSION_KEY_IN_TRAJECTORY_RE = re.compile(r'"sessionKey": ?"([^"]+)"')


def _iter_sqlite_events(sqlite_path: Path):
    """Yield decoded transcript event dicts for every session in an agent
    sqlite (issue #610: OpenClaw 2026-11-28 migration moved transcripts from
    sessions/*.jsonl into <agent>/agent/openclaw-agent.sqlite).

    Events are stored in transcript_events(session_id, seq, event_json,
    event_zstd). Small events are plain JSON in event_json; large events
    (user task, assistant replies) are zstd-compressed in event_zstd.
    Returns (session_id, session_key, transcript_updated_at_ms, events)
    tuples: session_key from session_nodes, freshness from session_windows.
    """
    import sqlite3

    zstd_issues = []
    try:
        import zstandard as _zstd
        _dctx = _zstd.ZstdDecompressor()
    except ImportError:  # pragma: no cover - venv ships zstandard
        _dctx = None
        zstd_issues.append(f"ZSTD-UNAVAILABLE: {sqlite_path}")

    db = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    try:
        nodes = db.execute(
            "SELECT session_key, current_session_id, status FROM session_nodes"
        ).fetchall()
        for session_key, sid, _status in nodes:
            if not sid or not session_key:
                continue
            row = db.execute(
                "SELECT transcript_updated_at FROM session_windows WHERE session_id = ?",
                (sid,),
            ).fetchone()
            updated_ms = row[0] if row and row[0] else None
            ev_rows = db.execute(
                "SELECT event_json, event_zstd FROM transcript_events"
                " WHERE session_id = ? ORDER BY seq",
                (sid,),
            ).fetchall()
            events = []
            for ej, ez in ev_rows:
                if ej:
                    try:
                        events.append(json.loads(ej))
                    except json.JSONDecodeError:
                        continue
                elif ez:
                    if _dctx is None:
                        continue  # ZSTD-UNAVAILABLE already recorded
                    try:
                        events.append(json.loads(_dctx.decompress(ez).decode("utf-8")))
                    except Exception:
                        zstd_issues.append(
                            f"ZSTD-DECODE-FAIL: {sqlite_path} session {sid}"
                        )
                        continue
            yield session_key, sid, updated_ms, events, zstd_issues
    finally:
        db.close()


def _trajectory_session_key(session_file: Path, agent: str | None = None) -> str | None:
    """Extract the REAL sessionKey from the sibling trajectory file.

    OpenClaw names trajectory files by trace/session id (same stem as the
    session .jsonl), but the sessionKey INSIDE the trajectory is a different
    uuid (verified against real data: filename stem 848c410b... carries
    sessionKey agent:polymarket-judge-a:subagent:c6f8bb50-...). The stem is
    therefore NOT a valid sessionKey; audit_judge_spawns resolves
    trajectories by scanning for this exact content string.
    """
    traj = session_file.parent / f"{session_file.stem}.trajectory.jsonl"
    if not traj.is_file():
        return None
    try:
        text = traj.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = SESSION_KEY_IN_TRAJECTORY_RE.search(text)
    if m is None:
        return None
    # When `agent` is given, only accept the key recorded for THAT judge
    # agent (issue #256: a -topic- session must not adopt another judge's
    # sessionKey — the rescue logic validated the real recorded key).
    key = m.group(1)
    # Explicit shape validation (review P3-1): expected
    # 'agent:<name>:subagent:<uuid>' — exactly 4 colon-separated parts.
    parts = key.split(":")
    well_formed = len(parts) == 4 and parts[0] == "agent" and parts[2] == "subagent"
    if not well_formed and agent is not None:
        raise ValueError(
            f"malformed sessionKey {key!r} in {traj.name}: "
            "expected 'agent:<name>:subagent:<uuid>' (4 colon-separated parts)"
        )
    if not well_formed:
        return None
    if agent is not None and parts[1] != agent:
        # issue #256: a session must not adopt another judge's
        # sessionKey — the rescue logic validated the real recorded key.
        return None
    return key


def _extract_json(text: str):
    """Fenced block first; otherwise scan balanced {...} candidates in order."""
    candidates = []
    fenced = FENCED_JSON_RE.search(text)
    if fenced:
        candidates.append(fenced.group(1))
    candidates.append(text)
    for cand in candidates:
        for obj in _balanced_objects(cand):
            try:
                return json.loads(obj)
            except json.JSONDecodeError:
                continue
    return None


def _balanced_objects(text: str):
    """Yield brace-balanced top-level {...} substrings, in order."""
    start = None
    depth = 0
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if start is None:
            if ch == "{":
                start, depth = i, 1
            continue
        if esc:
            esc = False
            continue
        if ch == "\\" and in_str:
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                yield text[start : i + 1]
                start, depth = None, 0


def _parse_session(path: Path):
    """Return (case_id, final_assistant_text, model) or None."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return _parse_lines(lines)


def _parse_lines(lines):
    """Parse transcript lines (jsonl text or decoded sqlite events)."""
    case_id = None
    final_text = None
    model = None
    for line in lines:
        if isinstance(line, dict):
            rec = line
        else:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
        rtype = rec.get("type")
        if rtype == "custom":
            data = rec.get("data") or {}
            if rec.get("customType") == "model-snapshot" and data.get("modelId"):
                model = data["modelId"]
            continue
        if rtype != "message":
            continue
        msg = rec.get("message") or {}
        content = msg.get("content")
        role = msg.get("role")
        if role == "user" and isinstance(content, str):
            m = CASE_ID_RE.search(content)
            if m and "**Packet Digest:**" in content:
                case_id = m.group(1)
        elif role == "assistant" and isinstance(content, list):
            texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
            joined = "\n".join(t for t in texts if t)
            if joined.strip():
                final_text = joined
    if not case_id or not final_text:
        return None
    return case_id, final_text, model


def collect(plan_path: Path, sessions_root: Path, since: datetime, include_topic: bool = False):
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    expected = {}
    for case in plan.get("cases", []):
        for jid in case.get("judge_ids", plan.get("judge_ids", ["judge-a", "judge-b"])):
            expected[(case["case_id"], jid)] = False
    collected = []
    problems = []
    seen = {}
    for judge_id, agent_dir in (
        ("judge-a", sessions_root / "polymarket-judge-a"),
        ("judge-b", sessions_root / "polymarket-judge-b"),
    ):
        # issue #610: OpenClaw >= 2026-11-28 stores transcripts in the agent
        # sqlite; scan it as a first-class source BEFORE the legacy jsonl
        # tree (fresh events live there). jsonl files (manual exports or
        # legacy installs) are still honored as a fallback source.
        sqlite_path = agent_dir / "agent" / "openclaw-agent.sqlite"
        if sqlite_path.is_file():
            try:
                for (
                    session_key,
                    _sid,
                    updated_ms,
                    events,
                    zstd_issues,
                ) in _iter_sqlite_events(sqlite_path):
                    for issue in zstd_issues:
                        problems.append(issue)
                    if not events:
                        continue
                    # P2-1 (review): same shape validation as the jsonl
                    # trajectory path (issue #256 trust boundary) — only
                    # 'agent:<name>:subagent:<uuid>' keys bound to THIS
                    # judge agent are accepted.
                    sk_parts = session_key.split(":")
                    if (
                        len(sk_parts) != 4
                        or sk_parts[0] != "agent"
                        or sk_parts[2] != "subagent"
                        or sk_parts[1] != f"polymarket-{judge_id}"
                    ):
                        problems.append(
                            f"BAD-SESSION-KEY: {session_key} ({judge_id} scan)"
                        )
                        continue
                    # P3-2 (review): no window row means no freshness
                    # evidence; skip loudly instead of trusting stale data.
                    if updated_ms is None:
                        problems.append(f"NO-FRESHNESS: {session_key}")
                        continue
                    if updated_ms is not None:
                        mtime = datetime.fromtimestamp(
                            updated_ms / 1000.0, tz=timezone.utc
                        )
                        if mtime < since:
                            continue
                    parsed = _parse_lines(events)
                    if parsed is None:
                        continue
                    case_id, text, model = parsed
                    key = (case_id, judge_id)
                    if key not in expected:
                        continue
                    prev = seen.get(key)
                    if prev is not None and prev[0] >= (updated_ms or 0) / 1000.0:
                        continue
                    # provenance string uses the real sessionKey uuid stem
                    seen[key] = (
                        (updated_ms or 0) / 1000.0,
                        None,
                        text,
                        model,
                        session_key,
                    )
            except Exception as exc:  # sqlite unreadable: log, fall through
                problems.append(f"SQLITE-ERROR: {sqlite_path}: {exc}")
        sdir = agent_dir / "sessions"
        if not sdir.is_dir():
            if not sqlite_path.is_file():
                problems.append(f"MISSING-DIR: {sdir}")
            continue
        for sf in sorted(sdir.glob("*.jsonl")):
            if sf.name.endswith(".trajectory.jsonl"):
                continue
            is_topic = "-topic-" in sf.name
            if is_topic and not include_topic:
                # thread-spawned judge sessions (-topic- suffix) stay
                # excluded by default; --include-topic is the explicit
                # opt-in escape hatch (issue #256)
                continue
            if not is_topic and not UUID_STEM_RE.match(sf.stem):
                # audit_judge_spawns requires uuid-shaped session ids; skip
                # foreign files early with a visible problem line (review2 P3-1)
                problems.append(f"NON-UUID-STEM: {sf.name}")
                continue
            mtime = datetime.fromtimestamp(sf.stat().st_mtime, tz=timezone.utc)
            if mtime < since:
                continue
            parsed = _parse_session(sf)
            if parsed is None:
                continue
            case_id, text, model = parsed
            key = (case_id, judge_id)
            if key not in expected:
                continue
            mtime_ts = mtime.timestamp()
            prev = seen.get(key)
            # latest mtime wins; on exact ties keep the first in sorted order
            # (deterministic tie-break)
            if prev is not None and prev[0] >= mtime_ts:
                continue
            seen[key] = (mtime_ts, sf, text, model, None)
    for (case_id, judge_id), (mtime_ts, sf, text, model, known_session_key) in sorted(seen.items()):
        # P1-1 (review): sf is None for sqlite-sourced entries; never touch
        # sf.name before the source is known to be a jsonl file.
        if sf is not None:
            source_desc = sf.name
        else:
            source_desc = f"sqlite:{known_session_key or 'unknown'}"
        parsed_json = _extract_json(text)
        if parsed_json is None:
            problems.append(f"NO-JSON: {case_id}/{judge_id} ({source_desc})")
            continue
        if not model:
            problems.append(f"NO-MODEL: {case_id}/{judge_id} ({source_desc})")
            continue
        # agent identity: sqlite source records the real sessionKey
        # directly (issue #610); legacy jsonl resolves it from the sibling
        # trajectory pointer file.
        session_key = known_session_key
        if session_key:
            source_name = "transcript-collect:sqlite"
        else:
            session_key = _trajectory_session_key(sf, f"polymarket-{judge_id}")
            source_name = f"transcript-collect:{sf.name}"
        if not session_key:
            problems.append(
                f"NO-TRAJECTORY-KEY: {case_id}/{judge_id} ({sf.name})"
            )
            continue
        # real subagent uuid from the trajectory-recorded sessionKey
        subagent_uuid = session_key.rsplit(":", 1)[-1]
        collected.append(
            {
                "case_id": case_id,
                "judge_id": judge_id,
                "output": parsed_json,
                "provenance": {
                    "session_key": session_key,
                    "run_id": subagent_uuid,
                    "model": model,
                    "source": source_name,
                },
            }
        )
        expected[(case_id, judge_id)] = True
    missing = [f"{c}/{j}" for (c, j), ok in sorted(expected.items()) if not ok]
    return collected, missing, problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--plan", required=True, type=Path, help="judge-plan.json from run 1 prepare")
    ap.add_argument("--output", type=Path, default=Path("data/research-bench/judge-outputs-collected.json"))
    ap.add_argument("--sessions-root", type=Path, default=Path.home() / ".openclaw" / "agents")
    ap.add_argument(
        "--since",
        type=str,
        default=None,
        help="ISO datetime; transcripts older than this are ignored. Default: spawn-receipt written_at -60s (plan_sha256-bound); falls back to the plan file's own mtime.",
    )
    ap.add_argument(
        "--include-topic",
        action="store_true",
        help=(
            "Escape hatch (issue #256): also collect thread-spawned judge "
            "sessions whose filenames carry a -topic- suffix. Default: "
            "excluded. Plan-case restriction and real trajectory sessionKey "
            "validation still apply — no broadening of the trust boundary."
        ),
    )
    args = ap.parse_args(argv)

    plan_path: Path = args.plan
    if not plan_path.is_file():
        print(f"PLAN-MISSING: {plan_path}", file=sys.stderr)
        return 2
    if args.since:
        since = datetime.fromisoformat(args.since)
        if since.tzinfo is None:
            since = since.replace(tzinfo=timezone.utc)
    else:
        # Issue #615: Run 1's closing steps may rewrite the plan in place
        # (same content, later mtime), which would put the window start
        # AFTER the judges finished. The spawn-receipt (#602) records the
        # authoritative "spawn done" moment (written_at) bound to the plan
        # by plan_sha256; when a matching receipt exists, prefer its
        # written_at minus a 60s tolerance. Fall back to the plan mtime
        # only when the receipt is missing (Run 2 C1 already alerts on
        # that shape) or its hash does not match the current plan.
        since = None
        receipt_path = plan_path.parent / "judge-spawn-receipt.json"
        if receipt_path.is_file():
            try:
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                import hashlib

                plan_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
                if receipt.get("plan_sha256") == plan_sha:
                    since = datetime.fromisoformat(receipt["written_at"])
                    if since.tzinfo is None:
                        since = since.replace(tzinfo=timezone.utc)
                    since -= timedelta(seconds=60)
                    print(
                        f"SINCE: receipt.written_at {receipt['written_at']}"
                        " (-60s tolerance)",
                        file=sys.stderr,
                    )
            except (json.JSONDecodeError, KeyError, TypeError, ValueError, OSError, AttributeError):
                pass
        if since is None:
            # Legacy fallback: the plan's own mtime (Run 1 spawn post-prepare
            # wrote it before spawning; receipt alerting covers absence).
            reason = (
                "missing" if not receipt_path.is_file() else "unreadable/hash-mismatch"
            )
            print(
                f"SINCE: fallback plan mtime (receipt {reason})",
                file=sys.stderr,
            )
            since = datetime.fromtimestamp(
                plan_path.stat().st_mtime, tz=timezone.utc
            )

    collected, missing, problems = collect(
        plan_path, args.sessions_root, since, include_topic=args.include_topic
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(collected, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"COLLECT: ok={len(collected)} missing={len(missing)} since={since.isoformat()}")
    for m in missing:
        print(f"MISSING: {m}")
    for p in problems:
        print(f"PROBLEM: {p}")
    print(f"OUTPUT: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
