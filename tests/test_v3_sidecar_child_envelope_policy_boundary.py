"""Hermetic V3-04V3d4a child-envelope policy boundary characterization.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves, over one genuine committed
V3-04V3c4c2 completion minted by the unchanged predecessor chain and
loaded file-direct from the focused c4c2 suite, exactly the frozen
d4a finding: the audited structural layers admit more than one valid
child envelope for the same genuine source, so structural validation
can never be mistaken for envelope policy authorization. Two detached
initial ``DomainJob`` snapshots that differ only in the two dimensions
no audited source fixes — the positive attempt bound and the UTC
deadline — encode to different canonical snapshot/envelope bytes and
fingerprints while both complete detached batches remain fully
structurally admissible, byte-stable across replay, and bound to the
identical genuine source bytes and embedded-handle input bytes.

No authorization is produced anywhere: the validator chooses and ranks
nothing between the variants, a per-unit mixture of the two envelopes
admits just as freely, a changed caller free-text policy marker or
version is neither an upgrade nor an invalidation but another
undecided candidate, the plain structural result carries no
``DomainJob`` or write surface, every durable table count stays
unchanged, and no child job or binding row is ever registered. The
accepted external handle is proven embedded inside the canonical input
bytes, and mutated input bytes always change the digest and fail the
genuine source relation even after a fully self-consistent rebuild —
they never alias the original proof. The V3-02 validity gates
themselves are shown rejecting zero/bool/negative attempts and
boundary inversions with fixed value-free errors while still choosing
nothing among the values they accept, deadline-equal-to-schedule
included.

The Codex R1 additions characterize the adjacent exact behavior:
empty/blank input references and malformed input-hash digests reject
value-free at the V3-02 gate and drifted row hash columns reject as
``None`` at the codec gate; an attempt bound of ``2**63`` — one past
the signed 64-bit SQLite INTEGER range — is currently accepted by the
value gate, encodes canonically, and admits as a complete detached
batch, so it is recorded here as structurally admissible but writer
and policy *undecided*, never authorized, exactly because no writer
exists to accept or refuse it durably; a syntactically
content-addressed ``input_ref`` derived from the exact input digest
admits as a plain candidate — and so does one carrying a mismatched
digest, proving the codec never parses or dereferences the reference
and no immutable resolver, namespace, or byte publication exists.
Genuine source and embedded-handle drift against a different or
mutated completion is deliberately not duplicated here: it is owned
and proven by the named d3b suite tests
``test_different_durable_scenes_never_alias_source_bytes``,
``test_source_subset_and_altered_handle_return_none``,
``test_altered_embedded_handle_returns_none``, and
``test_nested_handle_mutation_cannot_source``, whose continued
existence this module guards.
"""

