"""#281 PR-B: T-2 phase decision-side bundle assembler (G1).

Regression set for ``capture_v2_t2_decision_bundle`` +
``resolve_t2_producer_request`` (pipeline_hooks) and the
``finalize_t2_run`` wiring:

- assembly success (publishes into the EXISTING replay-bundles layout)
- fail-open on assembly failure (journal only, never raises)
- write-once conflict: old bundle preserved, conflict journaled
- idempotent retry of identical bytes
- poisoned dispatch sidecar refuses publication
- the T-2 finalize path keeps running when the capture module cannot
  even be imported (import-level fail-open, PR#259 R3 precedent)
- end-to-end wiring through ``finalize_t2_run``
"""

import json
import logging
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from trader.replay import pipeline_hooks as hooks
from trader.replay.pipeline_hooks import (
    capture_v2_t2_decision_bundle,
    persist_t2_dispatch_capture,
    read_capture_failures,
    resolve_t2_producer_request,
)

SHA = "1" * 40
MARKET = "m-t2-001"
RUN = "20260919T120000Z"


def _sidecars(runs, *, poisoned: bool = False) -> None:
    """Write a flat-legacy T24 dispatch sidecar + a t2-dispatch one."""
    task = runs / "capture" / RUN / f"{RUN}-t24-m001"
    task.mkdir(parents=True, exist_ok=True)
    (task / "envelope.json").write_text(
        json.dumps({"task_id": f"{RUN}-t24-m001", "model": "k3"}), "utf-8"
    )
    (task / "prompt-message.bin").write_bytes(b"t24 research prompt")
    (task / "identity.json").write_text(
        json.dumps(
            {
                "requested_model": "k3",
                "effective_model": "k3",
                "fallback_used": False,
                "attempt": 1,
                "dispatch_id": "d-001",
            }
        ),
        "utf-8",
    )
    if poisoned:
        (task / "conflict.json").write_text("{}", "utf-8")
    persist_t2_dispatch_capture(
        runs_dir=runs,
        run_id="occ-1",
        workflow_id="wf-1",
        market_id=MARKET,
        attempt=2,
        prompt="t2 recheck directive",
        command="python trader.py automation tick",
        scheduled_for="2026-09-19T10:00:00+00:00",
        lease_expires_at="2026-09-19T10:30:00+00:00",
    )


def _forecast(
    lineage: str,
    *,
    p: str = "0.45",
    decision_at: str = "2026-09-19T10:00:00+00:00",
) -> bytes:
    return json.dumps(
        {
            "market_id": MARKET,
            "snapshot_id": 7,
            "decision_at": decision_at,
            "lineage_key": lineage,
            "p_raw": {"home": p, "draw": "0.30", "away": "0.25"},
            "p_calibrated": {"home": p, "draw": "0.30", "away": "0.25"},
            "q_mid": {"home": "0.40", "draw": "0.30", "away": "0.25"},
            "best_bid": {"home": "0.38", "draw": "0.28", "away": "0.23"},
            "best_ask": {"home": "0.42", "draw": "0.32", "away": "0.27"},
            "spread": {"home": "0.04", "draw": "0.04", "away": "0.04"},
            "fees": {"home": "0", "draw": "0", "away": "0"},
        },
        sort_keys=True,
    ).encode()


def _cf_rows(lineage: str, *, p: str = "0.45") -> list[dict]:
    out = []
    for o, prob, bid, ask in (
        ("home", p, "0.38", "0.42"),
        ("draw", "0.30", "0.28", "0.32"),
        ("away", "0.25", "0.23", "0.27"),
    ):
        out.append(
            {
                "outcome": o,
                "q_mid": str((Decimal(bid) + Decimal(ask)) / 2),
                "best_bid": bid,
                "best_ask": ask,
                "entry_cost": ask,
                "spread": str(Decimal(ask) - Decimal(bid)),
                "fees": "0",
                "p_raw": prob,
                "p_trade": prob,
                "forecast_edge": str(Decimal(prob) - Decimal(ask)),
                "net_edge": str(Decimal(prob) - Decimal(ask)),
                "size": "0",
                "stake": "0",
                "lineage_key": lineage,
            }
        )
    return out


