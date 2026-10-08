"""Hermetic V3-04V3c4b3a provider-neutral one-unit spawn
reconciliation truth tests.

Every test runs against an explicit isolated temporary V3 store under
``tmp_path`` (never the live DB) and proves the c4b3a boundary against
the real repository over genuine c4b2 provider attempt/outcome pairs
minted by the unchanged predecessor executor, loaded file-direct from
the focused c4b2 suite: the terminal-original/terminal-reconciled/
appended/replayed dispositions with their exact zero-or-one query and
zero-write rules, the complete accepted/rejected/provider-unknown/
absent/exception/timeout/cancelled/malformed normalization matrix,
append-only history with exact replay, terminal conflict, handle
aliasing across both tables, the bounded service's no-retry flow under
every injected store failure and commit uncertainty, the canonical
strict codec under every hostile shape, the one-object command/request/
query capability defenses, secret-safe fixed errors and reprs, and the
closed source/import/API surface — including byte-for-byte predecessor
source identity. The review-round-1 regressions additionally prove
that structurally injected history (drifted binding, wrong shape,
over-bound, constructor-invalid, duplicate, out-of-order, or
conflictingly terminal) fails closed on zero queries, that one minted
request object grants exactly one provider query across its whole
lifetime, and that every non-terminal-original result carries the
exact request of its observation. Only hermetic in-memory fake ports
run here; no real
provider, network, process, credential, filesystem-under-test, Agent,
backend, runtime, spawn call, V2, or production surface is touched, no
effect-proof capability exists, and exactly-once external effects are
never claimed.
"""

import ast
import contextlib
import copy
import dataclasses
import hashlib
import importlib.util
import json
import pickle
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.application import (
    ReconcileSidecarSpawnOutcome,
    SidecarSpawnProviderReconciliationCancelled,
    SidecarSpawnProviderReconciliationCommitUnknown,
    SidecarSpawnProviderReconciliationDecision,
    SidecarSpawnProviderReconciliationDisposition,
    SidecarSpawnProviderReconciliationEvidence,
    SidecarSpawnProviderReconciliationResult,
    SidecarSpawnProviderReconciliationService,
    SidecarSpawnProviderReconciliationTimeout,
)
from trader.application.sidecar_spawn_provider_reconciliation import (
    _mint_reconcile_sidecar_spawn_outcome,
)
from trader.persistence import CandidateStore
from trader.persistence.errors import (
    SidecarSpawnProviderReconciliationConflict,
    SidecarSpawnProviderReconciliationCorruption,
    SidecarSpawnProviderReconciliationRejection,
    SidecarStoreError,
)
from trader.persistence.sidecar_spawn_provider_outcome import (
    SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE,
    build_sidecar_spawn_provider_binding,
)
from trader.persistence.sidecar_spawn_provider_reconciliation import (
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_DEPTH,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_LIST_LENGTH,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE,
    SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE,
    SidecarSpawnProviderReconciliationBinding,
    SidecarSpawnProviderReconciliationLookupContract,
    SidecarSpawnProviderReconciliationObservationRecord,
    SidecarSpawnProviderReconciliationUnknownReason,
    _mint_spawn_provider_reconciliation_command,
    _SidecarSpawnProviderReconciliationCommand,
    build_sidecar_spawn_provider_reconciliation_binding,
    build_sidecar_spawn_provider_reconciliation_observation,
    build_sidecar_spawn_provider_reconciliation_request,
    decode_sidecar_spawn_provider_reconciliation_row,
    sidecar_spawn_provider_outcome_record_binds_attempt,
    sidecar_spawn_provider_reconciliation_request_binds_pair,
    sidecar_spawn_provider_reconciliation_row,
)

# The focused c4b2 suite is the single source of the genuine
# predecessor scene harness; loading it file-direct keeps this suite
# synchronized with the real c4a/c4b1/c4b2 chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4b2_reconciliation_scene",
    Path(__file__).resolve().parent
    / "test_v3_sidecar_spawn_provider_outcome.py",
)
c4b2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4b2)
c4b1 = c4b2.c4b1

NOW = c4b1.NOW
DISPATCH_AT = c4b2.DISPATCH_AT
OWNER_A = c4b1.OWNER_A
SHA_A = c4b1.SHA_A
BINDING = c4b2.BINDING
OTHER_PROVIDER_BINDING = build_sidecar_spawn_provider_binding(
    provider_id="evil-provider", adapter_id="hostile-adapter"
)
RECONCILIATION_BINDING = (
    build_sidecar_spawn_provider_reconciliation_binding(
        spawn_provider_binding=BINDING
    )
)
OTHER_RECONCILIATION_BINDING = (
    build_sidecar_spawn_provider_reconciliation_binding(
        spawn_provider_binding=OTHER_PROVIDER_BINDING
    )
)

#: Predecessor source digests at the frozen plan commit 3a9b288; this
#: slice must leave every one of these modules byte-for-byte unchanged.
_PREDECESSOR_SOURCE_DIGESTS = {
    "trader/application/sidecar_spawn_intent.py": (
        "ea758b1ba68d33a3ccf446a44d18d10d14371964d17e80b04f24077a68fed126"
    ),
    "trader/application/sidecar_spawn_attempt_request.py": (
        "e77eefb5d3ec1c48c4acd941f5f30a38396ea7c6819d2addad585e3fa6d1ef24"
    ),
    "trader/application/sidecar_spawn_provider_outcome.py": (
        "cdb6ce6fe7c810c59407f6bd7e7282fe4ed0834a258604cbe7e01bb31e80b9c7"
    ),
    "trader/persistence/sidecar_spawn_attempt_request.py": (
        "1f763caf532760daa9aaa94938dc6d79400c150310d9ab80dcdd7f96feea2355"
    ),
    "trader/persistence/sidecar_spawn_provider_outcome.py": (
        "60cfbcdbaf839048b307c9b518589a54f2fcdf376a225b84ae7e9a315891a24b"
    ),
    "trader/persistence/sidecar_checkpoint.py": (
        "104961c9b006c55a7cf27e23b71c0c91345b3dc09a6736fd912bc895ba9700d2"
    ),
    "trader/persistence/sidecar_prepare_manifest.py": (
        "84f51da806dc06840a2cc125834c5124d055f4630eb52d4e48d95c5fb8e4ec76"
    ),
}


# -- scene and fake plumbing ---------------------------------------------------------


class _FakeReconciliationPort:
    """Hermetic in-memory double of the narrow read-only port."""

    def __init__(self, behavior, binding=RECONCILIATION_BINDING) -> None:
        self._behavior = behavior
        self._binding = binding
        self.calls = 0
        self.requests: list = []

    @property
    def binding(self) -> SidecarSpawnProviderReconciliationBinding:
        return self._binding

    def reconcile(self, request):
        self.calls += 1
        self.requests.append(request)
        return self._behavior(request)


def _evidence_accepted(request):
    return SidecarSpawnProviderReconciliationEvidence(
        request=request,
        decision=SidecarSpawnProviderReconciliationDecision.ACCEPTED,
        observed_at=datetime.now(UTC),
        external_handle="reconciled-run-1",
    )


def _evidence_rejected(request):
    return SidecarSpawnProviderReconciliationEvidence(
        request=request,
        decision=SidecarSpawnProviderReconciliationDecision.REJECTED,
        observed_at=datetime.now(UTC),
    )


def _evidence_unknown(request):
    return SidecarSpawnProviderReconciliationEvidence(
        request=request,
        decision=SidecarSpawnProviderReconciliationDecision.UNKNOWN,
        observed_at=datetime.now(UTC),
    )


def _absent(request):
    return None


def _boom(request):
    raise RuntimeError("secret SENTINEL reconciliation failure")


def _timeout(request):
    raise SidecarSpawnProviderReconciliationTimeout()


def _cancelled(request):
    raise SidecarSpawnProviderReconciliationCancelled()


def _wrong_type(request):
    return {"decision": "accepted", "handle": "forged"}


