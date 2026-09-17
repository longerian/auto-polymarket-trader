"""PR #249 R2 review regressions (GitHub review 5231782067).

Four groups named by the review:

1. P0 — write-once conflict poisons the sidecar; resolver refuses to
   publish a bundle from it; concurrent writers never produce a
   mixed envelope/prompt/identity triple.
2. P1-1 — ``capture_level`` is required in the manifest, unknown
   degrades to ``assembled_partial``, and the hand-assembled hook
   never accepts ``exact``.
3. P1-2 — settlement labels are idempotent against the COMPLETE
   ledger-derived settled set (real LedgerStore, stateful).
4. P1-3 — capture-failure journal: SSOT reason codes, fail-closed
   reader, concurrent append, fsync crash-durability.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trader.ledgers import LedgerStore
from trader.replay.capture import DecisionTimeCapture
from trader.replay.contract import (
    BundleStore,
    ReplayBundleManifestV1,
    sha256_bytes,
)
from trader.replay.pipeline_hooks import (
    CONFLICT_MARKER_NAME,
    CaptureJournalError,
    DispatchCaptureConflictError,
    capture_v2_decision_bundle,
    persist_dispatch_capture,
    read_capture_failures,
    record_capture_failure,
    record_dispatch_capture_fallback,
)

REPO_SHA = "a" * 40


# -- shared fixture builders -------------------------------------------------


def _seed_ledger(tmp_path: Path, market_id: str) -> LedgerStore:
    """REAL LedgerStore: 1 forecast + 3 counterfactuals + 1 executed.

    #249 R3 P1-2: rows carry the SAME lineage as the bundle manifest
    ("m002-T24-a1" — what ``_bundle_ok`` publishes), so the
    exact-lineage label attribution matches this fixture."""
    ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
    ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
    probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
    ledgers.record_forecast(
        market_id=market_id,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key="m002-T24-a1",
        p_raw=probs,
        p_calibrated=probs,
        calibration_version="identity-v0",
        provenance={"code_revision": "f" * 40},
        q_mid=probs,
        best_bid={k: "0.4" for k in probs},
        best_ask={k: "0.6" for k in probs},
        spread={k: "0.2" for k in probs},
        selected_outcome="home",
    )
    for outcome in ("home", "draw", "away"):
        ledgers.record_counterfactual(
            market_id=market_id,
            decision_ts=ts,
            snapshot_ts=ts,
            snapshot_id=42,
            lineage_key=f"m002-T24-a1:{outcome}",
            outcome=outcome,
            q_mid=probs,
            best_bid={k: "0.4" for k in probs},
            best_ask={k: "0.6" for k in probs},
            entry_cost=Decimal("0.55"),
            p_raw=probs,
            p_trade=probs,
            forecast_edge=Decimal("-0.1"),
            net_edge=Decimal("-0.1"),
            counterfactual_size=Decimal("0"),
            counterfactual_stake=Decimal("0"),
        )
    ledgers.record_executed(
        market_id=market_id,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key="m002-T24-a1:home",
        outcome="home",
        planned_entry_cost=Decimal("0.55"),
        net_edge=Decimal("0.02"),
        size=Decimal("10"),
        fill_price=Decimal("0.56"),
        fee=Decimal("0.01"),
    )
    return ledgers


def _seed_sidecar(
    runs: Path, run_id: str, task_id: str, dispatch_id: str,
    msg: bytes, *, attempt: int = 1,
) -> None:
    msg_path = runs / f"{dispatch_id}.a{attempt}.bin"
    msg_path.parent.mkdir(parents=True, exist_ok=True)
    msg_path.write_bytes(msg)
    persist_dispatch_capture(
        runs_dir=runs,
        run_id=run_id,
        task_id=task_id,
        envelope_path=msg_path,
        message_path=msg_path,
        requested_model="kimi/k3",
        effective_model="kimi/k3",
        fallback_used=False,
        attempt=attempt,
        dispatch_id=dispatch_id,
    )


def _bundle_ok(runs: Path, data_root: Path, market_id: str,
               *, dispatch_id: str, attempt: int = 1) -> bool:
    from test_replay_capture import (
        _counterfactual_bytes,
        _forecast_bytes,
        _snapshot_bytes,
    )

    return capture_v2_decision_bundle(
        store_root=data_root,
        runs_dir=runs,
        research_run_id="run-x",
        market_id=market_id,
        lineage_key="m002-T24-a1",
        decision_at="2026-09-16T09:00:00+00:00",
        decision_cutoff="2026-09-17T18:30:00+00:00",
        research_regime="B",
        repo_sha=REPO_SHA,
        candidate_key="candA",
        dispatch_id=dispatch_id,
        attempt=attempt,
        research_json=b'{"forecast_probabilities":{}}',
        forecast_payload=_forecast_bytes(market_id, 42),
        counterfactual_rows=json.loads(
            _counterfactual_bytes(market_id, 42)
        )["rows"],
        market_snapshot=json.loads(_snapshot_bytes(market_id, 42)),
        snapshot_id=42,
        config_bytes=b'{"kelly_discount":"0.25"}',
        strategy_bytes=b'{"strategy":"football_1x2"}',
        sizing_bytes=b'{"tick_size":"0.01"}',
        risk_snapshot_bytes=b'{"equity":"1000"}',
        calibration_version="cal-2026-08",
        research_schema_bytes=(
            b'{"type":"object","required":["forecast_probabilities"]}'
        ),
    )


# ---------------------------------------------------------------------------
# Group 1 — P0: write-once conflict poisons the sidecar
# ---------------------------------------------------------------------------


class TestConflictPoisonsSidecar:
    def test_conflicting_same_attempt_poisons_and_refuses_bundle(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"FIRST")

        other = runs / "other.bin"
        other.write_bytes(b"SECOND-CONFLICTING")
        with pytest.raises(DispatchCaptureConflictError):
            persist_dispatch_capture(
                runs_dir=runs,
                run_id="run-x",
                task_id="run-x-t24-candA",
                envelope_path=other,
                message_path=other,
                requested_model="kimi/k3",
                effective_model="kimi/k3",
                fallback_used=False,
                attempt=1,
                dispatch_id="d-1",
            )
        sidecar = (
            runs / "capture" / "run-x" / "run-x-t24-candA" / "d-1"
            / "attempt-1"
        )
        # fence: original bytes kept
        assert (sidecar / "envelope.json").read_bytes() == b"FIRST"
        # poison: durable marker with BOTH sha256 evidence
        marker = sidecar / CONFLICT_MARKER_NAME
        assert marker.is_file()
        evidence = json.loads(marker.read_bytes())
        assert evidence["reason"] == "dispatch_capture_conflict"
        entry = evidence["conflicting_files"][0]
        assert entry["existing_sha256"] == sha256_bytes(b"FIRST")
        assert entry["incoming_sha256"] == (
            sha256_bytes(b"SECOND-CONFLICTING")
        )
        # journal: the conflict is durably recorded
        codes = {
            rec["reason_code"] for rec in read_capture_failures(runs, "run-x")
        }
        assert "dispatch_capture_conflict" in codes
        # resolver: NO bundle published from the poisoned sidecar
        assert not _bundle_ok(runs, data, "m1", dispatch_id="d-1")
        assert not (
            data / "replay-bundles" / "T24-m1-m002-T24-a1-a1"
        ).exists()

    def test_identical_republish_is_idempotent_no_poison(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"SAME")
        # byte-identical republish: no conflict, no marker
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"SAME")
        sidecar = (
            runs / "capture" / "run-x" / "run-x-t24-candA" / "d-1"
            / "attempt-1"
        )
        assert not (sidecar / CONFLICT_MARKER_NAME).exists()

    def test_conflicting_fallback_record_poisons(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"ENV")
        p1 = record_dispatch_capture_fallback(
            runs_dir=runs,
            run_id="run-x",
            task_id="run-x-t24-candA",
            effective_model="zai/glm-5.2",
            fallback_used=True,
            fallback_reason="provider",
            attempt=1,
            dispatch_id="d-1",
        )
        assert p1 is not None
        # CONFLICTING fallback identity (different effective model)
        p2 = record_dispatch_capture_fallback(
            runs_dir=runs,
            run_id="run-x",
            task_id="run-x-t24-candA",
            effective_model="other/model",
            fallback_used=True,
            fallback_reason="provider",
            attempt=1,
            dispatch_id="d-1",
        )
        assert p2 is None  # refused (fail-closed evidence)
        sidecar = (
            runs / "capture" / "run-x" / "run-x-t24-candA" / "d-1"
            / "attempt-1"
        )
        assert (sidecar / CONFLICT_MARKER_NAME).is_file()
        assert not _bundle_ok(runs, data, "m2", dispatch_id="d-1")

    def test_concurrent_writers_never_form_mixed_triple(
        self, tmp_path: Path
    ) -> None:
        """Two concurrent writers with DIFFERENT bytes for the same
        dispatch+attempt: the published directory is always a
        homogeneous triple from ONE writer (or poisoned) — never
        envelope=A / prompt=B / identity=B."""
        for i in range(15):
            runs = tmp_path / f"runs-{i}"
            dispatch_id = f"d-{i}"
            barrier = threading.Barrier(2)
            results: list[bytes | None] = []

            def _writer(tag: bytes) -> None:
                msg = runs / f"w-{tag.decode()}.bin"
                msg.parent.mkdir(parents=True, exist_ok=True)
                msg.write_bytes(tag)
                barrier.wait()
                try:
                    persist_dispatch_capture(
                        runs_dir=runs,
                        run_id="run-x",
                        task_id="run-x-t24-candA",
                        envelope_path=msg,
                        message_path=msg,
                        requested_model=f"model-{tag.decode()}",
                        effective_model=f"model-{tag.decode()}",
                        fallback_used=False,
                        attempt=1,
                        dispatch_id=dispatch_id,
                    )
                    results.append(tag)
                except DispatchCaptureConflictError:
                    results.append(None)

            t1 = threading.Thread(target=_writer, args=(b"AAA",))
            t2 = threading.Thread(target=_writer, args=(b"BBB",))
            t1.start()
            t2.start()
            t1.join()
            t2.join()

            sidecar = (
                runs / "capture" / "run-x" / "run-x-t24-candA"
                / dispatch_id / "attempt-1"
            )
            assert sidecar.is_dir()
            env = (sidecar / "envelope.json").read_bytes()
            prompt = (sidecar / "prompt-message.bin").read_bytes()
            ident = json.loads((sidecar / "identity.json").read_bytes())
            mixed = (
                env != prompt
                or ident["requested_model"] != f"model-{env.decode()}"
            )
            assert not mixed, (
                f"iteration {i}: mixed triple detected "
                f"(env={env!r}, prompt={prompt!r}, "
                f"ident={ident['requested_model']!r})"
            )
            # exactly one winner (rename) — the loser either saw
            # identical bytes (impossible here) or conflicted
            winners = [r for r in results if r is not None]
            assert len(winners) == 1
            if len(winners) == 1 and results.count(None) == 1:
                # loser had different bytes → sidecar must be poisoned
                assert (sidecar / CONFLICT_MARKER_NAME).is_file()


# ---------------------------------------------------------------------------
# Group 2 — P1-1: capture_level cannot be upgraded to FULL
# ---------------------------------------------------------------------------


class TestCaptureLevelFailClosed:
    def test_manifest_missing_capture_level_rejected(self):
        from test_replay_bundle_contract import _manifest

        data = dict(_manifest())
        del data["capture_level"]
        with pytest.raises(Exception, match="capture_level"):
            ReplayBundleManifestV1.model_validate(data)

    def test_unknown_capture_level_degrades_to_partial(
        self, tmp_path: Path
    ) -> None:
        """DecisionTimeCapture without an explicit level defaults to
        assembled_partial (unknown_as_partial) — never exact."""
        from test_replay_capture import _full_capture, _store

        from trader.replay.readiness import ReadinessLevel

        store = _store(tmp_path)
        cap = _full_capture(store, market_id="901")
        cap.safe_finalize()
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "assembled_partial"
        level = store.readiness(cap.bundle_id)
        assert level.level is ReadinessLevel.PARTIAL
        assert "assembled_strategy_identity" in level.reasons

    def test_hook_refuses_exact_level(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"ENV")
        with pytest.raises(ValueError, match="assembled_partial"):
            capture_v2_decision_bundle(
                store_root=data,
                runs_dir=runs,
                research_run_id="run-x",
                market_id="902",
                lineage_key="902-T24-a1",
                decision_at="2026-09-16T09:00:00+00:00",
                decision_cutoff="2026-09-17T18:30:00+00:00",
                research_regime="B",
                repo_sha=REPO_SHA,
                candidate_key="candA",
                dispatch_id="d-1",
                capture_level="exact",
                research_json=b"{}",
                forecast_payload=b"{}",
                counterfactual_rows=[],
                market_snapshot={},
                snapshot_id=42,
                config_bytes=b"{}",
                strategy_bytes=b"{}",
                sizing_bytes=b"{}",
                risk_snapshot_bytes=b"{}",
                calibration_version="c",
                research_schema_bytes=b"{}",
            )
        # nothing was published by the refused call
        rb = data / "replay-bundles"
        assert not rb.exists() or not list(rb.iterdir())


def _full_style_capture(store: BundleStore, *, market_id: str
                        ) -> DecisionTimeCapture:
    cap = DecisionTimeCapture(
        store=store,
        market_id=market_id,
        phase="T24",
        lineage_key=f"{market_id}-T24-a1",
        decision_at="2026-09-16T09:00:00Z",
        decision_cutoff="2026-09-17T09:00:00Z",
        research_regime="regime_b",
        repo_sha=REPO_SHA,
    )
    cap.capture_envelope(b"ENVELOPE")
    cap.capture_prompt_template(b"PROMPT")
    cap.capture_research_schema(b'{"type":"object"}')
    cap.capture_decision_config(b'{"config":true}')
    cap.capture_strategy_definition(b'{"strategy":"x"}')
    cap.capture_sizing(b'{"sizing":1}')
    cap.capture_account_risk_snapshot(b'{"risk":0}')
    cap.capture_calibration(version="c", payload=b'{"version":"c"}')
    cap.capture_market_snapshot(
        snapshot_id=42,
        payload=json.dumps(
            {
                "market_id": market_id,
                "snapshot_id": 42,
                "quotes": [],
            }
        ).encode(),
    )
    cap.capture_validated_research(b"{}")
    cap.capture_forecast(b"{}")
    cap.capture_counterfactuals(b"{}")
    cap.capture_model_provenance(
        requested_model="kimi/k3",
        effective_model="kimi/k3",
        fallback_used=False,
        attempt=1,
    )
    return cap


# ---------------------------------------------------------------------------
# Group 3 — P1-2: settlement label idempotency (REAL LedgerStore)
# ---------------------------------------------------------------------------


class TestSettlementLabelIdempotency:
    def _bundle_for(self, tmp_path: Path, market_id: str) -> str:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir(exist_ok=True)
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"ENV")
        assert _bundle_ok(runs, data, market_id, dispatch_id="d-1")
        return f"T24-{market_id}-m002-T24-a1-a1"

    def test_success_then_retry_appends_exactly_one_label(
        self, tmp_path: Path
    ) -> None:
        from trader.pipeline_v2 import settle_v2_market

        bid = self._bundle_for(tmp_path, "910")
        ledgers = _seed_ledger(tmp_path, "910")
        settle_v2_market(
            ledgers, market_id="910", winning_outcome="home",
            bundle_store_root=tmp_path / "data",
        )
        second = settle_v2_market(
            ledgers, market_id="910", winning_outcome="home",
            bundle_store_root=tmp_path / "data",
        )
        assert second == {
            "forecast": [], "counterfactual": [], "executed": [],
        }
        chain = tmp_path / "data" / ".labels" / bid
        assert sorted(p.name for p in chain.iterdir()) == ["label-0001.json"]

    def test_partial_commit_retry_label_covers_complete_set(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """forecast committed, then counterfactual fails → retry must
        append a label covering the COMPLETE settled set (including
        the earlier-committed forecast id)."""
        from trader.pipeline_v2 import settle_v2_market

        bid = self._bundle_for(tmp_path, "911")
        ledgers = _seed_ledger(tmp_path, "911")

        real_settle_cf = ledgers.settle_counterfactual
        calls = {"n": 0}

        def _flaky(**kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("counterfactual commit failed")
            return real_settle_cf(**kwargs)

        monkeypatch.setattr(ledgers, "settle_counterfactual", _flaky)
        with pytest.raises(RuntimeError, match="counterfactual"):
            settle_v2_market(
                ledgers, market_id="911", winning_outcome="home",
                bundle_store_root=tmp_path / "data",
            )
        # zero labels after the partial failure
        chain = tmp_path / "data" / ".labels" / bid
        assert not chain.exists() or not list(chain.iterdir())
        # retry succeeds → ONE label covering the FULL settled set
        settle_v2_market(
            ledgers, market_id="911", winning_outcome="home",
            bundle_store_root=tmp_path / "data",
        )
        docs = sorted(chain.iterdir()) if chain.exists() else []
        assert [p.name for p in docs] == ["label-0001.json"]
        label = json.loads(docs[0].read_bytes())["label"]
        assert label["settled_ids"] == {
            "forecast": [1],           # committed by the FIRST round
            "counterfactual": [1, 2, 3],
            "executed": [1],
        }

    def test_empty_settled_set_appends_nothing(self, tmp_path: Path
                                               ) -> None:
        from trader.pipeline_v2 import settle_v2_market

        # a published bundle for a market with ZERO ledger rows
        bid = self._bundle_for(tmp_path, "912")
        ledgers = LedgerStore(tmp_path / "empty.sqlite3")
        settled = settle_v2_market(
            ledgers, market_id="912", winning_outcome="home",
            bundle_store_root=tmp_path / "data",
        )
        assert settled == {
            "forecast": [], "counterfactual": [], "executed": [],
        }
        chain = tmp_path / "data" / ".labels" / bid
        assert not chain.exists() or not list(chain.iterdir())


# ---------------------------------------------------------------------------
# Group 4 — P1-3: journal durability / SSOT / fail-closed reader
# ---------------------------------------------------------------------------


def _journal_kwargs(runs: Path, **over):
    kw = dict(
        runs_dir=runs,
        run_id="run-j",
        bundle_id="bid-x",
        lineage_key="lin-x",
        market_id="m-x",
        reason_code="dispatch_capture_dir_not_found",
        detail="d",
    )
    kw.update(over)
    return kw


class TestFailureJournalDurability:
    def test_unknown_reason_code_refused(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        with pytest.raises(ValueError, match="unknown capture-failure"):
            record_capture_failure(**_journal_kwargs(
                runs, reason_code="made_up_code"
            ))
        # nothing was written
        assert not (runs / "capture" / "run-j" / "failures.jsonl").exists()

    def test_journal_codes_registered_in_ssot(self) -> None:
        from trader.replay.readiness import (
            ALL_REASON_CODES,
            JOURNAL_REASON_CODES,
        )

        assert JOURNAL_REASON_CODES <= ALL_REASON_CODES
        for code in (
            "dispatch_capture_dir_not_found",
            "capture_hook_exception",
            "dispatch_capture_conflict",
        ):
            assert code in ALL_REASON_CODES

    def test_truncated_line_fail_closed(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write('{"bundle_id": "trunc')  # crash-truncated line
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")

    def test_fsync_semantics_on_append(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """crash-durability: file fsync AND parent-dir fsync are both
        issued for every appended record."""
        synced = []
        real_fsync = os.fsync
        monkeypatch.setattr(
            os, "fsync", lambda fd: (synced.append(fd), real_fsync(fd))
        )
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        assert len(synced) >= 2, (
            "journal append must fsync the file AND the directory"
        )

    def test_concurrent_append_is_line_atomic(self, tmp_path: Path
                                              ) -> None:
        runs = tmp_path / "runs"
        n_threads, n_each = 8, 25
        errors: list[Exception] = []

        def _appender(tag: int) -> None:
            for i in range(n_each):
                try:
                    record_capture_failure(**_journal_kwargs(
                        runs, detail=f"t{tag}-{i}"
                    ))
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

        threads = [
            threading.Thread(target=_appender, args=(t,))
            for t in range(n_threads)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors
        records = read_capture_failures(runs, "run-j")
        assert len(records) == n_threads * n_each
        # every line parses and is complete (no interleaving)
        details = {r["detail"] for r in records}
        assert details == {
            f"t{t}-{i}" for t in range(n_threads) for i in range(n_each)
        }
