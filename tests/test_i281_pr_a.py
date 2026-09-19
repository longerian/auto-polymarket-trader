"""Issue #281 PR-A regression tests (report/observation side only).

Covers the three PR-A slices with zero decision-path risk:

1. ``pre_wiring_unrecoverable`` cohort marking in the Gate-0 audit —
   decisions earlier than ``WIRING_EPOCH`` (PR #275 merge f43074e,
   2026-09-18) are structurally unrecoverable history and are counted
   separately from post-wiring ``no_bundle_evidence`` true gaps, so
   the accumulable sample base is not diluted.
2. ``fixture_unresolved`` diagnostic enhancement — the fail-closed
   wiring result now carries the RAW market display-name pair in a
   new additive ``detail`` block (existing fields byte-compatible).
3. team_aliases add-only patch — new variants observed in production
   candidates resolve; existing variants keep resolving (no
   modification/removal of prior entries).
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from trader.football.research_wiring import (
    BUILD_FAILED_PREFIX,
    build_candidate_feature_snapshot,
)
from trader.football.team_aliases import resolve_display_team
from trader.four_gates import (
    COHORT_GATE0_FAILED,
    COHORT_GATE0_OK,
    GATE0_REASON_PRE_WIRING,
    WIRING_EPOCH,
    ForecastSample,
    Gate0Record,
    PaperRow,
    build_v2_scorecard,
    is_pre_wiring,
    render_markdown,
)

# -- 1. pre_wiring_unrecoverable cohort --------------------------------------


class TestIsPreWiring:
    def test_one_second_before_epoch_is_pre_wiring(self) -> None:
        ts = (WIRING_EPOCH - timedelta(seconds=1)).isoformat()
        assert is_pre_wiring(ts) is True

    def test_epoch_exact_is_post_wiring(self) -> None:
        # boundary: a decision AT the merge instant had the wiring
        assert is_pre_wiring(WIRING_EPOCH.isoformat()) is False

    def test_after_epoch_is_post_wiring(self) -> None:
        ts = (WIRING_EPOCH + timedelta(seconds=1)).isoformat()
        assert is_pre_wiring(ts) is False

    def test_naive_timestamps_are_refused_not_tz_assumed(self) -> None:
        # issue #281 review P2: assuming the epoch tz (+08) would
        # misclassify naive-UTC inputs within ±8h of the epoch; naive
        # timestamps fall to the stricter post-wiring true-gap cohort
        # — both well before and well after the epoch.
        assert is_pre_wiring("2026-09-01T00:00:00") is False
        assert is_pre_wiring("2026-09-19T00:00:00") is False

    def test_explicit_tz_offsets_classify_correctly(self) -> None:
        # tz-aware UTC vs +08 representations of the same instant
        assert is_pre_wiring("2026-09-01T00:00:00+00:00") is True
        assert is_pre_wiring("2026-09-19T00:00:00+00:00") is False
        # same wall-clock, different offsets, same verdicts
        assert is_pre_wiring("2026-09-01T08:00:00+08:00") is True

    def test_unparseable_or_empty_is_post_wiring(self) -> None:
        # honest default: the stricter true-gap cohort, never a silent
        # escape into the unrecoverable bucket
        assert is_pre_wiring("not-a-timestamp") is False
        assert is_pre_wiring("") is False


def _sample(market_id: str, decision_ts: str) -> ForecastSample:
    p = {"home": 0.5, "draw": 0.25, "away": 0.25}
    q = {"home": 0.4, "draw": 0.3, "away": 0.3}
    return ForecastSample(
        market_id=market_id,
        lineage_key=f"x:{market_id}",
        decision_ts=decision_ts,
        settled_at="2026-09-20T00:00:00+00:00",
        p_raw=p,
        p_calibrated=dict(p),
        q_mid=q,
        outcome="home",
    )


PRE_TS = (WIRING_EPOCH - timedelta(days=1)).isoformat()
POST_TS = (WIRING_EPOCH + timedelta(days=1)).isoformat()


class TestCohortSplit:
    def test_pre_and_post_wiring_gaps_counted_separately(self) -> None:
        samples = [_sample("pre1", PRE_TS), _sample("post1", POST_TS)]
        card = build_v2_scorecard(
            label="V2-test",
            forecast_samples=samples,
            paper_rows=[PaperRow("pre1", 1.0, 0.5), PaperRow("post1", 1.0, 0.5)],
            gate0_records={},
        )
        failed = card["cohorts"][COHORT_GATE0_FAILED]
        assert failed["sample_count"] == 2
        assert failed["pre_wiring_unrecoverable_count"] == 1
        assert failed["post_wiring_evidence_gap_count"] == 1
        # ok cohort untouched
        assert card["cohorts"][COHORT_GATE0_OK]["sample_count"] == 0

    def test_audit_summary_carries_cohort_note_and_base(self) -> None:
        samples = [_sample(f"m{i}", PRE_TS) for i in range(3)]
        samples.append(_sample("post0", POST_TS))
        card = build_v2_scorecard(
            label="V2-test",
            forecast_samples=samples,
            paper_rows=[],
            gate0_records={},
        )
        audit = card["gate0_audit"]
        pre = audit[GATE0_REASON_PRE_WIRING]
        assert pre["count"] == 3
        assert pre["wiring_epoch"] == WIRING_EPOCH.isoformat()
        assert "PR #275" in pre["wiring_ref"]
        # 4 lineages audited − 3 pre-wiring = 1 accumulable
        assert audit["accumulable_lineage_base"] == 1

    def test_pre_wiring_lineage_with_evidence_is_not_marked(self) -> None:
        # a pre-wiring decision that DOES have a bundle (e.g. backfill
        # / canary) stays in the ok cohort — the cohort split only
        # partitions the FAILED cohort
        s = _sample("ok1", PRE_TS)
        card = build_v2_scorecard(
            label="V2-test",
            forecast_samples=[s],
            paper_rows=[],
            gate0_records={
                "ok1": Gate0Record(
                    status="ok", capture_level="exact",
                    feature_build_status="ok",
                )
            },
        )
        assert card["cohorts"][COHORT_GATE0_OK]["sample_count"] == 1
        assert (
            card["cohorts"][COHORT_GATE0_FAILED][
                "pre_wiring_unrecoverable_count"
            ]
            == 0
        )

    def test_markdown_renders_pre_wiring_cohort(self) -> None:
        samples = [_sample("pre1", PRE_TS), _sample("post1", POST_TS)]
        card = build_v2_scorecard(
            label="V2-test",
            forecast_samples=samples,
            paper_rows=[],
            gate0_records={},
        )
        md = render_markdown([card])
        assert "pre-wiring unrecoverable cohort" in md
        assert WIRING_EPOCH.isoformat() in md
        assert "accumulable" in md

    def test_field_equal_duplicate_samples_counted_once_each(self) -> None:
        # issue #281 review P3-1: partitioning is identity-based (id
        # sets); field-equal DISTINCT samples must not leak between
        # cohorts nor collapse into one another.
        dup1 = _sample("dup", PRE_TS)
        dup2 = _sample("dup", PRE_TS)  # field-equal, distinct object
        ok = _sample("ok1", PRE_TS)
        card = build_v2_scorecard(
            label="V2-test",
            forecast_samples=[dup1, dup2, ok],
            paper_rows=[],
            gate0_records={
                "dup": Gate0Record(
                    status="ok", capture_level="exact",
                    feature_build_status="ok",
                )
            },
        )
        assert card["cohorts"][COHORT_GATE0_OK]["sample_count"] == 2
        failed = card["cohorts"][COHORT_GATE0_FAILED]
        assert failed["sample_count"] == 1
        assert failed["pre_wiring_unrecoverable_count"] == 1

    def test_boundary_second_split(self) -> None:
        before = (WIRING_EPOCH - timedelta(seconds=1)).isoformat()
        after = (WIRING_EPOCH + timedelta(seconds=1)).isoformat()
        samples = [_sample("b", before), _sample("a", after)]
        card = build_v2_scorecard(
            label="V2-test",
            forecast_samples=samples,
            paper_rows=[],
            gate0_records={},
        )
        failed = card["cohorts"][COHORT_GATE0_FAILED]
        assert failed["pre_wiring_unrecoverable_count"] == 1
        assert failed["post_wiring_evidence_gap_count"] == 1


# -- 2. fixture_unresolved diagnostics ----------------------------------------


class _Candidate:
    def __init__(self, home: str, away: str, kickoff: str) -> None:
        self.home_team = home
        self.away_team = away
        self.kickoff_utc = datetime.fromisoformat(kickoff)


class _Rows:
    @staticmethod
    def fetchone():
        return None

    @staticmethod
    def fetchall():
        return []


class _Warehouse:
    """Minimal warehouse double: no teams table content → every name
    resolves fail-closed via team_unresolved (LookupError)."""

    class conn:  # noqa: N801 — mirrors duck-typed attribute access
        @staticmethod
        def execute(*_a, **_k):
            return _Rows()

    def close(self) -> None:  # pragma: no cover - not used
        pass


class TestFailureDetailDiagnostics:
    def test_failure_detail_carries_raw_name_pair(self) -> None:
        now = datetime.fromisoformat("2026-09-19T00:00:00+00:00")
        wiring = build_candidate_feature_snapshot(
            _Warehouse(),
            _Candidate("Atlético San Luis", "Pumas de la UNAM",
                       "2026-09-20T00:00:00+00:00"),
            now=now,
        )
        # existing fields byte-compatible
        assert wiring["status"].startswith(BUILD_FAILED_PREFIX)
        assert wiring["regime"] == "B"
        assert wiring["input_ref"] is None
        assert wiring["feature_snapshot"] is None
        # new additive detail block with the raw pair
        detail = wiring["detail"]
        assert detail["raw_home"] == "Atlético San Luis"
        assert detail["raw_away"] == "Pumas de la UNAM"
        assert detail["kickoff_utc"] == datetime.fromisoformat(
            "2026-09-20T00:00:00+00:00"
        )
        assert isinstance(detail["message"], str)

    def test_failure_detail_stable_when_candidate_missing(self) -> None:
        # issue #281 review P3-3: early failures (candidate=None) must
        # still produce a stable, triageable detail block.
        from trader.football.research_wiring import _failed

        result = _failed("fixture_unresolved")
        detail = result["detail"]
        assert detail == {
            "raw_home": None,
            "raw_away": None,
            "kickoff_utc": None,
            "message": None,
        }
        assert result["status"] == f"{BUILD_FAILED_PREFIX}fixture_unresolved"
        assert result["feature_snapshot"] is None

    def test_no_warehouse_fixture_message_includes_raw_names(self) -> None:
        from trader.football.research_wiring import (
            resolve_fixture_for_candidate,
        )

        class _TeamsRows:
            @staticmethod
            def fetchone():
                return None

            @staticmethod
            def fetchall():
                return [("celta", "Celta"), ("malaga", "Malaga")]

        class _Empty:
            @staticmethod
            def fetchone():
                return None

            @staticmethod
            def fetchall():
                return []

        class _Wh:
            class conn:
                @staticmethod
                def execute(sql, params=()):
                    if "FROM teams" in sql:
                        return _TeamsRows()
                    return _Empty()

        with pytest.raises(LookupError) as excinfo:
            resolve_fixture_for_candidate(
                _Wh(),
                _Candidate("Celta", "Malaga", "2026-09-13T11:00:00+00:00"),
            )
        msg = str(excinfo.value)
        assert "fixture_unresolved" in msg
        assert "raw:" in msg and "Celta" in msg and "Malaga" in msg


# -- 3. team_aliases add-only patch -------------------------------------------


class TestAliasAddOnlyPatch:
    @pytest.mark.parametrize(
        "display,canonical",
        [
            ("Everton FC", "Everton"),
            ("AFC Bournemouth", "Bournemouth"),
            ("Brentford FC", "Brentford"),
            ("Leeds United FC", "Leeds"),
            ("Tottenham Hotspur FC", "Tottenham"),
            ("Newcastle United FC", "Newcastle"),
            ("TSG 1899 Hoffenheim", "Hoffenheim"),
            ("1. FC Union Berlin", "Union Berlin"),
            ("ACF Fiorentina", "Fiorentina"),
            ("Como 1907", "Como"),
            ("Genoa CFC", "Genoa"),
            ("Torino FC", "Torino"),
            ("Udinese Calcio", "Udinese"),
            ("Venezia FC", "Venezia"),
            ("Frosinone Calcio", "Frosinone"),
            ("Parma Calcio 1913", "Parma"),
            ("AJ Auxerre", "Auxerre"),
            ("FC Lorient", "Lorient"),
            ("Le Havre AC", "Le Havre"),
            ("Angers SCO", "Angers"),
            ("OGC Nice", "Nice"),
            ("Toulouse FC", "Toulouse"),
            ("Stade Rennais FC 1901", "Rennes"),
            ("RC Deportivo A Coruña", "La Coruna"),
            ("FC Internazionale Milano", "Inter"),
        ],
    )
    def test_new_variants_resolve(self, display: str, canonical: str) -> None:
        teams = [(canonical.lower().replace(" ", "-"), canonical)]
        assert resolve_display_team(display, teams) == teams[0][0]

    @pytest.mark.parametrize(
        "display,canonical",
        [
            # pre-existing variants keep resolving (add-only: nothing
            # was modified or removed)
            ("RC Celta de Vigo", "Celta"),
            ("Manchester United FC", "Man United"),
            ("SV 07 Elversberg", "Elversberg"),
            ("Stade Brestois 29", "Brest"),
            ("Paris Saint-Germain FC", "Paris SG"),
            ("FC Bayern München", "Bayern Munich"),
            ("Le Mans FC", "Le Mans"),
        ],
    )
    def test_existing_variants_unchanged(
        self, display: str, canonical: str
    ) -> None:
        teams = [(canonical.lower().replace(" ", "-"), canonical)]
        assert resolve_display_team(display, teams) == teams[0][0]
