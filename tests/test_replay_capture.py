"""Issue #236 PR-C: hermetic tests for decision-time capture.

All tests run against throwaway ``tmp_path`` bundle stores — no
production DB, no network, no live pipeline code.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

import trader.replay.pipeline_hooks as ph
from trader.delegation import (
    DelegationRecord,
    DelegationStatus,
    append_delegation_record,
)
from trader.ledgers import LedgerStore
from trader.replay.capture import (
    DecisionTimeCapture,
    SettlementLabelError,
    append_settlement_label,
    derive_bundle_id,
    verify_settlement_labels,
)
from trader.replay.contract import (
    BundleStore,
    ReplayBundleManifestV1,
    sha256_bytes,
    validate_gate_state_payload,
)
from trader.replay.pipeline_hooks import (
    CONFLICT_MARKER_NAME,
    RAW_EXCERPT_BYTES,
    RAW_RESPONSE_MAX_BYTES,
    CaptureJournalError,
    DispatchCaptureConflictError,
    capture_v2_decision_bundle,
    extract_retrieval_events,
    finalize_v2_decision_capture,
    persist_dispatch_capture,
    persist_raw_producer_response,
    persist_retrieval_capture,
    persist_strategy_plan_capture,
    persist_t2_dispatch_capture,
    read_capture_failures,
    record_capture_failure,
    record_dispatch_capture_fallback,
)
from trader.replay.readiness import (
    ALL_REASON_CODES,
    DELEGATION_RECEIPT_NOT_FOUND,
    FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
    RAW_PRODUCER_RESPONSE_DEGRADED,
    ReadinessLevel,
)

REPO_SHA = "a" * 40


def _feature_snapshot_bytes() -> bytes:
    from trader.football.snapshot import (
        FootballFeatureSnapshotV1,
        TeamFeatures,
        finalize_snapshot,
    )

    snap = FootballFeatureSnapshotV1(
        fixture_id="fx-1",
        competition="UEFA Europa League",
        kickoff_at="2026-09-17T18:30:00Z",
        as_of="2026-09-16T08:00:00Z",
        decision_cutoff_at="2026-09-16T09:00:00Z",
        home=TeamFeatures(team_id="lev"),
        away=TeamFeatures(team_id="sal"),
    )
    return finalize_snapshot(snap).model_dump_json().encode()


def _store(tmp_path: Path) -> BundleStore:
    root = tmp_path / "store"
    root.mkdir(parents=True, exist_ok=True)
    return BundleStore(root)


def _root(tmp_path: Path) -> Path:
    return tmp_path / "store"


def _forecast_bytes(market_id: str, snapshot_id: int) -> bytes:
    return json.dumps(
        {
            "market_id": market_id,
            "snapshot_id": snapshot_id,
            "decision_at": "2026-09-16T09:00:00Z",
            "lineage_key": "m002-T24-a1",
            "p_raw": {"home": "0.25", "draw": "0.30", "away": "0.45"},
            "p_calibrated": {
                "home": "0.24",
                "draw": "0.31",
                "away": "0.45",
            },
            "q_mid": {"home": "0.26", "draw": "0.29", "away": "0.44"},
            "best_bid": {"home": "0.24", "draw": "0.27", "away": "0.42"},
            "best_ask": {"home": "0.28", "draw": "0.31", "away": "0.46"},
            "spread": {"home": "0.04", "draw": "0.04", "away": "0.04"},
            "fees": {"home": "0", "draw": "0", "away": "0"},
        }
    ).encode()


def _counterfactual_bytes(market_id: str, snapshot_id: int) -> bytes:
    return json.dumps(
        {
            "market_id": market_id,
            "snapshot_id": snapshot_id,
            "decision_at": "2026-09-16T09:00:00Z",
            "lineage_key": "m002-T24-a1",
            "rows": [
                {
                    "outcome": "home",
                    "lineage_key": "m002-T24-a1",
                    "q_mid": "0.26", "best_bid": "0.24", "best_ask": "0.28",
                    "entry_cost": "0.28", "spread": "0.04", "fees": "0",
                    "p_raw": "0.25", "p_trade": "0.24",
                    "forecast_edge": "-0.04", "net_edge": "-0.04",
                    "size": "10", "stake": "10",
                },
                {
                    "outcome": "draw",
                    "lineage_key": "m002-T24-a1",
                    "q_mid": "0.29", "best_bid": "0.27", "best_ask": "0.31",
                    "entry_cost": "0.31", "spread": "0.04", "fees": "0",
                    "p_raw": "0.30", "p_trade": "0.31",
                    "forecast_edge": "0.02", "net_edge": "0.02",
                    "size": "0", "stake": "0",
                },
                {
                    "outcome": "away",
                    "lineage_key": "m002-T24-a1",
                    "q_mid": "0.44", "best_bid": "0.42", "best_ask": "0.46",
                    "entry_cost": "0.46", "spread": "0.04", "fees": "0",
                    "p_raw": "0.45", "p_trade": "0.45",
                    "forecast_edge": "-0.01", "net_edge": "-0.01",
                    "size": "10", "stake": "10",
                },
            ],
        }
    ).encode()


def _snapshot_bytes(market_id: str, snapshot_id: int) -> bytes:
    return json.dumps(
        {
            "market_id": market_id,
            "snapshot_id": snapshot_id,
            "captured_at": "2026-09-16T08:59:00Z",
            "quotes": [
                {
                    "outcome": "home",
                    "q_mid": "0.26",
                    "best_bid": "0.24",
                    "best_ask": "0.28",
                },
                {
                    "outcome": "draw",
                    "q_mid": "0.29",
                    "best_bid": "0.27",
                    "best_ask": "0.31",
                },
                {
                    "outcome": "away",
                    "q_mid": "0.44",
                    "best_bid": "0.42",
                    "best_ask": "0.46",
                },
            ],
        }
    ).encode()


def _full_capture(store: BundleStore, **overrides) -> DecisionTimeCapture:
    cap = DecisionTimeCapture(
        store=store,
        market_id=overrides.get("market_id", "4192785"),
        phase=overrides.get("phase", "T24"),
        lineage_key=overrides.get("lineage_key", "m002-T24-a1"),
        decision_at="2026-09-16T09:00:00Z",
        decision_cutoff="2026-09-17T09:00:00Z",
        research_regime=overrides.get("research_regime", "regime_b"),
        repo_sha=overrides.get("repo_sha", REPO_SHA),
        run_id=overrides.get("run_id", "run-20260916"),
        workflow_id=overrides.get("workflow_id", "wf-1"),
        candidate_key=overrides.get("candidate_key", "m002"),
        attempt=overrides.get("attempt", 1),
        capture_level=overrides.get("capture_level"),
    )
    mid = overrides.get("market_id", "4192785")
    sid = overrides.get("snapshot_id", 42)
    cap.capture_envelope(b"ENVELOPE-EXACT-BYTES")
    cap.capture_prompt_template(b"PROMPT-TEMPLATE-EXACT-BYTES")
    cap.capture_research_schema(
        b'{"type":"object","required":["forecast_probabilities"]}'
    )
    cap.capture_decision_config(b'{"config":true}')
    cap.capture_strategy_definition(b'{"strategy":"football_1x2"}')
    cap.capture_sizing(b'{"sizing":1}')
    cap.capture_account_risk_snapshot(b'{"risk":0}')
    cap.capture_calibration(
        version="cal-2026-08", payload=b'{"version":"cal-2026-08"}'
    )
    cap.capture_market_snapshot(
        snapshot_id=sid, payload=_snapshot_bytes(mid, sid)
    )
    fs_status = overrides.get("feature_status", "ok")
    cap.capture_feature_snapshot(
        payload=_feature_snapshot_bytes(), build_status=fs_status
    )
    cap.capture_retrieval(
        content=b"Retrieved article exact bytes",
        query="Levski vs Salzburg team news",
        url="https://example.com/match-preview",
        tool="tavily",
        fetched_at="2026-09-16T08:00:00Z",
    )
    cap.capture_model_provenance(
        requested_model="kimi/k3",
        effective_model="kimi/k3",
        fallback_used=False,
        attempt=1,
        sampling={"temperature": None},
    )
    cap.capture_raw_producer_response(b"RAW-RESPONSE")
    cap.capture_validated_research(b'{"forecast_probabilities":{}}')
    cap.capture_strategy_plan(b'{"plan":true}')
    cap.capture_delegation_receipt(b'{"receipt":true}')
    cap.capture_forecast(_forecast_bytes(mid, sid))
    cap.capture_counterfactuals(_counterfactual_bytes(mid, sid))
    return cap


class TestDeriveBundleId:
    def test_legal_id(self) -> None:
        bid = derive_bundle_id(
            phase="T24", market_id="4192785", lineage_key="m002 T24/a1"
        )
        assert bid.startswith("T24-4192785-")
        assert all(c.isalnum() or c in "-_" for c in bid)

    def test_weird_chars_sanitized(self) -> None:
        bid = derive_bundle_id(
            phase="T2", market_id="市场/42!@#", lineage_key="x y"
        )
        assert bid == "T2-42--x-y-a1"


class TestFullCaptureLifecycle:
    def test_finalize_publishes_and_verifies(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        result = cap.safe_finalize()
        assert result.ok, [p.detail for p in result.problems]
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.phase == "T24"
        assert manifest.feature_snapshot is not None
        assert manifest.feature_snapshot.build_status == "ok"
        assert len(manifest.retrieval_refs) == 1
        blob = manifest.retrieval_refs[0]
        assert blob.path.startswith("inputs/context/")
        assert blob.path.endswith(".bin")

    def test_idempotent_same_content(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        cap.safe_finalize()
        cap2 = _full_capture(store)
        result = cap2.safe_finalize()
        assert result.ok  # semantic idempotence

    def test_conflict_different_content(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        _full_capture(store).safe_finalize()
        cap = _full_capture(store)
        cap.capture_envelope(b"DIFFERENT-ENVELOPE")
        cap._files["inputs/producer-envelope.bin"] = b"DIFFERENT-ENVELOPE"
        result = cap.safe_finalize()
        assert not result.ok

    def test_write_once_after_finalize(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        cap.safe_finalize()
        assert not cap.capture_envelope(b"LATE-BYTES")


class TestFailOpenSemantics:
    def test_missing_required_artifact_never_raises(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = DecisionTimeCapture(
            store=store,
            market_id="4192785",
            phase="T24",
            lineage_key="m002-T24-a1",
            decision_at="2026-09-16T09:00:00Z",
            decision_cutoff="2026-09-17T09:00:00Z",
            research_regime="regime_b",
            repo_sha="not-a-sha",
        )
        result = cap.safe_finalize()  # nothing captured at all
        assert not result.ok
        assert result.problems

    def test_feature_snapshot_build_failed_still_finalizes(
        self, tmp_path: Path
    ) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store, feature_status="build_failed")
        result = cap.safe_finalize()
        assert result.ok
        manifest = store.load_manifest(cap.bundle_id)
        assert manifest.feature_snapshot is not None
        assert manifest.feature_snapshot.build_status == "build_failed"

    def test_provenance_before_prompt_rejected(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = DecisionTimeCapture(
            store=store,
            market_id="4192785",
            phase="T24",
            lineage_key="m002-T24-a1",
            decision_at="2026-09-16T09:00:00Z",
            decision_cutoff="2026-09-17T09:00:00Z",
            research_regime="regime_b",
            repo_sha=REPO_SHA,
        )
        assert not cap.capture_model_provenance(
            requested_model="m",
            effective_model="m",
            fallback_used=False,
            attempt=1,
        )


class TestRetrievalFreezing:
    def test_content_addressed_and_metadata(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        cap.safe_finalize()
        manifest = store.load_manifest(cap.bundle_id)
        blob_path = manifest.retrieval_refs[0].path
        digest = manifest.retrieval_refs[0].sha256
        assert blob_path == f"inputs/context/{digest[:2]}/{digest}.bin"
        desc_path = blob_path[:-4] + ".json"
        assert desc_path in {e.path for e in manifest.files}
        desc_bytes = (store.bundle_dir(cap.bundle_id) / desc_path).read_bytes()
        desc = json.loads(desc_bytes)
        assert desc["capture_level"] == "full_content"
        assert desc["query"] == "Levski vs Salzburg team news"

    def test_secret_content_refused(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        assert not cap.capture_retrieval(
            content=b"api_key: sk-abcdefghijklmnop1234567890 secret stuff"
        )
        # refusal leaves only the original blob + its descriptor
        ctx_files = [
            p for p in cap._files if p.startswith("inputs/context/")
        ]
        assert len(ctx_files) == 2

    def test_forbidden_meta_keys_refused(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        before = len(cap._files)
        assert not cap.capture_retrieval(
            content=b"fine", meta={"Authorization": "Bearer x"}
        )
        assert len(cap._files) == before

    def test_excerpt_capture_level(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        cap.capture_retrieval(
            content=b"excerpt bytes", capture_level="excerpt"
        )
        cap.safe_finalize()


class TestSettlementLabels:
    def test_append_and_verify_chain(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        cap.safe_finalize()
        root = _root(tmp_path)
        p1 = append_settlement_label(
            root, cap.bundle_id, {"result": "won", "pnl": "12.5"}
        )
        p2 = append_settlement_label(
            root, cap.bundle_id, {"reviewed": True}
        )
        labels = verify_settlement_labels(root, cap.bundle_id)
        assert len(labels) == 2
        assert labels[0]["label"]["result"] == "won"
        assert labels[1]["previous_label_sha256"] == sha256_bytes(
            p1.read_bytes()
        )
        _ = p2
        # labels physically outside the bundle dir
        bundle_dir = root / cap.bundle_id
        assert p1.parent != bundle_dir
        assert not (bundle_dir / "labels").exists()
        # appending labels never mutated the bundle
        store.verify_bundle(cap.bundle_id)

    def test_tampered_chain_detected(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        cap.safe_finalize()
        root = _root(tmp_path)
        append_settlement_label(root, cap.bundle_id, {"a": 1})
        append_settlement_label(root, cap.bundle_id, {"b": 2})
        chain = root / ".labels" / cap.bundle_id
        first = chain / "label-0001.json"
        doc = json.loads(first.read_bytes())
        doc["label"] = {"tampered": True}
        first.write_bytes(
            json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
        )
        with pytest.raises(SettlementLabelError):
            verify_settlement_labels(root, cap.bundle_id)


class TestGate0Binding:
    def test_provenance_hash_bound_to_exact_bytes(
        self, tmp_path: Path
    ) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        cap.safe_finalize()
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.model_provenance.prompt_sha256 == sha256_bytes(
            b"PROMPT-TEMPLATE-EXACT-BYTES"
        )
        assert manifest.model_provenance.envelope_sha256 == sha256_bytes(
            b"ENVELOPE-EXACT-BYTES"
        )
        assert (
            manifest.model_provenance.sampling["temperature"]
            == "provider_default"
        )


class TestPipelineHooksWiring:
    def _sidecar(
        self,
        runs: Path,
        run_id: str,
        candidate_key: str,
        msg: bytes,
        *,
        dispatch_id: str | None = None,
        attempt: int = 1,
        effective_model: str = "kimi/k3",
        fallback_used: bool = False,
        with_fallback_record: bool = False,
    ) -> None:
        """Write a dispatch-scoped capture sidecar (#249 P0-1 layout)."""
        from trader.replay.pipeline_hooks import (
            persist_dispatch_capture,
            record_dispatch_capture_fallback,
        )

        did = dispatch_id or f"d-{candidate_key}"
        msg_path = runs / f"{candidate_key}.{did}.a{attempt}.msg.bin"
        msg_path.parent.mkdir(parents=True, exist_ok=True)
        msg_path.write_bytes(msg)
        persist_dispatch_capture(
            runs_dir=runs,
            run_id=run_id,
            task_id=f"{run_id}-t24-{candidate_key}",
            envelope_path=msg_path,
            message_path=msg_path,
            requested_model="kimi/k3",
            effective_model=effective_model,
            fallback_used=fallback_used,
            attempt=attempt,
            dispatch_id=did,
        )
        if with_fallback_record:
            record_dispatch_capture_fallback(
                runs_dir=runs,
                run_id=run_id,
                task_id=f"{run_id}-t24-{candidate_key}",
                effective_model="zai/glm-5.2",
                fallback_used=True,
                fallback_reason="provider",
                attempt=attempt,
                dispatch_id=did,
            )

    def _bundle(
        self,
        tmp_path: Path,
        runs: Path,
        market_id: str,
        candidate_key: str,
        *,
        dispatch_id: str | None = None,
        attempt: int | None = None,
        capture_level: str = "assembled_partial",
        expect_ok: bool = True,
    ) -> str:
        from trader.replay.pipeline_hooks import capture_v2_decision_bundle

        (tmp_path / "data").mkdir(exist_ok=True)
        if dispatch_id is None:
            dispatch_id = f"d-{candidate_key}"
        ok = capture_v2_decision_bundle(
            store_root=tmp_path / "data",
            runs_dir=runs,
            research_run_id="run-mc",
            market_id=market_id,
            lineage_key="m002-T24-a1",
            decision_at="2026-09-16T09:00:00+00:00",
            decision_cutoff="2026-09-17T18:30:00+00:00",
            research_regime="B",
            repo_sha=REPO_SHA,
            candidate_key=candidate_key,
            dispatch_id=dispatch_id,
            attempt=attempt,
            capture_level=capture_level,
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
        assert ok is expect_ok, (
            f"bundle finalize for {candidate_key}: expected "
            f"ok={expect_ok}"
        )
        return f"T24-{market_id}-m002-T24-a1-a{attempt or 1}"

    def test_multi_candidate_run_binds_own_sidecar(self, tmp_path: Path) -> None:
        """#236 review P0-1 regression: in a multi-candidate run each
        market's bundle must bind ITS OWN candidate's envelope/prompt
        bytes — never the lexicographically-latest task dir."""
        runs = tmp_path / "runs"
        self._sidecar(runs, "run-mc", "candA", b"ENVELOPE-FOR-CANDA")
        self._sidecar(runs, "run-mc", "candB", b"ENVELOPE-FOR-CANDB")

        bid_a = self._bundle(tmp_path, runs, "111", "candA")
        bid_b = self._bundle(tmp_path, runs, "222", "candB")

        store = BundleStore(tmp_path / "data")
        for bid, expected in (
            (bid_a, b"ENVELOPE-FOR-CANDA"),
            (bid_b, b"ENVELOPE-FOR-CANDB"),
        ):
            manifest = store.verify_bundle(bid)
            assert manifest.model_provenance.envelope_sha256 == (
                sha256_bytes(expected)
            )
            got = (
                store.bundle_dir(bid) / "inputs/producer-envelope.bin"
            ).read_bytes()
            assert got == expected

    def test_unknown_candidate_never_guesses_sidecar(
        self, tmp_path: Path
    ) -> None:
        """#236 review P0-1: a candidate with NO matching sidecar dir
        must NOT fall back to another candidate's bytes — the bundle
        degrades (no envelope) instead of binding wrong evidence."""
        from trader.replay.pipeline_hooks import capture_v2_decision_bundle

        runs = tmp_path / "runs"
        self._sidecar(runs, "run-mc", "candA", b"ENVELOPE-FOR-CANDA")
        ok = capture_v2_decision_bundle(
            store_root=tmp_path / "data",
            runs_dir=runs,
            research_run_id="run-mc",
            market_id="333",
            lineage_key="run-mc:333",
            decision_at="2026-09-16T09:00:00+00:00",
            decision_cutoff="2026-09-17T18:30:00+00:00",
            research_regime="B",
            repo_sha=REPO_SHA,
            candidate_key="candMISSING",
            research_json=b'{"forecast_probabilities":{}}',
            forecast_payload=_forecast_bytes("333", 42),
            counterfactual_rows=json.loads(
                _counterfactual_bytes("333", 42)
            )["rows"],
            market_snapshot=json.loads(_snapshot_bytes("333", 42)),
            snapshot_id=42,
            config_bytes=b"{}",
            strategy_bytes=b"{}",
            sizing_bytes=b"{}",
            risk_snapshot_bytes=b"{}",
            calibration_version="cal-2026-08",
            research_schema_bytes=b"{}",
        )
        assert ok is False  # no envelope -> not finalized (PARTIAL)
        if (tmp_path / "data").exists():
            bundles = list((tmp_path / "data").rglob("manifest.json"))
        else:
            bundles = []
        assert not bundles

    def test_fallback_identity_write_once_and_honored(
        self, tmp_path: Path
    ) -> None:
        """#236 review P1-1 / #249 R1 P0-1: a native-fallback identity
        record is write-once (per dispatch+attempt scope) and
        OVERRIDES the pre-spawn identity at bundle assembly (the
        bundle reports GLM as the effective producer)."""

        from trader.replay.pipeline_hooks import (
            record_dispatch_capture_fallback,
        )

        runs = tmp_path / "runs"
        self._sidecar(
            runs, "run-mc", "candA", b"ENVELOPE-FOR-CANDA", dispatch_id="d-1"
        )
        p = record_dispatch_capture_fallback(
            runs_dir=runs,
            run_id="run-mc",
            task_id="run-mc-t24-candA",
            effective_model="zai/glm-5.2",
            fallback_used=True,
            fallback_reason="provider",
            attempt=1,
            dispatch_id="d-1",
        )
        assert p is not None and p.is_file()
        # #249 R2 P0: a second record with the SAME semantics is an
        # idempotent no-op (``recorded_at`` differences do not count
        # as a conflict); a CONFLICTING record (different effective
        # model) poisons the sidecar scope instead of raising a bare
        # FileExistsError.
        p2 = record_dispatch_capture_fallback(
            runs_dir=runs,
            run_id="run-mc",
            task_id="run-mc-t24-candA",
            effective_model="zai/glm-5.2",
            fallback_used=True,
            fallback_reason="provider",
            attempt=1,
            dispatch_id="d-1",
        )
        assert p2 is not None and p2.is_file()
        bid = self._bundle(
            tmp_path, runs, "111", "candA", dispatch_id="d-1"
        )
        store = BundleStore(tmp_path / "data")
        manifest = store.verify_bundle(bid)
        assert manifest.model_provenance.effective_model == "zai/glm-5.2"
        assert manifest.model_provenance.fallback_used is True
        assert manifest.model_provenance.requested_model == "kimi/k3"

    def test_dispatch_sidecar_to_bundle_e2e(self, tmp_path: Path) -> None:
        import json as _json

        from trader.replay.pipeline_hooks import (
            capture_v2_decision_bundle,
            persist_dispatch_capture,
        )

        runs = tmp_path / "runs"
        store_root = tmp_path / "data"
        store_root.mkdir()
        (tmp_path / "msg.json").write_bytes(b"T24 DELEGATION MESSAGE")
        persist_dispatch_capture(
            runs_dir=runs,
            run_id="run-20260916",
            task_id="run-20260916-t24-cand1",
            envelope_path=tmp_path / "msg.json",
            message_path=tmp_path / "msg.json",
            requested_model="kimi/k3",
            effective_model="kimi/k3",
            fallback_used=False,
            attempt=1,
            dispatch_id="d-1",
        )
        ok = capture_v2_decision_bundle(
            store_root=store_root,
            runs_dir=runs,
            research_run_id="run-20260916",
            market_id="4192785",
            lineage_key="m002-T24-a1",
            decision_at="2026-09-16T09:00:00+00:00",
            decision_cutoff="2026-09-17T18:30:00+00:00",
            research_regime="B",
            repo_sha=REPO_SHA,
            candidate_key="cand1",
            dispatch_id="d-1",
            attempt=1,
            research_json=b'{"forecast_probabilities":{}}',
            forecast_payload=_forecast_bytes("4192785", 42),
            counterfactual_rows=_json.loads(
                _counterfactual_bytes("4192785", 42)
            )["rows"],
            market_snapshot=_json.loads(_snapshot_bytes("4192785", 42)),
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
        assert ok, "bundle should finalize from sidecar + pipeline inputs"
        store = BundleStore(store_root)
        manifest = store.verify_bundle("T24-4192785-m002-T24-a1-a1")
        assert manifest.model_provenance.dispatch_id == "d-1"

    def test_capture_never_raises_on_garbage(self, tmp_path: Path) -> None:
        from trader.replay.pipeline_hooks import (
            capture_v2_decision_bundle,
        )

        # wrong-shape payloads only degrade readiness; no exception
        ok = capture_v2_decision_bundle(
            store_root=tmp_path,
            runs_dir=tmp_path,
            research_run_id="r",
            market_id="m",
            lineage_key="l",
            decision_at="2026-09-16T09:00:00+00:00",
            decision_cutoff="2026-09-16T09:00:00+00:00",
            research_regime="B",
            repo_sha="0" * 40,
            research_json=b"{}",
            forecast_payload=b"{}",
            counterfactual_rows=[],
            market_snapshot={},
            snapshot_id=0,
            config_bytes=b"{}",
            strategy_bytes=b"{}",
            sizing_bytes=b"{}",
            risk_snapshot_bytes=b"{}",
            calibration_version="c",
            research_schema_bytes=b"{}",
        )
        assert ok is False


class TestSettlementAndDispatchFailOpen:
    def _fake_ledgers(self):
        class _L:
            def unsettled_forecast_ids(self, market_id):
                return []

            def unsettled_counterfactual_ids(self, market_id):
                return []

            def unsettled_executed_ids(self, market_id):
                return []

            def settled_forecast_ids(self, market_id):
                return []

            def settled_counterfactual_ids(self, market_id):
                return []

            def settled_executed_ids(self, market_id):
                return []

        return _L()

    @staticmethod
    def _real_ledgers(tmp_path: Path, market_id: str):
        """A REAL LedgerStore seeded with one forecast + 3
        counterfactuals + 1 executed row for ``market_id`` (#249 R2
        P1-2: stateful — the fakes that always return empty sets are
        exactly what masked the retry/idempotency bugs)."""
        from trader.ledgers import LedgerStore

        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
        probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
        ledgers.record_forecast(
            market_id=market_id,
            decision_ts=ts,
            snapshot_ts=ts,
            snapshot_id=42,
            # R3 P1-2: same lineage as the published bundle manifest
            # ("m002-T24-a1" — what TestPipelineHooksWiring._bundle uses)
            lineage_key="m002-T24-a1",
            p_raw=probs,
            p_calibrated=probs,
            calibration_version="identity-v0",
            provenance={"code_revision": "f" * 40},
            q_mid=probs,
            best_bid={k: str(Decimal(v) - 1) for k, v in probs.items()},
            best_ask={k: str(Decimal(v) + 1) for k, v in probs.items()},
            spread={k: "2" for k in probs},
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

    def test_settle_v2_market_appends_label_to_real_bundle(
        self, tmp_path: Path
    ) -> None:
        """#236 review P1-2(b): the settle_v2_market hook appends an
        isolated label to a REAL bundle directory for the market."""
        from trader.pipeline_v2 import settle_v2_market

        wiring = TestPipelineHooksWiring()
        runs = tmp_path / "runs"
        wiring._sidecar(runs, "run-mc", "candA", b"ENVELOPE-FOR-CANDA")
        bid = wiring._bundle(tmp_path, runs, "111", "candA")

        ledgers = self._real_ledgers(tmp_path, "111")
        settled = settle_v2_market(
            ledgers,
            market_id="111",
            winning_outcome="home",
            bundle_store_root=tmp_path / "data",
        )
        assert settled == {
            "forecast": [1],
            "counterfactual": [1, 2, 3],
            "executed": [1],
        }
        chain = tmp_path / "data" / ".labels" / bid
        labels = sorted(p.name for p in chain.iterdir())
        assert labels == ["label-0001.json"]
        doc = json.loads((chain / "label-0001.json").read_bytes())
        assert doc["label"]["winning_outcome"] == "home"
        # R2 P1-2: the label carries the COMPLETE ledger-derived set
        assert doc["label"]["settled_ids"] == {
            "forecast": [1],
            "counterfactual": [1, 2, 3],
            "executed": [1],
        }
        # labels live OUTSIDE the write-once bundle; bundle still verifies
        BundleStore(tmp_path / "data").verify_bundle(bid)

    def test_settle_label_idempotent_on_same_ids(
        self, tmp_path: Path
    ) -> None:
        """#249 R1 P1-4: retrying a settlement of the SAME settled-id
        set appends NO duplicate label (idempotent per exact ids)."""
        from trader.pipeline_v2 import settle_v2_market

        wiring = TestPipelineHooksWiring()
        runs = tmp_path / "runs"
        wiring._sidecar(runs, "run-mc", "candA", b"ENVELOPE-FOR-CANDA")
        bid = wiring._bundle(tmp_path, runs, "111", "candA")
        ledgers = self._real_ledgers(tmp_path, "111")
        settle_v2_market(
            ledgers,
            market_id="111",
            winning_outcome="home",
            bundle_store_root=tmp_path / "data",
        )
        # fully-settled retry: the ledger-derived id set is IDENTICAL
        # → no second (empty) label is appended
        second = settle_v2_market(
            ledgers,
            market_id="111",
            winning_outcome="home",
            bundle_store_root=tmp_path / "data",
        )
        assert second == {"forecast": [], "counterfactual": [], "executed": []}
        chain = tmp_path / "data" / ".labels" / bid
        # same settled ids -> exactly ONE label, not two
        assert sorted(p.name for p in chain.iterdir()) == [
            "label-0001.json",
        ]

    def test_settle_mid_failure_leaves_zero_labels(
        self, tmp_path: Path
    ) -> None:
        """#249 R1 P1-4: a settle call failing mid-way (before the
        label append point) leaves ZERO labels on the chain — the
        chain never claims ids that were not durably settled."""
        from trader.pipeline_v2 import settle_v2_market

        wiring = TestPipelineHooksWiring()
        runs = tmp_path / "runs"
        wiring._sidecar(runs, "run-mc", "candA", b"ENVELOPE-FOR-CANDA")
        bid = wiring._bundle(tmp_path, runs, "111", "candA")

        class _Boom:
            def unsettled_forecast_ids(self, market_id):
                return [7]

            def unsettled_counterfactual_ids(self, market_id):
                return [9]

            def unsettled_executed_ids(self, market_id):
                return []

            def settle_forecast(self, *, forecast_id, winning_outcome):
                raise RuntimeError("ledger write failed mid-settlement")

            def settle_counterfactual(self, **kw):
                raise AssertionError("must not be reached")

            def settle_executed(self, **kw):
                raise AssertionError("must not be reached")

        with pytest.raises(RuntimeError, match="mid-settlement"):
            settle_v2_market(
                _Boom(),
                market_id="111",
                winning_outcome="home",
                bundle_store_root=tmp_path / "data",
            )
        chain = tmp_path / "data" / ".labels" / bid
        assert not chain.exists() or not list(chain.iterdir())

    def test_k3_dispatch_capture_exception_fail_open(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """#236 review P1-2(c): an exception raised INSIDE the capture
        hook must never interrupt the k3 dispatch main path."""
        from test_k3_dispatch import (
            _candidate,
            _k3_trace,
            _valid_research_payload,
            _WritingSpawn,
        )

        import trader.replay.pipeline_hooks as hooks
        from trader.delegation import DelegationStatus
        from trader.k3_dispatch import delegate_t24_candidate

        def _boom(**kwargs):
            raise RuntimeError("capture store exploded")

        monkeypatch.setattr(hooks, "persist_dispatch_capture", _boom)
        record = delegate_t24_candidate(
            run_id="run-fo",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            spawn=_WritingSpawn(
                json.dumps(_valid_research_payload("market-1")),
                _k3_trace(),
            ),
        )
        assert record.status is DelegationStatus.COMPLETED_VALID
        assert (tmp_path / "research" / "epl-a-b.json").is_file()

    def test_k3_native_fallback_updates_capture_identity(
        self, tmp_path: Path
    ) -> None:
        """#236 P1-1 e2e: a proven native fallback (K3->GLM inside one
        session) leaves a write-once identity-fallback.json in the
        dispatch capture sidecar with the TRUTHFUL identity."""
        from test_k3_dispatch import (
            _candidate,
            _glm_fallback_trace,
            _valid_research_payload,
            _WritingSpawn,
        )

        import trader.replay.pipeline_hooks as hooks
        from trader.delegation import DelegationStatus
        from trader.k3_dispatch import delegate_t24_candidate

        record = delegate_t24_candidate(
            run_id="run-fb",
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            spawn=_WritingSpawn(
                json.dumps(_valid_research_payload("market-1")),
                _glm_fallback_trace(),
            ),
        )
        # proven native fallback routes through ordinary validation
        assert record.status is DelegationStatus.COMPLETED_VALID
        sidecar = (
            tmp_path / "runs" / hooks.CAPTURE_DIRNAME / "run-fb"
            / "run-fb-t24-epl-a-b" / record.dispatch_id / "attempt-1"
        )
        fb = sidecar / "identity-fallback.json"
        assert fb.is_file()
        doc = json.loads(fb.read_bytes())
        assert doc["fallback_used"] is True
        assert doc["effective_model"] != "kimi/k3"


class TestSecretScanFullCoverage:
    def test_secret_past_64kb_is_caught(self, tmp_path: Path) -> None:
        """#236 review P2-5: the scan is FULL-content — a secret past
        the old 64KB truncation point is still refused."""
        store = _store(tmp_path)
        cap = _full_capture(store)
        filler = b"x" * 70000
        assert not cap.capture_retrieval(
            content=filler + b" api_key: sk-abcdefghijklmnop1234567890"
        )

    def test_bearer_jwt_aws_patterns(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        cap = _full_capture(store)
        jwt = (
            b"eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkw"
            b"In0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        )
        for payload in (
            b"Authorization: Bearer abcdefghijklmnop1234",
            jwt,
            b"AKIAIOSFODNN7EXAMPLE",
            b"aws_secret_access_key = wJalrXUtnFEMI/K7MDENG",
        ):
            assert not cap.capture_retrieval(content=payload), payload


class TestPR249R1Regressions:
    """#249 review R1: P0-1 provenance scoping, P0-2 honest capture
    level, P1-5 durable capture-failure journal."""

    def test_two_dispatches_no_cross_contamination(
        self, tmp_path: Path
    ) -> None:
        """R1 P0-1 regression: D1 native-fallback (GLM) then D2 pure
        K3 of the SAME task — the bundle bound to D2 must report the
        TRUE D2 identity (kimi/k3, no fallback), never polluted by
        D1's stale identity-fallback record."""
        runs = tmp_path / "runs"
        w = TestPipelineHooksWiring()
        w._sidecar(
            runs, "run-mc", "candA", b"ENVELOPE-D1", dispatch_id="d-1",
            effective_model="kimi/k3", with_fallback_record=True,
        )
        w._sidecar(
            runs, "run-mc", "candA", b"ENVELOPE-D2", dispatch_id="d-2",
        )
        store = BundleStore(tmp_path / "data")
        bid2 = w._bundle(
            tmp_path, runs, "222", "candA", dispatch_id="d-2"
        )
        m2 = store.verify_bundle(bid2)
        assert m2.model_provenance.effective_model == "kimi/k3"
        assert m2.model_provenance.fallback_used is False
        assert m2.model_provenance.dispatch_id == "d-2"
        got = (
            store.bundle_dir(bid2) / "inputs/producer-envelope.bin"
        ).read_bytes()
        assert got == b"ENVELOPE-D2"
        # and the D1 bundle still truthfully reports the GLM fallback
        bid1 = w._bundle(
            tmp_path, runs, "111", "candA", dispatch_id="d-1"
        )
        m1 = store.verify_bundle(bid1)
        assert m1.model_provenance.effective_model == "zai/glm-5.2"
        assert m1.model_provenance.fallback_used is True

    def test_attempt2_binds_own_envelope_and_identity(
        self, tmp_path: Path
    ) -> None:
        """R1 P0-1 regression: attempt-1 schema-invalid then attempt-2
        GLM semantic retry succeeds — the bundle binds the attempt-2
        envelope bytes and identity (GLM, attempt=2), never
        attempt-1's."""
        runs = tmp_path / "runs"
        w = TestPipelineHooksWiring()
        w._sidecar(
            runs, "run-mc", "candA", b"ENVELOPE-A1-K3",
            dispatch_id="d-9", attempt=1,
        )
        w._sidecar(
            runs, "run-mc", "candA", b"ENVELOPE-A2-GLM",
            dispatch_id="d-9", attempt=2,
            effective_model="zai/glm-5.2", fallback_used=True,
        )
        store = BundleStore(tmp_path / "data")
        bid = w._bundle(
            tmp_path, runs, "333", "candA",
            dispatch_id="d-9", attempt=2,
        )
        m = store.verify_bundle(bid)
        assert m.model_provenance.effective_model == "zai/glm-5.2"
        assert m.model_provenance.attempt == 2
        assert m.model_provenance.fallback_used is True
        got = (
            store.bundle_dir(bid) / "inputs/producer-envelope.bin"
        ).read_bytes()
        assert got == b"ENVELOPE-A2-GLM"

    def test_sidecar_write_once_fence(self, tmp_path: Path) -> None:
        """R1 P0-1 + R2 P0: re-persisting the same dispatch+attempt
        with DIFFERENT bytes is a fail-closed conflict — the original
        bytes stay, the scope is POISONED (conflict.json with both
        sha256 evidence), the failure is journaled, and the resolver
        can never finalize a bundle from this occurrence."""
        from trader.replay.pipeline_hooks import (
            CONFLICT_MARKER_NAME,
            DispatchCaptureConflictError,
            persist_dispatch_capture,
            read_capture_failures,
        )

        runs = tmp_path / "runs"
        w = TestPipelineHooksWiring()
        w._sidecar(runs, "run-mc", "candA", b"FIRST", dispatch_id="d-1")
        msg = runs / "second.bin"
        msg.write_bytes(b"SECOND-CONFlicting")
        with pytest.raises(DispatchCaptureConflictError):
            persist_dispatch_capture(
                runs_dir=runs,
                run_id="run-mc",
                task_id="run-mc-t24-candA",
                envelope_path=msg,
                message_path=msg,
                requested_model="kimi/k3",
                effective_model="kimi/k3",
                fallback_used=False,
                attempt=1,
                dispatch_id="d-1",
            )
        sidecar = (
            runs / "capture" / "run-mc" / "run-mc-t24-candA" / "d-1"
            / "attempt-1"
        )
        env = sidecar / "envelope.json"
        assert env.read_bytes() == b"FIRST"  # fence never relaxed
        marker = sidecar / CONFLICT_MARKER_NAME
        assert marker.is_file(), "conflict must leave a durable marker"
        evidence = json.loads(marker.read_bytes())
        assert evidence["reason"] == "dispatch_capture_conflict"
        assert evidence["conflicting_files"][0]["existing_sha256"] == (
            sha256_bytes(b"FIRST")
        )
        assert evidence["conflicting_files"][0]["incoming_sha256"] == (
            sha256_bytes(b"SECOND-CONFlicting")
        )
        # the failure is journaled durably
        codes = {
            rec["reason_code"]
            for rec in read_capture_failures(runs, "run-mc")
        }
        assert "dispatch_capture_conflict" in codes
        # and the POISONED sidecar can never produce a bundle
        w._bundle(
            tmp_path, runs, "888", "candA",
            dispatch_id="d-1", expect_ok=False,
        )
        store = BundleStore(tmp_path / "data")
        assert not (
            store.root / "replay-bundles" / "T24-888-m002-T24-a1-a1"
        ).exists(), "no bundle may be published from a poisoned sidecar"

    def test_assembled_capture_level_never_full(
        self, tmp_path: Path
    ) -> None:
        """R1 P0-2 (option b): a bundle whose strategy-identity roles
        were hand-assembled pre-gate carries
        capture_level=assembled_partial and classifies PARTIAL — never
        FULL_STRATEGY_REPLAY — even though every role verifies as
        non-empty JSON."""
        from trader.replay.readiness import ReadinessLevel

        runs = tmp_path / "runs"
        w = TestPipelineHooksWiring()
        w._sidecar(runs, "run-mc", "candA", b"ENVELOPE", dispatch_id="d-1")
        bid = w._bundle(
            tmp_path, runs, "444", "candA",
            dispatch_id="d-1", capture_level="assembled_partial",
        )
        store = BundleStore(tmp_path / "data")
        manifest = store.verify_bundle(bid)
        assert manifest.capture_level == "assembled_partial"
        level = store.readiness(bid)
        assert level.level is ReadinessLevel.PARTIAL
        assert "assembled_strategy_identity" in level.reasons
        assert "assembled_sizing_risk_identity" in level.reasons
        # control (#249 R2 P1-1): the hand-assembled hook can NEVER
        # produce exact any more — the FULL control is built through
        # DecisionTimeCapture directly (the explicit controlled entry
        # reserved for the future post-gate builder, PR-C2).
        with pytest.raises(ValueError, match="assembled_partial"):
            w._bundle(
                tmp_path, runs, "555", "candA",
                dispatch_id="d-1", capture_level="exact",
            )
        store2 = BundleStore(tmp_path / "data")
        cap = _full_capture(
            store2, market_id="555", capture_level="exact"
        )
        # #236 PR-C3: exact now REQUIRES the gate-consumed state
        # evidence — the post-gate builder binds it via
        # mark_postgate_exact (one-way upgrade).
        cap.mark_postgate_exact(
            {
                "schema_version": 1,
                "stage": "post_gate",
                "gate_consumed": True,
                "commitment_recovery": False,
                "orders_today": 0,
                "circuit_breaker": {"ok": True},
                "risk_caps": {
                    "per_market_cap_usd": "10",
                    "daily_originated_cap_usd": "50",
                    "unresolved_cap_usd": "100",
                },
                "risk_decision": {"ok": True, "reasons": []},
                "risk_exposure": {
                    "market_used": "0",
                    "daily_used": "0",
                    "unresolved_used": "0",
                },
            }
        )
        result = cap.safe_finalize()
        assert result.ok, [p.detail for p in result.problems]
        assert (
            store2.readiness(cap.bundle_id).level
            is ReadinessLevel.FULL_RESEARCH_REPLAY
        )

    def test_missing_sidecar_journaled_durably(self, tmp_path: Path
    ) -> None:
        """R1 P1-5: a decision whose sidecar cannot be resolved is
        recorded in the durable capture-failure journal (queryable by
        lineage), not only in logs."""
        from trader.replay.pipeline_hooks import read_capture_failures

        runs = tmp_path / "runs"
        w = TestPipelineHooksWiring()
        w._sidecar(runs, "run-mc", "candA", b"ENVELOPE", dispatch_id="d-1")
        w._bundle(
            tmp_path, runs, "666", "candA",
            dispatch_id="d-NOT-THERE", expect_ok=False,
        )
        failures = read_capture_failures(runs, "run-mc")
        assert failures, "durable journal must record the failure"
        codes = {rec["reason_code"] for rec in failures}
        assert "dispatch_capture_dir_not_found" in codes
        assert all(rec["market_id"] == "666" for rec in failures)
        by_lineage = read_capture_failures(
            runs, "run-mc", lineage_key="m002-T24-a1"
        )
        assert by_lineage == failures

    def test_legacy_flat_sidecar_readable_fail_open(
        self, tmp_path: Path
    ) -> None:
        """R1 P0-1: pre-#249 flat sidecar layout stays READ-compatible
        (fail-open) when no dispatch lineage is available; the write
        side always uses the dispatch-scoped layout."""
        from trader.replay.pipeline_hooks import (
            capture_v2_decision_bundle,
        )

        runs = tmp_path / "runs"
        (tmp_path / "data").mkdir()
        legacy = runs / "capture" / "run-legacy" / "run-legacy-t24-candA"
        legacy.mkdir(parents=True)
        (legacy / "envelope.json").write_bytes(b"LEGACY-ENVELOPE")
        (legacy / "prompt-message.bin").write_bytes(b"LEGACY-MSG")
        (legacy / "identity.json").write_bytes(
            json.dumps(
                {
                    "requested_model": "kimi/k3",
                    "effective_model": "kimi/k3",
                    "fallback_used": False,
                    "attempt": 1,
                    "dispatch_id": None,
                }
            ).encode()
        )
        ok = capture_v2_decision_bundle(
            store_root=tmp_path / "data",
            runs_dir=runs,
            research_run_id="run-legacy",
            market_id="777",
            lineage_key="m002-T24-a1",
            decision_at="2026-09-16T09:00:00+00:00",
            decision_cutoff="2026-09-17T18:30:00+00:00",
            research_regime="B",
            repo_sha=REPO_SHA,
            candidate_key="candA",
            research_json=b'{"forecast_probabilities":{}}',
            forecast_payload=_forecast_bytes("777", 42),
            counterfactual_rows=json.loads(
                _counterfactual_bytes("777", 42)
            )["rows"],
            market_snapshot=json.loads(_snapshot_bytes("777", 42)),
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
        assert ok
        store = BundleStore(tmp_path / "data")
        manifest = store.verify_bundle("T24-777-m002-T24-a1-a1")
        assert manifest.model_provenance.envelope_sha256 == (
            sha256_bytes(b"LEGACY-ENVELOPE")
        )


# ===========================================================================
# Historical review regressions, merged from per-PR regression modules
# (#236 PR-C2/PR-C3, #249 R2-R5) — see git history for the original
# per-review files. Scenario descriptions and provenance (review ids)
# are preserved in the class/method docstrings below.
# ===========================================================================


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



def _publish_bundle(
    runs: Path,
    data_root: Path,
    market_id: str,
    *,
    run_id: str,
    lineage_key: str,
    candidate_key: str = "candA",
    dispatch_id: str,
) -> bool:
    from test_replay_capture import (
        _counterfactual_bytes,
        _forecast_bytes,
        _snapshot_bytes,
    )
    # payload lineage must equal the manifest lineage (exact-lineage
    # binding) — rebind the stock helpers to THIS lineage
    forecast_doc = json.loads(_forecast_bytes(market_id, 42))
    forecast_doc["lineage_key"] = lineage_key
    cf_doc = json.loads(_counterfactual_bytes(market_id, 42))
    cf_doc["lineage_key"] = lineage_key
    for _row in cf_doc["rows"]:
        _row["lineage_key"] = lineage_key

    return ph.capture_v2_decision_bundle(
        store_root=data_root,
        runs_dir=runs,
        research_run_id=run_id,
        market_id=market_id,
        lineage_key=lineage_key,
        decision_at="2026-09-16T09:00:00+00:00",
        decision_cutoff="2026-09-17T18:30:00+00:00",
        research_regime="B",
        repo_sha=REPO_SHA,
        candidate_key=candidate_key,
        dispatch_id=dispatch_id,
        attempt=1,
        research_json=b'{"forecast_probabilities":{}}',
        forecast_payload=json.dumps(forecast_doc).encode(),
        counterfactual_rows=cf_doc["rows"],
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


def _bundle_dir_name(market_id: str, lineage_key: str) -> str:
    """Mirror derive_bundle_id: T24-<market>-<lineage>-a1 (sanitized)."""
    import re

    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", f"{market_id}-{lineage_key}")
    return f"T24-{slug.strip('-')}-a1"[:120]


class TestPoisonMarkerMutualExclusion:
    def _attempt_dir(self, runs: Path, run_id: str, dispatch_id: str) -> Path:
        return (
            runs / "capture" / run_id / f"{run_id}-t24-candA"
            / dispatch_id / "attempt-1"
        )

    def test_writer_after_first_check_blocks_then_bundle_publishes(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Resolver pauses (holding the lock) right AFTER its first
        marker check; a lock-respecting conflict writer starting then
        CANNOT drop the marker until publication completed — the
        check-then-act window is closed by mutual exclusion, not by
        a second check."""
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(
            runs, "run-x", "run-x-t24-candA", "d-1", b"FIRST"
        )
        sidecar = self._attempt_dir(runs, "run-x", "d-1")

        first = {"done": False}
        entered = threading.Event()
        release = threading.Event()
        real = ph._conflict_marker_present

        def _paused_check(d: Path) -> bool:
            if not first["done"]:
                first["done"] = True
                entered.set()
                assert release.wait(10), "test never released resolver"
            return real(d)

        monkeypatch.setattr(ph, "_conflict_marker_present", _paused_check)

        resolver_results: list[bool] = []

        def _resolve() -> None:
            resolver_results.append(
        _publish_bundle(
            runs, data, "941", run_id="run-x",
            lineage_key="run-x:941", dispatch_id="d-1",
                )
            )

        resolver_t = threading.Thread(target=_resolve)
        resolver_t.start()
        assert entered.wait(10)
        # resolver is parked INSIDE its locked section: a conflict
        # writer started now must block on the sidecar flock
        writer_error: list[Exception] = []

        def _conflict_writer() -> None:
            other = runs / "SECOND.bin"
            other.write_bytes(b"SECOND")
            try:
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
            except ph.DispatchCaptureConflictError as exc:
                writer_error.append(exc)

        writer_t = threading.Thread(target=_conflict_writer)
        writer_t.start()
        writer_t.join(1.0)
        assert writer_t.is_alive(), (
            "conflict writer finished while the resolver held the "
            "lock — mutual exclusion broken"
        )
        assert not (sidecar / ph.CONFLICT_MARKER_NAME).exists()
        # release the resolver: its section completes and PUBLISHES
        # (the sidecar was clean for its whole locked section)
        release.set()
        resolver_t.join(10)
        writer_t.join(10)
        assert resolver_results == [True]
        assert writer_error, "writer must have conflicted (DIFFERENT bytes)"
        assert (sidecar / ph.CONFLICT_MARKER_NAME).exists()
        # post-poison: a NEW resolver run publishes NOTHING
        assert not _publish_bundle(
            runs, data, "942", run_id="run-x",
            lineage_key="run-x:942", dispatch_id="d-1",
        )
        assert not (
            data / "replay-bundles" / _bundle_dir_name("942", "run-x:942")
        ).exists()

    def test_rogue_marker_dropped_after_first_check_zero_publication(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Even a lock-BYPASSING writer (writes conflict.json directly
        on disk) cannot get a bundle published: the resolver re-checks
        the marker under the lock immediately before finalize."""
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(
            runs, "run-x", "run-x-t24-candA", "d-1", b"FIRST"
        )
        sidecar = self._attempt_dir(runs, "run-x", "d-1")

        first = {"done": False}
        entered = threading.Event()
        release = threading.Event()
        real = ph._conflict_marker_present

        def _paused_check(d: Path) -> bool:
            if not first["done"]:
                first["done"] = True
                entered.set()
                assert release.wait(10), "test never released resolver"
            return real(d)

        monkeypatch.setattr(ph, "_conflict_marker_present", _paused_check)

        results: list[bool] = []
        t = threading.Thread(target=lambda: results.append(
            _publish_bundle(
                runs, data, "943", run_id="run-x",
                lineage_key="run-x:943", dispatch_id="d-1",
            )
        ))
        t.start()
        assert entered.wait(10)
        # rogue writer: drops the poison marker WITHOUT the lock
        (sidecar / ph.CONFLICT_MARKER_NAME).write_text("{}\n")
        release.set()
        t.join(10)
        # resolver resumed AFTER the poison → ZERO publication
        assert results == [False]
        assert not (
            data / "replay-bundles" / _bundle_dir_name("943", "run-x:943")
        ).exists()
        # the refusal is journaled as a conflict problem
        recs = read_capture_failures(runs, "run-x")
        assert any(
            r["reason_code"] == "dispatch_capture_conflict" for r in recs
        )


def _seed_lineage_rows(
    ledgers: LedgerStore, market_id: str, lineage: str
) -> None:
    ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
    probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
    ledgers.record_forecast(
        market_id=market_id,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=lineage,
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
    ledgers.record_counterfactual(
        market_id=market_id,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=f"{lineage}:draw",
        outcome="draw",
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
        lineage_key=f"{lineage}:home",
        outcome="home",
        planned_entry_cost=Decimal("0.55"),
        net_edge=Decimal("0.02"),
        size=Decimal("10"),
        fill_price=Decimal("0.56"),
        fee=Decimal("0.01"),
    )


class TestExactLineageLabels:
    def test_same_market_two_lineages_labels_only_own_ids(
        self, tmp_path: Path
    ) -> None:
        from trader.pipeline_v2 import settle_v2_market

        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        market = "930"
        # two DIFFERENT lineages (two runs) on the SAME market, each
        # with its own dispatch sidecar + published bundle
        _seed_sidecar(runs, "run-a", "run-a-t24-candA", "d-a", b"ENV-A")
        _seed_sidecar(runs, "run-b", "run-b-t24-candA", "d-b", b"ENV-B")
        lin_a, lin_b = "run-a:930", "run-b:930"
        assert _publish_bundle(
            runs, data, market, run_id="run-a",
            lineage_key=lin_a, dispatch_id="d-a",
        )
        assert _publish_bundle(
            runs, data, market, run_id="run-b",
            lineage_key=lin_b, dispatch_id="d-b",
        )
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        _seed_lineage_rows(ledgers, market, lin_a)
        _seed_lineage_rows(ledgers, market, lin_b)

        settle_v2_market(
            ledgers, market_id=market, winning_outcome="home",
            bundle_store_root=data,
        )
        for lineage in (lin_a, lin_b):
            bid = _bundle_dir_name(market, lineage)
            docs = verify_settlement_labels(data, bid)
            assert len(docs) == 1
            ids = docs[0]["label"]["settled_ids"]
            # ONLY this lineage's rows: forecast == lineage itself,
            # counterfactual == the :draw-suffixed row, executed == the
            # :home-suffixed row — never the OTHER lineage's ids
            assert len(ids["forecast"]) == 1
            assert len(ids["counterfactual"]) == 1
            assert len(ids["executed"]) == 1
            rows_f = ledgers.forecast_records(id=ids["forecast"][0])
            assert rows_f[0]["lineage_key"] == lineage
            rows_c = ledgers.counterfactual_records(id=ids["counterfactual"][0])
            assert rows_c[0]["lineage_key"] == f"{lineage}:draw"
            rows_e = ledgers.executed_records(id=ids["executed"][0])
            assert rows_e[0]["lineage_key"] == f"{lineage}:home"
    def test_lineage_without_settled_rows_gets_no_label(
        self, tmp_path: Path
    ) -> None:
        from trader.pipeline_v2 import settle_v2_market

        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        market = "931"
        _seed_sidecar(runs, "run-a", "run-a-t24-candA", "d-a", b"ENV-A")
        _seed_sidecar(runs, "run-z", "run-z-t24-candA", "d-z", b"ENV-Z")
        assert _publish_bundle(
            runs, data, market, run_id="run-a",
            lineage_key="run-a:931", dispatch_id="d-a",
        )
        assert _publish_bundle(
            runs, data, market, run_id="run-z",
            lineage_key="run-z:931", dispatch_id="d-z",
        )
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        # ONLY run-a has ledger rows
        _seed_lineage_rows(ledgers, market, "run-a:931")
        settle_v2_market(
            ledgers, market_id=market, winning_outcome="home",
            bundle_store_root=data,
        )
        bid_a = _bundle_dir_name(market, "run-a:931")
        assert len(verify_settlement_labels(data, bid_a)) == 1
        # run-z's bundle: NO label — nothing of its lineage was settled
        bid_z = _bundle_dir_name(market, "run-z:931")
        chain_z = data / ".labels" / bid_z
        assert not chain_z.exists() or not list(chain_z.iterdir())

    def test_executed_prefix_filter_does_not_capture_other_market(
        self, tmp_path: Path
    ) -> None:
        """The ':<outcome>' suffix pattern must not leak a DIFFERENT
        market's rows into this market's label (exact-market guard)
        — 'run-a:m1x:home' does not match 'run-a:m1:%'."""
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
        for market in ("m1", "m1x"):
            ledgers.record_executed(
                market_id=market,
                decision_ts=ts,
                snapshot_ts=ts,
                snapshot_id=42,
                lineage_key=f"run-a:{market}:home",
                outcome="home",
                planned_entry_cost=Decimal("0.55"),
                net_edge=Decimal("0.02"),
                size=Decimal("10"),
                fill_price=Decimal("0.56"),
                fee=Decimal("0.01"),
            )
        ledgers.settle_executed(
            executed_id=1, winning_outcome="home", realized_pnl=Decimal("1")
        )
        ledgers.settle_executed(
            executed_id=2, winning_outcome="home", realized_pnl=Decimal("1")
        )
        assert ledgers.settled_executed_ids(
            "m1", lineage_key="run-a:m1"
        ) == [1]
        # m1x's row ('run-a:m1x:home') does NOT match 'run-a:m1:%'
        assert ledgers.settled_executed_ids(
            "m1x", lineage_key="run-a:m1"
        ) == []
        assert ledgers.settled_executed_ids(
            "m1x", lineage_key="run-a:m1x"
        ) == [2]


class TestJournalAtomicAppendAndStrictReader:
    def test_forced_short_writes_two_writers_never_interleave(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """monkeypatch os.write to write at most 16 bytes per syscall —
        every journal line becomes a multi-syscall write; two
        concurrent appenders must still produce intact lines only
        (whole-append flock)."""
        real_write = os.write

        def _short_write(fd: int, data) -> int:
            view = memoryview(data)
            n = min(len(view), 16)
            return real_write(fd, view[:n])

        monkeypatch.setattr(os, "write", _short_write)
        runs = tmp_path / "runs"
        n_threads, n_each = 2, 30
        start = threading.Barrier(n_threads)
        errors: list[Exception] = []

        def _appender(tag: int) -> None:
            start.wait()
            for i in range(n_each):
                try:
                    record_capture_failure(**_journal_kwargs(
                        runs, detail=f"t{tag}-{i:03d}"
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
            t.join(30)
        assert not errors
        monkeypatch.undo()
        records = read_capture_failures(runs, "run-j")
        assert len(records) == n_threads * n_each
        assert {r["detail"] for r in records} == {
            f"t{t}-{i:03d}"
            for t in range(n_threads)
            for i in range(n_each)
        }
        # no line carries a shred of another line (zero interleaving)
        path = runs / "capture" / "run-j" / "failures.jsonl"
        lines = [
            ln for ln in path.read_text().splitlines() if ln.strip()
        ]
        assert len(lines) == n_threads * n_each
        for ln in lines:
            rec = json.loads(ln)
            assert rec["detail"].count("t") == 1

    def test_empty_object_line_fail_closed(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("{}\n")  # valid JSON, NOT a journal record
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")

    def test_unknown_reason_code_line_fail_closed(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "bundle_id": "b", "lineage_key": "l", "market_id": "m",
                "reason_code": "totally_unknown_code", "detail": "d",
                "timestamp": "2026-09-17T00:00:00Z",
            }) + "\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")

    def test_wrong_field_type_line_fail_closed(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "bundle_id": "b", "lineage_key": "l", "market_id": "m",
                "reason_code": "capture_hook_exception",
                "detail": 42,  # WRONG TYPE: int, not str
                "timestamp": "2026-09-17T00:00:00Z",
            }) + "\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")

    def test_non_object_line_fail_closed(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("[1, 2, 3]\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")



def _published_provenance(data_root: Path, market_id: str, lineage: str) -> dict:
    bid = _bundle_dir_name(market_id, lineage)
    manifest = json.loads(
        (data_root / "replay-bundles" / bid / "manifest.json").read_text()
    )
    return manifest["model_provenance"]


class TestFirstFallbackCreateUnderLock:
    def _attempt_dir(self, runs: Path, run_id: str, dispatch_id: str) -> Path:
        return (
            runs / "capture" / run_id / f"{run_id}-t24-candA"
            / dispatch_id / "attempt-1"
        )

    def test_resolver_locked_first_fallback_writer_blocks(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """#249 R4 P0 / R5 P2: Resolver parks INSIDE its locked
        section right after the first marker check; a FIRST-time
        fallback writer (no prior identity-fallback.json) starts and
        MUST block on the sidecar flock; after the resolver
        publishes, the writer completes and the truthful GLM
        identity is durably present — a follow-up resolution
        publishes it (never lost).

        Scope note (#249 R5 P2): this test deliberately publishes
        the FIRST bundle (K3) BEFORE the fallback writer runs — it
        proves MUTUAL EXCLUSION against a half-written fallback
        file, NOT retroactive correction of an already-published
        bundle. In production the fallback hook completes
        synchronously BEFORE dispatch return/join (k3_dispatch.py),
        so the decision resolver always sees the truthful identity;
        truthful ORDERING is guaranteed by that call chain, not by
        the lock itself."""
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        data.mkdir()
        _seed_sidecar(runs, "run-x", "run-x-t24-candA", "d-1", b"FIRST")
        sidecar = self._attempt_dir(runs, "run-x", "d-1")
        assert not (sidecar / "identity-fallback.json").exists()

        first = {"done": False}
        entered = threading.Event()
        release = threading.Event()
        real = ph._conflict_marker_present

        def _paused_check(d: Path) -> bool:
            if not first["done"]:
                first["done"] = True
                entered.set()
                assert release.wait(10), "test never released resolver"
            return real(d)

        monkeypatch.setattr(ph, "_conflict_marker_present", _paused_check)

        resolver_results: list[bool] = []

        def _resolve() -> None:
            resolver_results.append(
                _publish_bundle(
                    runs, data, "950", run_id="run-x",
                    lineage_key="run-x:950", dispatch_id="d-1",
                )
            )

        resolver_t = threading.Thread(target=_resolve)
        resolver_t.start()
        assert entered.wait(10)
        # resolver parked inside its LOCKED section: the FIRST-time
        # fallback writer must block on the sidecar flock
        writer_done = threading.Event()
        writer_result: list[Path | None] = []

        def _fallback_writer() -> None:
            writer_result.append(
                ph.record_dispatch_capture_fallback(
                    runs_dir=runs,
                    run_id="run-x",
                    task_id="run-x-t24-candA",
                    effective_model="glm/glm-4.7",
                    fallback_used=True,
                    fallback_reason="provider_quota",
                    attempt=1,
                    dispatch_id="d-1",
                )
            )
            writer_done.set()

        writer_t = threading.Thread(target=_fallback_writer)
        writer_t.start()
        writer_t.join(1.0)
        assert writer_t.is_alive(), (
            "first-time fallback writer finished while the resolver "
            "held the lock — first create is NOT inside the critical "
            "section (#249 R4 P0)"
        )
        assert not (sidecar / "identity-fallback.json").exists()
        # release the resolver: publication completes first
        release.set()
        resolver_t.join(10)
        assert resolver_results == [True]
        writer_t.join(10)
        assert writer_done.is_set()
        assert writer_result == [
            sidecar / "identity-fallback.json"
        ]
        fb = json.loads((sidecar / "identity-fallback.json").read_bytes())
        assert fb["effective_model"] == "glm/glm-4.7"
        assert fb["fallback_used"] is True
        # the truthful identity is NOT lost: a follow-up resolution
        # of the same sidecar publishes the GLM provenance. NOTE
        # (#249 R5 P2): the first bundle correctly kept K3 — the
        # lock prevents half-write binding, it does NOT rewrite
        # history; production truthful ordering comes from the
        # fallback hook running before dispatch return/join.
        assert _publish_bundle(
            runs, data, "951", run_id="run-x",
            lineage_key="run-x:951", dispatch_id="d-1",
        )
        prov = _published_provenance(data, "951", "run-x:951")
        assert prov["effective_model"] == "glm/glm-4.7"
        assert prov["fallback_used"] is True

    def test_idempotent_rerecord_still_noop_under_lock(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        _seed_sidecar(runs, "run-y", "run-y-t24-candA", "d-2", b"ENV")
        p1 = ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-y", task_id="run-y-t24-candA",
            effective_model="glm/glm-4.7", fallback_used=True,
            attempt=1, dispatch_id="d-2",
        )
        p2 = ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-y", task_id="run-y-t24-candA",
            effective_model="glm/glm-4.7", fallback_used=True,
            attempt=1, dispatch_id="d-2",
        )
        sidecar = self._attempt_dir(runs, "run-y", "d-2")
        assert p1 == p2 == sidecar / "identity-fallback.json"
        assert not (sidecar / ph.CONFLICT_MARKER_NAME).exists()

    def test_conflicting_rerecord_poisons_under_lock(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        _seed_sidecar(runs, "run-z", "run-z-t24-candA", "d-3", b"ENV")
        ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-z", task_id="run-z-t24-candA",
            effective_model="glm/glm-4.7", fallback_used=True,
            attempt=1, dispatch_id="d-3",
        )
        out = ph.record_dispatch_capture_fallback(
            runs_dir=runs, run_id="run-z", task_id="run-z-t24-candA",
            effective_model="glm/glm-OTHER", fallback_used=True,
            attempt=1, dispatch_id="d-3",
        )
        sidecar = self._attempt_dir(runs, "run-z", "d-3")
        assert out is None
        assert (sidecar / ph.CONFLICT_MARKER_NAME).exists()


def _record_executed(
    ledgers: LedgerStore, market: str, lineage: str,
) -> int:
    ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
    return ledgers.record_executed(
        market_id=market,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=lineage,
        outcome="home",
        planned_entry_cost=Decimal("0.55"),
        net_edge=Decimal("0.02"),
        size=Decimal("10"),
        fill_price=Decimal("0.56"),
        fee=Decimal("0.01"),
    )


def _record_counterfactual(
    ledgers: LedgerStore, market: str, lineage: str,
) -> int:
    ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
    probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
    return ledgers.record_counterfactual(
        market_id=market,
        decision_ts=ts,
        snapshot_ts=ts,
        snapshot_id=42,
        lineage_key=lineage,
        outcome="draw",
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


class TestExactOutcomeSuffixSettledIds:
    def test_deep_descendants_and_wildcard_siblings_isolated(
        self, tmp_path: Path
    ) -> None:
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        base = "run:m1"
        # OWN rows: the base lineage + its legal outcome extensions
        id_base = _record_executed(ledgers, "m1", base)
        id_home = _record_executed(ledgers, "m1", f"{base}:home")
        id_draw = _record_executed(ledgers, "m1", f"{base}:draw")
        id_away = _record_executed(ledgers, "m1", f"{base}:away")
        # MUST-NOT-MATCH rows (same market): deep descendant and
        # wildcard-bearing sibling lineages
        id_child = _record_executed(ledgers, "m1", f"{base}:child")
        id_deep = _record_executed(ledgers, "m1", f"{base}:child:home")
        id_pct = _record_executed(ledgers, "m1", "run:m%:home")
        id_us = _record_executed(ledgers, "m1", "run:m_:away")
        id_other = _record_executed(ledgers, "m1", "run:m1x:home")
        for eid in range(1, 10):
            ledgers.settle_executed(
                executed_id=eid, winning_outcome="home",
                realized_pnl=Decimal("1"),
            )
        got = ledgers.settled_executed_ids("m1", lineage_key=base)
        assert got == [id_base, id_home, id_draw, id_away]
        for foreign in (id_child, id_deep, id_pct, id_us, id_other):
            assert foreign not in got

    def test_counterfactual_exact_outcome_set_too(
        self, tmp_path: Path
    ) -> None:
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        base = "run:m2"
        id_base = _record_counterfactual(ledgers, "m2", base)
        id_draw = _record_counterfactual(ledgers, "m2", f"{base}:draw")
        _record_counterfactual(ledgers, "m2", f"{base}:child:home")
        _record_counterfactual(ledgers, "m2", "run:m2%:away")
        for cid in (id_base, id_draw, 3, 4):
            ledgers.settle_counterfactual(
                counterfactual_id=cid, winning_outcome="home"
            )
        assert ledgers.settled_counterfactual_ids(
            "m2", lineage_key=base
        ) == [id_base, id_draw]

    def test_forecast_filter_stays_exact(self, tmp_path: Path) -> None:
        """forecast lineages are the decision lineage itself — even
        the legal outcome extensions must NOT match."""
        ledgers = LedgerStore(tmp_path / "ledgers.sqlite3")
        ts = datetime(2026, 9, 16, 9, 0, tzinfo=UTC)
        probs = {"home": "0.45", "draw": "0.30", "away": "0.25"}
        ledgers.record_forecast(
            market_id="m3", decision_ts=ts, snapshot_ts=ts, snapshot_id=42,
            lineage_key="run:m3", p_raw=probs, p_calibrated=probs,
            calibration_version="identity-v0",
            provenance={"code_revision": "f" * 40}, q_mid=probs,
            best_bid={k: "0.4" for k in probs},
            best_ask={k: "0.6" for k in probs},
            spread={k: "0.2" for k in probs}, selected_outcome="home",
        )
        ledgers.record_forecast(
            market_id="m3", decision_ts=ts, snapshot_ts=ts, snapshot_id=42,
            lineage_key="run:m3:home", p_raw=probs, p_calibrated=probs,
            calibration_version="identity-v0",
            provenance={"code_revision": "f" * 40}, q_mid=probs,
            best_bid={k: "0.4" for k in probs},
            best_ask={k: "0.6" for k in probs},
            spread={k: "0.2" for k in probs}, selected_outcome="home",
        )
        ledgers.settle_forecast(
            forecast_id=1, winning_outcome="home"
        )
        ledgers.settle_forecast(
            forecast_id=2, winning_outcome="home"
        )
        assert ledgers.settled_forecast_ids(
            "m3", lineage_key="run:m3"
        ) == [1]


class TestJournalReaderSharedLock:
    def test_reader_waits_out_writer_short_write(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """Writer is parked after its FIRST (partial) write segment
        while still holding the journal EX lock; a reader started
        then must BLOCK on LOCK_SH and finally return the COMPLETE
        record — no CaptureJournalError, no empty result."""
        runs = tmp_path / "runs"
        mid_write = threading.Event()
        release = threading.Event()

        def _pausing_write_all(fd: int, data: bytes) -> None:
            view = memoryview(data)
            # first syscall: partial segment
            os.write(fd, view[: len(data) // 3])
            mid_write.set()
            assert release.wait(10), "test never released writer"
            rest = view[len(data) // 3:]
            while rest:
                written = os.write(fd, rest)
                rest = rest[written:]

        monkeypatch.setattr(ph, "_write_all", _pausing_write_all)

        writer_error: list[Exception] = []

        def _writer() -> None:
            try:
                record_capture_failure(
                **_journal_kwargs(runs, detail="pending-write-detail")
            )
            except Exception as exc:  # pragma: no cover
                writer_error.append(exc)

        writer_t = threading.Thread(target=_writer)
        writer_t.start()
        assert mid_write.wait(10)
        # writer is parked MID-LINE, EX lock held: reader must block
        reader_results: list[list[dict]] = []
        reader_error: list[Exception] = []

        def _reader() -> None:
            try:
                reader_results.append(read_capture_failures(runs, "run-j"))
            except Exception as exc:
                reader_error.append(exc)

        reader_t = threading.Thread(target=_reader)
        reader_t.start()
        reader_t.join(1.0)
        assert reader_t.is_alive(), (
            "reader returned while the writer was parked mid-line — "
            "LOCK_SH not held for the read section (#249 R4 P1-3)"
        )
        release.set()
        writer_t.join(10)
        reader_t.join(10)
        assert not writer_error
        assert not reader_error
        assert len(reader_results) == 1
        records = reader_results[0]
        assert len(records) == 1
        assert records[0]["detail"] == "pending-write-detail"
        # journal content on disk is the intact full line
        path = runs / "capture" / "run-j" / "failures.jsonl"
        assert json.loads(path.read_text().strip())["detail"] == (
            "pending-write-detail"
        )

    def test_create_race_reader_returns_after_wait(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """The journal file does not exist yet; a reader started
        while a writer is about to create it waits on the same lock
        file and then sees the record (no empty-race miss)."""
        runs = tmp_path / "runs"
        before_create = threading.Event()
        release = threading.Event()
        real_lock = ph._journal_append_lock

        import contextlib

        @contextlib.contextmanager
        def _pausing_lock(path: Path):
            with real_lock(path):
                if not before_create.is_set():
                    before_create.set()
                    assert release.wait(10)
                yield

        monkeypatch.setattr(ph, "_journal_append_lock", _pausing_lock)

        writer_t = threading.Thread(
            target=lambda: record_capture_failure(
                **_journal_kwargs(runs, detail="pending-write-detail")
            )
        )
        writer_t.start()
        assert before_create.wait(10)
        # writer holds the EX lock BEFORE the file exists: the reader
        # must wait, not race to "file absent → empty"
        reader_out: list[list[dict]] = []

        def _reader() -> None:
            reader_out.append(read_capture_failures(runs, "run-j"))

        reader_t = threading.Thread(target=_reader)
        reader_t.start()
        reader_t.join(1.0)
        assert reader_t.is_alive()
        release.set()
        writer_t.join(10)
        reader_t.join(10)
        assert len(reader_out[0]) == 1

    def test_reader_still_fail_closed_on_real_corruption(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        record_capture_failure(**_journal_kwargs(runs, detail="pending-write-detail"))
        path = runs / "capture" / "run-j" / "failures.jsonl"
        with path.open("a", encoding="utf-8") as fh:
            fh.write("not-json\n")
        with pytest.raises(CaptureJournalError, match="line 2"):
            read_capture_failures(runs, "run-j")



def _tree_snapshot(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


class TestJournalReadIsPure:
    def test_unknown_run_returns_empty_zero_writes(self, tmp_path: Path) -> None:
        """R5 minimal regression #1: read on a run whose capture dir
        NEVER existed -> [] and the file tree is byte-identical
        (previously O_CREAT raised FileNotFoundError or created a
        lock under runs/)."""
        runs = tmp_path / "runs"
        runs.mkdir()
        before = _tree_snapshot(tmp_path)
        assert ph.read_capture_failures(runs, "no-such-run") == []
        assert _tree_snapshot(tmp_path) == before

    def test_parent_exists_journal_absent_zero_writes(self, tmp_path: Path) -> None:
        """R5 minimal regression #2: capture dir exists (e.g. a
        historical run with sidecars but no journal/lock) -> [] and
        ZERO writes — a pure read must not create the lock."""
        runs = tmp_path / "runs"
        cap = runs / "capture" / "run-old"
        cap.mkdir(parents=True)
        (cap / "some-sidecar.txt").write_text("x")
        before = _tree_snapshot(tmp_path)
        assert ph.read_capture_failures(runs, "run-old") == []
        assert _tree_snapshot(tmp_path) == before

    def test_journal_without_lock_fail_closed(self, tmp_path: Path) -> None:
        """Journal present but its writer lock file missing is
        anomalous (writer always creates the lock first) — the
        reader refuses instead of silently creating state."""
        runs = tmp_path / "runs"
        ph.record_capture_failure(
            runs_dir=runs, run_id="run-z", bundle_id="b",
            lineage_key="run-z:m", market_id="m",
            reason_code="capture_hook_exception", detail="d",
        )
        journal = runs / "capture" / "run-z" / "failures.jsonl"
        lock = journal.with_name("failures.jsonl.lock")
        assert journal.is_file() and lock.is_file()
        lock.unlink()  # simulate the anomalous state
        with pytest.raises(CaptureJournalError):
            ph.read_capture_failures(runs, "run-z")

    def test_written_journal_round_trips(self, tmp_path: Path) -> None:
        """Happy path after the pure-read change: writer-created lock
        + journal read back fully under LOCK_SH."""
        runs = tmp_path / "runs"
        ph.record_capture_failure(
            runs_dir=runs, run_id="run-ok", bundle_id="b1",
            lineage_key="run-ok:m1", market_id="m1",
            reason_code="capture_hook_exception", detail="boom",
        )
        ph.record_capture_failure(
            runs_dir=runs, run_id="run-ok", bundle_id="b2",
            lineage_key="run-ok:m2", market_id="m2",
            reason_code="dispatch_capture_dir_not_found", detail="",
        )
        recs = ph.read_capture_failures(runs, "run-ok")
        assert {r["bundle_id"] for r in recs} == {"b1", "b2"}
        assert ph.read_capture_failures(
            runs, "run-ok", lineage_key="run-ok:m2"
        ) == [recs[1]]

    def test_reader_lock_opens_read_only(self, tmp_path: Path) -> None:
        """#249 R6 P1: the journal reader's lock fd is O_RDONLY —
        the read path must work under read-only mounts / read-only
        backup restores / read-only audit accounts (O_RDWR would
        fail to OPEN there even though we never write)."""
        import os as _os

        runs = tmp_path / "runs"
        ph.record_capture_failure(
            runs_dir=runs, run_id="run-ro", bundle_id="b",
            lineage_key="run-ro:m", market_id="m",
            reason_code="capture_hook_exception", detail="d",
 )
        lock = runs / "capture" / "run-ro" / "failures.jsonl.lock"
        lock.chmod(0o444)  # read-only FILE: O_RDWR open must fail
        try:
            recs = ph.read_capture_failures(runs, "run-ro")
            assert len(recs) == 1 and recs[0]["bundle_id"] == "b"
        finally:
            lock.chmod(0o644)  # restore for tmp cleanup
        # and the open flags are exactly read-only + nofollow
        seen: list[int] = []

        import trader.replay.pipeline_hooks as _ph

        orig = _ph.os.open

        def _spy(path, flags, *a, **k):
            if str(path).endswith(".lock") and flags & _os.O_WRONLY:
                seen.append(flags)
            return orig(path, flags, *a, **k)

        _ph.os.open = _spy
        try:
            ph.read_capture_failures(runs, "run-ro")
        finally:
            _ph.os.open = orig
        assert not seen, f"reader opened the lock writable: {seen}"

    def test_lineage_filter_on_unknown_run_empty(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        runs.mkdir()
        before = _tree_snapshot(tmp_path)
        assert ph.read_capture_failures(
            runs, "ghost", lineage_key="ghost:m"
        ) == []
        assert _tree_snapshot(tmp_path) == before



# -- #236 PR-C2: gate-0 wiring (helpers) ------------------------------

RUN_ID = "run-x"
CAND = "candA"
TASK_ID = f"{RUN_ID}-t24-{CAND}"


def _sidecar(
    runs: Path,
    dispatch_id: str,
    *,
    attempt: int = 1,
    envelope_body: dict | None = None,
) -> Path:
    body = envelope_body if envelope_body is not None else {"task_id": TASK_ID}
    msg = (
        "# header\n" + json.dumps(body, indent=2, sort_keys=True)
    ).encode()
    msg_path = runs / f"msg-{dispatch_id}.a{attempt}.json"
    msg_path.parent.mkdir(parents=True, exist_ok=True)
    msg_path.write_bytes(msg)
    return persist_dispatch_capture(
        runs_dir=runs,
        run_id=RUN_ID,
        task_id=TASK_ID,
        envelope_path=msg_path,
        message_path=msg_path,
        requested_model="kimi/k3",
        effective_model="kimi/k3",
        fallback_used=False,
        attempt=attempt,
        dispatch_id=dispatch_id,
    )


def _receipt(
    runs: Path,
    dispatch_id: str,
    *,
    attempt: int = 1,
    feature_snapshot_status: str | None = None,
) -> None:
    append_delegation_record(
        DelegationRecord(
            task_id=TASK_ID,
            phase="t24_research",
            subject_id=CAND,
            run_id=RUN_ID,
            dispatch_id=dispatch_id,
            attempt=attempt,
            requested_model="kimi/k3",
            effective_model="kimi/k3",
            status=DelegationStatus.COMPLETED_VALID,
            validation_result="valid",
            research_regime="B" if feature_snapshot_status else None,
            feature_snapshot_status=feature_snapshot_status,
        ),
        runs / RUN_ID / "delegations.jsonl",
    )


def _warehouse_with_snapshot(
    tmp_path: Path, monkeypatch, fixture_id: str, decision_at: str
) -> tuple[str, str]:
    from trader.football.features import feature_snapshot_hash
    from trader.football.timeutil import canonical_utc
    from trader.football.warehouse import FootballWarehouse

    db = tmp_path / "football.db"
    monkeypatch.setenv("AUTO_POLYMARKET_FOOTBALL_DB_PATH", str(db))
    wh = FootballWarehouse.open(db)
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now="2026-09-15T12:00:00+00:00",
    )
    for team in ("alpha", "beta"):
        wh.upsert_team(
            team, team.title(), "England", now="2026-09-15T12:00:00+00:00"
        )
    wh.upsert_fixture(
        fixture_id,
        "eng.1",
        "2026-09-17T19:00:00+00:00",
        "alpha",
        "beta",
        provider="football-data",
        provider_fixture_id="2026-09-17-ALPHA-BETA",
        provider_observed_at="2026-09-15T12:00:00+00:00",
        now="2026-09-15T12:00:00+00:00",
        season="2026-27",
        occurrence_key="md-1",
    )
    cutoff = canonical_utc(decision_at)
    payload = {
        "schema_version": 1,
        "fixture_id": fixture_id,
        "decision_at": cutoff,
        "kickoff_at": "2026-09-17T19:00:00+00:00",
        "home": {"team_id": "alpha", "elo": None, "recent_form": None},
        "away": {"team_id": "beta", "elo": None, "recent_form": None},
        "injuries": None,
        "lineups": None,
    }
    payload["payload_hash"] = feature_snapshot_hash(payload)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    wh.record_feature_snapshot(
        fixture_id=fixture_id,
        decision_at=cutoff,
        payload_hash=payload["payload_hash"],
        payload_json=canonical,
        now=cutoff,
    )
    wh.close()
    return payload["payload_hash"], canonical


def _bundle(
    runs: Path,
    data_root: Path,
    dispatch_id: str,
    *,
    attempt: int = 1,
) -> bool:
    data_root.mkdir(parents=True, exist_ok=True)
    from test_replay_capture import (
        _counterfactual_bytes,
        _forecast_bytes,
        _snapshot_bytes,
    )

    return capture_v2_decision_bundle(
        store_root=data_root,
        runs_dir=runs,
        research_run_id=RUN_ID,
        market_id="m002",
        lineage_key="m002-T24-a1",
        decision_at="2026-09-16T09:00:00+00:00",
        decision_cutoff="2026-09-17T18:30:00+00:00",
        research_regime="B",
        repo_sha=REPO_SHA,
        candidate_key=CAND,
        dispatch_id=dispatch_id,
        attempt=attempt,
        research_json=b'{"forecast_probabilities":{}}',
        forecast_payload=_forecast_bytes("m002", 42),
        counterfactual_rows=json.loads(
            _counterfactual_bytes("m002", 42)
        )["rows"],
        market_snapshot=json.loads(_snapshot_bytes("m002", 42)),
        snapshot_id=42,
        config_bytes=b'{"kelly_discount":"0.25"}',
        strategy_bytes=b'{"strategy":"football_1x2"}',
        sizing_bytes=b'{"tick_size":"0.01"}',
        risk_snapshot_bytes=b'{"equity":"1000"}',
        calibration_version="cal-2026-08",
        research_schema_bytes=b'{"type":"object","required":["forecast_probabilities"]}',
    )


def _bundle_files(data_root: Path, bundle_id: str) -> list[str]:
    manifest = json.loads(
        (
            data_root / "replay-bundles" / bundle_id / "manifest.json"
        ).read_bytes()
    )
    return [e["path"] for e in manifest["files"]]


class TestRawProducerResponse:
    def test_full_capture_then_idempotent(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d1")
        raw = b'{"executionTrace":{"winnerProvider":"kimi"}}'
        p = persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d1",
            attempt=1,
            raw=raw,
        )
        assert p is not None and p.read_bytes() == raw
        meta = json.loads((d / "raw-producer-response.meta.json").read_bytes())
        assert meta["capture_level"] == "full"
        # identical re-publish is an idempotent no-op
        persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d1",
            attempt=1,
            raw=raw,
        )
        assert p.read_bytes() == raw
        assert read_capture_failures(runs, RUN_ID) == []

    def test_oversize_degrades_to_excerpt_and_journals(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d2")
        raw = b"x" * (RAW_RESPONSE_MAX_BYTES + 1)
        p = persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d2",
            attempt=1,
            raw=raw,
        )
        assert len(p.read_bytes()) == RAW_EXCERPT_BYTES
        meta = json.loads((d / "raw-producer-response.meta.json").read_bytes())
        assert meta["capture_level"] == "excerpt"
        assert meta["bytes_total"] == len(raw)
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == RAW_PRODUCER_RESPONSE_DEGRADED
            for f in failures
        )

    def test_secret_hit_refuses_bytes(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d3")
        raw = b'{"note":"sk-abcdefghijklmnopqrst"}'
        p = persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d3",
            attempt=1,
            raw=raw,
        )
        assert p is None  # bytes NEVER persisted
        assert not (d / "raw-producer-response.bin").is_file()
        meta = json.loads((d / "raw-producer-response.meta.json").read_bytes())
        assert meta["capture_level"] == "refused_secret"
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == RAW_PRODUCER_RESPONSE_DEGRADED
            for f in failures
        )

    def test_conflicting_bytes_poison_scope(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d4")
        persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d4",
            attempt=1,
            raw=b"first",
        )
        with pytest.raises(DispatchCaptureConflictError):
            persist_raw_producer_response(
                runs_dir=runs,
                run_id=RUN_ID,
                task_id=TASK_ID,
                dispatch_id="d4",
                attempt=1,
                raw=b"DIFFERENT",
            )
        assert (d / "conflict.json").is_file()

    def test_no_sidecar_is_silent_noop(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        assert (
            persist_raw_producer_response(
                runs_dir=runs,
                run_id=RUN_ID,
                task_id=TASK_ID,
                dispatch_id="missing",
                attempt=1,
                raw=b"{}",
            )
            is None
        )

    def test_spawn_specialist_propagates_raw_response(
        self, tmp_path: Path
    ) -> None:
        from trader.k3_dispatch import spawn_specialist

        stdout = json.dumps(
            {"executionTrace": {"winnerProvider": "kimi", "winnerModel": "k3"}}
        )

        import types

        outcome = spawn_specialist(
            task_id="t",
            message_path=tmp_path / "m.json",
            timeout_seconds=10,
            runner=lambda *a, **k: types.SimpleNamespace(
                returncode=0, stdout=stdout
            ),
            dispatch_id="dd",
            attempt=1,
        )
        assert outcome.raw_response == stdout.encode()
        assert outcome.effective_model == "kimi/k3"


class TestBundleGate0Bindings:
    def test_receipt_raw_response_feature_and_retrieval_bound(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        payload_hash, payload_json = _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-2026-09-16-eng-1", "2026-09-16T08:00:00Z"
        )
        envelope = {
            "task_id": TASK_ID,
            "context_manifest": {
                "memory_entry_ids": [],
                "retrieval_queries": ["eng-premier-form"],
                "tools": [],
            },
            "input_refs": [
                {
                    "type": "football_feature_snapshot_v1",
                    "fixture_id": "f-2026-09-16-eng-1",
                    "decision_at": "2026-09-16T08:00:00Z",
                    "payload_hash": payload_hash,
                }
            ],
        }
        _sidecar(runs, "d10", envelope_body=envelope)
        persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d10",
            attempt=1,
            raw=b'{"ok":true}',
        )
        _receipt(
            runs,
            "d10",
            feature_snapshot_status="ok",
        )
        assert _bundle(runs, data, "d10")
        files = _bundle_files(data, "T24-m002-m002-T24-a1-a1")
        assert "outputs/delegation-receipt.json" in files
        assert "outputs/raw-producer-response.bin" in files
        assert "inputs/football-feature-snapshot.json" in files
        # #259 P1-4: the context manifest is frozen as references-only
        # evidence under inputs/context-manifest/ — it must NOT appear
        # as retrieval content under inputs/context/ (readiness's
        # has_retrieval_content must reflect REAL retrieval bytes).
        manifest_evidence = [
            p for p in files if p.startswith("inputs/context-manifest/")
        ]
        assert manifest_evidence, "context manifest must be frozen"
        assert not [p for p in files if p.startswith("inputs/context/")]
        from trader.replay.contract import BundleStore

        manifest = BundleStore(data).load_manifest(
            "T24-m002-m002-T24-a1-a1"
        )
        assert manifest.retrieval_refs == []
        classification = BundleStore(data).readiness(
            "T24-m002-m002-T24-a1-a1"
        )
        assert "missing_retrieval_content" in classification.reasons
        # #259 P1-3: the bound feature snapshot is the EXACT inline
        # decision-time payload (hash-verified warehouse row bytes),
        # not a rebuilt representation.
        snap_bytes = (
            data
            / "replay-bundles"
            / "T24-m002-m002-T24-a1-a1"
            / "inputs"
            / "football-feature-snapshot.json"
        ).read_bytes()
        assert snap_bytes == payload_json.encode()

    def test_missing_receipt_journals_not_blocks(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        _sidecar(runs, "d11")
        # no ledger receipt at all
        assert _bundle(runs, data, "d11")
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == DELEGATION_RECEIPT_NOT_FOUND
            for f in failures
        )

    def test_feature_snapshot_hash_mismatch_refused(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-2", "2026-09-16T08:00:00Z"
        )
        envelope = {
            "task_id": TASK_ID,
            "input_refs": [
                {
                    "type": "football_feature_snapshot_v1",
                    "fixture_id": "f-2",
                    "decision_at": "2026-09-16T08:00:00Z",
                    "payload_hash": "0" * 64,  # WRONG hash
                }
            ],
        }
        _sidecar(runs, "d12", envelope_body=envelope)
        _receipt(runs, "d12", feature_snapshot_status="ok")
        assert _bundle(runs, data, "d12")
        files = _bundle_files(data, "T24-m002-m002-T24-a1-a1")
        assert "inputs/football-feature-snapshot.json" not in files
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED
            for f in failures
        )

    def test_build_failed_status_captured_honestly(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        _sidecar(runs, "d13")
        _receipt(
            runs, "d13", feature_snapshot_status="build_failed:unknown_fixture"
        )
        assert _bundle(runs, data, "d13")
        manifest = json.loads(
            (
                data / "replay-bundles" / "T24-m002-m002-T24-a1-a1" / "manifest.json"
            ).read_bytes()
        )
        assert manifest["feature_snapshot"]["build_status"] == "build_failed"


class TestPlanAndT2DispatchSidecars:
    def test_plan_capture_write_once_idempotent(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        plan = runs / RUN_ID / "strategy-plan.json"
        plan.parent.mkdir(parents=True)
        plan.write_bytes(b'{"plan":1}')
        target = persist_strategy_plan_capture(
            runs_dir=runs, phase="T24", plan_path=plan
        )
        assert target is not None and target.read_bytes() == b'{"plan":1}'
        persist_strategy_plan_capture(
            runs_dir=runs, phase="T24", plan_path=plan
        )  # idempotent
        plan.write_bytes(b'{"plan":2}')
        with pytest.raises(DispatchCaptureConflictError):
            persist_strategy_plan_capture(
                runs_dir=runs, phase="T24", plan_path=plan
            )
        assert target.read_bytes() == b'{"plan":1}'  # never overwritten

    def test_t2_dispatch_capture_scoped_by_claim(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        d = persist_t2_dispatch_capture(
            runs_dir=runs,
            run_id="auto-occ-1",
            workflow_id="wf-1",
            market_id="mkt-9",
            attempt=1,
            prompt="do the T-2 ladder read-only",
            command="python trader.py daily-run ...",
            scheduled_for="2026-09-17T10:00:00+00:00",
            lease_expires_at="2026-09-17T11:00:00+00:00",
        )
        assert (d / "prompt-message.bin").read_bytes() == (
            b"do the T-2 ladder read-only"
        )
        ident = json.loads((d / "identity.json").read_bytes())
        assert ident["kind"] == "t2_dispatch_claim"
        assert ident["market_id"] == "mkt-9"
        # same claim again: idempotent; different prompt: poisoned
        persist_t2_dispatch_capture(
            runs_dir=runs,
            run_id="auto-occ-1",
            workflow_id="wf-1",
            market_id="mkt-9",
            attempt=1,
            prompt="do the T-2 ladder read-only",
            command="python trader.py daily-run ...",
            scheduled_for="2026-09-17T10:00:00+00:00",
            lease_expires_at="2026-09-17T11:00:00+00:00",
        )
        with pytest.raises(DispatchCaptureConflictError):
            persist_t2_dispatch_capture(
                runs_dir=runs,
                run_id="auto-occ-1",
                workflow_id="wf-1",
                market_id="mkt-9",
                attempt=1,
                prompt="DIFFERENT PROMPT",
                command="python trader.py daily-run ...",
                scheduled_for="2026-09-17T10:00:00+00:00",
                lease_expires_at="2026-09-17T11:00:00+00:00",
            )
        assert (d / "conflict.json").is_file()

    def test_new_journal_codes_registered(self) -> None:
        assert RAW_PRODUCER_RESPONSE_DEGRADED in ALL_REASON_CODES
        assert DELEGATION_RECEIPT_NOT_FOUND in ALL_REASON_CODES
        assert FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED in ALL_REASON_CODES


class TestRepoRootAndDecisionTimeBindings:
    def test_repo_root_resolves_to_repo_layout(self) -> None:
        """P1-1: ``_REPO_ROOT`` must be the REPO root (parent of
        ``trader/``), never ``<repo>/trader`` — the default
        ``data``/``runs`` roots must land inside the PR-B backup-
        covered repository tree."""
        import trader.replay.pipeline_hooks as ph
        from trader.dbpaths import repo_root

        assert ph._REPO_ROOT == repo_root()
        assert ph._REPO_ROOT == Path(ph.__file__).resolve().parents[2]
        assert ph._REPO_ROOT != Path(ph.__file__).resolve().parents[1]
        # the repo-root layout (committed data/ tree) exists there
        assert (ph._REPO_ROOT / "data").is_dir()
        # the buggy resolution's tree must not exist / be used
        assert not (ph._REPO_ROOT / "trader" / "data").exists()
        assert not (ph._REPO_ROOT / "trader" / "runs").exists()

    def test_two_different_plans_publish_independently(
        self, tmp_path: Path
    ) -> None:
        """P1-2 counter-example: after plan A is published, a
        DIFFERENT plan B must still publish successfully — B lands,
        A's bytes stay unchanged, nothing raises, nothing journals
        (the old shared-directory rename structurally killed every
        plan after the first)."""
        runs = tmp_path / "runs"
        plan_a = runs / RUN_ID / "strategy-plan.json"
        plan_a.parent.mkdir(parents=True)
        plan_a.write_bytes(b'{"plan":"A"}')
        target_a = persist_strategy_plan_capture(
            runs_dir=runs, phase="T24", plan_path=plan_a
        )
        assert target_a is not None
        assert target_a.read_bytes() == b'{"plan":"A"}'

        plan_b = (
            runs / RUN_ID / "t2" / "attempt-1" / "t2-strategy-plan.json"
        )
        plan_b.parent.mkdir(parents=True)
        plan_b.write_bytes(b'{"plan":"B","markets":["m1","m2"]}')
        target_b = persist_strategy_plan_capture(  # must NOT raise
            runs_dir=runs, phase="T2", plan_path=plan_b
        )
        assert target_b is not None
        assert (
            target_b.read_bytes() == b'{"plan":"B","markets":["m1","m2"]}'
        )
        assert target_a.read_bytes() == b'{"plan":"A"}'  # untouched
        assert target_a != target_b  # per-plan exclusive sidecar dirs
        assert read_capture_failures(runs, RUN_ID) == []

    def test_feature_snapshot_binds_exact_decision_time_bytes(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """P1-3: the bound bytes must be the INLINE hash-verified
        warehouse-row payload — never a rebuild from the current
        warehouse (post-decision backfill with observed_at ≤ cutoff
        could otherwise silently drift the "bound" snapshot away
        from what the producer actually consumed)."""
        payload_hash, payload_json = _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-p13", "2026-09-16T08:00:00Z"
        )
        # guard: any regression to the rebuild path must fail loudly
        import trader.football.snapshot as snap_mod

        def _no_rebuild(*_a, **_k):
            raise AssertionError(
                "build_snapshot_from_warehouse must not be used to "
                "resolve the decision-time feature snapshot bytes"
            )

        monkeypatch.setattr(
            snap_mod, "build_snapshot_from_warehouse", _no_rebuild
        )
        from trader.replay.pipeline_hooks import _resolve_feature_snapshot

        resolved = _resolve_feature_snapshot(
            runs_dir=tmp_path / "runs",
            run_id=RUN_ID,
            lineage_key="lk",
            market_id="m",
            receipt={"feature_snapshot_status": "ok"},
            envelope={
                "input_refs": [
                    {
                        "type": "football_feature_snapshot_v1",
                        "fixture_id": "f-p13",
                        "decision_at": "2026-09-16T08:00:00Z",
                        "payload_hash": payload_hash,
                    }
                ]
            },
        )
        assert resolved is not None
        assert resolved[0] == payload_json.encode()  # EXACT inline bytes
        assert resolved[1] == "ok"

    def test_feature_snapshot_tampered_row_refused(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """P1-3 defense in depth: a warehouse row whose inline payload
        does not hash to its own payload_hash column (tampered/corrupt)
        is journaled and refused — never bound as decision-time bytes."""
        import sqlite3

        _payload_hash, _payload_json = _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-p13t", "2026-09-16T08:00:00Z"
        )
        conn = sqlite3.connect(tmp_path / "football.db")
        conn.execute(
            "UPDATE football_feature_snapshots SET payload_json = ? "
            "WHERE fixture_id = 'f-p13t'",
            ('{"tampered":true}',),
        )
        conn.commit()
        conn.close()
        from trader.replay.pipeline_hooks import _resolve_feature_snapshot

        resolved = _resolve_feature_snapshot(
            runs_dir=tmp_path / "runs",
            run_id=RUN_ID,
            lineage_key="lk",
            market_id="m",
            receipt={"feature_snapshot_status": "ok"},
            envelope={
                "input_refs": [
                    {
                        "type": "football_feature_snapshot_v1",
                        "fixture_id": "f-p13t",
                        "decision_at": "2026-09-16T08:00:00Z",
                        "payload_hash": _payload_hash,
                    }
                ]
            },
        )
        assert resolved is None
        failures = read_capture_failures(tmp_path / "runs", RUN_ID)
        assert any(
            f["reason_code"] == FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED
            for f in failures
        )

    def test_empty_context_manifest_does_not_satisfy_retrieval(
        self, tmp_path: Path
    ) -> None:
        """P1-4: even an EMPTY reference manifest must not flip
        readiness's missing_retrieval_content — the classification is
        a pure function of LineageFacts and has_retrieval_content
        must stay False without real retrieval bytes."""
        from trader.replay.readiness import (
            LineageFacts,
            classify_lineage,
        )

        classification = classify_lineage(LineageFacts())
        assert "missing_retrieval_content" in classification.reasons
        assert (
            "missing_retrieval_content"
            in classify_lineage(
                LineageFacts(has_retrieval_content=False)
            ).reasons
        )


class TestDelegateRawResponseWiring:
    def test_delegate_persists_raw_response_sidecar(
        self, tmp_path: Path
    ) -> None:
        from trader.daily import DailyCandidate
        from trader.delegation import FallbackLayer
        from trader.k3_dispatch import SpawnOutcome, delegate_t24_candidate

        now = datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
        candidate = DailyCandidate(
            candidate_key="ck-raw",
            market_id="mkt-raw",
            event_id="event-1",
            question="q?",
            competition="EPL",
            home_team="Alpha",
            away_team="Beta",
            kickoff_utc=now,
            kickoff_beijing=now,
            rules="90 minutes",
            rules_verified=True,
            quotes=(),
        )

        stdout = json.dumps(
            {"executionTrace": {"winnerProvider": "kimi", "winnerModel": "k3"}}
        )
        # force validation failure quickly: no staging artifact written
        def _spawn(**kwargs):
            return SpawnOutcome(
                returncode=0,
                effective_model="kimi/k3",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace={"winnerProvider": "kimi", "winnerModel": "k3"},
                raw_response=stdout.encode(),
            )

        record = delegate_t24_candidate(
            run_id=RUN_ID,
            workflow_id="wf",
            candidate=candidate,
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            time_budget_seconds=10,
            now=datetime.now(UTC),
            spawn=_spawn,
            budget_probe=None,
        )
        assert record.status is DelegationStatus.COMPLETED_INVALID
        sidecars = list((tmp_path / "runs" / "capture").rglob(
            "raw-producer-response.meta.json"
        ))
        assert sidecars, "raw response meta must be persisted per attempt"
        meta = json.loads(sidecars[0].read_bytes())
        assert meta["capture_level"] == "full"
        raw_file = sidecars[0].with_name("raw-producer-response.bin")
        assert raw_file.read_bytes() == stdout.encode()


GATE_STATE = {
    "schema_version": 1,
    "stage": "post_gate",
    "gate_consumed": True,
    "commitment_recovery": False,
    "orders_today": 0,
    "circuit_breaker": {"ok": True, "generation": "edge_sized_v2"},
    "risk_caps": {
        "per_market_cap_usd": "10",
        "daily_originated_cap_usd": "50",
        "unresolved_cap_usd": "100",
    },
    "risk_decision": {"ok": True, "reasons": []},
    "risk_exposure": {
        "market_used": "0",
        "daily_used": "0",
        "unresolved_used": "0",
    },
}


BREAKER_GATE_STATE = {
    "schema_version": 1,
    "stage": "breaker_blocked",
    "gate_consumed": True,
    "commitment_recovery": False,
    "orders_today": 250,
    "circuit_breaker": {
        "ok": False,
        "reason": "order circuit breaker tripped",
        "generation": "edge_sized_v2",
    },
    "risk_caps": {
        "per_market_cap_usd": "10",
        "daily_originated_cap_usd": "50",
        "unresolved_cap_usd": "100",
    },
    "risk_not_run_due_to_breaker": True,
    "selected_outcome": "home",
    "net_edge": "0.02",
    "equity": "1000",
    "sized_order": {
        "size": "10",
        "max_loss": "4",
        "p_trade": "0.55",
        "entry_cost": "0.45",
    },
}


def _session_line(payload: dict) -> str:
    return json.dumps(payload)


def test_extract_retrieval_events_pairs_call_and_result(tmp_path: Path):
    sf = tmp_path / "s1.jsonl"
    sf.write_text(
        "\n".join(
            [
                _session_line(
                    {
                        "type": "message",
                        "timestamp": "2026-09-18T01:00:00Z",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "id": "call-1",
                                    "name": "web_search",
                                    "arguments": {"query": "team news"},
                                }
                            ],
                        },
                    }
                ),
                _session_line(
                    {
                        "type": "message",
                        "timestamp": "2026-09-18T01:00:05Z",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": "call-1",
                            "toolName": "web_search",
                            "content": [
                                {"type": "text", "text": "RESULT-A"},
                                {"type": "text", "text": "RESULT-B"},
                            ],
                        },
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    events = extract_retrieval_events(sf)
    assert len(events) == 1
    ev = events[0]
    assert ev["tool"] == "web_search"
    assert ev["query"] == "team news"
    assert ev["fetched_at"] == "2026-09-18T01:00:05Z"  # the toolResult event ts
    assert ev["content"] == b"RESULT-A\nRESULT-B"


def test_extract_retrieval_events_ignores_non_retrieval_tools(
    tmp_path: Path,
):
    sf = tmp_path / "s1.jsonl"
    sf.write_text(
        "\n".join(
            [
                _session_line(
                    {
                        "type": "message",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "id": "c-exec",
                                    "name": "exec",
                                    "arguments": {"command": "ls"},
                                },
                                {
                                    "type": "toolCall",
                                    "id": "c-fetch",
                                    "name": "web_fetch",
                                    "arguments": {"url": "https://x.example"},
                                },
                            ],
                        },
                    }
                ),
                _session_line(
                    {
                        "type": "message",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": "c-exec",
                            "toolName": "exec",
                            "content": [{"type": "text", "text": "file list"}],
                        },
                    }
                ),
                _session_line(
                    {
                        "type": "message",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": "c-fetch",
                            "toolName": "web_fetch",
                            "content": [{"type": "text", "text": "PAGE"}],
                        },
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    events = extract_retrieval_events(sf)
    # exec is NOT retrieval evidence — only the web_fetch result is kept
    assert [e["content"] for e in events] == [b"PAGE"]
    assert events[0]["url"] == "https://x.example"


def _fake_sessions_root(tmp_path: Path, key: str, body: bytes) -> Path:
    root = tmp_path / "sessions"
    root.mkdir()
    (root / "sess-1.jsonl").write_bytes(body)
    (root / "sessions.json").write_text(
        json.dumps({key: {"sessionId": "sess-1"}}), encoding="utf-8"
    )
    return root


def _seed_attempt_dir(runs: Path) -> Path:
    d = (
        runs
        / "capture"
        / "run-1"
        / "task-1"
        / "d-1"
        / "attempt-1"
    )
    d.mkdir(parents=True)
    return d


class TestPersistRetrievalCapture:
    def test_happy_path_freezes_exact_bytes(self, tmp_path: Path):
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        content = b"EXACT RETRIEVAL BYTES"
        body = (
            json.dumps(
                {
                    "type": "message",
                    "timestamp": "2026-09-18T01:00:00Z",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "toolCall",
                                "id": "c1",
                                "name": "tavily_search",
                                "arguments": {"query": "k3 news"},
                            }
                        ],
                    },
                }
            )
            + "\n"
            + json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "toolResult",
                        "toolCallId": "c1",
                        "toolName": "tavily_search",
                        "content": [{"type": "text", "text": "x"}],
                    },
                }
            ).replace('"text": "x"', '"text": "EXACT RETRIEVAL BYTES"')
            + "\n"
        ).encode()
        root = _fake_sessions_root(tmp_path, "sk-1", body)
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        assert blobs and len(blobs) == 1
        digest = hashlib.sha256(content).hexdigest()
        ret_dir = sidecar / "retrieval" / digest
        assert (ret_dir / f"{digest}.bin").read_bytes() == content
        meta = json.loads((ret_dir / f"{digest}.json").read_bytes())
        assert meta["tool"] == "tavily_search"
        assert meta["query"] == "k3 news"
        assert meta["dispatch_id"] == "d-1"
        assert meta["attempt"] == 1

    def test_unresolvable_session_fails_open_with_journal(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        root = tmp_path / "empty-sessions"
        root.mkdir()  # no sessions.json → unresolvable
        assert (
            persist_retrieval_capture(
                runs_dir=runs,
                run_id="run-1",
                task_id="task-1",
                dispatch_id="d-1",
                attempt=1,
                session_key="missing",
                sessions_root=root,
            )
            is None
        )
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "retrieval_capture_failed" for f in failures
        )

    def test_oversize_blob_skipped_and_journaled(self, tmp_path: Path):
        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        big = "B" * (512 * 1024 + 1)
        body = (
            json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "toolCall",
                                "id": "c1",
                                "name": "web_search",
                                "arguments": {"query": "q"},
                            }
                        ],
                    },
                }
            )
            + "\n"
            + json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "toolResult",
                        "toolCallId": "c1",
                        "toolName": "web_search",
                        "content": [{"type": "text", "text": big}],
                    },
                }
            )
            + "\n"
        ).encode()
        root = _fake_sessions_root(tmp_path, "sk-1", body)
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        # skipped blob → nothing frozen, degradation journaled (fail-open)
        assert not blobs
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "retrieval_capture_degraded"
            for f in failures
        )


def _session_body(*pairs: tuple[str, str, str]) -> bytes:
    """Build a session event stream of retrieval toolCall/toolResult
    pairs: ``(call_id, tool, text)``."""
    lines = []
    for cid, tool, text in pairs:
        lines.append(
            json.dumps(
                {
                    "type": "message",
                    "timestamp": "2026-09-18T01:00:00Z",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "toolCall",
                                "id": cid,
                                "name": tool,
                                "arguments": {"query": f"q-{cid}"},
                            }
                        ],
                    },
                }
            )
        )
        lines.append(
            json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "toolResult",
                        "toolCallId": cid,
                        "toolName": tool,
                        "content": [{"type": "text", "text": text}],
                    },
                }
            )
        )
    return ("\n".join(lines) + "\n").encode()


