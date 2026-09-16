"""Issue #236 PR-C: hermetic tests for decision-time capture.

All tests run against throwaway ``tmp_path`` bundle stores — no
production DB, no network, no live pipeline code.
"""

from __future__ import annotations

import json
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
            task_id="task-1",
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
