"""Issue #304 regression: the V2 decision capture must be keyed by the
CANONICAL manifest run id, never by the attempt-directory name.

Root cause (run 8e27b68b…, four settled markets 4273050/4273069/
4273088/4277502, all journal_gap): when the T-24 finalize runs its
retry path (``daily_run_dir/t24-attempts/<input-fingerprint>`` — the
path exercised after the T-2 escalation's catch-up research completes
and finalize re-runs), ``_run_v2_decisions`` passed
``research_run_id=run_dir.name`` — the input FINGERPRINT — while the
write side (``persist_dispatch_capture`` via ``delegate_t24_candidate``)
keys the sidecar under ``capture/<manifest_run_id>/<manifest_run_id>-
t24-<candidate>/…``. Every lookup missed: the on-disk sidecar for
``20260918T000408Z-t24-m007/07b7f452…/attempt-1`` existed, but the
bundle assembler searched for ``8e27b68b…-t24-m007`` →
``dispatch_capture_dir_not_found`` ×4 + ``missing_envelope`` ×4.

These tests pin both directions at the ``_run_v2_decisions`` level
(the exact production entry the incident flowed through):

- normal: with the dispatch-capture sidecar present under the
  MANIFEST run id, the retry-path decision binds the envelope bytes
  (inputs/producer-envelope.bin) into the published T24 bundle.
- fail-open: with the sidecar absent, the decision loop never raises;
  the bundle degrades honestly with the
  ``dispatch_capture_dir_not_found`` problem recorded.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from trader.models import FootballMarket, Outcome, OutcomeQuote

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)

RESEARCH_V2 = {
    "market_id": "m1",
    "researched_at": "2026-08-29T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.6", "draw": "0.25", "away": "0.15"},
    "confidence": "medium",
    "evidence": [
        {
            "claim": "home side has full squad",
            "source_url": "https://example.com/news",
            "source_name": "Example",
            "published_at": "2026-08-28T00:00:00+00:00",
        },
        {
            "claim": "away key defender suspended",
            "source_url": "https://other.example.com/news",
            "source_name": "Other Example",
            "published_at": "2026-08-28T00:00:00+00:00",
        },
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away counterattack risk",
    "summary": "home favorite",
}

#: The input-fingerprint-shaped attempt dir name — exactly the shape
#: that mis-keyed the capture lookup before the #304 fix.
ATTEMPT_FINGERPRINT = "8e27b68b4c3de80999b8c6693e73a66718c6e0c0e64eb1a1bb48499925c41dc1"
DISPATCH_ID = "07b7f4522b8b4f97ac7c3271b607b59a"


def _market() -> FootballMarket:
    def quote(outcome, bid, ask):
        return OutcomeQuote(
            outcome=outcome,
            token_id=f"tok-{outcome.value}",
            best_bid=Decimal(bid),
            best_ask=Decimal(ask),
        )

    return FootballMarket(
        market_id="m1",
        event_id="event-m1",
        question="Who wins?",
        competition="epl",
        home_team="Home",
        away_team="Away",
        kickoff_at=NOW + timedelta(hours=5),
        rules="90 minutes",
        rules_verified=True,
        quotes=(
            quote(Outcome.HOME, "0.38", "0.42"),
            quote(Outcome.DRAW, "0.27", "0.31"),
            quote(Outcome.AWAY, "0.16", "0.20"),
        ),
    )


class _FakePublic:
    def __init__(self, markets):
        self.markets = list(markets)

    def scan(self, codes, *, starts_after, starts_before):
        return list(self.markets)

    def refresh_market(self, market_id, *, event_id, league):
        return next(m for m in self.markets if m.market_id == market_id)


def _config():
    from trader.config import (
        AppConfig,
        AutoTradingConfig,
        CompetitionConfig,
        RiskConfig,
        StrategyV2Config,
    )
    from trader.models import ExecutionMode

    return AppConfig(
        risk=RiskConfig(),
        trading={"mode": ExecutionMode.AUTO, "strategy_mode": "conservative"},
        auto_trading=AutoTradingConfig(enabled=True),
        competitions=CompetitionConfig(codes=("epl",)),
        strategy_v2=StrategyV2Config(enabled=True),
    )


def _prepare(tmp_path: Path):
    """Prepared daily run (manifest + snapshot + v2 research +
    COMPLETED_VALID delegation receipt) — the #118 R4 provenance
    contract the incident run satisfied."""
    from trader.daily import prepare_daily_run
    from trader.storage import Storage

    db = tmp_path / "trader.db"
    storage = Storage.open(db)
    storage.initialize(_config().strategies)
    result = prepare_daily_run(
        storage,
        _FakePublic([_market()]),
        ("epl",),
        tmp_path / "runs",
        24,
        NOW,
    )
    daily_dir = tmp_path / "runs" / result.run_id
    # T-24 research artifact under the v2 market-blind contract, in
    # the ATTEMPT dir (the retry-path run_dir _run_v2_decisions sees).
    attempt_dir = daily_dir / "t24-attempts" / ATTEMPT_FINGERPRINT
    (attempt_dir / "research").mkdir(parents=True)
    (attempt_dir / "research" / "m001.json").write_text(
        json.dumps(RESEARCH_V2), encoding="utf-8"
    )
    # truthful provenance: a valid delegation receipt keyed by the
    # MANIFEST run id (where the write side also keys the sidecar).
    (daily_dir / "delegations.jsonl").write_text(
        json.dumps(
            {
                "task_id": f"{result.run_id}-t24-m001",
                "phase": "t24_research",
                "subject_id": "m001",
                "run_id": result.run_id,
                "dispatch_id": DISPATCH_ID,
                "attempt": 1,
                "requested_model": "kimi/k3",
                "effective_model": "kimi/k3",
                "status": "completed_valid",
                "validation_result": "valid",
                "output_artifact": str(
                    attempt_dir / "research" / "m001.json"
                ),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    storage.sync_remote_state(
        [], [], [], NOW,
        account={"cash": "500", "position_value": "0", "equity": "500"},
    )
    manifest = json.loads(
        (daily_dir / "candidates.json").read_text(encoding="utf-8")
    )
    return storage, result.run_id, manifest, attempt_dir


def _write_dispatch_sidecar(runs_dir: Path, run_id: str) -> None:
    """The write-side shape of persist_dispatch_capture: capture/
    <manifest_run_id>/<manifest_run_id>-t24-<cand>/<dispatch>/attempt-N."""
    d = (
        runs_dir / "capture" / run_id / f"{run_id}-t24-m001"
        / DISPATCH_ID / "attempt-1"
    )
    d.mkdir(parents=True)
    (d / "envelope.json").write_text(
        "# polymarket-specialist delegation envelope v2\n"
        + json.dumps(
            {"task_id": f"{run_id}-t24-m001", "dispatch_id": DISPATCH_ID}
        )
        + "\n",
        encoding="utf-8",
    )
    (d / "prompt-message.bin").write_bytes(b"research market m1")
    (d / "identity.json").write_text(
        json.dumps(
            {
                "requested_model": "kimi/k3",
                "effective_model": "kimi/k3",
                "fallback_used": False,
                "attempt": 1,
                "dispatch_id": DISPATCH_ID,
            }
        ),
        encoding="utf-8",
    )


def _hermetic_capture(monkeypatch, tmp_path: Path) -> Path:
    """Redirect every capture default (bundle store root + default
    runs dir + finalize journal dir) under tmp_path so the test never
    touches the repo's live data/ or runs/ trees."""
    import trader.replay.pipeline_hooks as ph

    monkeypatch.setattr(ph, "_REPO_ROOT", tmp_path)
    real_finalize = ph.finalize_v2_decision_capture

    def _finalize(cap, *, runs_dir, **kwargs):
        return real_finalize(cap, runs_dir=tmp_path / "runs", **kwargs)

    monkeypatch.setattr(ph, "finalize_v2_decision_capture", _finalize)
    (tmp_path / "data").mkdir(exist_ok=True)  # BundleStore root
    return tmp_path / "data" / "replay-bundles"


