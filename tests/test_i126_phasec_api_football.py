"""Issue #126 Phase C: secret-safe API-Football provider tests.

Hermetic — NO network, NO real key: every transport is an injected
fake that receives (url, headers); CI must stay green with zero
``API_FOOTBALL_KEY`` in the environment and zero quota spend.

Locks the Phase C contract:

- secret resolution fail-closed (missing key -> refuse to start, no
  request issued, no default-key path);
- persistent UTC-day quota ledger: counting, fail-closed skip BEFORE
  network traffic, day-boundary rolling, bounded retention, corrupt
  ledger fails closed;
- injuries / lineups parsing + PIT stamping (observed_at =
  fetched_at; lineups near-realtime availability semantics);
- provider fixture id <-> canonical fixture id mapping: established
  on first run, immutable, drift fails closed;
- the secret-safe channel never mixes into the free-provider path
  (and vice versa).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.football.providers import (
    ApiFootballFixtureDriftError,
    ApiFootballIngestReport,
    ApiFootballQuotaExhaustedError,
    ApiFootballSecretMissingError,
    ingest_api_football,
    ingest_free_providers,
    QuotaLedger,
    resolve_api_key,
)
from trader.football.providers.api_football import (
    QuotaLedger as _QuotaLedger,  # direct-module alias parity check
    api_football_fetch,
    default_quota_ledger_path,
    fetch_and_ingest,
    ingest_api_football_payload,
)
from trader.football.warehouse import (
    FOOTBALL_WAREHOUSE_SCHEMA_VERSION,
    FootballWarehouse,
)

NOW = "2026-09-12T10:30:00+00:00"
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
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/injuries": _injuries_payload(),
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/lineups": _lineups_payload(),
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
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/injuries": _injuries_payload(),
                f"https://v3.football.api-sports.io/fixtures/{PROVIDER_FID}/lineups": _lineups_payload(),
                "https://v3.football.api-sports.io/fixtures/777/injuries": _injuries_payload("777"),
                "https://v3.football.api-sports.io/fixtures/777/lineups": _lineups_payload("777"),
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