def _market_snapshot() -> dict:
    return {
        "market_id": MARKET,
        "snapshot_id": 7,
        "quotes": [
            {
                "outcome": o,
                "q_mid": q,
                "best_bid": b,
                "best_ask": a,
            }
            for o, q, b, a in (
                ("home", "0.40", "0.38", "0.42"),
                ("draw", "0.30", "0.28", "0.32"),
                ("away", "0.25", "0.23", "0.27"),
            )
        ],
    }


def _call(runs, store, *, lineage="l-t2-1", p="0.45", poisoned=False):
    _sidecars(runs / "runs", poisoned=poisoned)
    return capture_v2_t2_decision_bundle(
        store_root=store,
        runs_dir=runs / "runs",
        research_run_id=RUN,
        market_id=MARKET,
        lineage_key=lineage,
        decision_at="2026-09-19T10:00:00+00:00",
        decision_cutoff="2026-09-19T12:00:00+00:00",
        research_regime="B",
        repo_sha=SHA,
        candidate_key="m001",
        research_json=b'{"market_id": "%s"}' % MARKET.encode(),
        forecast_payload=_forecast(lineage, p=p),
        counterfactual_rows=_cf_rows(lineage, p=p),
        market_snapshot=_market_snapshot(),
        snapshot_id=7,
        config_bytes=b'{"phase": "T2"}',
        strategy_bytes=b'{"strategy": "football_1x2_bounded_loss"}',
        sizing_bytes=b'{"size": "0"}',
        risk_snapshot_bytes=b'{"equity": null}',
        calibration_version="none:t2-revision",
        research_schema_bytes=b'{"type": "object"}',
        t2_revision_evidence=b'{"kind": "t2_probability_revision"}',
        t2_strategy_plan_bytes=b'{"phase": "T2"}',
    )


def test_t2_bundle_assembles_and_publishes(tmp_path):
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()
    assert _call(runs, store) is True
    bundles = list((store / "replay-bundles").iterdir())
    assert len(bundles) == 1
    manifest = json.loads((bundles[0] / "manifest.json").read_text("utf-8"))
    assert manifest["phase"] == "T2"
    assert manifest["capture_level"] == "assembled_partial"
    assert (bundles[0] / "inputs" / "t2-producer-request.bin").read_bytes() == (
        b"t2 recheck directive"
    )
    assert (bundles[0] / "inputs" / "t2-revision-evidence.json").is_file()
    assert (bundles[0] / "outputs" / "strategy-plan.json").is_file()
    # producer request resolved from the LATEST t2-dispatch attempt
    resolved = resolve_t2_producer_request(runs / "runs", market_id=MARKET)
    assert resolved is not None and resolved[0] == b"t2 recheck directive"
    # no capture-failure journal entries on success
    assert read_capture_failures(runs / "runs", RUN) == []


def test_t2_bundle_idempotent_retry(tmp_path):
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()
    assert _call(runs, store) is True
    assert _call(runs, store) is True  # identical bytes: idempotent
    assert len(list((store / "replay-bundles").iterdir())) == 1
    assert read_capture_failures(runs / "runs", RUN) == []


def test_t2_bundle_conflict_preserves_old_and_journals(tmp_path):
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()
    assert _call(runs, store) is True
    bundle = next((store / "replay-bundles").iterdir())
    before = (bundle / "manifest.json").read_bytes()
    # conflicting re-publication: same lineage, different forecast
    assert _call(runs, store, p="0.55") is False
    assert (bundle / "manifest.json").read_bytes() == before
    codes = {r["reason_code"] for r in read_capture_failures(runs / "runs", RUN)}
    assert codes & {
        "hash_mismatch",
        "evidence_binding_failed",
    }


