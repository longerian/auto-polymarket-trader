"""Hermetic V3-04V3d3b child-binding evidence codec tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the pure codec boundary
over one genuine committed V3-04V3c4c2 completion minted by the
unchanged predecessor chain, loaded file-direct from the focused c4c2
suite (which itself loads the c4c1/c4b3b/c4b2/c4b1 suites). The
mandatory acceptance matrix is covered end to end: the genuine
multi-unit original and reconciled accepted scenes encode the four
canonical payload pairs and validate one complete detached batch with
replay-stable byte vectors, exact descriptor-order membership, and
row-order independence; every digest/byte mismatch, every noncanonical
JSON/Unicode/duplicate-key/NaN/unknown-version/unknown-key shape, and
every missing, extra, duplicated, or cross-wired row returns ``None``;
source checkpoint metadata, nested unit/output, embedded-handle, and
adjacent-metadata-only tampering, child snapshot initial-state and
redundant-field drift, envelope snapshot/input/policy-record drift,
and the bool/numeric/UTC edges all fail closed; structurally coherent
caller-provided times, attempts, policy markers, and input references
never produce a job, a row write, or any policy authority while every
durable table count stays unchanged; the genuine-source entry rejects
every forged, subclassed, copied, replaced, serialized, reflectively
mutated, reused-capability, or zero-write completion with fixed
value-free suppressed-chaining errors; and the closed source/import/
API guards prove zero IO, no repository/store/transition surface, no
scheduler/Agent/runtime call, and no production call site. No child
``DomainJob`` is registered, no binding row is inserted, and no
provider, network, process, credential, V2, or ``data/`` surface is
ever touched.
"""