class _CountingRepository:
    """Test-only persistence port wrapper delegating to the real
    repository."""

    def __init__(self, repository) -> None:
        self._repository = repository
        self.get_attempt_calls = 0
        self.get_outcome_calls = 0
        self.list_calls = 0
        self.append_calls = 0
        self.get_observation_calls = 0

    def get_spawn_provider_attempt(self, provider_idempotency_key):
        self.get_attempt_calls += 1
        return self._repository.get_spawn_provider_attempt(
            provider_idempotency_key
        )

    def get_spawn_provider_outcome(self, authorization_id):
        self.get_outcome_calls += 1
        return self._repository.get_spawn_provider_outcome(
            authorization_id
        )

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.list_calls += 1
        return self._repository.list_spawn_provider_reconciliations(
            authorization_id
        )

    def append_spawn_provider_reconciliation(self, command):
        self.append_calls += 1
        return self._repository.append_spawn_provider_reconciliation(
            command
        )

    def get_spawn_provider_reconciliation(self, observation_id):
        self.get_observation_calls += 1
        return self._repository.get_spawn_provider_reconciliation(
            observation_id
        )


class _UncertainAppendRepository(_CountingRepository):
    """The observation append commits — then reports an unknown
    outcome."""

    def append_spawn_provider_reconciliation(self, command):
        self.append_calls += 1
        self._repository.append_spawn_provider_reconciliation(command)
        raise SidecarStoreError("injected unknown observation commit")


class _FailingAppendRepository(_CountingRepository):
    """The observation append fails before any write."""

    def append_spawn_provider_reconciliation(self, command):
        self.append_calls += 1
        raise SidecarStoreError("injected pre-append failure")


class _CorruptingReadRepository(_CountingRepository):
    """The resolution read raises typed corruption."""

    def append_spawn_provider_reconciliation(self, command):
        self.append_calls += 1
        raise SidecarStoreError("injected unknown observation commit")

    def get_spawn_provider_reconciliation(self, observation_id):
        self.get_observation_calls += 1
        raise SidecarSpawnProviderReconciliationCorruption(
            "injected read corruption"
        )


@contextlib.contextmanager
def _original_unknown_scene(
    tmp_path, name, behavior=c4b2._provider_unknown
):
    """One genuine c4b2 dispatch ending in an immutable UNKNOWN outcome.

    Runs the unchanged predecessor chain over a brand-new isolated
    scene — the genuine c4a issuance, the c4b1 record, and the full
    c4b2 executor dispatch — so the returned pair is always the one
    genuine durable c4b2 attempt/outcome pair this slice consumes.
    """

    with c4b1._attempt_scene(tmp_path, name) as scene:
        record = c4b2._record_attempt(scene)
        outcome_record = c4b2._execute(
            scene.repository, c4b2._FakeProvider(behavior), record
        )
        assert outcome_record.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_UNKNOWN_STATE
        )
        attempt_record = scene.repository.get_spawn_provider_attempt(
            outcome_record.outcome.provider_idempotency_key
        )
        yield SimpleNamespace(
            scene=scene,
            record=record,
            attempt_record=attempt_record,
            outcome_record=outcome_record,
        )


def _mint(attempt_record, outcome_record):
    return _mint_reconcile_sidecar_spawn_outcome(
        attempt_record=attempt_record,
        outcome_record=outcome_record,
    )


def _reconcile(port, repository, attempt_record, outcome_record):
    return SidecarSpawnProviderReconciliationService(
        repository, port
    ).reconcile_one(_mint(attempt_record, outcome_record))


def _observation_for(attempt_record, outcome_record, *, state, **kwargs):
    request = build_sidecar_spawn_provider_reconciliation_request(
        binding=RECONCILIATION_BINDING,
        attempt_record=attempt_record,
        outcome_record=outcome_record,
    )
    return build_sidecar_spawn_provider_reconciliation_observation(
        request=request,
        state=state,
        provider_observed_at=kwargs.pop(
            "provider_observed_at", datetime.now(UTC)
        ),
        **kwargs,
    )


def _rows(path: Path, table: str, *columns: str) -> list[tuple]:
    conn = sqlite3.connect(str(path))
    try:
        selection = ", ".join(columns) if columns else "*"
        return [
            tuple(row)
            for row in conn.execute(f"SELECT {selection} FROM {table}")
        ]
    finally:
        conn.close()


def _mutate(path: Path, *statements) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _observation_row(tmp_path, name):
    """One pure hostile-row fixture over a genuine scene, then closed."""

    with _original_unknown_scene(tmp_path, name) as pair:
        request = build_sidecar_spawn_provider_reconciliation_request(
            binding=RECONCILIATION_BINDING,
            attempt_record=pair.attempt_record,
            outcome_record=pair.outcome_record,
        )
        observation = build_sidecar_spawn_provider_reconciliation_observation(
            request=request,
            state="unknown",
            unknown_reason=(
                SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_UNKNOWN
            ),
            provider_observed_at=datetime.now(UTC),
        )
        return sidecar_spawn_provider_reconciliation_row(
            observation, recorded_at=datetime.now(UTC) + timedelta(seconds=1)
        )


# -- 1. terminal and unresolved truth --------------------------------------------------


def test_terminal_original_accepted_returns_with_zero_queries(tmp_path):
    with c4b1._attempt_scene(tmp_path, "orig-accepted.db") as scene:
        record = c4b2._record_attempt(scene)
        outcome_record = c4b2._execute(
            scene.repository, c4b2._FakeProvider(c4b2._accepted), record
        )
        assert outcome_record.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_ACCEPTED_STATE
        )
        attempt_record = scene.repository.get_spawn_provider_attempt(
            outcome_record.outcome.provider_idempotency_key
        )
        port = _FakeReconciliationPort(_evidence_accepted)
        repository = _CountingRepository(scene.repository)
        result = _reconcile(
            port, repository, attempt_record, outcome_record
        )
        assert (
            result.disposition
            is SidecarSpawnProviderReconciliationDisposition.TERMINAL_ORIGINAL
        )
        assert result.terminal_outcome == outcome_record
        assert result.observation is None
        assert result.request is None
        assert port.calls == 0
        assert repository.append_calls == 0
        assert scene.repository.list_spawn_provider_reconciliations(
            attempt_record.authorization.authorization_id
        ) == ()


def test_terminal_original_rejected_returns_with_zero_queries(tmp_path):
    with c4b1._attempt_scene(tmp_path, "orig-rejected.db") as scene:
        record = c4b2._record_attempt(scene)
        outcome_record = c4b2._execute(
            scene.repository, c4b2._FakeProvider(c4b2._rejected), record
        )
        assert outcome_record.outcome.state == (
            SIDECAR_SPAWN_PROVIDER_REJECTED_STATE
        )
        attempt_record = scene.repository.get_spawn_provider_attempt(
            outcome_record.outcome.provider_idempotency_key
        )
        port = _FakeReconciliationPort(_evidence_rejected)
        result = _reconcile(
            port, scene.repository, attempt_record, outcome_record
        )
        assert (
            result.disposition
            is SidecarSpawnProviderReconciliationDisposition.TERMINAL_ORIGINAL
        )
        assert port.calls == 0


