#!/usr/bin/env python3
"""Issue #333 follow-up: deterministic settlement facts for hindsight envelopes.

Background (2026-09-27 incident, issue #333): the Phase 2 hindsight
delegation envelope is composed by the daily-review orchestrating LLM at
spawn time. On 2026-09-27 the LLM hand-wrote ``winning_outcome=home`` for
market 4016640 while the DB resolution (and every post-match source) said
``draw`` (2-2). There is no code path that injects the settlement into the
envelope — the wrong value was an LLM transcription hallucination.

Fix direction: settlement facts in the envelope must come from the DB via
this deterministic script (single source of truth: ``market_resolutions``),
and the orchestrator pastes the JSON output **verbatim**. The LLM never
hand-writes a winning outcome again.

Contract:
    exit 0  -> stdout is a single JSON object with the settlement facts
    exit 2  -> usage error (bad arguments)
    exit 3  -> no resolution row for the market (fail closed: the
               orchestrator must NOT spawn the specialist and must leave
               the market pending)

Usage:
    python scripts/hindsight_envelope_facts.py --market-id 4016640 \
        [--db data/trader.db]
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

#: Distinct exit codes so callers (and cron prompts) can branch reliably.
EXIT_USAGE = 2
EXIT_NO_RESOLUTION = 3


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

    json.dump(facts, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
