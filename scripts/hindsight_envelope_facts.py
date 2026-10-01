#!/usr/bin/env python3
"""Issue #333 follow-up: deterministic settlement facts for hindsight envelopes.

Background (2026-09-27 incident, issue #333): the Phase 2 hindsight
delegation envelope is composed by the daily-review orchestrating LLM at
spawn time. On 2026-09-27 the LLM hand-wrote ``winning_outcome=home`` for
market 4016640 while the DB resolution (and every post-match source) said
``draw`` (2-2). There is no code path that injects the settlement into the
envelope — the wrong value was an LLM transcription hallucination.

Fix direction: settlement facts in the envelope must come from the DB via
deterministic script (single source of truth: ``market_resolutions``),
and the orchestrator pastes the JSON output **verbatim**. The LLM never
hand-writes a winning outcome again.

Issue #347 extension — ``input_refs``: the specialist sandbox cannot see
the repo ``runs/`` tree, so the evidence[] diff step of hindsight
attribution was impossible and every attribution failed closed into
``match_variance``. The script now also resolves the research artifact
**actually used by the decision** (same selection rule as the 3a error
sample definition: latest ``researched_at`` per market — a T-2 artifact
overrides the T-24 one because T-2 fires later) and emits it as an
absolute repo path under ``input_refs.research_artifact``. When no
artifact exists, ``input_refs`` is explicitly ``null`` with a machine
readable ``input_refs_reason`` — a path is NEVER fabricated. The CLI
invocation form is unchanged (``--market-id <id> [--db ...]``) for exec
whitelist compatibility; only the output payload grows.

Contract:
    exit 0  -> stdout is a single JSON object with the settlement facts
    exit 2  -> usage error (bad arguments)
    exit 3  -> no resolution row for the market (fail closed: the
               orchestrator must NOT spawn the specialist and must leave
               the market pending)

Usage:
    python scripts/hindsight_envelope_facts.py --market-id 4016640
        [--db data/trader.db] [--runs-dir runs]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: Distinct exit codes so callers (and cron prompts) can branch reliably.
EXIT_USAGE = 2
EXIT_NO_RESOLUTION = 3

#: Reason codes for ``input_refs`` fail-closed output (#347).
INPUT_REFS_REASON_NO_ARTIFACT = "no_research_artifact"


def resolve_research_artifact(
    runs_dir: Path, market_id: str
) -> dict[str, object] | None:
    """Resolve the research artifact the decision actually used (#347).

    Selection rule (identical to the 3a error-sample definition in
    ``daily-review.md``): scan every ``runs/<RUN_ID>/research/<key>.json``
    (dot-dirs like ``.staging`` are skipped — staging is not a decision
    artifact) whose ``market_id`` matches, then keep the one with the
    **latest ``researched_at``**. A T-2 escalation fires after the T-24
    research, so "T-2 overrides T-24" reduces to latest-researched_at
    with no separate phase bookkeeping needed.

    Returns a dict with the absolute repo path + lineage identifiers, or
    ``None`` when no artifact exists (fail closed — never fabricate).
    Scan-level filesystem errors never raise: they degrade to ``None``
    (the caller emits the explicit fail-closed reason).
    """
    if not runs_dir.is_dir():
        return None
    best_key: tuple | None = None
    best_payload: dict[str, object] | None = None
    try:
        for run_dir in sorted(runs_dir.iterdir()):
            research_dir = run_dir / "research"
            if not run_dir.is_dir() or not research_dir.is_dir():
                continue
            for art in sorted(research_dir.glob("*.json")):
                try:
                    payload = json.loads(art.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(payload, dict):
                    continue
                if str(payload.get("market_id", "")) != market_id:
                    continue
                raw_ts = str(payload.get("researched_at", ""))
                # Parse to datetime for cross-format ordering; bare string
                # compare misorders near-identical timestamps across formats.
                try:
                    researched_at = datetime.fromisoformat(
                        raw_ts.replace("Z", "+00:00")
                    )
                except ValueError:
                    researched_at = None
                # Normalize naive -> UTC-aware: mixing naive and aware
                # datetimes in tuple comparison raises TypeError (review
                # P2-1); same instant must compare equal either way.
                if researched_at is not None and researched_at.tzinfo is None:
                    researched_at = researched_at.replace(tzinfo=timezone.utc)
                # Tie-break: same researched_at across runs -> later run id.
                key = (researched_at is not None, researched_at, run_dir.name, art.name)
                if best_key is None or key > best_key:
                    best_key = key
                    best_payload = {
                            "research_artifact": str(art.resolve()),
                            "researched_at": raw_ts,
                            # Explicit parse-status marker (review P3-1):
                            # when the only artifacts carry unparseable
                            # timestamps, consumers must not trust
                            # ``researched_at`` as an ordering guarantee.
                            "researched_at_parse": researched_at is not None,
                            "run_id": run_dir.name,
                            "candidate_key": art.stem,
                            "selection_rule": "latest_researched_at"
                            " (T-2 overrides T-24)",
                    }
    except OSError:
        return None
    return best_payload


def fetch_settlement_facts(db_path: Path, market_id: str) -> dict[str, object]:
    """Return the settlement facts block for one market.

    Raises no exception for a missing row: a missing row is signaled
    by returning an empty dict (fail closed upstream via exit 3).
    """
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT market_id, resolved_at, winning_outcome, source, payload_json "
            "FROM market_resolutions WHERE market_id = ?",
            (market_id,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return {}

    facts: dict[str, object] = {
        "market_id": str(row["market_id"]),
        "winning_outcome": str(row["winning_outcome"]),
        "resolved_at": str(row["resolved_at"]),
        "source": str(row["source"]),
    }

    # Best-effort score extraction from the resolution payload (e.g. gamma
    # payloads carry "score": "2-2"). Payload shape is provider-specific;
    # absence of a score must never fail the whole block.
    try:
        payload = json.loads(str(row["payload_json"]))
        if isinstance(payload, dict):
            score = payload.get("score")
            if isinstance(score, str) and score.strip():
                facts["score"] = score.strip()
    except (json.JSONDecodeError, TypeError):
        pass

    return facts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic settlement facts for hindsight envelopes (#333)"
    )
    parser.add_argument("--market-id", required=True, help="Polymarket market id")
    parser.add_argument(
        "--db",
        default=str(PROJECT_ROOT / "data" / "trader.db"),
        help="path to trader.db (default: data/trader.db)",
    )
    parser.add_argument(
        "--runs-dir",
        default=str(PROJECT_ROOT / "runs"),
        help="repo runs/ dir for research artifact lookup (default: runs/)",
    )
    args = parser.parse_args(argv)

    db_path = Path(args.db)
    if not db_path.is_file():
        print(
            json.dumps({"error": "db_not_found", "db": str(db_path)}),
            file=sys.stderr,
        )
        return EXIT_USAGE

    try:
        facts = fetch_settlement_facts(db_path, args.market_id)
    except sqlite3.Error as exc:
        # DB-level failure (corrupt file, lock, etc.). Undefined exit-1
        # tracebacks would leave the orchestrating LLM without a branch
        # rule — route everything to EXIT_USAGE so "non-zero => no spawn"
        # holds unconditionally (#333 review P2-1).
        print(
            json.dumps({"error": "db_error", "detail": str(exc)}),
            file=sys.stderr,
        )
        return EXIT_USAGE

    if not facts:
        print(
            json.dumps(
                {"error": "no_resolution", "market_id": args.market_id}
            ),
            file=sys.stderr,
        )
        return EXIT_NO_RESOLUTION

    # #347: research artifact input ref (absolute repo path). Missing
    # runs/ or a missing artifact is NOT a spawn blocker — settlement
    # facts (above) are the gate — but the payload must say so explicitly
    # so the specialist fails the evidence diff closed instead of
    # guessing a path.
    artifact = resolve_research_artifact(Path(args.runs_dir), args.market_id)
    if artifact is not None:
        facts["input_refs"] = artifact
    else:
        facts["input_refs"] = None
        facts["input_refs_reason"] = INPUT_REFS_REASON_NO_ARTIFACT

    json.dump(facts, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
