"""Hermetic V3-04V3d2 future child-registration contract characterization.

The frozen contract
``docs/architecture/2026-10-11-v3-04v3d2-child-registration-contract.md``
adds no production surface: this suite characterizes only what already
exists. Every test runs against an explicit isolated temporary V3 store
under ``tmp_path`` (never the live DB). The mandatory acceptance matrix:
the unchanged c4d1 projection over one genuine committed c4c2 completion
(minted through the real predecessor chain, loaded file-direct from the
focused c4c2 suite) is pure and complete — one specification per
canonical descriptor unit in ordinal order, each bound to its exact
accepted proof and handle, deterministic on replay, and performing zero
durable writes; the projected specifications carry no job-envelope or
input-evidence field and share no field with the ``DomainJob``
constructor contract; ``DomainJob`` itself cannot be constructed without
its complete strict envelope (missing or absent scheduling, attempt,
input-ref/hash, and creation evidence reject); generic
``JobRepository.create`` — exercised only with generic scheduled test
jobs, never a child job — commits exactly one row per call under its own
transaction, replays the exact stored snapshot without a second row,
raises a typed conflict on job-id/idempotency-key collision that rolls
back only its own row, and a later collision in a create loop leaves
every earlier committed row in place, which is precisely the absent
atomic all-unit registration; and the narrow targeted guards prove the
known ``jobs`` and sidecar occurrence/checkpoint tables carry no
parent/unit/proof/handle child-binding column, that no relation other
than the schema-only V3-04V3d3a child-binding table carries the
defining child-reference columns (that table adds DDL shape only,
never a write API), and that
no repository write surface or the ``create`` signature exposes
a child registration or batch seam — each an absence assertion an
unrelated future schema or API addition cannot trip (V3-04V3d4c2
later added the one deliberate registration writer, constructed by
the store factory per open and reachable only through the private
``_child_registration_repository`` field; every public store surface
stays free of the seam tokens). The c4d1
no-write/completeness proof and the per-row partial-batch
characterization carry the ``v3_characterization`` marker so the CI
gate exercises this slice. No child
``DomainJob`` is ever constructed, no provider, Agent, runtime,
network, or ``data/`` surface is touched, and no copied specification
is ever used as a write authorization.
"""