import ast
import copy
import dataclasses
import hashlib
import importlib.util
import inspect
import json
import pickle
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import trader.application.sidecar_child_binding_evidence as codec_module
from trader.application import (
    SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA,
    SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA,
    SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA,
    SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION,
    SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
    SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA,
    SidecarChildBindingCanonicalPayload,
    SidecarChildBindingEvidenceRejection,
    SidecarChildBindingEvidenceStructure,
    SidecarChildBindingRowStructure,
    encode_sidecar_child_binding_envelope,
    encode_sidecar_child_binding_source_payload,
    encode_sidecar_child_input_payload,
    encode_sidecar_child_job_snapshot,
    project_sidecar_child_job_specs,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_binding_evidence import (
    _decode_canonical_object,
    _decode_iso_utc,
)
from trader.jobs import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.jobs.errors import ErrorClass, ErrorClassification, ErrorScope
from trader.persistence import CandidateStore

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_binding_evidence_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4c1 = c4c2.c4c1
c4b1 = c4c1.c4b1

REPO_ROOT = Path(__file__).resolve().parents[1]
HOSTILE_HANDLE = "s3cr3t-HOSTILE-handle-SENTINEL-zzz"
HOSTILE_MUTATION = "HOSTILE-mutated-SENTINEL-qqq"
HOSTILE_POLICY = "attacker-chosen-policy-SENTINEL-☠"
DEFAULT_INPUT_REF = "runs/run-dr-1/research/.staging/unit-input.json"
POLICY_CONTRACT = "future.child-binding.envelope.policy"
POLICY_CONTRACT_VERSION = 1
CREATED_AT = datetime(2026, 10, 13, 8, 30, tzinfo=UTC)
SCHEDULED_AT = CREATED_AT + timedelta(minutes=10)
DEADLINE_AT = CREATED_AT + timedelta(hours=6)
TERMINAL_ERROR = ErrorClassification(
    error_class=ErrorClass.DETERMINISTIC, error_scope=ErrorScope.OCCURRENCE
)

#: Every durable table the genuine scene can touch; the no-write proof
#: counts them all before and after encoding and validation.
_DURABLE_TABLES = (
    "jobs",
    "job_transition_events",
    "job_due_selections",
    "daily_review_sidecar_occurrences",
    "daily_review_sidecar_checkpoints",
    "daily_review_sidecar_prepare_manifests",
    "daily_review_sidecar_spawn_attempt_requests",
    "daily_review_sidecar_spawn_provider_attempts",
    "daily_review_sidecar_spawn_provider_outcomes",
    "daily_review_sidecar_spawn_provider_reconciliations",
    "daily_review_sidecar_child_job_bindings",
)


# -- scene and evidence plumbing -------------------------------------------------------


def _committed(scene):
    """One genuine committed completion and its accepted inventory."""

    inventory = c4c2._accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result, inventory


def _committed_reconciled(scene):
    """One genuine committed completion over reconciled proofs."""

    inventory = c4c2._reconciled_accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result, inventory


def _canonical_json(value) -> bytes:
    """The exact codec canonical profile, for crafting drifted bytes."""

    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _initial_snapshot(
    spec,
    *,
    input_hash: str,
    input_ref: str = DEFAULT_INPUT_REF,
    max_attempts: int = 3,
    created_at: datetime = CREATED_AT,
    scheduled_at: datetime = SCHEDULED_AT,
    deadline_at: datetime = DEADLINE_AT,
    identity: JobIdentity | None = None,
):
    """One valid initial scheduled snapshot value for one unit.

    Deliberately detached sample evidence: its times, attempt bound,
    and input reference are caller-chosen plain data this codec never
    authorizes.
    """

    return DomainJob(
        identity=identity if identity is not None else spec.job_identity,
        status=JobStatus.SCHEDULED,
        scheduled_at=scheduled_at,
        deadline_at=deadline_at,
        attempt_count=0,
        max_attempts=max_attempts,
        input_ref=input_ref,
        input_hash=input_hash,
        created_at=created_at,
    )


def _row_for(spec, job, source, input_ev, snapshot_ev, envelope_ev, batch: int):
    """One complete detached row-like value of the d3a 42 columns."""

    return {
        "binding_id": f"binding-{spec.unit.ordinal}",
        "binding_schema_version": SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
        "occurrence_id": spec.occurrence_id,
        "source_checkpoint_id": spec.checkpoint.checkpoint_id,
        "source_checkpoint_sequence": spec.checkpoint.sequence,
        "source_checkpoint_phase": spec.checkpoint.phase.value,
        "source_checkpoint_kind": spec.checkpoint.kind.value,
        "source_checkpoint_fingerprint": spec.checkpoint.semantic_fingerprint,
        "child_job_id": spec.job_identity.job_id,
        "parent_job_id": spec.parent_job_identity.job_id,
        "parent_job_fingerprint": spec.parent_job_fingerprint,
        "descriptor_contract_version": spec.descriptor_contract_version,
        "descriptor_id": spec.descriptor_id,
        "descriptor_fingerprint": spec.descriptor_fingerprint,
        "inventory_contract_version": spec.inventory_contract_version,
        "inventory_id": spec.inventory_id,
        "inventory_fingerprint": spec.inventory_fingerprint,
        "spec_contract_version": spec.spec_contract_version,
        "spec_id": spec.spec_id,
        "spec_fingerprint": spec.spec_fingerprint,
        "unit_id": spec.unit.unit_id,
        "unit_ordinal": spec.unit.ordinal,
        "unit_fingerprint": spec.unit.unit_fingerprint,
        "proof_id": spec.proof_id,
        "proof_fingerprint": spec.proof_fingerprint,
        "accepted_external_handle": spec.accepted_external_handle,
        "batch_unit_count": batch,
        "source_payload": source.payload,
        "source_payload_sha256": source.sha256,
        "envelope_payload": envelope_ev.payload,
        "envelope_fingerprint": envelope_ev.sha256,
        "child_job_snapshot": snapshot_ev.payload,
        "child_job_fingerprint": snapshot_ev.sha256,
        "child_created_at": job.created_at.isoformat(),
        "child_scheduled_at": job.scheduled_at.isoformat(),
        "child_deadline_at": job.deadline_at.isoformat(),
        "child_max_attempts": job.max_attempts,
        "child_input_ref": job.input_ref,
        "child_input_hash": job.input_hash,
        "child_input_payload": input_ev.payload,
        "child_input_payload_sha256": input_ev.sha256,
        "registered_at": (CREATED_AT + timedelta(seconds=1)).isoformat(),
    }


def _sample_rows(
    completion,
    *,
    policy: str = POLICY_CONTRACT,
    policy_version: int = POLICY_CONTRACT_VERSION,
    **job_overrides,
):
    """One complete valid detached batch for a genuine completion."""

    specs = project_sidecar_child_job_specs(completion)
    source = encode_sidecar_child_binding_source_payload(completion)
    rows = []
    for spec in specs:
        input_ev = encode_sidecar_child_input_payload(spec)
        job = _initial_snapshot(spec, input_hash=input_ev.sha256, **job_overrides)
        snapshot_ev = encode_sidecar_child_job_snapshot(job)
        envelope_ev = encode_sidecar_child_binding_envelope(
            spec, job, policy, policy_version, input_ev.sha256
        )
        rows.append(_row_for(spec, job, source, input_ev, snapshot_ev, envelope_ev, 0))
    filled = []
    for row in rows:
        row["batch_unit_count"] = len(rows)
        filled.append(row)
    return specs, filled


def _swap_snapshot(rows, index, spec, job):
    """Rebuild one row's snapshot and envelope over a drifted job.

    The row's redundant scalar columns stay untouched, so the drift is
    exactly the value the snapshot bytes now carry.
    """

    row = rows[index]
    snapshot_ev = encode_sidecar_child_job_snapshot(job)
    envelope_ev = encode_sidecar_child_binding_envelope(
        spec,
        job,
        POLICY_CONTRACT,
        POLICY_CONTRACT_VERSION,
        row["child_input_payload_sha256"],
    )
    row["child_job_snapshot"] = snapshot_ev.payload
    row["child_job_fingerprint"] = snapshot_ev.sha256
    row["envelope_payload"] = envelope_ev.payload
    row["envelope_fingerprint"] = envelope_ev.sha256


def _reblob(row, key, digest_key, blob):
    """Replace one BLOB and keep its digest column internally
    consistent, so only the targeted proof can reject."""

    row[key] = blob
    row[digest_key] = _digest(blob)


def _redigest_source_rows(rows, blob):
    for row in rows:
        _reblob(row, "source_payload", "source_payload_sha256", blob)


class _StrSub(str):
    """An equal-content exact-type impostor scalar."""


# --  1. genuine scenes encode and validate --------------------------------------------


def test_multi_unit_original_scene_validates_one_complete_batch(tmp_path):
    with c4b1._attempt_scene(tmp_path, "happy.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _sample_rows(completion)
        assert len(specs) == len(rows) == 4
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        assert type(structure) is SidecarChildBindingEvidenceStructure
        assert structure.codec_contract_version == (
            SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
        )
        assert structure.occurrence_id == "occ-dr-1"
        assert structure.batch_unit_count == 4
        assert [row.unit_ordinal for row in structure.rows] == [1, 2, 3, 4]
        for structure_row, spec in zip(structure.rows, specs):
            assert type(structure_row) is SidecarChildBindingRowStructure
            assert structure_row.unit_id == spec.unit.unit_id
            assert structure_row.spec_id == spec.spec_id
            assert structure_row.child_job_id == spec.job_identity.job_id
            assert structure_row.child_input_ref == DEFAULT_INPUT_REF
            assert structure_row.child_input_hash == (
                hashlib.sha256(
                    encode_sidecar_child_input_payload(spec).payload
                ).hexdigest()
            )
            assert structure_row.child_max_attempts == 3
            assert structure_row.policy_contract == POLICY_CONTRACT
            assert structure_row.policy_contract_version == 1
            assert structure_row.child_created_at == CREATED_AT.isoformat()


def test_reconciled_accepted_scene_validates_the_same_shape(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion, inventory = _committed_reconciled(scene)
        assert all(proof.reconciliation_history != () for proof in inventory.proofs)
        _, rows = _sample_rows(completion)
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        assert structure is not None and structure.batch_unit_count == 4


def test_exact_descriptor_cardinality_follows_the_unit_set(tmp_path):
    with c4b1._attempt_scene(tmp_path, "single.db", two_work_items=False) as scene:
        inventory = c4c1._verify(
            scene.repository,
            scene.spawn_result,
            c4c1._accepted_inventory_proofs(scene, count=2),
        )
        completion = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert completion.disposition is c4c2.COMMITTED
        specs, rows = _sample_rows(completion)
        assert [spec.unit.ordinal for spec in specs] == [1, 2]
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        assert [row.unit_ordinal for row in structure.rows] == [1, 2]


def test_row_order_is_irrelevant_and_result_stays_ordinal(tmp_path):
    with c4b1._attempt_scene(tmp_path, "order.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        shuffled = [rows[2], rows[0], rows[3], rows[1]]
        structure = validate_sidecar_child_binding_evidence_rows(completion, shuffled)
        assert [row.unit_ordinal for row in structure.rows] == [1, 2, 3, 4]


def test_optional_binding_id_and_registered_at_may_be_absent(tmp_path):
    with c4b1._attempt_scene(tmp_path, "optional.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        for row in rows:
            del row["binding_id"]
            del row["registered_at"]
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        assert structure is not None


def test_replay_of_the_same_completion_is_byte_stable(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replay.db") as scene:
        completion, _ = _committed(scene)
        first = encode_sidecar_child_binding_source_payload(completion)
        second = encode_sidecar_child_binding_source_payload(completion)
        assert first == second
        assert first.payload == second.payload
        assert first.sha256 == second.sha256
        assert first is not second
        _, rows_first = _sample_rows(completion)
        _, rows_second = _sample_rows(completion)
        structure_a = validate_sidecar_child_binding_evidence_rows(
            completion, rows_first
        )
        structure_b = validate_sidecar_child_binding_evidence_rows(
            completion, rows_second
        )
        assert structure_a == structure_b
        assert copy.deepcopy(structure_a) == structure_a
        assert pickle.loads(pickle.dumps(structure_a)) == structure_a


def test_different_durable_scenes_never_alias_source_bytes(tmp_path):
    with c4b1._attempt_scene(tmp_path, "scene-a.db") as scene_a:
        first, _ = _committed(scene_a)
    with c4b1._attempt_scene(tmp_path, "scene-b.db") as scene_b:
        second, _ = _committed(scene_b)
    payload_a = encode_sidecar_child_binding_source_payload(first)
    payload_b = encode_sidecar_child_binding_source_payload(second)
    assert payload_a.payload != payload_b.payload
    assert payload_a.sha256 != payload_b.sha256
    # Rows minted against one genuine source never validate against a
    # different genuine completion.
    _, rows_a = _sample_rows(first)
    assert validate_sidecar_child_binding_evidence_rows(second, rows_a) is None


def test_canonical_bytes_follow_the_frozen_profile(tmp_path):
    with c4b1._attempt_scene(tmp_path, "profile.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        for blob in (
            encode_sidecar_child_binding_source_payload(completion).payload,
            rows[0]["child_input_payload"],
            rows[0]["child_job_snapshot"],
            rows[0]["envelope_payload"],
        ):
            assert not blob.startswith(b"\xef\xbb\xbf")
            text = blob.decode("utf-8")
            assert text == text.strip()
            assert ", " not in text and '": ' not in text
            decoded = json.loads(text)
            assert _canonical_json(decoded) == blob
            # The decoded insertion order is already key-sorted at
            # every object level.
            assert json.dumps(decoded, sort_keys=True, separators=(",", ":")) == (
                json.dumps(decoded, sort_keys=False, separators=(",", ":"))
            )


def test_the_four_payload_markers_are_distinct_and_versioned():
    schemas = {
        SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA,
        SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA,
        SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA,
        SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA,
    }
    assert len(schemas) == 4
    for schema in schemas:
        assert schema.startswith("v3.daily-review-sidecar.child-binding.")
        assert schema.endswith(".v1")
    assert SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION == 1
    assert SIDECAR_CHILD_BINDING_SCHEMA_VERSION == 1


# --  2. every digest and byte mismatch fails closed -----------------------------------


@pytest.mark.parametrize(
    "key,digest_key",
    [
        ("source_payload", "source_payload_sha256"),
        ("child_input_payload", "child_input_payload_sha256"),
        ("child_job_snapshot", "child_job_fingerprint"),
        ("envelope_payload", "envelope_fingerprint"),
    ],
)
def test_every_payload_byte_mismatch_returns_none(tmp_path, key, digest_key):
    with c4b1._attempt_scene(tmp_path, "bytes.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        blob = bytearray(rows[0][key])
        blob[-1] ^= 0x01
        _reblob(rows[0], key, digest_key, bytes(blob))
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


@pytest.mark.parametrize(
    "key,digest_key",
    [
        ("source_payload", "source_payload_sha256"),
        ("child_input_payload", "child_input_payload_sha256"),
        ("child_job_snapshot", "child_job_fingerprint"),
        ("envelope_payload", "envelope_fingerprint"),
    ],
)
def test_every_digest_column_mismatch_returns_none(tmp_path, key, digest_key):
    with c4b1._attempt_scene(tmp_path, "digest.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        rows[0][digest_key] = "0" * 64
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_input_hash_column_drift_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hash.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        rows[0]["child_input_hash"] = "0" * 64
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_divergent_source_bytes_across_rows_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "diverge.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        blob = bytearray(rows[0]["source_payload"])
        blob[-1] ^= 0x01
        _reblob(rows[0], "source_payload", "source_payload_sha256", bytes(blob))
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


# --  3. noncanonical and malformed bytes fail closed ----------------------------------


def _snapshot_variants(canonical: bytes) -> dict:
    """Noncanonical snapshot byte variants with consistent digests."""

    decoded = json.loads(canonical.decode("utf-8"))
    variants = {}
    # Unsorted keys (reversed insertion order, sort disabled).
    variants["unsorted_keys"] = json.dumps(
        dict(reversed(list(decoded.items()))),
        sort_keys=False,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    # Insignificant whitespace and a trailing newline.
    variants["spaced"] = (json.dumps(decoded, separators=(", ", ": ")) + "\n").encode(
        "utf-8"
    )
    # Escaped-Unicode re-encoding of non-ascii text.
    variants["ascii_escaped"] = json.dumps(
        {**decoded, "input_ref": "runs/événement.json"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")
    # Leading whitespace and BOM.
    variants["leading_space"] = b" " + canonical
    variants["bom"] = b"\xef\xbb\xbf" + canonical
    # Unknown version and unknown schema marker.
    variants["unknown_version"] = _canonical_json(
        {**decoded, "codec_contract_version": 2}
    )
    variants["unknown_schema"] = _canonical_json(
        {**decoded, "$schema": "v3.daily-review-sidecar.foreign.v9"}
    )
    # Missing and unknown keys.
    without_runtime = dict(decoded)
    without_runtime.pop("runtime_ref")
    variants["missing_key"] = _canonical_json(without_runtime)
    variants["unknown_key"] = _canonical_json({**decoded, "extra": 1})
    # Bool-as-int and float-as-int counters.
    variants["bool_attempt"] = _canonical_json({**decoded, "attempt_count": True})
    variants["float_attempt"] = _canonical_json({**decoded, "attempt_count": 0.0})
    # Non-UTC and non-canonical instant spellings.
    created = datetime.fromisoformat(decoded["created_at"])
    variants["offset_instant"] = _canonical_json(
        {**decoded, "created_at": created.isoformat().replace("+00:00", "+08:00")}
    )
    variants["zulu_instant"] = _canonical_json(
        {**decoded, "created_at": created.isoformat().replace("+00:00", "Z")}
    )
    variants["naive_instant"] = _canonical_json(
        {**decoded, "created_at": created.isoformat().replace("+00:00", "")}
    )
    variants["microsecond_drift"] = _canonical_json(
        {**decoded, "created_at": (created + timedelta(microseconds=1)).isoformat()}
    )
    return variants


def test_noncanonical_snapshot_variants_all_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "noncanonical.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        for name, blob in _snapshot_variants(rows[0]["child_job_snapshot"]).items():
            drifted = copy.deepcopy(rows)
            _reblob(drifted[0], "child_job_snapshot", "child_job_fingerprint", blob)
            assert (
                validate_sidecar_child_binding_evidence_rows(completion, drifted)
                is None
            ), name


def test_duplicate_keys_nan_infinity_and_surrogates_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "raw.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        raw_variants = {
            "duplicate_keys": b'{"$schema":"x","$schema":"x"}',
            "nan": b'{"x":NaN}',
            "infinity": b'{"x":Infinity}',
            "negative_infinity": b'{"x":-Infinity}',
            "unpaired_surrogate": b'{"x":"\\ud800"}',
            "trailing_zero": rows[0]["child_job_snapshot"] + b"\x00",
            "non_utf8": b"\xff\xfe{}",
            "not_an_object": b"[]",
            "empty": b"",
        }
        for name, blob in raw_variants.items():
            drifted = copy.deepcopy(rows)
            _reblob(drifted[0], "child_job_snapshot", "child_job_fingerprint", blob)
            assert (
                validate_sidecar_child_binding_evidence_rows(completion, drifted)
                is None
            ), name


def test_oversized_and_unbounded_structures_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "oversize.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        drifted = copy.deepcopy(rows)
        oversized = _canonical_json({"input_ref": "a" * 2_000_000})
        _reblob(drifted[0], "child_job_snapshot", "child_job_fingerprint", oversized)
        assert validate_sidecar_child_binding_evidence_rows(completion, drifted) is None
    # The byte and structure fences reject directly as well.
    assert _decode_canonical_object(b"a" * 2_000_000) is None
    assert _decode_canonical_object(b"[" * 50 + b"]" * 50) is None
    assert _decode_canonical_object(b'"scalar"') is None


def test_canonical_decoder_accepts_only_exact_round_trips(tmp_path):
    with c4b1._attempt_scene(tmp_path, "decoder.db") as scene:
        completion, _ = _committed(scene)
        source = encode_sidecar_child_binding_source_payload(completion)
        assert _decode_canonical_object(source.payload) is not None
    assert _decode_canonical_object(_canonical_json({"a": 1})) == {"a": 1}
    assert _decode_canonical_object(_canonical_json(["a"])) is None
    assert _decode_canonical_object(None) is None
    assert _decode_canonical_object("text") is None


def test_iso_utc_decoder_accepts_only_canonical_utc():
    assert _decode_iso_utc("2026-10-13T08:30:00+00:00") == datetime(
        2026, 10, 13, 8, 30, tzinfo=UTC
    )
    assert _decode_iso_utc("2026-10-13T08:30:00.000001+00:00") == datetime(
        2026, 10, 13, 8, 30, 0, 1, tzinfo=UTC
    )
    for rejected in (
        "2026-10-13T08:30:00Z",
        "2026-10-13T08:30:00",
        "2026-10-13T08:30:00+08:00",
        "20261013T083000+0000",
        "2026-10-13",
        "",
        5,
        None,
        "2026-10-13T08:30:00+00:00 ",
    ):
        assert _decode_iso_utc(rejected) is None, rejected


# --  4. row-set shape failures --------------------------------------------------------


def test_missing_row_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "missing.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        assert validate_sidecar_child_binding_evidence_rows(completion, rows[:3]) is (
            None
        )


def test_extra_and_duplicate_rows_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "extra.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        duplicate = copy.deepcopy(rows[0])
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, rows + [duplicate])
            is None
        )
        foreign = copy.deepcopy(rows[3])
        foreign.update({"unit_ordinal": 5, "unit_id": "unit-foreign"})
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, rows + [foreign])
            is None
        )


@pytest.mark.parametrize(
    "column,value",
    [
        ("unit_id", "unit-foreign"),
        ("unit_ordinal", 2),
        ("spec_id", "drscjs_" + "0" * 64),
        ("spec_fingerprint", "0" * 64),
        ("child_job_id", "drscjj_" + "0" * 64),
        ("proof_id", "drssepp_" + "0" * 64),
        ("proof_fingerprint", "0" * 64),
        ("accepted_external_handle", "cross-wired-handle"),
        ("occurrence_id", "occ-dr-2"),
        ("parent_job_id", "job-foreign"),
        ("parent_job_fingerprint", "0" * 64),
        ("descriptor_id", "drssd_" + "0" * 64),
        ("descriptor_fingerprint", "0" * 64),
        ("inventory_id", "drssti_" + "0" * 64),
        ("inventory_fingerprint", "0" * 64),
        ("source_checkpoint_id", "drsc_" + "0" * 64),
        ("source_checkpoint_fingerprint", "0" * 64),
        ("source_checkpoint_phase", "collect"),
        ("source_checkpoint_kind", "started"),
        ("unit_fingerprint", "0" * 64),
    ],
)
def test_cross_wired_redundant_columns_return_none(tmp_path, column, value):
    with c4b1._attempt_scene(tmp_path, "crosswire.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        rows[0][column] = value
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


@pytest.mark.parametrize(
    "column,value",
    [
        ("source_checkpoint_sequence", 3),
        ("source_checkpoint_sequence", True),
        ("binding_schema_version", 2),
        ("batch_unit_count", 3),
        ("batch_unit_count", True),
        ("unit_ordinal", True),
        ("child_max_attempts", True),
        ("descriptor_contract_version", True),
    ],
)
def test_drifted_integer_fences_return_none(tmp_path, column, value):
    with c4b1._attempt_scene(tmp_path, "fences.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        rows[0][column] = value
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_unknown_and_missing_row_keys_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "keys.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        unknown = copy.deepcopy(rows)
        unknown[0]["child_registration_id"] = "forbidden"
        assert validate_sidecar_child_binding_evidence_rows(completion, unknown) is (
            None
        )
        missing = copy.deepcopy(rows)
        del missing[0]["envelope_fingerprint"]
        assert validate_sidecar_child_binding_evidence_rows(completion, missing) is (
            None
        )


def test_impostor_row_scalars_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "impostor.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        for column in (
            "occurrence_id",
            "accepted_external_handle",
            "child_input_ref",
            "source_payload_sha256",
            "unit_ordinal",
            "child_max_attempts",
            "source_payload",
            "binding_id",
        ):
            drifted = copy.deepcopy(rows)
            drifted[0][column] = _StrSub(drifted[0][column])
            assert (
                validate_sidecar_child_binding_evidence_rows(completion, drifted)
                is None
            ), column


def test_bad_optional_shapes_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "optional-shape.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        for column in ("binding_id", "registered_at"):
            for value in ("", "   ", 5, None):
                drifted = copy.deepcopy(rows)
                drifted[0][column] = value
                assert (
                    validate_sidecar_child_binding_evidence_rows(completion, drifted)
                    is None
                ), (column, value)


# --  5. source payload tampering ------------------------------------------------------


def test_source_checkpoint_metadata_tampering_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "meta.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        source = encode_sidecar_child_binding_source_payload(completion)
        decoded = json.loads(source.payload.decode("utf-8"))
        drifted_time = datetime.fromisoformat(
            decoded["spawn_completion_checkpoint"]["recorded_at"]
        ) + timedelta(microseconds=1)
        decoded["spawn_completion_checkpoint"]["recorded_at"] = drifted_time.isoformat()
        _redigest_source_rows(rows, _canonical_json(decoded))
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_nested_unit_output_tampering_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "nested.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        source = encode_sidecar_child_binding_source_payload(completion)
        decoded = json.loads(source.payload.decode("utf-8"))
        decoded["units"][0]["unit"]["outputs"][0]["output_schema_sha256"] = "9" * 64
        _redigest_source_rows(rows, _canonical_json(decoded))
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_source_subset_and_altered_handle_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "subset.db") as scene:
        completion, _ = _committed(scene)
        source = encode_sidecar_child_binding_source_payload(completion)
        decoded = json.loads(source.payload.decode("utf-8"))
        _, rows = _sample_rows(completion)
        subset = {**decoded, "units": decoded["units"][:3]}
        _redigest_source_rows(rows, _canonical_json(subset))
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None
        _, rows = _sample_rows(completion)
        decoded["units"][0]["accepted_external_handle"] = HOSTILE_MUTATION
        _redigest_source_rows(rows, _canonical_json(decoded))
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


# --  6. input payload tampering -------------------------------------------------------


def _rebuild_row_over_input_blob(rows, index, spec, blob):
    """Rebind one row's whole input evidence over drifted input bytes.

    Every digest and dependent payload is rebuilt consistently, so the
    only drift is inside the input payload bytes themselves.
    """

    row = rows[index]
    digest = _digest(blob)
    job = _initial_snapshot(spec, input_hash=digest)
    snapshot_ev = encode_sidecar_child_job_snapshot(job)
    envelope_ev = encode_sidecar_child_binding_envelope(
        spec, job, POLICY_CONTRACT, POLICY_CONTRACT_VERSION, digest
    )
    row["child_input_payload"] = blob
    row["child_input_payload_sha256"] = digest
    row["child_input_hash"] = digest
    row["child_job_snapshot"] = snapshot_ev.payload
    row["child_job_fingerprint"] = snapshot_ev.sha256
    row["envelope_payload"] = envelope_ev.payload
    row["envelope_fingerprint"] = envelope_ev.sha256


def test_handle_only_in_adjacent_metadata_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "adjacent.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _sample_rows(completion)
        parsed = json.loads(rows[0]["child_input_payload"].decode("utf-8"))
        del parsed["accepted_external_handle"]
        _rebuild_row_over_input_blob(rows, 0, specs[0], _canonical_json(parsed))
        # The adjacent handle column still carries the genuine handle;
        # only the embedded scalar is gone.
        assert rows[0]["accepted_external_handle"] == (
            specs[0].accepted_external_handle
        )
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_altered_embedded_handle_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "handle.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _sample_rows(completion)
        parsed = json.loads(rows[0]["child_input_payload"].decode("utf-8"))
        parsed["accepted_external_handle"] = HOSTILE_MUTATION
        _rebuild_row_over_input_blob(rows, 0, specs[0], _canonical_json(parsed))
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_cross_wired_input_payload_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "swap.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        for column in (
            "child_input_payload",
            "child_input_payload_sha256",
            "child_input_hash",
        ):
            rows[0][column], rows[1][column] = rows[1][column], rows[0][column]
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


# --  7. child snapshot initial-state and redundant-field drift ------------------------


def test_snapshot_value_drift_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "snapshot.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _sample_rows(completion)
        input_ev = encode_sidecar_child_input_payload(specs[0])
        # Each drifted snapshot rebinds its own envelope while the row
        # columns stay untouched, so the row/snapshot agreement proof
        # is exactly what fails.
        drifted_jobs = [
            # attempt_count leaves its required initial value 0.
            dataclasses.replace(
                _initial_snapshot(specs[0], input_hash=input_ev.sha256),
                attempt_count=1,
            ),
            # The attempt bound disagrees with the row column.
            dataclasses.replace(
                _initial_snapshot(specs[0], input_hash=input_ev.sha256),
                max_attempts=5,
            ),
            # The input reference disagrees with the row column.
            dataclasses.replace(
                _initial_snapshot(specs[0], input_hash=input_ev.sha256),
                input_ref="runs/attacker/other.json",
            ),
            # The input hash disagrees with the input BLOB digest.
            _initial_snapshot(specs[0], input_hash="0" * 64),
        ]
        for job in drifted_jobs:
            _swap_snapshot(rows, 0, specs[0], job)
            assert (
                validate_sidecar_child_binding_evidence_rows(completion, rows) is None
            )


def test_non_initial_snapshot_states_return_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "states.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _sample_rows(completion)
        base = _initial_snapshot(
            specs[0],
            input_hash=encode_sidecar_child_input_payload(specs[0]).sha256,
        )
        lease = {
            "lease_owner": "owner-drift",
            "claim_token": "claim-drift",
            "lease_until": SCHEDULED_AT + timedelta(hours=1),
        }
        drifted_states = [
            # CLAIMED adds an active lease.
            dataclasses.replace(base, status=JobStatus.CLAIMED, **lease),
            # RUNNING adds the lease and started_at.
            dataclasses.replace(
                base,
                status=JobStatus.RUNNING,
                started_at=SCHEDULED_AT + timedelta(minutes=1),
                **lease,
            ),
            # COMPLETED adds output and completion evidence.
            dataclasses.replace(
                base,
                status=JobStatus.COMPLETED,
                output_ref="runs/drift/output.json",
                output_hash="1" * 64,
                completed_at=DEADLINE_AT,
            ),
            # FAILED adds terminal error and completion evidence.
            dataclasses.replace(
                base,
                status=JobStatus.FAILED,
                error_classification=TERMINAL_ERROR,
                completed_at=DEADLINE_AT,
            ),
            # runtime_ref stays forbidden initial evidence here even
            # though V3-02 itself permits it on SCHEDULED.
            dataclasses.replace(base, runtime_ref="runtime-drift"),
        ]
        for job in drifted_states:
            _swap_snapshot(rows, 0, specs[0], job)
            assert (
                validate_sidecar_child_binding_evidence_rows(completion, rows) is None
            )


def test_foreign_identity_snapshot_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "identity.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _sample_rows(completion)
        input_ev = encode_sidecar_child_input_payload(specs[0])
        foreign = JobIdentity(
            job_id="job-foreign",
            job_type="t2.research",
            subject_type=JobSubjectType.CANDIDATE,
            subject_id="candidate-foreign",
            idempotency_key="idem-foreign",
        )
        job = _initial_snapshot(specs[0], input_hash=input_ev.sha256, identity=foreign)
        _swap_snapshot(rows, 0, specs[0], job)
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_snapshot_redundant_column_drift_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "columns.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        rows[0]["child_created_at"] = (CREATED_AT + timedelta(seconds=1)).isoformat()
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        rows[0]["child_max_attempts"] = 4
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        rows[0]["child_input_ref"] = "runs/drifted/other.json"
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


# --  8. envelope drift ----------------------------------------------------------------


def test_envelope_snapshot_drift_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "envelope-snapshot.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _sample_rows(completion)
        input_ev = encode_sidecar_child_input_payload(specs[0])
        drifted_job = _initial_snapshot(
            specs[0],
            input_hash=input_ev.sha256,
            max_attempts=7,
        )
        envelope_ev = encode_sidecar_child_binding_envelope(
            specs[0],
            drifted_job,
            POLICY_CONTRACT,
            POLICY_CONTRACT_VERSION,
            rows[0]["child_input_payload_sha256"],
        )
        rows[0]["envelope_payload"] = envelope_ev.payload
        rows[0]["envelope_fingerprint"] = envelope_ev.sha256
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


@pytest.mark.parametrize(
    "mutation",
    [
        lambda parsed: parsed.update({"child_input_ref": "runs/envelope/drift.json"}),
        lambda parsed: parsed.update({"child_input_hash": "0" * 64}),
        lambda parsed: parsed.update({"child_input_payload_sha256": "0" * 64}),
        lambda parsed: parsed.update({"child_max_attempts": 9}),
        lambda parsed: parsed.update({"child_created_at": "2020-01-01T00:00:00+00:00"}),
        lambda parsed: parsed.update({"policy_contract": ""}),
        lambda parsed: parsed.update({"policy_contract": "x" * 300}),
        lambda parsed: parsed.update({"policy_contract_version": 0}),
        lambda parsed: parsed.update({"policy_contract_version": True}),
        lambda parsed: parsed["correlation"].update({"unit_ordinal": 2}),
        lambda parsed: parsed["correlation"].update(
            {"accepted_external_handle": HOSTILE_MUTATION}
        ),
        lambda parsed: parsed["correlation"].update({"spec_id": "drscjs_" + "0" * 64}),
        lambda parsed: parsed["correlation"].update({"child_job_id": "job-foreign"}),
        lambda parsed: parsed.update({"unknown_envelope_key": 1}),
    ],
)
def test_envelope_record_drift_returns_none(tmp_path, mutation):
    with c4b1._attempt_scene(tmp_path, "envelope.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        rows = copy.deepcopy(rows)
        parsed = json.loads(rows[0]["envelope_payload"].decode("utf-8"))
        mutation(parsed)
        _reblob(
            rows[0],
            "envelope_payload",
            "envelope_fingerprint",
            _canonical_json(parsed),
        )
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


def test_arbitrary_policy_markers_stay_untrusted_shape_only(tmp_path):
    with c4b1._attempt_scene(tmp_path, "policy.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion, policy=HOSTILE_POLICY)
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        # A structurally coherent caller-chosen marker validates as
        # plain untrusted data — and grants nothing (proven below).
        assert structure is not None
        assert all(row.policy_contract == HOSTILE_POLICY for row in structure.rows)


# --  9. coherent caller data grants no authority --------------------------------------


@pytest.mark.v3_characterization
def test_coherent_caller_data_writes_nothing_and_creates_no_job(tmp_path):
    with c4b1._attempt_scene(tmp_path, "authority.db") as scene:
        completion, _ = _committed(scene)
        path = scene.store.path
        before = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        attacker_times = {
            "created_at": datetime(2030, 1, 2, 3, 4, tzinfo=UTC),
            "scheduled_at": datetime(2030, 1, 2, 3, 5, tzinfo=UTC),
            "deadline_at": datetime(2030, 1, 2, 9, 5, tzinfo=UTC),
        }
        _, rows = _sample_rows(
            completion,
            policy=HOSTILE_POLICY,
            input_ref="runs/attacker/chosen/input.json",
            max_attempts=99,
            **attacker_times,
        )
        encode_sidecar_child_binding_source_payload(completion)
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        assert structure is not None
        assert all(row.child_max_attempts == 99 for row in structure.rows)
        assert all(
            row.child_input_ref == "runs/attacker/chosen/input.json"
            for row in structure.rows
        )
        assert all(row.policy_contract == HOSTILE_POLICY for row in structure.rows)
        after = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        assert after == before
        assert after["daily_review_sidecar_child_job_bindings"] == 0
        # The plain structural result carries no job, capability, or
        # write surface: only scalar facts of the supplied evidence.
        for row_structure in structure.rows:
            names = {field.name for field in dataclasses.fields(row_structure)}
            assert names == {
                "unit_ordinal",
                "unit_id",
                "spec_id",
                "child_job_id",
                "child_input_ref",
                "child_input_hash",
                "child_max_attempts",
                "child_created_at",
                "child_scheduled_at",
                "child_deadline_at",
                "policy_contract",
                "policy_contract_version",
            }
            for value in dataclasses.astuple(row_structure):
                assert not isinstance(value, DomainJob)


def test_validation_and_encoding_perform_no_io_or_port_calls():
    assert list(
        inspect.signature(validate_sidecar_child_binding_evidence_rows).parameters
    ) == ["completion", "rows"]
    assert list(
        inspect.signature(encode_sidecar_child_binding_source_payload).parameters
    ) == ["completion"]
    assert list(inspect.signature(encode_sidecar_child_input_payload).parameters) == [
        "spec"
    ]
    assert list(inspect.signature(encode_sidecar_child_job_snapshot).parameters) == [
        "job"
    ]
    assert list(
        inspect.signature(encode_sidecar_child_binding_envelope).parameters
    ) == [
        "spec",
        "snapshot",
        "policy_contract",
        "policy_contract_version",
        "child_input_payload_sha256",
    ]


# -- 9b. R1 adversarial container and nested-value regressions -------------------------


class _HostileRowDict(dict):
    """A dict subclass whose item access raises a hostile sentinel."""

    def __getitem__(self, key):
        raise RuntimeError(HOSTILE_MUTATION)


class _HostileRowsList(list):
    """A list subclass whose iteration raises a hostile sentinel."""

    def __iter__(self):
        raise RuntimeError(HOSTILE_MUTATION)


class _HostileKey:
    """A hashable key object whose equality raises a hostile sentinel."""

    def __hash__(self):
        return 1

    def __eq__(self, other):
        raise RuntimeError(HOSTILE_MUTATION)


class _HostileValue:
    """A value object whose comparisons raise a hostile sentinel."""

    def __eq__(self, other):
        raise RuntimeError(HOSTILE_MUTATION)

    def __ne__(self, other):
        raise RuntimeError(HOSTILE_MUTATION)


def test_hostile_row_containers_reject_without_leaking(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-rows.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        for bad_rows in (
            [_HostileRowDict(rows[0])] + rows[1:],
            [_HostileRowDict(row) for row in rows],
            _HostileRowsList(rows),
            iter(rows),
            (row for row in rows),
            {"binding_id": "x"},
            "rows",
            5,
            None,
        ):
            with pytest.raises(SidecarChildBindingEvidenceRejection) as error:
                validate_sidecar_child_binding_evidence_rows(completion, bad_rows)
            rendered = repr(error.value) + str(error.value)
            assert HOSTILE_MUTATION not in rendered
            assert error.value.__suppress_context__ is True


def test_wrong_cardinality_returns_none_before_any_row_traversal(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cardinality.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        # The fifth hostile row is never touched: the cardinality fence
        # refuses the batch by length alone.
        oversized = rows + [_HostileRowDict(rows[0])]
        assert validate_sidecar_child_binding_evidence_rows(completion, oversized) is (
            None
        )
        # Far past the 64-unit bound, refused without traversal.
        huge = list(rows) * 25
        assert validate_sidecar_child_binding_evidence_rows(completion, huge) is None
        assert validate_sidecar_child_binding_evidence_rows(completion, rows[:3]) is (
            None
        )


def test_hostile_row_keys_and_values_fail_closed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile-keys.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        nonstr = copy.deepcopy(rows)
        nonstr[0][5] = "x"
        assert validate_sidecar_child_binding_evidence_rows(completion, nonstr) is None
        hostile_key = copy.deepcopy(rows)
        hostile_key[0][_HostileKey()] = "x"
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, hostile_key)
            is None
        )
        oversized_keys = copy.deepcopy(rows)
        for index in range(100):
            oversized_keys[0][f"extra-{index}"] = 1
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, oversized_keys)
            is None
        )
        # The exact-type fences reject before any comparison of the
        # hostile value can run.
        hostile_value = copy.deepcopy(rows)
        hostile_value[0]["spec_fingerprint"] = _HostileValue()
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, hostile_value)
            is None
        )


def test_reflectively_invalid_snapshots_fail_closed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drifted-snapshot.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)

        def drifted_identity(identity):
            drifted = copy.deepcopy(identity)
            object.__setattr__(drifted, "job_id", 5)
            return drifted

        mutations = (
            lambda job: object.__setattr__(job, "status", "scheduled"),
            lambda job: object.__setattr__(
                job, "scheduled_at", "2026-10-13T08:40:00+00:00"
            ),
            lambda job: object.__setattr__(job, "identity", SimpleNamespace()),
            lambda job: object.__setattr__(
                job, "identity", drifted_identity(job.identity)
            ),
            lambda job: object.__setattr__(job, "input_hash", 5),
            lambda job: object.__setattr__(job, "attempt_count", True),
            lambda job: object.__setattr__(job, "runtime_ref", 7),
        )
        for mutation in mutations:
            drifted = _initial_snapshot(spec, input_hash=input_ev.sha256)
            mutation(drifted)
            for encode in (
                encode_sidecar_child_job_snapshot,
                lambda job: encode_sidecar_child_binding_envelope(
                    spec,
                    job,
                    POLICY_CONTRACT,
                    POLICY_CONTRACT_VERSION,
                    input_ev.sha256,
                ),
            ):
                with pytest.raises(SidecarChildBindingEvidenceRejection) as error:
                    encode(drifted)
                assert error.value.__suppress_context__ is True
                rendered = repr(error.value) + str(error.value)
                assert HOSTILE_MUTATION not in rendered


def test_valid_non_initial_snapshots_still_encode_as_pure_data(tmp_path):
    with c4b1._attempt_scene(tmp_path, "terminal-snapshot.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)
        base = _initial_snapshot(spec, input_hash=input_ev.sha256)
        failed = dataclasses.replace(
            base,
            status=JobStatus.FAILED,
            error_classification=TERMINAL_ERROR,
            completed_at=DEADLINE_AT,
        )
        value = encode_sidecar_child_job_snapshot(failed)
        json.loads(value.payload.decode("utf-8"))
        assert value.sha256 == _digest(value.payload)


def test_reflectively_invalid_specs_fail_closed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drifted-spec.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)
        job = _initial_snapshot(spec, input_hash=input_ev.sha256)
        mutations = (
            lambda drifted: object.__setattr__(
                drifted, "proof_id", "drssepp_" + "b" * 64
            ),
            lambda drifted: object.__setattr__(
                drifted, "accepted_external_handle", "drifted"
            ),
            lambda drifted: object.__setattr__(drifted, "unit", SimpleNamespace()),
            lambda drifted: object.__setattr__(
                drifted,
                "checkpoint",
                dataclasses.replace(
                    drifted.checkpoint,
                    recorded_at=drifted.checkpoint.recorded_at
                    + timedelta(microseconds=1),
                ),
            ),
            lambda drifted: object.__setattr__(drifted, "spec_fingerprint", "0" * 64),
            lambda drifted: object.__setattr__(drifted, "occurrence_id", "occ-dr-2"),
        )
        for mutation in mutations:
            drifted = copy.deepcopy(spec)
            mutation(drifted)
            for encode in (
                encode_sidecar_child_input_payload,
                lambda candidate: encode_sidecar_child_binding_envelope(
                    candidate,
                    job,
                    POLICY_CONTRACT,
                    POLICY_CONTRACT_VERSION,
                    input_ev.sha256,
                ),
            ):
                with pytest.raises(SidecarChildBindingEvidenceRejection) as error:
                    encode(drifted)
                assert error.value.__suppress_context__ is True


def test_value_subclasses_reject_the_exact_type_fence(tmp_path):
    with c4b1._attempt_scene(tmp_path, "subclass-values.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)
        job = _initial_snapshot(spec, input_hash=input_ev.sha256)
        from trader.application import SidecarChildJobSpec

        class _SpecSub(SidecarChildJobSpec):
            pass

        spec_sub = _SpecSub(
            **{
                field.name: getattr(spec, field.name)
                for field in dataclasses.fields(spec)
            }
        )

        class _JobSub(DomainJob):
            pass

        job_sub = _JobSub(
            **{
                field.name: getattr(job, field.name)
                for field in dataclasses.fields(job)
            }
        )
        for attempt in (
            lambda: encode_sidecar_child_input_payload(spec_sub),
            lambda: encode_sidecar_child_job_snapshot(job_sub),
            lambda: encode_sidecar_child_binding_envelope(
                spec_sub, job, POLICY_CONTRACT, POLICY_CONTRACT_VERSION, input_ev.sha256
            ),
            lambda: encode_sidecar_child_binding_envelope(
                spec, job_sub, POLICY_CONTRACT, POLICY_CONTRACT_VERSION, input_ev.sha256
            ),
        ):
            with pytest.raises(SidecarChildBindingEvidenceRejection):
                attempt()


# -- 9c. R2 residual regressions -------------------------------------------------------


def test_uninitialized_exact_values_fail_closed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "uninitialized.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)
        job = _initial_snapshot(spec, input_hash=input_ev.sha256)
        from trader.application import SidecarChildJobSpec

        uninitialized_job = DomainJob.__new__(DomainJob)
        for attempt in (
            lambda: encode_sidecar_child_job_snapshot(uninitialized_job),
            lambda: encode_sidecar_child_binding_envelope(
                spec,
                uninitialized_job,
                POLICY_CONTRACT,
                POLICY_CONTRACT_VERSION,
                input_ev.sha256,
            ),
        ):
            with pytest.raises(SidecarChildBindingEvidenceRejection) as error:
                attempt()
            assert error.value.__suppress_context__ is True
        uninitialized_spec = SidecarChildJobSpec.__new__(SidecarChildJobSpec)
        for attempt in (
            lambda: encode_sidecar_child_input_payload(uninitialized_spec),
            lambda: encode_sidecar_child_binding_envelope(
                uninitialized_spec,
                job,
                POLICY_CONTRACT,
                POLICY_CONTRACT_VERSION,
                input_ev.sha256,
            ),
        ):
            with pytest.raises(SidecarChildBindingEvidenceRejection) as error:
                attempt()
            assert error.value.__suppress_context__ is True


def test_structure_construction_rejects_hostile_nested_rows():
    digest = _digest(b"x")
    valid_row = SidecarChildBindingRowStructure(
        unit_ordinal=1,
        unit_id="unit-1",
        spec_id="spec-1",
        child_job_id="job-1",
        child_input_ref=DEFAULT_INPUT_REF,
        child_input_hash=digest,
        child_max_attempts=1,
        child_created_at=CREATED_AT.isoformat(),
        child_scheduled_at=SCHEDULED_AT.isoformat(),
        child_deadline_at=DEADLINE_AT.isoformat(),
        policy_contract=POLICY_CONTRACT,
        policy_contract_version=1,
    )
    uninitialized_row = SidecarChildBindingRowStructure.__new__(
        SidecarChildBindingRowStructure
    )
    for bad_rows in ((object(),), (uninitialized_row,)):
        with pytest.raises(ValueError) as error:
            SidecarChildBindingEvidenceStructure(
                codec_contract_version=1,
                occurrence_id="occ-dr-1",
                batch_unit_count=1,
                rows=bad_rows,
            )
        assert error.value.__suppress_context__ is True
        rendered = repr(error.value) + str(error.value)
        assert "unit_ordinal" not in rendered
    # Control: the exact valid row still constructs.
    structure = SidecarChildBindingEvidenceStructure(
        codec_contract_version=1,
        occurrence_id="occ-dr-1",
        batch_unit_count=1,
        rows=(valid_row,),
    )
    assert structure.rows == (valid_row,)


def test_optional_snapshot_scalars_require_exact_builtins(tmp_path):
    with c4b1._attempt_scene(tmp_path, "output-scalars.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)
        base = _initial_snapshot(spec, input_hash=input_ev.sha256)
        completed = dataclasses.replace(
            base,
            status=JobStatus.COMPLETED,
            output_ref="runs/drift/output.json",
            output_hash="1" * 64,
            completed_at=DEADLINE_AT,
        )
        # Controls: exact-built-in optional scalars encode as pure
        # data even on non-initial snapshots.
        json.loads(encode_sidecar_child_job_snapshot(completed).payload.decode("utf-8"))
        runtime = dataclasses.replace(base, runtime_ref="runtime-value")
        json.loads(encode_sidecar_child_job_snapshot(runtime).payload.decode("utf-8"))
        # A str-subclass scalar passes the V3-02 isinstance fences but
        # never this codec's exact-built-in boundary.
        for drifted in (
            dataclasses.replace(completed, output_ref=_StrSub(completed.output_ref)),
            dataclasses.replace(completed, output_hash=_StrSub(completed.output_hash)),
            dataclasses.replace(base, runtime_ref=_StrSub("runtime-value")),
            dataclasses.replace(base, input_ref=_StrSub(DEFAULT_INPUT_REF)),
        ):
            with pytest.raises(SidecarChildBindingEvidenceRejection) as error:
                encode_sidecar_child_job_snapshot(drifted)
            assert error.value.__suppress_context__ is True


# --  10. genuine-source entry authority -----------------------------------------------


@pytest.mark.parametrize(
    "forged",
    [
        None,
        {},
        "committed",
        7,
        SimpleNamespace(disposition="committed", inventory=None, checkpoint=None),
    ],
)
def test_non_completion_values_cannot_source_or_validate(tmp_path, forged):
    with c4b1._attempt_scene(tmp_path, "forged.db") as scene:
        completion, _ = _committed(scene)
        assert completion is not None
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_binding_source_payload(forged)
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            validate_sidecar_child_binding_evidence_rows(forged, [])


def test_subclass_and_duck_completions_cannot_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "subclass.db") as scene:
        completion, _ = _committed(scene)

        class _Sub(c4c2.SidecarSpawnCompletionResult):
            pass

        zero_write = _Sub(
            occurrence_id="occ-dr-1",
            inventory=completion.inventory,
            disposition=c4c2.REJECTED_BLOCKED,
            checkpoint=None,
        )
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_binding_source_payload(zero_write)
        duck = SimpleNamespace(
            occurrence_id="occ-dr-1",
            inventory=completion.inventory,
            disposition=c4c2.COMMITTED,
            checkpoint=completion.checkpoint,
            _capability=completion._capability,
        )
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_binding_source_payload(duck)


@pytest.mark.parametrize(
    "disposition_builder",
    [
        "mixed_rejected",
        "all_rejected",
        "already_advanced",
        "terminal_parent",
    ],
)
def test_genuine_zero_write_results_cannot_source(tmp_path, disposition_builder):
    if disposition_builder == "mixed_rejected":
        with c4b1._attempt_scene(tmp_path, "mixed.db") as scene:
            inventory = c4c2._mixed_inventory(scene)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.REJECTED_BLOCKED
    elif disposition_builder == "all_rejected":
        with c4b1._attempt_scene(tmp_path, "rejected.db") as scene:
            inventory = c4c2._all_rejected_inventory(scene)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.REJECTED_BLOCKED
    elif disposition_builder == "already_advanced":
        with c4b1._attempt_scene(tmp_path, "advanced.db") as scene:
            inventory = c4c2._accepted_inventory(scene)
            c4c2._foreign_row(scene.repository, 4)
            c4c2._foreign_row(scene.repository, 5)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.ALREADY_ADVANCED
    else:
        with c4b1._attempt_scene(tmp_path, "terminal.db") as scene:
            inventory = c4c2._accepted_inventory(scene)
            c4c2._STATUS_SETUPS["completed"](scene.store)
            result = c4c2._complete_spawn(
                c4c2._Port(scene.repository), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.TERMINAL_PARENT
    with pytest.raises(SidecarChildBindingEvidenceRejection):
        encode_sidecar_child_binding_source_payload(result)
    with pytest.raises(SidecarChildBindingEvidenceRejection):
        validate_sidecar_child_binding_evidence_rows(result, [])


def test_genuine_empty_inventory_cannot_source(tmp_path):
    with c4b1._zero_unit_scene(tmp_path, "empty.db") as spawn_result:
        with CandidateStore.open(tmp_path / "empty.db") as store:
            inventory = c4c1._verify(store.sidecar_repository(), spawn_result, ())
            assert inventory.classification.value == "empty"
            result = c4c2._complete_spawn(
                c4c2._Port(store.sidecar_repository()), c4c2._request(inventory)
            )
            assert result.disposition is c4c2.EMPTY_BLOCKED
            with pytest.raises(SidecarChildBindingEvidenceRejection):
                encode_sidecar_child_binding_source_payload(result)


def test_copied_completions_cannot_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "copy.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(Exception):  # noqa: BLE001 - any failure
            encode_sidecar_child_binding_source_payload(copy.deepcopy(completion))
        with pytest.raises(Exception):  # noqa: BLE001 - any failure
            encode_sidecar_child_binding_source_payload(copy.copy(completion))
        with pytest.raises(Exception):  # noqa: BLE001 - any failure
            pickle.dumps(completion)


def test_reflectively_mutated_completions_cannot_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "mutate.db") as scene:
        completion, _ = _committed(scene)
        drifts = []
        drifted = copy.deepcopy(completion.checkpoint)
        object.__setattr__(
            drifted, "recorded_at", drifted.recorded_at + timedelta(microseconds=1)
        )
        drifts.append(lambda: object.__setattr__(completion, "checkpoint", drifted))
        drifts.append(
            lambda: object.__setattr__(completion, "occurrence_id", "occ-dr-2")
        )
        drifts.append(lambda: object.__setattr__(completion, "_capability", None))
        drifts.append(
            lambda: object.__setattr__(completion, "disposition", c4c2.ALREADY_ADVANCED)
        )
        for drift in drifts:
            original = {
                name: getattr(completion, name)
                for name in (
                    "checkpoint",
                    "occurrence_id",
                    "_capability",
                    "disposition",
                )
            }
            drift()
            with pytest.raises(SidecarChildBindingEvidenceRejection):
                encode_sidecar_child_binding_source_payload(completion)
            for name, value in original.items():
                object.__setattr__(completion, name, value)


def test_nested_handle_mutation_cannot_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "nested-source.db") as scene:
        completion, inventory = _committed(scene)
        object.__setattr__(
            inventory.proofs[0], "justified_external_handle", HOSTILE_MUTATION
        )
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_binding_source_payload(completion)


def test_reused_capability_cannot_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reuse.db") as scene:
        completion, _ = _committed(scene)
        replay = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(completion.inventory)
        )
        assert replay.disposition is c4c2.COMMITTED
        capability = completion._capability
        object.__setattr__(replay, "_capability", capability)
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_binding_source_payload(replay)


