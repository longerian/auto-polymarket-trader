#!/usr/bin/env python
"""Automated API-Football ops scheduling (issue #126 Phase C ops).

Decoupled, data-accumulation-only cron entry for injuries/lineups.
Deliberately separate from any trading job / scheduler / research
input_refs flow: this script ONLY fetches provider evidence into the
football warehouse (append-only observations). Nothing here is a
decision input.

Two independent subcommands (each is its own cron invocation, so a
failure in one layer can never affect the other on the same day):

- ``injuries-daily`` — injuries for fixtures kicking off within the
  next 36 hours whose competition is in the big-five scope
  (eng.1 / ger.1 / esp.1 / ita.1 / fra.1). Layer budget: at most
  :data:`INJURIES_TIER_LIMIT` requests **per invocation** (once-daily
  cron ⇒ once a day; manual re-runs spend again — injuries has no
  dedup); the shared :data:`DAILY_HARD_CAP` is the true daily bound.
  Fixtures beyond the budget are skipped and counted (fail-closed,
  no error).
- ``lineups-window`` — lineups for fixtures kicking off within the
  next 90 minutes. Layer budget: at most
  :data:`LINEUPS_TIER_LIMIT` requests **per invocation** — NOT a
  daily quota (a */20 cron may invoke dozens of times; the shared
  hard cap bounds the day); a fixture that already has a
  ``fresh`` api-football lineups observation today is skipped without
  spending quota (near-realtime feature: unpublished ``unavailable``
  observations deliberately do NOT dedup — later ticks retry until
  the provider publishes, and the 90-minute window bounds the spend).

Both layers share a script-enforced hard cap of
:data:`DAILY_HARD_CAP` requests per UTC day (in addition to the
QuotaLedger's own provider limit): once the ledger reports the cap
spent, the whole layer is skipped for the day.

Degradation contract (user-mandated): quota exhaustion, missing key,
or network failure → record ``unavailable`` / ``fetch_failed``
observations where appropriate and exit 0 cleanly. NEVER exit 1,
NEVER print a traceback, NEVER let one layer's failure touch the
other.

Target selection: fixtures come straight from football.db (kickoff
window + competition scope); provider fixture ids are resolved from
the existing ``fixture_aliases`` table. Fixtures without a mapping
are skipped and counted (``skipped_no_alias``) — the first mapping
for a fixture is established manually via ``--api-football-fixture
PROVIDER_ID=CANONICAL_ID`` (same format as ``football_ingest.py``).

Example cron (observes stdout summary lines):

    30 6 * * *  cd ~/Documents/auto-polymarket-trader && \
        python3 scripts/api_football_ops.py injuries-daily
    */20 * * * * cd ~/Documents/auto-polymarket-trader && \
        python3 scripts/api_football_ops.py lineups-window
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_ingest import (  # noqa: E402
    _load_env_local_key,
    resolve_raw_root,
)

from trader.football.providers.api_football import (  # noqa: E402
    PROVIDER,
    ApiFootballQuotaExhaustedError,
    ApiFootballSecretMissingError,
    QuotaLedger,
    default_quota_ledger_path,
    fetch_and_ingest,
    resolve_api_key,
    utc_today,
)
from trader.football.providers.base import raw_payload_hash  # noqa: E402
from trader.football.snapshot import canonical_json  # noqa: E402
from trader.football.timeutil import canonical_utc  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402

#: Big-five league scope (canonical competition ids; mirrors the
#: FOOTBALL_DATA_DIVISIONS tier-1 entries — add-only).
BIG_FIVE_COMPETITIONS = frozenset(
    {"eng.1", "ger.1", "esp.1", "ita.1", "fra.1"}
)

INJURIES_WINDOW_HOURS = 36.0
LINEUPS_WINDOW_MINUTES = 90.0

INJURIES_TIER_LIMIT = 10
LINEUPS_TIER_LIMIT = 8

#: Script-enforced daily hard cap across BOTH layers (on top of the
#: provider QuotaLedger limit) — a shared ceiling so a runaway layer
#: can never eat the whole provider allowance.
DAILY_HARD_CAP = 80


@dataclass
class LayerSummary:
    """One layer's observable result (cron-friendly stdout lines)."""

    layer: str
    attempted: int = 0
    successful: int = 0
    failed: int = 0
    skipped_no_alias: int = 0
    skipped_budget: int = 0
    skipped_dedup: int = 0
    quota_used_start: int = 0
    quota_used_end: int = 0
    tier_limit: int = 0
    tier_spent: int = 0
    daily_cap: int = DAILY_HARD_CAP
    status: str = "ok"

    def summary_line(self) -> str:
        return (
            f"{self.layer}: status={self.status} "
            f"attempted={self.attempted} successful={self.successful} "
            f"failed={self.failed} skipped_no_alias={self.skipped_no_alias} "
            f"skipped_budget={self.skipped_budget} "
            f"skipped_dedup={self.skipped_dedup} "
            f"tier_limit={self.tier_limit} tier_spent={self.tier_spent} "
            f"quota_used_today={self.quota_used_end} "
            f"tier_remaining={self.tier_limit - self.tier_spent} "
            f"hard_cap={self.daily_cap} "
            f"hard_remaining={max(0, self.daily_cap - self.quota_used_end)}"
        )