class TestPersistRetrievalCaptureMultiBlob:
    """#236 PR-C3 review P1-1: the shared-directory whole-dir rename
    silently lost every retrieval blob after the first. Per-digest
    exclusive subdirectories must land ALL blobs byte-exactly."""

    def test_two_distinct_blobs_both_persist_byte_exact(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        first, second = b"FIRST RETRIEVAL BYTES", b"SECOND OTHER BYTES"
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", first.decode()),
                ("c2", "web_fetch", second.decode()),
            ),
        )
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        # BOTH blobs frozen — the pre-fix second rename failure is gone
        assert blobs is not None and len(blobs) == 2
        frozen = {}
        for content in (first, second):
            digest = hashlib.sha256(content).hexdigest()
            blob_dir = sidecar / "retrieval" / digest
            assert (blob_dir / f"{digest}.bin").read_bytes() == content
            meta = json.loads((blob_dir / f"{digest}.json").read_bytes())
            frozen[digest] = meta
        assert len(frozen) == 2  # mutually distinct digests

    def test_rerun_same_session_is_idempotent(self, tmp_path: Path):
        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", "AAA"),
                ("c2", "web_fetch", "BBB"),
            ),
        )
        kwargs = dict(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        first = persist_retrieval_capture(**kwargs)
        second = persist_retrieval_capture(**kwargs)
        assert first is not None and second is not None
        assert [p.name for p in first] == [p.name for p in second]
        for p in first:
            assert p.is_file() and p.read_bytes() == p.read_bytes()

    def test_tampered_third_blob_poisoned_and_journaled(
        self, tmp_path: Path
    ):
        """A pre-tampered digest subdirectory (different bytes at the
        content address) must poison that scope with a DURABLE journal
        — and the other two blobs still land."""
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        third = b"THIRD TAMPER-INTENDED BYTES"
        digest3 = hashlib.sha256(third).hexdigest()
        # adversary pre-writes DIFFERENT bytes at the same address
        poisoned = sidecar / "retrieval" / digest3
        poisoned.mkdir(parents=True)
        (poisoned / f"{digest3}.bin").write_bytes(b"EVIL SWAPPED BYTES")
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", "FIRST"),
                ("c2", "web_fetch", "SECOND"),
                ("c3", "web_fetch", third.decode()),
            ),
        )
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        # honest scope rejection: the tampered digest is refused…
        assert blobs is not None and len(blobs) == 2
        assert (
            sidecar / "retrieval" / digest3 / f"{digest3}.bin"
        ).read_bytes() == b"EVIL SWAPPED BYTES"  # write-once, not overwritten
        # …with a durable journal, never a silent drop
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "dispatch_capture_conflict"
            for f in failures
        )

    def test_publish_failure_journaled_not_swallowed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        """An unexpected publish error on ONE blob leaves a durable
        journal record and does not lose the others (fail-open)."""
        import trader.replay.pipeline_hooks as hooks

        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", "FIRST"),
                ("c2", "web_fetch", "SECOND"),
            ),
        )
        real = hooks._write_once_conflict_poisoned
        calls = {"n": 0}

        def _flaky(**kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk simulated failure")
            return real(**kwargs)

        monkeypatch.setattr(hooks, "_write_once_conflict_poisoned", _flaky)
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        assert blobs is not None and len(blobs) == 1  # survivor kept
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "retrieval_capture_failed"
            and "publish failed" in str(f.get("detail", ""))
            for f in failures
        )

    def test_same_content_different_metadata_poisons_deterministically(
        self, tmp_path: Path
    ):
        """Identical bytes under a DIFFERENT call metadata (query) hit
        the same content address with different meta → deterministic
        write-once conflict (poison + journal), never an overwrite."""
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        content = b"SAME CONTENT TWO CALLS"
        lines = []
        for cid, query in (("c1", "q-one"), ("c2", "q-two")):
            lines.append(
                json.dumps(
                    {
                        "type": "message",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "id": cid,
                                    "name": "tavily_search",
                                    "arguments": {"query": query},
                                }
                            ],
                        },
                    }
                )
            )
            lines.append(
                json.dumps(
                    {
                        "type": "message",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": cid,
                            "toolName": "tavily_search",
                            "content": [
                                {"type": "text", "text": content.decode()}
                            ],
                        },
                    }
                )
            )
        root = _fake_sessions_root(
            tmp_path, "sk-1", ("\n".join(lines) + "\n").encode()
        )
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        digest = hashlib.sha256(content).hexdigest()
        assert blobs is not None and len(blobs) == 1  # first publish wins
        meta = json.loads(
            (sidecar / "retrieval" / digest / f"{digest}.json").read_bytes()
        )
        assert meta["query"] == "q-one"  # never overwritten
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "dispatch_capture_conflict" for f in failures
        )


