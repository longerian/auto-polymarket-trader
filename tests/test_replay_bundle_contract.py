# Hermetic + adversarial tests for the ReplayBundleV1 contract
# (issue #236 PR-A §二, PR #237 review P1-1/P1-2 + third-round
# re-review P1-A/P1-B/P1-C/P1-D).

import json
import shutil
import threading
from pathlib import Path

import pytest

from trader.football.snapshot import (
    FootballFeatureSnapshotV1,
    finalize_snapshot,
)
from trader.football.snapshot import (
    canonical_json as football_canonical_json,
)
from test_replay_capture import (  # noqa: E402
    BREAKER_GATE_STATE,
    GATE_STATE,
    _full_capture,
    _store,
)
from trader.replay.contract import (
    BundleConflictError,
    BundlePathError,
    BundleStore,
    BundleVerificationError,
    ReplayBundleManifestV1,
    canonical_json,
    json_schema,
    sha256_bytes,
    validate_gate_state_payload,
)
from trader.replay.pipeline_hooks import (
    finalize_v2_decision_capture,
    read_capture_failures,
)

SCHEMA_PATH = (
    Path(__file__).resolve().parents[1]
    / "schemas"
    / "replay-bundle-v1"
    / "manifest.schema.json"
)

OUTCOMES = ("home", "draw", "away")

_FEATURE_SNAPSHOT = finalize_snapshot(
    FootballFeatureSnapshotV1.model_validate(
        {
            "schema_version": 1,
            "fixture_id": "fx-4158960",
            "competition": "PL",
            "kickoff_at": "2026-09-16T19:00:00Z",
            "as_of": "2026-09-15T00:00:00Z",
            "decision_cutoff_at": "2026-09-15T00:00:00Z",
            "home": {"team_id": "home-team"},
            "away": {"team_id": "away-team"},
        }
    )
)

FEATURE_SNAPSHOT_BYTES = football_canonical_json(
    _FEATURE_SNAPSHOT.model_dump(mode="json")
).encode()