# -- target selection -------------------------------------------------------


def select_fixture_targets(
    warehouse,
    *,
    now_utc: str,
    window: timedelta,
    scope: frozenset[str] = BIG_FIVE_COMPETITIONS,
) -> list[str]:
    """Canonical fixture ids kicking off inside (now, now + window].

    Read-only query against the fixtures table: kickoff time window
    (latest-projection column; operational targeting, NOT a PIT
    rebuild) + competition scope. Ordered by kickoff so the tier
    budget buys the soonest matches first.
    """
    start = canonical_utc(now_utc)
    end_dt = datetime.fromisoformat(start) + window
    end = canonical_utc(end_dt.isoformat())
    placeholders = ",".join("?" for _ in scope)
    rows = warehouse.conn.execute(
        f"""
        SELECT canonical_fixture_id FROM fixtures
        WHERE kickoff_at > ? AND kickoff_at <= ?
          AND competition_id IN ({placeholders})
        ORDER BY kickoff_at ASC, canonical_fixture_id ASC
        """,
        (start, end, *sorted(scope)),
    ).fetchall()
    return [row[0] for row in rows]


def provider_fixture_id_for(
    warehouse, canonical_fixture_id: str
) -> str | None:
    """Reverse alias lookup (api-football canonical -> provider id)."""
    row = warehouse.conn.execute(
        """
        SELECT provider_fixture_id FROM fixture_aliases
        WHERE provider = ? AND canonical_fixture_id = ?
        ORDER BY provider_fixture_id ASC LIMIT 1
        """,
        (PROVIDER, canonical_fixture_id),
    ).fetchone()
    return None if row is None else str(row[0])


def has_fresh_lineups_today(
    warehouse, canonical_fixture_id: str, now_utc: str
) -> bool:
    """A ``fresh`` lineups observation for this fixture today (UTC).

    Dedup rule for ``lineups-window``: once confirmed lineups are in
    hand for the current UTC day, never spend quota on the same
    fixture again. An ``unavailable`` (not yet published) observation
    does NOT dedup — the whole point of the 90-minute window is to
    retry until the provider publishes (~T-40..T-20min).
    """
    day_start = f"{utc_today(now_utc)}T00:00:00+00:00"
    row = warehouse.conn.execute(
        """
        SELECT 1 FROM feature_observations
        WHERE entity_type = 'fixture' AND entity_id = ?
          AND feature_key = 'lineups' AND provider = ?
          AND fetched_at >= ? AND source_status = 'fresh'
        LIMIT 1
        """,
        (canonical_fixture_id, PROVIDER, day_start),
    ).fetchone()
    return row is not None


def _record_layer_unavailable(
    warehouse,
    *,
    layer: str,
    mapped: list[tuple[str, str]],
    fetched_at: str,
    reason: str,
) -> None:
    """Persist one observable ``unavailable`` row per mapped fixture.

    Degradation contract: a skipped layer (missing key / hard cap)
    must be OBSERVABLE in the warehouse, mirroring the provider's
    quota-skip rows — no network was spent, nothing is fabricated.
    """
    fetch_utc = canonical_utc(fetched_at)
    payload_hash = raw_payload_hash(
        canonical_json(
            {
                "ops-skip": reason,
                "layer": layer,
                "fetched_at": fetch_utc,
            }
        )
    )
    for canonical_fid, provider_fid in mapped:
        warehouse.record_observation(
            entity_type="fixture",
            entity_id=canonical_fid,
            feature_key=layer,
            observed_at=fetch_utc,
            provider=PROVIDER,
            provider_entity_id=provider_fid,
            fetched_at=fetch_utc,
            provider_updated_at=None,
            source_status="unavailable",
            raw_payload_hash=payload_hash,
            value_json=None,
        )


