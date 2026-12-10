"""#658 first-slice tests: T-40~T-30 live micro-decision gate (shadow).

Covers the four deliverables: the T-24 contingent-decision contract
(``trader.daily``), the live-gate module (window selection / PIT delta
assembly / three-state micro decision with the downgrade-not-abstain
iron rule), the shadow ledger, and the ucl scope expansion of the
collecting windows + cron runner.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import bigballs_lineups_window as blw  # noqa: E402
import live_gate_window as lgw  # noqa: E402
import rt_weather_window as rww  # noqa: E402
from trader.daily import (  # noqa: E402
    CONFIRMATION_EVIDENCE_KEYS,
    ConfirmationCondition,
    DailyCandidateDecision,
    DailyManifest,
    DailyCandidate,
    DailyQuote,
    _load_confirmation_conditions,
    _research_brief,
)
from trader.football import live_gate as lg  # noqa: E402
from trader.football.identity import (  # noqa: E402
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.providers.base import raw_payload_hash  # noqa: E402
from trader.football.snapshot import canonical_json  # noqa: E402
from trader.football.timeutil import canonical_utc  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402
from trader.ledgers import LedgerStore  # noqa: E402
from trader.models import Outcome  # noqa: E402

NOW = "2026-12-10T19:45:00+00:00"  # decision instant
KICKOFF = "2026-12-10T20:20:00+00:00"  # T-35 -> inside the window
KICKOFF_T25 = "2026-12-10T20:10:00+00:00"  # T-25 -> past the window
KICKOFF_T50 = "2026-12-10T20:35:00+00:00"  # T-50 -> before the window
BASELINE = "2026-12-09T20:20:00+00:00"  # kickoff - 24h
BASELINE_OBS = "2026-12-09T19:00:00+00:00"  # strictly before the baseline


def _seed_competition(wh, comp: str, *, kind: str, country=None, tier=None):
    name = {"eng.1": "epl", "ucl": "ucl", "uel": "uel"}[comp]
    wh.upsert_competition(
        comp, name, kind=kind, country=country, tier=tier, now=NOW
    )


def _seed_fixture(
    wh,
    *,
    comp="eng.1",
    kind="league",
    country="eng",
    tier=1,
    home_name="Arsenal",
    away_name="Everton",
    kickoff=KICKOFF,
    country_home="england",
    country_away="england",
):
    home = canonical_team_id(home_name)
    away = canonical_team_id(away_name)
    wh.upsert_team(home, home_name, country_home, now=NOW)
    wh.upsert_team(away, away_name, country_away, now=NOW)
    fid = canonical_fixture_id(
        comp, home, away, season="2026-2027", occurrence_key="league"
    )
    wh.upsert_fixture(
        fid, comp, kickoff, home, away,
        provider="bigballs-data", provider_fixture_id="m0",
        provider_observed_at=NOW, now=NOW,
        season="2026-2027", occurrence_key="league",
    )
    return fid


def _seed_warehouse(tmp_path, *, comp="eng.1", kickoff=KICKOFF):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    if comp == "eng.1":
        _seed_competition(wh, comp, kind="league", country="eng", tier=1)
        fid = _seed_fixture(wh, comp=comp, kickoff=kickoff)
    else:
        _seed_competition(wh, comp, kind="cup")
        fid = _seed_fixture(wh, comp=comp, kickoff=kickoff)
    return wh, fid


def _observe(
    wh,
    fid,
    feature_key,
    *,
    at,
    status="fresh",
    value=None,
    provider="bigballs-data",
    fetched_at=None,
):
    value_json = canonical_json(value) if value is not None else None
    stamp = canonical_utc(at)
    wh.record_observation(
        entity_type="fixture",
        entity_id=fid,
        feature_key=feature_key,
        observed_at=stamp,
        provider=provider,
        provider_entity_id="m0",
        fetched_at=canonical_utc(fetched_at or at),
        provider_updated_at=None,
        source_status=status,
        raw_payload_hash=raw_payload_hash(value_json or "null"),
        value_json=value_json,
    )


def _starters():
    return [
        {
            "player_id": f"p{i}",
            "player": f"P{i}",
            "number": i,
            "position": "M",
        }
        for i in range(11)
    ]


def _injuries(names):
    return [
        {
            "player_id": p,
            "player": p,
            "team_id": 1,
            "team": team,
            "type": "injury",
            "reason": "out",
        }
        for p, team in names
    ]


def _seed_full_lanes(wh, fid, *, with_lineups=True, weather_now=None):
    _observe(
        wh, fid, "injuries", at=BASELINE_OBS,
        value=_injuries([("A1", "Arsenal"), ("E1", "Everton")]),
        provider="api-football",
    )
    _observe(
        wh, fid, "injuries", at="2026-12-10T19:00:00+00:00",
        value=_injuries(
            [("A1", "Arsenal"), ("E1", "Everton"), ("A2", "Arsenal")]
        ),
        provider="api-football",
    )
    if with_lineups:
        _observe(
            wh, fid, "lineups", at="2026-12-10T19:20:00+00:00",
            value={
                "home": {"team": "Arsenal", "starters": _starters()},
                "away": {"team": "Everton", "starters": _starters()},
            },
        )
    _observe(
        wh, fid, "weather", at=BASELINE_OBS,
        value={"temperature_2m": 5.0, "precipitation": 0.2, "wind_speed_10m": 3.0},
        provider="open-meteo",
    )
    _observe(
        wh, fid, "weather", at="2026-12-10T19:10:00+00:00",
        value=weather_now
        or {"temperature_2m": 4.0, "precipitation": 0.3, "wind_speed_10m": 4.0},
        provider="open-meteo",
    )


# ---------------------------------------------------------------------------
# window target selection
# ---------------------------------------------------------------------------


def test_select_targets_window_boundaries(tmp_path):
    wh, in_fid = _seed_warehouse(tmp_path)
    late = _seed_fixture(wh, home_name="Late FC", away_name="Early FC",
                         kickoff=KICKOFF_T25)
    early = _seed_fixture(wh, home_name="Far FC", away_name="Near FC",
                          kickoff=KICKOFF_T50)
    targets = lg.select_targets(wh, now_utc=NOW)
    ids = [t.fixture_id for t in targets]
    assert in_fid in ids
    assert late not in ids  # already inside T-30: window passed
    assert early not in ids  # still before T-40


def test_select_targets_scope_includes_ucl_excludes_uel(tmp_path):
    wh, _ = _seed_warehouse(tmp_path)
    ucl_fid = _seed_fixture(
        wh, comp="ucl", kind="cup", home_name="Bayern",
        away_name="Real Madrid", country_home="germany",
        country_away="spain",
    )
    uel_fid = _seed_fixture(
        wh, comp="uel", kind="cup", home_name="Roma",
        away_name="Lyon", country_home="italy", country_away="france",
    )
    ids = [t.fixture_id for t in lg.select_targets(wh, now_utc=NOW)]
    assert ucl_fid in ids
    assert uel_fid not in ids


def test_select_targets_carries_team_names(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    target = lg.select_targets(wh, now_utc=NOW)[0]
    assert target.fixture_id == fid
    assert target.home_name == "Arsenal"
    assert target.away_name == "Everton"
    assert target.kickoff_at == canonical_utc(KICKOFF)


# ---------------------------------------------------------------------------
# delta assembly (incl. PIT violation detection)
# ---------------------------------------------------------------------------


def test_assemble_delta_clean_lanes_and_injuries_diff(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    target = lg.select_targets(wh, now_utc=NOW)[0]
    delta = lg.assemble_delta(
        wh, target, now_utc=NOW, t24_decision={"decision_at": BASELINE}
    )
    assert delta["data_gaps"] == []
    assert delta["lineups"]["home_published"] is True
    assert delta["lineups"]["away_published"] is True
    assert len(delta["lineups"]["starters"]["home"]) == 11
    assert [r["player"] for r in delta["injuries_diff"]["added"]] == ["A2"]
    assert delta["injuries_diff"]["removed"] == []
    assert delta["weather_change"]["materially_worse"] is False
    assert delta["baseline_source"] == "t24_decision"


def test_assemble_delta_baseline_fallback_is_flagged(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    target = lg.select_targets(wh, now_utc=NOW)[0]
    delta = lg.assemble_delta(wh, target, now_utc=NOW)
    assert delta["baseline_at"] == canonical_utc(BASELINE)
    assert delta["baseline_source"] == "kickoff_minus_24h_fallback"


def test_assemble_delta_pit_violation_at_decision_instant(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    # an observation stamped EXACTLY at the decision instant: the SQL
    # prefilter admits it (<=), the strict Python assertion must refuse
    _observe(
        wh, fid, "weather", at=NOW,
        value={"temperature_2m": 9.0}, provider="open-meteo",
    )
    target = lg.select_targets(wh, now_utc=NOW)[0]
    with pytest.raises(lg.PITViolationError):
        lg.assemble_delta(
            wh, target, now_utc=NOW, t24_decision={"decision_at": BASELINE}
        )


def test_assemble_delta_pit_violation_on_fetched_at(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    _observe(
        wh, fid, "weather", at="2026-12-10T19:00:00+00:00",
        fetched_at=NOW,  # acquired at the decision instant: violation
        value={"temperature_2m": 9.0}, provider="open-meteo",
    )
    target = lg.select_targets(wh, now_utc=NOW)[0]
    with pytest.raises(lg.PITViolationError):
        lg.assemble_delta(
            wh, target, now_utc=NOW, t24_decision={"decision_at": BASELINE}
        )


def test_assemble_delta_gap_classification(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    # one injuries read strictly before both the baseline and the
    # decision: PIT-latest makes it the decision-time injuries lane too
    # (fresh is the collector's status contract, not an age clock), so
    # only the never-collected lanes gap.
    _observe(
        wh, fid, "injuries", at=BASELINE_OBS,
        value=_injuries([("A1", "Arsenal")]), provider="api-football",
    )
    target = lg.select_targets(wh, now_utc=NOW)[0]
    delta = lg.assemble_delta(wh, target, now_utc=NOW)
    assert delta["data_gaps"] == [
        "lineups_no_observation",
        "weather_no_observation",
    ]
    assert delta["injuries"]["home_count"] == 1
    assert delta["injuries_diff"]["computable"] is True


def test_assemble_delta_lineups_unavailable_is_not_published(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid, with_lineups=False)
    _observe(wh, fid, "lineups", at="2026-12-10T19:30:00+00:00",
             status="unavailable", value=None)
    target = lg.select_targets(wh, now_utc=NOW)[0]
    delta = lg.assemble_delta(wh, target, now_utc=NOW)
    assert "lineups_not_published" in delta["data_gaps"]


def test_assemble_delta_lineups_fetch_failed(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid, with_lineups=False)
    _observe(wh, fid, "lineups", at="2026-12-10T19:30:00+00:00",
             status="fetch_failed", value=None)
    target = lg.select_targets(wh, now_utc=NOW)[0]
    delta = lg.assemble_delta(wh, target, now_utc=NOW)
    assert "lineups_fetch_failed" in delta["data_gaps"]


def test_assemble_delta_out_of_scope_fixture(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    target = lg.select_targets(wh, now_utc=NOW)[0]
    # a uel fixture handed to the gate (traded market, uncollected league)
    out_of_scope = lg.LiveGateTarget(
        fixture_id=target.fixture_id,
        competition_id="uel",
        kickoff_at=target.kickoff_at,
        home_team_id=target.home_team_id,
        away_team_id=target.away_team_id,
        home_name=target.home_name,
        away_name=target.away_name,
    )
    delta = lg.assemble_delta(wh, out_of_scope, now_utc=NOW)
    assert "fixture_out_of_collection_scope" in delta["data_gaps"]


def test_assemble_delta_weather_worsening(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(
        wh, fid,
        weather_now={"temperature_2m": 2.0, "precipitation": 3.5,
                     "wind_speed_10m": 4.0},
    )
    target = lg.select_targets(wh, now_utc=NOW)[0]
    delta = lg.assemble_delta(
        wh, target, now_utc=NOW, t24_decision={"decision_at": BASELINE}
    )
    assert delta["weather_change"]["materially_worse"] is True


def test_assemble_delta_baseline_injuries_missing_is_honest(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    # decision-time injuries fresh, but no baseline read at all
    _observe(
        wh, fid, "injuries", at="2026-12-10T19:00:00+00:00",
        value=_injuries([("A1", "Arsenal")]), provider="api-football",
    )
    _observe(
        wh, fid, "lineups", at="2026-12-10T19:20:00+00:00",
        value={
            "home": {"team": "Arsenal", "starters": _starters()},
            "away": {"team": "Everton", "starters": _starters()},
        },
    )
    _observe(
        wh, fid, "weather", at="2026-12-10T19:10:00+00:00",
        value={"temperature_2m": 4.0, "precipitation": 0.0,
               "wind_speed_10m": 2.0},
        provider="open-meteo",
    )
    target = lg.select_targets(wh, now_utc=NOW)[0]
    delta = lg.assemble_delta(wh, target, now_utc=NOW)
    assert delta["injuries_diff"]["computable"] is False
    assert "injuries_baseline_missing" in delta["data_gaps"]


# ---------------------------------------------------------------------------
# three-state micro decision (iron rule: data gaps downgrade, never abstain)
# ---------------------------------------------------------------------------


def _clean_delta(**overrides):
    delta = {
        "schema_version": 1,
        "fixture_id": "fx-test",
        "competition_id": "eng.1",
        "kickoff_at": KICKOFF,
        "decision_at": NOW,
        "baseline_at": BASELINE,
        "data_gaps": [],
        "lineups": {"reason": None},
        "injuries_diff": {"computable": True, "added": [], "removed": []},
        "weather_change": {"materially_worse": False},
    }
    delta.update(overrides)
    return delta


def test_micro_decision_confirm_on_clean_delta():
    decision = lg.run_micro_decision(_clean_delta())
    assert decision.action == "confirm"
    assert decision.data_gaps == ()
    assert decision.confidence_delta == "0"
    assert decision.source == lg.RULE_ENGINE_SOURCE


def test_micro_decision_data_gap_downgrades_never_abstains():
    for gap in (
        ["lineups_not_published"],
        ["injuries_no_observation"],
        ["weather_no_observation"],
        ["fixture_out_of_collection_scope"],
        ["lineups_fetch_failed", "injuries_not_fresh"],
    ):
        decision = lg.run_micro_decision(_clean_delta(data_gaps=gap))
        assert decision.action == "downgrade", (gap, decision.action)
        assert decision.action != "abstain"
        assert list(decision.data_gaps) == gap


def test_micro_decision_iron_rule_missing_condition_evidence_downgrades():
    # an abstain-severity condition whose evidence lane is MISSING must
    # downgrade (iron rule overrides the declared severity)
    conditions = [
        {
            "condition_id": "c-starters",
            "description": "starters match the expected XI",
            "severity": "abstain",
            "evidence_key": "lineups",
        }
    ]
    decision = lg.run_micro_decision(
        _clean_delta(data_gaps=["lineups_not_published"]), conditions
    )
    assert decision.action == "downgrade"
    fired = [c for c in decision.triggered_conditions
             if c["condition_id"] == "c-starters"]
    assert fired and "iron rule" in fired[0]["detail"]
    assert any(
        g.startswith("condition_evidence_missing:") for g in decision.data_gaps
    )


def test_micro_decision_abstain_allowed_on_observable_violation():
    # the same abstain-severity condition, but the lane IS observable and
    # a structural adverse signal fired on it: abstain is legitimate
    delta = _clean_delta(
        injuries_diff={
            "computable": True,
            "added": [{"side": "home", "player": "A2"}],
            "removed": [],
        }
    )
    conditions = [
        {
            "condition_id": "c-no-absence",
            "description": "no new absence vs the T-24 report",
            "severity": "abstain",
            "evidence_key": "injuries",
        }
    ]
    decision = lg.run_micro_decision(delta, conditions)
    assert decision.action == "abstain"
    assert "c-no-absence" in decision.reason


def test_micro_decision_structural_injuries_added_downgrades():
    delta = _clean_delta(
        injuries_diff={
            "computable": True,
            "added": [{"side": "home", "player": "A2"}],
            "removed": [],
        }
    )
    decision = lg.run_micro_decision(delta)
    assert decision.action == "downgrade"
    assert any(
        c["condition_id"] == "structural:injuries-added"
        for c in decision.triggered_conditions
    )


def test_micro_decision_weather_worse_downgrades():
    delta = _clean_delta(
        weather_change={"materially_worse": True}
    )
    decision = lg.run_micro_decision(delta)
    assert decision.action == "downgrade"


def test_micro_decision_malformed_delta_abstains():
    decision = lg.run_micro_decision({"fixture_id": "fx", "decision_at": NOW})
    assert decision.action == "abstain"
    assert "malformed" in decision.reason


def test_micro_decision_price_hint_passthrough():
    decision = lg.run_micro_decision(
        _clean_delta(), None, {"selected_best_ask": "0.62"}
    )
    assert decision.action == "confirm"
    assert decision.executed_price_hint == "0.62"


# -- the LLM hook (frozen contract) ---------------------------------------


def test_llm_hook_valid_output_passes_through():
    decision = lg.run_micro_decision(
        _clean_delta(),
        llm_decide=lambda payload: {
            "action": "downgrade",
            "reason": "rotation heavy",
            "data_gaps": [],
            "confidence_delta": -0.4,
            "executed_price_hint": "0.58",
        },
    )
    assert decision.action == "downgrade"
    assert decision.source == lg.LLM_HOOK_SOURCE
    assert decision.executed_price_hint == "0.58"
    assert decision.confidence_delta == "-0.4"
    # the hook receives the frozen contract + delta + contexts
    seen = {}

    def hook(payload):
        seen.update(payload)
        return {"action": "confirm", "reason": "ok",
                "data_gaps": [], "confidence_delta": 0}

    lg.run_micro_decision(
        _clean_delta(), [{"condition_id": "c", "description": "d",
                          "severity": "downgrade", "evidence_key": "weather"}],
        {"selected_best_ask": "0.5"}, llm_decide=hook,
    )
    assert seen["contract"]["iron_rule"].startswith("data gaps")
    assert seen["t24_contingent"][0]["condition_id"] == "c"
    assert seen["t2_revision"]["selected_best_ask"] == "0.5"


def test_llm_hook_crash_abstains():
    def boom(payload):
        raise RuntimeError("llm down")

    decision = lg.run_micro_decision(_clean_delta(), llm_decide=boom)
    assert decision.action == "abstain"
    assert "system failure" in decision.reason


def test_llm_hook_contract_violations_abstain():
    for bad in (
        {"action": "sideways", "reason": "r"},
        {"action": "confirm"},  # missing reason
        {"action": "confirm", "reason": "r", "confidence_delta": "NaN-ish"},
        {"action": "confirm", "reason": "r", "confidence_delta": 5},
        {"action": "confirm", "reason": "r", "executed_price_hint": "cheap"},
        {"action": "confirm", "reason": "r", "data_gaps": "nope"},
    ):
        decision = lg.run_micro_decision(
            _clean_delta(), llm_decide=lambda p: bad
        )
        assert decision.action == "abstain", bad
        assert "contract violation" in decision.reason


def test_llm_hook_gap_abstain_coerced_to_downgrade():
    # the iron rule is enforced in code, not prompted: an abstain without
    # the explicit system_failure ground becomes a downgrade
    decision = lg.run_micro_decision(
        _clean_delta(),
        llm_decide=lambda p: {
            "action": "abstain",
            "reason": "lineups not published",
            "data_gaps": ["lineups_not_published"],
            "confidence_delta": -1,
        },
    )
    assert decision.action == "downgrade"
    assert "coerced" in decision.reason


def test_llm_hook_system_failure_abstain_kept():
    decision = lg.run_micro_decision(
        _clean_delta(),
        llm_decide=lambda p: {
            "action": "abstain",
            "reason": "internal decision failure",
            "data_gaps": [],
            "confidence_delta": -1,
            "abstain_ground": "system_failure",
        },
    )
    assert decision.action == "abstain"


# ---------------------------------------------------------------------------
# shadow ledger
# ---------------------------------------------------------------------------


def _decision_for_recording(action="downgrade"):
    return lg.LiveGateDecision(
        fixture_id="fx-test",
        decided_at=NOW,
        kickoff_at=KICKOFF,
        competition_id="eng.1",
        baseline_at=BASELINE,
        action=action,
        reason="test",
        data_gaps=("lineups_not_published",),
        confidence_delta="-0.25",
        executed_price_hint=None,
        triggered_conditions=({"condition_id": "c", "severity": "downgrade",
                               "evidence_key": "lineups", "detail": "d"},),
        source=lg.RULE_ENGINE_SOURCE,
    )


def test_shadow_ledger_write_and_idempotency(tmp_path):
    store = LedgerStore(tmp_path / "ledgers.db")
    delta = _clean_delta()
    decision = _decision_for_recording()
    first = lg.record_live_gate_decision(store, delta=delta, decision=decision)
    retry = lg.record_live_gate_decision(store, delta=delta, decision=decision)
    assert retry == first  # same decided_at: insert-or-verify republishes
    rows = store.live_gate_records(fixture_id="fx-test")
    assert len(rows) == 1
    row = rows[0]
    assert row["mode"] == "shadow"
    assert row["action"] == "downgrade"
    assert row["attempt"] == 1
    assert row["lineage_key"] == "live:fx-test:1"
    assert row["data_gaps_json"] == ["lineups_not_published"]
    assert row["schema_version"] == lg.LIVE_GATE_SCHEMA_VERSION


def test_shadow_ledger_second_firing_gets_next_attempt(tmp_path):
    store = LedgerStore(tmp_path / "ledgers.db")
    d1 = _decision_for_recording()
    lg.record_live_gate_decision(store, delta=_clean_delta(), decision=d1)
    later = lg.LiveGateDecision(
        **{
            **d1.to_payload(),
            "decided_at": "2026-12-10T19:55:00+00:00",
            "triggered_conditions": (),
        }
    )
    rid2 = lg.record_live_gate_decision(
        store, delta=_clean_delta(), decision=later
    )
    rows = store.live_gate_records(fixture_id="fx-test")
    assert [r["attempt"] for r in rows] == [1, 2]
    assert rows[1]["id"] == rid2


def test_shadow_ledger_settlement(tmp_path):
    store = LedgerStore(tmp_path / "ledgers.db")
    rid = lg.record_live_gate_decision(
        store, delta=_clean_delta(), decision=_decision_for_recording()
    )
    store.settle_live_gate(live_gate_id=rid, winning_outcome="draw")
    row = store.live_gate_records(fixture_id="fx-test")[0]
    assert row["settled_outcome"] == "draw"
    with pytest.raises(ValueError):
        store.settle_live_gate(live_gate_id=rid, winning_outcome="home")


# ---------------------------------------------------------------------------
# T-24 contingent-decision contract (trader.daily)
# ---------------------------------------------------------------------------


def test_confirmation_condition_contract():
    ok = ConfirmationCondition(
        condition_id="c1", description="no key absence",
        evidence_key="injuries",
    )
    assert ok.severity == "downgrade"
    assert CONFIRMATION_EVIDENCE_KEYS == {"lineups", "injuries", "weather"}
    for bad in (
        {"condition_id": "c1", "description": "d", "severity": "nope",
         "evidence_key": "injuries"},
        {"condition_id": "c1", "description": "d",
         "evidence_key": "referee_decisions"},
        {"condition_id": "  ", "description": "d", "evidence_key": "weather"},
    ):
        with pytest.raises(Exception):
            ConfirmationCondition.model_validate(bad)


def test_candidate_decision_backward_compatible_default():
    decision = DailyCandidateDecision.model_validate(
        {
            "candidate_key": "m001",
            "market_id": "x",
            "match": "A vs B",
            "research_status": "accepted",
            "research": None,
            "decision": "no_trade",
            "blockers": (),
            "strategies": (),
            "recommended_strategy_id": None,
        }
    )
    assert decision.confirmation_conditions == ()
    # round-trip with conditions attached
    attached = decision.model_copy(
        update={
            "confirmation_conditions": (
                ConfirmationCondition(
                    condition_id="c1", description="d", evidence_key="lineups"
                ),
            )
        }
    )
    restored = DailyCandidateDecision.model_validate_json(
        attached.model_dump_json()
    )
    assert restored.confirmation_conditions[0].condition_id == "c1"


def test_load_confirmation_conditions(tmp_path):
    path = tmp_path / "r.json"
    path.write_text(
        json.dumps(
            {
                "market_id": "x",
                "confirmation_conditions": [
                    {
                        "condition_id": "c1",
                        "description": "starters intact",
                        "severity": "abstain",
                        "evidence_key": "lineups",
                    }
                ],
            }
        )
    )
    loaded = _load_confirmation_conditions(path)
    assert len(loaded) == 1 and loaded[0].severity == "abstain"
    # missing field -> none
    path.write_text(json.dumps({"market_id": "x"}))
    assert _load_confirmation_conditions(path) == ()
    # malformed -> ALL dropped (fail-open, never a trade gate)
    path.write_text(
        json.dumps(
            {
                "market_id": "x",
                "confirmation_conditions": [
                    {"condition_id": "c1", "description": "d",
                     "evidence_key": "lineups"},
                    {"condition_id": "c2", "severity": "bogus"},
                ],
            }
        )
    )
    assert _load_confirmation_conditions(path) == ()
    # absent file -> none
    assert _load_confirmation_conditions(tmp_path / "missing.json") == ()


def _brief(phase):
    from datetime import UTC, datetime

    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    quote = DailyQuote(
        outcome=Outcome.HOME, yes_token_id="t", no_token_id=None,
        best_bid=None, best_ask=None, no_bid=None, no_ask=None,
        yes_spread=None, no_spread=None, min_order_size=None,
        tick_size=None,
    )
    candidate = DailyCandidate(
        candidate_key="m001", market_id="x", event_id="e", question="q",
        competition="eng.1", home_team="A", away_team="B",
        kickoff_utc=now, kickoff_beijing=now, rules="r",
        rules_verified=True, quotes=(quote,),
    )
    manifest = DailyManifest(
        run_id="R", created_at=now, horizon_hours=48, candidates=(candidate,)
    )
    return _research_brief(
        manifest, phase=phase,
        research_folder="research" if phase == "T-24" else "research-t2",
    )


def test_research_brief_carries_contingent_guidance_t24_only():
    t24 = _brief("T-24")
    assert "confirmation_conditions" in t24
    assert "evidence_key" in t24
    t2 = _brief("T-2")
    assert "7. Optional `confirmation_conditions`" not in t2


# ---------------------------------------------------------------------------
# scope expansion of the collecting windows + runner
# ---------------------------------------------------------------------------


def test_collecting_window_scopes_include_ucl(tmp_path):
    assert "ucl" in blw.BIG_FIVE_COMPETITIONS
    assert "ucl" in rww.BIG_FIVE_COMPETITIONS
    assert "uel" not in blw.BIG_FIVE_COMPETITIONS
    assert "uel" not in rww.BIG_FIVE_COMPETITIONS


def test_weather_window_selects_ucl_fixture(tmp_path):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    _seed_competition(wh, "ucl", kind="cup")
    fid = _seed_fixture(
        wh, comp="ucl", home_name="Bayern", away_name="Real Madrid",
        country_home="germany", country_away="spain",
    )
    out = rww.select_window_fixtures(wh, now_utc=NOW)
    assert out and out[0][0] == fid


def test_lineups_window_selects_ucl_fixture(tmp_path):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    _seed_competition(wh, "ucl", kind="cup")
    fid = _seed_fixture(
        wh, comp="ucl", home_name="Bayern", away_name="Real Madrid",
        country_home="germany", country_away="spain",
    )
    ids = blw.select_window_targets(wh, now_utc=NOW)
    assert fid in ids


def _seed_bound_runs(
    tmp_path,
    *,
    kickoff=KICKOFF,
    decision="recommend",
    t2="bound",
    conditions=(),
):
    """#662: a minimal runs/ tree binding the seeded Arsenal fixture to
    a recommending T-24 plan (+ bound T-2 attempt unless t2 is
    "no_attempts" / "no_recommendation")."""
    runs = tmp_path / "runs"
    run_dir = runs / "20261209T203000Z"
    (run_dir / "research").mkdir(parents=True)
    candidate = {
        "candidate_key": "m001",
        "market_id": "74001",
        "event_id": "1480001",
        "question": "Arsenal vs. Everton",
        "competition": "epl",
        "home_team": "Arsenal",
        "away_team": "Everton",
        "kickoff_utc": kickoff,
        "kickoff_beijing": kickoff,
        "rules": "90-minute result only",
        "rules_verified": True,
        "quotes": [
            {
                "outcome": "home",
                "yes_token_id": "tok-home",
                "no_token_id": "tok-no",
                "best_bid": "0.52",
                "best_ask": "0.55",
                "no_bid": "0.45",
                "no_ask": "0.48",
                "yes_spread": "0.03",
                "no_spread": "0.03",
                "min_order_size": "5",
                "tick_size": "0.01",
            }
        ],
    }
    (run_dir / "candidates.json").write_text(
        json.dumps(
            {
                "run_id": run_dir.name,
                "created_at": "2026-12-09T20:00:00+00:00",
                "horizon_hours": 48,
                "candidates": [candidate],
            }
        )
    )
    strategy = {
        "strategy_id": "daily-20261209T203000Z-m001-1_1_1-conservative",
        "strategy_key": "football_1x2_bounded_loss",
        "strategy_version": "1.1.1",
        "lifecycle": "live",
        "mode": "conservative",
        "ready": True,
        "covered_outcomes": ["home"],
        "excluded_outcome": None,
        "token_id": "tok-home",
        "limit_price": "0.55",
        "current_ask": "0.55",
        "blockers": [],
    }
    plan_entry = {
        "candidate_key": "m001",
        "market_id": "74001",
        "match": "Arsenal vs Everton",
        "research_status": "accepted",
        "research": None,
        "decision": decision,
        "blockers": [],
        "strategies": [strategy],
        "recommended_strategy_id": strategy["strategy_id"],
        "confirmation_conditions": [dict(c) for c in conditions],
    }
    (run_dir / "strategy-plan.json").write_text(
        json.dumps(
            {
                "run_id": run_dir.name,
                "created_at": "2026-12-09T20:30:00+00:00",
                "preferred_mode": "conservative",
                "candidates": [plan_entry],
                "phase": "T24",
            }
        )
    )
    if t2 == "bound":
        attempt = (
            run_dir / "t2" / "m001" / "lineages" / ("f" * 64)
            / "attempts" / ("0" * 64)
        )
        attempt.mkdir(parents=True)
        t2_strategy = {
            **strategy,
            "strategy_id": (
                "daily-20261209T203000Z-m001-t2-000000000000-1_1_1-conservative"
            ),
            "current_ask": "0.58",
            "limit_price": "0.58",
        }
        (attempt / "strategy-plan.json").write_text(
            json.dumps(
                {
                    "run_id": run_dir.name,
                    "created_at": "2026-12-10T18:30:00+00:00",
                    "preferred_mode": "conservative",
                    "candidates": [
                        {**plan_entry, "strategies": [t2_strategy],
                         "recommended_strategy_id": t2_strategy["strategy_id"],
                         "confirmation_conditions": []}
                    ],
                    "phase": "T2",
                }
            )
        )
    elif t2 == "no_recommendation":
        attempt = (
            run_dir / "t2" / "m001" / "lineages" / ("f" * 64)
            / "attempts" / ("0" * 64)
        )
        attempt.mkdir(parents=True)
        (attempt / "strategy-plan.json").write_text(
            json.dumps(
                {
                    "run_id": run_dir.name,
                    "created_at": "2026-12-10T18:30:00+00:00",
                    "preferred_mode": "conservative",
                    "candidates": [
                        {
                            "candidate_key": "m001",
                            "market_id": "74001",
                            "match": "Arsenal vs Everton",
                            "research_status": "accepted",
                            "research": None,
                            "decision": "no_trade",
                            "blockers": ["price moved away"],
                            "strategies": [],
                            "recommended_strategy_id": None,
                        }
                    ],
                    "phase": "T2",
                }
            )
        )
    return runs


def test_runner_dry_run_writes_no_ledger(tmp_path, capsys):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    runs = _seed_bound_runs(tmp_path)
    rc = lgw.main(
        [
            "--db", str(tmp_path / "fb.db"), "--now", NOW,
            "--runs-dir", str(runs),
            "--observations", str(tmp_path / "obs.jsonl"),
            "--no-llm",
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "mode=shadow-dry-run" in out
    assert '"action"' in out  # the bundle is logged
    assert not (tmp_path / "ledgers.db").exists()


def test_runner_ledger_mode_records_shadow_rows(tmp_path, capsys):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    runs = _seed_bound_runs(tmp_path)
    ledgers = tmp_path / "ledgers.db"
    args = [
        "--db", str(tmp_path / "fb.db"), "--now", NOW,
        "--runs-dir", str(runs),
        "--observations", str(tmp_path / "obs.jsonl"),
        "--no-llm",
        "--ledger", "--ledgers-db", str(ledgers),
    ]
    assert lgw.main(args) == 0
    assert "mode=shadow-ledger" in capsys.readouterr().out
    store = LedgerStore(ledgers)
    rows = store.live_gate_records(fixture_id=fid)
    assert len(rows) == 1
    # #662: the row is bound to the main-arm market
    assert rows[0]["market_id"] == "74001"
    # same tick rerun: idempotent
    lgw.main(args)
    assert len(store.live_gate_records(fixture_id=fid)) == 1


def test_runner_pit_violation_yields_abstain_bundle(tmp_path, capsys):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    runs = _seed_bound_runs(tmp_path)
    _observe(wh, fid, "weather", at=NOW, value={"temperature_2m": 9.0},
             provider="open-meteo")
    ledgers = tmp_path / "ledgers.db"
    rc = lgw.main(
        [
            "--db", str(tmp_path / "fb.db"), "--now", NOW,
            "--runs-dir", str(runs),
            "--observations", str(tmp_path / "obs.jsonl"),
            "--no-llm",
            "--ledger", "--ledgers-db", str(ledgers),
        ]
    )
    assert rc == 0
    out = capsys.readouterr().out
    assert "abstain=1" in out
    store = LedgerStore(ledgers)
    rows = store.live_gate_records(fixture_id=fid)
    assert rows[0]["action"] == "abstain"
    assert "PIT violation" in rows[0]["reason"]