#: #236 PR-C3: the post-gate exact builder's gate-consumed state
#: (models what ``run_v2_decision`` serializes at the gate exit).
GATE_STATE_PAYLOAD = {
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

FORECAST_PAYLOAD = {
    "market_id": "4158960",
    "snapshot_id": 101407,
    "decision_at": "2026-09-15T00:08:09.158306+00:00",
    "lineage_key": "mkt-4158960-T24-0001",
    "p_raw": {"home": "0.42", "draw": "0.31", "away": "0.27"},
    "p_calibrated": {"home": "0.41", "draw": "0.32", "away": "0.27"},
    "q_mid": {"home": "0.42", "draw": "0.315", "away": "0.265"},
    "best_bid": {"home": "0.40", "draw": "0.30", "away": "0.25"},
    "best_ask": {"home": "0.44", "draw": "0.33", "away": "0.28"},
    "spread": {"home": "0.04", "draw": "0.03", "away": "0.03"},
    "fees": "0.0",
}

MARKET_SNAPSHOT_PAYLOAD = {
    "market_id": "4158960",
    "snapshot_id": 101407,
    "quotes": [
        {"outcome": o, "best_bid": FORECAST_PAYLOAD["best_bid"][o],
         "best_ask": FORECAST_PAYLOAD["best_ask"][o]}
        for o in OUTCOMES
    ],
}


def _cf_payload(forecast=None):
    forecast = forecast or FORECAST_PAYLOAD
    return {
        "market_id": forecast["market_id"],
        "snapshot_id": forecast["snapshot_id"],
        "decision_at": forecast["decision_at"],
        "lineage_key": forecast["lineage_key"],
        "rows": [
            {
                "outcome": o,
                "q_mid": forecast["q_mid"][o],
                "best_bid": forecast["best_bid"][o],
                "best_ask": forecast["best_ask"][o],
                "entry_cost": forecast["best_ask"][o],
                "spread": forecast["spread"][o],
                "fees": "0.0",
                "p_raw": forecast["p_raw"][o],
                "p_trade": forecast["p_calibrated"][o],
                "forecast_edge": "0.02",
                "net_edge": "0.01",
                "size": "10",
                "stake": "4",
            }
            for o in OUTCOMES
        ],
    }


def _file(path):
    return {"path": path, "bytes": 0, "sha256": None}


def _manifest(bundle_id="mkt-4158960-T24-0001", **overrides):
    base = dict(
        bundle_id=bundle_id,
        lineage_key="mkt-4158960-T24-0001",
        market_id="4158960",
        workflow_id="wf-20260915T000150Z-abc",
        run_id="20260915T000150Z",
        candidate_key="m013",
        phase="T24",
        decision_at="2026-09-15T00:08:09.158306+00:00",
        decision_cutoff="2026-09-15T12:00:00+00:00",
        research_regime="regime-b",
        repo_sha="f" * 40,
        # #249 R2 P1-1: capture_level is REQUIRED (no silent exact
        # default) — the contract-test fixture models the post-gate
        # builder's exact capture.
        capture_level="exact",
        model_provenance={
            "requested_model": "kimi/k3",
            "effective_model": "zai/glm-5.2",
            "fallback_used": True,
            "fallback_reason": "provider_error",
            "attempt": 1,
            "dispatch_id": "e212443a7adf45d58d6c79fd5f81d438",
            "session_id": "0f0e0d0c-0000-4000-8000-000000000000",
            "sampling": {"temperature": 0.0, "top_p": "provider_default"},
            "prompt_sha256": None,   # filled by _materialize
            "envelope_sha256": None,  # filled by _materialize
        },
        market_snapshot={
            "snapshot_id": 101407,
            "payload_path": "inputs/market-snapshot.json",
            "sha256": None,  # filled by helper
        },
        forecast={"payload_path": "outputs/forecast.json", "sha256": None},
        counterfactuals={
            "payload_path": "outputs/counterfactuals.json",
            "sha256": None,
        },
        feature_snapshot={
            "payload_path": "inputs/football-feature-snapshot.json",
            "sha256": None,
            "build_status": "ok",
        },
        producer_envelope=_file("inputs/producer-envelope.bin"),
        prompt_template=_file("inputs/prompt-template.bin"),
        research_schema=_file("inputs/research-schema.json"),
        decision_config=_file("inputs/decision-config.json"),
        strategy_definition=_file("inputs/strategy-definition.json"),
        calibration={
            "version": "identity-v0",
            "payload_path": "inputs/calibration.json",
            "sha256": None,
        },
        sizing=_file("inputs/sizing.json"),
        account_risk_snapshot=_file("inputs/account-risk-snapshot.json"),
        validated_research=_file("outputs/validated-research.json"),
        retrieval_refs=[
            {"path": "inputs/context/evidence-1.bin", "bytes": 0, "sha256": None},
        ],
        files=[
            _file("inputs/market-snapshot.json"),
            _file("inputs/football-feature-snapshot.json"),
            _file("inputs/producer-envelope.bin"),
            _file("inputs/prompt-template.bin"),
            _file("inputs/research-schema.json"),
            _file("inputs/decision-config.json"),
            _file("inputs/strategy-definition.json"),
            {"path": "inputs/calibration.json", "bytes": 0, "sha256": None},
            {"path": "inputs/sizing.json", "bytes": 0, "sha256": None},
            {"path": "inputs/account-risk-snapshot.json", "bytes": 0, "sha256": None},
            {"path": "outputs/validated-research.json", "bytes": 0, "sha256": None},
            {"path": "inputs/context/evidence-1.bin", "bytes": 0, "sha256": None},
            _file("inputs/gate-state.json"),
            _file("outputs/forecast.json"),
            _file("outputs/counterfactuals.json"),
        ],
        created_at="2026-09-15T00:09:00+00:00",
        finalized_at="2026-09-15T00:09:05+00:00",
    )
    base.update(overrides)
    return base


def _materialize(data: dict, files: dict[str, bytes]):
    """Fill hashes/byte counts from real bytes, like a builder would."""
    data = json.loads(json.dumps(data))
    mp = data["model_provenance"]
    if mp.get("prompt_sha256") is None:
        mp["prompt_sha256"] = sha256_bytes(
            files[data["prompt_template"]["path"]]
        )
    if mp.get("envelope_sha256") is None:
        mp["envelope_sha256"] = sha256_bytes(
            files[data["producer_envelope"]["path"]]
        )
    for entry in data["files"]:
        blob = files[entry["path"]]
        entry["bytes"] = len(blob)
        entry["sha256"] = sha256_bytes(blob)
    for ref in ("market_snapshot", "feature_snapshot", "forecast",
                "counterfactuals"):
        if data.get(ref) and data[ref].get("sha256") is None:
            data[ref]["sha256"] = sha256_bytes(files[data[ref]["payload_path"]])
    if data["calibration"].get("sha256") is None:
        data["calibration"]["sha256"] = sha256_bytes(
            files[data["calibration"]["payload_path"]]
        )
    for key in (
        "producer_envelope",
        "prompt_template",
        "research_schema",
        "decision_config",
        "strategy_definition",
        "sizing",
        "account_risk_snapshot",
        "validated_research",
    ):
        if data[key].get("sha256") is None:
            blob = files[data[key]["path"]]
            data[key]["sha256"] = sha256_bytes(blob)
            data[key]["bytes"] = len(blob)
    for ref in data["retrieval_refs"]:
        if ref.get("sha256") is None:
            blob = files[ref["path"]]
            ref["sha256"] = sha256_bytes(blob)
            ref["bytes"] = len(blob)
    return ReplayBundleManifestV1.model_validate(data)


def _forecast_bytes(forecast=None):
    return json.dumps(forecast or FORECAST_PAYLOAD).encode()


def _cf_bytes(forecast=None):
    return json.dumps(_cf_payload(forecast)).encode()


@pytest.fixture()
def bundle_files():
    return {
        "inputs/market-snapshot.json": json.dumps(MARKET_SNAPSHOT_PAYLOAD).encode(),
        "inputs/football-feature-snapshot.json": FEATURE_SNAPSHOT_BYTES,
        "inputs/producer-envelope.bin": b"ENVELOPE BYTES",
        "inputs/prompt-template.bin": b"PROMPT TEMPLATE",
        "inputs/research-schema.json": b'{"type": "object"}',
        "inputs/decision-config.json": b'{"min_edge": "0.04"}',
        "inputs/strategy-definition.json": b'{"lambda": "0.25"}',
        "inputs/calibration.json": b'{"version": "identity-v0"}',
        "inputs/sizing.json": b'{"kelly_discount": "0.5"}',
        "inputs/account-risk-snapshot.json": b'{"bankroll": "1000"}',
        "outputs/validated-research.json": b'{"forecast_probabilities": {}}',
        "inputs/context/evidence-1.bin": b"FROZEN WEB EVIDENCE",
        # #236 PR-C3: exact manifests must bind the gate-consumed
        # state evidence (fixture models the post-gate builder).
        "inputs/gate-state.json": json.dumps(GATE_STATE_PAYLOAD).encode(),
        "outputs/forecast.json": _forecast_bytes(),
        "outputs/counterfactuals.json": _cf_bytes(),
    }


# ---------------------------------------------------------------------------
# Schema-level validation
# ---------------------------------------------------------------------------


def test_valid_manifest_round_trips(bundle_files):
    manifest = _materialize(_manifest(), bundle_files)
    dumped = manifest.model_dump(mode="json")
    assert ReplayBundleManifestV1.model_validate(dumped) == manifest


def test_committed_json_schema_file_matches_model():
    committed = json.loads(SCHEMA_PATH.read_text())
    assert committed == json_schema()


def test_manifest_forbids_unknown_fields(bundle_files):
    data = _manifest()
    data["totally_new_field"] = "silently dropped?"
    with pytest.raises(Exception, match="extra_forbidden|Extra inputs"):
        _materialize(data, bundle_files)


def test_nested_models_forbid_unknown_fields(bundle_files):
    data = _manifest()
    data["model_provenance"]["sneaky"] = 1
    with pytest.raises(Exception):
        _materialize(data, bundle_files)


def test_required_replay_inputs_cannot_be_optional(bundle_files):
    data = _manifest()
    data.pop("account_risk_snapshot")
    data["files"] = [
        f for f in data["files"]
        if f["path"] != "inputs/account-risk-snapshot.json"
    ]
    with pytest.raises(Exception, match="account_risk_snapshot"):
        _materialize(data, {k: v for k, v in bundle_files.items()
                            if k != "inputs/account-risk-snapshot.json"})


def test_non_utc_timestamps_rejected(bundle_files):
    data = _manifest(decision_cutoff="2026-09-15T12:00:00+08:00")
    with pytest.raises(Exception, match="canonical UTC"):
        _materialize(data, bundle_files)
    data = _manifest(created_at="2026-09-15 00:09:00")
    with pytest.raises(Exception, match="canonical UTC"):
        _materialize(data, bundle_files)


def test_decision_cutoff_required(bundle_files):
    data = _manifest()
    data.pop("decision_cutoff")
    with pytest.raises(Exception):
        _materialize(data, bundle_files)


def test_market_snapshot_required(bundle_files):
    data = _manifest()
    data.pop("market_snapshot")
    with pytest.raises(Exception):
        _materialize(data, bundle_files)


def test_manifest_has_no_declared_readiness():
    """Readiness is verifier-computed; the manifest must not carry it."""
    assert "readiness_status" not in ReplayBundleManifestV1.model_fields
    assert "readiness_reasons" not in ReplayBundleManifestV1.model_fields


def test_semantic_digest_ignores_only_volatile_fields(bundle_files):
    a = _materialize(_manifest(), bundle_files)
    b = _materialize(
        _manifest(
            bundle_id="other-id",
            created_at="2026-09-16T00:00:00Z",
            finalized_at="2026-09-16T00:00:01Z",
        ),
        bundle_files,
    )
    assert a.semantic_digest() == b.semantic_digest()
    tampered = dict(bundle_files)
    tampered["inputs/sizing.json"] = b'{"kelly_discount": "0.9"}'
    c = _materialize(_manifest(), tampered)
    assert a.semantic_digest() != c.semantic_digest()


def test_label_files_rejected_in_file_entries():
    from trader.replay.contract import BundleFileEntry

    with pytest.raises(Exception, match="allowed namespaces"):
        BundleFileEntry.model_validate(
            {"path": "labels/settlement.json", "bytes": 1, "sha256": "0" * 64}
        )


def test_provider_default_sampling_must_be_explicit(bundle_files):
    data = _manifest()
    data["model_provenance"]["sampling"]["temperature"] = None
    with pytest.raises(Exception, match="provider_default"):
        _materialize(data, bundle_files)


def test_bad_repo_sha_rejected(bundle_files):
    data = _manifest()
    data["repo_sha"] = "xyz"
    with pytest.raises(Exception):
        _materialize(data, bundle_files)


# ---------------------------------------------------------------------------
# P1-A: forecast / counterfactuals are required, fact-checked artifacts
# ---------------------------------------------------------------------------


def test_manifest_requires_forecast_ref(bundle_files):
    data = _manifest()
    data.pop("forecast")
    data["files"] = [f for f in data["files"]
                     if f["path"] != "outputs/forecast.json"]
    with pytest.raises(Exception, match="forecast"):
        _materialize(data, bundle_files)


def test_manifest_requires_counterfactual_ref(bundle_files):
    data = _manifest()
    data.pop("counterfactuals")
    data["files"] = [f for f in data["files"]
                     if f["path"] != "outputs/counterfactuals.json"]
    with pytest.raises(Exception, match="counterfactual"):
        _materialize(data, bundle_files)


def test_finalize_rejects_incomplete_hda_counterfactuals(tmp_path, bundle_files):
    bad = _cf_payload()
    bad["rows"] = bad["rows"][:2]  # away missing
    files = dict(bundle_files)
    files["outputs/counterfactuals.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="exactly one row"):
        store.finalize(manifest, files)


def test_finalize_rejects_duplicate_cf_directions(tmp_path, bundle_files):
    bad = _cf_payload()
    bad["rows"][2]["outcome"] = "home"  # home twice, away gone
    files = dict(bundle_files)
    files["outputs/counterfactuals.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError):
        store.finalize(manifest, files)


def test_finalize_rejects_missing_probability_direction(tmp_path, bundle_files):
    bad = dict(FORECAST_PAYLOAD)
    bad = json.loads(json.dumps(FORECAST_PAYLOAD))
    del bad["p_raw"]["away"]
    files = dict(bundle_files)
    files["outputs/forecast.json"] = _forecast_bytes(bad)
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="p_raw"):
        store.finalize(manifest, files)


def test_finalize_rejects_out_of_range_probability(tmp_path, bundle_files):
    bad = json.loads(json.dumps(FORECAST_PAYLOAD))
    bad["p_calibrated"]["draw"] = "1.5"
    files = dict(bundle_files)
    files["outputs/forecast.json"] = _forecast_bytes(bad)
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="out of range"):
        store.finalize(manifest, files)


def test_finalize_rejects_cf_quote_disagreement_with_forecast(tmp_path, bundle_files):
    bad = _cf_payload()
    bad["rows"][0]["q_mid"] = "0.99"  # disagrees with frozen forecast
    files = dict(bundle_files)
    files["outputs/counterfactuals.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="frozen forecast quote"):
        store.finalize(manifest, files)


def test_finalize_rejects_snapshot_not_reproducing_frozen_quotes(
    tmp_path, bundle_files
):
    snap = json.loads(json.dumps(MARKET_SNAPSHOT_PAYLOAD))
    snap["quotes"][0]["best_bid"] = "0.10"
    files = dict(bundle_files)
    files["inputs/market-snapshot.json"] = json.dumps(snap).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="frozen forecast quote"):
        store.finalize(manifest, files)


def test_finalize_rejects_cross_snapshot_binding(tmp_path, bundle_files):
    """Forecast must bind to the manifest's snapshot id, not any other."""
    bad = json.loads(json.dumps(FORECAST_PAYLOAD))
    bad["snapshot_id"] = 999999
    files = dict(bundle_files)
    files["outputs/forecast.json"] = _forecast_bytes(bad)
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="snapshot_id"):
        store.finalize(manifest, files)


