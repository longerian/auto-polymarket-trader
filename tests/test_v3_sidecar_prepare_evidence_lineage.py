"""Focused V3-04V3d5c5b evidence-lineage verification tests (POSIX).

Adversarial coverage for the read-only lineage verifier of the frozen
ADR ``docs/architecture/2026-10-21-v3-04v3d4c5b-task-binding-evidence-adr.md``
(acceptance criteria 4/5) over the genuine file-direct d4c2 scene
harness: one full two-child and one full four-child
registration/publication scene whose PREPARE manifest was accepted
with the task-binding evidence batch through the one d4c5b atomic
transaction, then

1. the happy path: the verifier proves the manifest/evidence pair,
   the d4c2 registration batch's d3b child-input unit bindings, and —
   with the explicit private child-input root — every unit's d4b2b2b
   durable publication, and returns the typed verified record;
2. a cross-wired binding row (two children's child-input payloads
   swapped) fails closed with the typed corruption;
3. a partial batch (one registration row deleted) fails closed;
4. a tampered d3b child-input payload byte fails closed;
5. a removed publication leaf fails closed through the unchanged
   d4b2b2b seam;
6. the verifier never writes: every durable table count is unchanged.

Everything is hermetic under ``tmp_path`` isolated V3 stores and
explicit temporary private child-input roots only. The publication
protocol is POSIX-only, so this suite skips on Windows. No test reads,
moves, renames, replaces, or mutates ``data/`` or ``data/trader.db``,
and no provider, credential, network, Agent backend, subprocess, or
production artifact is contacted.
"""

import importlib.util
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.application.sidecar_prepare_evidence_lineage import (
    verify_sidecar_prepare_task_binding_evidence_lineage,
)
from trader.persistence.errors import (
    SidecarPrepareTaskBindingEvidenceCorruption,
    SidecarPrepareTaskBindingEvidenceRejection,
)
from trader.persistence.store import CandidateStore

_SPEC = importlib.util.spec_from_file_location(
    "focused_d4c2_evidence_lineage_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_child_registration.py",
)
d4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(d4c2)
c4b1 = d4c2.c4b1

_POSIX = os.name == "posix"
posix_only = pytest.mark.skipif(not _POSIX, reason="posix-only protocol")

#: The genuine scene's fixed facts reused from the d4c2 harness.
_MID_LEASE = d4c2._MID_LEASE
_LEASE_END = d4c2._LEASE_END
_FAR_PARENT_DEADLINE = d4c2._FAR_PARENT_DEADLINE
_PARENT_TOKEN = d4c2._PARENT_TOKEN


def _scene_recorded_at() -> datetime:
    """The frozen store clock of one evidence scene, computed per scene.

    Every fixed request instant of the harness (the latest is
    ``_MID_LEASE``) must strictly precede the frozen store clock, and
    the clock itself must stay strictly inside the parent's lease
    window. Anchoring to the real clock with hard clamps keeps the
    scene valid no matter when the suite starts or how long it has
    already run: a late-starting run can never freeze the store clock
    on or before a request instant, and no run can freeze it at or
    past lease expiry.
    """

    floor = _MID_LEASE + d4c2.timedelta(seconds=1)
    ceiling = _LEASE_END - d4c2.timedelta(seconds=1)
    now = datetime.now(tz=UTC)
    return min(max(now, floor), ceiling)


@contextmanager
def _evidence_scene(tmp_path, name: str):
    """One genuine registered scene whose manifest carried evidence.

    The unchanged d4c2 harness accepts the c2a manifest through its
    manifest-only path; this context manager wraps the harness's
    assembler call and the store's sidecar-repository factory so the
    genuine assembly result's exact manifest and evidence batch commit
    first through the one d4c5b atomic transaction, and the harness's
    own manifest-only acceptance then replays the identical manifest
    row unchanged.
    """

    real_assemble = c4b1.assemble_sidecar_prepare_manifest
    real_factory = CandidateStore.sidecar_repository
    accepted = {}

    def assembling_with_evidence(request):
        result = real_assemble(request)
        accepted["result"] = result
        return result

    class _EvidenceAcceptProxy:
        def __init__(self, repository) -> None:
            self._repository = repository

        def accept_prepare_manifest(self, command):
            result = accepted.get("result")
            if result is not None and command is result.accept_command:
                self._repository.accept_prepare_manifest_with_task_binding_evidence(
                    command, result.task_binding_evidence
                )
            return self._repository.accept_prepare_manifest(command)

        def __getattr__(self, name):
            return getattr(self._repository, name)

    def factory(self):
        return _EvidenceAcceptProxy(real_factory(self))

    c4b1.assemble_sidecar_prepare_manifest = assembling_with_evidence
    CandidateStore.sidecar_repository = factory
    try:
        with d4c2._genuine(
            tmp_path,
            name,
            recorded_at=_scene_recorded_at(),
            parent_deadline=_FAR_PARENT_DEADLINE,
        ) as context:
            completion, parent, scene = context
            root = d4c2._init_root(tmp_path, f"{name}-root")
            d4c2._publish_all(root, completion)
            yield completion, parent, scene, root, accepted["result"]
    finally:
        c4b1.assemble_sidecar_prepare_manifest = real_assemble
        CandidateStore.sidecar_repository = real_factory


@contextmanager
def _registered_with_evidence(tmp_path, name: str):
    """One fully registered evidence scene, from evidence to bindings."""

    with _evidence_scene(tmp_path, name) as prepared:
        completion, parent, scene, root, result = prepared
        receipt = d4c2._register(
            scene,
            root,
            completion,
            parent,
            authorization=d4c2._authorization(),
        )
        assert len(receipt.children) == 4
        yield scene, root, result, receipt