def test_exact_typed_accepted_evidence_appends_accepted(tmp_path):
    with _original_unknown_scene(
        tmp_path, "reconciled-accepted.db"
    ) as pair:
        captured = []

        def accepting(request):
            evidence = _evidence_accepted(request)
            captured.append(evidence)
            return evidence

        port = _FakeReconciliationPort(accepting)
        result = _reconcile(
            port,
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert port.calls == 1
        assert (
            result.disposition
            is SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        observation = result.observation.observation
        assert observation.state == (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_ACCEPTED_STATE
        )
        assert observation.external_handle == "reconciled-run-1"
        assert observation.unknown_reason is None
        assert observation.provider_observed_at == captured[0].observed_at
        # The echoed request is the canonical one derived from the
        # durable pair and the frozen injected binding alone.
        request = port.requests[0]
        assert request.binding == RECONCILIATION_BINDING
        assert request.binding.lookup_contract is (
            SidecarSpawnProviderReconciliationLookupContract
            .PROVIDER_IDEMPOTENCY_KEY_V1
        )
        assert request.provider_idempotency_key == (
            pair.attempt_record.authorization.provider_request
            .provider_idempotency_key
        )
        assert request.original_outcome_id == (
            pair.outcome_record.outcome.outcome_id
        )
        assert request.original_state == "unknown"
        assert result.request == request
        assert sidecar_spawn_provider_reconciliation_request_binds_pair(
            request, pair.attempt_record, pair.outcome_record
        )
        # The durable rows decode strictly after close/reopen, and the
        # result is the honest restart truth.
        pair.scene.store.close()
        with CandidateStore.open(
            tmp_path / "reconciled-accepted.db"
        ) as reopened:
            repository = reopened.sidecar_repository()
            history = repository.list_spawn_provider_reconciliations(
                pair.attempt_record.authorization.authorization_id
            )
            assert len(history) == 1
            assert history[0] == result.observation
            read = repository.get_spawn_provider_reconciliation(
                observation.observation_id
            )
            assert read == result.observation


def test_exact_typed_rejected_evidence_appends_rejected(tmp_path):
    with _original_unknown_scene(
        tmp_path, "reconciled-rejected.db"
    ) as pair:
        result = _reconcile(
            _FakeReconciliationPort(_evidence_rejected),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert (
            result.disposition
            is SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        observation = result.observation.observation
        assert observation.state == (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_REJECTED_STATE
        )
        assert observation.external_handle is None
        assert observation.unknown_reason is None


@pytest.mark.parametrize(
    ("label", "behavior", "reason"),
    [
        (
            "provider-unknown",
            _evidence_unknown,
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_UNKNOWN,
        ),
        (
            "absent",
            _absent,
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_ABSENT,
        ),
        (
            "exception",
            _boom,
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_EXCEPTION,
        ),
        (
            "timeout",
            _timeout,
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_TIMEOUT,
        ),
        (
            "cancelled",
            _cancelled,
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_CANCELLED,
        ),
        (
            "wrong-type",
            _wrong_type,
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_MALFORMED,
        ),
    ],
)
def test_ambiguous_provider_events_append_the_exact_unknown_reason(
    tmp_path, label, behavior, reason
):
    with _original_unknown_scene(tmp_path, f"{label}.db") as pair:
        result = _reconcile(
            _FakeReconciliationPort(behavior),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        observation = result.observation.observation
        assert observation.state == (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        )
        assert observation.unknown_reason is reason
        assert observation.external_handle is None


def test_drifted_echo_and_time_drift_are_provider_malformed(tmp_path):
    with _original_unknown_scene(tmp_path, "drift.db") as pair:
        # A self-consistent canonical request derived around a foreign
        # reconciliation binding is a drifted echo: the constructor of
        # the evidence accepts it, the service's echo equality does not.
        drifted_request = (
            build_sidecar_spawn_provider_reconciliation_request(
                binding=OTHER_RECONCILIATION_BINDING,
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            )
        )

        def drifted_echo(request):
            return SidecarSpawnProviderReconciliationEvidence(
                request=drifted_request,
                decision=(
                    SidecarSpawnProviderReconciliationDecision.ACCEPTED
                ),
                observed_at=datetime.now(UTC),
                external_handle="forged-handle",
            )

        result = _reconcile(
            _FakeReconciliationPort(drifted_echo),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        observation = result.observation.observation
        assert observation.state == (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        )
        assert observation.unknown_reason is (
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_MALFORMED
        )
        assert observation.external_handle is None

        # A reflectively time-drifted exact-class evidence re-fails its
        # own constructor at the service's revalidation: provider
        # malformed, never accepted.
        def drifted_time(request):
            evidence = _evidence_accepted(request)
            object.__setattr__(
                evidence,
                "observed_at",
                pair.outcome_record.outcome.observed_at
                - timedelta(microseconds=1),
            )
            return evidence

        result = _reconcile(
            _FakeReconciliationPort(drifted_time),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert result.observation.observation.unknown_reason is (
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_MALFORMED
        )


def test_normal_return_alone_never_means_accepted(tmp_path):
    with _original_unknown_scene(tmp_path, "noaccept.db") as pair:
        result = _reconcile(
            _FakeReconciliationPort(lambda request: object()),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert result.observation.observation.state == (
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_UNKNOWN_STATE
        )
        assert result.observation.observation.unknown_reason is (
            SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_MALFORMED
        )


def test_unknown_never_becomes_terminal_and_queries_again(tmp_path):
    with _original_unknown_scene(tmp_path, "nonterminal.db") as pair:
        first = _reconcile(
            _FakeReconciliationPort(_evidence_unknown),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert first.observation.observation.state == "unknown"
        second = _reconcile(
            _FakeReconciliationPort(_evidence_unknown),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert (
            second.disposition
            is SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        assert second.observation.observation.state == "unknown"
        history = pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        )
        assert len(history) == 2
        # A terminal observation afterwards returns by strict read with
        # zero queries and never hides the earlier unknown rows.
        terminal = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert (
            terminal.disposition
            is SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        after = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert (
            after.disposition
            is SidecarSpawnProviderReconciliationDisposition.TERMINAL_RECONCILED
        )
        history = pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        )
        assert [row.observation.state for row in history] == [
            "unknown",
            "unknown",
            "accepted",
        ]


def test_every_invocation_makes_zero_or_one_queries(tmp_path):
    with _original_unknown_scene(tmp_path, "counts.db") as pair:
        repository = _CountingRepository(pair.scene.repository)
        port = _FakeReconciliationPort(_evidence_unknown)
        service = SidecarSpawnProviderReconciliationService(
            repository, port
        )
        request = _mint(pair.attempt_record, pair.outcome_record)
        service.reconcile_one(request)
        assert port.calls == 1
        assert repository.get_attempt_calls == 1
        assert repository.get_outcome_calls == 1
        assert repository.list_calls == 1
        assert repository.append_calls == 1
        assert repository.get_observation_calls == 0
        # A terminal original never reaches any persistence read.
        terminal_port = _FakeReconciliationPort(_evidence_accepted)
        with c4b1._attempt_scene(tmp_path, "counts-terminal.db") as scene:
            record = c4b2._record_attempt(scene)
            outcome = c4b2._execute(
                scene.repository, c4b2._FakeProvider(c4b2._accepted), record
            )
            attempt = scene.repository.get_spawn_provider_attempt(
                outcome.outcome.provider_idempotency_key
            )
            counting = _CountingRepository(scene.repository)
            result = _reconcile(terminal_port, counting, attempt, outcome)
            assert terminal_port.calls == 0
            assert counting.append_calls == 0
            assert result.terminal_outcome == outcome


# -- 2. replay, conflict, race, aliasing ---------------------------------------------


def test_exact_evidence_replay_returns_original_row_and_time(tmp_path):
    with _original_unknown_scene(tmp_path, "replay.db") as pair:
        first = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        observation = first.observation.observation
        # The repository's exact replay edge: the same evidence minted
        # as a second command returns the original row and time.
        replay = pair.scene.repository.append_spawn_provider_reconciliation(
            _mint_spawn_provider_reconciliation_command(
                observation=observation
            )
        )
        assert replay == first.observation
        assert replay.recorded_at == first.observation.recorded_at
        assert len(
            _rows(
                tmp_path / "replay.db",
                "daily_review_sidecar_spawn_provider_reconciliations",
            )
        ) == 1


def test_conflicting_terminal_evidence_rejects(tmp_path):
    with _original_unknown_scene(tmp_path, "conflict.db") as pair:
        accepted = _observation_for(
            pair.attempt_record,
            pair.outcome_record,
            state="accepted",
            external_handle="run-a",
        )
        pair.scene.repository.append_spawn_provider_reconciliation(
            _mint_spawn_provider_reconciliation_command(
                observation=accepted
            )
        )
        rejected = _observation_for(
            pair.attempt_record,
            pair.outcome_record,
            state="rejected",
        )
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=rejected
                )
            )
        drift = _observation_for(
            pair.attempt_record,
            pair.outcome_record,
            state="accepted",
            external_handle="run-b",
        )
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=drift
                )
            )
        post_terminal_unknown = _observation_for(
            pair.attempt_record,
            pair.outcome_record,
            state="unknown",
            unknown_reason=(
                SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_UNKNOWN
            ),
        )
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=post_terminal_unknown
                )
            )
        assert len(
            _rows(
                tmp_path / "conflict.db",
                "daily_review_sidecar_spawn_provider_reconciliations",
            )
        ) == 1


def test_multiple_unresolved_observations_are_immutable_and_ordered(
    tmp_path,
):
    with _original_unknown_scene(tmp_path, "history.db") as pair:
        observed_times = []
        for _ in range(3):
            observed_times.append(datetime.now(UTC))
            observation = _observation_for(
                pair.attempt_record,
                pair.outcome_record,
                state="unknown",
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_UNKNOWN
                ),
                provider_observed_at=observed_times[-1],
            )
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=observation
                )
            )
        history = pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        )
        stored = [row.observation.provider_observed_at for row in history]
        assert stored == sorted(stored)
        assert set(stored) == set(observed_times)
        assert all(
            row.observation.state == "unknown" for row in history
        )