def _run_decisions(tmp_path, monkeypatch, storage, run_id, manifest, attempt_dir):
    from trader import daily

    monkeypatch.setattr(
        daily, "DEFAULT_LEDGERS_PATH", tmp_path / "ledgers.sqlite3"
    )
    # mirror the production finalize: the SAME frozen per-candidate
    # snapshot identities threaded into the v2 pass
    frozen = {}
    for c in manifest["candidates"]:
        snap = storage.latest_market_snapshot(c["market_id"])
        frozen[c["candidate_key"]] = snap
    return daily._run_v2_decisions(
        storage=storage,
        config=_config(),
        runs_dir=tmp_path / "runs",
        run_dir=attempt_dir,  # name == INPUT FINGERPRINT (#304 shape)
        manifest=daily.DailyManifest.model_validate(manifest),
        now=NOW,
        frozen_snapshots=frozen,
    )


def test_retry_attempt_dir_binds_sidecar_under_manifest_run_id(
    tmp_path, monkeypatch
):
    """With the sidecar present under the MANIFEST run id (the write
    side's key), the retry-path decision binds the exact envelope
    bytes — the bundle carries inputs/producer-envelope.bin instead
    of degrading to dispatch_capture_dir_not_found."""
    storage, run_id, manifest, attempt_dir = _prepare(tmp_path)
    bundles_root = _hermetic_capture(monkeypatch, tmp_path)
    _write_dispatch_sidecar(tmp_path / "runs", run_id)

    results = _run_decisions(
        tmp_path, monkeypatch, storage, run_id, manifest, attempt_dir
    )
    assert results, "v2 decision loop produced no entries"
    assert results[0]["status"] not in ("skipped", "internal_error")

    bundles = sorted(bundles_root.glob("T24-m1-*"))
    assert len(bundles) == 1, f"expected one published T24 bundle, got {bundles}"
    manifest_json = json.loads(
        (bundles[0] / "manifest.json").read_text(encoding="utf-8")
    )
    # the capture lineage/run key is the manifest run id, NOT the
    # attempt-dir fingerprint (the #304 regression)
    # NOTE: this also documents the lineage-key MIGRATION — pre-#305
    # retry path wrote lineage entries keyed by the input fingerprint
    # (see P2 in PR review); two historical PAPER orders from the 9/20
    # run carry fingerprint keys. Both markets are settled and cannot
    # re-finalize, so the mismatch is dormant; new writes always use
    # manifest run id.
    assert run_id in manifest_json.get("run_id", "")
    assert ATTEMPT_FINGERPRINT not in manifest_json.get("run_id", "")
    # envelope sidecar actually bound (the missing_envelope half of #304)
    envelope = bundles[0] / "inputs" / "producer-envelope.bin"
    assert envelope.is_file()
    assert b"research market m1" == (
        bundles[0] / "inputs" / "prompt-template.bin"
    ).read_bytes()