import dataclasses
import importlib.util
import inspect
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trader.application import project_sidecar_child_job_specs
from trader.jobs import (
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.persistence import CandidateStore, JobCreateConflict
from trader.persistence.job_repository import JobRepository

# The focused c4c2 suite is the single source of the genuine completion
# scene harness (which itself loads the c4c1, c4b3b, c4b2, and c4b1
# suites); loading it file-direct keeps this suite synchronized with the
# real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_registration_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4c1.c4b1

NOW = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
SHA_A = "a" * 64
SHA_B = "b" * 64

#: Every durable table the genuine completion scene can touch; the
#: projection purity check counts them all before and after projecting.
#: The schema-only V3-04V3d3a binding table is included: no code path
#: of this generation writes it, so its count must stay unchanged too.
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

#: Child-binding columns the future registration relation would need;
#: none may exist on the current ``jobs`` projection.
_FORBIDDEN_JOBS_CHILD_COLUMNS = (
    "parent_job_id",
    "unit_id",
    "child_job_id",
    "source_checkpoint_id",
    "checkpoint_id",
    "spec_id",
    "spec_fingerprint",
    "descriptor_id",
    "descriptor_fingerprint",
    "inventory_id",
    "proof_id",
    "proof_fingerprint",
    "accepted_external_handle",
    "envelope_fingerprint",
)

#: Child-binding markers that must not appear on the current sidecar
#: occurrence/checkpoint relations either (the legitimate
#: ``parent_job_id``/``parent_job_fingerprint`` pair is the parent
#: binding, not a child one).
_FORBIDDEN_SIDECAR_CHILD_COLUMNS = (
    "child_job_id",
    "unit_id",
    "spec_id",
    "spec_fingerprint",
    "proof_id",
    "proof_fingerprint",
    "accepted_external_handle",
    "envelope_fingerprint",
    "input_ref",
    "input_hash",
)

#: Child-registration/batch write-seam tokens. Targeted absence only:
#: an unrelated future relation or method cannot match them.
_SEAM_NAME_TOKENS = (
    "child_registration",
    "child_binding",
    "register_child",
    "register_children",
    "create_children",
    "batch_create",
)

#: The V3-04V3d3a schema-only child-binding relation: generation 14
#: added its DDL shape alone, with no writer, reader, or repository
#: seam. The absence guard below exempts exactly this one table from
#: the child-reference-column edge and the no-write-API guard still
#: holds unchanged.
_CHILD_BINDING_TABLE = "daily_review_sidecar_child_job_bindings"

#: The defining child-reference columns of the future immutable
#: per-unit binding relation.
_CHILD_RELATION_COLUMNS = (
    "child_job_id",
    "child_job_fingerprint",
    "child_registration_id",
)

#: The nine strictly required ``DomainJob`` constructor fields.
_DOMAIN_ENVELOPE_FIELDS = (
    "identity",
    "status",
    "scheduled_at",
    "deadline_at",
    "attempt_count",
    "max_attempts",
    "input_ref",
    "input_hash",
    "created_at",
)


# -- scene and value plumbing ------------------------------------------------


def _committed(scene):
    """One genuine committed completion and its accepted inventory."""

    inventory = c4c2._accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result, inventory


def _proof_for(inventory, unit):
    for proof in inventory.proofs:
        request = proof.attempt_record.authorization.provider_request
        if request.unit_id == unit.unit_id:
            return proof
    raise AssertionError("no proof for the requested unit")


def _generic_job_fields(
    job_id: str = "job-generic-1",
    idempotency_key: str = "idem-generic-1",
) -> dict:
    """The complete envelope of one generic scheduled test job.

    Deliberately generic (a T-2 research candidate subject): this suite
    never constructs the prospective ``daily_review.sidecar.child``
    type or any identity projected by a specification.
    """

    return {
        "identity": JobIdentity(
            job_id=job_id,
            job_type="t2.research",
            subject_type=JobSubjectType.CANDIDATE,
            subject_id="candidate-generic-1",
            idempotency_key=idempotency_key,
        ),
        "status": JobStatus.SCHEDULED,
        "scheduled_at": NOW + timedelta(minutes=10),
        "deadline_at": NOW + timedelta(hours=2),
        "attempt_count": 0,
        "max_attempts": 3,
        "input_ref": "runs/run-generic/research/candidate-generic-1.json",
        "input_hash": SHA_A,
        "created_at": NOW - timedelta(minutes=5),
    }


def _generic_scheduled_job(
    job_id: str = "job-generic-1",
    idempotency_key: str = "idem-generic-1",
    **overrides,
) -> DomainJob:
    fields = _generic_job_fields(job_id, idempotency_key)
    fields.update(overrides)
    return DomainJob(**fields)


def _open(tmp_path, name: str = "v3-registration.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _columns(store: CandidateStore, table: str) -> set[str]:
    return {
        str(row["name"])
        for row in store.conn.execute(f"PRAGMA table_info({table})")
    }


def _public_names(value: object) -> set[str]:
    return {name for name in dir(value) if not name.startswith("_")}


# -- 1. the c4d1 projection is pure and complete ---------------------------------------


def test_projection_covers_the_complete_ordered_descriptor_unit_set(tmp_path):
    with c4b1._attempt_scene(tmp_path, "complete.db") as scene:
        completion, inventory = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        units = inventory.spawn_intent_result.descriptor.spawn_units
        assert len(specs) == len(units) == 4
        assert [spec.unit.unit_id for spec in specs] == [
            unit.unit_id for unit in units
        ]
        assert [spec.unit.ordinal for spec in specs] == [1, 2, 3, 4]
        for spec, unit in zip(specs, units):
            proof = _proof_for(inventory, unit)
            assert spec.unit == unit
            assert spec.proof_id == proof.proof_id
            assert spec.proof_fingerprint == proof.proof_fingerprint
            assert spec.accepted_external_handle == (
                proof.justified_external_handle
            )
            assert proof.effect_disposition.value == "accepted"
        # One complete non-truncated set: every prospective identity is
        # distinct, so no unit was dropped, merged, or duplicated.
        assert len({spec.spec_id for spec in specs}) == 4
        assert len({spec.job_identity.job_id for spec in specs}) == 4
        assert len({spec.job_identity.idempotency_key for spec in specs}) == 4


@pytest.mark.v3_characterization
def test_projection_is_pure_over_the_durable_store(tmp_path):
    with c4b1._attempt_scene(tmp_path, "pure.db") as scene:
        completion, _ = _committed(scene)
        path = scene.store.path
        before = {
            table: c4c2._row_count(path, table) for table in _DURABLE_TABLES
        }
        first = project_sidecar_child_job_specs(completion)
        assert first
        after = {
            table: c4c2._row_count(path, table) for table in _DURABLE_TABLES
        }
        assert after == before
        # The same genuine completion reprojects the identical pure set.
        second = project_sidecar_child_job_specs(completion)
        assert first == second
        assert [spec.spec_fingerprint for spec in first] == [
            spec.spec_fingerprint for spec in second
        ]


# -- 2. projected specifications lack the job envelope and input evidence --------------


def test_specs_lack_every_job_envelope_and_input_field(tmp_path):
    with c4b1._attempt_scene(tmp_path, "envelope.db") as scene:
        completion, _ = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        for spec in specs:
            names = {field.name for field in dataclasses.fields(spec)}
            for missing in (
                "status",
                "scheduled_at",
                "deadline_at",
                "attempt_count",
                "max_attempts",
                "created_at",
                "input_ref",
                "input_hash",
                "claim_token",
                "lease_owner",
                "lease_until",
                "output_ref",
                "output_hash",
            ):
                assert missing not in names, missing
        # Nothing the strict DomainJob constructor requires exists on a
        # specification: the projection supplies no envelope and no
        # materialized input evidence at all.
        spec_names = {field.name for field in dataclasses.fields(specs[0])}
        assert set(_DOMAIN_ENVELOPE_FIELDS).isdisjoint(spec_names)


# -- 3. DomainJob requires its complete strict envelope -------------------------------


@pytest.mark.parametrize("missing", _DOMAIN_ENVELOPE_FIELDS)
def test_domain_job_cannot_be_constructed_without_the_envelope(missing):
    fields = _generic_job_fields()
    fields.pop(missing)
    with pytest.raises(TypeError):
        DomainJob(**fields)


@pytest.mark.parametrize("absent", _DOMAIN_ENVELOPE_FIELDS)
def test_domain_job_rejects_absent_envelope_values(absent):
    with pytest.raises(ValueError):
        _generic_scheduled_job(**{absent: None})


# -- 4. generic JobRepository.create: per-row commit, replay, collision ----------------


def test_create_commits_one_row_per_call_under_its_own_commit(tmp_path):
    path = tmp_path / "per-row.db"
    with CandidateStore.open(path) as store:
        jobs = store.job_repository()
        first = jobs.create(_generic_scheduled_job())
        # A concurrent second connection on the same store file already
        # sees the row: each create finished its own BEGIN
        # IMMEDIATE/COMMIT before returning.
        with CandidateStore.open(path) as rival:
            assert rival.job_repository().get("job-generic-1") == first
        second = jobs.create(
            _generic_scheduled_job("job-generic-2", "idem-generic-2")
        )
        with CandidateStore.open(path) as rival:
            assert rival.job_repository().get("job-generic-2") == second
        assert jobs.get("job-generic-1") == first
        assert c4c2._row_count(path, "jobs") == 2


def test_create_exact_replay_returns_the_stored_snapshot(tmp_path):
    with _open(tmp_path, "replay.db") as store:
        jobs = store.job_repository()
        created = jobs.create(_generic_scheduled_job())
        replay = jobs.create(_generic_scheduled_job())
        assert replay == created
        assert jobs.get_by_idempotency_key("idem-generic-1") == created
        assert c4c2._row_count(store.path, "jobs") == 1


def test_create_collision_is_typed_and_rolls_back_only_its_own_row(tmp_path):
    with _open(tmp_path, "collision.db") as store:
        jobs = store.job_repository()
        original = jobs.create(_generic_scheduled_job())
        # Same job_id with any different persisted field...
        with pytest.raises(JobCreateConflict):
            jobs.create(
                _generic_scheduled_job(
                    idempotency_key="idem-other", input_hash=SHA_B
                )
            )
        # ...and a different job_id under the same idempotency key.
        with pytest.raises(JobCreateConflict):
            jobs.create(_generic_scheduled_job("job-generic-2"))
        assert jobs.get("job-generic-1") == original
        assert c4c2._row_count(store.path, "jobs") == 1
        # The failed creates closed their own transactions and fenced
        # nothing else: the store stays writable.
        jobs.create(_generic_scheduled_job("job-generic-3", "idem-generic-3"))
        assert c4c2._row_count(store.path, "jobs") == 2


@pytest.mark.v3_characterization
def test_a_later_collision_in_a_create_loop_keeps_earlier_rows(tmp_path):
    with _open(tmp_path, "partial-batch.db") as store:
        jobs = store.job_repository()
        first = jobs.create(
            _generic_scheduled_job("job-generic-1", "idem-generic-1")
        )
        second = jobs.create(
            _generic_scheduled_job("job-generic-2", "idem-generic-2")
        )
        with pytest.raises(JobCreateConflict):
            jobs.create(
                _generic_scheduled_job("job-generic-3", "idem-generic-2")
            )
        # The failed third create rolled back only itself: the two
        # earlier committed rows survive and the missing third row is
        # exactly the partial batch the frozen contract describes —
        # sequential creates cannot implement an all-unit registration.
        assert jobs.get("job-generic-1") == first
        assert jobs.get("job-generic-2") == second
        assert jobs.get("job-generic-3") is None
        assert jobs.get_by_idempotency_key("idem-generic-2") == second
        assert c4c2._row_count(store.path, "jobs") == 2


def test_create_exposes_no_batch_or_binding_parameter():
    assert list(inspect.signature(JobRepository.create).parameters) == [
        "self",
        "job",
    ]


# -- 5. narrow current schema and public API guard -------------------------------------


def test_jobs_projection_lacks_child_binding_evidence(tmp_path):
    with _open(tmp_path, "schema.db") as store:
        columns = _columns(store, "jobs")
    for forbidden in _FORBIDDEN_JOBS_CHILD_COLUMNS:
        assert forbidden not in columns, forbidden


def test_no_current_relation_is_a_child_registration_binding(tmp_path):
    with _open(tmp_path, "relations.db") as store:
        tables = {
            str(row[0])
            for row in store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        table_columns = {
            table: _columns(store, table) for table in sorted(tables)
        }
    # Targeted absence of the specific future seam only: no relation is
    # named for child registration and none carries the defining
    # child-reference columns, so an unrelated future table or column
    # cannot trip either edge. The one exception is the schema-only
    # V3-04V3d3a binding relation, which may carry exactly the
    # child-job reference columns of that DDL shape; every other
    # relation must stay free of all three, and even the binding table
    # never carries a child_registration_id column.
    for name in tables:
        for token in _SEAM_NAME_TOKENS:
            assert token not in name, (name, token)
    for name, columns in table_columns.items():
        if name == _CHILD_BINDING_TABLE:
            continue
        for forbidden in _CHILD_RELATION_COLUMNS:
            assert forbidden not in columns, (name, forbidden)
    assert {
        name
        for name, columns in table_columns.items()
        if "child_job_id" in columns or "child_job_fingerprint" in columns
    } == {_CHILD_BINDING_TABLE}
    assert "child_registration_id" not in (
        table_columns[_CHILD_BINDING_TABLE]
    )
    # The known sidecar relations carry only the parent binding, never
    # child unit/proof/handle/envelope/input evidence.
    for columns in (
        table_columns["daily_review_sidecar_checkpoints"],
        table_columns["daily_review_sidecar_occurrences"],
    ):
        for forbidden in _FORBIDDEN_SIDECAR_CHILD_COLUMNS:
            assert forbidden not in columns, forbidden


def test_the_child_registration_seam_exists_exactly_once(tmp_path):
    """The V3-04V3d4c2 seam is the one deliberate private write surface.

    The original d2 guard froze the absent write surface until the
    registration PR deliberately added it; V3-04V3d4c2 is that PR. The
    seam exists exactly once — the one repository constructed by the
    store factory per open and reachable only through the private
    ``_child_registration_repository`` field consumed by the one
    application registration seam — while ``CandidateStore`` and every
    store instance keep their public names free of every seam token
    (the frozen d3c-family surface guards hold that edge), and the
    generic ``JobRepository``/``create`` signature and the sidecar
    repository stay free of any child-registration or batch write
    surface.
    """
    from trader.persistence.sidecar_child_registration_store import (
        SidecarChildRegistrationRepository,
    )

    with _open(tmp_path, "api.db") as store:
        repository = store._child_registration_repository
        assert type(repository) is SidecarChildRegistrationRepository
        # The one public batch method; no other public write surface.
        assert _public_names(repository) == {
            "register_sidecar_child_job_batch"
        }
        surfaces = (
            JobRepository,
            store.job_repository(),
            store.sidecar_repository(),
            repository,
        )
        for surface in surfaces:
            for name in _public_names(surface):
                for token in _SEAM_NAME_TOKENS:
                    assert token not in name, (name, token)
        assert list(inspect.signature(JobRepository.create).parameters) == [
            "self",
            "job",
        ]
        # No public store-level name carries any seam token: the
        # writer is reachable only through the private field.
        for surface in (CandidateStore, store):
            for name in _public_names(surface):
                for token in _SEAM_NAME_TOKENS:
                    assert token not in name, (name, token)
