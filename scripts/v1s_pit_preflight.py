#!/usr/bin/env python3
"""#427 V1S preflight: saturated PIT snapshots for upcoming T-24 candidates.

Builds the saturated snapshot (trader.football.pit_saturated) for every
football candidate in the latest (or given) daily manifest whose
kickoff is still ahead, running the #427-hardened entity resolver
(manual overrides + token-fuzzy) and the fail-closed leakage scan.

Exit codes (ops contract):

- 0  — every candidate built and every leakage scan clean;
- 1  — any leakage violation (fail-closed, NEVER partially green);
- 2  — resolution/build failure for one or more candidates
       (reported per candidate; distinct from leakage by design).

No model quota is consumed — this is a data-side preflight/dry-run
helper, not a research dispatch.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from trader.football.alias_fuzzy import market_competition_id  # noqa: E402
from trader.football.pit_saturated import (  # noqa: E402
    PitLeakageViolation,
    build_pit_saturated_snapshot,
)
from trader.football.research_wiring import (  # noqa: E402
    resolve_fixture_for_candidate,
)
from trader.football.warehouse import FootballWarehouse  # noqa: E402


def _load_candidates(manifest_path: Path | None) -> list:
    from trader.daily import DailyManifest

    if manifest_path is not None:
        manifest = DailyManifest.model_validate(
            json.loads(manifest_path.read_text(encoding="utf-8"))
        )
        return list(manifest.candidates)
    runs = ROOT / "runs"
    manifests = sorted(runs.glob("*/manifest.json"))
    if not manifests:
        return []
    manifest = DailyManifest.model_validate(
        json.loads(manifests[-1].read_text(encoding="utf-8"))
    )
    return list(manifest.candidates)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="explicit manifest.json (default: latest runs/*/manifest.json)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "runs" / "v1s-shadow" / "preflight",
        help="output directory for the snapshot JSONs + summary",
    )
    args = parser.parse_args()

    now = datetime.now(tz=UTC)
    candidates = _load_candidates(args.manifest)
    warehouse = FootballWarehouse.open()
    args.out.mkdir(parents=True, exist_ok=True)
    summary: dict = {
        "generated_at": now.isoformat(),
        "candidates_total": len(candidates),
        "built": 0,
        "unresolved": [],
        "leak_violations": [],
    }
    try:
        for candidate in candidates:
            kickoff = candidate.kickoff_utc
            if kickoff.tzinfo is None or kickoff <= now:
                continue
            try:
                fixture_id = resolve_fixture_for_candidate(warehouse, candidate)
            except LookupError as exc:
                summary["unresolved"].append(
                    {
                        "candidate_key": candidate.candidate_key,
                        "reason": str(exc)[:400],
                        "competition_id": market_competition_id(
                            candidate.competition
                        ),
                    }
                )
                continue
            row = warehouse.get_fixture(fixture_id)
            if row is None:
                summary["unresolved"].append(
                    {
                        "candidate_key": candidate.candidate_key,
                        "reason": "unknown_fixture",
                    }
                )
                continue
            try:
                snapshot = build_pit_saturated_snapshot(
                    warehouse.conn,
                    fixture_id=fixture_id,
                    competition_id=row["competition_id"],
                    season=row["season"],
                    kickoff=row["kickoff_at"],
                    home_team_id=row["home_team_id"],
                    away_team_id=row["away_team_id"],
                )
            except PitLeakageViolation as exc:
                summary["leak_violations"].append(
                    {
                        "candidate_key": candidate.candidate_key,
                        "fixture_id": fixture_id,
                        "violations": str(exc),
                    }
                )
                continue
            (args.out / f"{candidate.candidate_key}.json").write_text(
                json.dumps(snapshot, ensure_ascii=False, indent=1, sort_keys=True),
                encoding="utf-8",
            )
            summary["built"] += 1
    finally:
        warehouse.close()
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(json.dumps({k: v for k, v in summary.items()}, ensure_ascii=False))
    if summary["leak_violations"]:
        print("LEAKAGE SCAN VIOLATION — FAIL CLOSED", file=sys.stderr)
        return 1
    if summary["unresolved"]:
        print("UNRESOLVED CANDIDATES — see summary.json", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
