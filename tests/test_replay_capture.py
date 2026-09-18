"""Issue #236 PR-C: hermetic tests for decision-time capture.

All tests run against throwaway ``tmp_path`` bundle stores — no
production DB, no network, no live pipeline code.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trader.replay.capture import (
    DecisionTimeCapture,
    SettlementLabelError,
    append_settlement_label,
    derive_bundle_id,
    verify_settlement_labels,
)
from trader.replay.contract import (
    BundleStore,
    sha256_bytes,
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
