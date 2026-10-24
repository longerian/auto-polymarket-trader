"""Canonical football fixtures-feed ingestion tests (#126 Phase D prerequisite).

Merged from the per-issue file ``test_i126_future_fixtures_feed.py``
(all scenarios preserved).

Locks for the ``football-data-fixtures`` provider adapter
(:mod:`trader.football.providers.football_data_fixtures`):

- feed CSV parsing + upcoming schedule identity via the Phase A
  warehouse contract (kickoff revisions, immutable aliases);
- exact-match-only team resolution: sibling ``football-data`` alias →
  own alias → canonical slug; unresolved names park in
  ``provider_team_pending`` and their fixtures are skipped;
- season-edition window fail-closed (out-of-window rows skipped with
  a note, never guessed into the wrong season identity);
- kickoff reschedule appends a revision and updates the latest
  projection; a contradictory same-acquisition kickoff fails closed;
- odds columns are benchmark lane: never persisted anywhere;
- no result observation is ever fabricated from the feed.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from scripts import football_ingest

from trader.football.identity import canonical_fixture_id
from trader.football.warehouse import (
    FootballWarehouse,
    KickoffRevisionDriftError,
)
from trader.football.providers.football_data_fixtures import (
    PROVIDER,
    ingest_football_data_fixtures,
)

NOW = "2026-09-12T10:00:00+00:00"

# 2026-09-12 is BST (Europe/London UTC+1): 15:00 local == 14:00Z.
FEED_CSV = (
    "Div,Date,Time,HomeTeam,AwayTeam,Referee,B365H,B365D,B365A\n"
    "E0,12/09/2026,15:00,Arsenal,Chelsea,Ref A,2.2,3.4,3.2\n"
    "E0,13/09/2026,16:30,Nott'm Forest,Liverpool,Ref B,4.0,3.6,1.9\n"
    "D1,12/09/2026,14:30,Dortmund,Bayern Munich,,1.25,6.5,10\n"
)

# E2 is a real Football-Data division but outside the Phase B scope
# map; B1 likewise. Feed rows for them must be skipped, not guessed.
OUT_OF_SCOPE_CSV = (
    "Div,Date,Time,HomeTeam,AwayTeam\n"
    "E2,12/09/2026,15:00,Port Vale,Exeter\n"
)


def _seed(warehouse: FootballWarehouse) -> None:
    """Pre-existing identity exactly as the season CSVs wrote it."""
    warehouse.upsert_team("arsenal", "Arsenal", "eng", now=NOW)
    warehouse.upsert_team("chelsea", "Chelsea", "eng", now=NOW)
    warehouse.upsert_team("nott-m-forest", "Nott'm Forest", "eng", now=NOW)
    warehouse.upsert_team("liverpool", "Liverpool", "eng", now=NOW)
    warehouse.upsert_team("dortmund", "Dortmund", "ger", now=NOW)
    warehouse.upsert_team("bayern-munich", "Bayern Munich", "ger", now=NOW)
    # sibling-provider alias with the SHORT name — the exact universe
    # the fixtures feed reuses.
    warehouse.alias_team("football-data", "Nott'm Forest", "nott-m-forest")
    for name in ("Arsenal", "Chelsea", "Liverpool", "Dortmund",
                 "Bayern Munich"):
        slug = name.replace(" ", "-").lower()
        warehouse.alias_team("football-data", name, slug)


def _wh(tmp_path: Path) -> FootballWarehouse:
    return FootballWarehouse.open(tmp_path / "football.db")


def test_feed_ingests_upcoming_fixtures_with_utc_kickoff(tmp_path):
    wh = _wh(tmp_path)
    _seed(wh)
    outcome = ingest_football_data_fixtures(
        wh, FEED_CSV, season_label="2026-27",
        fetched_at=NOW, now=NOW,
    )
    assert outcome.status == "fresh"
    assert outcome.fixtures_written == 3
    rows = wh.conn.execute(
        "SELECT canonical_fixture_id, kickoff_at, kickoff_precision "
        "FROM fixtures ORDER BY kickoff_at"
    ).fetchall()
    assert len(rows) == 3
    # DST honesty: 2026-09-12 London is BST (+1) → 15:00 local = 14:00Z
    fx = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2026-27",
        occurrence_key="league",
    )
    assert (fx, "2026-09-12T14:00:00+00:00", "exact") in rows
    # kickoff revision recorded with the acquisition instant
    rev = wh.conn.execute(
        "SELECT kickoff_at, provider, kickoff_precision "
        "FROM fixture_kickoff_revisions WHERE canonical_fixture_id = ?",
        (fx,),
    ).fetchall()
    assert rev == [("2026-09-12T14:00:00+00:00", PROVIDER, "exact")]
    # odds columns are benchmark lane: never persisted anywhere
    counts = wh.conn.execute(
        "SELECT count(*) FROM feature_observations"
    ).fetchone()[0]
    assert counts == 0  # feed fabricates NO observation at all


def test_exact_match_via_sibling_alias_and_slug(tmp_path):
    wh = _wh(tmp_path)
    _seed(wh)
    ingest_football_data_fixtures(
        wh, FEED_CSV, season_label="2026-27", fetched_at=NOW, now=NOW
    )
    # short name resolved through the football-data alias universe
    assert wh.resolve_team(PROVIDER, "Nott'm Forest") == "nott-m-forest"
    fx = canonical_fixture_id(
        "eng.1", "nott-m-forest", "liverpool", season="2026-27",
        occurrence_key="league",
    )
    assert wh.conn.execute(
        "SELECT 1 FROM fixtures WHERE canonical_fixture_id = ?", (fx,)
    ).fetchone() is not None


def test_unresolved_team_parks_in_pending_and_skips_fixture(tmp_path):
    wh = _wh(tmp_path)
    _seed(wh)
    csv_text = (
        "Div,Date,Time,HomeTeam,AwayTeam\n"
        "E0,12/09/2026,15:00,Arsenal,Wolverhampton Wanderers\n"
    )
    outcome = ingest_football_data_fixtures(
        wh, csv_text, season_label="2026-27", fetched_at=NOW, now=NOW
    )
    assert outcome.fixtures_written == 0
    pending = wh.conn.execute(
        "SELECT provider, provider_team_id, suggested_slug, occurrences "
        "FROM provider_team_pending"
    ).fetchall()
    assert pending == [
        (PROVIDER, "Wolverhampton Wanderers", "wolverhampton-wanderers", 1)
    ]
    # nothing force-created: no team, no fixture, no alias
    assert not wh.team_exists("wolverhampton-wanderers")
    assert wh.resolve_team(PROVIDER, "Wolverhampton Wanderers") is None
    assert wh.conn.execute("SELECT count(*) FROM fixtures").fetchone()[0] == 0
    # re-ingest bumps occurrences (visible wait state, not spam)
    ingest_football_data_fixtures(
        wh, csv_text, season_label="2026-27", fetched_at=NOW, now=NOW
    )
    assert wh.conn.execute(
        "SELECT occurrences FROM provider_team_pending"
    ).fetchone()[0] == 2


def test_out_of_window_rows_skipped_not_guessed(tmp_path):
    wh = _wh(tmp_path)
    _seed(wh)
    # a July 2026 date belongs to the 2026-27 edition; a Jan 2026 date
    # belongs to 2025-26 — feeding it under 2026-27 must skip, not
    # misattribute the static season identity.
    csv_text = (
        "Div,Date,Time,HomeTeam,AwayTeam\n"
        "E0,15/01/2026,15:00,Arsenal,Chelsea\n"
    )
    outcome = ingest_football_data_fixtures(
        wh, csv_text, season_label="2026-27", fetched_at=NOW, now=NOW
    )
    assert outcome.fixtures_written == 0
    assert any("edition window" in n for n in outcome.notes)
    assert wh.conn.execute("SELECT count(*) FROM fixtures").fetchone()[0] == 0


def test_out_of_scope_divisions_skipped(tmp_path):
    wh = _wh(tmp_path)
    _seed(wh)
    outcome = ingest_football_data_fixtures(
        wh, OUT_OF_SCOPE_CSV, season_label="2026-27",
        fetched_at=NOW, now=NOW,
    )
    assert outcome.fixtures_written == 0


def test_divisions_scope_validation_fails_closed(tmp_path):
    wh = _wh(tmp_path)
    _seed(wh)
    with pytest.raises(ValueError, match="not in the Phase B scope"):
        ingest_football_data_fixtures(
            wh, FEED_CSV, season_label="2026-27", fetched_at=NOW,
            now=NOW, divisions=("B1",),
        )


def test_reschedule_appends_revision_and_updates_projection(tmp_path):
    wh = _wh(tmp_path)
    _seed(wh)
    ingest_football_data_fixtures(
        wh, FEED_CSV, season_label="2026-27",
        fetched_at="2026-09-12T10:00:00+00:00", now=NOW,
    )
    fx = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2026-27",
        occurrence_key="league",
    )
    # TV reschedule picked up by a later fetch: kickoff moves 14:00Z
    # → 19:45 local (18:45Z), same canonical identity.
    rescheduled = FEED_CSV.replace("15:00,Arsenal", "19:45,Arsenal")
    ingest_football_data_fixtures(
        wh, rescheduled, season_label="2026-27",
        fetched_at="2026-09-12T18:00:00+00:00", now="2026-09-12T18:00:00+00:00",
    )
    assert wh.conn.execute(
        "SELECT kickoff_at FROM fixtures WHERE canonical_fixture_id = ?",
        (fx,),
    ).fetchone()[0] == "2026-09-12T18:45:00+00:00"
    revisions = wh.conn.execute(
        "SELECT kickoff_at, observed_at FROM fixture_kickoff_revisions "
        "WHERE canonical_fixture_id = ? ORDER BY observed_at",
        (fx,),
    ).fetchall()
    assert len(revisions) == 2
    # contradictory kickoff at the SAME acquisition instant fails closed
    with pytest.raises(KickoffRevisionDriftError):
        ingest_football_data_fixtures(
            wh, FEED_CSV, season_label="2026-27",
            fetched_at="2026-09-12T18:00:00+00:00",
            now="2026-09-12T18:00:00+00:00",
        )


def test_identity_drift_against_season_provider_rows(tmp_path):
    # The season CSVs already wrote the 2026-27 Arsenal-Chelsea row
    # under identical identity; the feed must merge, not drift.
    wh = _wh(tmp_path)
    _seed(wh)
    wh.upsert_competition("eng.1", "E0 2026-27", kind="league",
                          country="eng", tier=1, now=NOW)
    fx = canonical_fixture_id(
        "eng.1", "arsenal", "chelsea", season="2026-27",
        occurrence_key="league",
    )
    wh.upsert_fixture(
        fx, "eng.1", "2026-09-12T14:00:00+00:00", "arsenal", "chelsea",
        provider="football-data",
        provider_fixture_id="E0:2627:arsenal:chelsea",
        provider_observed_at="2026-09-01T00:00:00+00:00",
        now=NOW, season="2026-27", occurrence_key="league",
    )
    outcome = ingest_football_data_fixtures(
        wh, FEED_CSV, season_label="2026-27", fetched_at=NOW, now=NOW
    )
    assert outcome.fixtures_written == 3  # merged, one row total
    assert wh.conn.execute(
        "SELECT count(*) FROM fixtures WHERE canonical_fixture_id = ?",
        (fx,),
    ).fetchone()[0] == 1


def test_schema_v6_pending_table_migrates(tmp_path):
    # simulate a pre-v6 database: create, then reset user_version to 5
    # and drop the pending table before reopening.
    db_path = tmp_path / "football.db"
    wh = FootballWarehouse.open(db_path)
    wh.conn.execute("PRAGMA user_version = 5")
    wh.conn.execute("DROP TABLE provider_team_pending")
    wh.conn.commit()
    wh.close()
    wh2 = FootballWarehouse.open(db_path)
    tables = {
        r[0] for r in wh2.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    assert "provider_team_pending" in tables
    assert wh2.conn.execute("PRAGMA user_version").fetchone()[0] == 6
    wh2.record_pending_team(
        PROVIDER, "Mystery FC", suggested_slug="mystery-fc",
        reason="test", now=NOW,
    )
    assert wh2.conn.execute(
        "SELECT count(*) FROM provider_team_pending"
    ).fetchone()[0] == 1
    wh2.close()


def test_dry_run_reports_but_writes_nothing(tmp_path):
    """dry-run (ported from #189): full pass-1 validation, zero
    warehouse mutations, no raw archive."""
    warehouse = _wh(tmp_path)
    _seed(warehouse)
    raw_root = tmp_path / "raw"
    report = ingest_football_data_fixtures(
        warehouse,
        FEED_CSV,
        season_label="2026-27",
        fetched_at=NOW,
        now=NOW,
        divisions=("E0", "D1"),
        raw_root=str(raw_root),
        dry_run=True,
    )
    assert report.status == "dry-run"
    assert report.fixtures_validated == 3  # would-write count
    assert report.fixtures_written == 0    # nothing actually written
    assert report.raw_artifact is None  # no raw archive either
    assert any("0 written" in n for n in report.notes)
    # nothing landed anywhere
    assert warehouse.conn.execute(
        "SELECT COUNT(*) FROM fixtures"
    ).fetchone()[0] == 0
    assert warehouse.conn.execute(
        "SELECT COUNT(*) FROM provider_team_pending"
    ).fetchone()[0] == 0
    assert warehouse.conn.execute(
        "SELECT COUNT(*) FROM team_aliases WHERE provider = ?",
        (PROVIDER,),
    ).fetchone()[0] == 0
    assert not list(raw_root.glob("**/*")) if raw_root.exists() else True
    warehouse.close()


def test_cli_dry_run_guard_rejects_mutating_flags(tmp_path):
    """r2 P2-1/P3-3: --dry-run with any mutating flag must SystemExit
    (read-only guard covers season/elo, archive, weather, features,
    api-football)."""
    import pytest

    base = [
        "--db", str(tmp_path / "football.db"),
        "--fixtures-feed", "--dry-run",
        "--skip-football-data", "--skip-clubelo",
    ]
    with pytest.raises(SystemExit):
        football_ingest.main(base + ["--archive-snapshots"])
    with pytest.raises(SystemExit):
        football_ingest.main(base + ["--weather-fixture", "--venue", "x"])
    with pytest.raises(SystemExit):
        football_ingest.main(base + ["--build-features"])
    # and without the two skip flags at all:
    with pytest.raises(SystemExit):
        football_ingest.main([
            "--db", str(tmp_path / "football.db"),
            "--fixtures-feed", "--dry-run",
        ])


def test_dry_run_reports_pending_names_would_skip(tmp_path):
    """r2 P3-3: dry-run with an unresolved team surfaces the
    would-skip note (len(pending_names)>0 path)."""
    warehouse = _wh(tmp_path)
    _seed(warehouse)
    csv_text = FEED_CSV.replace("Arsenal", "Arssenal")  # unresolved
    report = ingest_football_data_fixtures(
        warehouse,
        csv_text,
        season_label="2026-27",
        fetched_at=NOW,
        now=NOW,
        divisions=("E0",),
        raw_root=str(tmp_path / "raw"),
        dry_run=True,
    )
    assert report.status == "dry-run"
    assert any("pending team" in n and "would be skipped" in n
               for n in report.notes)
    assert warehouse.conn.execute(
        "SELECT COUNT(*) FROM provider_team_pending"
    ).fetchone()[0] == 0  # parking lot untouched in dry-run
    warehouse.close()


def test_cli_fixtures_feed_default_on_and_opt_out():
    """#473: --fixtures-feed defaults ON (the i126 daily cron must
    cover the future-horizon fixtures.csv feed without an argv
    change), with an explicit --no-fixtures-feed opt-out."""
    import pytest

    argv = [
        "--db", "/tmp/i473-unused.db",
        "--skip-football-data", "--skip-clubelo",
    ]
    # default: fixtures_feed resolves True
    parser_ns = football_ingest._build_parser().parse_args(argv)
    assert parser_ns.fixtures_feed is True
    # explicit opt-out
    parser_ns = football_ingest._build_parser().parse_args(
        argv + ["--no-fixtures-feed"]
    )
    assert parser_ns.fixtures_feed is False


def test_cli_feed_failure_fail_soft_continues(tmp_path, monkeypatch):
    """#474 review P1: a fixtures.csv outage must not take down the
    rest of the daily ingest (fail-soft, continue to the next pass)."""
    import pytest
    from dataclasses import dataclass, field
    from scripts import football_ingest as fi

    @dataclass
    class _FakeReport:
        outcomes: list = field(default_factory=list)

        def summary(self) -> str:
            return "fake ingest summary"

    def _boom():
        raise RuntimeError("outage")

    monkeypatch.setattr(fi, "fetch_fixtures_csv", _boom)
    monkeypatch.setattr(
        fi, "ingest_free_providers", lambda *a, **k: _FakeReport()
    )
    rc = fi.main([
        "--db", str(tmp_path / "football.db"),
        "--skip-football-data", "--skip-clubelo",
        "--season", "2026-27",
    ])
    assert rc == 0


def test_cli_only_fixtures_feed_conflicts_with_no_flag(tmp_path):
    """#474 review P3: --only-fixtures-feed + --no-fixtures-feed is
    rejected loudly instead of silently re-enabling the feed."""
    import pytest

    with pytest.raises(SystemExit):
        football_ingest.main([
            "--db", str(tmp_path / "football.db"),
            "--no-fixtures-feed", "--only-fixtures-feed",
        ])