# --  11. codec argument and value strictness ------------------------------------------


def test_rows_argument_shape_is_strict(tmp_path):
    with c4b1._attempt_scene(tmp_path, "args.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        for bad_rows in (None, "rows", 5, {"binding_id": "x"}, iter([])):
            with pytest.raises(SidecarChildBindingEvidenceRejection):
                validate_sidecar_child_binding_evidence_rows(completion, bad_rows)
        # A wrong-cardinality container refuses with ``None`` before
        # any row is touched; a right-cardinality container whose rows
        # are not exact dicts rejects as the typed container error.
        for short_rows in ([None], [5], rows[:3]):
            assert (
                validate_sidecar_child_binding_evidence_rows(completion, short_rows)
                is None
            )
        for wrong_row_types in ([None] * 4, [5] * 4, ["row"] * 4):
            with pytest.raises(SidecarChildBindingEvidenceRejection):
                validate_sidecar_child_binding_evidence_rows(
                    completion, wrong_row_types
                )


@pytest.mark.parametrize("bad", [None, SimpleNamespace(), 5, "spec"])
def test_encoders_reject_wrong_argument_types(tmp_path, bad):
    with c4b1._attempt_scene(tmp_path, "encoder-args.db") as scene:
        completion, specs = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        assert specs
        snapshot = _initial_snapshot(specs[0], input_hash="0" * 64)
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_input_payload(bad)
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_job_snapshot(bad)
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_binding_envelope(
                bad, snapshot, POLICY_CONTRACT, 1, "0" * 64
            )
        with pytest.raises(SidecarChildBindingEvidenceRejection):
            encode_sidecar_child_binding_envelope(
                specs[0], bad, POLICY_CONTRACT, 1, "0" * 64
            )


def test_envelope_argument_fences_are_strict(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fence.db") as scene:
        completion, _ = _committed(scene)
        spec = project_sidecar_child_job_specs(completion)[0]
        snapshot = _initial_snapshot(spec, input_hash="0" * 64)
        for policy, version, digest in (
            ("", 1, "0" * 64),
            ("   ", 1, "0" * 64),
            ("x" * 300, 1, "0" * 64),
            (POLICY_CONTRACT, 0, "0" * 64),
            (POLICY_CONTRACT, True, "0" * 64),
            (POLICY_CONTRACT, "1", "0" * 64),
            (POLICY_CONTRACT, 1, "not-a-digest"),
            (POLICY_CONTRACT, 1, "A" * 64),
        ):
            with pytest.raises(SidecarChildBindingEvidenceRejection):
                encode_sidecar_child_binding_envelope(
                    spec, snapshot, policy, version, digest
                )


def test_directly_constructed_spec_remains_pure_encodable_data(tmp_path):
    with c4b1._attempt_scene(tmp_path, "pure.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        fields = {
            field.name: getattr(spec, field.name) for field in dataclasses.fields(spec)
        }
        from trader.application import SidecarChildJobSpec

        rebuilt = SidecarChildJobSpec(**fields)
        first = encode_sidecar_child_input_payload(spec)
        second = encode_sidecar_child_input_payload(rebuilt)
        assert first.payload == second.payload


@pytest.mark.parametrize(
    "payload,digest",
    [
        (b"", "0" * 64),
        (b"x", "0" * 64),
        (b"x", "X" * 64),
        (b"x", "short"),
        ("text", "0" * 64),
        (None, "0" * 64),
    ],
)
def test_canonical_payload_value_constructor_is_strict(payload, digest):
    with pytest.raises((ValueError, TypeError)):
        SidecarChildBindingCanonicalPayload(payload=payload, sha256=digest)


def test_canonical_payload_value_constructor_accepts_exact_pairs():
    blob = _canonical_json({"a": 1})
    value = SidecarChildBindingCanonicalPayload(payload=blob, sha256=_digest(blob))
    assert value.payload == blob
    assert value.sha256 == _digest(blob)
    assert copy.deepcopy(value) == value


def test_structure_values_enforce_their_shapes():
    digest = _digest(b"x")
    row = SidecarChildBindingRowStructure(
        unit_ordinal=1,
        unit_id="unit-1",
        spec_id="spec-1",
        child_job_id="job-1",
        child_input_ref=DEFAULT_INPUT_REF,
        child_input_hash=digest,
        child_max_attempts=1,
        child_created_at=CREATED_AT.isoformat(),
        child_scheduled_at=SCHEDULED_AT.isoformat(),
        child_deadline_at=DEADLINE_AT.isoformat(),
        policy_contract=POLICY_CONTRACT,
        policy_contract_version=1,
    )
    structure = SidecarChildBindingEvidenceStructure(
        codec_contract_version=1,
        occurrence_id="occ-dr-1",
        batch_unit_count=1,
        rows=(row,),
    )
    assert structure.rows == (row,)
    with pytest.raises(ValueError):
        SidecarChildBindingEvidenceStructure(
            codec_contract_version=2,
            occurrence_id="occ-dr-1",
            batch_unit_count=1,
            rows=(row,),
        )
    with pytest.raises(ValueError):
        SidecarChildBindingEvidenceStructure(
            codec_contract_version=1,
            occurrence_id="occ-dr-1",
            batch_unit_count=2,
            rows=(row,),
        )
    with pytest.raises(ValueError):
        SidecarChildBindingRowStructure(
            **{**dataclasses.asdict(row), "unit_ordinal": True}
        )


# --  12. secret safety ----------------------------------------------------------------


def test_public_reprs_are_fixed_and_value_free(tmp_path):
    with c4b1._attempt_scene(tmp_path, "repr.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _sample_rows(completion)
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        source = encode_sidecar_child_binding_source_payload(completion)
        rendered = (
            repr(structure)
            + str(structure)
            + repr(structure.rows[0])
            + str(structure.rows[0])
            + repr(source)
            + str(source)
        )
        assert "<validated sidecar child binding evidence structure>" in rendered
        assert "<validated sidecar child binding row structure>" in rendered
        assert "<canonical sidecar child binding payload>" in rendered
        for hostile in (
            HOSTILE_HANDLE,
            structure.rows[0].spec_id,
            structure.rows[0].child_job_id,
            source.sha256,
            "occ-dr-1",
            DEFAULT_INPUT_REF,
        ):
            assert hostile not in rendered


def test_hostile_values_never_reach_any_rendered_failure(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hostile.db") as scene:
        proofs = tuple(
            c4c1._terminal_original(
                scene, ordinal, c4c1._accepted(f"{HOSTILE_HANDLE}-{ordinal}")
            )[0]
            for ordinal in range(1, 5)
        )
        inventory = c4c1._verify(scene.repository, scene.spawn_result, proofs)
        completion = c4c2._complete_spawn(
            c4c2._Port(scene.repository), c4c2._request(inventory)
        )
        assert completion.disposition is c4c2.COMMITTED
        _, rows = _sample_rows(completion, policy=HOSTILE_POLICY)
        failures = []
        for attempt in (
            lambda: encode_sidecar_child_binding_source_payload(None),
            lambda: encode_sidecar_child_input_payload(SimpleNamespace()),
            lambda: encode_sidecar_child_job_snapshot(SimpleNamespace()),
            lambda: encode_sidecar_child_binding_envelope(
                SimpleNamespace(), SimpleNamespace(), "", 0, ""
            ),
            lambda: validate_sidecar_child_binding_evidence_rows(None, []),
            lambda: validate_sidecar_child_binding_evidence_rows(completion, None),
            lambda: SidecarChildBindingCanonicalPayload(b"", "0" * 64),
        ):
            try:
                attempt()
            except Exception as error:  # noqa: BLE001 - collected for assertion
                failures.append(error)
        assert len(failures) == 7
        for error in failures:
            rendered = repr(error) + str(error)
            assert HOSTILE_HANDLE not in rendered
            assert HOSTILE_POLICY not in rendered


def test_exception_chaining_is_suppressed_at_the_boundary(tmp_path):
    with c4b1._attempt_scene(tmp_path, "chain.db") as scene:
        completion, _ = _committed(scene)
        with pytest.raises(SidecarChildBindingEvidenceRejection) as typed_error:
            encode_sidecar_child_binding_source_payload(SimpleNamespace())
        assert typed_error.value.__suppress_context__ is True
        with pytest.raises(SidecarChildBindingEvidenceRejection) as rows_error:
            validate_sidecar_child_binding_evidence_rows(completion, None)
        assert rows_error.value.__suppress_context__ is True
        with pytest.raises(ValueError) as value_error:
            SidecarChildBindingCanonicalPayload(payload=b"", sha256="0" * 64)
        assert value_error.value.__suppress_context__ is True


# --  13. closed source and import surface ---------------------------------------------


def test_module_import_surface_is_closed():
    source_path = Path(codec_module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            roots.add(node.module)
    allowed = {
        "__future__",
        "dataclasses",
        "datetime",
        "hashlib",
        "json",
        "typing",
        "trader.application.sidecar_child_job_spec",
        "trader.application.sidecar_spawn_completion",
        "trader.application.sidecar_spawn_intent",
        "trader.jobs",
        "trader.jobs.daily_review_sidecar",
        "trader.jobs.errors",
    }
    assert roots <= allowed, roots - allowed


def test_module_declares_no_writer_runtime_or_io_authority():
    source_path = Path(codec_module.__file__)
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    identifiers = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            identifiers.add(node.id)
        elif isinstance(node, ast.Attribute):
            identifiers.add(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            identifiers.add(node.name)
        elif isinstance(node, ast.ClassDef):
            identifiers.add(node.name)
    for forbidden in (
        "CandidateStore",
        "JobRepository",
        "JobTransition",
        "AgentResult",
        "append_checkpoint",
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "random",
        "uuid",
        "environ",
        "utcnow",
        "today",
        "read_text",
        "write_text",
    ):
        assert forbidden not in identifiers, forbidden
    source = source_path.read_text(encoding="utf-8")
    for banned_text in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "import os",
        "open(",
        "datetime.now",
        "datetime.today",
        ".utcnow(",
    ):
        assert banned_text not in source, banned_text


def test_predecessor_source_files_are_byte_for_byte_unchanged():
    for name, digest in c4c2._PREDECESSOR_SOURCE_DIGESTS.items():
        source = (REPO_ROOT / name).read_bytes()
        assert hashlib.sha256(source).hexdigest() == digest, name


def test_no_production_module_imports_the_new_module():
    application_dir = REPO_ROOT / "trader" / "application"
    for path in (REPO_ROOT / "trader").rglob("*.py"):
        if application_dir in path.parents:
            continue
        source = path.read_text(encoding="utf-8")
        assert "sidecar_child_binding_evidence" not in source, path


def test_public_exports_are_available_from_trader_application():
    import trader.application as application

    for name in (
        "SIDECAR_CHILD_BINDING_CHILD_INPUT_PAYLOAD_SCHEMA",
        "SIDECAR_CHILD_BINDING_CHILD_JOB_SNAPSHOT_SCHEMA",
        "SIDECAR_CHILD_BINDING_ENVELOPE_PAYLOAD_SCHEMA",
        "SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION",
        "SIDECAR_CHILD_BINDING_SCHEMA_VERSION",
        "SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA",
        "SidecarChildBindingCanonicalPayload",
        "SidecarChildBindingEvidenceRejection",
        "SidecarChildBindingEvidenceStructure",
        "SidecarChildBindingRowStructure",
        "encode_sidecar_child_binding_envelope",
        "encode_sidecar_child_binding_source_payload",
        "encode_sidecar_child_input_payload",
        "encode_sidecar_child_job_snapshot",
        "validate_sidecar_child_binding_evidence_rows",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    assert getattr(application, "SidecarChildBindingCanonicalPayload") is (
        getattr(codec_module, "SidecarChildBindingCanonicalPayload")
    )
    assert (
        application.validate_sidecar_child_binding_evidence_rows
        is codec_module.validate_sidecar_child_binding_evidence_rows
    )
    # The consumed c4c2 private handoff stays module-private.
    assert "_validate_genuine_spawn_completion_result" not in application.__all__
    assert not hasattr(application, "_validate_genuine_spawn_completion_result")
    # No writer, registration, or execution surface is added.
    for later_surface in (
        "SidecarChildJob",
        "RegisterSidecarChildBinding",
        "WriteSidecarChildBinding",
        "ResolveSidecarChildBinding",
        "AdmitSidecarChildJob",
        "ExecuteSidecarChildJob",
    ):
        assert not hasattr(application, later_surface), later_surface