def test_verify_rejects_handcrafted_invalid_forecast(tmp_path, bundle_files):
    """A manifest whose hashes are self-consistent but whose forecast
    payload is semantically invalid must fail verification (a
    model_validate pass is not a fact check)."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    bad = json.loads(json.dumps(FORECAST_PAYLOAD))
    bad["spread"]["home"] = "9.9"  # spread != ask - bid
    (bdir / "outputs" / "forecast.json").write_bytes(_forecast_bytes(bad))
    data = json.loads((bdir / "manifest.json").read_text())
    for entry in data["files"]:
        if entry["path"] == "outputs/forecast.json":
            entry["sha256"] = sha256_bytes(_forecast_bytes(bad))
    data["forecast"]["sha256"] = sha256_bytes(_forecast_bytes(bad))
    (bdir / "manifest.json").write_text(canonical_json(data))
    with pytest.raises(BundleVerificationError, match="spread"):
        store.verify_bundle(manifest.bundle_id)
    with pytest.raises(BundleVerificationError):
        store.readiness(manifest.bundle_id)


def test_finalize_rejects_nonfinite_forecast_field(tmp_path, bundle_files):
    files = dict(bundle_files)
    payload = json.loads(bundle_files["outputs/forecast.json"])
    payload["q_mid"]["draw"] = "NaN"
    files["outputs/forecast.json"] = json.dumps(payload).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError):
        store.finalize(manifest, files)


# ---------------------------------------------------------------------------
# Fourth-round re-review P1-B: readiness facts come from content
# verification, never from file existence
# ---------------------------------------------------------------------------


def test_finalize_rejects_empty_required_role(tmp_path, bundle_files):
    files = dict(bundle_files)
    files["inputs/prompt-template.bin"] = b""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="empty file"):
        store.finalize(manifest, files)


def test_finalize_rejects_garbage_json_role(tmp_path, bundle_files):
    files = dict(bundle_files)
    files["inputs/sizing.json"] = b"not json{ at all"
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="not valid JSON"):
        store.finalize(manifest, files)


def test_finalize_rejects_empty_json_object_role(tmp_path, bundle_files):
    files = dict(bundle_files)
    files["inputs/decision-config.json"] = b"{}"
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(
        BundleVerificationError, match="non-empty JSON object"
    ):
        store.finalize(manifest, files)


def test_finalize_rejects_invalid_feature_snapshot(tmp_path, bundle_files):
    """The old fixture `{"elo_home": 1780}` must no longer count as a
    built feature snapshot for FULL_RESEARCH_REPLAY."""
    files = dict(bundle_files)
    files["inputs/football-feature-snapshot.json"] = b'{"elo_home": 1780}'
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(
        BundleVerificationError, match="FootballFeatureSnapshotV1"
    ):
        store.finalize(manifest, files)


def test_finalize_rejects_feature_snapshot_hash_mismatch(tmp_path, bundle_files):
    bad = json.loads(FEATURE_SNAPSHOT_BYTES)
    bad["fixture_id"] = "fx-tampered"  # hash basis changed
    files = dict(bundle_files)
    files["inputs/football-feature-snapshot.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(
        BundleVerificationError, match="snapshot_hash mismatch"
    ):
        store.finalize(manifest, files)


def test_verify_rejects_prompt_hash_mismatch(tmp_path, bundle_files):
    """Tamper the prompt bytes + files[] entry but keep the recorded
    provenance hash: the provenance↔bytes binding must fail closed."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    new_bytes = b"TAMPERED PROMPT"
    (bdir / "inputs" / "prompt-template.bin").write_bytes(new_bytes)
    data = json.loads((bdir / "manifest.json").read_text())
    for entry in data["files"]:
        if entry["path"] == "inputs/prompt-template.bin":
            entry["sha256"] = sha256_bytes(new_bytes)
            entry["bytes"] = len(new_bytes)
    data["prompt_template"]["sha256"] = sha256_bytes(new_bytes)
    data["prompt_template"]["bytes"] = len(new_bytes)
    (bdir / "manifest.json").write_text(canonical_json(data))
    with pytest.raises(
        BundleVerificationError, match="model_provenance.prompt_sha256"
    ):
        store.verify_bundle(manifest.bundle_id)