def test_history_bound_is_typed_corruption_never_truncation(tmp_path):
    with _original_unknown_scene(tmp_path, "bound.db") as pair:
        for _ in range(SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY):
            observation = _observation_for(
                pair.attempt_record,
                pair.outcome_record,
                state="unknown",
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_UNKNOWN
                ),
            )
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=observation
                )
            )
        assert len(
            pair.scene.repository.list_spawn_provider_reconciliations(
                pair.attempt_record.authorization.authorization_id
            )
        ) == SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY
        beyond = _observation_for(
            pair.attempt_record,
            pair.outcome_record,
            state="unknown",
            unknown_reason=(
                SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_ABSENT
            ),
        )
        with pytest.raises(SidecarSpawnProviderReconciliationCorruption):
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=beyond
                )
            )
        # A hostile row cloned past the bound fails closed on read too,
        # never a truncated prefix.
        first_id = pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        )[0].observation.observation_id
        _mutate(
            tmp_path / "bound.db",
            "INSERT INTO daily_review_sidecar_spawn_provider_reconciliations "
            "SELECT 'hostile-extra-id', authorization_id, "
            "original_outcome_id, observation_schema_version, state, "
            "unknown_reason, external_handle, provider_idempotency_key, "
            "spawn_attempt_id, reconciliation_binding_fingerprint, "
            "lookup_contract, occurrence_id, intent_checkpoint_id, "
            "parent_job_id, parent_job_fingerprint, intent_fingerprint, "
            "descriptor_id, descriptor_fingerprint, unit_id, "
            "unit_fingerprint, provider_request_id, provider_observed_at, "
            "recorded_at, payload_json FROM "
            "daily_review_sidecar_spawn_provider_reconciliations "
            f"WHERE observation_id = '{first_id}'",
        )
        with pytest.raises(SidecarSpawnProviderReconciliationCorruption):
            pair.scene.repository.list_spawn_provider_reconciliations(
                pair.attempt_record.authorization.authorization_id
            )


def test_external_handles_are_globally_unique_across_both_tables(tmp_path):
    with _original_unknown_scene(tmp_path, "alias-source.db") as pair:
        first = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert first.observation.observation.external_handle == (
            "reconciled-run-1"
        )
        # Same-scene exact replay stays legal.
        pair.scene.repository.append_spawn_provider_reconciliation(
            _mint_spawn_provider_reconciliation_command(
                observation=first.observation.observation
            )
        )
        # A second genuine unit under the same intent reconciles with
        # the same handle: cross-unit aliasing rejects inside one
        # immediate transaction.
        second_record = c4b2._record_attempt(pair.scene, unit_ordinal=2)
        second_outcome = c4b2._execute(
            pair.scene.repository,
            c4b2._FakeProvider(c4b2._provider_unknown),
            second_record,
        )
        second_attempt = pair.scene.repository.get_spawn_provider_attempt(
            second_outcome.outcome.provider_idempotency_key
        )
        aliased = _observation_for(
            second_attempt,
            second_outcome,
            state="accepted",
            external_handle="reconciled-run-1",
        )
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=aliased
                )
            )
        # An original c4b2 accepted outcome's handle can never be
        # aliased by a reconciliation observation either.
        third_record = c4b2._record_attempt(pair.scene, unit_ordinal=3)
        third_outcome = c4b2._execute(
            pair.scene.repository,
            c4b2._FakeProvider(c4b2._accepted),
            third_record,
        )
        assert third_outcome.outcome.external_handle == "spawn-run-1"
        fourth_record = c4b2._record_attempt(pair.scene, unit_ordinal=4)
        fourth_outcome = c4b2._execute(
            pair.scene.repository,
            c4b2._FakeProvider(c4b2._provider_unknown),
            fourth_record,
        )
        fourth_attempt = pair.scene.repository.get_spawn_provider_attempt(
            fourth_outcome.outcome.provider_idempotency_key
        )
        outcome_alias = _observation_for(
            fourth_attempt,
            fourth_outcome,
            state="accepted",
            external_handle="spawn-run-1",
        )
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=outcome_alias
                )
            )


def test_two_callers_same_evidence_replays_losers_reject(tmp_path):
    with _original_unknown_scene(tmp_path, "race.db") as pair:
        # Both callers query the provider once and derive the same
        # observation; the repository serializes the appends: the
        # second is the exact replay of the first.
        first = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert (
            first.disposition
            is SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        loser_observation = first.observation.observation
        replay = pair.scene.repository.append_spawn_provider_reconciliation(
            _mint_spawn_provider_reconciliation_command(
                observation=loser_observation
            )
        )
        assert replay == first.observation
        # A caller holding different (unresolved) evidence after
        # terminal truth rejects rather than weakening it.
        unresolved = _observation_for(
            pair.attempt_record,
            pair.outcome_record,
            state="unknown",
            unknown_reason=(
                SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_ABSENT
            ),
        )
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            pair.scene.repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=unresolved
                )
            )


# -- 3. complete binding drift ---------------------------------------------------------


def test_binding_drift_rejects_before_any_query(tmp_path):
    with _original_unknown_scene(tmp_path, "binding-drift.db") as pair:
        port = _FakeReconciliationPort(
            _evidence_accepted, binding=OTHER_RECONCILIATION_BINDING
        )
        with pytest.raises(SidecarSpawnProviderReconciliationRejection):
            _reconcile(
                port,
                pair.scene.repository,
                pair.attempt_record,
                pair.outcome_record,
            )
        assert port.calls == 0


def test_structurally_injected_terminal_history_rejects(tmp_path):
    with _original_unknown_scene(tmp_path, "forged-history.db") as pair:
        # A structurally injected persistence port returning a
        # self-consistent terminal record rebuilt around a foreign
        # reconciliation binding is never adopted as this scene's
        # terminal truth: the derived canonical request differs and the
        # typed conflict fires before any provider query.
        drifted_request = (
            build_sidecar_spawn_provider_reconciliation_request(
                binding=OTHER_RECONCILIATION_BINDING,
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            )
        )
        drifted = build_sidecar_spawn_provider_reconciliation_observation(
            request=drifted_request,
            state="accepted",
            provider_observed_at=datetime.now(UTC),
            external_handle="drifted-run",
        )

        class _ForgedHistoryRepository(_CountingRepository):
            def list_spawn_provider_reconciliations(self, authorization_id):
                self.list_calls += 1
                return (
                    SidecarSpawnProviderReconciliationObservationRecord(
                        observation=drifted,
                        recorded_at=datetime.now(UTC),
                    ),
                )

        port = _FakeReconciliationPort(_evidence_accepted)
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            _reconcile(
                port,
                _ForgedHistoryRepository(pair.scene.repository),
                pair.attempt_record,
                pair.outcome_record,
            )
        assert port.calls == 0


class _FixedHistoryRepository(_CountingRepository):
    """Test-only port wrapper returning one fixed history value."""

    def __init__(self, repository, history_value) -> None:
        super().__init__(repository)
        self._history_value = history_value

    def list_spawn_provider_reconciliations(self, authorization_id):
        self.list_calls += 1
        return self._history_value