def test_t2_bundle_missing_evidence_fail_open(tmp_path):
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()
    (runs / "runs").mkdir(parents=True)
    ok = capture_v2_t2_decision_bundle(
        store_root=store,
        runs_dir=runs / "runs",
        research_run_id=RUN,
        market_id=MARKET,
        lineage_key="l-miss",
        decision_at="2026-09-19T10:00:00+00:00",
        decision_cutoff="2026-09-19T12:00:00+00:00",
        research_regime="B",
        repo_sha=SHA,
        candidate_key="m001",
        research_json=b"{}",
        forecast_payload=_forecast("l-miss"),
        counterfactual_rows=_cf_rows("l-miss"),
        market_snapshot=_market_snapshot(),
        snapshot_id=7,
        config_bytes=b"{}",
        strategy_bytes=b"{}",
        sizing_bytes=b"{}",
        risk_snapshot_bytes=b"{}",
        calibration_version="none:t2-revision",
        research_schema_bytes=b"{}",
    )
    assert ok is False
    assert not (store / "replay-bundles").exists()
    codes = {r["reason_code"] for r in read_capture_failures(runs / "runs", RUN)}
    assert "dispatch_capture_dir_not_found" in codes


def test_t2_bundle_poisoned_sidecar_refuses_publish(tmp_path):
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()
    assert _call(runs, store, poisoned=True) is False
    assert not (store / "replay-bundles").exists()
    codes = {r["reason_code"] for r in read_capture_failures(runs / "runs", RUN)}
    assert "dispatch_capture_conflict" in codes


def test_t2_bundle_hook_crash_never_raises(tmp_path, monkeypatch):
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()

    def boom(self):
        raise RuntimeError("hook crash")

    monkeypatch.setattr(hooks.DecisionTimeCapture, "safe_finalize", boom)
    assert _call(runs, store) is False  # fail-open, no raise
    codes = {r["reason_code"] for r in read_capture_failures(runs / "runs", RUN)}
    assert "capture_hook_exception" in codes


# ── wiring: finalize_t2_run ─────────────────────────────────────────


@pytest.fixture
def storage(tmp_path):
    from trader.storage import Storage

    db = Storage.open(tmp_path / "trader.db")
    db.initialize(_config().strategies)
    yield db
    db.close()


NOW = datetime(2026, 7, 13, 12, tzinfo=UTC)


class FakePublic:
    def __init__(self, markets):
        self.markets = list(markets)

    def scan(self, codes, *, starts_after, starts_before):
        return list(self.markets)

    def refresh_market(self, market_id, *, event_id, league):
        return next(
            m for m in self.markets if m.market_id == market_id
        )


def _market(market_id, home, away, kickoff):
    from trader.models import FootballMarket, Outcome, OutcomeQuote

    return FootballMarket(
        market_id=market_id,
        event_id=f"event-{market_id}",
        question=f"{home} vs {away}",
        competition="epl",
        home_team=home,
        away_team=away,
        kickoff_at=kickoff,
        rules="Regulation time including stoppage.",
        rules_verified=True,
        quotes=tuple(
            OutcomeQuote(
                outcome=outcome,
                token_id=f"yes-{outcome.value}",
                best_bid=bid,
                best_ask=ask,
                min_order_size=Decimal("1"),
                tick_size=Decimal("0.01"),
            )
            for outcome, bid, ask in (
                (Outcome.HOME, Decimal("0.38"), Decimal("0.42")),
                (Outcome.DRAW, Decimal("0.28"), Decimal("0.32")),
                (Outcome.AWAY, Decimal("0.23"), Decimal("0.27")),
            )
        ),
    )


def _v2_research(path, market_id, *, home="0.45", draw="0.30", away="0.25"):
    path.write_text(
        json.dumps(
            {
                "market_id": market_id,
                "researched_at": "2026-07-13T12:30:00+00:00",
                "forecast_probabilities": {
                    "home": home,
                    "draw": draw,
                    "away": away,
                },
                "confidence": "high",
                "evidence": [
                    {
                        "claim": "Home profile stronger.",
                        "source_url": "https://example.com/news",
                        "source_name": "Example",
                        "published_at": "2026-07-13T00:00:00+00:00",
                        "supports": "home",
                        "reliability_note": "fixture",
                    }
                ],
                "veto_reasons": [],
                "limitations": [],
                "contrary_case": "Away counters.",
                "summary": "Home edge.",
            }
        ),
        encoding="utf-8",
    )


def _config():
    from trader.config import AppConfig

    return AppConfig.model_validate(
        {
            "risk": {},
            "trading": {"strategy_mode": "conservative"},
            "competitions": {"codes": ["epl"]},
        }
    )