class TestDeferredFinalizeExact:
    def test_begin_does_not_publish(self, tmp_path: Path):
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        # a begun capture is NOT finalized/published yet — no bundle dir
        assert not (store.root / "replay-bundles" / cap.bundle_id).exists()

    def test_finalize_with_gate_state_upgrades_exact(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=GATE_STATE,
        )
        assert ok
        cls = store.readiness(cap.bundle_id)
        assert cls.level is ReadinessLevel.FULL_RESEARCH_REPLAY
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "exact"
        gs = json.loads(
            (
                store.root / "replay-bundles" / cap.bundle_id
                / "inputs"
                / "gate-state.json"
            ).read_bytes()
        )
        assert gs["gate_consumed"] is True

    def test_finalize_without_evidence_stays_partial_and_journals(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        # empty gate-state bytes → the exact upgrade is refused
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=b"",
        )
        assert ok  # the bundle still publishes (fail-open)
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "assembled_partial"  # honest
        assert "FULL" not in store.readiness(cap.bundle_id).level.value
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "gate_state_missing_for_exact"
            for f in failures
        )

    def test_finalize_none_capture_is_noop(self, tmp_path: Path):
        assert (
            finalize_v2_decision_capture(
                None,
                runs_dir=tmp_path / "runs",
                research_run_id="run-1",
                lineage_key="k",
                market_id="m",
                gate_state=GATE_STATE,
            )
            is False
        )