def test_verify_rejects_calibration_version_mismatch(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    bad = b'{"version": "other-v9"}'
    (bdir / "inputs" / "calibration.json").write_bytes(bad)
    data = json.loads((bdir / "manifest.json").read_text())
    for entry in data["files"]:
        if entry["path"] == "inputs/calibration.json":
            entry["sha256"] = sha256_bytes(bad)
            entry["bytes"] = len(bad)
    data["calibration"]["sha256"] = sha256_bytes(bad)
    (bdir / "manifest.json").write_text(canonical_json(data))
    with pytest.raises(BundleVerificationError, match="version"):
        store.verify_bundle(manifest.bundle_id)


def test_verify_rejects_research_schema_without_type(tmp_path, bundle_files):
    files = dict(bundle_files)
    files["inputs/research-schema.json"] = b'{"not": "a schema"}'
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="research_schema"):
        store.finalize(manifest, files)


# ---------------------------------------------------------------------------
# Fourth-round re-review P1-A: exact lineage is a required contract
# ---------------------------------------------------------------------------


def test_manifest_requires_lineage_key(bundle_files):
    data = _manifest()
    data.pop("lineage_key")
    with pytest.raises(Exception, match="lineage_key"):
        _materialize(data, bundle_files)


def test_finalize_rejects_forecast_without_lineage(tmp_path, bundle_files):
    bad = json.loads(json.dumps(FORECAST_PAYLOAD))
    del bad["lineage_key"]
    files = dict(bundle_files)
    files["outputs/forecast.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(
        BundleVerificationError, match="forecast.lineage_key is required"
    ):
        store.finalize(manifest, files)


def test_finalize_rejects_counterfactual_without_lineage_one_side(
    tmp_path, bundle_files
):
    """missing-one-side: forecast keeps its lineage, counterfactual
    payload drops it — still must fail, never FULL."""
    bad = _cf_payload()
    del bad["lineage_key"]
    files = dict(bundle_files)
    files["outputs/counterfactuals.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(
        BundleVerificationError, match="lineage_key is required"
    ):
        store.finalize(manifest, files)


def test_finalize_rejects_payloads_missing_lineage_on_both_sides(
    tmp_path, bundle_files
):
    bad_f = json.loads(json.dumps(FORECAST_PAYLOAD))
    del bad_f["lineage_key"]
    bad_c = _cf_payload()
    del bad_c["lineage_key"]
    files = dict(bundle_files)
    files["outputs/forecast.json"] = json.dumps(bad_f).encode()
    files["outputs/counterfactuals.json"] = json.dumps(bad_c).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError):
        store.finalize(manifest, files)


def test_finalize_rejects_lineage_mismatch(tmp_path, bundle_files):
    """Counterfactual carries a *different* lineage than the manifest."""
    bad = _cf_payload()
    bad["lineage_key"] = "mkt-4158960-T24-9999-other-rerun"
    files = dict(bundle_files)
    files["outputs/counterfactuals.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(
        BundleVerificationError, match="does not match the manifest"
    ):
        store.finalize(manifest, files)


def test_finalize_rejects_row_level_lineage_mismatch(tmp_path, bundle_files):
    bad = _cf_payload()
    bad["rows"][0]["lineage_key"] = "mkt-4158960-T24-9999-other-rerun"
    files = dict(bundle_files)
    files["outputs/counterfactuals.json"] = json.dumps(bad).encode()
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), files)
    with pytest.raises(BundleVerificationError, match="lineage"):
        store.finalize(manifest, files)


def test_copied_manifest_rejected_by_directory_id(tmp_path, bundle_files):
    """A's published manifest/files copied into B's directory must
    never load/verify/finalize as B (fourth-round P1-A)."""
    store = BundleStore(tmp_path)
    manifest_a = _materialize(_manifest(), bundle_files)
    store.finalize(manifest_a, bundle_files)
    b_id = "mkt-4158960-T24-0002"
    shutil.copytree(store.bundle_dir(manifest_a.bundle_id),
                    store.bundle_dir(b_id))
    with pytest.raises(BundleVerificationError, match="holds the manifest"):
        store.load_manifest(b_id)
    with pytest.raises(BundleVerificationError, match="holds the manifest"):
        store.verify_bundle(b_id)
    # finalizing a *different* bundle B into B's dir (which holds A's
    # manifest) must also fail closed
    files_b = dict(bundle_files)
    files_b["inputs/sizing.json"] = b'{"kelly_discount": "0.25"}'
    data_b = _manifest(bundle_id=b_id)
    data_b["files"] = [
        dict(f, sha256=sha256_bytes(files_b[f["path"]]), bytes=len(files_b[f["path"]]))
        if f["path"] == "inputs/sizing.json" else f
        for f in data_b["files"]
    ]
    data_b["sizing"] = dict(data_b["sizing"],
                            sha256=sha256_bytes(files_b["inputs/sizing.json"]),
                            bytes=len(files_b["inputs/sizing.json"]))
    manifest_b = _materialize(data_b, files_b)
    with pytest.raises(BundleConflictError, match="holds the manifest"):
        store.finalize(manifest_b, files_b)


# ---------------------------------------------------------------------------
# P1-B: typed refs bound to files[] by hash/bytes; roles unique
# ---------------------------------------------------------------------------


def test_ref_hash_disagreement_with_files_entry_rejected(bundle_files):
    data = _manifest()
    other = dict(bundle_files)
    other["inputs/calibration.json"] = b'{"version": "tampered"}'
    manifest_other = _materialize(data, other)
    # manifest over the real files, but calibration ref hash from the
    # tampered bytes: files[] entry and typed ref must disagree.
    data["calibration"]["sha256"] = manifest_other.calibration.sha256
    with pytest.raises(Exception, match="disagree"):
        _materialize(data, bundle_files)


def test_entry_ref_bytes_disagreement_rejected(bundle_files):
    data = _manifest()
    manifest = _materialize(data, bundle_files)
    data["sizing"]["bytes"] = manifest.sizing.bytes + 1
    data["sizing"]["sha256"] = manifest.sizing.sha256
    with pytest.raises(Exception, match="disagree"):
        _materialize(data, bundle_files)


def test_duplicate_role_path_rejected(bundle_files):
    data = _manifest()
    # point calibration at the decision-config file: two roles, one file
    data["calibration"]["payload_path"] = "inputs/decision-config.json"
    data["calibration"]["sha256"] = sha256_bytes(
        bundle_files["inputs/decision-config.json"]
    )
    with pytest.raises(Exception, match="same file"):
        _materialize(data, bundle_files)


def test_retrieval_ref_must_live_under_inputs_context(bundle_files):
    data = _manifest()
    data["retrieval_refs"] = [
        dict(data["retrieval_refs"][0],
             path="outputs/validated-research.json"),
    ]
    with pytest.raises(Exception, match="inputs/context"):
        _materialize(data, bundle_files)


