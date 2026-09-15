# Hermetic + adversarial tests for the ReplayBundleV1 contract
# (issue #236 PR-A §二, PR #237 review P1-1/P1-2).

import json
import threading
from pathlib import Path

import pytest

from trader.replay.contract import (
    BundleConflictError,
    BundlePathError,
    BundleStore,
    BundleVerificationError,
    ReplayBundleManifestV1,
    canonical_json,
    json_schema,
    sha256_bytes,
)

SCHEMA_PATH = (
    Path(__file__).resolve().parents[1]
    / "schemas"
    / "replay-bundle-v1"
    / "manifest.schema.json"
)


def _file(path):
    return {"path": path, "bytes": 0, "sha256": None}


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
        ],
        created_at="2026-09-15T00:09:00+00:00",
        finalized_at="2026-09-15T00:09:05+00:00",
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


@pytest.fixture()
def bundle_files():
    return {
        "inputs/market-snapshot.json": b'{"q_mid": "0.42"}',
        "inputs/football-feature-snapshot.json": b'{"elo_home": 1780}',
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
# Path security (PR #237 review P1-1) — adversarial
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
    # finalize checks the provided file map against the validated
    # manifest paths AND against the path whitelist.
    with pytest.raises((BundlePathError, ValueError)):
        store.finalize(manifest, sneaky)


def test_symlink_escape_prevented(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    bdir.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    bdir.symlink_to(outside)
    with pytest.raises((BundlePathError, BundleConflictError, OSError)):
        store.finalize(manifest, bundle_files)


def test_symlinked_file_target_prevented(tmp_path, bundle_files):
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
    tampered["inputs/market-snapshot.json"] = b'{"q_mid": "0.99"}'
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


def test_half_written_bundle_recovered_by_refinalize(tmp_path, bundle_files):
    """Crash before manifest publication: files exist, manifest missing."""
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    bdir = store.bundle_dir(manifest.bundle_id)
    for rel in ("inputs", "outputs", "labels"):
        (bdir / rel).mkdir(parents=True, exist_ok=True)
    # simulate a crash: some files written, no manifest, stale tmp
    for rel in sorted(bundle_files)[:4]:
        target = bdir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(bundle_files[rel])
    (bdir / "inputs" / ".tmp-12345-abandoned").write_bytes(b"partial")
    # re-finalize identical content: succeeds, no leftover tmp in layout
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
# Verifier-computed readiness (PR #237 review P1-2)
# ---------------------------------------------------------------------------


def test_readiness_is_verifier_computed(tmp_path, bundle_files):
    store = BundleStore(tmp_path)
    manifest = _materialize(_manifest(), bundle_files)
    store.finalize(manifest, bundle_files)
    result = store.readiness(manifest.bundle_id)
    # full contract bundle with feature snapshot + retrieval refs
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
