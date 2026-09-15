# Hermetic tests for the ReplayBundleV1 contract (issue #236 PR-A §二).

import json
from pathlib import Path

import pytest

from trader.replay.contract import (
    BundleConflictError,
    BundleStore,
    BundleVerificationError,
    ReplayBundleManifestV1,
    canonical_json,
    json_schema,
    sha256_bytes,
)
from trader.replay.readiness import ReadinessLevel

SCHEMA_PATH = (
    Path(__file__).resolve().parents[1]
    / "schemas"
    / "replay-bundle-v1"
    / "manifest.schema.json"
)


def _manifest(bundle_id="mkt-4158960-T24-0001", **overrides):
    base = dict(
        bundle_id=bundle_id,
        market_id="4158960",
        workflow_id="wf-20260915T000150Z-abc",
        run_id="20260915T000150Z",
        candidate_key="m013",
        phase="T24",
        decision_at="2026-09-15T00:08:09.158306+00:00",
        decision_cutoff="2026-09-15T12:00:00+00:00",
        research_regime="regime-b",
        repo_sha="f" * 40,
        config_sha256="a" * 64,
        prompt_sha256="b" * 64,
        research_schema_sha256="c" * 64,
        strategy_version="v1.2.0",
        strategy_implementation_generation="gen-2",
        model_provenance={
            "requested_model": "kimi/k3",
            "effective_model": "zai/glm-5.2",
            "fallback_used": True,
            "fallback_reason": "provider_error",
            "attempt": 1,
            "dispatch_id": "e212443a7adf45d58d6c79fd5f81d438",
            "session_id": "0f0e0d0c-0000-4000-8000-000000000000",
            "sampling": {"temperature": 0.0, "top_p": "provider_default"},
        },
        market_snapshot={
            "snapshot_id": 101407,
            "payload_path": "inputs/market-snapshot.json",
            "sha256": None,  # filled by helper
        },
        feature_snapshot={
            "payload_path": "inputs/football-feature-snapshot.json",
            "sha256": None,
            "build_status": "ok",
        },
        created_at="2026-09-15T00:09:00+00:00",
        finalized_at="2026-09-15T00:09:05+00:00",
        readiness_status=ReadinessLevel.FULL_STRATEGY_REPLAY.value,
        readiness_reasons=["missing_prompt_bytes"],
        files=[
            {
                "path": "inputs/market-snapshot.json",
                "bytes": 0,
                "sha256": None,
            },
            {
                "path": "inputs/football-feature-snapshot.json",
                "bytes": 0,
                "sha256": None,
            },
        ],
    )
    base.update(overrides)
    return base


def _materialize(data: dict, files: dict[str, bytes]):
    """Fill hashes/byte counts from real bytes, like a builder would."""
    data = json.loads(json.dumps(data))
    for entry in data["files"]:
        blob = files[entry["path"]]
        entry["bytes"] = len(blob)
        entry["sha256"] = sha256_bytes(blob)
    for ref in ("market_snapshot", "feature_snapshot"):
        if data.get(ref) and data[ref].get("sha256") is None:
            data[ref]["sha256"] = sha256_bytes(files[data[ref]["payload_path"]])
    return ReplayBundleManifestV1.model_validate(data)


@pytest.fixture()
def bundle_files():
    return {
        "inputs/market-snapshot.json": b'{"q_mid": "0.42"}',
        "inputs/football-feature-snapshot.json": b'{"elo_home": 1780}',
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


def test_snapshot_reference_must_be_in_file_list(bundle_files):
    data = _manifest()
    data["market_snapshot"]["payload_path"] = "inputs/not-listed.json"
    data["market_snapshot"]["sha256"] = "d" * 64
    with pytest.raises(Exception, match="not present in file list"):
        _materialize(data, bundle_files)


def test_label_files_rejected_in_file_entries():
    data = _manifest()
    data["files"].append(
        {"path": "labels/settlement.json", "bytes": 1, "sha256": "0" * 64}
    )
    with pytest.raises(Exception, match="label"):
        ReplayBundleManifestV1.model_validate(
            {**data, "market_snapshot": None, "feature_snapshot": None}
        )


def test_provider_default_sampling_must_be_explicit():
    data = _manifest(market_snapshot=None, feature_snapshot=None, files=[
        {"path": "inputs/x.bin", "bytes": 1, "sha256": "0" * 64}
    ])
    data["model_provenance"]["sampling"]["temperature"] = None
    with pytest.raises(Exception, match="provider_default"):
        ReplayBundleManifestV1.model_validate(data)


def test_unknown_readiness_reason_rejected():
    data = _manifest(market_snapshot=None, feature_snapshot=None, files=[
        {"path": "inputs/x.bin", "bytes": 1, "sha256": "0" * 64}
    ])
    data["readiness_reasons"] = ["not_a_code"]
    with pytest.raises(Exception, match="unknown readiness reason codes"):
        ReplayBundleManifestV1.model_validate(data)


def test_bad_repo_sha_rejected():
    data = _manifest(market_snapshot=None, feature_snapshot=None, files=[
        {"path": "inputs/x.bin", "bytes": 1, "sha256": "0" * 64}
    ])
    data["repo_sha"] = "xyz"
    with pytest.raises(Exception):
        ReplayBundleManifestV1.model_validate(data)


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


def test_conflicting_bytes_fail_closed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)

    tampered = dict(bundle_files)
    tampered["inputs/market-snapshot.json"] = b'{"q_mid": "0.99"}'
    conflicting = _materialize(_manifest(), tampered)
    with pytest.raises(BundleConflictError, match="forbidden"):
        store.finalize(conflicting, tampered)
    # original untouched
    assert store.verify_bundle(manifest.bundle_id)


def test_manifest_bytes_conflict_fails_closed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    store.finalize(_materialize(_manifest(), bundle_files), bundle_files)
    # same files, different manifest field -> different canonical bytes
    other = _materialize(
        _manifest(readiness_reasons=["missing_envelope"]), bundle_files
    )
    with pytest.raises(BundleConflictError):
        store.finalize(other, bundle_files)


def test_finalize_rejects_label_files(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    sneaky = dict(bundle_files)
    sneaky["labels/settlement.json"] = b"{}"
    with pytest.raises(ValueError, match="labels"):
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
    with pytest.raises(BundleVerificationError, match="missing file"):
        store.verify_bundle(manifest.bundle_id)


def test_verify_detects_tampered_manifest(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    mpath = tmp_path / "replay-bundles" / manifest.bundle_id / "manifest.json"
    data = json.loads(mpath.read_text())
    data["files"][0]["sha256"] = "0" * 64  # forged digest
    mpath.write_text(canonical_json(data))
    with pytest.raises(BundleVerificationError, match="sha256 mismatch"):
        store.verify_bundle(manifest.bundle_id)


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