# -- layer runner -----------------------------------------------------------


def run_layer(
    warehouse,
    *,
    layer: str,  # 'injuries' | 'lineups'
    now: str,
    api_key: str | None,
    ledger: QuotaLedger,
    raw_root=None,
    fetch=None,
    explicit_fixture_map: list[tuple[str, str]] | None = None,
    tier_limit: int | None = None,
    daily_cap: int = DAILY_HARD_CAP,
) -> LayerSummary:
    """Run ONE tier end-to-end under the degradation contract.

    Any per-fixture failure (network, malformed payload, alias drift)
    is contained by the provider layer (:func:`fetch_and_ingest` /
    defensive except) — the loop never aborts, and nothing here can
    raise out to the caller except warehouse-open-time problems,
    which the CLI converts to a clean exit-0 with a status line.
    """
    if layer == "injuries":
        window = timedelta(hours=INJURIES_WINDOW_HOURS)
        limit = tier_limit if tier_limit is not None else INJURIES_TIER_LIMIT
    elif layer == "lineups":
        window = timedelta(minutes=LINEUPS_WINDOW_MINUTES)
        limit = tier_limit if tier_limit is not None else LINEUPS_TIER_LIMIT
    else:
        raise ValueError(f"unknown layer {layer!r}")

    summary = LayerSummary(
        layer=f"{layer}", tier_limit=limit, daily_cap=daily_cap
    )
    explicit = {canon: prov for prov, canon in (explicit_fixture_map or [])}

    targets = select_fixture_targets(warehouse, now_utc=now, window=window)
    mapped: list[tuple[str, str]] = []
    for canonical_fid in targets:
        provider_fid = explicit.get(canonical_fid) or provider_fixture_id_for(
            warehouse, canonical_fid
        )
        if provider_fid is None:
            summary.skipped_no_alias += 1
            continue
        mapped.append((canonical_fid, str(provider_fid)))

    summary.quota_used_start = ledger.used_today()
    summary.quota_used_end = summary.quota_used_start

    if api_key is None:
        # Missing key: fail-closed skip of the WHOLE layer, still
        # observable, still exit-clean. Never a quota-burning 4xx.
        # Review P3-1: fixtures with a fresh lineups row today are
        # filtered out — the skip row is observability, not a status
        # downgrade of successfully acquired data.
        summary.status = "unavailable:api-key-missing"
        observable = [
            (canonical_fid, provider_fid)
            for canonical_fid, provider_fid in mapped
            if not (
                layer == "lineups"
                and has_fresh_lineups_today(warehouse, canonical_fid, now)
            )
        ]
        _record_layer_unavailable(
            warehouse,
            layer=layer,
            mapped=observable,
            fetched_at=now,
            reason="api-key-missing",
        )
        return summary

    if summary.quota_used_start >= daily_cap:
        # Daily hard cap reached: skip the entire layer for the day.
        summary.status = "skipped:daily-hard-cap"
        summary.skipped_budget += len(mapped)
        return summary

    tier_spent = 0
    for canonical_fid, provider_fid in mapped:
        if layer == "lineups" and has_fresh_lineups_today(
            warehouse, canonical_fid, now
        ):
            summary.skipped_dedup += 1
            continue
        used = ledger.used_today()
        if used >= daily_cap or tier_spent >= limit:
            summary.skipped_budget += 1
            continue
        summary.attempted += 1
        try:
            outcome = fetch_and_ingest(
                warehouse,
                feature_key=layer,
                provider_fixture_id=provider_fid,
                canonical_fixture_id=canonical_fid,
                fetched_at=now,
                api_key=api_key,
                ledger=ledger,
                raw_root=raw_root,
                fetch=fetch,
            )
        except ApiFootballQuotaExhaustedError:
            summary.skipped_budget += 1
            continue
        except Exception:  # noqa: BLE001 — defensive: layer never aborts
            summary.failed += 1
            continue
        tier_spent += 1
        if outcome.status == "fetch_failed":
            summary.failed += 1
        elif outcome.status == "unavailable" and any(
            "quota-exhausted" in note for note in outcome.notes
        ):
            # provider-layer quota skip (race with our precheck):
            # request NOT sent, tier slot not really consumed — undo.
            tier_spent -= 1
            summary.attempted -= 1
            summary.skipped_budget += 1
        else:
            # 'fresh', or 'unavailable' lineups-not-yet-published —
            # both are honest, quota-spending observations (success).
            summary.successful += 1
    summary.tier_spent = tier_spent
    summary.quota_used_end = ledger.used_today()
    return summary