def test_retrieval_ref_rejected_outside_context_namespace(bundle_files):
    data = _manifest()
    files = dict(bundle_files)
    files["inputs/evidence.bin"] = b"EVIDENCE"
    data["retrieval_refs"] = [dict(data["retrieval_refs"][0],
                                   path="inputs/evidence.bin")]
    data["files"].append(_file("inputs/evidence.bin"))
    with pytest.raises(Exception, match="inputs/context"):
        _materialize(data, files)


def test_empty_retrieval_file_cannot_count_as_frozen_content(bundle_files):
    data = _manifest()
    files = dict(bundle_files)
    files["inputs/context/evidence-1.bin"] = b""
    with pytest.raises(Exception, match="empty"):
        _materialize(data, files)


# ---------------------------------------------------------------------------
# Path security (PR #237 review P1-1 + re-review P1-C) — adversarial
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_id",
    [".", "..", "../escape", "a/b", "a\\b", ".hidden", "-leading-dash",
     "has.dot", "has space", "", "x" * 200],
)
def test_bundle_id_strongly_validated(bad_id):
    store = BundleStore("/tmp/nonexistent-store-root")
    with pytest.raises(BundlePathError):
        store.bundle_dir(bad_id)
    with pytest.raises(BundlePathError):
        store.load_manifest(bad_id)
    with pytest.raises(Exception):
        ReplayBundleManifestV1.model_validate(
            _manifest(bundle_id=bad_id)
        )


@pytest.mark.parametrize(
    "bad_path",
    [
        "manifest.json",                      # system path collision
        "blobs/xx/abcd",                      # blob namespace
        "labels/settlement.json",             # labels
        "inputs/../../etc/passwd",            # traversal
        "inputs/..",                          # dot segment
        "/etc/passwd",                        # absolute
        "C:\\Windows\\evil",                  # windows drive
        "inputs\\backslash",                  # backslash
        "inputs/foo:bar",                     # drive-letter colon
        "inputs//double",                     # empty segment
        "inputs/.hidden",                     # hidden/dot-prefixed segment
        "top-level.txt",                      # outside namespaces
        "",                                   # empty
    ],
)
def test_file_paths_whitelisted_to_inputs_outputs(bad_path):
    from trader.replay.contract import BundleFileEntry

    with pytest.raises(Exception):
        BundleFileEntry.model_validate(
            {"path": bad_path, "bytes": 1, "sha256": "0" * 64}
        )


def test_payload_named_manifest_json_cannot_shadow_real_manifest(
    tmp_path, bundle_files
):
    """Even if a caller smuggles a manifest.json payload past the model
    (impossible by validation), the store refuses non-namespace paths."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    sneaky = dict(bundle_files)
    sneaky["manifest.json"] = b"evil"
    with pytest.raises((BundlePathError, ValueError)):
        store.finalize(manifest, sneaky)


def test_symlink_escape_prevented_with_zero_external_change(tmp_path, bundle_files):
    """The whole bundle dir is a symlink to an outside directory: the
    store must refuse *and* prove nothing was created outside."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    bdir.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    bdir.symlink_to(outside)
    with pytest.raises(BundlePathError):
        store.finalize(manifest, bundle_files)
    # zero external writes: the outside dir is untouched
    assert list(outside.iterdir()) == []
    assert not bdir.exists() or bdir.is_symlink()


def test_symlinked_file_target_prevented_with_zero_external_change(
    tmp_path, bundle_files
):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    target = bdir / "inputs" / "market-snapshot.json"
    target.parent.mkdir(parents=True)
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"attacker content")
    target.symlink_to(victim)
    with pytest.raises((BundlePathError, BundleConflictError)):
        store.finalize(manifest, bundle_files)
    assert victim.read_bytes() == b"attacker content"  # unmodified


