"""Issue #126 Phase C: API-Football alias cold-start tooling tests.

Hermetic — NO network, NO real key, NO quota spend: every transport
is an injected fake receiving (url, headers), mirroring the FakeTransport
convention in test_i126_phasec_api_football.py.

Locks the cold-start contract:

- normalized-name matching: accents/diacritics/punctuation/case; the
  curated alias variant table ("PSG", "Inter"/"Internazionale",
  "Man United"/"Manchester Utd", ...);
- confidence bar: ONLY unique exact/alias-group matches auto-write;
  ambiguous ties and unmatched provider teams land in a review report
  (JSON + markdown) — never silently guessed;
- quota discipline: check-and-reserve before every request; a run
  that cannot complete inside (daily_cap, tier_limit) stops cleanly
  BEFORE any network traffic; dry-run performs no writes and no
  network at all;
- idempotency: re-running never duplicates aliases (PK provider +
  provider_team_id; upsert-or-verify, drift fails closed);
- fixture alias resolution: team aliases + kickoff date + league
  resolve api-football fixture ids; exactly-one candidate wins;
  zero/multiple candidates go to review; the manual confirmation
  path (--api-football-fixture) stays authoritative.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from trader.football.providers.api_football import (
    ApiFootballQuotaExhaustedError,
    QuotaLedger,
)
from trader.football.warehouse import FootballWarehouse

_REPO = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "api_football_alias_coldstart",
    _REPO / "scripts" / "api_football_alias_coldstart.py",
)
coldstart = importlib.util.module_from_spec(_SPEC)
sys.modules["api_football_alias_coldstart"] = coldstart
_SPEC.loader.exec_module(coldstart)

NOW = "2026-09-12T10:30:00+00:00"
FAKE_KEY = "test-only-key-never-real"


@pytest.fixture(autouse=True)
def _no_real_key(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    _seed(warehouse)
    yield warehouse
    warehouse.close()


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
    def _run(self, wh, tmp_path, transport, **kw):
        kw.setdefault("season_label", "2025-26")
        return coldstart.run_teams_coldstart(
            wh,
            now=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports",
            fetch=transport,
            **kw,
        )

    def test_auto_writes_exact_and_alias_matches(self, wh, tmp_path):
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
        summary = self._run(wh, tmp_path, transport)
        assert summary.status == "ok"
        assert summary.requests_made == 5  # one per big-five league
        assert summary.auto_written == 3
        assert summary.review_unmatched == 1
        assert wh.resolve_team("api-football", "42") == "arsenal"
        assert wh.resolve_team("api-football", "49") == "manchester-united"
        assert wh.resolve_team("api-football", "50") == "wolverhampton-wanderers"
        assert wh.resolve_team("api-football", "51") is None

    def test_review_report_written_json_and_md(self, wh, tmp_path):
        transport = FakeTransport(
            {
                coldstart.teams_url(lid, 2025): _teams_payload(
                    [(51, "Noon United FC")] if lid == 39 else []
                )
                for lid in (39, 78, 140, 135, 61)
            }
        )
        summary = self._run(wh, tmp_path, transport)
        report = Path(summary.report_path)
        assert report.exists()
        payload = json.loads(report.read_text())
        assert payload["teams"][0]["reason"] == "unmatched"
        assert payload["teams"][0]["provider_name"] == "Noon United FC"
        assert report.with_suffix(".md").exists()

    def test_idempotent_rerun_never_duplicates(self, wh, tmp_path):
        payloads = {
            coldstart.teams_url(lid, 2025): _teams_payload(
                [(42, "Arsenal")] if lid == 39 else []
            )
            for lid in (39, 78, 140, 135, 61)
        }
        self._run(wh, tmp_path, FakeTransport(payloads))
        second = self._run(wh, tmp_path, FakeTransport(payloads))
        assert second.auto_written == 0
        assert second.already_aliased == 1
        rows = wh.conn.execute(
            "SELECT COUNT(*) FROM team_aliases "
            "WHERE provider = 'api-football'"
        ).fetchone()[0]
        assert rows == 1

    def test_dry_run_no_network_no_writes_no_report(
        self, wh, tmp_path, capsys
    ):
        transport = FakeTransport()  # empty: any call would assert
        summary = self._run(wh, tmp_path, transport, dry_run=True)
        assert summary.status == "dry-run"
        assert transport.calls == []
        assert summary.requests_made == 0
        rows = wh.conn.execute(
            "SELECT COUNT(*) FROM team_aliases"
        ).fetchone()[0]
        assert rows == 0
        assert summary.report_path is None
        assert "[dry-run]" in capsys.readouterr().out

    def test_insufficient_budget_stops_before_network(
        self, wh, tmp_path
    ):
        quota = tmp_path / "quota.json"
        QuotaLedger(quota, limit=100, now=NOW).reserve()  # 1 spent
        transport = FakeTransport()  # any call would assert
        summary = coldstart.run_teams_coldstart(
            wh,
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

    def test_missing_key_fails_closed_no_requests(self, wh, tmp_path):
        transport = FakeTransport()
        summary = coldstart.run_teams_coldstart(
            wh,
            now=NOW,
            api_key=None,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports",
            fetch=transport,
        )
        assert summary.status == "unavailable:api-key-missing"
        assert transport.calls == []

    def test_quota_reserved_per_real_request(self, wh, tmp_path):
        quota = tmp_path / "quota.json"
        transport = FakeTransport(
            {
                coldstart.teams_url(lid, 2025): _teams_payload([])
                for lid in (39, 78, 140, 135, 61)
            }
        )
        coldstart.run_teams_coldstart(
            wh, now=NOW, api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26",
        )
        assert json.loads(quota.read_text())["days"]["2026-09-12"] == 5


# -- fixture alias resolution ----------------------------------------------------


class TestFixtureColdstart:
    def _seed_aliases(self, wh):
        wh.alias_team("api-football", "42", "arsenal")
        wh.alias_team("api-football", "49", "chelsea")
        wh.alias_team("api-football", "50", "manchester-united")
        wh.alias_team("api-football", "51", "manchester-city")

    def _run(self, wh, tmp_path, transport, **kw):
        kw.setdefault("season_label", "2025-26")
        return coldstart.run_fixtures_coldstart(
            wh,
            now=NOW,
            api_key=FAKE_KEY,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports",
            fetch=transport,
            **kw,
        )

    def test_resolves_fixture_by_team_aliases_and_date(self, wh, tmp_path):
        self._seed_aliases(wh)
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
        summary = self._run(wh, tmp_path, transport, window_days=3)
        assert summary.status == "ok"
        assert summary.requests_made == 2
        assert summary.fixtures_resolved == 2
        assert (
            wh.resolve_fixture("api-football", "1035049")
            == "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700"
        )

    def test_unresolvable_fixture_goes_to_review_not_guess(
        self, wh, tmp_path
    ):
        self._seed_aliases(wh)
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
        summary = self._run(wh, tmp_path, transport, window_days=2)
        assert summary.fixtures_resolved == 0
        assert summary.fixtures_review == 1
        payload = json.loads(Path(summary.report_path).read_text())
        assert payload["fixtures"][0]["reason"] == "no-team-pair-candidate"

    def test_already_aliased_fixtures_are_skipped_idempotently(
        self, wh, tmp_path
    ):
        self._seed_aliases(wh)
        wh.alias_fixture(
            "api-football", "1035049",
            "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700",
        )
        transport = FakeTransport()  # nothing left to fetch
        summary = self._run(wh, tmp_path, transport, window_days=2)
        assert summary.status == "ok"
        assert summary.requests_made == 0
        assert summary.fixtures_resolved == 0

    def test_fixture_drift_fails_closed(self, wh, tmp_path):
        self._seed_aliases(wh)
        # establish the first mapping, then attempt a conflicting re-alias
        wh.alias_fixture(
            "api-football", "1035049",
            "fx-eng-1-2025-26-arsenal-vs-chelsea-league-1700",
        )
        with pytest.raises(ValueError):
            wh.alias_fixture(
                "api-football", "1035049",
                "fx-eng-1-2025-26-wolverhampton-wanderers-vs-arsenal-league-1702",
            )

    def test_dry_run_fixtures_no_network(self, wh, tmp_path, capsys):
        self._seed_aliases(wh)
        transport = FakeTransport()
        summary = self._run(wh, tmp_path, transport, dry_run=True)
        assert summary.status == "dry-run"
        assert transport.calls == []
        assert "[dry-run]" in capsys.readouterr().out

    def test_manual_confirmation_path_stays_authoritative(
        self, wh, tmp_path
    ):
        # P2-3: a REAL manual pair, applied non-dry-run, must land in
        # fixture_aliases before any matching (and no network needed:
        # the aliased fixture is skipped, nothing else is in window).
        self._seed_aliases(wh)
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
        self, wh, tmp_path, capsys
    ):
        self._seed_aliases(wh)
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

    def test_ops_spend_does_not_block_coldstart(self, wh, tmp_path):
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
            wh, now=NOW, api_key=FAKE_KEY,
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
        self, wh, tmp_path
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
            wh, now=NOW, api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26",
        )
        assert summary.status == "skipped:insufficient-budget"
        assert transport.calls == []

    def test_fixture_date_mismatch_is_not_a_candidate(
        self, wh, tmp_path
    ):
        # P2-2: a rescheduled/stale provider row with the right team
        # pair but the wrong kickoff date must NOT become an
        # immutable alias.
        self_aliases = wh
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
            wh, now=NOW, api_key=FAKE_KEY,
            ledger=QuotaLedger(tmp_path / "quota.json", now=NOW),
            report_dir=tmp_path / "reports", fetch=transport,
            season_label="2025-26", window_days=2,
        )
        assert summary.fixtures_resolved == 0
        assert summary.fixtures_review == 1
        assert (
            wh.resolve_fixture("api-football", "1035049") is None
        )

    def test_reports_are_timestamped_not_daily_overwritten(
        self, wh, tmp_path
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
            wh, now="2026-09-12T10:30:00+00:00", api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=empty,
            season_label="2025-26",
        )
        s2 = coldstart.run_teams_coldstart(
            wh, now="2026-09-12T14:00:00+00:00", api_key=FAKE_KEY,
            ledger=QuotaLedger(quota, now=NOW),
            report_dir=tmp_path / "reports", fetch=empty,
            season_label="2025-26",
        )
        assert s1.report_path != s2.report_path

    def test_midrun_quota_exhaustion_reports_partial(self, wh, tmp_path):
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
            wh, now=NOW, api_key="k",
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
