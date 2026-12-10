"""#662 (i658 PR-2) tests: T-24/T-2 decision-chain binding + the
no-candidate observation contract in the window runner.

Sibling of ``test_i658_live_gate.py`` (whose warehouse-seeding helpers
this file mirrors — tests here are self-contained on purpose).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import live_gate_window as lgw  # noqa: E402
from trader.football import live_gate as lg  # noqa: E402
from trader.football.identity import (  # noqa: E402
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.live_gate_binding import (  # noqa: E402
    NO_T24_CANDIDATE,
    T2_NO_ATTEMPTS,
    T2_NO_RECOMMENDATION,
    bind_decision_chain,
    bind_t24_for_fixture,
    bind_t2_revision,
)
from trader.football.providers.base import raw_payload_hash  # noqa: E402
from trader.football.snapshot import canonical_json  # noqa: E402
from trader.football.timeutil import canonical_utc  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402
from trader.ledgers import LedgerStore  # noqa: E402

NOW = "2026-12-10T19:45:00+00:00"
KICKOFF = "2026-12-10T20:20:00+00:00"
BASELINE_OBS = "2026-12-09T19:00:00+00:00"

RUN_ID = "20261209T203000Z"


# ---------------------------------------------------------------------------
# warehouse + runs seeding helpers
# ---------------------------------------------------------------------------


def _seed_warehouse(tmp_path, *, home="Arsenal", away="Everton"):
    wh = FootballWarehouse.open(tmp_path / "fb.db")
    wh.upsert_competition("eng.1", "epl", kind="league", country="eng",
                          tier=1, now=NOW)
    home_id = canonical_team_id(home)
    away_id = canonical_team_id(away)
    wh.upsert_team(home_id, home, "england", now=NOW)
    wh.upsert_team(away_id, away, "england", now=NOW)
    fid = canonical_fixture_id(
        "eng.1", home_id, away_id, season="2026-2027", occurrence_key="league"
    )
    wh.upsert_fixture(
        fid, "eng.1", KICKOFF, home_id, away_id,
        provider="bigballs-data", provider_fixture_id="m0",
        provider_observed_at=NOW, now=NOW,
        season="2026-2027", occurrence_key="league",
    )
    return wh, fid


def _observe(wh, fid, feature_key, *, at, status="fresh", value=None,
             provider="bigballs-data"):
    value_json = canonical_json(value) if value is not None else None
    wh.record_observation(
        entity_type="fixture",
        entity_id=fid,
        feature_key=feature_key,
        observed_at=canonical_utc(at),
        provider=provider,
        provider_entity_id="m0",
        fetched_at=canonical_utc(at),
        provider_updated_at=None,
        source_status=status,
        raw_payload_hash=raw_payload_hash(value_json or "null"),
        value_json=value_json,
    )


def _starters(team):
    return {
        "team": team,
        "formation": "4-3-3",
        "starters": [
            {"player_id": f"p{i}", "player": f"P{i}", "number": i,
             "position": "M"}
            for i in range(11)
        ],
    }


def _seed_full_lanes(wh, fid):
    _observe(wh, fid, "injuries", at=BASELINE_OBS, value=[])
    _observe(wh, fid, "weather", at=BASELINE_OBS,
             value={"precipitation": 0.0, "wind_speed_10m": 3},
             provider="open-meteo")
    _observe(wh, fid, "injuries", at="2026-12-10T19:00:00+00:00", value=[])
    _observe(wh, fid, "weather", at="2026-12-10T19:00:00+00:00",
             value={"precipitation": 0.0, "wind_speed_10m": 3},
             provider="open-meteo")
    _observe(
        wh, fid, "lineups", at="2026-12-10T19:20:00+00:00",
        value={"home": _starters("Arsenal"), "away": _starters("Everton")},
    )


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _manifest_candidate(**overrides):
    candidate = {
        "candidate_key": "m001",
        "market_id": "74001",
        "event_id": "1480001",
        "question": "Arsenal vs. Everton",
        "competition": "epl",
        "home_team": "Arsenal",
        "away_team": "Everton",
        "kickoff_utc": KICKOFF,
        "kickoff_beijing": KICKOFF,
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
    candidate.update(overrides)
    return candidate


def _plan_entry(decision="recommend", *, ask="0.55", conditions=(),
                strategies=True):
    entry = {
        "candidate_key": "m001",
        "market_id": "74001",
        "match": "Arsenal vs Everton",
        "research_status": "accepted",
        "research": None,
        "decision": decision,
        "blockers": [],
        "strategies": (
            [
                {
                    "strategy_id": (
                        "daily-20261209T203000Z-m001-1_1_1-conservative"
                    ),
                    "strategy_key": "football_1x2_bounded_loss",
                    "strategy_version": "1.1.1",
                    "lifecycle": "live",
                    "mode": "conservative",
                    "ready": True,
                    "covered_outcomes": ["home"],
                    "excluded_outcome": None,
                    "token_id": "tok-home",
                    "limit_price": ask,
                    "current_ask": ask,
                    "blockers": [],
                }
            ]
            if strategies
            else []
        ),
        "recommended_strategy_id": (
            "daily-20261209T203000Z-m001-1_1_1-conservative"
            if strategies and decision == "recommend"
            else None
        ),
        "confirmation_conditions": [dict(c) for c in conditions],
    }
    return entry


def _seed_t24_run(runs_dir, *, run_id=RUN_ID, created_at="2026-12-09T20:30:00+00:00",
                  decision="recommend", conditions=(), kickoff=KICKOFF,
                  market_id="74001", strategies=True):
    run_dir = Path(runs_dir) / run_id
    _write(
        run_dir / "candidates.json",
        {
            "run_id": run_id,
            "created_at": "2026-12-09T20:00:00+00:00",
            "horizon_hours": 48,
            "candidates": [
                _manifest_candidate(kickoff_utc=kickoff, market_id=market_id)
            ],
        },
    )
    _write(
        run_dir / "strategy-plan.json",
        {
            "run_id": run_id,
            "created_at": created_at,
            "preferred_mode": "conservative",
            "candidates": [
                _plan_entry(decision, conditions=conditions,
                            strategies=strategies)
            ],
            "phase": "T24",
        },
    )
    return run_dir


def _seed_t2_attempt(
    run_dir,
    *,
    lineage="f" * 64,
    fingerprint="0" * 64,
    created_at="2026-12-10T18:30:00+00:00",
    decision="recommend",
    ask="0.58",
):
    attempt = Path(run_dir) / "t2" / "m001" / "lineages" / lineage / "attempts" / fingerprint
    _write(
        attempt / "strategy-plan.json",
        {
            "run_id": Path(run_dir).name,
            "created_at": created_at,
            "preferred_mode": "conservative",
            "candidates": [
                _plan_entry(decision, ask=ask, conditions=())
            ],
            "phase": "T2",
        },
    )
    return attempt


# ---------------------------------------------------------------------------
# binding: T-24 location
# ---------------------------------------------------------------------------


def test_bind_t24_found_with_conditions(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    runs = tmp_path / "runs"
    _seed_t24_run(
        runs,
        conditions=(
            {
                "condition_id": "c1",
                "description": "no key absence in the XI",
                "severity": "abstain",
                "evidence_key": "lineups",
            },
        ),
    )
    t24 = bind_t24_for_fixture(
        wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
    )
    assert t24 is not None
    assert t24.run_id == RUN_ID
    assert t24.candidate_key == "m001"
    assert t24.market_id == "74001"
    assert t24.decision == "recommend"
    assert t24.decision_at == "2026-12-09T20:30:00+00:00"
    assert t24.selected_outcome == "home"
    assert t24.confirmation_conditions == (
        {
            "condition_id": "c1",
            "description": "no key absence in the XI",
            "severity": "abstain",
            "evidence_key": "lineups",
        },
    )


def test_bind_t24_none_when_no_recommending_plan(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    runs = tmp_path / "runs"
    _seed_t24_run(runs, decision="no_trade", strategies=False)
    assert (
        bind_t24_for_fixture(
            wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
        )
        is None
    )


def test_bind_t24_skips_plans_created_after_now(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    runs = tmp_path / "runs"
    _seed_t24_run(runs, created_at="2026-12-10T20:00:00+00:00")  # after NOW
    assert (
        bind_t24_for_fixture(
            wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
        )
        is None
    )


def test_bind_t24_newest_recommending_run_wins(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    runs = tmp_path / "runs"
    _seed_t24_run(runs, run_id="20261208T203000Z",
                  created_at="2026-12-08T20:30:00+00:00", market_id="73001")
    _seed_t24_run(runs, run_id="20261209T080000Z",
                  created_at="2026-12-09T08:30:00+00:00", market_id="74001")
    t24 = bind_t24_for_fixture(
        wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
    )
    assert t24.run_id == "20261209T080000Z"
    assert t24.market_id == "74001"


def test_bind_t24_kickoff_mismatch_is_not_this_fixture(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    runs = tmp_path / "runs"
    # candidate kickoff three days away — outside the 36h match window
    _seed_t24_run(runs, kickoff="2026-12-14T20:20:00+00:00")
    assert (
        bind_t24_for_fixture(
            wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
        )
        is None
    )


# ---------------------------------------------------------------------------
# binding: T-2 attempt location
# ---------------------------------------------------------------------------


def test_bind_t2_newest_attempt_wins(tmp_path):
    run_dir = _seed_t24_run(tmp_path / "runs")
    _seed_t2_attempt(run_dir, fingerprint="1" * 64,
                     created_at="2026-12-10T17:00:00+00:00", ask="0.60")
    _seed_t2_attempt(run_dir, fingerprint="2" * 64,
                     created_at="2026-12-10T18:30:00+00:00", ask="0.58")
    t2 = bind_t2_revision(
        runs_dir=tmp_path / "runs",
        run_id=RUN_ID,
        candidate_key="m001",
        market_id="74001",
        now_utc=NOW,
    )
    assert t2.status == "bound"
    assert t2.selected_best_ask == "0.58"
    assert t2.selected_outcome == "home"
    assert t2.decision_at == "2026-12-10T18:30:00+00:00"
    assert t2.strategy_id == "daily-20261209T203000Z-m001-1_1_1-conservative"


def test_bind_t2_no_attempts(tmp_path):
    run_dir = _seed_t24_run(tmp_path / "runs")
    assert not (Path(run_dir) / "t2").exists()
    t2 = bind_t2_revision(
        runs_dir=tmp_path / "runs",
        run_id=RUN_ID,
        candidate_key="m001",
        market_id="74001",
        now_utc=NOW,
    )
    assert t2.status == "no_attempts"


def test_bind_t2_no_recommendation(tmp_path):
    run_dir = _seed_t24_run(tmp_path / "runs")
    _seed_t2_attempt(run_dir, decision="no_trade")
    t2 = bind_t2_revision(
        runs_dir=tmp_path / "runs",
        run_id=RUN_ID,
        candidate_key="m001",
        market_id="74001",
        now_utc=NOW,
    )
    assert t2.status == "no_recommendation"
    assert t2.decision == "no_trade"


def test_bind_t2_skips_attempt_created_after_now(tmp_path):
    run_dir = _seed_t24_run(tmp_path / "runs")
    _seed_t2_attempt(run_dir, created_at="2026-12-10T21:00:00+00:00")
    t2 = bind_t2_revision(
        runs_dir=tmp_path / "runs",
        run_id=RUN_ID,
        candidate_key="m001",
        market_id="74001",
        now_utc=NOW,
    )
    assert t2.status == "no_attempts"  # the future attempt is invisible (PIT)


# ---------------------------------------------------------------------------
# binding: full chain
# ---------------------------------------------------------------------------


def test_bind_decision_chain_full(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    runs = tmp_path / "runs"
    run_dir = _seed_t24_run(runs)
    _seed_t2_attempt(run_dir)
    chain = bind_decision_chain(
        wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
    )
    assert chain is not None
    assert chain.no_candidate_reason() is None
    assert chain.t24.run_id == RUN_ID
    assert chain.t2.status == "bound"


def test_bind_decision_chain_none_without_t24(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    chain = bind_decision_chain(
        wh, runs_dir=tmp_path / "runs", fixture_id=fid,
        kickoff_at=KICKOFF, now_utc=NOW,
    )
    assert chain is None


def test_bind_decision_chain_reasons(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    runs = tmp_path / "runs"
    run_dir = _seed_t24_run(runs)
    chain = bind_decision_chain(
        wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
    )
    assert chain.no_candidate_reason() == T2_NO_ATTEMPTS
    _seed_t2_attempt(run_dir, decision="no_trade")
    chain = bind_decision_chain(
        wh, runs_dir=runs, fixture_id=fid, kickoff_at=KICKOFF, now_utc=NOW
    )
    assert chain.no_candidate_reason() == T2_NO_RECOMMENDATION


# ---------------------------------------------------------------------------
# runner integration: bound decisions + no-candidate observations
# ---------------------------------------------------------------------------


def _runner_args(tmp_path, *, ledger=False):
    args = [
        "--db", str(tmp_path / "fb.db"), "--now", NOW,
        "--runs-dir", str(tmp_path / "runs"),
        "--observations", str(tmp_path / "obs.jsonl"),
    ]
    if ledger:
        args += ["--ledger", "--ledgers-db", str(tmp_path / "ledgers.db")]
    return args


def test_runner_bound_chain_threads_t24_baseline_and_t2_hint(tmp_path, capsys):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    runs = tmp_path / "runs"
    run_dir = _seed_t24_run(runs)
    _seed_t2_attempt(run_dir, ask="0.58")
    assert lgw.main(_runner_args(tmp_path, ledger=True)) == 0
    store = LedgerStore(tmp_path / "ledgers.db")
    rows = store.live_gate_records(fixture_id=fid)
    assert len(rows) == 1
    row = rows[0]
    assert row["market_id"] == "74001"
    delta = row["delta_json"]  # _records() parses JSON fields
    assert delta["baseline_source"] == "t24_decision"
    assert delta["baseline_at"] == "2026-12-09T20:30:00+00:00"
    # the T-2 selected ask rides along as the honest price hint
    assert delta["t2_revision"]["selected_best_ask"] == "0.58"


def test_runner_no_t24_candidate_observation_no_decision(tmp_path, capsys):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    assert lgw.main(_runner_args(tmp_path, ledger=True)) == 0
    out = capsys.readouterr().out
    assert "live-gate-observation" in out
    assert NO_T24_CANDIDATE in out
    assert "live-gate-decision" not in out
    # no fabricated ledger row
    assert LedgerStore(tmp_path / "ledgers.db").live_gate_records() == []
    # the observation row is appended to the JSONL ledger
    lines = (tmp_path / "obs.jsonl").read_text().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["type"] == "no_candidate"
    assert payload["reason"] == NO_T24_CANDIDATE
    assert payload["fixture_id"] == fid


def test_runner_t2_not_recommended_observation(tmp_path, capsys):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    run_dir = _seed_t24_run(tmp_path / "runs")
    _seed_t2_attempt(run_dir, decision="no_trade")
    assert lgw.main(_runner_args(tmp_path, ledger=True)) == 0
    out = capsys.readouterr().out
    assert T2_NO_RECOMMENDATION in out
    assert "live-gate-decision" not in out
    assert LedgerStore(tmp_path / "ledgers.db").live_gate_records() == []


def test_runner_legacy_mode_without_runs_dir_still_decides(tmp_path, capsys):
    """runs_dir=None keeps the phase-1 contract (smoke runs without a
    runs tree): kickoff−24h fallback baseline, decision still made."""
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    summary = lgw.run_window(
        wh, now=NOW, ledger_store=None, runs_dir=None
    )
    assert summary["targets"] == 1
    assert summary["confirm"] == 1
    assert summary["no_candidate"] == 0


def test_runner_conditions_reach_the_micro_decision(tmp_path, capsys):
    """A T-24 abstain-severity lineups condition fires the abstain path
    only on observable evidence — proving the binding threads through
    run_micro_decision's t24_contingent parameter slot."""
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    # the XI is published but WITHOUT the T-24 baseline's injury set —
    # simulate an added injury record vs baseline (observable adverse)
    _observe(
        wh, fid, "injuries", at="2026-12-10T19:00:00+00:00",
        value=[
            {
                "player_id": "p-out", "player": "Key Man",
                "team_id": 1, "team": "Arsenal",
                "type": "injury", "reason": "out",
            }
        ],
    )
    runs = tmp_path / "runs"
    run_dir = _seed_t24_run(
        runs,
        conditions=(
            {
                "condition_id": "c1",
                "description": "no key absence",
                "severity": "abstain",
                "evidence_key": "injuries",
            },
        ),
    )
    _seed_t2_attempt(run_dir)
    assert lgw.main(_runner_args(tmp_path, ledger=True)) == 0
    store = LedgerStore(tmp_path / "ledgers.db")
    rows = store.live_gate_records(fixture_id=fid)
    assert rows[0]["action"] == "abstain"
    triggered = rows[0]["triggered_conditions_json"]
    assert any(t.get("condition_id") == "c1" for t in triggered)