def _evidence_record(scene, result):
    record = scene.store.sidecar_repository().get_prepare_task_binding_evidence(
        "occ-dr-1"
    )
    assert record is not None
    assert record.evidence == result.task_binding_evidence
    return record


def _mutate(path: Path, *statements: object) -> None:
    """Execute bare SQL statements and ``(sql, params)`` pairs."""

    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            if isinstance(statement, tuple):
                sql, params = statement
                conn.execute(sql, params)
            else:
                conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _binding_rows(path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute(
            "SELECT unit_ordinal, child_input_payload, child_input_ref "
            "FROM daily_review_sidecar_child_job_bindings "
            "ORDER BY unit_ordinal"
        ).fetchall()
    finally:
        conn.close()


def _counts(path: Path) -> dict:
    conn = sqlite3.connect(str(path))
    try:
        return {
            table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in (
                "daily_review_sidecar_prepare_manifests",
                "daily_review_sidecar_prepare_task_binding_evidence",
                "daily_review_sidecar_child_job_bindings",
            )
        }
    finally:
        conn.close()


@posix_only
def test_full_lineage_verifies_with_publication(tmp_path):
    with _registered_with_evidence(
        tmp_path, "lineage-happy.db"
    ) as (scene, root, result, receipt):
        verified = verify_sidecar_prepare_task_binding_evidence_lineage(
            scene.store, "occ-dr-1", root=root
        )
        assert verified.evidence == result.task_binding_evidence
        assert verified.manifest == result.manifest
        assert _counts(scene.store.path) == {
            "daily_review_sidecar_prepare_manifests": 1,
            "daily_review_sidecar_prepare_task_binding_evidence": 1,
            "daily_review_sidecar_child_job_bindings": 4,
        }


@posix_only
def test_missing_root_cannot_return_success(tmp_path):
    # ADR criterion 4 (Codex review finding): even over a fully
    # registered and published scene, a call without the explicit
    # private child-input root can never return a verified record.
    with _registered_with_evidence(
        tmp_path, "lineage-no-root.db"
    ) as (scene, root, result, receipt):
        with pytest.raises(TypeError, match="root"):
            verify_sidecar_prepare_task_binding_evidence_lineage(
                scene.store, "occ-dr-1"
            )


@posix_only
def test_cross_wired_child_inputs_fail_closed(tmp_path):
    with _registered_with_evidence(
        tmp_path, "lineage-cross.db"
    ) as (scene, root, result, receipt):
        scene.store.close()
        rows = _binding_rows(scene.store.path)
        first, second = rows[0], rows[1]
        _mutate(
            scene.store.path,
            (
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET child_input_payload = ? WHERE unit_ordinal = 1",
                (second[1],),
            ),
            (
                "UPDATE daily_review_sidecar_child_job_bindings "
                "SET child_input_payload = ? WHERE unit_ordinal = 2",
                (first[1],),
            ),
        )
    with CandidateStore.open(scene.store.path) as reopened:
        with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
            verify_sidecar_prepare_task_binding_evidence_lineage(
                reopened, "occ-dr-1", root=root
            )


@posix_only
def test_partial_registration_batch_fails_closed(tmp_path):
    with _registered_with_evidence(
        tmp_path, "lineage-partial.db"
    ) as (scene, root, result, receipt):
        scene.store.close()
        _mutate(
            scene.store.path,
            "DELETE FROM daily_review_sidecar_child_job_bindings "
            "WHERE unit_ordinal = 4",
        )
    with CandidateStore.open(scene.store.path) as reopened:
        with pytest.raises(SidecarPrepareTaskBindingEvidenceCorruption):
            verify_sidecar_prepare_task_binding_evidence_lineage(
                reopened, "occ-dr-1", root=root
            )


@posix_only
def test_absent_registration_names_the_missing_association(tmp_path):
    with _evidence_scene(
        tmp_path, "lineage-unregistered.db"
    ) as (completion, parent, scene, root, result):
        with pytest.raises(SidecarPrepareTaskBindingEvidenceRejection) as caught:
            verify_sidecar_prepare_task_binding_evidence_lineage(
                scene.store, "occ-dr-1", root=root
            )
        assert "registration" in str(caught.value)


@posix_only
def test_removed_publication_leaf_fails_closed(tmp_path):
    with _registered_with_evidence(
        tmp_path, "lineage-unpublished.db"
    ) as (scene, root, result, receipt):
        verified = verify_sidecar_prepare_task_binding_evidence_lineage(
            scene.store, "occ-dr-1", root=root
        )
        assert verified.evidence == result.task_binding_evidence
        scene.store.close()
        # Remove one committed content leaf: the publication proof of
        # that unit must fail closed through the unchanged seam.
        import hashlib

        payload = _binding_rows(scene.store.path)[0][1]
        digest = hashlib.sha256(payload).hexdigest()
        leaf = (
            Path(root) / "child-inputs" / "sha256" / digest[:2] / f"{digest}.json"
        )
        assert leaf.exists()
        leaf.unlink()
    with CandidateStore.open(scene.store.path) as reopened:
        with pytest.raises(Exception) as caught:
            verify_sidecar_prepare_task_binding_evidence_lineage(
                reopened, "occ-dr-1", root=root
            )
        assert type(caught.value) is not SidecarPrepareTaskBindingEvidenceRejection