def test_missing_sidecar_degrades_fail_open_without_raising(
    tmp_path, monkeypatch
):
    """No dispatch-capture sidecar on disk: the decision loop still
    completes (fail-open — capture NEVER blocks the trading path) and
    the bundle degrades honestly with the
    dispatch_capture_dir_not_found problem, never a guessed envelope."""
    storage, run_id, manifest, attempt_dir = _prepare(tmp_path)
    bundles_root = _hermetic_capture(monkeypatch, tmp_path)

    results = _run_decisions(
        tmp_path, monkeypatch, storage, run_id, manifest, attempt_dir
    )
    # the decision itself completed; only the capture degraded
    assert results and results[0]["status"] not in ("internal_error",)

    bundles = sorted(bundles_root.glob("T24-m1-*"))
    assert len(bundles) == 0, (
        "a bundle with unresolved problems must NOT be published "
        "(#249 R1 P1-5: journal-only, honest journal_gap)"
    )
    # the degradation is journaled under the MANIFEST run id with the
    # exact #304 failure codes — fail-open, never raised
    journal = (
        tmp_path / "runs" / "capture" / run_id / "failures.jsonl"
    )
    assert journal.is_file()
    codes = {
        json.loads(line)["reason_code"]
        for line in journal.read_text("utf-8").splitlines()
        if line.strip()
    }
    assert "dispatch_capture_dir_not_found" in codes