def test_input_directory_symlink_component_prevented(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    bdir.mkdir(parents=True)
    outside = tmp_path / "outside-inputs"
    outside.mkdir()
    (bdir / "inputs").symlink_to(outside)
    with pytest.raises((BundlePathError, BundleConflictError)):
        store.finalize(manifest, bundle_files)
    assert list(outside.iterdir()) == []  # no external writes


def test_symlinked_bundle_dir_rejected_on_read_paths(tmp_path, bundle_files):
    """load_manifest / verify_bundle must not follow a symlinked bundle
    dir (or its ancestors) out of the store."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    outside = tmp_path / "outside-store"
    outside.mkdir()
    real = store.bundle_dir(manifest.bundle_id)
    moved = outside / "stolen-bundle"
    real.rename(moved)
    real.symlink_to(moved)
    with pytest.raises((BundlePathError, OSError)):
        store.load_manifest(manifest.bundle_id)
    with pytest.raises((BundlePathError, OSError, FileNotFoundError)):
        store.verify_bundle(manifest.bundle_id)
    # the stolen bundle was never modified
    assert (moved / "manifest.json").is_file()


def test_symlinked_replay_bundles_root_rejected(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    (tmp_path / "replay-bundles-etc").mkdir()
    (tmp_path / "replay-bundles").symlink_to(tmp_path / "replay-bundles-etc")
    manifest = _materialize(_manifest(), bundle_files)
    with pytest.raises((BundlePathError, OSError)):
        store.finalize(manifest, bundle_files)
    with pytest.raises((BundlePathError, OSError)):
        store.load_manifest(manifest.bundle_id)
    assert list((tmp_path / "replay-bundles-etc").iterdir()) == []


def test_symlinked_store_root_rejected(tmp_path, bundle_files):
    real_root = tmp_path / "real-root"
    real_root.mkdir()
    (tmp_path / "link-root").symlink_to(real_root)
    store = BundleStore(tmp_path / "link-root")
    manifest = _materialize(_manifest(), bundle_files)
    with pytest.raises((BundlePathError, OSError)):
        store.finalize(manifest, bundle_files)
    assert list(real_root.iterdir()) == []


def test_write_blob_rejects_blobs_symlink(tmp_path):
    outside = tmp_path / "outside-blobs"
    outside.mkdir()
    (tmp_path / "blobs").symlink_to(outside)
    store = BundleStore(tmp_path)
    with pytest.raises((BundlePathError, OSError)):
        store.write_blob(b"evidence")
    assert list(outside.iterdir()) == []


def test_symlinked_manifest_rejected_on_load(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    mpath = store.bundle_dir(manifest.bundle_id) / "manifest.json"
    evil = tmp_path / "evil-manifest.json"
    evil.write_bytes(mpath.read_bytes())
    mpath.unlink()
    mpath.symlink_to(evil)
    with pytest.raises((BundlePathError, OSError)):
        store.load_manifest(manifest.bundle_id)
    with pytest.raises((BundlePathError, OSError, FileNotFoundError,
                        BundleVerificationError)):
        store.verify_bundle(manifest.bundle_id)


# ---------------------------------------------------------------------------
# Store semantics: write-once / idempotent / conflict fail-closed
# ---------------------------------------------------------------------------


def test_finalize_then_verify(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    verified = store.verify_bundle(manifest.bundle_id)
    assert verified.bundle_id == manifest.bundle_id


def test_finalize_is_idempotent(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    first = store.finalize(manifest, bundle_files)
    second = store.finalize(manifest, bundle_files)
    assert first == second
    assert store.verify_bundle(manifest.bundle_id)


def test_finalize_idempotent_across_volatile_fields(tmp_path, bundle_files):
    """Same semantic content, different id/timestamps: same content."""
    store = BundleStore(tmp_path)
    a = _materialize(_manifest(), bundle_files)
    b = _materialize(
        _manifest(bundle_id="mkt-4158960-T24-0002",
                  created_at="2026-09-16T00:00:00Z",
                  finalized_at="2026-09-16T00:00:01Z"),
        bundle_files,
    )
    store.finalize(a, bundle_files)
    store.finalize(b, bundle_files)  # no conflict: identical semantics
    assert store.verify_bundle(a.bundle_id)
    assert store.verify_bundle(b.bundle_id)


def test_conflicting_bytes_fail_closed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)

    tampered = dict(bundle_files)
    tampered["inputs/calibration.json"] = (
        b'{"version": "identity-v0", "note": "tampered"}'
    )
    conflicting = _materialize(_manifest(), tampered)
    with pytest.raises(BundleConflictError, match="forbidden"):
        store.finalize(conflicting, tampered)
    # original untouched
    assert store.verify_bundle(manifest.bundle_id)


def test_manifest_semantic_conflict_fails_closed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    store.finalize(_materialize(_manifest(), bundle_files), bundle_files)
    # same files, different semantic manifest field
    other = _materialize(
        _manifest(research_regime="regime-a"), bundle_files
    )
    with pytest.raises(BundleConflictError):
        store.finalize(other, bundle_files)


def test_concurrent_finalize_same_content_is_idempotent(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifests = [_materialize(_manifest(), bundle_files) for _ in range(4)]
    errors: list[Exception] = []

    def worker(m):
        try:
            store.finalize(m, bundle_files)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(m,)) for m in manifests]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert store.verify_bundle(manifests[0].bundle_id)


def test_concurrent_finalize_different_content_fails_closed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    m1 = _materialize(_manifest(), bundle_files)
    tampered = dict(bundle_files)
    tampered["inputs/sizing.json"] = b'{"kelly_discount": "0.9"}'
    m2 = _materialize(_manifest(), tampered)
    conflicts: list[Exception] = []

    def worker(m, files):
        try:
            store.finalize(m, files)
        except BundleConflictError as exc:
            conflicts.append(exc)

    t1 = threading.Thread(target=worker, args=(m1, bundle_files))
    t2 = threading.Thread(target=worker, args=(m2, tampered))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    # exactly one variant survives; the loser failed closed
    assert len(conflicts) == 1
    survivor = store.load_manifest(m1.bundle_id)
    assert survivor.semantic_digest() in (m1.semantic_digest(), m2.semantic_digest())
    assert store.verify_bundle(m1.bundle_id)


def test_concurrent_disjoint_file_sets_leave_no_pollution(tmp_path, bundle_files):
    """P1-D: two finalizes with the same bundle id but *different* file
    path sets — the loser must not leave its extra files behind, and
    the published bundle must still verify (no unlisted files)."""
    store = BundleStore(tmp_path)
    files_b = dict(bundle_files)
    files_b["inputs/context/evidence-2.bin"] = b"OTHER VARIANT EVIDENCE"
    del files_b["inputs/context/evidence-1.bin"]

    data_a = _manifest()
    data_a["retrieval_refs"] = [
        {"path": "inputs/context/evidence-1.bin", "bytes": 0, "sha256": None}
    ]
    data_a["files"] = [
        f for f in data_a["files"]
        if f["path"] != "inputs/context/evidence-2.bin"
    ]
    data_b = _manifest()
    data_b["retrieval_refs"] = [
        {"path": "inputs/context/evidence-2.bin", "bytes": 0, "sha256": None}
    ]
    data_b["files"] = [
        f for f in data_b["files"]
        if f["path"] != "inputs/context/evidence-1.bin"
    ] + [_file("inputs/context/evidence-2.bin")]
    m_a = _materialize(data_a, bundle_files)
    m_b = _materialize(data_b, files_b)
    assert m_a.semantic_digest() != m_b.semantic_digest()

    barrier = threading.Barrier(2)
    conflicts: list[Exception] = []

    def worker(m, files):
        barrier.wait()
        try:
            store.finalize(m, files)
        except BundleConflictError as exc:
            conflicts.append(exc)

    t1 = threading.Thread(target=worker, args=(m_a, bundle_files))
    t2 = threading.Thread(target=worker, args=(m_b, files_b))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert len(conflicts) == 1  # exactly one lost the race, fail-closed
    # winner's bundle contains exactly the winner's file set
    winner = store.load_manifest(m_a.bundle_id)
    winner_paths = {e.path for e in winner.files}
    bdir = store.bundle_dir(m_a.bundle_id)
    on_disk = {
        str(p.relative_to(bdir))
        for p in bdir.rglob("*") if p.is_file()
        and not p.name.startswith(".tmp-")
    }
    assert on_disk - {"manifest.json"} == winner_paths
    assert store.verify_bundle(m_a.bundle_id)  # no unlisted leftovers
    # no orphan staging trees remain
    assert not any(
        p.name.startswith(".staging-")
        for p in (tmp_path / "replay-bundles").iterdir()
    )


def test_crash_orphan_recovered_by_refinalize(tmp_path, bundle_files):
    """Crash before manifest publication: partial files + stale tmp in
    the bundle dir; re-finalize adopts them and verifies cleanly."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    for rel in ("inputs", "outputs", "labels"):
        (bdir / rel).mkdir(parents=True, exist_ok=True)
    for rel in sorted(bundle_files)[:4]:
        target = bdir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bundle_files[rel])
    (bdir / "inputs" / ".tmp-12345-abandoned").write_bytes(b"partial")
    store.finalize(manifest, bundle_files)
    assert store.verify_bundle(manifest.bundle_id)


def test_half_written_divergent_file_fails_closed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    (bdir / "inputs").mkdir(parents=True)
    (bdir / "inputs" / "market-snapshot.json").write_bytes(b"DIFFERENT BYTES")
    with pytest.raises(BundleConflictError):
        store.finalize(manifest, bundle_files)


