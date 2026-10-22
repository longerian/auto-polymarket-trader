#!/usr/bin/env python
"""Euro-cup alias match-rate audit (issue #443 acceptance).

Read-only against a football warehouse: after an ESPN UCL/UEL
ingest, every euro participant team is re-resolved through the
PRODUCTION resolver path used by the V1S saturated arm
(``trader.football.research_wiring._resolve_canonical_team_id``,
competition-scoped) under a golden set of market/ESPN display-name
variants. Prints per-name verdicts + the aggregate match rate and
exits non-zero when any UNRESOLVED/AMBIGUOUS name remains (audit
gate; never a data write).

Usage:
    python scripts/espn_euro_alias_audit.py \
        [--db data/football/football.db] [--competition ucl]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football.alias_fuzzy import market_competition_id  # noqa: E402
from trader.football.research_wiring import (  # noqa: E402
    _resolve_canonical_team_id,
)
from trader.football.warehouse import FootballWarehouse  # noqa: E402

#: Golden display-name variants per canonical team (market/ESPN/
#: official shapes observed in production candidates and the ESPN
#: scoreboard payloads). Add-only — an entry here pins the audit
#: floor, it never widens the resolver.
GOLDEN_EURO_NAMES: dict[str, tuple[str, ...]] = {
    "slavia-prague": ("Slavia Prague", "SK Slavia Praha", "Slavia Praha"),
    "fenerbahce": ("Fenerbahce", "Fenerbahce SK"),
    "sabah-fk": ("Sabah FK", "Sabah"),
    "slovan-bratislava": ("Slovan Bratislava", "SK Slovan Bratislava"),
    "psv-eindhoven": ("PSV Eindhoven", "PSV"),
    # NOTE (review P1/P2): bare "AEK" removed — ambiguous names
    # (AEK/Dinamo/Maccabi/Sporting) must stay team_unresolved, so it
    # is no longer a golden variant. Non-ASCII ESPN display names
    # (ø) added as golden variants for the ASCII-fold fix.
    "aek-athens": ("AEK Athens", "AEK FC"),
    "bodo-glimt": ("Bodo/Glimt", "Bodo Glint", "FK Bodo/Glimt", "Bodø/Glimt"),
    "napoli": ("Napoli", "SSC Napoli"),
    "man-city": ("Manchester City FC", "Man City"),
    "liverpool": ("Liverpool FC", "Liverpool"),
    "villarreal": ("Villarreal", "Villarreal CF"),
    "barcelona": ("Barcelona", "FC Barcelona"),
    "paris-sg": (
        "Paris Saint-Germain FC",
        "Paris Saint Germain",
        "PSG",
    ),
    "roma": ("AS Roma", "Roma"),
    "dortmund": ("Borussia Dortmund", "Dortmund"),
    "stuttgart": ("VfB Stuttgart", "Stuttgart"),
    "ath-madrid": ("Atlético Madrid", "Atletico Madrid"),
    "fc-porto": ("FC Porto", "Porto"),
    # NOTE (2026-10-22 production calibration, follow-up to #443):
    # canonical keys re-pinned to the PRODUCTION warehouse scheme —
    # euro ingest aliases ESPN ids onto the pre-existing football-data
    # league canonicals (man-city/paris-sg/roma/...), which is the
    # desired behavior: one canonical per club across competitions so
    # league Elo/xG joins work for euro fixtures. The original staging
    # names (manchester-city/porto/...) were an artifact of the merge-
    # time verification db, never of production. The København entry
    # was removed: FC København is not a 2026-27 UCL/UEL participant on
    # any ESPN scoreboard since 2026-09-15 (raw grep empty), so its
    # variants can never resolve; re-add with the real canonical when
    # they qualify.
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--db",
        default=None,
        help="football.db path (default: AUTO_POLYMARKET_"
        "FOOTBALL_DB_PATH or data/football/football.db)",
    )
    parser.add_argument(
        "--competition",
        default="ucl",
        help="warehouse competition to scope resolution against "
        "(default ucl)",
    )
    args = parser.parse_args(argv)

    warehouse = FootballWarehouse.open(args.db)
    competition_id = market_competition_id(args.competition)
    try:
        resolved = ambiguous = unresolved = missing_team = 0
        failures: list[tuple[str, str, str]] = []
        for canonical, variants in sorted(GOLDEN_EURO_NAMES.items()):
            for name in variants:
                try:
                    got = _resolve_canonical_team_id(
                        warehouse,
                        name,
                        competition_id=competition_id,
                    )
                except ValueError as exc:
                    ambiguous += 1
                    failures.append((name, "AMBIGUOUS", str(exc)))
                    continue
                except LookupError as exc:
                    unresolved += 1
                    failures.append((name, "UNRESOLVED", str(exc)))
                    continue
                if got == canonical:
                    resolved += 1
                else:
                    missing_team += 1
                    failures.append(
                        (name, f"WRONG ({got} != {canonical})", got)
                    )
        total = resolved + ambiguous + unresolved + missing_team
        print(f"euro alias audit ({args.competition}): {total} names")
        print(
            f"  resolved={resolved} ({resolved / max(total, 1):.1%}) "
            f"unresolved={unresolved} ambiguous={ambiguous} "
            f"wrong={missing_team}"
        )
        for name, kind, detail in failures:
            print(f"  ! {kind}: {name} — {detail}")
        if failures:
            return 1
        print("  all golden names resolve — audit gate PASSED")
        return 0
    finally:
        warehouse.close()


if __name__ == "__main__":
    raise SystemExit(main())