def _preflight(strategy_id, now, ready=True):
    from tests.test_daily import _preflight_report

    return _preflight_report(strategy_id, ready=ready)


def _t2_flow(tmp_path, storage, monkeypatch):
    from trader.daily import (
        finalize_daily_run,
        finalize_t2_run,
        prepare_daily_run,
        prepare_t2_run,
    )

    runs = tmp_path / "runs"
    # keep the default bundle store + runs hermetic under tmp_path
    monkeypatch.setattr(hooks, "_REPO_ROOT", tmp_path)
    (tmp_path / "data").mkdir()
    market = _market("m1", "Home", "Away", NOW + timedelta(hours=5))
    public = FakePublic([market])
    prepared = prepare_daily_run(
        storage, public, ("epl",), runs, 24, NOW
    )
    _v2_research(prepared.research_dir / "m001.json", "m1")
    finalize_daily_run(
        storage,
        _config(),
        runs,
        prepared.run_id,
        NOW,
        lambda sid, now: _preflight(sid, now),
    )
    recheck = NOW + timedelta(hours=3, minutes=30)
    scoped = prepare_t2_run(
        storage,
        public,
        runs,
        prepared.run_id,
        2,
        recheck,
        candidate_key="m001",
    )
    _v2_research(
        scoped.run_dir / "research" / "m001.json",
        "m1",
        home="0.50",
        draw="0.27",
        away="0.23",
    )
    # T24 dispatch sidecar (flat-legacy layout) + t2-dispatch claim
    task = runs / "capture" / prepared.run_id / f"{prepared.run_id}-t24-m001"
    task.mkdir(parents=True)
    (task / "envelope.json").write_text("{}", "utf-8")
    (task / "prompt-message.bin").write_bytes(b"t24 prompt")
    (task / "identity.json").write_text(
        json.dumps(
            {
                "requested_model": "k3",
                "effective_model": "k3",
                "fallback_used": False,
                "attempt": 1,
            }
        ),
        "utf-8",
    )
    persist_t2_dispatch_capture(
        runs_dir=runs,
        run_id=f"{prepared.run_id}-occ1",
        workflow_id="wf",
        market_id="m1",
        attempt=1,
        prompt="t2 directive",
        command="tick",
        scheduled_for=recheck.isoformat(),
        lease_expires_at=(recheck + timedelta(minutes=30)).isoformat(),
    )
    result = finalize_t2_run(
        storage,
        _config(),
        runs,
        prepared.run_id,
        recheck,
        lambda sid, now: _preflight(sid, now),
        candidate_key="m001",
    )
    return runs, prepared.run_id, result


def test_finalize_t2_run_wires_decision_bundle(tmp_path, storage, monkeypatch):
    runs, run_id, result = _t2_flow(tmp_path, storage, monkeypatch)
    assert result.plan.phase == "T2"
    store = tmp_path / "data" / "replay-bundles"
    bundles = list(store.iterdir())
    assert len(bundles) == 1
    manifest = json.loads(
        (bundles[0] / "manifest.json").read_text("utf-8")
    )
    assert manifest["phase"] == "T2"
    assert manifest["lineage_key"] == f"{run_id}:m1:t2"
    revision = json.loads(
        (bundles[0] / "inputs" / "t2-revision-evidence.json").read_text(
            "utf-8"
        )
    )
    assert revision["t2_probabilities"]["home"] == "0.50"
    assert revision["t24_probabilities"]["home"] == "0.45"
    assert (
        bundles[0] / "inputs" / "t2-producer-request.bin"
    ).read_bytes() == b"t2 directive"
    assert read_capture_failures(runs, run_id) == []