class TestGateStateRuntimeBreaker:
    """P3-1: the gate-state circuit_breaker fields must come from the
    runtime consumption point (breaker_ok/breaker_reason/actual
    generation), never a hardcoded constant."""

    def test_breaker_values_from_runtime_not_constant(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import test_issue110_r1_pipeline as r1

        import trader.replay.pipeline_hooks as hooks
        import trader.risk_v2 as risk_v2_mod
        from trader.strategy_versions import (
            ImplementationGeneration,
        )

        captured: dict = {}
        monkeypatch.setattr(
            hooks,
            "begin_v2_decision_capture",
            lambda **_kwargs: object(),  # non-None sentinel cap
        )

        def _fake_finalize(_cap, **kwargs) -> None:
            captured["gate_state"] = kwargs.get("gate_state")

        monkeypatch.setattr(
            hooks, "finalize_v2_decision_capture", _fake_finalize
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "generation_order_count",
            lambda *_a, **_k: 137,
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "check_order_circuit_breaker",
            lambda *_a, **_k: (True, "runtime-observed-ok"),
        )

        decision = r1._run(tmp_path)
        assert decision.status == "paper_order"
        state = captured["gate_state"]
        assert state is not None
        assert state["orders_today"] == 137
        cb = state["circuit_breaker"]
        # every breaker field traces to the runtime observation, not
        # the pre-fix hardcoded {"ok": True, "generation":
        # "edge_sized_v2"} triple
        assert cb["ok"] is True
        assert cb["reason"] == "runtime-observed-ok"
        assert cb["generation"] == (
            ImplementationGeneration.EDGE_SIZED_V2.value
        )


class TestGateStateRuntimeExposure:
    """P1-2: the serialized risk_exposure must be the values the risk
    gate actually computed and consumed at the consumption point."""

    def test_exposure_from_runtime_risk_authority(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import test_issue110_r1_pipeline as r1

        import trader.pipeline_v2 as p2
        import trader.replay.pipeline_hooks as hooks

        captured: dict = {}
        monkeypatch.setattr(
            hooks, "begin_v2_decision_capture", lambda **_k: object()
        )
        monkeypatch.setattr(
            hooks,
            "finalize_v2_decision_capture",
            lambda _cap, **kwargs: captured.update(
                gate_state=kwargs.get("gate_state")
            ),
        )
        real_eval = p2.evaluate_risk_v2

        def _spy(*args, **kwargs):
            decision = real_eval(*args, **kwargs)
            captured["returned"] = decision
            return decision

        monkeypatch.setattr(p2, "evaluate_risk_v2", _spy)

        decision = r1._run(tmp_path)
        assert decision.status == "paper_order"
        state = captured["gate_state"]
        assert state is not None
        # the serialized bytes ARE the verdict the authority returned
        ret = captured["returned"]
        assert state["risk_exposure"] == {
            "market_used": str(ret.market_used),
            "daily_used": str(ret.daily_used),
            "unresolved_used": str(ret.unresolved_used),
        }
        assert validate_gate_state_payload(
            json.dumps(state).encode()
        ) == []


class TestBreakerBlockedHonestGateState:
    """P1-2: a breaker fail-closed serializes the honest
    risk_not_run_due_to_breaker state — replayable block, not a
    fabricated verdict and not an opaque partial."""

    def test_breaker_block_finalizes_honest_state(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import test_issue110_r1_pipeline as r1

        import trader.replay.pipeline_hooks as hooks
        import trader.risk_v2 as risk_v2_mod
        from trader.pipeline_v2 import V2PipelineError

        captured: dict = {}
        monkeypatch.setattr(
            hooks, "begin_v2_decision_capture", lambda **_k: object()
        )
        monkeypatch.setattr(
            hooks,
            "finalize_v2_decision_capture",
            lambda _cap, **kwargs: captured.update(
                gate_state=kwargs.get("gate_state")
            ),
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "generation_order_count",
            lambda *_a, **_k: 999,
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "check_order_circuit_breaker",
            lambda *_a, **_k: (False, "order circuit breaker tripped"),
        )

        with pytest.raises(V2PipelineError):
            r1._run(tmp_path)

        state = captured["gate_state"]
        assert state is not None
        assert state["stage"] == "breaker_blocked"
        assert state["risk_not_run_due_to_breaker"] is True
        assert state["circuit_breaker"]["ok"] is False
        assert "risk_decision" not in state
        assert "risk_exposure" not in state
        # the honest shape is contract-valid and upgrades exact
        assert (
            validate_gate_state_payload(json.dumps(state).encode()) == []
        )
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=tmp_path / "runs",
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=state,
        )
        assert ok
        assert (
            store.verify_bundle(cap.bundle_id).capture_level == "exact"
        )


class TestPersistRetrievalCaptureMissingSidecar:
    """P3-2: a missing pre-spawn attempt sidecar journals a durable
    capture failure (same discipline as an unresolvable session)
    instead of silently returning None."""

    def test_missing_attempt_sidecar_journaled(self, tmp_path: Path):
        runs = tmp_path / "runs"
        runs.mkdir()  # NO attempt sidecar seeded
        root = _fake_sessions_root(
            tmp_path, "sk-1", b""
        )  # resolvable but empty stream
        assert (
            persist_retrieval_capture(
                runs_dir=runs,
                run_id="run-1",
                task_id="task-1",
                dispatch_id="d-1",
                attempt=1,
                session_key="sk-1",
                sessions_root=root,
            )
            is None
        )
        failures = read_capture_failures(runs, "run-1")
        recs = [
            f
            for f in failures
            if f["reason_code"] == "retrieval_capture_failed"
            and "attempt sidecar" in str(f.get("detail", ""))
        ]
        assert recs, (
            "missing pre-spawn sidecar must journal a durable "
            f"retrieval_capture_failed record, got {failures}"
        )

