"""Canonical football alias tests: api-football channel + cold-start (#126 Phase C).

Hermetic — NO network, NO real key, NO quota spend: every transport is
an injected fake receiving (url, headers); CI must stay green with zero
``API_FOOTBALL_KEY`` in the environment. Merged from the per-issue
files ``test_i126_phasec_api_football.py`` and
``test_i126_phasec_alias_coldstart.py`` (all scenarios preserved).

Locked contracts (per group below):

- secret resolution fail-closed (missing key -> refuse to start, no
  request issued); the key travels only in headers, never in reports;
- persistent UTC-day quota ledger: counting, fail-closed skip BEFORE
  network traffic, day-boundary rolling, bounded retention, corrupt
  ledger fails closed;
- injuries / lineups parsing + PIT stamping; unpublished lineups are an
  explicit ``unavailable`` state, never a fabricated empty lineup;
- provider fixture id <-> canonical fixture id mapping: established on
  first run, immutable, drift fails closed;
- cold start: normalized-name matching + curated alias groups; ONLY
  unique exact/alias-group matches auto-write, ambiguous ties and
  unmatched teams land in a timestamped review report (JSON + md);
  dry-run performs no writes and no network at all;
- the secret-safe channel never mixes into the free-provider path
  (and vice versa).
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from trader.football.providers import (
    ApiFootballFixtureDriftError,
    ApiFootballIngestReport,
    ApiFootballQuotaExhaustedError,
    ApiFootballSecretMissingError,
    QuotaLedger,
    ingest_api_football,
    ingest_free_providers,
    resolve_api_key,
)
from trader.football.providers.api_football import (
    QuotaLedger as _QuotaLedger,  # direct-module alias parity check
)
from trader.football.providers.api_football import (
    default_quota_ledger_path,
    fetch_and_ingest,
    ingest_api_football_payload,
)
from trader.football.warehouse import (
    FOOTBALL_WAREHOUSE_SCHEMA_VERSION,
    FootballWarehouse,
)

_REPO = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "api_football_alias_coldstart",
    _REPO / "scripts" / "api_football_alias_coldstart.py",
)
coldstart = importlib.util.module_from_spec(_SPEC)
sys.modules["api_football_alias_coldstart"] = coldstart
_SPEC.loader.exec_module(coldstart)

NOW = "2026-09-12T10:30:00+00:00"
def _seed(warehouse: FootballWarehouse) -> None:
    """Canonical mini-warehouse: one eng.1 season with five teams."""
    warehouse.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
    )
    for name in (
        "Arsenal", "Chelsea", "Manchester United", "Manchester City",
        "Wolverhampton Wanderers",
    ):
        warehouse.upsert_team(
            name.lower().replace(" ", "-"), name, "England", now=NOW
        )
    pairs = [
        ("Arsenal", "Chelsea"),
        ("Manchester United", "Manchester City"),
        ("Wolverhampton Wanderers", "Arsenal"),
    ]
    for idx, (home, away) in enumerate(pairs):
        hid = home.lower().replace(" ", "-")
        aid = away.lower().replace(" ", "-")
        fid = f"fx-eng-1-2025-26-{hid}-vs-{aid}-league-{1700 + idx}"
        kickoff = f"2026-09-1{3 + idx}T15:00:00+00:00"
        warehouse.upsert_fixture(
            fid, "eng.1", kickoff, hid, aid,
            provider="football-data",
            provider_fixture_id=f"fd-{idx}",
            provider_observed_at=NOW,
            now=NOW,
            season="2025-26",
            occurrence_key=f"{hid}-vs-{aid}",
        )


@pytest.fixture()
def wh_canonical(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    _seed(warehouse)
    yield warehouse
    warehouse.close()


class FakeTransport:
    """Hermetic fake: records (url, headers), returns canned payloads."""

    def __init__(self, payloads: dict[str, str] | None = None):
        self.payloads = payloads or {}
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, url: str, headers: dict) -> str:
        self.calls.append((url, dict(headers)))
        if url not in self.payloads:
            raise AssertionError(f"unexpected real-style fetch of {url}")
        return self.payloads[url]


# ===========================================================================
# api-football channel — merged from test_i126_phasec_api_football.py
# ===========================================================================

PROVIDER_FID = "1035049"
CANONICAL_FID = "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1723"
FAKE_KEY = "test-only-key-never-real"  # hermetic; never a live secret


@pytest.fixture(autouse=True)
def _no_real_key(monkeypatch):
    """CI must run with NO key in the environment (hermetic rule)."""
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    yield warehouse
    warehouse.close()


def _injuries_payload(fixture_id: str = PROVIDER_FID, count: int = 2) -> str:
    rows = [
        {
            "player": {
                "id": 182 + i,
                "name": f"Player {i}",
                "type": "Missing Feature",
                "reason": "Knee Injury",
            },
            "team": {"id": 42, "name": "Arsenal"},
            "fixture": {"id": int(fixture_id)},
        }
        for i in range(count)
    ]
    return json.dumps(
        {
            "get": "injuries",
            "parameters": {"fixture": fixture_id},
            "errors": [],
            "results": count,
            "response": rows,
        }
    )


def _lineup_side(team_id: int, name: str, formation: str) -> dict:
    return {
        "team": {"id": team_id, "name": name},
        "formation": formation,
        "startXI": [
            {
                "player": {"id": team_id * 100 + i, "name": f"P{i}"},
                "number": i,
                "pos": "GK" if i == 0 else "MF",
            }
            for i in range(11)
        ],
        "substitutes": [],
    }


def _lineups_payload(fixture_id: str = PROVIDER_FID, empty: bool = False) -> str:
    return json.dumps(
        {
            "get": "lineups",
            "parameters": {"fixture": fixture_id},
            "errors": [],
            "results": 0 if empty else 2,
            "response": []
            if empty
            else [
                _lineup_side(42, "Arsenal", "4-3-3"),
                _lineup_side(49, "Chelsea", "4-4-2"),
            ],
        }
    )



# -- secret safety ---------------------------------------------------------


class TestSecretSafety:
    def test_missing_key_refuses_to_resolve(self):
        with pytest.raises(ApiFootballSecretMissingError):
            resolve_api_key({})

    def test_blank_key_refuses_to_resolve(self):
        with pytest.raises(ApiFootballSecretMissingError):
            resolve_api_key({"API_FOOTBALL_KEY": "   "})

    def test_orchestrator_missing_key_never_issues_a_request(self, wh, tmp_path):
        transport = FakeTransport()
        with pytest.raises(ApiFootballSecretMissingError):
            ingest_api_football(
                wh,
                fixture_map=[(PROVIDER_FID, CANONICAL_FID)],
                fetched_at=NOW,
                quota_ledger_path=tmp_path / "quota.json",
                fetch=transport,
            )
        assert transport.calls == []
        # fail-closed also means fail-CLEAN: nothing persisted
        rows = wh.conn.execute(
            "SELECT COUNT(*) FROM feature_observations WHERE provider = ?",
            ("api-football",),
        ).fetchone()[0]
        assert rows == 0

    def test_key_travels_only_in_header_never_in_report(self, wh, tmp_path):
        transport = FakeTransport(
            {
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/injuries": (
                    _injuries_payload()
                ),
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/lineups": (
                    _lineups_payload()
                ),
            }
        )
        report = ingest_api_football(
            wh,
            fixture_map=[(PROVIDER_FID, CANONICAL_FID)],
            fetched_at=NOW,
            api_key=FAKE_KEY,
            quota_ledger_path=tmp_path / "quota.json",
            raw_root=tmp_path / "raw",
            fetch=transport,
        )
        assert isinstance(report, ApiFootballIngestReport)
        assert len(report.outcomes) == 2
        assert all(o.status == "fresh" for o in report.outcomes)
        for url, headers in transport.calls:
            assert headers.get("x-apisports-key") == FAKE_KEY
        # the key never leaks into the observable report surface
        assert FAKE_KEY not in report.summary()
        assert all(FAKE_KEY not in (o.error or "") for o in report.outcomes)


# -- quota ledger -----------------------------------------------------------


class TestQuotaLedger:
    def test_reserve_counts_and_persists(self, tmp_path):
        path = tmp_path / "quota.json"
        ledger = QuotaLedger(path, now="2026-09-12T01:00:00+00:00")
        for expected in range(1, 4):
            ledger.reserve()
            assert ledger.used_today() == expected
        data = json.loads(path.read_text())
        assert data["days"]["2026-09-12"] == 3

    def test_limit_fail_closed_before_any_spend(self, tmp_path):
        path = tmp_path / "quota.json"
        ledger = QuotaLedger(path, limit=2, now=NOW)
        ledger.reserve()
        ledger.reserve()
        with pytest.raises(ApiFootballQuotaExhaustedError):
            ledger.reserve()
        assert ledger.used_today() == 2  # never over-counted a refusal

    def test_day_boundary_rolls(self, tmp_path):
        path = tmp_path / "quota.json"
        day1 = QuotaLedger(path, limit=2, now="2026-09-11T23:59:00+00:00")
        day1.reserve()
        day1.reserve()
        with pytest.raises(ApiFootballQuotaExhaustedError):
            day1.reserve()
        day2 = QuotaLedger(path, limit=2, now="2026-09-12T00:01:00+00:00")
        day2.reserve()  # fresh UTC day -> fresh budget
        assert day2.used_today() == 1

    def test_old_days_pruned_rolling_window(self, tmp_path):
        path = tmp_path / "quota.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {"version": 1, "days": {"2026-08-01": 5, "2026-09-10": 7}}
            )
        )
        ledger = QuotaLedger(path, now="2026-09-12T09:00:00+00:00")
        ledger.reserve()
        data = json.loads(path.read_text())
        assert "2026-08-01" not in data["days"]  # pruned (older than 7d)
        assert data["days"]["2026-09-10"] == 7  # inside the window, kept
        assert data["days"]["2026-09-12"] == 1

    def test_corrupt_ledger_fails_closed(self, tmp_path):
        path = tmp_path / "quota.json"
        path.write_text("{not json")
        ledger = QuotaLedger(path, limit=5, now=NOW)
        with pytest.raises(ApiFootballQuotaExhaustedError):
            ledger.reserve()

    def test_quota_skip_issues_no_network_traffic(self, wh, tmp_path):
        path = tmp_path / "quota.json"
        QuotaLedger(path, limit=1, now=NOW).reserve()
        transport = FakeTransport({_injuries_payload(): ""})  # no real urls
        outcome = fetch_and_ingest(
            wh,
            feature_key="injuries",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(path, limit=1, now=NOW),
            fetch=transport,
        )
        assert transport.calls == []  # skipped BEFORE the wire
        assert outcome.status == "unavailable"
        assert any("quota-exhausted" in n for n in outcome.notes)
        assert json.loads(path.read_text())["days"]["2026-09-12"] == 1
        # Review P2-1: the skip must be observable in the warehouse
        row = wh.conn.execute(
            "SELECT source_status, value_json FROM feature_observations "
            "WHERE provider = 'api-football' AND feature_key = 'injuries' "
            "AND entity_id = ?",
            (CANONICAL_FID,),
        ).fetchone()
        assert row is not None
        assert row[0] == "unavailable"
        assert row[1] is None
        assert outcome.observations_recorded == 1

    def test_malformed_payload_fails_source_not_channel(self, wh, tmp_path):
        # Review P1: a malformed/drifted lineups payload must fail ITS
        # OWN source; the channel keeps running and the next call on
        # the same ledger still ingests cleanly.
        path = tmp_path / "quota.json"

        class SeqTransport:
            """Stateful fake: first fetch drifts, second is good."""

            def __init__(self):
                self.results = iter(
                    [
                        _lineups_payload(fixture_id="999999"),
                        _lineups_payload(),
                    ]
                )
                self.calls = []

            def __call__(self, url, headers):
                self.calls.append((url, dict(headers)))
                return next(self.results)

        transport = SeqTransport()
        bad = fetch_and_ingest(
            wh,
            feature_key="lineups",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(path, limit=10, now=NOW),
            fetch=transport,
        )
        assert bad.status == "fetch_failed"
        assert "drift" in bad.error.lower() or "fixture" in bad.error.lower()
        good = fetch_and_ingest(
            wh,
            feature_key="lineups",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(path, limit=10, now=NOW),
            fetch=transport,
        )
        assert good.status != "fetch_failed"
        assert len(transport.calls) == 2  # channel kept running
        # both calls spent quota; nothing was silently dropped
        assert json.loads(path.read_text())["days"]["2026-09-12"] == 2

    def test_default_ledger_path_is_repo_scoped(self):
        path = default_quota_ledger_path()
        assert path.name == "api_football_quota.json"
        assert "data/football" in str(path).replace("\\", "/")


# -- injuries / lineups parsing + PIT --------------------------------------


class TestIngestPayload:
    def test_injuries_parsed_and_pit_stamped(self, wh, tmp_path):
        payload = _injuries_payload()
        outcome = ingest_api_football_payload(
            wh,
            payload,
            feature_key="injuries",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
            raw_root=tmp_path / "raw",
        )
        assert outcome.status == "fresh"
        row = wh.conn.execute(
            "SELECT observed_at, fetched_at, source_status, value_json "
            "FROM feature_observations WHERE feature_key = 'injuries'"
        ).fetchone()
        observed, fetched, status, value_json = row
        # PIT: no trustworthy per-record update instant exists on this
        # endpoint, so observed_at == fetched_at (conservative).
        assert observed == fetched == "2026-09-12T10:30:00+00:00"
        assert status == "fresh"
        value = json.loads(value_json)
        assert len(value) == 2
        assert value[0]["player"] == "Player 0"
        assert value[0]["type"] == "Missing Feature"
        assert value[0]["reason"] == "Knee Injury"

    def test_empty_injuries_is_fresh_empty_list(self, wh):
        outcome = ingest_api_football_payload(
            wh,
            _injuries_payload(count=0),
            feature_key="injuries",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
        )
        assert outcome.status == "fresh"  # no known absences IS information
        row = wh.conn.execute(
            "SELECT source_status, value_json FROM feature_observations "
            "WHERE feature_key = 'injuries'"
        ).fetchone()
        assert json.loads(row[1]) == []

    def test_lineups_parsed_with_formation_and_starters(self, wh):
        outcome = ingest_api_football_payload(
            wh,
            _lineups_payload(),
            feature_key="lineups",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
        )
        assert outcome.status == "fresh"
        row = wh.conn.execute(
            "SELECT source_status, value_json, observed_at, fetched_at "
            "FROM feature_observations WHERE feature_key = 'lineups'"
        ).fetchone()
        assert row[0] == "fresh"
        value = json.loads(row[1])
        home = value["42"]
        away = value["49"]
        assert home["formation"] == "4-3-3"
        assert len(home["starters"]) == 11
        assert away["formation"] == "4-4-2"
        # PIT: decision-time availability — observed_at is the fetch
        # instant (lineups carry no provider update stamp).
        assert row[2] == row[3] == "2026-09-12T10:30:00+00:00"

    def test_lineups_unpublished_is_explicit_unavailable(self, wh):
        outcome = ingest_api_football_payload(
            wh,
            _lineups_payload(empty=True),
            feature_key="lineups",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
        )
        # near-realtime feature: not yet published ~T-40min pre-kickoff
        assert outcome.status == "unavailable"
        assert any("20-40min" in n for n in outcome.notes)
        row = wh.conn.execute(
            "SELECT source_status, value_json FROM feature_observations "
            "WHERE feature_key = 'lineups'"
        ).fetchone()
        assert row[0] == "unavailable"
        assert row[1] is None  # NEVER a fabricated empty lineup

    def test_partial_lineup_rejected_fail_closed(self, wh):
        payload = json.loads(_lineups_payload())
        payload["response"][0]["startXI"] = payload["response"][0]["startXI"][:9]
        from trader.football.providers import ProviderDataError

        with pytest.raises(ProviderDataError):
            ingest_api_football_payload(
                wh,
                json.dumps(payload),
                feature_key="lineups",
                provider_fixture_id=PROVIDER_FID,
                canonical_fixture_id=CANONICAL_FID,
                fetched_at=NOW,
            )

    def test_malformed_envelope_rejected(self, wh):
        from trader.football.providers import ProviderFetchError

        with pytest.raises(ProviderFetchError):
            ingest_api_football_payload(
                wh,
                '{"get": "injuries"}',  # no response envelope
                feature_key="injuries",
                provider_fixture_id=PROVIDER_FID,
                canonical_fixture_id=CANONICAL_FID,
                fetched_at=NOW,
            )


# -- fixture id mapping ------------------------------------------------------


class TestFixtureMapping:
    def test_alias_established_on_first_run(self, wh):
        ingest_api_football_payload(
            wh,
            _injuries_payload(),
            feature_key="injuries",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
        )
        assert (
            wh.resolve_fixture("api-football", PROVIDER_FID) == CANONICAL_FID
        )
        # schema unchanged by the api-football channel itself: the
        # Phase A alias table is reused (no provider-specific table);
        # the global version may rise via ADDITIVE migrations from
        # later phases (v5: football_feature_snapshots, #126 Phase D)
        # so pin to the live constant, not a frozen literal.
        version = wh.conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == FOOTBALL_WAREHOUSE_SCHEMA_VERSION

    def test_realias_drift_fails_closed(self, wh):
        ingest_api_football_payload(
            wh,
            _injuries_payload(),
            feature_key="injuries",
            provider_fixture_id=PROVIDER_FID,
            canonical_fixture_id=CANONICAL_FID,
            fetched_at=NOW,
        )
        with pytest.raises(ValueError):
            ingest_api_football_payload(
                wh,
                _injuries_payload(),
                feature_key="injuries",
                provider_fixture_id=PROVIDER_FID,
                canonical_fixture_id="fx-eng-1-2025-26-someone-else",
                fetched_at=NOW,
            )

    def test_payload_fixture_drift_fails_closed(self, wh):
        with pytest.raises(ApiFootballFixtureDriftError):
            ingest_api_football_payload(
                wh,
                _injuries_payload(fixture_id="999999"),
                feature_key="injuries",
                provider_fixture_id=PROVIDER_FID,
                canonical_fixture_id=CANONICAL_FID,
                fetched_at=NOW,
            )


# -- channel isolation --------------------------------------------------------


class TestChannelIsolation:
    def test_free_provider_pass_never_touches_quota_or_secrets(
        self, wh, tmp_path
    ):
        fd_csv = (
            "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR\n"
            "E0,17/08/2025,15:00,Arsenal,Chelsea,2,1,H\n"
        )
        clubelo_csv = (
            "Rank,Club,Country,Level,From,To,Elo\n"
            "1,Arsenal,ENG,1,2026-02-01,2026-03-14,1950\n"
        )
        seen_urls: list[str] = []

        def free_fetch(url: str) -> str:
            seen_urls.append(url)
            if "clubelo" in url:
                return clubelo_csv
            return fd_csv

        report = ingest_free_providers(
            wh,
            fetched_at=NOW,
            divisions=("E0",),
            raw_root=tmp_path / "raw",
            fetch=free_fetch,
        )
        assert not report.any_fetch_failed
        assert "api-football" not in report.summary()
        assert not any("api-sports" in u for u in seen_urls)
        # no quota ledger created by the free channel
        assert not (tmp_path / "quota.json").exists()
        rows = wh.conn.execute(
            "SELECT COUNT(*) FROM feature_observations "
            "WHERE provider = 'api-football'"
        ).fetchone()[0]
        assert rows == 0

    def test_orchestrator_api_channel_spend_matches_requests(
        self, wh, tmp_path
    ):
        transport = FakeTransport(
            {
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/injuries": (
                    _injuries_payload()
                ),
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/lineups": (
                    _lineups_payload()
                ),
                "https://v3.football.api-sports.io/fixtures/777/injuries": (
                    _injuries_payload("777")
                ),
                "https://v3.football.api-sports.io/fixtures/777/lineups": (
                    _lineups_payload("777")
                ),
            }
        )
        quota = tmp_path / "quota.json"
        report = ingest_api_football(
            wh,
            fixture_map=[
                (PROVIDER_FID, CANONICAL_FID),
                ("777", "fx-eng-1-2025-26-liverpool-vs-everton-league-1723"),
            ],
            fetched_at=NOW,
            api_key=FAKE_KEY,
            quota_ledger_path=quota,
            fetch=transport,
        )
        assert len(transport.calls) == 4  # 2 fixtures x 2 endpoints
        assert len(report.outcomes) == 4
        ledger = json.loads(quota.read_text())
        assert ledger["days"]["2026-09-12"] == 4  # one slot per real request

    def test_api_football_fetch_alias_parity(self):
        # direct-module import path stays the documented public surface
        assert _QuotaLedger is QuotaLedger
# ===========================================================================
# api-football alias cold-start tooling — merged from
# test_i126_phasec_alias_coldstart.py
# ===========================================================================

def _teams_payload(teams: list[tuple[int, str]]) -> str:
    return json.dumps(
        {
            "get": "teams",
            "parameters": {},
            "errors": [],
            "results": len(teams),
            "response": [
                {"team": {"id": tid, "name": name}}
                for tid, name in teams
            ],
        }
    )


def _fixtures_payload(rows: list[dict]) -> str:
    return json.dumps(
        {
            "get": "fixtures",
            "parameters": {},
            "errors": [],
            "results": len(rows),
            "response": rows,
        }
    )


def _provider_fixture(
    fid: int, home_id: int, away_id: int, date: str
) -> dict:
    return {
        "fixture": {"id": fid, "date": f"{date}T15:00:00+00:00"},
        "teams": {
            "home": {"id": home_id, "name": "Home"},
            "away": {"id": away_id, "name": "Away"},
        },
    }


# -- name normalization + matching -------------------------------------------


class TestNameMatching:
    def test_normalize_strips_case_accents_punctuation(self):
        assert coldstart.normalize_name("Atlético") == "atletico"
        assert coldstart.normalize_name("F.C. Köln") == "f c koln"
        assert coldstart.normalize_name("  Man   Utd ") == "man utd"
        assert coldstart.normalize_name("Bayern München") == "bayern munchen"

    def test_alias_group_variants_match(self):
        for pair in (
            ("Paris Saint Germain", "PSG"),
            ("Internazionale", "Inter"),
            ("Manchester United", "Man Utd"),
            ("Wolverhampton Wanderers", "Wolves"),
            ("Borussia Mönchengladbach", "Gladbach"),
        ):
            assert coldstart._score_match(pair[0], pair[1]) == 100

    def test_no_fuzzy_auto_match(self):
        # substring / token-overlap alone is BELOW the auto bar
        assert coldstart._score_match("Man City", "Manchester") == 0
        assert coldstart._score_match("Arsenal", "Arsenal Tula") == 0

    def test_match_team_unique_exact_wins(self):
        teams = [("arsenal", "Arsenal"), ("chelsea", "Chelsea")]
        match, _ = coldstart.match_team("ARSENAL", teams)
        assert match == "arsenal"

    def test_match_team_ambiguous_tie_never_guesses(self):
        # two canonical teams both normalize into the same alias group
        # ⇒ ambiguity ⇒ None (review), never a silent pick
        teams = [
            ("manchester-united", "Manchester United"),
            ("man-utd", "Man Utd"),
        ]
        match, candidates = coldstart.match_team("Man United", teams)
        assert match is None
        assert len(candidates) == 2

    def test_match_team_unmatched_returns_none(self):
        match, candidates = coldstart.match_team(
            "Real Zaragoza", [("arsenal", "Arsenal")]
        )
        assert match is None
        assert candidates == []


# -- teams cold start ----------------------------------------------------------


class TestTeamsColdstart:
    def _run(self, wh_canonical, tmp_path, transport, **kw):
        kw.setdefault("season_label", "2025-26")
        return coldstart.run_teams_coldstart(
            wh_canonical,
            now=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports",
            fetch=transport,
            **kw,
        )

    def test_auto_writes_exact_and_alias_matches(self, wh_canonical, tmp_path):
        transport = FakeTransport(
            {
                coldstart.teams_url(39, 2025): _teams_payload(
                    [
                        (42, "Arsenal"),            # exact normalized
                        (49, "Man United"),         # alias group
                        (50, "Wolves"),             # alias group
                        (51, "Noon United FC"),     # unmatched
                    ]
                ),
                coldstart.teams_url(78, 2025): _teams_payload([]),
                coldstart.teams_url(140, 2025): _teams_payload([]),
                coldstart.teams_url(135, 2025): _teams_payload([]),
                coldstart.teams_url(61, 2025): _teams_payload([]),
            }
        )
        summary = self._run(wh_canonical, tmp_path, transport)
        assert summary.status == "ok"
        assert summary.requests_made == 5  # one per big-five league
        assert summary.auto_written == 3
        assert summary.review_unmatched == 1
        assert wh_canonical.resolve_team("api-football", "42") == "arsenal"
        assert (
            wh_canonical.resolve_team("api-football", "49")
            == "manchester-united"
        )
        assert (
            wh_canonical.resolve_team("api-football", "50")
            == "wolverhampton-wanderers"
        )
        assert wh_canonical.resolve_team("api-football", "51") is None

    def test_review_report_written_json_and_md(self, wh_canonical, tmp_path):
        transport = FakeTransport(
            {
                coldstart.teams_url(lid, 2025): _teams_payload(
                    [(51, "Noon United FC")] if lid == 39 else []
                )
                for lid in (39, 78, 140, 135, 61)
            }
        )
        summary = self._run(wh_canonical, tmp_path, transport)
        report = Path(summary.report_path)
        assert report.exists()
        payload = json.loads(report.read_text())
        assert payload["teams"][0]["reason"] == "unmatched"
        assert payload["teams"][0]["provider_name"] == "Noon United FC"
        assert report.with_suffix(".md").exists()

    def test_idempotent_rerun_never_duplicates(self, wh_canonical, tmp_path):
        payloads = {
            coldstart.teams_url(lid, 2025): _teams_payload(
                [(42, "Arsenal")] if lid == 39 else []
            )
            for lid in (39, 78, 140, 135, 61)
        }
        self._run(wh_canonical, tmp_path, FakeTransport(payloads))
        second = self._run(wh_canonical, tmp_path, FakeTransport(payloads))
        assert second.auto_written == 0
        assert second.already_aliased == 1
        rows = wh_canonical.conn.execute(
            "SELECT COUNT(*) FROM team_aliases "
            "WHERE provider = 'api-football'"
        ).fetchone()[0]
        assert rows == 1

    def test_dry_run_no_network_no_writes_no_report(
        self, wh_canonical, tmp_path, capsys
    ):
        transport = FakeTransport()  # empty: any call would assert
        summary = self._run(wh_canonical, tmp_path, transport, dry_run=True)
        assert summary.status == "dry-run"
        assert transport.calls == []
        assert summary.requests_made == 0
        rows = wh_canonical.conn.execute(
            "SELECT COUNT(*) FROM team_aliases"
        ).fetchone()[0]
        assert rows == 0
        assert summary.report_path is None
        assert "[dry-run]" in capsys.readouterr().out

    def test_insufficient_budget_stops_before_network(
        self, wh_canonical, tmp_path
    ):
        quota = tmp_path / "quota.json"
        QuotaLedger(quota, limit=100, now=NOW).reserve()  # 1 spent
        transport = FakeTransport()  # any call would assert
        summary = coldstart.run_teams_coldstart(
            wh_canonical,
            now=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports",
            fetch=transport,
            tier_limit=2,  # 5 planned > min(remaining, tier) -> stop
        )
        assert summary.status == "skipped:insufficient-budget"
        assert transport.calls == []
        assert summary.requests_made == 0
        # nothing was spent by the cold start itself
        assert json.loads(quota.read_text())["days"]["2026-09-12"] == 1

    def test_missing_key_fails_closed_no_requests(self, wh_canonical, tmp_path):
        transport = FakeTransport()
        summary = coldstart.run_teams_coldstart(
            wh_canonical,
            now=NOW,
            api_key=None,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports",
            fetch=transport,
        )
        assert summary.status == "unavailable:api-key-missing"
        assert transport.calls == []

    def test_quota_reserved_per_real_request(self, wh_canonical, tmp_path):
        quota = tmp_path / "quota.json"
        transport = FakeTransport(
            {
                coldstart.teams_url(lid, 2025): _teams_payload([])
                for lid in (39, 78, 140, 135, 61)
            }
        )
        coldstart.run_teams_coldstart(
            wh_canonical, now=NOW, api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26",
        )
        assert json.loads(quota.read_text())["days"]["2026-09-12"] == 5


# -- fixture alias resolution ----------------------------------------------------


class TestFixtureColdstart:
    def _seed_aliases(self, wh_canonical):
        wh_canonical.alias_team("api-football", "42", "arsenal")
        wh_canonical.alias_team("api-football", "49", "chelsea")
        wh_canonical.alias_team("api-football", "50", "manchester-united")
        wh_canonical.alias_team("api-football", "51", "manchester-city")

    def _run(self, wh_canonical, tmp_path, transport, **kw):
        kw.setdefault("season_label", "2025-26")
        return coldstart.run_fixtures_coldstart(
            wh_canonical,
            now=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports",
            fetch=transport,
            **kw,
        )

    def test_resolves_fixture_by_team_aliases_and_date(self, wh_canonical, tmp_path):
        self._seed_aliases(wh_canonical)
        transport = FakeTransport(
            {
                coldstart.fixtures_by_date_url("2026-09-13", 39, 2025):
                _fixtures_payload(
                    [
                        _provider_fixture(1035049, 42, 49, "2026-09-13"),
                        _provider_fixture(1035050, 99, 98, "2026-09-13"),
                    ]
                ),
                coldstart.fixtures_by_date_url("2026-09-14", 39, 2025):
                _fixtures_payload(
                    [_provider_fixture(1035051, 50, 51, "2026-09-14")]
                ),
            }
        )
        # window_days=3: 09-13 & 09-14 in, 09-15 fixture out
        summary = self._run(wh_canonical, tmp_path, transport, window_days=3)
        assert summary.status == "ok"
        assert summary.requests_made == 2
        assert summary.fixtures_resolved == 2
        assert (
            wh_canonical.resolve_fixture("api-football", "1035049")
            == "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700"
        )

    def test_unresolvable_fixture_goes_to_review_not_guess(
        self, wh_canonical, tmp_path
    ):
        self._seed_aliases(wh_canonical)
        transport = FakeTransport(
            {
                coldstart.fixtures_by_date_url("2026-09-13", 39, 2025):
                _fixtures_payload(
                    # home/away ids 77/88 have no team aliases
                    [_provider_fixture(1035049, 77, 88, "2026-09-13")]
                ),
            }
        )
        # window_days=2: only the 09-13 fixture is in window
        summary = self._run(wh_canonical, tmp_path, transport, window_days=2)
        assert summary.fixtures_resolved == 0
        assert summary.fixtures_review == 1
        payload = json.loads(Path(summary.report_path).read_text())
        assert payload["fixtures"][0]["reason"] == "no-team-pair-candidate"

    def test_already_aliased_fixtures_are_skipped_idempotently(
        self, wh_canonical, tmp_path
    ):
        self._seed_aliases(wh_canonical)
        wh_canonical.alias_fixture(
            "api-football", "1035049",
            "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700",
        )
        transport = FakeTransport()  # nothing left to fetch
        summary = self._run(wh_canonical, tmp_path, transport, window_days=2)
        assert summary.status == "ok"
        assert summary.requests_made == 0
        assert summary.fixtures_resolved == 0

    def test_fixture_drift_fails_closed(self, wh_canonical, tmp_path):
        self._seed_aliases(wh_canonical)
        # establish the first mapping, then attempt a conflicting re-alias
        wh_canonical.alias_fixture(
            "api-football", "1035049",
            "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700",
        )
        with pytest.raises(ValueError):
            wh_canonical.alias_fixture(
                "api-football", "1035049",
                "fx-eng-1-2025-26-wolverhampton-wanderers-vs-arsenal-league-1702",
            )

    def test_dry_run_fixtures_no_network(self, wh_canonical, tmp_path, capsys):
        self._seed_aliases(wh_canonical)
        transport = FakeTransport()
        summary = self._run(wh_canonical, tmp_path, transport, dry_run=True)
        assert summary.status == "dry-run"
        assert transport.calls == []
        assert "[dry-run]" in capsys.readouterr().out

    def test_manual_confirmation_path_stays_authoritative(
        self, wh_canonical, tmp_path
    ):
        # P2-3: a REAL manual pair, applied non-dry-run, must land in
        # fixture_aliases before any matching (and no network needed:
        # the aliased fixture is skipped, nothing else is in window).
        self._seed_aliases(wh_canonical)
        db = tmp_path / "football.db"
        result = coldstart.main(
            [
                "fixtures",
                "--db", str(db),
                "--now", NOW,
                "--season", "2025-26",
                "--quota-ledger-path", str(tmp_path / "q.json"),
                "--report-dir", str(tmp_path / "reports"),
                "--window-days", "2",
                "--api-football-fixture",
                "1035049=fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700",
            ]
        )
        assert result == 0
        from trader.football.warehouse import FootballWarehouse

        check = FootballWarehouse.open(str(db))
        assert (
            check.resolve_fixture(
                "api-football", "1035049"
            )
            == "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700"
        )
        check.close()

    def test_dry_run_prints_notice_for_ignored_manual_pairs(
        self, wh_canonical, tmp_path, capsys
    ):
        self._seed_aliases(wh_canonical)
        result = coldstart.main(
            [
                "fixtures",
                "--db", str(tmp_path / "football.db"),
                "--now", NOW,
                "--season", "2025-26",
                "--quota-ledger-path", str(tmp_path / "q.json"),
                "--report-dir", str(tmp_path / "reports"),
                "--dry-run",
                "--team-alias", "42=arsenal",
            ]
        )
        assert result == 0
        out = capsys.readouterr().out
        assert "[dry-run] ignoring 1 team alias pair(s)" in out


# -- config sanity ---------------------------------------------------------------


class TestConfig:
    def test_big_five_league_map(self):
        assert coldstart.BIG_FIVE_LEAGUE_IDS == {
            "eng.1": 39, "ger.1": 78, "esp.1": 140,
            "ita.1": 135, "fra.1": 61,
        }

    def test_caps_below_ledger_limit(self):
        assert coldstart.COLDSTART_DAILY_CAP <= 100
        assert coldstart.COLDSTART_TIER_LIMIT <= coldstart.COLDSTART_DAILY_CAP

    def test_season_label_to_api_season(self):
        assert coldstart._season_to_api("2025-26") == 2025


# -- review round-1 regressions (P1-1 / P2-1 / P2-2 / P3-2) ---------------------


class TestReviewRound1:
    def test_alias_groups_are_pairwise_disjoint(self):
        # P2-1: a variant in two groups would silently split a club's
        # equivalence set (module import would also fail-fast).
        seen: dict[str, int] = {}
        for i, group in enumerate(coldstart.ALIAS_GROUPS):
            for variant in group:
                assert variant not in seen, (
                    f"variant {variant!r} in groups #{seen[variant]} "
                    f"and #{i}"
                )
                seen[variant] = i

    def test_season_default_derived_from_now(self):
        # P3-2: never a stale hardcoded season burning quota.
        assert (
            coldstart._default_season_label(
                "2026-09-12T10:30:00+00:00"
            ) == "2026-27"
        )
        assert (
            coldstart._default_season_label(
                "2026-03-01T10:30:00+00:00"
            ) == "2025-26"
        )
        assert (
            coldstart._default_season_label(
                "2026-07-01T00:00:00+00:00"
            ) == "2026-27"
        )

    def test_ops_spend_does_not_block_coldstart(self, wh_canonical, tmp_path):
        # P1-1: the daily cap counts ONLY cold-start's own requests;
        # 20 ops requests on the shared ledger must not starve a
        # cold-start whose own budget is untouched.
        quota = tmp_path / "quota.json"
        shared = QuotaLedger(quota, now=NOW)
        for _ in range(20):
            shared.reserve()
        transport = FakeTransport(
            {
                coldstart.teams_url(lid, 2025): _teams_payload([])
                for lid in (39, 78, 140, 135, 61)
            }
        )
        summary = coldstart.run_teams_coldstart(
            wh_canonical, now=NOW, api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26",
        )
        assert summary.status == "ok"
        assert summary.requests_made == 5
        own = json.loads(
            (tmp_path / "api_football_coldstart_quota.json").read_text()
        )
        assert own["days"]["2026-09-12"] == 5

    def test_coldstart_own_cap_blocks_second_run_same_day(
        self, wh_canonical, tmp_path
    ):
        # P1-1 converse: cold-start's own 20/day cap is enforced
        # across invocations via the own ledger.
        quota = tmp_path / "quota.json"
        own_path = tmp_path / "api_football_coldstart_quota.json"
        own = QuotaLedger(own_path, limit=20, now=NOW)
        for _ in range(20):
            own.reserve()
        transport = FakeTransport()  # any call would assert
        summary = coldstart.run_teams_coldstart(
            wh_canonical, now=NOW, api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26",
        )
        assert summary.status == "skipped:insufficient-budget"
        assert transport.calls == []

    def test_fixture_date_mismatch_is_not_a_candidate(
        self, wh_canonical, tmp_path
    ):
        # P2-2: a rescheduled/stale provider row with the right team
        # pair but the wrong kickoff date must NOT become an
        # immutable alias.
        self_aliases = wh_canonical
        self_aliases.alias_team("api-football", "42", "arsenal")
        self_aliases.alias_team("api-football", "49", "chelsea")
        transport = FakeTransport(
            {
                coldstart.fixtures_by_date_url("2026-09-13", 39, 2025):
                _fixtures_payload(
                    [
                        # right teams, WRONG date (moved to 09-20)
                        _provider_fixture(1035049, 42, 49, "2026-09-20"),
                    ]
                ),
            }
        )
        summary = coldstart.run_fixtures_coldstart(
            wh_canonical, now=NOW, api_key=FAKE_KEY,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26", window_days=2,
        )
        assert summary.fixtures_resolved == 0
        assert summary.fixtures_review == 1
        assert (
            wh_canonical.resolve_fixture("api-football", "1035049") is None
        )

    def test_reports_are_timestamped_not_daily_overwritten(
        self, wh_canonical, tmp_path
    ):
        # P2-4: same-day reruns must not overwrite the earlier report.
        quota = tmp_path / "quota.json"
        empty = FakeTransport(
            {
                coldstart.teams_url(lid, 2025): _teams_payload([])
                for lid in (39, 78, 140, 135, 61)
            }
        )
        s1 = coldstart.run_teams_coldstart(
            wh_canonical, now="2026-09-12T10:30:00+00:00", api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=empty,
            season_label="2025-26",
        )
        s2 = coldstart.run_teams_coldstart(
            wh_canonical, now="2026-09-12T14:00:00+00:00", api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=empty,
            season_label="2025-26",
        )
        assert s1.report_path != s2.report_path

    def test_midrun_quota_exhaustion_reports_partial(self, wh_canonical, tmp_path):
        # r2 P3-2: a mid-run ApiFootballQuotaExhaustedError must
        # surface as status=partial:quota-exhausted (not silent ok),
        # stop the loop (break, not continue), and burn at most one
        # own-ledger slot on the failed iteration.
        from trader.football.providers.api_football import (
            ApiFootballQuotaExhaustedError,
        )

        class HalfExhaustedTransport:
            """1st league OK, 2nd raises (simulates shared ledger
            exhausted mid-run), 3rd+ must never be called."""

            def __init__(self):
                self.calls = 0

            def __call__(self, url, headers):
                self.calls += 1
                if self.calls >= 2:
                    raise ApiFootballQuotaExhaustedError("boom")
                return _teams_payload([])

        transport = HalfExhaustedTransport()
        summary = coldstart.run_teams_coldstart(
            wh_canonical, now=NOW, api_key="k",
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26",
        )
        assert summary.status == "partial:quota-exhausted"
        assert summary.requests_made == 1
        assert summary.skipped_budget == 1
        assert transport.calls == 2  # break: third league never hit
        own = json.loads(
            (tmp_path / "api_football_coldstart_quota.json").read_text()
        )
        # own ledger: 1 success + at most 1 burned failed reserve
        assert own["days"]["2026-09-12"] in (1, 2)