def test_finalize_t2_run_survives_capture_import_failure(
    tmp_path, storage, monkeypatch, caplog
):
    import trader.daily as daily_mod

    real_import = __builtins__["__import__"] if isinstance(
        __builtins__, dict
    ) else __builtins__.__import__

    def fake_import(name, *args, **kwargs):
        if name == "trader.replay.pipeline_hooks":
            raise ImportError("capture module broken (#281 test)")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    with caplog.at_level(logging.ERROR):
        runs, run_id, result = _t2_flow(tmp_path, storage, monkeypatch)
    assert result.plan.phase == "T2"
    # the T-2 finalize path completed; only a fail-open log remains
    assert any("fail-open" in r.message for r in caplog.records)
    # the import-failure branch is exercised directly too
    assert daily_mod._capture_t2_decision_bundles(
        storage=storage,
        runs_dir=tmp_path / "runs",
        daily_run_dir=tmp_path / "runs" / run_id,
        run_dir=tmp_path / "runs" / run_id,
        research_folder="research-t2",
        manifest=None,  # not reached: the import guard returns first
        decisions=(),
        now=NOW,
        plan_path=tmp_path / "runs" / "plan.json",
    ) is None
    assert "trader.replay.pipeline_hooks" in sys.modules


# ── #284 review regressions ────────────────────────────────────────


def test_p22_attempt_ordinal_compares_numerically(tmp_path):
    """attempt-10 must beat attempt-2 (never a lexicographic sort)."""
    runs = tmp_path / "runs"
    for n, prompt in ((2, "attempt two"), (10, "attempt ten")):
        persist_t2_dispatch_capture(
            runs_dir=runs,
            run_id="occ-a",
            workflow_id="wf",
            market_id=MARKET,
            attempt=n,
            prompt=prompt,
            command="tick",
            scheduled_for="2026-09-19T10:00:00+00:00",
            lease_expires_at="2026-09-19T10:30:00+00:00",
        )
    resolved = resolve_t2_producer_request(runs, market_id=MARKET)
    assert resolved is not None and resolved[0] == b"attempt ten"


def test_p22_cross_run_latest_by_recorded_at_not_run_name(tmp_path):
    """The cross-run winner is the LATEST claim (recorded_at), never
    the lexicographically-largest run name — another run's claim for
    the same market must not be bound."""
    runs = tmp_path / "runs"
    persist_t2_dispatch_capture(  # later claim, lexicographically SMALLER run
        runs_dir=runs,
        run_id="aaa-early-name",
        workflow_id="wf",
        market_id=MARKET,
        attempt=1,
        prompt="newest claim",
        command="tick",
        scheduled_for="2026-09-19T10:00:00+00:00",
        lease_expires_at="2026-09-19T10:30:00+00:00",
    )
    persist_t2_dispatch_capture(  # older claim, lexicographically larger run
        runs_dir=runs,
        run_id="zzz-late-name",
        workflow_id="wf",
        market_id=MARKET,
        attempt=1,
        prompt="older claim",
        command="tick",
        scheduled_for="2026-09-19T09:00:00+00:00",
        lease_expires_at="2026-09-19T09:30:00+00:00",
    )
    _set_recorded_at(runs, "aaa-early-name", MARKET, "2026-09-19T10:05:00Z")
    _set_recorded_at(runs, "zzz-late-name", MARKET, "2026-09-19T09:05:00Z")
    resolved = resolve_t2_producer_request(runs, market_id=MARKET)
    assert resolved is not None and resolved[0] == b"newest claim"
    # run_id narrowing: a caller that knows its occurrence run only
    # ever resolves that run's claim
    narrowed = resolve_t2_producer_request(
        runs, market_id=MARKET, run_id="zzz-late-name"
    )
    assert narrowed is not None and narrowed[0] == b"older claim"


def _set_recorded_at(runs, run_id, market, stamp):
    """Pin a claim sidecar's identity recorded_at (deterministic
    cross-run ordering even when both claims persist in the same
    test instant)."""
    ident = (
        runs / "capture" / run_id / "t2-dispatch" / market / "attempt-1"
    ) / "identity.json"
    payload = json.loads(ident.read_text("utf-8"))
    payload["recorded_at"] = stamp
    ident.write_text(json.dumps(payload), "utf-8")


