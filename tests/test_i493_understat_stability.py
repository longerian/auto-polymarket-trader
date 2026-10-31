"""Issue #493 regression tests: understat open stability + kickoff
DST-boundary evidence.

Fix 1 (P1): `fetch_understat_dates_data` passes an explicit
`--timeout` to agent-browser `open` and retries a failed open a
bounded number of times; exhaustion still fails closed.

Fix 2 (P1): the Toulouse vs Troyes Ligue 1 counter-example. The
understat naive datetime semantics (stadium-local STANDARD time,
fixed per-country offset) are CORRECT — the 25h gap is understat's
own data error (match 32010 dated 2026-10-24, one day before the
football-data settled row 25/10/2026 16:15 local = 15:15Z). The
ingest now fails closed PER FIXTURE: the drifting fixture is
skipped with an honest note; the rest of the payload still ingests
(P1 guard rails from the PR #494 review keep a SYSTEMIC drift from
ever reporting 'fresh': see TestDriftSkipGuardRails).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.football.identity import canonical_fixture_id
from trader.football.providers.base import ProviderFetchError
from trader.football.providers import understat as understat_module
from trader.football.providers.understat import (
    PROVIDER,
    _kickoff_utc,
    fetch_understat_dates_data,
    ingest_understat_league,
    DRIFT_SKIP_MAX_COUNT,
    DRIFT_SKIP_MAX_RATIO,
)
from trader.football.warehouse import FootballWarehouse

SEASON_YEAR = 2025
SEASON_LABEL = "2025-26"
NOW = "2026-10-31T01:48:00+00:00"


def _match(
    match_id: str,
    home: str,
    away: str,
    *,
    is_result: bool,
    kickoff_naive: str,
    xg: tuple[str, str] | None = None,
    goals: tuple[int, int] | None = None,
    forecast: tuple[str, str, str] | None = ("0.61", "0.22", "0.17"),
) -> dict:
    item: dict = {
        "id": match_id,
        "isResult": is_result,
        "h": {"id": "89", "title": home, "short_title": home[:3].upper()},
        "a": {"id": "90", "title": away, "short_title": away[:3].upper()},
        "datetime": kickoff_naive,
        "forecast": (
            None
            if forecast is None
            else {"w": forecast[0], "d": forecast[1], "l": forecast[2]}
        ),
        "numbers": {},
    }
    if is_result:
        item["goals"] = {"h": goals[0], "a": goals[1]}
        item["xG"] = {"h": xg[0], "a": xg[1]}
    else:
        item["goals"] = {"h": 0, "a": 0}
        item["xG"] = {"h": "0", "a": "0"}
    return item


class _FakeRunner:
    """Records argv; returns canned stdout per subcommand."""

    def __init__(self, *, open_output: str = "", eval_output: str = ""):
        self.calls: list[list[str]] = []
        self.open_output = open_output
        self.eval_output = eval_output

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(list(argv))
        if argv and argv[0] == "eval":
            return self.eval_output
        return self.open_output


# -- fix 1: open stability --------------------------------------------------


class TestOpenStability:
    def test_open_passes_explicit_timeout_flag(self):
        runner = _FakeRunner(eval_output=json.dumps([_match(
            "26748", "Arsenal", "Chelsea", is_result=False,
            kickoff_naive="2025-08-15 19:00:00",
        )]))
        fetch_understat_dates_data("EPL", SEASON_YEAR, runner=runner)
        open_call = runner.calls[0]
        assert open_call[:2] == ["open", "https://understat.com/league/EPL/2025"]
        assert "--timeout" in open_call
        assert open_call[open_call.index("--timeout") + 1] == str(
            understat_module.OPEN_TIMEOUT_MS
        )

    def test_open_failure_retried_then_recovers(self, monkeypatch):
        monkeypatch.setattr(understat_module, "OPEN_RETRY_INTERVAL_S", 0.0)
        payload_text = json.dumps([_match(
            "26748", "Arsenal", "Chelsea", is_result=False,
            kickoff_naive="2025-08-15 19:00:00",
        )])
        runner = _FakeRunner(eval_output=payload_text)
        failures = {"n": 0}

        def flaky_open(argv):
            if argv and argv[0] == "open" and failures["n"] < 2:
                failures["n"] += 1
                raise ProviderFetchError(
                    "agent-browser open exited 1: Operation timed out"
                )
            return runner(argv)

        payload = fetch_understat_dates_data("EPL", SEASON_YEAR, runner=flaky_open)
        assert json.loads(payload)[0]["id"] == "26748"
        assert failures["n"] == 2  # two timeouts, third attempt succeeded

    def test_open_failure_retry_exhaustion_fails_closed(self, monkeypatch):
        monkeypatch.setattr(understat_module, "OPEN_RETRY_INTERVAL_S", 0.0)
        runner = _FakeRunner(eval_output="[]")

        def always_fails_open(argv):
            if argv and argv[0] == "open":
                raise ProviderFetchError(
                    "agent-browser open exited 1: Operation timed out"
                )
            return runner(argv)

        with pytest.raises(ProviderFetchError, match="Operation timed out"):
            fetch_understat_dates_data("EPL", SEASON_YEAR, runner=always_fails_open)


# -- fix 2: kickoff semantics + Toulouse-Troyes counter-example --------------


class TestKickoffSemantics:
    def test_france_dst_boundary_counterexample_semantics(self):
        # Issue #493 counter-example, match 32010 Toulouse vs Troyes.
        # Understat naive datetime at the DST boundary (2026-10-25 is
        # the EU DST switch; this match sits the day before):
        # stadium-local standard time semantics still hold — the naive
        # 15:15 on 2026-10-24 canonicalizes to 14:15Z under the fixed
        # fra=+1 standard offset. The 25h gap vs the recorded
        # 2026-10-25T15:15Z is a DATE error in understat's own data,
        # NOT an offset/DST semantics error. The regression pins both
        # facts: the conversion (semantics correct) and the gap (drift
        # must be skipped, see TestDriftSkip).
        match = _match(
            "32010", "Toulouse", "Troyes", is_result=True,
            kickoff_naive="2026-10-24 15:15:00",
            xg=("0.84", "0.39"), goals=(0, 0),
        )
        assert _kickoff_utc(match, "Ligue_1") == "2026-10-24T14:15:00+00:00"

    def test_post_dst_switch_ligue_1_match(self):
        # Same payload, a match AFTER the 2026-10-25 DST switch:
        # naive is still standard time (CET), one hour ahead of UTC.
        match = _match(
            "32011", "Paris Saint Germain", "Lyon", is_result=True,
            kickoff_naive="2026-10-25 19:45:00",
            xg=("2.5", "1.0"), goals=(2, 1),
        )
        assert _kickoff_utc(match, "Ligue_1") == "2026-10-25T18:45:00+00:00"

    def test_england_standard_time_equals_utc(self):
        match = _match(
            "26748", "Arsenal", "Chelsea", is_result=False,
            kickoff_naive="2025-08-15 19:00:00",
        )
        assert _kickoff_utc(match, "EPL") == "2025-08-15T19:00:00+00:00"


@pytest.fixture()
def wh_fra_universe(tmp_path: Path) -> FootballWarehouse:
    """Warehouse with the football-data alias universe for the two
    Ligue 1 teams in the counter-example."""
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    for name, team_id in (
        ("Toulouse", "toulouse"),
        ("Troyes", "troyes"),
        ("Lens", "lens"),
        ("Paris FC", "paris-fc"),
    ):
        warehouse.upsert_team(team_id, name, "fra", now=NOW)
        warehouse.alias_team("football-data", name, team_id)
    yield warehouse
    warehouse.close()


class TestDriftSkip:
    def test_drifting_fixture_skipped_rest_still_ingests(self, wh_fra_universe):
        # Simulate the production sequence: a FIRST ingest that agrees
        # with football-data (kickoff 2026-10-25T15:15Z — the value
        # football-data recorded at 2026-10-25), then a later payload
        # (understat's erroneous 10-24 15:15 naive date) at the SAME
        # acquisition instant family must be skipped per fixture.
        args = dict(
            league="Ligue_1",
            season_year=2026,
            fetched_at=NOW,
            now=NOW,
            raw_root=None,
        )
        # First ingest: two matches, understat naive datetimes that
        # convert to the same UTC as football-data's recorded rows.
        good_payload = json.dumps([
            _match(
                "32010", "Toulouse", "Troyes", is_result=True,
                # naive 2026-10-25 16:15 local standard? No: recorded
                # football-data value is 15:15Z, so the agreeing naive
                # standard-time stamp is 16:15 (+1 offset).
                kickoff_naive="2026-10-25 16:15:00",
                xg=("0.84", "0.39"), goals=(0, 0),
            ),
            _match(
                "32006", "Lens", "Paris FC", is_result=True,
                kickoff_naive="2026-10-24 18:45:00",
                xg=("1.2", "0.8"), goals=(1, 1),
            ),
        ])
        first = ingest_understat_league(wh_fra_universe, good_payload, **args)
        assert first.status == "fresh"
        assert first.fixtures_written == 2

        # Second ingest at a LATER acquisition instant carries
        # understat's erroneous 10-24 date for 32010 — one day off vs
        # the recorded kickoff. Re-ingesting with a NEW fetched_at
        # would normally append a revision; the drift guard in
        # upsert_fixture only fires at the same acquisition instant,
        # so exercise the drift path directly: re-ingest identical
        # fetched_at bytes that disagree.
        bad_payload = json.dumps([
            _match(
                "32010", "Toulouse", "Troyes", is_result=True,
                kickoff_naive="2026-10-24 15:15:00",
                xg=("0.84", "0.39"), goals=(0, 0),
            ),
            _match(
                "32006", "Lens", "Paris FC", is_result=True,
                kickoff_naive="2026-10-24 18:45:00",
                xg=("1.2", "0.8"), goals=(1, 1),
            ),
        ])
        second = ingest_understat_league(wh_fra_universe, bad_payload, **args)
        # the drifting fixture is skipped, the agreeing one counted
        assert second.fixtures_written == 1
        assert any("kickoff drift" in n and "32010" in n for n in second.notes)
        # nothing fabricated: no rewrite of the recorded kickoff
        fx = canonical_fixture_id(
            "fra.1", "toulouse", "troyes",
            season="2026-27", occurrence_key="league",
        )
        assert wh_fra_universe.get_fixture(fx)["kickoff_at"] == (
            "2026-10-25T15:15:00+00:00"
        )


# -- PR #494 review P1: drift-skip quantity guard rails ---------------------


class TestDriftSkipGuardRails:
    """A SYSTEMIC drift (many per-fixture skips) must never surface as
    status='fresh' with fixtures_written=0 — the review's scaled-up
    #493 scenario (whole-league date drift, all 380 fixtures skipped,
    source still reported fresh downstream)."""

    def test_bulk_drift_degrades_to_fetch_failed(self, wh_fra_universe):
        # > DRIFT_SKIP_MAX_COUNT absolute skips degrade the outcome.
        args = dict(
            league="Ligue_1", season_year=2026,
            fetched_at=NOW, now=NOW, raw_root=None,
        )
        good = json.dumps([
            _match("32010", "Toulouse", "Troyes", is_result=True,
                   kickoff_naive="2026-10-25 16:15:00",
                   xg=("0.84", "0.39"), goals=(0, 0)),
            _match("32006", "Lens", "Paris FC", is_result=True,
                   kickoff_naive="2026-10-24 18:45:00",
                   xg=("1.2", "0.8"), goals=(1, 1)),
        ])
        first = ingest_understat_league(wh_fra_universe, good, **args)
        assert first.status == "fresh"
        # second ingest: BOTH fixtures now drift (count 2 <= 10 but the
        # league writes ZERO fixtures) — the zero-write rail fires.
        bad = json.dumps([
            _match("32010", "Toulouse", "Troyes", is_result=True,
                   kickoff_naive="2026-10-24 15:15:00",
                   xg=("0.84", "0.39"), goals=(0, 0)),
            _match("32006", "Lens", "Paris FC", is_result=True,
                   kickoff_naive="2026-10-23 18:45:00",
                   xg=("1.2", "0.8"), goals=(1, 1)),
        ])
        second = ingest_understat_league(wh_fra_universe, bad, **args)
        assert second.fixtures_written == 0
        assert second.status == "fetch_failed"
        assert "kickoff drift" in (second.error or "")
        assert "systemic" in (second.error or "")

    def test_ratio_rail_degrades_independent_of_count(
        self, wh_fra_universe, monkeypatch
    ):
        # drift share > DRIFT_SKIP_MAX_RATIO degrades even when the
        # absolute count stays under DRIFT_SKIP_MAX_COUNT: 2 drift
        # skips out of 4 payload entries = 50% >> 5%.
        monkeypatch.setattr(
            understat_module, "DRIFT_SKIP_MAX_COUNT", 1_000
        )
        args = dict(
            league="Ligue_1", season_year=2026,
            fetched_at=NOW, now=NOW, raw_root=None,
        )
        good = json.dumps([
            _match("32010", "Toulouse", "Troyes", is_result=True,
                   kickoff_naive="2026-10-25 16:15:00",
                   xg=("0.84", "0.39"), goals=(0, 0)),
            _match("32006", "Lens", "Paris FC", is_result=True,
                   kickoff_naive="2026-10-24 18:45:00",
                   xg=("1.2", "0.8"), goals=(1, 1)),
        ] * 2)
        ingest_understat_league(wh_fra_universe, good, **args)
        bad = json.dumps([
            _match("32010", "Toulouse", "Troyes", is_result=True,
                   kickoff_naive="2026-10-24 15:15:00",
                   xg=("0.84", "0.39"), goals=(0, 0)),
            _match("32006", "Lens", "Paris FC", is_result=True,
                   kickoff_naive="2026-10-24 18:45:00",
                   xg=("1.2", "0.8"), goals=(1, 1)),
        ] * 2)
        outcome = ingest_understat_league(wh_fra_universe, bad, **args)
        # 2/4 = 50% > 5% ratio rail, count 2 well under the (patched)
        # 1000 absolute rail: degradation came from the RATIO alone.
        assert outcome.status == "fetch_failed"
        assert "kickoff drift skipped 2/4" in (outcome.error or "")

    def test_isolated_drift_stays_fresh(
        self, wh_fra_universe, monkeypatch
    ):
        # below every rail (count, ratio AND with at least one fixture
        # written) the honest per-fixture skip keeps status='fresh' —
        # the single-fixture #493 data error is not a source failure.
        monkeypatch.setattr(
            understat_module, "DRIFT_SKIP_MAX_RATIO", 1.0
        )
        args = dict(
            league="Ligue_1", season_year=2026,
            fetched_at=NOW, now=NOW, raw_root=None,
        )
        good = json.dumps([
            _match("32010", "Toulouse", "Troyes", is_result=True,
                   kickoff_naive="2026-10-25 16:15:00",
                   xg=("0.84", "0.39"), goals=(0, 0)),
            _match("32006", "Lens", "Paris FC", is_result=True,
                   kickoff_naive="2026-10-24 18:45:00",
                   xg=("1.2", "0.8"), goals=(1, 1)),
        ])
        ingest_understat_league(wh_fra_universe, good, **args)
        bad = json.dumps([
            _match("32010", "Toulouse", "Troyes", is_result=True,
                   kickoff_naive="2026-10-24 15:15:00",
                   xg=("0.84", "0.39"), goals=(0, 0)),
            _match("32006", "Lens", "Paris FC", is_result=True,
                   kickoff_naive="2026-10-24 18:45:00",
                   xg=("1.2", "0.8"), goals=(1, 1)),
        ])
        outcome = ingest_understat_league(wh_fra_universe, bad, **args)
        assert outcome.fixtures_written == 1
        assert outcome.status == "fresh"
        assert outcome.error is None
        assert any("kickoff drift" in n and "32010" in n for n in outcome.notes)

    def test_constants_documented_basis(self):
        # pin the rails so a silent retune needs a visible diff
        assert DRIFT_SKIP_MAX_COUNT == 10
        assert DRIFT_SKIP_MAX_RATIO == 0.05


# -- PR #494 review P2: production cross-provider drift sequence -------------


class TestProductionDriftSequence:
    """The real #493 path: football-data (fixtures feed) writes the
    kickoff at acquisition instant T, then understat ingests the SAME
    fixture at the SAME instant T carrying a contradicting kickoff.
    TestDriftSkip simulates this with two understat ingests; this test
    drives the two actual adapters in the production order."""

    def test_fd_first_understat_second_same_instant(
        self, wh_fra_universe, tmp_path
    ):
        from trader.football.providers.football_data_fixtures import (
            ingest_football_data_fixtures,
        )

        run_at = "2026-10-25T16:00:00+00:00"
        # football-data fixtures.csv row: 25/10/2026 16:15 Paris wall
        # (CET, DST already ended) = 15:15Z — the settled truth.
        csv_text = (
            "Div,Date,Time,HomeTeam,AwayTeam\n"
            "F1,25/10/2026,16:15,Toulouse,Troyes\n"
        )
        fd = ingest_football_data_fixtures(
            wh_fra_universe, csv_text,
            season_label="2026-27", fetched_at=run_at, now=NOW,
            raw_root=None,
        )
        assert fd.status == "fresh"
        assert fd.fixtures_written == 1
        fx = canonical_fixture_id(
            "fra.1", "toulouse", "troyes",
            season="2026-27", occurrence_key="league",
        )
        assert wh_fra_universe.get_fixture(fx)["kickoff_at"] == (
            "2026-10-25T15:15:00+00:00"
        )

        # understat, same orchestrator run (same acquisition instant),
        # carrying its erroneous one-day-early date for match 32010:
        # naive 2026-10-24 15:15 standard time = 14:15Z != 15:15Z.
        payload = json.dumps([
            _match("32010", "Toulouse", "Troyes", is_result=True,
                   kickoff_naive="2026-10-24 15:15:00",
                   xg=("0.84", "0.39"), goals=(0, 0)),
        ])
        outcome = ingest_understat_league(
            wh_fra_universe, payload,
            league="Ligue_1", season_year=2026,
            fetched_at=run_at, now=NOW, raw_root=None,
        )
        # per-fixture fail-closed skip + zero-write guard degradation
        assert outcome.fixtures_written == 0
        assert outcome.status == "fetch_failed"
        assert "kickoff drift" in (outcome.error or "")
        # the football-data kickoff was never rewritten
        assert wh_fra_universe.get_fixture(fx)["kickoff_at"] == (
            "2026-10-25T15:15:00+00:00"
        )