def _canonical_history_record(
    pair,
    *,
    state: str,
    provider_observed_at,
    external_handle=None,
):
    """One constructor-valid observation record over the canonical
    request of the exact genuine pair."""

    request = build_sidecar_spawn_provider_reconciliation_request(
        binding=RECONCILIATION_BINDING,
        attempt_record=pair.attempt_record,
        outcome_record=pair.outcome_record,
    )
    observation = build_sidecar_spawn_provider_reconciliation_observation(
        request=request,
        state=state,
        provider_observed_at=provider_observed_at,
        unknown_reason=(
            None
            if state != "unknown"
            else (
                SidecarSpawnProviderReconciliationUnknownReason
                .PROVIDER_UNKNOWN
            )
        ),
        external_handle=external_handle,
    )
    return SidecarSpawnProviderReconciliationObservationRecord(
        observation=observation,
        recorded_at=provider_observed_at + timedelta(seconds=1),
    )


def test_review_nonterminal_drifted_history_grants_no_query(tmp_path):
    # Review round 1, finding 1 (the reviewer's exact repro): a genuine
    # UNKNOWN record rebuilt around a foreign reconciliation binding and
    # returned by a structurally injected port is never trusted as this
    # scene's history — the service fails closed before any provider
    # query instead of querying and persisting a terminal observation
    # beside it.
    with _original_unknown_scene(tmp_path, "review-drift.db") as pair:
        drifted_request = (
            build_sidecar_spawn_provider_reconciliation_request(
                binding=OTHER_RECONCILIATION_BINDING,
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            )
        )
        drifted_unknown = (
            build_sidecar_spawn_provider_reconciliation_observation(
                request=drifted_request,
                state="unknown",
                unknown_reason=(
                    SidecarSpawnProviderReconciliationUnknownReason
                    .PROVIDER_UNKNOWN
                ),
                provider_observed_at=datetime.now(UTC),
            )
        )
        drifted_record = (
            SidecarSpawnProviderReconciliationObservationRecord(
                observation=drifted_unknown,
                recorded_at=datetime.now(UTC),
            )
        )
        port = _FakeReconciliationPort(_evidence_accepted)
        repository = _FixedHistoryRepository(
            pair.scene.repository, (drifted_record,)
        )
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            _reconcile(
                port, repository, pair.attempt_record, pair.outcome_record
            )
        assert port.calls == 0
        assert repository.append_calls == 0
        assert pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        ) == ()


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("not-a-tuple", SidecarSpawnProviderReconciliationCorruption),
        ("over-bound", SidecarSpawnProviderReconciliationCorruption),
        ("wrong-class", SidecarSpawnProviderReconciliationCorruption),
        ("constructor-invalid", SidecarSpawnProviderReconciliationCorruption),
        ("duplicate-ids", SidecarSpawnProviderReconciliationCorruption),
        ("out-of-order", SidecarSpawnProviderReconciliationCorruption),
        ("two-terminals", SidecarSpawnProviderReconciliationConflict),
    ],
)
def test_review_injected_history_shapes_fail_closed_before_any_query(
    tmp_path, label, expected
):
    # Review round 1, finding 1: the whole injected history value is
    # validated before anything is adopted or queried — the exact tuple
    # within the frozen bound, every record exact-class and
    # constructor-valid, every embedded request exactly the derived
    # canonical request binding the durable pair, canonical strict
    # ordering, unique ids, and at most one terminal observation.
    with _original_unknown_scene(tmp_path, f"review-{label}.db") as pair:
        base = datetime.now(UTC)
        early = _canonical_history_record(
            pair, state="unknown", provider_observed_at=base
        )
        later = _canonical_history_record(
            pair,
            state="unknown",
            provider_observed_at=base + timedelta(seconds=1),
        )
        invalid = _canonical_history_record(
            pair, state="unknown", provider_observed_at=base
        )
        object.__setattr__(
            invalid,
            "recorded_at",
            invalid.observation.provider_observed_at
            - timedelta(microseconds=1),
        )
        terminal_a = _canonical_history_record(
            pair,
            state="accepted",
            provider_observed_at=base,
            external_handle="terminal-a",
        )
        terminal_b = _canonical_history_record(
            pair,
            state="accepted",
            provider_observed_at=base + timedelta(seconds=1),
            external_handle="terminal-b",
        )
        values = {
            "not-a-tuple": [early],
            "over-bound": (early,) * (
                SIDECAR_SPAWN_PROVIDER_RECONCILIATION_MAX_HISTORY + 1
            ),
            "wrong-class": (SimpleNamespace(observation=None),),
            "constructor-invalid": (invalid,),
            "duplicate-ids": (early, early),
            "out-of-order": (later, early),
            "two-terminals": (terminal_a, terminal_b),
        }
        port = _FakeReconciliationPort(_evidence_accepted)
        repository = _FixedHistoryRepository(
            pair.scene.repository, values[label]
        )
        with pytest.raises(expected):
            _reconcile(
                port, repository, pair.attempt_record, pair.outcome_record
            )
        assert port.calls == 0, label
        assert repository.append_calls == 0, label
        assert pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        ) == (), label


def test_review_same_minted_request_grants_exactly_one_query(tmp_path):
    # Review round 1, finding 2: the request's query authorization is
    # consumed at service entry, so the exact same minted object can
    # never perform a second provider query; a fresh invocation must
    # mint a fresh request over the same durable pair.
    with _original_unknown_scene(tmp_path, "review-reuse.db") as pair:
        repository = _CountingRepository(pair.scene.repository)
        port = _FakeReconciliationPort(_evidence_unknown)
        service = SidecarSpawnProviderReconciliationService(repository, port)
        request = _mint(pair.attempt_record, pair.outcome_record)
        first = service.reconcile_one(request)
        assert port.calls == 1
        assert first.observation.observation.state == "unknown"
        reads_after_first = (
            repository.get_attempt_calls,
            repository.get_outcome_calls,
            repository.list_calls,
        )
        with pytest.raises(ValueError) as excinfo:
            service.reconcile_one(request)
        assert "already consumed" in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        # The reuse rejects at entry: no second store read of any kind.
        assert port.calls == 1
        assert (
            repository.get_attempt_calls,
            repository.get_outcome_calls,
            repository.list_calls,
        ) == reads_after_first
        assert repository.append_calls == 1
        # A fresh mint over the same durable pair is a fresh bounded
        # invocation and may query exactly once more.
        second = service.reconcile_one(
            _mint(pair.attempt_record, pair.outcome_record)
        )
        assert port.calls == 2
        assert second.observation.observation.state == "unknown"
        assert second.observation != first.observation


def test_review_result_requires_the_exact_observation_request(tmp_path):
    # Review round 1, finding 3: every non-terminal-original result
    # carries the exact request of its observation — never None and
    # never a pair-compatible different request.
    with _original_unknown_scene(tmp_path, "review-matrix.db") as pair:
        appended = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        record = appended.observation
        with pytest.raises(ValueError):
            SidecarSpawnProviderReconciliationResult(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition.APPENDED
                ),
                observation=record,
                request=None,
            )
        drifted = build_sidecar_spawn_provider_reconciliation_request(
            binding=OTHER_RECONCILIATION_BINDING,
            attempt_record=pair.attempt_record,
            outcome_record=pair.outcome_record,
        )
        with pytest.raises(ValueError):
            SidecarSpawnProviderReconciliationResult(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition.APPENDED
                ),
                observation=record,
                request=drifted,
            )
        terminal = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert (
            terminal.disposition
            is (
                SidecarSpawnProviderReconciliationDisposition
                .TERMINAL_RECONCILED
            )
        )
        with pytest.raises(ValueError):
            SidecarSpawnProviderReconciliationResult(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition
                    .TERMINAL_RECONCILED
                ),
                observation=terminal.observation,
                request=None,
            )
        # The exact request value constructs for every disposition.
        rebuilt = SidecarSpawnProviderReconciliationResult(
            attempt_record=pair.attempt_record,
            outcome_record=pair.outcome_record,
            disposition=(
                SidecarSpawnProviderReconciliationDisposition.APPENDED
            ),
            observation=record,
            request=record.observation.request,
        )
        assert rebuilt == appended