def test_p23_next_t2_bundle_attempt_reuse_and_advance(tmp_path):
    from trader.replay.pipeline_hooks import next_t2_bundle_attempt

    store = tmp_path / "store"
    store.mkdir()
    lineage = "l-p23"
    # empty store → attempt 1
    assert (
        next_t2_bundle_attempt(
            store, market_id=MARKET, lineage_key=lineage
        )
        == 1
    )
    # publish occurrence 1 (same decision_at as the retry below)
    assert (
        _call(tmp_path, store, lineage=lineage, p="0.45") is True
    )
    # idempotent retry (same decision_at) → reuse attempt 1
    assert (
        next_t2_bundle_attempt(
            store,
            market_id=MARKET,
            lineage_key=lineage,
            decision_at="2026-09-19T10:00:00+00:00",
        )
        == 1
    )
    # a SECOND review (new decision_at → new evidence) → attempt 2
    assert (
        next_t2_bundle_attempt(
            store,
            market_id=MARKET,
            lineage_key=lineage,
            decision_at="2026-09-19T11:30:00+00:00",
        )
        == 2
    )


def test_p23_second_recheck_keeps_both_bundles(tmp_path):
    """A second T-2 review of the same run+market publishes its OWN
    bundle (a2) instead of dying on the attempt-1 BundleConflict."""
    from trader.replay.pipeline_hooks import next_t2_bundle_attempt

    store = tmp_path / "store"
    store.mkdir()
    lineage = "l-p23b"
    assert _call(tmp_path / "trees", store, lineage=lineage, p="0.45") is True
    attempt2 = next_t2_bundle_attempt(
        store,
        market_id=MARKET,
        lineage_key=lineage,
        decision_at="2026-09-19T11:30:00+00:00",  # a NEW occurrence
    )
    assert attempt2 == 2
    second_at = "2026-09-19T11:30:00+00:00"
    ok = capture_v2_t2_decision_bundle(
        store_root=store,
        runs_dir=tmp_path / "trees" / "runs",
        research_run_id=RUN,
        market_id=MARKET,
        lineage_key=lineage,
        attempt=attempt2,
        decision_at=second_at,
        decision_cutoff="2026-09-19T12:00:00+00:00",
        research_regime="B",
        repo_sha=SHA,
        candidate_key="m001",
        research_json=b'{"market_id": "m-t2-001"}',
        forecast_payload=_forecast(
            lineage, p="0.47", decision_at=second_at
        ),
        counterfactual_rows=_cf_rows(lineage, p="0.47"),
        market_snapshot=_market_snapshot(),
        snapshot_id=7,
        config_bytes=b'{"phase": "T2"}',
        strategy_bytes=b'{"strategy": "football_1x2_bounded_loss"}',
        sizing_bytes=b'{"size": "0"}',
        risk_snapshot_bytes=b'{"equity": null}',
        calibration_version="none:t2-revision",
        research_schema_bytes=b'{"type": "object"}',
        t2_revision_evidence=b'{"kind": "t2_probability_revision", "n": 2}',
        t2_strategy_plan_bytes=b'{"phase": "T2"}',
    )
    assert ok is True
    bundles = sorted(
        (store / "replay-bundles").iterdir(),
        key=lambda d: d.name,
    )
    assert len(bundles) == 2
    assert bundles[0].name.endswith("-a1")
    assert bundles[1].name.endswith("-a2")
    assert read_capture_failures(tmp_path / "trees" / "runs", RUN) == []


def test_p21_early_exit_retry_recaptures_lost_bundle(
    tmp_path, storage, monkeypatch
):
    """P2-1: a crash after the plan write but before capture must not
    silently lose the bundle — the idempotent early-exit retries the
    capture and republishes it (byte-identical, attempt 1)."""
    runs, run_id, result = _t2_flow(tmp_path, storage, monkeypatch)
    store = tmp_path / "data" / "replay-bundles"
    bundles = list(store.iterdir())
    assert len(bundles) == 1
    import shutil

    shutil.rmtree(bundles[0])  # simulate the crash-lost bundle
    from trader.daily import finalize_t2_run as _finalize

    retry = _finalize(
        storage,
        _config(),
        runs,
        run_id,
        NOW + timedelta(hours=4),
        lambda sid, now: _preflight(sid, now),
        candidate_key="m001",
    )
    assert retry.plan.phase == "T2"  # early-exit still returns the plan
    republished = list(store.iterdir())
    assert len(republished) == 1  # bundle recaptured, exactly once
    manifest = json.loads(
        (republished[0] / "manifest.json").read_text("utf-8")
    )
    assert manifest["lineage_key"] == f"{run_id}:m1:t2"
    assert read_capture_failures(runs, run_id) == []