def test_finalize_rejects_label_files(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    sneaky = dict(bundle_files)
    sneaky["labels/settlement.json"] = b"{}"
    with pytest.raises((BundlePathError, ValueError)):
        store.finalize(manifest, sneaky)


def test_finalize_rejects_manifest_file_list_mismatch(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    with pytest.raises(ValueError, match="does not match"):
        store.finalize(manifest, {**bundle_files, "inputs/extra": b"x"})


def test_verify_detects_tampered_file(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    victim = (
        tmp_path
        / "replay-bundles"
        / manifest.bundle_id
        / "inputs"
        / "market-snapshot.json"
    )
    victim.write_bytes(b'{"q_mid": "0.99"}')
    with pytest.raises(BundleVerificationError, match="sha256 mismatch"):
        store.verify_bundle(manifest.bundle_id)


def test_verify_detects_deleted_file(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    victim = (
        tmp_path
        / "replay-bundles"
        / manifest.bundle_id
        / "inputs"
        / "market-snapshot.json"
    )
    victim.unlink()
    with pytest.raises(BundleVerificationError, match="missing"):
        store.verify_bundle(manifest.bundle_id)


def test_verify_rejects_extra_file_tamper(tmp_path, bundle_files):
    """P1-D: any file inside a published bundle that the manifest does
    not list (and that is not a system dir or .tmp-* staging file)
    makes verification fail."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    (bdir / "inputs" / "smuggled.json").write_bytes(b"{}")
    with pytest.raises(BundleVerificationError, match="unlisted file"):
        store.verify_bundle(manifest.bundle_id)
    # .tmp-* leftovers are explicitly tolerated (sweepable)
    (bdir / "inputs" / "smuggled.json").unlink()
    (bdir / "inputs" / ".tmp-999-crash").write_bytes(b"partial")
    assert store.verify_bundle(manifest.bundle_id)


def test_refinalize_fails_closed_after_extra_file_tamper(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    (bdir / "inputs" / "smuggled.json").write_bytes(b"{}")
    with pytest.raises((BundleConflictError, BundleVerificationError)):
        store.finalize(manifest, bundle_files)


def test_verify_detects_tampered_manifest(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    mpath = tmp_path / "replay-bundles" / manifest.bundle_id / "manifest.json"
    data = json.loads(mpath.read_text())
    data["files"][0]["sha256"] = "0" * 64  # forged digest
    mpath.write_text(canonical_json(data))
    # the ref/files[] binding catches the forgery at manifest validation
    with pytest.raises(Exception, match="sha256"):
        store.verify_bundle(manifest.bundle_id)


def test_verify_rejects_symlink_substituted_file(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    victim = (
        tmp_path
        / "replay-bundles"
        / manifest.bundle_id
        / "inputs"
        / "market-snapshot.json"
    )
    evil = tmp_path / "evil.json"
    evil.write_bytes(bundle_files["inputs/market-snapshot.json"])
    victim.unlink()
    victim.symlink_to(evil)
    with pytest.raises(BundleVerificationError):
        store.verify_bundle(manifest.bundle_id)


# ---------------------------------------------------------------------------
# Verifier-computed readiness (PR #237 review P1-2 + re-review P1-A)
# ---------------------------------------------------------------------------


def test_readiness_is_verifier_computed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    result = store.readiness(manifest.bundle_id)
    # full contract bundle with verified forecast + counterfactuals +
    # feature snapshot + frozen retrieval bytes
    assert result.level.value == "FULL_RESEARCH_REPLAY"
    assert result.reasons == ()


def test_readiness_downgrades_without_feature_snapshot(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    data = _manifest()
    data.pop("feature_snapshot")
    files = {
        k: v for k, v in bundle_files.items()
        if k != "inputs/football-feature-snapshot.json"
    }
    data["files"] = [f for f in data["files"]
                     if f["path"] != "inputs/football-feature-snapshot.json"]
    manifest = _materialize(data, files)
    store.finalize(manifest, files)
    result = store.readiness(manifest.bundle_id)
    assert result.level.value == "FULL_STRATEGY_REPLAY"
    assert "missing_feature_snapshot" in result.reasons


def test_readiness_reflects_build_failed_snapshot(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    data = _manifest()
    data["feature_snapshot"]["build_status"] = "build_failed"
    manifest = _materialize(data, bundle_files)
    store.finalize(manifest, bundle_files)
    result = store.readiness(manifest.bundle_id)
    assert "feature_snapshot_build_failed" in result.reasons


def test_readiness_cannot_be_full_without_frozen_forecast(tmp_path, bundle_files):
    """P1-A contract-level guard: a bundle lacking the frozen forecast
    artifact cannot even be *constructed* — the manifest model itself
    rejects it, so a FULL classification is impossible."""
    data = _manifest()
    data.pop("forecast")
    data["files"] = [f for f in data["files"]
                     if f["path"] != "outputs/forecast.json"]
    files = {k: v for k, v in bundle_files.items()
             if k != "outputs/forecast.json"}
    with pytest.raises(Exception, match="Field required|forecast"):
        _materialize(data, files)


# ---------------------------------------------------------------------------
# Content-addressed blobs
# ---------------------------------------------------------------------------


def test_blobs_are_content_addressed_and_idempotent(tmp_path):
    store = BundleStore(tmp_path)
    digest = store.write_blob(b"evidence-bytes")
    assert store.blob_path(digest).is_file()
    assert store.blob_path(digest).read_bytes() == b"evidence-bytes"
    assert store.write_blob(b"evidence-bytes") == digest
    # different content -> different address, both coexist
    other = store.write_blob(b"other")
    assert other != digest
    with pytest.raises(ValueError):
        store.blob_path("not-a-hash")


# ---------------------------------------------------------------------------
# Fourth-round re-review P1-C: cleanup through rb_fd, no path
# re-resolution; fail-closed race/orphan edges
# ---------------------------------------------------------------------------


def test_module_never_reimports_path_based_cleanup():
    import trader.replay.contract as contract_mod

    assert not hasattr(contract_mod, "shutil"), (
        "path-based shutil cleanup must not be reachable from the "
        "bundle store (fourth-round re-review P1-C)"
    )


def test_staging_cleanup_survives_component_swap_race(
    tmp_path, bundle_files, monkeypatch
):
    """If ``replay-bundles`` is swapped for a symlink to an outside
    directory *while finalize holds rb_fd*, the staging cleanup must
    go through the dirfd and never touch the outside directory."""
    import os

    import trader.replay.contract as contract_mod

    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    # force a post-staging failure: half-written divergent file in a
    # pre-existing (crash-orphan-style) bundle dir
    bdir = store.bundle_dir(manifest.bundle_id)
    (bdir / "inputs").mkdir(parents=True)
    (bdir / "inputs" / "market-snapshot.json").write_bytes(b"DIFFERENT")

    outside = tmp_path / "outside"
    outside.mkdir()
    rb_real = tmp_path / "replay-bundles"
    orig_write = contract_mod._write_new_file_rel
    swapped = {"done": False}

    def swapping_write(dir_fd, rel_path, data, *, create_parents):
        if not swapped["done"]:
            swapped["done"] = True
            # find our own staging dir name and plant a same-named
            # decoy in the outside directory
            staging_names = [
                n for n in os.listdir(rb_real) if n.startswith(".staging-")
            ]
            assert staging_names, "staging dir must exist before swap"
            for name in staging_names:
                decoy = outside / name
                decoy.mkdir()
                (decoy / "sentinel.txt").write_bytes(b"DO NOT DELETE")
            rb_real.rename(tmp_path / "rb-moved")
            (tmp_path / "replay-bundles").symlink_to(outside)
        return orig_write(
            dir_fd, rel_path, data, create_parents=create_parents
        )

    monkeypatch.setattr(contract_mod, "_write_new_file_rel", swapping_write)
    with pytest.raises((BundleConflictError, BundleVerificationError)):
        store.finalize(manifest, bundle_files)

    # the outside decoy was never touched by cleanup
    for name in os.listdir(outside):
        assert (outside / name / "sentinel.txt").read_bytes() == b"DO NOT DELETE"
    # the real staging dir was swept through the still-held dirfd
    moved = tmp_path / "rb-moved"
    assert not any(n.startswith(".staging-") for n in os.listdir(moved))


def test_write_blob_race_loser_verifies_winner_bytes(tmp_path, monkeypatch):
    """Lost publication race: the winner's bytes must be re-read and
    hash-verified instead of trusting the content address."""
    import trader.replay.contract as contract_mod

    store = BundleStore(tmp_path)
    data = b"evidence-bytes"
    digest = sha256_bytes(data)
    # plant *different* bytes at the content address
    victim = store.blob_path(digest)
    victim.parent.mkdir(parents=True)
    victim.write_bytes(b"garbage-winner-bytes")

    real_read = contract_mod._read_bytes_rel
    calls = {"n": 0}

    def racing_read(dir_fd, rel_path):
        calls["n"] += 1
        if calls["n"] == 1:
            raise FileNotFoundError(rel_path)  # simulate the race miss
        return real_read(dir_fd, rel_path)

    monkeypatch.setattr(contract_mod, "_read_bytes_rel", racing_read)
    with pytest.raises(BundleConflictError, match="corruption"):
        store.write_blob(data)


def test_crash_orphan_with_extra_files_fails_closed_before_publish(
    tmp_path, bundle_files
):
    """A crash orphan already holding manifest-unlisted files must be
    rejected *before* publication, not discovered by a later verify."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    (bdir / "inputs").mkdir(parents=True)
    (bdir / "inputs" / "smuggled.json").write_bytes(b"{}")
    with pytest.raises(BundleConflictError, match="outside the manifest"):
        store.finalize(manifest, bundle_files)
    # nothing was published and the smuggled file was left alone
    assert not (bdir / "manifest.json").exists()
    assert (bdir / "inputs" / "smuggled.json").read_bytes() == b"{}"


# ===========================================================================
# Gate-state contract leg (#236 PR-C3): ``exact`` manifests require a
# valid inputs/gate-state.json; validate_gate_state_payload flags every
# malformed shape. Merged from test_pr236_prc3_regressions.py; the
# GATE_STATE fixtures are shared via test_replay_capture.
# ===========================================================================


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


class TestGateStateContract:
    def test_valid_payload_passes(self):
        assert validate_gate_state_payload(
            json.dumps(GATE_STATE).encode()
        ) == []

    @pytest.mark.parametrize(
        "payload,marker",
        [
            (None, "requires inputs/gate-state.json"),
            (b"not-json", "not valid JSON"),
            (b"[]", "not a JSON object"),
            (b"{}", "gate_consumed"),
            (b'{"gate_consumed":true}', "commitment_recovery"),
            (
                b'{"gate_consumed":true,"commitment_recovery":false}',
                "orders_today",
            ),
            (
                b'{"gate_consumed":true,"commitment_recovery":false,'
                b'"orders_today":0}',
                "risk_caps",
            ),
            (
                b'{"gate_consumed":true,"commitment_recovery":false,'
                b'"orders_today":0,"risk_caps":{"per_market_cap_usd":"1"}}',
                "risk_caps",
            ),
            (
                b'{"gate_consumed":true,"commitment_recovery":false,'
                b'"orders_today":0,"risk_caps":{'
                b'"per_market_cap_usd":"1","daily_originated_cap_usd":"2",'
                b'"unresolved_cap_usd":"3"}}',
                "risk_decision",
            ),
        ],
    )
    def test_malformed_payloads_flagged(self, payload, marker):
        problems = validate_gate_state_payload(payload)
        assert problems and marker in problems[0]

    @pytest.mark.parametrize(
        "payload,marker",
        [
            # #236 PR-C3 review P1-2: a verdict WITHOUT the exposures
            # the gate consumed can never support an exact/FULL claim
            (
                json.dumps(
                    {
                        k: v
                        for k, v in GATE_STATE.items()
                        if k != "risk_exposure"
                    }
                ).encode(),
                "risk_exposure",
            ),
            (
                json.dumps(
                    {
                        **GATE_STATE,
                        "risk_exposure": {
                            "market_used": "0",
                            "daily_used": "0",
                        },
                    }
                ).encode(),
                "risk_exposure",
            ),
            (
                json.dumps(
                    {
                        **GATE_STATE,
                        "risk_exposure": {
                            "market_used": "-1",
                            "daily_used": "0",
                            "unresolved_used": "0",
                        },
                    }
                ).encode(),
                "non-negative",
            ),
            (
                json.dumps(
                    {
                        **GATE_STATE,
                        "risk_exposure": {
                            "market_used": "NaN",
                            "daily_used": "0",
                            "unresolved_used": "0",
                        },
                    }
                ).encode(),
                "finite",
            ),
            # breaker-blocked shape: honest no-verdict replay
            (
                json.dumps(
                    {**BREAKER_GATE_STATE, "stage": "post_gate"}
                ).encode(),
                "breaker_blocked",
            ),
            (
                json.dumps(
                    {
                        **BREAKER_GATE_STATE,
                        "circuit_breaker": {"ok": True},
                    }
                ).encode(),
                "failing circuit_breaker",
            ),
            (
                json.dumps(
                    {
                        **BREAKER_GATE_STATE,
                        "risk_decision": {"ok": True, "reasons": []},
                    }
                ).encode(),
                "fabricate",
            ),
        ],
    )
    def test_exposure_and_breaker_semantics_flagged(self, payload, marker):
        problems = validate_gate_state_payload(payload)
        assert problems and marker in " ".join(problems)

    def test_breaker_blocked_payload_is_valid(self):
        assert (
            validate_gate_state_payload(
                json.dumps(BREAKER_GATE_STATE).encode()
            )
            == []
        )

    def test_finalize_missing_exposure_degrades_partial_and_journals(
        self, tmp_path: Path
    ):
        """P1-2 end-to-end: a gate-state WITHOUT exposures must
        degrade to assembled_partial + journal — never FULL."""
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        stripped = {
            k: v for k, v in GATE_STATE.items() if k != "risk_exposure"
        }
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=stripped,
        )
        assert ok  # published
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "assembled_partial"  # honest
        assert "FULL" not in store.readiness(cap.bundle_id).level.value
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "gate_state_missing_for_exact"
            for f in failures
        )

    def test_finalize_malformed_gate_state_publishes_partial(
        self, tmp_path: Path
    ):
        """P2 end-to-end: a NON-EMPTY but structurally wrong gate-state
        must not sink the bundle — validate-before-upgrade degrades to
        a normally published assembled_partial + journal."""
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state={"stage": "post_gate", "junk": True},
        )
        assert ok  # the bundle still publishes (never crashes)
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "assembled_partial"
        assert "FULL" not in store.readiness(cap.bundle_id).level.value
        # nothing was written for the refused state
        assert not (
            store.root / "replay-bundles" / cap.bundle_id
            / "inputs"
            / "gate-state.json"
        ).exists()
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "gate_state_missing_for_exact"
            for f in failures
        )

    def test_exact_manifest_without_gate_state_file_rejected(
        self, tmp_path: Path
    ):
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        finalize_v2_decision_capture(
            cap,
            runs_dir=tmp_path / "runs",
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=GATE_STATE,
        )
        # surgically drop the gate-state file + manifest entry → the
        # contract must refuse the now-fake exact claim
        bdir = store.root / "replay-bundles" / cap.bundle_id
        gs = bdir / "inputs" / "gate-state.json"
        manifest_p = bdir / "manifest.json"
        manifest = json.loads(manifest_p.read_bytes())
        manifest["files"] = [
            f for f in manifest["files"] if f["path"] != "inputs/gate-state.json"
        ]
        gs.unlink()
        manifest_p.write_bytes(json.dumps(manifest, sort_keys=True).encode())
        with pytest.raises(Exception) as ei:
            store.verify_bundle(cap.bundle_id)
        assert "gate-state" in str(ei.value) or "exact" in str(ei.value)