class _ThrowingBindingPort:
    @property
    def binding(self):
        raise RuntimeError("secret SENTINEL binding failure")

    def reconcile(self, request):
        raise AssertionError("the port must not be queried")


class _AlternatingBindingPort:
    def __init__(self) -> None:
        self.reads = 0

    @property
    def binding(self):
        self.reads += 1
        return RECONCILIATION_BINDING if self.reads == 1 else (
            OTHER_RECONCILIATION_BINDING
        )

    def reconcile(self, request):
        return _evidence_accepted(request)


def test_binding_property_frozen_and_failures_do_not_leak(tmp_path):
    with _original_unknown_scene(tmp_path, "binding-prop.db") as pair:
        with pytest.raises(TypeError) as excinfo:
            SidecarSpawnProviderReconciliationService(
                pair.scene.repository, _ThrowingBindingPort()
            )
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        alternating = _AlternatingBindingPort()
        result = _reconcile(
            alternating,
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert alternating.reads == 1
        assert (
            result.observation.observation.request.binding
            == RECONCILIATION_BINDING
        )


def test_supplied_pair_must_equal_the_durable_pair(tmp_path):
    with _original_unknown_scene(tmp_path, "equality.db") as pair:
        port = _FakeReconciliationPort(_evidence_accepted)
        # A tampered exact-class copy of the attempt record whose
        # store-observed recorded_at differs fails closed.
        tampered_attempt = dataclasses.replace(
            pair.attempt_record,
            recorded_at=pair.attempt_record.recorded_at
            + timedelta(microseconds=1),
        )
        with pytest.raises(SidecarSpawnProviderReconciliationRejection):
            _reconcile(
                port,
                pair.scene.repository,
                tampered_attempt,
                pair.outcome_record,
            )
        # A mint over a pair whose outcome does not bind the attempt
        # rejects before any strict read.
        with c4b1._attempt_scene(tmp_path, "equality-other.db") as other:
            other_record = c4b2._record_attempt(other)
            other_outcome = c4b2._execute(
                other.repository,
                c4b2._FakeProvider(c4b2._provider_unknown),
                other_record,
            )
            other_attempt = other.repository.get_spawn_provider_attempt(
                other_outcome.outcome.provider_idempotency_key
            )
            with pytest.raises(ValueError):
                _mint(pair.attempt_record, other_outcome)
            with pytest.raises(ValueError):
                _mint(other_attempt, pair.outcome_record)
        assert port.calls == 0


def test_absent_original_rows_fail_closed_before_any_query(tmp_path):
    with _original_unknown_scene(tmp_path, "absent-rows.db") as pair:
        pair.scene.store.conn.execute("BEGIN IMMEDIATE")
        pair.scene.store.conn.execute(
            "DELETE FROM daily_review_sidecar_spawn_provider_outcomes "
            "WHERE outcome_id = ?",
            (pair.outcome_record.outcome.outcome_id,),
        )
        pair.scene.store.conn.execute("COMMIT")
        port = _FakeReconciliationPort(_evidence_accepted)
        with pytest.raises(SidecarSpawnProviderReconciliationRejection):
            _reconcile(
                port,
                pair.scene.repository,
                pair.attempt_record,
                pair.outcome_record,
            )
        assert port.calls == 0
        assert pair.scene.repository.list_spawn_provider_reconciliations(
            pair.attempt_record.authorization.authorization_id
        ) == ()


# -- 4. store failure, commit uncertainty, restart ----------------------------------


def test_commit_uncertainty_gets_one_exact_read_never_a_retry(tmp_path):
    with _original_unknown_scene(tmp_path, "uncertain.db") as pair:
        repository = _UncertainAppendRepository(pair.scene.repository)
        port = _FakeReconciliationPort(_evidence_accepted)
        result = _reconcile(
            port, repository, pair.attempt_record, pair.outcome_record
        )
        assert (
            result.disposition
            is SidecarSpawnProviderReconciliationDisposition.APPENDED
        )
        assert repository.append_calls == 1
        assert repository.get_observation_calls == 1
        assert port.calls == 1
        # The resolved row is the exact appended observation.
        assert result.observation.observation.external_handle == (
            "reconciled-run-1"
        )


def test_failing_append_raises_commit_unknown_without_retry(tmp_path):
    with _original_unknown_scene(tmp_path, "failing-append.db") as pair:
        repository = _FailingAppendRepository(pair.scene.repository)
        port = _FakeReconciliationPort(_evidence_accepted)
        with pytest.raises(
            SidecarSpawnProviderReconciliationCommitUnknown
        ) as excinfo:
            _reconcile(
                port, repository, pair.attempt_record, pair.outcome_record
            )
        assert "SENTINEL" not in str(excinfo.value)
        assert excinfo.value.__cause__ is None
        assert repository.append_calls == 1
        assert repository.get_observation_calls == 1
        assert port.calls == 1


def test_resolution_read_corruption_propagates(tmp_path):
    with _original_unknown_scene(tmp_path, "corrupt-read.db") as pair:
        repository = _CorruptingReadRepository(pair.scene.repository)
        port = _FakeReconciliationPort(_evidence_accepted)
        with pytest.raises(SidecarSpawnProviderReconciliationCorruption):
            _reconcile(
                port, repository, pair.attempt_record, pair.outcome_record
            )
        assert repository.append_calls == 1
        assert port.calls == 1


def test_store_rejection_conflict_corruption_are_distinct(tmp_path):
    with _original_unknown_scene(tmp_path, "distinct.db") as pair:
        # A typed conflict from the store propagates unchanged and
        # never triggers a second append or query.
        first = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        conflicting = _observation_for(
            pair.attempt_record,
            pair.outcome_record,
            state="rejected",
        )
        repository = _CountingRepository(pair.scene.repository)
        with pytest.raises(SidecarSpawnProviderReconciliationConflict):
            repository.append_spawn_provider_reconciliation(
                _mint_spawn_provider_reconciliation_command(
                    observation=conflicting
                )
            )
        assert repository.append_calls == 1
        assert first.observation.observation.state == "accepted"


def test_restart_strict_reads_reconstruct_the_complete_scene(tmp_path):
    with _original_unknown_scene(tmp_path, "restart.db") as pair:
        first = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        pair.scene.store.close()
        with CandidateStore.open(tmp_path / "restart.db") as reopened:
            repository = reopened.sidecar_repository()
            attempt = repository.get_spawn_provider_attempt(
                pair.outcome_record.outcome.provider_idempotency_key
            )
            outcome = repository.get_spawn_provider_outcome(
                attempt.authorization.authorization_id
            )
            assert attempt == pair.attempt_record
            assert outcome == pair.outcome_record
            assert sidecar_spawn_provider_outcome_record_binds_attempt(
                outcome, attempt
            )
            after = _reconcile(
                _FakeReconciliationPort(_evidence_accepted),
                repository,
                attempt,
                outcome,
            )
            assert (
                after.disposition
                is (
                    SidecarSpawnProviderReconciliationDisposition
                    .TERMINAL_RECONCILED
                )
            )
            assert after.observation == first.observation
            port = _FakeReconciliationPort(_evidence_accepted)
            _reconcile(port, repository, attempt, outcome)
            assert port.calls == 0


def test_present_invalid_rows_are_corruption_never_absence(tmp_path):
    with _original_unknown_scene(tmp_path, "corrupt.db") as pair:
        first = _reconcile(
            _FakeReconciliationPort(_evidence_unknown),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        observation_id = first.observation.observation.observation_id
        # A redundant column that disagrees with the canonical payload.
        pair.scene.store.conn.execute("BEGIN IMMEDIATE")
        pair.scene.store.conn.execute(
            "UPDATE daily_review_sidecar_spawn_provider_reconciliations "
            "SET provider_observed_at = ? WHERE observation_id = ?",
            (
                "2001-01-01T00:00:00Z",
                observation_id,
            ),
        )
        pair.scene.store.conn.execute("COMMIT")
        with pytest.raises(SidecarSpawnProviderReconciliationCorruption):
            pair.scene.repository.get_spawn_provider_reconciliation(
                observation_id
            )
        with pytest.raises(SidecarSpawnProviderReconciliationCorruption):
            pair.scene.repository.list_spawn_provider_reconciliations(
                pair.attempt_record.authorization.authorization_id
            )


# -- 5. hostile payload shapes ------------------------------------------------------


def test_codec_rejects_hostile_payload_shapes(tmp_path):
    row = _observation_row(tmp_path, "codec.db")
    from trader.persistence.serialization import parse_exact_utc

    original = row["payload_json"]

    def decoded_with(payload_text):
        return decode_sidecar_spawn_provider_reconciliation_row(
            dict(row, payload_json=payload_text)
        )

    # Duplicate keys at the top level.
    duplicated = original.replace(
        '"state":"unknown"', '"state":"unknown","state":"unknown"', 1
    )
    with pytest.raises(Exception):
        decoded_with(duplicated)
    # Duplicate keys at a nested depth.
    nested = json.loads(original)
    nested_request = json.dumps(nested["request"])
    duplicated_nested = nested_request.replace(
        '"occurrence_id"',
        '"occurrence_id":"occ-dr-1","occurrence_id"',
        1,
    )
    assert duplicated_nested != nested_request
    hostile = dict(nested, request=json.loads(duplicated_nested))
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # Non-finite number spelling.
    with pytest.raises(Exception):
        decoded_with(original.replace('"state"', "1e999", 1))
    # Unknown enum value.
    hostile = dict(nested, state="finished")
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # Unknown unknown-reason value (the c4b2-only member never leaks).
    hostile = dict(nested, unknown_reason="restart_unresolved")
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # Missing and extra keys.
    hostile = dict(nested)
    del hostile["state"]
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    hostile = dict(nested, extra="x")
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # An original state other than unknown.
    hostile_request = dict(nested["request"])
    hostile_request["original_outcome"] = dict(
        hostile_request["original_outcome"], state="accepted"
    )
    hostile = dict(nested, request=hostile_request)
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # An embedded lookup contract other than the sole member.
    hostile_request = dict(nested["request"])
    hostile_request["reconciliation_binding"] = dict(
        hostile_request["reconciliation_binding"],
        lookup_contract="provider_url_v9",
    )
    hostile = dict(nested, request=hostile_request)
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # Noncanonical timestamp spelling.
    moment = parse_exact_utc("t", nested["provider_observed_at"])
    hostile = dict(nested, provider_observed_at=moment.isoformat())
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # Boolean where an integer is required.
    hostile_request = dict(nested["request"])
    hostile_request["spawn_descriptor"] = dict(
        hostile_request["spawn_descriptor"],
        contract_version=True,
    )
    hostile = dict(nested, request=hostile_request)
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # Oversized payload text.
    with pytest.raises(Exception):
        decoded_with(
            original + " " * SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_BYTES
        )
    # Hostile nesting beyond the fixed depth bound.
    deep = json.loads(original)
    node = deep["request"]
    for _ in range(SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_DEPTH):
        node["nested"] = {}
        node = node["nested"]
    with pytest.raises(Exception):
        decoded_with(json.dumps(deep))
    # An over-length array.
    wide = json.loads(original)
    wide["request"]["selected_unit"]["outputs"] = [
        {
            "output_id": f"output-{index}",
            "output_contract": "contract",
            "output_schema_sha256": "0" * 64,
        }
        for index in range(
            SIDECAR_SPAWN_PROVIDER_RECONCILIATION_PAYLOAD_MAX_LIST_LENGTH + 1
        )
    ]
    with pytest.raises(Exception):
        decoded_with(json.dumps(wide))
    # Non-UTC offset timestamp spelling.
    hostile = dict(
        nested,
        provider_observed_at=nested["provider_observed_at"].replace(
            "Z", "+01:00"
        ),
    )
    with pytest.raises(Exception):
        decoded_with(json.dumps(hostile))
    # The honest row still decodes.
    assert decode_sidecar_spawn_provider_reconciliation_row(row)


# -- 6. capability and object-integrity defenses -------------------------------------


def test_append_command_capability_defenses(tmp_path):
    row = _observation_row(tmp_path, "capability.db")
    observation = decode_sidecar_spawn_provider_reconciliation_row(
        row
    ).observation
    command = _mint_spawn_provider_reconciliation_command(
        observation=observation
    )
    assert repr(command) == (
        "<private sidecar spawn-provider reconciliation command>"
    )
    with pytest.raises(ValueError):
        copy.copy(command)
    with pytest.raises(ValueError):
        copy.deepcopy(command)
    with pytest.raises(Exception):
        pickle.dumps(command)
    with pytest.raises(ValueError):
        command.__reduce__()
    # Direct construction is impossible: the token never leaves.
    with pytest.raises(ValueError):
        _SidecarSpawnProviderReconciliationCommand(
            object(), observation=observation
        )
    # A structurally injected duck type rejects before any SQL.
    from trader.persistence.sidecar_spawn_provider_reconciliation import (
        _validate_spawn_provider_reconciliation_command,
    )

    with pytest.raises(ValueError):
        _validate_spawn_provider_reconciliation_command(
            SimpleNamespace(observation=observation)
        )
    # A reflectively mutated observation breaks the seal.
    object.__setattr__(
        command,
        "_observation",
        build_sidecar_spawn_provider_reconciliation_observation(
            request=observation.request,
            state="unknown",
            unknown_reason=(
                SidecarSpawnProviderReconciliationUnknownReason.PROVIDER_ABSENT
            ),
            provider_observed_at=datetime.now(UTC),
        ),
    )
    with pytest.raises(ValueError):
        _validate_spawn_provider_reconciliation_command(command)


def test_application_request_capability_defenses(tmp_path):
    with _original_unknown_scene(tmp_path, "request-cap.db") as pair:
        request = _mint(
            pair.attempt_record, pair.outcome_record
        )
        assert repr(request) == (
            "<sidecar spawn-provider reconciliation request>"
        )
        with pytest.raises(ValueError):
            copy.copy(request)
        with pytest.raises(ValueError):
            copy.deepcopy(request)
        with pytest.raises(Exception):
            pickle.dumps(request)
        with pytest.raises(ValueError):
            ReconcileSidecarSpawnOutcome(
                object(),
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            )
        service = SidecarSpawnProviderReconciliationService(
            pair.scene.repository,
            _FakeReconciliationPort(_evidence_accepted),
        )
        # A wrong type, a duck type, and a mapping all reject at entry.
        for hostile in (
            None,
            SimpleNamespace(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
            ),
            {
                "attempt_record": pair.attempt_record,
                "outcome_record": pair.outcome_record,
            },
            (
                pair.attempt_record,
                pair.outcome_record,
            ),
        ):
            with pytest.raises(TypeError):
                service.reconcile_one(hostile)
        # A reflectively mutated nested record breaks the seal before
        # any strict read or query.
        object.__setattr__(
            request,
            "_attempt_record",
            dataclasses.replace(
                pair.attempt_record,
                recorded_at=pair.attempt_record.recorded_at
                + timedelta(microseconds=1),
            ),
        )
        with pytest.raises(TypeError):
            service.reconcile_one(request)


def test_result_carries_no_capability_and_fixed_repr(tmp_path):
    with _original_unknown_scene(tmp_path, "result.db") as pair:
        result = _reconcile(
            _FakeReconciliationPort(_evidence_accepted),
            pair.scene.repository,
            pair.attempt_record,
            pair.outcome_record,
        )
        assert repr(result) == (
            "<sidecar spawn-provider reconciliation result>"
        )
        assert "SENTINEL" not in repr(result)
        # The closed matrix: a terminal_original result over an unknown
        # original never constructs.
        with pytest.raises(ValueError):
            SidecarSpawnProviderReconciliationResult(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition
                    .TERMINAL_ORIGINAL
                ),
                terminal_outcome=pair.outcome_record,
            )
        # terminal_original without the original outcome record.
        with pytest.raises(ValueError):
            SidecarSpawnProviderReconciliationResult(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition
                    .TERMINAL_ORIGINAL
                ),
                terminal_outcome=None,
            )
        # appended without an observation.
        with pytest.raises(ValueError):
            SidecarSpawnProviderReconciliationResult(
                attempt_record=pair.attempt_record,
                outcome_record=pair.outcome_record,
                disposition=(
                    SidecarSpawnProviderReconciliationDisposition.APPENDED
                ),
            )
        # terminal_reconciled over an unresolved unknown observation.
        with _original_unknown_scene(tmp_path, "result-unresolved.db") as (
            other
        ):
            unresolved = _reconcile(
                _FakeReconciliationPort(_evidence_unknown),
                other.scene.repository,
                other.attempt_record,
                other.outcome_record,
            )
            assert unresolved.observation.observation.state == "unknown"
            with pytest.raises(ValueError):
                dataclasses.replace(
                    unresolved,
                    disposition=(
                        SidecarSpawnProviderReconciliationDisposition
                        .TERMINAL_RECONCILED
                    ),
                )
        # A reflectively swapped outcome record from another scene no
        # longer binds the attempt and fails revalidation.
        with _original_unknown_scene(
            tmp_path, "result-foreign.db"
        ) as foreign:
            object.__setattr__(
                result,
                "outcome_record",
                foreign.outcome_record,
            )
            with pytest.raises(ValueError):
                SidecarSpawnProviderReconciliationResult.__post_init__(
                    result
                )


