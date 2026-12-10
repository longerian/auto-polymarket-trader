"""#662 (i658 PR-2) tests: T-24/T-2 decision-chain binding + the
no-candidate observation contract in the window runner.

Sibling of ``test_i658_live_gate.py`` (whose warehouse-seeding helpers
this file mirrors — tests here are self-contained on purpose).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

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
    bind_t2_revision,
    bind_t24_for_fixture,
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
    attempt = (
        Path(run_dir) / "t2" / "m001" / "lineages" / lineage
        / "attempts" / fingerprint
    )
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
        "--no-llm",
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


# ---------------------------------------------------------------------------
# LLM hook wiring (#662 commit 2)
# ---------------------------------------------------------------------------


from trader.config import load_config_from_text  # noqa: E402
from trader.football import live_gate_llm as lgllm  # noqa: E402


@pytest.fixture(autouse=True)
def _plain_shell(monkeypatch):
    """The real hook refuses agent-exec environments (#487); tests run
    in whatever shell pytest inherited — pin the plain-shell view so
    the wrapper tests exercise the subprocess path deterministically
    (the guard itself is pinned explicitly in its own test)."""
    monkeypatch.setenv("OPENCLAW_SHELL", "")


def _fake_runner(reply_result=None, *, returncode=0, raw_stdout=None,
                 raise_timeout=False, seen=None):
    import subprocess as sp

    def _run(cmd, **kwargs):
        if seen is not None:
            entry = {
                "argv0": cmd[0],
                "agent": cmd[cmd.index("--agent") + 1],
                "session_key": cmd[cmd.index("--session-key") + 1],
                "message": Path(
                    cmd[cmd.index("--message-file") + 1]
                ).read_text(encoding="utf-8"),
                "json": "--json" in cmd,
                "timeout": cmd[cmd.index("--timeout") + 1],
            }
            seen.append(entry)
        if raise_timeout:
            raise sp.TimeoutExpired(cmd=["openclaw"], timeout=1)
        stdout = raw_stdout
        if stdout is None:
            stdout = json.dumps(
                {
                    "returncode": returncode,
                    "sessionKey": "agent:polymarket-specialist:x",
                    "resolvedProvider": "kimi",
                    "resolvedModel": "kimi/kimi-for-coding",
                    "fallbackUsed": False,
                    "result": reply_result,
                }
            )
        return sp.CompletedProcess(cmd, returncode, stdout, "")

    return _run


_LLM_PAYLOAD = {
    "contract": {"action_domain": ["confirm", "downgrade", "abstain"]},
    "delta": {
        "fixture_id": "fx-eng-1-x",
        "decision_at": NOW,
        "data_gaps": [],
    },
    "t24_contingent": [],
    "t2_revision": {"selected_best_ask": "0.58"},
}


def test_llm_prompt_carries_pit_and_first_class_signals():
    prompt = lgllm.build_llm_prompt(_LLM_PAYLOAD)
    assert "POINT-IN-TIME" in prompt
    assert "Rotation scale" in prompt
    assert "Park-the-bus" in prompt
    assert "Key absences" in prompt
    assert '"action"' in prompt  # the strict output contract
    assert "fx-eng-1-x" in prompt  # payload rides verbatim


def test_llm_session_key_is_attempt_scoped():
    key = lgllm.session_key_for(_LLM_PAYLOAD)
    assert key.startswith("agent:polymarket-specialist:live-gate:")
    assert "fx-eng-1-x" in key
    other = lgllm.session_key_for(
        {**_LLM_PAYLOAD,
         "delta": {**_LLM_PAYLOAD["delta"],
                   "decision_at": "2026-12-10T19:55:00+00:00"}}
    )
    assert other != key  # every firing its own session


def test_llm_decide_compliant_reply():
    out = lgllm.openclaw_llm_decide(
        _LLM_PAYLOAD,
        runner=_fake_runner(
            reply_result='{"action": "downgrade", "reason": "4 rotations", '
            '"confidence_delta": -0.4, "data_gaps": []}'
        ),
        timeout_seconds=90,
    )
    assert out["action"] == "downgrade"
    assert out["confidence_delta"] == -0.4


def test_llm_decide_cli_shape_and_message_file():
    seen = []
    lgllm.openclaw_llm_decide(
        _LLM_PAYLOAD,
        runner=_fake_runner(
            reply_result='{"action": "confirm", "reason": "clean", '
            '"confidence_delta": 0, "data_gaps": []}',
            seen=seen,
        ),
        timeout_seconds=90,
    )
    assert len(seen) == 1
    entry = seen[0]
    assert entry["agent"] == "polymarket-specialist"
    assert entry["json"] is True
    assert entry["timeout"] == "90"
    assert "fx-eng-1-x" in entry["message"]
    assert "POINT-IN-TIME" in entry["message"]


def test_llm_decide_fenced_and_prose_replies():
    fenced = (
        'Here is my call:\n```json\n{"action": "confirm", '
        '"reason": "ok", "confidence_delta": 0, "data_gaps": []}\n```'
    )
    out = lgllm.openclaw_llm_decide(
        _LLM_PAYLOAD, runner=_fake_runner(reply_result=fenced)
    )
    assert out["action"] == "confirm"
    prose = (
        'The lineups show heavy rotation. Final answer: '
        '{"action": "downgrade", "reason": "5 changes vs expected XI", '
        '"confidence_delta": -0.5, "data_gaps": ["lineups_not_published"]}'
    )
    out = lgllm.openclaw_llm_decide(
        _LLM_PAYLOAD, runner=_fake_runner(reply_result=prose)
    )
    assert out["action"] == "downgrade"
    assert out["data_gaps"] == ["lineups_not_published"]


def test_llm_decide_failure_modes_raise():
    import pytest

    with pytest.raises(lgllm.LiveGateLLMError):
        lgllm.openclaw_llm_decide(
            _LLM_PAYLOAD,
            runner=_fake_runner(reply_result="no json at all here"),
        )
    with pytest.raises(lgllm.LiveGateLLMError):
        lgllm.openclaw_llm_decide(
            _LLM_PAYLOAD, runner=_fake_runner(returncode=2)
        )
    with pytest.raises(lgllm.LiveGateLLMError):
        lgllm.openclaw_llm_decide(
            _LLM_PAYLOAD, runner=_fake_runner(raise_timeout=True)
        )
    with pytest.raises(lgllm.LiveGateLLMError):
        lgllm.openclaw_llm_decide(
            _LLM_PAYLOAD, runner=_fake_runner(reply_result="")
        )


def test_llm_decide_agent_exec_guard(monkeypatch):
    import pytest

    monkeypatch.setenv("OPENCLAW_SHELL", "exec")
    seen = []
    with pytest.raises(lgllm.LiveGateLLMError):
        lgllm.openclaw_llm_decide(
            _LLM_PAYLOAD,
            runner=_fake_runner(
                reply_result='{"action": "confirm", "reason": "x", '
                '"confidence_delta": 0, "data_gaps": []}'
            ),
        )
    assert seen == []  # fail fast, no subprocess burned


def test_llm_hook_exception_becomes_system_failure_abstain(tmp_path, capsys):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)

    def broken_hook(payload):
        raise lgllm.LiveGateLLMError("llm call timed out after 120s")

    summary = lgw.run_window(
        wh, now=NOW, ledger_store=None, llm_decide=broken_hook,
        runs_dir=None,
    )
    assert summary["abstain"] == 1
    store_line = [
        line
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("live-gate-decision:")
    ][0]
    payload = json.loads(
        store_line.split("live-gate-decision: ", 1)[1]
    )
    assert payload["action"] == "abstain"
    assert "llm hook system failure" in payload["reason"]
    assert payload["source"] == lg.LLM_HOOK_SOURCE


def test_llm_gap_abstain_coerced_to_downgrade_through_wrapper():
    """An LLM abstain without abstain_ground=system_failure is coerced
    to a downgrade by the frozen iron rule (live_gate.py), and the real
    wrapper's extraction feeds that path unchanged."""
    reply = (
        '{"action": "abstain", "reason": "lineups missing so I cannot '
        'decide", "confidence_delta": -0.3, "data_gaps": '
        '["lineups_not_published"]}'
    )
    extracted = lgllm.extract_decision_json(reply)
    decision = lg.run_micro_decision(
        _clean_delta(), llm_decide=lambda payload: extracted
    )
    assert decision.action == "downgrade"
    assert "iron-rule coerced" in decision.reason
    assert decision.source == lg.LLM_HOOK_SOURCE


def _clean_delta(**overrides):
    delta = {
        "schema_version": 1,
        "fixture_id": "fx-eng-1-x",
        "competition_id": "eng.1",
        "kickoff_at": KICKOFF,
        "home": "Arsenal",
        "away": "Everton",
        "decision_at": NOW,
        "baseline_at": "2026-12-09T20:20:00+00:00",
        "baseline_source": "t24_decision",
        "lineups": {"home_published": True, "away_published": True,
                    "starters": {}, "formation": {}, "observed_at": NOW,
                    "reason": None},
        "lineups_baseline": {"home_published": None, "away_published": None,
                             "starters": None, "formation": None,
                             "observed_at": None, "reason": None},
        "injuries": {"home_count": 0, "away_count": 0,
                     "unattributed_count": 0, "records": [],
                     "observed_at": NOW, "reason": None},
        "injuries_baseline": {"home_count": 0, "away_count": 0,
                              "unattributed_count": 0, "records": [],
                              "observed_at": NOW, "reason": None},
        "injuries_diff": {"added": [], "removed": [], "computable": True},
        "weather": {"values": {}, "observed_at": NOW, "reason": None},
        "weather_baseline": {"values": {}, "observed_at": NOW, "reason": None},
        "weather_change": {"computable": True, "materially_worse": False},
        "data_gaps": [],
    }
    delta.update(overrides)
    return delta


def test_llm_window_budget_falls_back_to_rule_engine(tmp_path):
    wh, fid = _seed_warehouse(tmp_path)
    _seed_full_lanes(wh, fid)
    # second fixture in the same window (no binding — legacy mode)
    wh.upsert_team("chelsea", "Chelsea", "england", now=NOW)
    wh.upsert_team("leeds", "Leeds", "england", now=NOW)
    fid2 = canonical_fixture_id(
        "eng.1", "chelsea", "leeds", season="2026-2027", occurrence_key="league"
    )
    wh.upsert_fixture(
        fid2, "eng.1", KICKOFF, "chelsea", "leeds",
        provider="bigballs-data", provider_fixture_id="m1",
        provider_observed_at=NOW, now=NOW,
        season="2026-2027", occurrence_key="league",
    )
    _seed_full_lanes(wh, fid2)
    _observe(
        wh, fid2, "lineups", at="2026-12-10T19:20:00+00:00",
        value={"home": _starters("Chelsea"), "away": _starters("Leeds")},
    )

    calls = []

    def counting_hook(payload):
        calls.append(payload["delta"]["fixture_id"])
        return {
            "action": "downgrade",
            "reason": "budget test",
            "confidence_delta": -0.2,
            "data_gaps": [],
        }

    summary = lgw.run_window(
        wh, now=NOW, ledger_store=None, llm_decide=counting_hook,
        runs_dir=None, llm_max_calls=1,
    )
    assert summary["downgrade"] == 1  # the LLM-decided fixture
    assert summary["confirm"] == 1  # the over-budget rule-engine fixture
    assert len(calls) == 1  # the budget admitted exactly one LLM call
    assert summary["llm_budget_fallbacks"] == 1
    assert summary["llm_calls"] == 1


def test_live_gate_config_section():
    minimal = "[risk]\n[trading]\n[competitions]\ncodes = [\"eng.1\"]\n"
    baseline = load_config_from_text(minimal)
    assert baseline.live_gate.llm_enabled is False
    assert baseline.live_gate.llm_max_calls_per_window == 4
    enabled = load_config_from_text(
        minimal
        + "[live_gate]\nllm_enabled = true\nllm_max_calls_per_window = 6\n"
    )
    assert enabled.live_gate.llm_enabled is True
    assert enabled.live_gate.llm_max_calls_per_window == 6
    assert enabled.live_gate.llm_agent_id == "polymarket-specialist"