import copy
import dataclasses
import hashlib
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.application import (
    SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
    SidecarChildBindingEvidenceStructure,
    encode_sidecar_child_binding_envelope,
    encode_sidecar_child_binding_source_payload,
    encode_sidecar_child_input_payload,
    encode_sidecar_child_job_snapshot,
    project_sidecar_child_job_specs,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.jobs import DomainJob, JobStatus

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_envelope_policy_boundary_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4c1.c4b1

# The focused d3b suite owns genuine source and embedded-handle drift
# coverage; loading it file-direct lets the gap guard below assert the
# owning tests still exist instead of duplicating them here.
_D3B_SPEC = importlib.util.spec_from_file_location(
    "focused_d3b_child_envelope_policy_boundary_reference",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_binding_evidence.py",
)
d3b = importlib.util.module_from_spec(_D3B_SPEC)
_D3B_SPEC.loader.exec_module(d3b)

#: The d3b tests that own genuine source/handle drift admission; this
#: module characterizes the d4a deltas and never repeats their probes.
_D3B_DRIFT_OWNERS = (
    "test_different_durable_scenes_never_alias_source_bytes",
    "test_source_subset_and_altered_handle_return_none",
    "test_altered_embedded_handle_returns_none",
    "test_nested_handle_mutation_cannot_source",
)

#: Caller-chosen untrusted sample scheduling instants — plain data no
#: audited source fixes and this characterization never authorizes.
CREATED_AT = datetime(2026, 10, 15, 8, 30, tzinfo=UTC)
SCHEDULED_AT = CREATED_AT + timedelta(minutes=10)

#: Caller-chosen opaque candidate input reference; the codec checks
#: its agreement and never resolves or dereferences it.
INPUT_REF = "runs/run-dr-1/research/.staging/unit-input.json"

#: Caller-chosen untrusted policy marker text — no marker is
#: recognized as authorized, and changing it decides nothing.
POLICY_CONTRACT = "future.child-binding.envelope.policy"
POLICY_CONTRACT_VERSION = 1

#: Envelope variant A: one attempt, a six-hour cutoff.
VARIANT_A = {"max_attempts": 1, "deadline_at": CREATED_AT + timedelta(hours=6)}

#: Envelope variant B: seven attempts, a forty-eight-hour cutoff.
VARIANT_B = {"max_attempts": 7, "deadline_at": CREATED_AT + timedelta(hours=48)}

#: One past the signed 64-bit SQLite INTEGER maximum (``2**63 - 1``):
#: the attempt bound the current value gate still accepts.
OVERSIZED_ATTEMPTS = 2**63

#: Syntactic prefix of a sample content-addressed reference; nothing
#: in the audited layers defines or dereferences this namespace.
CONTENT_ADDRESSED_PREFIX = "v3://child-inputs/sha256:"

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


# -- scene and variant plumbing --------------------------------------------------------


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


def _envelope_job(
    spec,
    *,
    input_hash: str,
    max_attempts: int,
    deadline_at: datetime,
    input_ref: str = INPUT_REF,
):
    """One valid detached initial scheduled snapshot for one unit.

    The attempt bound, deadline, and input reference are caller-chosen
    plain data: constructing this value authorizes nothing.
    """

    return DomainJob(
        identity=spec.job_identity,
        status=JobStatus.SCHEDULED,
        scheduled_at=SCHEDULED_AT,
        deadline_at=deadline_at,
        attempt_count=0,
        max_attempts=max_attempts,
        input_ref=input_ref,
        input_hash=input_hash,
        created_at=CREATED_AT,
    )


def _variant_rows(
    completion,
    *,
    max_attempts: int,
    deadline_at: datetime,
    policy: str = POLICY_CONTRACT,
    policy_version: int = POLICY_CONTRACT_VERSION,
    input_ref: str = INPUT_REF,
):
    """One complete valid detached batch under one envelope choice.

    Everything except the policy-relevant choice is the frozen sample
    base, so two batches differ in exactly the fields no audited
    source fixes.
    """

    specs = project_sidecar_child_job_specs(completion)
    source = encode_sidecar_child_binding_source_payload(completion)
    rows = []
    for spec in specs:
        input_ev = encode_sidecar_child_input_payload(spec)
        job = _envelope_job(
            spec,
            input_hash=input_ev.sha256,
            max_attempts=max_attempts,
            deadline_at=deadline_at,
            input_ref=input_ref,
        )
        snapshot_ev = encode_sidecar_child_job_snapshot(job)
        envelope_ev = encode_sidecar_child_binding_envelope(
            spec, job, policy, policy_version, input_ev.sha256
        )
        rows.append(
            {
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
                "batch_unit_count": len(specs),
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
            }
        )
    return specs, rows


# --  1. the underdetermination over one genuine source --------------------------------


def test_two_valid_envelope_choices_admit_and_differ_for_one_source(tmp_path):
    with c4b1._attempt_scene(tmp_path, "original.db") as scene:
        completion, _ = _committed(scene)
        specs, rows_a = _variant_rows(completion, **VARIANT_A)
        _, rows_b = _variant_rows(completion, **VARIANT_B)
        assert len(specs) == len(rows_a) == len(rows_b) == 4
        structure_a = validate_sidecar_child_binding_evidence_rows(completion, rows_a)
        structure_b = validate_sidecar_child_binding_evidence_rows(completion, rows_b)
        assert type(structure_a) is SidecarChildBindingEvidenceStructure
        assert type(structure_b) is SidecarChildBindingEvidenceStructure
        assert structure_a.occurrence_id == structure_b.occurrence_id
        assert structure_a.batch_unit_count == structure_b.batch_unit_count == 4
        for row_a, row_b, spec in zip(rows_a, rows_b, specs):
            # The one genuine source and its embedded-handle input
            # bytes are shared by both variants.
            assert row_a["source_payload"] == row_b["source_payload"]
            assert row_a["source_payload_sha256"] == row_b["source_payload_sha256"]
            assert row_a["child_input_payload"] == row_b["child_input_payload"]
            assert (
                row_a["child_input_payload_sha256"]
                == (row_b["child_input_payload_sha256"])
            )
            assert row_a["child_input_hash"] == row_b["child_input_hash"]
            # Every digest column is the exact SHA-256 of its bytes.
            for row in (row_a, row_b):
                assert row["envelope_fingerprint"] == _digest(row["envelope_payload"])
                assert row["child_job_fingerprint"] == _digest(
                    row["child_job_snapshot"]
                )
            # Only the policy-relevant choice differs — and it alone
            # changes both canonical byte vectors and fingerprints.
            assert row_a["envelope_payload"] != row_b["envelope_payload"]
            assert row_a["envelope_fingerprint"] != row_b["envelope_fingerprint"]
            assert row_a["child_job_snapshot"] != row_b["child_job_snapshot"]
            assert row_a["child_job_fingerprint"] != row_b["child_job_fingerprint"]
            assert row_a["child_max_attempts"] == 1
            assert row_b["child_max_attempts"] == 7
            assert row_a["child_deadline_at"] != row_b["child_deadline_at"]
            assert row_a["child_created_at"] == row_b["child_created_at"]
            assert row_a["child_scheduled_at"] == row_b["child_scheduled_at"]
            assert row_a["child_input_ref"] == row_b["child_input_ref"]
            assert row_a["accepted_external_handle"] == spec.accepted_external_handle
        assert [row.child_max_attempts for row in structure_a.rows] == [1, 1, 1, 1]
        assert [row.child_max_attempts for row in structure_b.rows] == [7, 7, 7, 7]
        assert [row.child_deadline_at for row in structure_a.rows] != [
            row.child_deadline_at for row in structure_b.rows
        ]
        assert [row.unit_ordinal for row in structure_a.rows] == [1, 2, 3, 4]


def test_reconciled_source_admits_both_envelope_choices_equally(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion, inventory = _committed_reconciled(scene)
        assert all(proof.reconciliation_history != () for proof in inventory.proofs)
        specs, rows_a = _variant_rows(completion, **VARIANT_A)
        _, rows_b = _variant_rows(completion, **VARIANT_B)
        for row_a, row_b in zip(rows_a, rows_b):
            assert row_a["source_payload"] == row_b["source_payload"]
            assert row_a["child_input_payload"] == row_b["child_input_payload"]
            assert row_a["envelope_payload"] != row_b["envelope_payload"]
            assert row_a["envelope_fingerprint"] != row_b["envelope_fingerprint"]
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, rows_a) is not None
        )
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, rows_b) is not None
        )