# -- 7. closed source and scope surface ----------------------------------------------


def test_application_module_import_surface_is_closed():
    import trader.application.sidecar_spawn_provider_reconciliation as module

    source_path = Path(module.__file__)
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
        "enum",
        "hashlib",
        "json",
        "typing",
        "trader.persistence.errors",
        "trader.persistence.sidecar_spawn_provider_outcome",
        "trader.persistence.sidecar_spawn_provider_reconciliation",
    }
    assert roots <= allowed, roots - allowed
    source = source_path.read_text(encoding="utf-8")
    for forbidden in (
        "sqlite3",
        "subprocess",
        "socket",
        "threading",
        "import os",
        "prefect",
        "CandidateStore",
        "AUTO_POLYMARKET_DB_PATH",
        "data/trader.db",
        "AgentTask",
        "AgentResult",
        "AgentGateway",
        "GatewayOutcome",
        "openclaw",
        "trader.agents",
        "requests",
        "http",
    ):
        assert forbidden not in source, forbidden


def test_service_performs_no_retry_or_second_query():
    import trader.application.sidecar_spawn_provider_reconciliation as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    reconcile_calls = 0
    append_calls = 0
    for node in ast.walk(tree):
        assert not isinstance(node, ast.While)
        assert not isinstance(node, ast.AsyncFor)
        if isinstance(node, ast.Attribute):
            assert node.attr != "sleep", node.attr
            assert node.attr != "environ", node.attr
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                assert node.func.id not in {"open", "exec", "eval", "compile"}
            if isinstance(node.func, ast.Attribute):
                if node.func.attr == "reconcile":
                    reconcile_calls += 1
                if node.func.attr == "append_spawn_provider_reconciliation":
                    append_calls += 1
                assert node.func.attr not in {
                    "spawn",
                    "begin_spawn_provider_attempt",
                    "append_spawn_provider_outcome",
                    "record_spawn_attempt",
                    "append_checkpoint",
                    "accept_prepare_manifest",
                    "register",
                    "read_text",
                    "write_text",
                    "issue_spawn_intent",
                    "complete_prepare",
                    "verify_prepare_effect",
                }, node.func.attr
    assert reconcile_calls == 1
    assert append_calls == 1