def test_p31_poisoned_sidecar_journals_conflict_once(tmp_path):
    """P3-1: the poison marker is journaled exactly ONCE (the inner
    _bind_sidecar_evidence choke-point), never duplicated."""
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()
    assert _call(runs, store, poisoned=True) is False
    entries = [
        r
        for r in read_capture_failures(runs / "runs", RUN)
        if r["reason_code"] == "dispatch_capture_conflict"
    ]
    assert len(entries) == 1


def test_p32_public_t2_evidence_entry(tmp_path):
    """P3-2: DecisionTimeCapture.capture_t2_evidence is the public
    typed entry (no private _put from the wiring layer); non-T2
    paths are refused with a recorded reason."""
    from trader.replay.capture import DecisionTimeCapture
    from trader.replay.contract import BundleStore

    cap = DecisionTimeCapture(
        store=BundleStore(tmp_path / "store"),
        market_id=MARKET,
        phase="T2",
        lineage_key="l-p32",
        decision_at="2026-09-19T10:00:00+00:00",
        decision_cutoff="2026-09-19T12:00:00+00:00",
        research_regime="B",
        repo_sha=SHA,
    )
    assert cap.capture_t2_evidence("inputs/t2-revision-evidence.json", b"x")
    assert cap.capture_t2_evidence(
        "inputs/t2-revision-evidence.json", b"x"
    )  # idempotent
    assert not cap.capture_t2_evidence("inputs/other.bin", b"x")
    assert any(
        p.reason_code == "evidence_binding_failed"
        for p in cap._problems  # noqa: SLF001 — white-box assertion
    )


def test_p33_missing_t2_claim_sidecar_has_own_reason_code(tmp_path):
    """P3-3: a missing t2-dispatch CLAIM sidecar journals the distinct
    t2_dispatch_capture_dir_not_found (detail names the source), kept
    apart from the T24 dispatch_capture_dir_not_found."""
    store, runs = tmp_path / "store", tmp_path / "trees"
    store.mkdir()
    # T24 sidecar present, but NO t2-dispatch claim sidecar
    _sidecars(runs / "runs")
    t2dir = runs / "runs" / "capture" / "occ-1" / "t2-dispatch"
    import shutil

    shutil.rmtree(t2dir)
    ok = capture_v2_t2_decision_bundle(
        store_root=store,
        runs_dir=runs / "runs",
        research_run_id=RUN,
        market_id=MARKET,
        lineage_key="l-p33",
        decision_at="2026-09-19T10:00:00+00:00",
        decision_cutoff="2026-09-19T12:00:00+00:00",
        research_regime="B",
        repo_sha=SHA,
        candidate_key="m001",
        research_json=b'{"market_id": "m-t2-001"}',
        forecast_payload=_forecast("l-p33"),
        counterfactual_rows=_cf_rows("l-p33"),
        market_snapshot=_market_snapshot(),
        snapshot_id=7,
        config_bytes=b'{"phase": "T2"}',
        strategy_bytes=b'{"strategy": "football_1x2_bounded_loss"}',
        sizing_bytes=b'{"size": "0"}',
        risk_snapshot_bytes=b'{"equity": null}',
        calibration_version="none:t2-revision",
        research_schema_bytes=b'{"type": "object"}',
        t2_revision_evidence=b'{"kind": "t2_probability_revision"}',
        t2_strategy_plan_bytes=b'{"phase": "T2"}',
    )
    assert ok is False
    entries = read_capture_failures(runs / "runs", RUN)
    codes = {r["reason_code"] for r in entries}
    assert "t2_dispatch_capture_dir_not_found" in codes
    assert "dispatch_capture_dir_not_found" not in codes  # T24 was there
    detail = next(
        r["detail"]
        for r in entries
        if r["reason_code"] == "t2_dispatch_capture_dir_not_found"
    )
    assert "t2-dispatch claim sidecar" in detail