# -- CLI --------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="api_football_ops.py", description=__doc__
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("injuries-daily", "lineups-window"):
        p = sub.add_parser(name)
        p.add_argument(
            "--db",
            default=None,
            help="football.db path (default "
            "AUTO_POLYMARKET_FOOTBALL_DB_PATH or "
            "data/football/football.db)",
        )
        p.add_argument(
            "--raw-dir", default=None, help="raw artifact root override"
        )
        p.add_argument(
            "--now",
            default=None,
            help="override the clock (ISO timestamp; tests/catch-up)",
        )
        p.add_argument(
            "--quota-ledger-path",
            default=None,
            help="quota ledger path (default data/football/"
            "api_football_quota.json)",
        )
        p.add_argument(
            "--api-football-fixture",
            action="append",
            default=[],
            metavar="PROVIDER_ID=CANONICAL_ID",
            help="explicit provider->canonical fixture mapping; "
            "repeatable (aliases immutably on first use, same "
            "contract as football_ingest.py)",
        )
        p.add_argument(
            "--tier-limit",
            type=int,
            default=None,
            help="override the layer request budget for this run",
        )
        p.add_argument(
            "--daily-cap",
            type=int,
            default=DAILY_HARD_CAP,
            help="script-enforced daily hard cap across both layers",
        )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    layer = "injuries" if args.command == "injuries-daily" else "lineups"

    fixture_map = []
    for pair in args.api_football_fixture:
        provider_fid, separator, canonical_fid = pair.partition("=")
        if not separator or not provider_fid.strip() or not canonical_fid.strip():
            print(
                f"{args.command}: bad --api-football-fixture {pair!r}; "
                "expected PROVIDER_ID=CANONICAL_ID"
            )
            raise SystemExit(2)
        fixture_map.append(
            (provider_fid.strip(), canonical_fid.strip())
        )

    try:
        import os

        db_path = args.db or os.environ.get(
            "AUTO_POLYMARKET_FOOTBALL_DB_PATH"
        ) or "data/football/football.db"
        warehouse = FootballWarehouse.open(db_path)
        raw_root = resolve_raw_root(db_path, args.raw_dir)
        _load_env_local_key()
        try:
            api_key = resolve_api_key()
        except ApiFootballSecretMissingError:
            api_key = None
        from trader.football.providers.orchestrator import utc_now_iso

        now = canonical_utc(args.now or utc_now_iso())
        ledger = QuotaLedger(
            args.quota_ledger_path or default_quota_ledger_path(),
            now=now,
        )
        # alias explicit mappings up front (immutable, fail-closed on
        # drift — ValueError propagates to the clean-exit handler)
        for provider_fid, canonical_fid in fixture_map:
            warehouse.alias_fixture(
                PROVIDER, provider_fid.strip(), canonical_fid.strip()
            )
        summary = run_layer(
            warehouse,
            layer=layer,
            now=now,
            api_key=api_key,
            ledger=ledger,
            raw_root=raw_root,
            explicit_fixture_map=fixture_map,
            tier_limit=args.tier_limit,
            daily_cap=args.daily_cap,
        )
        warehouse.close()
        print(summary.summary_line())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 — degradation contract
        # NEVER exit 1, NEVER a traceback. Print type name + message;
        # provider error messages are key-safe by construction (the
        # key never reaches an exception message).
        print(
            f"{args.command}: status=degraded-clean "
            f"error={type(exc).__name__}: {exc}"
        )
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