def test_persistence_module_declares_no_mutable_sql_or_transport():
    import trader.persistence.sidecar_spawn_provider_reconciliation as module

    source = Path(module.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "UPDATE ",
        "DELETE FROM",
        "INSERT OR REPLACE",
        "ON CONFLICT",
        "sqlite3",
        "CandidateStore",
        "subprocess",
        "socket",
        "threading",
        "prefect",
        "AgentTask",
        "AgentGateway",
        "requests",
    ):
        assert forbidden not in source, forbidden
    tree = ast.parse(source)
    for node in ast.walk(tree):
        assert not isinstance(node, (ast.While, ast.AsyncFor))


def test_repository_c4b3a_methods_perform_no_retry_or_write_loop():
    import trader.persistence.sidecar_repository as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    repository_class = next(
        node
        for node in tree.body
        if isinstance(node, ast.ClassDef)
        and node.name == "DailyReviewSidecarRepository"
    )
    methods = {
        node.name: node
        for node in repository_class.body
        if isinstance(node, ast.FunctionDef)
    }
    for name in (
        "list_spawn_provider_reconciliations",
        "append_spawn_provider_reconciliation",
        "_append_reconciliation_locked",
        "get_spawn_provider_reconciliation",
        "_reconciliation_records",
        "_load_reconciliation_pair",
        "_read_reconciliation_row",
        "_decode_reconciliation_row",
        "_reconciliation_rows",
        "_reconciliation_row",
    ):
        assert name in methods, name
        for node in ast.walk(methods[name]):
            assert not isinstance(node, (ast.While, ast.AsyncFor)), name
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "sleep", name


def test_predecessor_source_files_are_byte_for_byte_unchanged():
    for name, digest in _PREDECESSOR_SOURCE_DIGESTS.items():
        source = Path(name).read_bytes()
        assert hashlib.sha256(source).hexdigest() == digest, name


def test_public_exports_are_available():
    import trader.application as application
    import trader.persistence as persistence

    for name in (
        "ReconcileSidecarSpawnOutcome",
        "SidecarSpawnProviderReconciliationCancelled",
        "SidecarSpawnProviderReconciliationCommitUnknown",
        "SidecarSpawnProviderReconciliationDecision",
        "SidecarSpawnProviderReconciliationDisposition",
        "SidecarSpawnProviderReconciliationEvidence",
        "SidecarSpawnProviderReconciliationPersistencePort",
        "SidecarSpawnProviderReconciliationPort",
        "SidecarSpawnProviderReconciliationService",
        "SidecarSpawnProviderReconciliationTimeout",
    ):
        assert name in application.__all__, name
        assert getattr(application, name) is not None, name
    for name in (
        "SidecarSpawnProviderReconciliationBinding",
        "SidecarSpawnProviderReconciliationLookupContract",
        "SidecarSpawnProviderReconciliationObservation",
        "SidecarSpawnProviderReconciliationObservationRecord",
        "SidecarSpawnProviderReconciliationRequest",
        "SidecarSpawnProviderReconciliationRejection",
        "SidecarSpawnProviderReconciliationConflict",
        "SidecarSpawnProviderReconciliationCorruption",
        "SidecarSpawnProviderReconciliationUnknownReason",
    ):
        assert name in persistence.__all__, name
        assert getattr(persistence, name) is not None, name
    # No spawn call, no production, and no sequence-4 surface is
    # added anywhere. The terminal spawn-effect proof itself is the
    # separately reviewed additive V3-04V3c4b3b boundary and is no
    # longer a forbidden later surface; every genuinely later
    # surface still is.
    for later_surface in (
        "SidecarSpawnReconciler",
        "CompleteSidecarSpawn",
        "SidecarSpawnCompleted",
        "AgentResult",
        "OpenClawGateway",
    ):
        assert not hasattr(application, later_surface), later_surface
        assert not hasattr(persistence, later_surface), later_surface
    for mint in (
        "_mint_spawn_provider_reconciliation_command",
        "_mint_reconcile_sidecar_spawn_outcome",
        "_consume_spawn_provider_reconciliation_query",
    ):
        assert mint not in application.__all__
        assert mint not in persistence.__all__


def test_no_test_or_module_touches_the_live_data_directory():
    import trader.application.sidecar_spawn_provider_reconciliation as app_mod
    import trader.persistence.sidecar_repository as repository_module
    import trader.persistence.sidecar_spawn_provider_reconciliation as codec_mod

    for module in (app_mod, codec_mod, repository_module):
        source = Path(module.__file__).read_text(encoding="utf-8")
        assert "data/trader.db" not in source
        assert "AUTO_POLYMARKET_DB_PATH" not in source