def test_both_envelope_variants_replay_byte_stably(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replay.db") as scene:
        completion, _ = _committed(scene)
        fingerprints = {}
        for name, variant in (("A", VARIANT_A), ("B", VARIANT_B)):
            _, first = _variant_rows(completion, **variant)
            _, second = _variant_rows(completion, **variant)
            for row_a, row_b in zip(first, second):
                for key in (
                    "source_payload",
                    "source_payload_sha256",
                    "child_input_payload",
                    "child_input_payload_sha256",
                    "child_job_snapshot",
                    "child_job_fingerprint",
                    "envelope_payload",
                    "envelope_fingerprint",
                ):
                    assert row_a[key] == row_b[key], (name, key)
            structure_a = validate_sidecar_child_binding_evidence_rows(
                completion, first
            )
            structure_b = validate_sidecar_child_binding_evidence_rows(
                completion, second
            )
            assert structure_a is not None
            assert structure_a == structure_b
            fingerprints[name] = first[0]["envelope_fingerprint"]
        # Replay never converges the two variants either.
        assert fingerprints["A"] != fingerprints["B"]


# --  2. no policy authority anywhere --------------------------------------------------


@pytest.mark.v3_characterization
def test_the_codec_decides_nothing_between_the_variants(tmp_path):
    with c4b1._attempt_scene(tmp_path, "undecided.db") as scene:
        completion, _ = _committed(scene)
        specs, rows_a = _variant_rows(completion, **VARIANT_A)
        _, rows_b = _variant_rows(completion, **VARIANT_B)
        structure_a = validate_sidecar_child_binding_evidence_rows(completion, rows_a)
        structure_b = validate_sidecar_child_binding_evidence_rows(completion, rows_b)
        # Both admit: the structural gate chooses neither variant and
        # exposes no verdict, ranking, or authority surface at all.
        assert structure_a is not None and structure_b is not None
        assert structure_a != structure_b
        assert {field.name for field in dataclasses.fields(structure_a)} == {
            "codec_contract_version",
            "occurrence_id",
            "batch_unit_count",
            "rows",
        }
        for row_structure in (*structure_a.rows, *structure_b.rows):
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
        # Even a per-unit mixture of the two envelopes admits: the
        # frozen validator holds no batch-level envelope agreement
        # rule, so it cannot enforce — let alone choose — one policy.
        mixed = [
            copy.deepcopy(rows_b[index] if index % 2 else rows_a[index])
            for index in range(len(specs))
        ]
        mixed_structure = validate_sidecar_child_binding_evidence_rows(
            completion, mixed
        )
        assert mixed_structure is not None
        assert [row.child_max_attempts for row in mixed_structure.rows] == [
            row["child_max_attempts"] for row in mixed
        ]
        # A different free-text marker/version is neither an upgrade
        # nor an invalidation: another admissible undecided candidate.
        _, rows_c = _variant_rows(
            completion,
            policy="another.caller-chosen.text",
            policy_version=2,
            **VARIANT_A,
        )
        structure_c = validate_sidecar_child_binding_evidence_rows(completion, rows_c)
        assert structure_c is not None
        assert all(
            row.policy_contract == "another.caller-chosen.text"
            for row in structure_c.rows
        )
        assert all(row.policy_contract_version == 2 for row in structure_c.rows)
        assert rows_c[0]["envelope_fingerprint"] != rows_a[0]["envelope_fingerprint"]


@pytest.mark.v3_characterization
def test_both_variants_write_nothing_and_register_no_child(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-write.db") as scene:
        completion, _ = _committed(scene)
        path = scene.store.path
        before = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        for variant in (VARIANT_A, VARIANT_B):
            _, rows = _variant_rows(completion, **variant)
            structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
            assert structure is not None
        encode_sidecar_child_binding_source_payload(completion)
        after = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        assert after == before
        assert after["daily_review_sidecar_child_job_bindings"] == 0
        assert after["jobs"] == before["jobs"]


# --  3. the input bytes fence ---------------------------------------------------------


def test_embedded_handle_and_mutated_input_bytes_never_alias(tmp_path):
    with c4b1._attempt_scene(tmp_path, "alias.db") as scene:
        completion, _ = _committed(scene)
        specs, rows = _variant_rows(completion, **VARIANT_A)
        spec = specs[0]
        parsed = json.loads(rows[0]["child_input_payload"].decode("utf-8"))
        # The accepted handle really is a named scalar inside the
        # canonical input bytes, not only adjacent row metadata.
        assert parsed["accepted_external_handle"] == spec.accepted_external_handle
        parsed["accepted_external_handle"] = "mutated-handle-SENTINEL"
        blob = _canonical_json(parsed)
        digest = _digest(blob)
        # Mutated input bytes always mean a changed digest...
        assert digest != rows[0]["child_input_payload_sha256"]
        # ...and even a fully self-consistent rebuild over the mutated
        # handle — every dependent digest, snapshot, and envelope
        # rebuilt — fails the genuine source relation: it can never
        # alias the original proof.
        job = _envelope_job(spec, input_hash=digest, **VARIANT_A)
        snapshot_ev = encode_sidecar_child_job_snapshot(job)
        envelope_ev = encode_sidecar_child_binding_envelope(
            spec, job, POLICY_CONTRACT, POLICY_CONTRACT_VERSION, digest
        )
        rows[0]["child_input_payload"] = blob
        rows[0]["child_input_payload_sha256"] = digest
        rows[0]["child_input_hash"] = digest
        rows[0]["child_job_snapshot"] = snapshot_ev.payload
        rows[0]["child_job_fingerprint"] = snapshot_ev.sha256
        rows[0]["envelope_payload"] = envelope_ev.payload
        rows[0]["envelope_fingerprint"] = envelope_ev.sha256
        assert validate_sidecar_child_binding_evidence_rows(completion, rows) is None


# --  4. what the validity gates do and do not decide ----------------------------------


def test_validity_gates_reject_invalid_scalars_but_choose_nothing(tmp_path):
    with c4b1._attempt_scene(tmp_path, "gates.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)
        # The existing value gates fail closed with fixed value-free
        # errors: zero/bool attempt bounds, naive instants, and the
        # boundary inversion.
        zero_attempts = {**VARIANT_A, "max_attempts": 0}
        bool_attempts = {**VARIANT_A, "max_attempts": True}
        inverted = {**VARIANT_A, "deadline_at": SCHEDULED_AT - timedelta(seconds=1)}
        with pytest.raises(ValueError, match="max_attempts must be at least 1"):
            _envelope_job(spec, input_hash=input_ev.sha256, **zero_attempts)
        with pytest.raises(ValueError, match="max_attempts must be an integer"):
            _envelope_job(spec, input_hash=input_ev.sha256, **bool_attempts)
        with pytest.raises(ValueError, match="deadline_at cannot precede scheduled_at"):
            _envelope_job(spec, input_hash=input_ev.sha256, **inverted)
        with pytest.raises(ValueError, match="must be a UTC-aware datetime"):
            DomainJob(
                identity=spec.job_identity,
                status=JobStatus.SCHEDULED,
                scheduled_at=SCHEDULED_AT.replace(tzinfo=None),
                deadline_at=VARIANT_A["deadline_at"],
                attempt_count=0,
                max_attempts=1,
                input_ref=INPUT_REF,
                input_hash=input_ev.sha256,
                created_at=CREATED_AT,
            )
        # Yet inside everything the gates accept they still choose
        # nothing: an inclusive deadline-equal-to-schedule boundary is
        # just one more admissible, different, undecided envelope.
        _, rows_equal = _variant_rows(
            completion, max_attempts=3, deadline_at=SCHEDULED_AT
        )
        _, rows_a = _variant_rows(completion, **VARIANT_A)
        _, rows_b = _variant_rows(completion, **VARIANT_B)
        assert (
            validate_sidecar_child_binding_evidence_rows(completion, rows_equal)
            is not None
        )
        assert (
            rows_equal[0]["envelope_fingerprint"] != (rows_a[0]["envelope_fingerprint"])
        )
        assert (
            rows_equal[0]["envelope_fingerprint"] != (rows_b[0]["envelope_fingerprint"])
        )


def test_negative_attempts_empty_ref_and_bad_digest_fail_value_free(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reject.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        spec = specs[0]
        input_ev = encode_sidecar_child_input_payload(spec)
        negative = {**VARIANT_A, "max_attempts": -1}
        # Each invalid scalar rejects at the V3-02 value gate with one
        # fixed value-free message naming only the expectation.
        with pytest.raises(ValueError, match="max_attempts must be at least 1"):
            _envelope_job(spec, input_hash=input_ev.sha256, **negative)
        for bad_ref in ("", "   "):
            with pytest.raises(ValueError, match="input_ref must be non-empty text"):
                _envelope_job(
                    spec,
                    input_hash=input_ev.sha256,
                    input_ref=bad_ref,
                    **VARIANT_A,
                )
        for bad_hash in ("A" * 64, "a" * 63, "z" * 64, "", "0" * 63 + "G"):
            with pytest.raises(
                ValueError, match="input_hash must be a lowercase SHA-256 hex digest"
            ):
                _envelope_job(spec, input_hash=bad_hash, **VARIANT_A)


def test_row_hash_drift_returns_none(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hash-drift.db") as scene:
        completion, _ = _committed(scene)
        _, rows = _variant_rows(completion, **VARIANT_A)
        for column in ("child_input_hash", "envelope_fingerprint"):
            drifted = copy.deepcopy(rows)
            drifted[0][column] = "0" * 64
            assert (
                validate_sidecar_child_binding_evidence_rows(completion, drifted)
                is None
            ), column


# --  5. the attempt bound beyond the signed 64-bit store range ------------------------


@pytest.mark.v3_characterization
def test_attempt_bound_beyond_signed_sqlite_range_admits_undecided(tmp_path):
    with c4b1._attempt_scene(tmp_path, "oversized.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        input_ev = encode_sidecar_child_input_payload(specs[0])
        # Current exact behavior, probed not assumed: 2**63 is one past
        # the signed 64-bit SQLite INTEGER maximum, yet the V3-02 value
        # gate accepts any int >= 1, the canonical JSON carries it, and
        # the complete detached batch admits.
        assert OVERSIZED_ATTEMPTS == 2**63
        job = _envelope_job(
            specs[0],
            input_hash=input_ev.sha256,
            max_attempts=OVERSIZED_ATTEMPTS,
            deadline_at=VARIANT_A["deadline_at"],
        )
        assert job.max_attempts == OVERSIZED_ATTEMPTS
        encode_sidecar_child_job_snapshot(job)
        path = scene.store.path
        before = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        _, rows = _variant_rows(
            completion, **{**VARIANT_A, "max_attempts": OVERSIZED_ATTEMPTS}
        )
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
        assert structure is not None
        assert [row.child_max_attempts for row in structure.rows] == [
            OVERSIZED_ATTEMPTS
        ] * len(specs)
        after = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        # Structurally admissible is recorded as exactly that — never
        # authorized. Whether any future writer could persist this
        # bound (a signed 64-bit column could not hold it) is an open
        # writer-side decision precisely because no writer exists;
        # nothing was written and no child was registered.
        assert after == before
        assert after["daily_review_sidecar_child_job_bindings"] == 0
        assert after["jobs"] == before["jobs"]


# --  6. a syntactically content-addressed reference is a candidate only ---------------


@pytest.mark.v3_characterization
def test_content_addressed_input_ref_stays_candidate_only(tmp_path):
    with c4b1._attempt_scene(tmp_path, "content-addressed.db") as scene:
        completion, _ = _committed(scene)
        _, plain = _variant_rows(completion, **VARIANT_A)
        addressed = CONTENT_ADDRESSED_PREFIX + plain[0]["child_input_payload_sha256"]
        path = scene.store.path
        before = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        # A reference derived from unit 1's exact input digest admits
        # as a plain candidate: the structural result carries it
        # verbatim, and every unit still carries its own genuine
        # per-unit input digest beside it.
        _, rows_ca = _variant_rows(completion, input_ref=addressed, **VARIANT_A)
        structure_ca = validate_sidecar_child_binding_evidence_rows(completion, rows_ca)
        assert structure_ca is not None
        assert all(row.child_input_ref == addressed for row in structure_ca.rows)
        assert (
            addressed
            == CONTENT_ADDRESSED_PREFIX + structure_ca.rows[0].child_input_hash
        )
        for row_ca, plain_row in zip(structure_ca.rows, plain):
            assert row_ca.child_input_hash == plain_row["child_input_payload_sha256"]
        # The codec has no resolver semantics at all: a reference whose
        # embedded digest matches no unit's input bytes admits just as
        # freely, carried verbatim — proof the reference is never
        # parsed, dereferenced, or proven by these layers.
        mismatched = CONTENT_ADDRESSED_PREFIX + "0" * 64
        _, rows_wrong = _variant_rows(completion, input_ref=mismatched, **VARIANT_A)
        structure_wrong = validate_sidecar_child_binding_evidence_rows(
            completion, rows_wrong
        )
        assert structure_wrong is not None
        assert all(row.child_input_ref == mismatched for row in structure_wrong.rows)
        for row_wrong, plain_row in zip(structure_wrong.rows, plain):
            assert row_wrong.child_input_hash == plain_row["child_input_payload_sha256"]
        # No namespace, publication, or resolution happened anywhere:
        # a matching digest alone still proves nothing about durable
        # bytes, and nothing was written or registered.
        after = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        assert after == before
        assert after["daily_review_sidecar_child_job_bindings"] == 0


# --  7. explicit non-duplication of d3b-owned drift coverage --------------------------


def test_source_and_handle_drift_stays_owned_by_the_d3b_suite():
    """The drift gap is covered by the named d3b tests, not repeated.

    Genuine-source and embedded-handle drift against a different or
    mutated completion — cross-scene aliasing, source subsets, altered
    adjacent or embedded handles, nested handle mutation at the source
    entry — is owned by the focused d3b suite. This guard makes that
    ownership explicit and fails if any owner is renamed away.
    """

    for name in _D3B_DRIFT_OWNERS:
        owner = getattr(d3b, name, None)
        assert callable(owner), name
