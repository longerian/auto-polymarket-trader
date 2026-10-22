"""Schema generation 9 evidence for the V3-04V1 daily-review sidecar.

The pre-v9 store fixture is the frozen ``tests/fixtures/v3_schema_v8.sql``
— test-owned immutable SQL rendered from ``trader/persistence/schema.py``
at the baseline commit ``c0fcdb9c28a0d722de12ff5e5d5fd6acf86142b0``
(``V3_SCHEMA_VERSION = 8``, the last v8 binary). The fixture is
copied, never derived: the builder
below never consults the current cumulative initializer,
``_ddl_statements``, the per-generation DDL helpers, or any v9
statement set, and never initializes v9 and drops/deletes v9 state.

Migration acceptance follows the frozen contract: fresh v9 initialize
and exact-current no-op reopen; the genuine frozen v8 -> v9 upgrade
preserving representative rows from every pre-v9 surface including a
committed C2b publication; injected migration failure rolling back
both tables and the ledger row together; concurrent exact-v8 opens
producing one exact v9 generation; v8 ledger plus either/both v9
tables, malformed/gapped/duplicated/unknown history, a future v10
ledger, and partial v9 shapes all failing closed unchanged; an
older-binary v8 view rejecting a v9 store; and the live V2 path guards
remaining in force. Everything runs under ``tmp_path`` only.
"""

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

import trader.persistence.schema as schema_module
from trader.agents import (
    AgentResult,
    AgentTask,
    ArtifactRef,
    ExpectedProvenance,
    FallbackEvidence,
    FallbackLayer,
    ModelIdentity,
    ModelRequest,
    OutputArtifact,
    ResultProvenance,
    ResultStatus,
    SchemaIdentity,
    TaskIdentity,
    ToolCapability,
    ToolPolicy,
    ValidationState,
)
from trader.domain.candidate import CandidateState
from trader.domain.candidate_events import (
    CANDIDATE_EVENT_SCHEMA_VERSION,
    CandidateTransition,
    EvidenceRef,
)
from trader.jobs import (
    DomainJob,
    ErrorClass,
    ErrorClassification,
    ErrorScope,
    JobIdentity,
    JobStatus,
    JobSubjectType,
    JobTransition,
    JobTransitionKind,
    apply_job_transition,
)
from trader.persistence import CandidateStore, V3StoreIdentityError
from trader.persistence.agent_publication import (
    AGENT_PUBLICATION_COMMIT_SCHEMA_VERSION,
    AgentPublicationCommit,
    AgentPublicationSourceBinding,
    build_publication_intent,
    derive_publication_target_identity,
    encode_publication_commit_payload,
    encode_publication_intent_payload,
)
from trader.persistence.agent_receipt import (
    AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
    AgentAcceptanceReceipt,
    agent_acceptance_semantic_fingerprint,
    derive_agent_acceptance_receipt_id,
    encode_agent_acceptance_payload,
)
from trader.persistence.job_due_selection import (
    JobDueSelectionRequest,
    encode_selection_request,
    job_due_selection_semantic_fingerprint,
)
from trader.persistence.job_events import (
    JOB_TRANSITION_EVENT_SCHEMA_VERSION,
    encode_event_payloads,
    job_transition_semantic_fingerprint,
)
from trader.persistence.legacy_import import (
    LegacyCandidateExport,
    legacy_record_json,
    legacy_semantic_fingerprint,
)
from trader.persistence.schema import V3_SCHEMA_VERSION
from trader.persistence.serialization import (
    canonical_json,
    evidence_payload,
    format_utc,
    transition_semantic_fingerprint,
)

NOW = datetime(2026, 9, 20, 0, 0, tzinfo=UTC)
SCAN_AT = NOW + timedelta(minutes=30)
SCHEDULED_AT = NOW + timedelta(minutes=10)
LEASE_UNTIL = NOW + timedelta(minutes=45)
V8_RECORDED_AT = NOW + timedelta(minutes=60)
JOB_SHA = "a" * 64
JOB_INPUT_REF = "runs/run-1/research/candidate-1.json"

CREATED = datetime(2026, 9, 12, 8, 0, tzinfo=UTC)
CUTOFF = CREATED + timedelta(hours=1)
AGENT_DEADLINE = CREATED + timedelta(hours=2)
STARTED = CREATED + timedelta(minutes=30)
FINISHED = STARTED + timedelta(minutes=30)
CHECKED_AT = FINISHED + timedelta(minutes=5)

PRIMARY = ModelIdentity(provider="openclaw", model="research-pro")
FALLBACK_MODEL = ModelIdentity(provider="openclaw", model="research-lite")
SCHEMA_BYTES = json.dumps(
    {"name": "football_1x2_research", "version": 3, "required": ["ranking"]},
    sort_keys=True,
).encode("utf-8")
PROMPT = ArtifactRef(ref="run-42-brief", sha256="a" * 64)
INPUT_REF = ArtifactRef(ref="run-42-input", sha256="d" * 64)
EXEC_BYTES = b'{"invocation":"inv-v8"}'
OUT_1_BYTES = b'{"subject_id":"cand-9","ranking":{"home":5}}'
OUT_2_BYTES = b'{"subject_id":"cand-9","ranking":{"home":4}}'
SOURCE_1_PATH = "staging/run-42/out-1.json"
SOURCE_2_PATH = "staging/run-42/out-2.json"
TARGET_PATH = "published/run-42/out-2.json"
ROOT_IDENTITY = "d:/dev/tmp/pubroot-v8"
RESOLVED_ROOT = "D:/Dev/tmp/pubroot-v8"

FULL_LEDGER = [
    (1, "candidate-store-v1"),
    (2, "job-store-v1"),
    (3, "job-transition-events-v1"),
    (4, "job-lease-renewal-v1"),
    (5, "job-expired-lease-reclaim-v1"),
    (6, "job-deadline-due-selection-v1"),
    (7, "agent-acceptance-receipts-v1"),
    (8, "agent-artifact-publications-v1"),
    (9, "daily-review-sidecar-checkpoints-v1"),
    (10, "daily-review-sidecar-prepare-manifests-v1"),
    (11, "daily-review-sidecar-spawn-attempt-requests-v1"),
    (12, "daily-review-sidecar-spawn-provider-outcomes-v1"),
    (13, "daily-review-sidecar-spawn-provider-reconciliations-v1"),
    (14, "daily-review-sidecar-child-job-bindings-v1"),
    (15, "daily-review-sidecar-prepare-task-binding-evidence-v1"),
]
V8_LEDGER = FULL_LEDGER[:8]

#: The frozen v8 schema fixture: test-owned immutable SQL holding the
#: exact 16 DDL statements rendered from ``trader/persistence/schema.py``
#: at the baseline v8 commit c0fcdb9c28a0d722de12ff5e5d5fd6acf86142b0
#: (``V3_SCHEMA_VERSION = 8``, the last v8 binary). The fixture is
#: copied, never derived: it is not regenerated from current code and
#: the builder below never consults the current cumulative initializer,
#: ``_ddl_statements``, the per-generation DDL helpers, or any v9
#: statement set, and never initializes v9 and deletes/drops v9 state.
_V8_SCHEMA_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "v3_schema_v8.sql"
_V8_APPLICATION_ID = 0x56334331


def _frozen_v8_ddl_statements() -> tuple[str, ...]:
    text = _V8_SCHEMA_FIXTURE.read_text(encoding="utf-8")
    return tuple(chunk.strip() for chunk in text.split(";") if chunk.strip())


def _digest(content: bytes) -> str:
    return sha256(content).hexdigest()


def _scene() -> SimpleNamespace:
    schema = SchemaIdentity(
        name="football_1x2_research", version=3, sha256=_digest(SCHEMA_BYTES)
    )
    task = AgentTask(
        contract_version=1,
        identity=TaskIdentity("task-v8", "t24_research", "cand-9"),
        model_request=ModelRequest(
            primary=PRIMARY, capability="deep-research", fallbacks=(FALLBACK_MODEL,)
        ),
        input_refs=(INPUT_REF,),
        created_at=CREATED,
        decision_cutoff=CUTOFF,
        deadline=AGENT_DEADLINE,
        tool_policy=ToolPolicy(
            (ToolCapability.READ_INPUT, ToolCapability.WEB_SEARCH)
        ),
        output_schema=schema,
        expected_provenance=ExpectedProvenance(
            invocation_id="inv-v8", prompt=PROMPT, code_revision="b" * 40
        ),
    )
    execution = ArtifactRef("run-42-execution", _digest(EXEC_BYTES))
    outputs = tuple(
        OutputArtifact(
            schema=schema, artifact=ArtifactRef(ref, _digest(content))
        )
        for ref, content in (
            ("run-42-output-1", OUT_1_BYTES),
            ("run-42-output-2", OUT_2_BYTES),
        )
    )
    result = AgentResult(
        contract_version=1,
        task=task,
        status=ResultStatus.COMPLETED,
        started_at=STARTED,
        finished_at=FINISHED,
        validation_state=ValidationState.VALID,
        errors=(),
        fallback_evidence=FallbackEvidence(FallbackLayer.NONE),
        provenance=ResultProvenance(
            expected=task.expected_provenance,
            requested=PRIMARY,
            effective=PRIMARY,
            execution=execution,
        ),
        outputs=outputs,
        usage=None,
    )
    return SimpleNamespace(
        task=task, result=result, schema=schema, checked_at=CHECKED_AT
    )


def _build_v8_store(path: Path) -> Path:
    """Create a genuine synthetic schema-v8 store directly.

    The file is built the way a v8-era binary left it: the frozen
    baseline v8 schema statements and the exact v1..v8 ledger rows are
    applied over one raw connection — never through the current v9
    cumulative initializer or DDL helpers, and never by deleting or
    dropping v9 state — with representative committed candidate,
    candidate-event, legacy-import, job, job-event, due-selection,
    C2a receipt, and C2b committed-publication rows written through
    the codecs exactly as the v8-era writers produced them.
    """
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(f"PRAGMA application_id = {_V8_APPLICATION_ID}")
        for statement in _frozen_v8_ddl_statements():
            conn.execute(statement)
        for version, name in V8_LEDGER:
            conn.execute(
                "INSERT INTO v3_schema_migrations(version, name, applied_at) "
                "VALUES (?, ?, ?)",
                (version, name, format_utc(NOW)),
            )
        _insert_representative_v8_rows(conn)
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return path


def _insert_representative_v8_rows(conn) -> None:
    """Fill every pre-v9 surface with representative committed rows."""

    conn.execute(
        """
        INSERT INTO candidates (
          candidate_id, workflow_id, candidate_key, market_id, event_id,
          state, terminal_reason_code, terminal_reason_detail, version,
          strategy_id, approval_fingerprint, origin_kind, created_at,
          updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "cand-m001",
            "workflow-1",
            "m001",
            "market-m001",
            "event-1",
            CandidateState.T24_RESEARCH_PENDING.value,
            None,
            None,
            1,
            None,
            None,
            "native",
            format_utc(NOW),
            format_utc(NOW + timedelta(minutes=1)),
        ),
    )
    command = CandidateTransition(
        target_state=CandidateState.T24_RESEARCH_PENDING,
        expected_version=0,
        idempotency_key="k1",
        input_fingerprint=JOB_SHA,
        evidence=(EvidenceRef(ref="artifact://step-1", sha256="b" * 64),),
        occurred_at=NOW + timedelta(minutes=1),
        actor="test-kernel",
        originating_job_id="job-a",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )
    conn.execute(
        """
        INSERT INTO candidate_events (
          schema_version, candidate_id, prior_state, result_state,
          prior_version, result_version, idempotency_key,
          semantic_fingerprint, input_fingerprint, evidence_json,
          occurred_at, actor, terminal_reason_code,
          terminal_reason_detail, strategy_id, approval_fingerprint,
          originating_job_id, originating_attempt, occurrence_id,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            CANDIDATE_EVENT_SCHEMA_VERSION,
            "cand-m001",
            CandidateState.DISCOVERED.value,
            CandidateState.T24_RESEARCH_PENDING.value,
            0,
            1,
            command.idempotency_key,
            transition_semantic_fingerprint(command),
            command.input_fingerprint,
            canonical_json(evidence_payload(command.evidence)),
            format_utc(command.occurred_at),
            command.actor,
            None,
            None,
            None,
            None,
            command.originating_job_id,
            command.originating_attempt,
            command.occurrence_id,
            format_utc(V8_RECORDED_AT),
        ),
    )
    export = LegacyCandidateExport(
        source_ref="export://20260920/m001",
        source_hash="b" * 64,
        workflow_id="workflow-2",
        candidate_key="m001x",
        market_id="market-m001x",
        event_id="event-2",
        state=CandidateState.NO_TRADE,
        version=7,
        terminal_reason=None,
        strategy_id=None,
        approval_fingerprint=None,
        created_at=NOW,
        updated_at=NOW,
        snapshot_hash=JOB_SHA,
    )
    conn.execute(
        """
        INSERT INTO legacy_imports (
          source_ref, source_hash, status, candidate_id, snapshot_hash,
          semantic_fingerprint, record_json, reason, imported_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            export.source_ref,
            export.source_hash,
            "legacy_unresolved",
            None,
            export.snapshot_hash,
            legacy_semantic_fingerprint(export),
            legacy_record_json(export),
            "invalid_snapshot_hash",
            format_utc(V8_RECORDED_AT),
        ),
    )

    def scheduled_job(job_id: str, deadline: datetime) -> DomainJob:
        return DomainJob(
            identity=JobIdentity(
                job_id=job_id,
                job_type="t2.research",
                subject_type=JobSubjectType.CANDIDATE,
                subject_id=f"candidate-{job_id}",
                idempotency_key=f"idem-{job_id}",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=SCHEDULED_AT,
            deadline_at=deadline,
            attempt_count=0,
            max_attempts=3,
            input_ref=JOB_INPUT_REF,
            input_hash=JOB_SHA,
            created_at=NOW - timedelta(minutes=5),
        )

    def claim(key: str, token: str) -> JobTransition:
        return JobTransition(
            kind=JobTransitionKind.CLAIM,
            idempotency_key=key,
            expected_attempt_count=0,
            occurred_at=SCAN_AT,
            lease_owner="worker-v8",
            claim_token=token,
            lease_until=LEASE_UNTIL,
        )

    selection = JobDueSelectionRequest(
        idempotency_key="sel-v8",
        occurred_at=SCAN_AT,
        lease_owner="worker-v8",
        claim_token="token-v8b",
        lease_until=LEASE_UNTIL,
        error_classification=ErrorClassification(
            error_class=ErrorClass.DEADLINE_EXPIRED,
            error_scope=ErrorScope.OCCURRENCE,
        ),
    )
    claims = (
        ("job-a", NOW + timedelta(hours=1), claim("claim-1", "token-v8a"), None),
        (
            "job-b",
            NOW + timedelta(hours=2),
            claim("sel-v8", "token-v8b"),
            selection,
        ),
    )
    selection_event_id: int | None = None
    for job_id, deadline, job_command, request in claims:
        prior = scheduled_job(job_id, deadline)
        result = apply_job_transition(prior, job_command)
        _insert_v8_job_row(conn, result.job)
        event_id = _insert_v8_transition_event(conn, prior, job_command, result)
        if request is not None:
            selection_event_id = event_id
    conn.execute(
        """
        INSERT INTO job_due_selections (
          idempotency_key, fingerprint, request_json, outcome, event_id,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            selection.idempotency_key,
            job_due_selection_semantic_fingerprint(selection),
            encode_selection_request(selection),
            "claimed",
            selection_event_id,
            format_utc(V8_RECORDED_AT),
        ),
    )

    # One committed C2a receipt plus one committed C2b publication,
    # both written through the exact codecs the v8-era writers used.
    scene = _scene()
    receipt_fingerprint = agent_acceptance_semantic_fingerprint(
        scene.task, scene.result, scene.checked_at
    )
    receipt_id = derive_agent_acceptance_receipt_id("key-v8", receipt_fingerprint)
    conn.execute(
        """
        INSERT INTO agent_acceptance_receipts (
          receipt_id, idempotency_key, semantic_fingerprint, task_id,
          invocation_id, schema_name, schema_version, schema_sha256,
          checked_at, recorded_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            receipt_id,
            "key-v8",
            receipt_fingerprint,
            scene.task.identity.task_id,
            scene.task.expected_provenance.invocation_id,
            scene.task.output_schema.name,
            scene.task.output_schema.version,
            scene.task.output_schema.sha256,
            format_utc(scene.checked_at),
            format_utc(V8_RECORDED_AT),
            encode_agent_acceptance_payload(
                scene.task, scene.result, scene.checked_at
            ),
        ),
    )
    receipt = AgentAcceptanceReceipt(
        receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
        receipt_id=receipt_id,
        idempotency_key="key-v8",
        semantic_fingerprint=receipt_fingerprint,
        task=scene.task,
        result=scene.result,
        output_schema=scene.task.output_schema,
        outputs=tuple(output.artifact for output in scene.result.outputs),
        checked_at=scene.checked_at,
        recorded_at=V8_RECORDED_AT,
    )
    intent = build_publication_intent(
        idempotency_key="pub-v8",
        receipt=receipt,
        sources=(
            AgentPublicationSourceBinding(
                output_ref="run-42-output-1", source_path=SOURCE_1_PATH
            ),
            AgentPublicationSourceBinding(
                output_ref="run-42-output-2", source_path=SOURCE_2_PATH
            ),
        ),
        selected_output_ref="run-42-output-2",
        root_identity=ROOT_IDENTITY,
        resolved_root=RESOLVED_ROOT,
        root_device=17,
        root_inode=34,
        target_path=TARGET_PATH,
        nonce="ab" * 16,
        prepared_at=V8_RECORDED_AT,
    )
    conn.execute(
        """
        INSERT INTO agent_publication_intents (
          publication_id, idempotency_key, semantic_fingerprint,
          receipt_id, receipt_fingerprint, intent_schema_version,
          selected_output_ref, selected_output_sha256, root_identity,
          resolved_root, root_device, root_inode, target_identity,
          nonce, prepared_at, payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            intent.publication_id,
            intent.idempotency_key,
            intent.semantic_fingerprint,
            intent.receipt_id,
            intent.receipt_fingerprint,
            intent.intent_schema_version,
            intent.selected_output_ref,
            intent.selected_output_sha256,
            intent.root_identity,
            intent.resolved_root,
            format(intent.root_device, "x"),
            format(intent.root_inode, "x"),
            derive_publication_target_identity(
                intent.root_identity, intent.target_path
            ),
            intent.nonce,
            format_utc(intent.prepared_at),
            encode_publication_intent_payload(intent),
        ),
    )
    commit = AgentPublicationCommit(
        commit_schema_version=AGENT_PUBLICATION_COMMIT_SCHEMA_VERSION,
        publication_id=intent.publication_id,
        intent_fingerprint=intent.semantic_fingerprint,
        receipt_id=intent.receipt_id,
        receipt_fingerprint=intent.receipt_fingerprint,
        selected_output_ref=intent.selected_output_ref,
        selected_output_sha256=intent.selected_output_sha256,
        root_identity=intent.root_identity,
        target_identity=derive_publication_target_identity(
            intent.root_identity, intent.target_path
        ),
        target_bytes=len(OUT_2_BYTES),
        target_device=18,
        target_inode=35,
        committed_at=V8_RECORDED_AT,
    )
    conn.execute(
        """
        INSERT INTO agent_publication_commits (
          publication_id, commit_schema_version, intent_fingerprint,
          receipt_id, receipt_fingerprint, selected_output_ref,
          selected_output_sha256, root_identity, target_identity,
          target_bytes, target_device, target_inode, committed_at,
          payload_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            commit.publication_id,
            commit.commit_schema_version,
            commit.intent_fingerprint,
            commit.receipt_id,
            commit.receipt_fingerprint,
            commit.selected_output_ref,
            commit.selected_output_sha256,
            commit.root_identity,
            commit.target_identity,
            commit.target_bytes,
            format(commit.target_device, "x"),
            format(commit.target_inode, "x"),
            format_utc(commit.committed_at),
            encode_publication_commit_payload(commit),
        ),
    )


def _insert_v8_job_row(conn, job: DomainJob) -> None:
    classification = job.error_classification
    conn.execute(
        """
        INSERT INTO jobs (
          job_id, job_type, subject_type, subject_id, idempotency_key,
          status, scheduled_at, deadline_at, attempt_count, max_attempts,
          lease_owner, claim_token, lease_until, input_ref, input_hash,
          output_ref, output_hash, error_class, error_scope, runtime_ref,
          created_at, started_at, completed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            job.identity.job_id,
            job.identity.job_type,
            job.identity.subject_type.value,
            job.identity.subject_id,
            job.identity.idempotency_key,
            job.status.value,
            format_utc(job.scheduled_at),
            format_utc(job.deadline_at),
            job.attempt_count,
            job.max_attempts,
            job.lease_owner,
            job.claim_token,
            None if job.lease_until is None else format_utc(job.lease_until),
            job.input_ref,
            job.input_hash,
            job.output_ref,
            job.output_hash,
            None if classification is None else classification.error_class.value,
            None if classification is None else classification.error_scope.value,
            job.runtime_ref,
            format_utc(job.created_at),
            None if job.started_at is None else format_utc(job.started_at),
            None if job.completed_at is None else format_utc(job.completed_at),
        ),
    )


def _insert_v8_transition_event(conn, prior, command, result) -> int:
    prior_json, command_json, result_json = encode_event_payloads(
        prior, command, result
    )
    cursor = conn.execute(
        """
        INSERT INTO job_transition_events (
          schema_version, job_id, sequence, idempotency_key, fingerprint,
          prior_job_json, command_json, result_json, prior_status,
          result_status, prior_attempt_count, result_attempt_count,
          recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            JOB_TRANSITION_EVENT_SCHEMA_VERSION,
            prior.identity.job_id,
            1,
            command.idempotency_key,
            job_transition_semantic_fingerprint(command),
            prior_json,
            command_json,
            result_json,
            result.prior_status.value,
            result.result_status.value,
            result.prior_attempt_count,
            result.result_attempt_count,
            format_utc(V8_RECORDED_AT),
        ),
    )
    return int(cursor.lastrowid)


REPRESENTATIVE_TABLES = (
    "candidates",
    "candidate_events",
    "legacy_imports",
    "jobs",
    "job_transition_events",
    "job_due_selections",
    "agent_acceptance_receipts",
    "agent_publication_intents",
    "agent_publication_commits",
)


def _ledger(path: Path) -> list[tuple[int, str]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                "SELECT version, name FROM v3_schema_migrations ORDER BY version"
            )
        ]
    finally:
        conn.close()


def _table_names(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    finally:
        conn.close()


def _dump_tables(path: Path, tables: tuple[str, ...]) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(str(path))
    try:
        return {
            table: [
                tuple(row)
                for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")
            ]
            for table in tables
        }
    finally:
        conn.close()


def _mutate(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


# -- frozen fixture independence -----------------------------------------------


def test_v8_builder_is_frozen_independently_of_current_ddl_helpers(
    tmp_path, monkeypatch
):
    def poisoned(*args, **kwargs):
        raise AssertionError("the frozen v8 fixture must not call the current helpers")

    class _PoisonedDDL:
        def __iter__(self):
            raise AssertionError("the frozen v8 fixture must not read the current _DDL")

    monkeypatch.setattr(schema_module, "_ddl_statements", poisoned)
    monkeypatch.setattr(schema_module, "_DDL", _PoisonedDDL())
    monkeypatch.setattr(schema_module, "_agent_publications_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_agent_acceptance_receipts_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "_job_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_job_transition_events_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "_job_due_selections_ddl_statements", poisoned)
    monkeypatch.setattr(
        schema_module, "_daily_review_sidecar_ddl_statements", poisoned
    )
    monkeypatch.setattr(schema_module, "initialize_store", poisoned)
    monkeypatch.setattr(schema_module, "upgrade_store", poisoned)

    path = _build_v8_store(tmp_path / "frozen-v8.db")
    assert "daily_review_sidecar_occurrences" not in _table_names(path)
    assert "daily_review_sidecar_checkpoints" not in _table_names(path)
    assert _ledger(path) == V8_LEDGER
    conn = sqlite3.connect(str(path))
    try:
        stamped = conn.execute("PRAGMA application_id").fetchone()[0]
    finally:
        conn.close()
    assert stamped == 0x56334331

    # The poison lifts only for the current binary's own open path: the
    # frozen v8 store upgrades through the registered v9 step.
    monkeypatch.undo()
    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "daily_review_sidecar_checkpoints" in _table_names(path)
        assert store.job_repository().get("job-a") is not None


# -- fresh v9 shape ---------------------------------------------------------------


def test_fresh_v9_initialization_and_exact_reopen(tmp_path):
    path = tmp_path / "fresh-v9.db"
    with CandidateStore.open(path) as store:
        assert V3_SCHEMA_VERSION == 15
        occurrence_columns = {
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_occurrences)"
            )
        }
        assert occurrence_columns == frozenset(
            {
                "occurrence_id",
                "occurrence_schema_version",
                "parent_job_id",
                "parent_job_fingerprint",
                "registered_at",
            }
        )
        checkpoint_columns = {
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_checkpoints)"
            )
        }
        assert checkpoint_columns == frozenset(
            {
                "checkpoint_id",
                "occurrence_id",
                "checkpoint_schema_version",
                "sequence",
                "phase",
                "kind",
                "idempotency_key",
                "operation_key",
                "semantic_fingerprint",
                "authorized_attempt_count",
                "occurred_at",
                "recorded_at",
                "predecessor_checkpoint_id",
                "predecessor_fingerprint",
                "evidence_json",
            }
        )
        assert [
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_occurrences)"
            )
            if int(row[5]) > 0
        ] == ["occurrence_id"]
        assert [
            str(row[1])
            for row in store.conn.execute(
                "PRAGMA table_info(daily_review_sidecar_checkpoints)"
            )
            if int(row[5]) > 0
        ] == ["checkpoint_id"]
        unique = {
            tuple(
                str(item[2])
                for item in store.conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in store.conn.execute(
                "PRAGMA index_list(daily_review_sidecar_checkpoints)"
            )
            if row[2]
        }
        assert ("occurrence_id", "sequence") in unique
        assert ("occurrence_id", "phase", "kind") in unique
        assert ("occurrence_id", "idempotency_key") in unique
        occurrence_unique = {
            tuple(
                str(item[2])
                for item in store.conn.execute(f"PRAGMA index_info({row[1]})")
            )
            for row in store.conn.execute(
                "PRAGMA index_list(daily_review_sidecar_occurrences)"
            )
            if row[2]
        }
        assert ("parent_job_id",) in occurrence_unique
        fk_occurrence = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in store.conn.execute(
                "PRAGMA foreign_key_list(daily_review_sidecar_occurrences)"
            )
        }
        assert ("parent_job_id", "jobs", "job_id") in fk_occurrence
        fk_checkpoints = {
            (str(row[3]), str(row[2]), str(row[4]))
            for row in store.conn.execute(
                "PRAGMA foreign_key_list(daily_review_sidecar_checkpoints)"
            )
        }
        assert (
            "occurrence_id",
            "daily_review_sidecar_occurrences",
            "occurrence_id",
        ) in fk_checkpoints
        assert _ledger(path) == FULL_LEDGER

    def ledger_with_timestamps():
        conn = sqlite3.connect(str(path))
        try:
            return [
                tuple(row)
                for row in conn.execute(
                    "SELECT version, name, applied_at FROM "
                    "v3_schema_migrations ORDER BY version"
                )
            ]
        finally:
            conn.close()

    first = ledger_with_timestamps()
    with CandidateStore.open(path) as store:
        assert ledger_with_timestamps() == first
        store.sidecar_repository()
    assert ledger_with_timestamps() == first


# -- the genuine v8 -> v9 migration -----------------------------------------------


def test_exact_v8_store_upgrades_to_v9_preserving_every_row(tmp_path):
    path = _build_v8_store(tmp_path / "migrate-v8.db")
    assert "daily_review_sidecar_occurrences" not in _table_names(path)
    assert "daily_review_sidecar_checkpoints" not in _table_names(path)
    assert _ledger(path) == V8_LEDGER
    before = _dump_tables(path, REPRESENTATIVE_TABLES)
    assert len(before["candidates"]) == 1
    assert len(before["candidate_events"]) == 1
    assert len(before["legacy_imports"]) == 1
    assert len(before["jobs"]) == 2
    assert len(before["job_transition_events"]) == 2
    assert len(before["job_due_selections"]) == 1
    assert len(before["agent_acceptance_receipts"]) == 1
    assert len(before["agent_publication_intents"]) == 1
    assert len(before["agent_publication_commits"]) == 1

    with CandidateStore.open(path) as store:
        assert _ledger(path) == FULL_LEDGER
        assert "daily_review_sidecar_occurrences" in _table_names(path)
        assert "daily_review_sidecar_checkpoints" in _table_names(path)
        assert _dump_tables(path, REPRESENTATIVE_TABLES) == before
        assert store.job_repository().get("job-a") is not None
        # The migrated v9 store reads the preserved committed
        # publication strictly through the C2b codec.
        from trader.persistence.agent_publication import decode_publication_commit

        commit_row = store.conn.execute(
            "SELECT * FROM agent_publication_commits"
        ).fetchone()
        commit = decode_publication_commit(commit_row)
        assert commit.publication_id.startswith("agpub_")

    # An exact v9 reopen is a no-op.
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_sidecar_over_the_migrated_v8_store(tmp_path):
    # End-to-end over a genuinely migrated v8 store: the sidecar
    # boundary is fully usable after the v9 upgrade.
    path = _build_v8_store(tmp_path / "publish-v8.db")
    with CandidateStore.open(path) as store:
        from trader.jobs import (
            DAILY_REVIEW_SIDECAR_JOB_TYPE,
            SidecarCheckpointCommand,
            SidecarCheckpointKind,
            SidecarEvidenceRef,
            SidecarPhase,
        )

        job = DomainJob(
            identity=JobIdentity(
                job_id="job-dr-v8",
                job_type=DAILY_REVIEW_SIDECAR_JOB_TYPE,
                subject_type=JobSubjectType.OCCURRENCE,
                subject_id="occ-dr-v8",
                idempotency_key="idem-dr-v8",
            ),
            status=JobStatus.SCHEDULED,
            scheduled_at=SCHEDULED_AT,
            deadline_at=NOW + timedelta(hours=3),
            attempt_count=0,
            max_attempts=3,
            input_ref=JOB_INPUT_REF,
            input_hash=JOB_SHA,
            created_at=NOW,
        )
        repo = store.job_repository()
        repo.create(job)
        sidecar = store.sidecar_repository()
        sidecar.register(job)
        repo.apply_transition(
            "job-dr-v8",
            JobTransition(
                kind=JobTransitionKind.CLAIM,
                idempotency_key="claim-dr",
                expected_attempt_count=0,
                occurred_at=SCAN_AT,
                lease_owner="worker-dr",
                claim_token="token-dr",
                lease_until=LEASE_UNTIL,
            ),
        )
        repo.apply_transition(
            "job-dr-v8",
            JobTransition(
                kind=JobTransitionKind.START,
                idempotency_key="start-dr",
                expected_attempt_count=1,
                occurred_at=SCAN_AT,
                claim_token="token-dr",
            ),
        )
        record = sidecar.append_checkpoint(
            SidecarCheckpointCommand(
                occurrence_id="occ-dr-v8",
                phase=SidecarPhase.PREPARE,
                kind=SidecarCheckpointKind.INTENT,
                idempotency_key="pi-v8",
                operation_key="op-prepare",
                expected_attempt_count=1,
                occurred_at=SCAN_AT,
                claim_token="token-dr",
                predecessor_checkpoint_id=None,
                evidence=(
                    SidecarEvidenceRef(ref="evidence://v8", sha256="b" * 64),
                ),
            )
        )
        assert record.sequence == 1


def test_v8_to_v9_migration_rolls_back_tables_and_ledger_together(tmp_path):
    path = _build_v8_store(tmp_path / "rollback-v8.db")

    original = schema_module.format_utc

    def injected(moment):
        raise RuntimeError("injected migration failure")

    schema_module.format_utc = injected
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        with pytest.raises(RuntimeError, match="injected"):
            schema_module.upgrade_store(conn)
    finally:
        schema_module.format_utc = original
        conn.close()

    assert "daily_review_sidecar_occurrences" not in _table_names(path)
    assert "daily_review_sidecar_checkpoints" not in _table_names(path)
    assert _ledger(path) == V8_LEDGER
    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


def test_concurrent_exact_v8_opens_leave_one_exact_v9_generation(
    tmp_path, monkeypatch
):
    path = _build_v8_store(tmp_path / "race-v8.db")

    original = schema_module._ledger_rows
    state = {"injecting": False, "injected": False}

    def racing_ledger_rows(conn):
        if state["injecting"] or state["injected"]:
            return original(conn)
        state["injected"] = True
        state["injecting"] = True
        try:
            with CandidateStore.open(path) as rival:
                assert rival.job_repository().get("job-a") is not None
        finally:
            state["injecting"] = False
        return list(schema_module.V3_LEDGER_HISTORY[:8])

    monkeypatch.setattr(schema_module, "_ledger_rows", racing_ledger_rows)

    with CandidateStore.open(path) as store:
        assert store.job_repository().get("job-a") is not None

    conn = sqlite3.connect(str(path))
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 9"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM v3_schema_migrations WHERE version = 10"
            ).fetchone()[0]
            == 1
        )
        assert (
            conn.execute("SELECT COUNT(*) FROM v3_schema_migrations"
            ).fetchone()[0] == 15
        )
    finally:
        conn.close()

    with CandidateStore.open(path):
        assert _ledger(path) == FULL_LEDGER


# -- ambiguous and future shapes fail closed --------------------------------------


def test_partial_v9_shapes_under_lower_ledgers_are_rejected(tmp_path):
    # A v8 ledger already carrying a v9-owned table is an ambiguous
    # partial future generation: rejected before any write.
    path = _build_v8_store(tmp_path / "partial-v8.db")
    _mutate(
        path,
        "CREATE TABLE daily_review_sidecar_occurrences ("
        "occurrence_id TEXT PRIMARY KEY, occurrence_schema_version INTEGER NOT NULL, "
        "parent_job_id TEXT NOT NULL UNIQUE, parent_job_fingerprint TEXT NOT NULL, "
        "registered_at TEXT NOT NULL)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(path)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(path) == V8_LEDGER

    both = _build_v8_store(tmp_path / "partial-both-v8.db")
    _mutate(
        both,
        "CREATE TABLE daily_review_sidecar_occurrences ("
        "occurrence_id TEXT PRIMARY KEY)",
        "CREATE TABLE daily_review_sidecar_checkpoints ("
        "checkpoint_id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(both)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(both) == V8_LEDGER

    far = _build_v8_store(tmp_path / "partial-v2.db")
    _mutate(
        far,
        "DELETE FROM v3_schema_migrations WHERE version >= 3",
        "DROP TABLE agent_publication_commits",
        "DROP TABLE agent_publication_intents",
        "DROP TABLE agent_acceptance_receipts",
        "DROP TABLE job_due_selections",
        "DROP TABLE job_transition_events",
        "CREATE TABLE daily_review_sidecar_checkpoints ("
        "checkpoint_id TEXT PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(far)
    assert excinfo.value.reason == "malformed_schema"
    assert _ledger(far) == FULL_LEDGER[:2]

    # A v9 ledger with only one of the two tables is a partial current
    # shape and fails closed on reopen.
    incomplete = tmp_path / "incomplete-v9.db"
    with CandidateStore.open(incomplete):
        pass
    _mutate(
        incomplete,
        "DROP TABLE daily_review_sidecar_checkpoints",
        "DELETE FROM v3_schema_migrations WHERE version = 9",
        "INSERT INTO v3_schema_migrations(version, name, applied_at) "
        "VALUES (9, 'daily-review-sidecar-checkpoints-v1', "
        "'2026-09-24T00:00:00Z')",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(incomplete)
    assert excinfo.value.reason == "malformed_schema"


def test_v9_ledger_gapped_unknown_and_newer_histories_fail_closed(tmp_path):
    cases = {
        "gapped": (
            "DELETE FROM v3_schema_migrations WHERE version = 3",
            "malformed_schema",
        ),
        "unknown-name": (
            "UPDATE v3_schema_migrations SET name = 'other' WHERE version = 9",
            "malformed_schema",
        ),
        "duplicated-name": (
            "UPDATE v3_schema_migrations "
            "SET name = 'daily-review-sidecar-checkpoints-v1' WHERE version = 8",
            "malformed_schema",
        ),
        "newer": (
            "INSERT INTO v3_schema_migrations(version, name, applied_at) "
            "VALUES (16, 'future', '2027-01-01T00:00:00Z')",
            "newer_schema",
        ),
    }
    for label, (statement, reason) in cases.items():
        path = tmp_path / f"ledger-{label}.db"
        with CandidateStore.open(path):
            pass
        _mutate(path, statement)
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == reason, label
        assert _ledger(path) != FULL_LEDGER, label


def test_older_binary_v8_view_fences_a_v9_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v9.db"
    with CandidateStore.open(path):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 8)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:8]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER


def test_older_binary_v9_view_fences_a_v10_store(tmp_path, monkeypatch):
    path = tmp_path / "fence-v10.db"
    with CandidateStore.open(path):
        pass
    monkeypatch.setattr(schema_module, "V3_SCHEMA_VERSION", 9)
    monkeypatch.setattr(
        schema_module, "V3_LEDGER_HISTORY", schema_module.V3_LEDGER_HISTORY[:9]
    )
    try:
        with pytest.raises(V3StoreIdentityError) as excinfo:
            CandidateStore.open(path)
        assert excinfo.value.reason == "newer_schema"
    finally:
        monkeypatch.undo()
    assert _ledger(path) == FULL_LEDGER


# -- the live V2 guards remain in force -------------------------------------------


def test_live_v2_path_and_alias_guards_remain(tmp_path):
    from trader.dbpaths import live_db_path

    live = live_db_path()
    for candidate in (live,):
        with pytest.raises(Exception) as excinfo:
            CandidateStore.open(candidate)
        assert "live V2 runtime database" in str(excinfo.value)

    alias = tmp_path / "alias.db"
    alias.symlink_to(live)
    try:
        with pytest.raises(Exception) as excinfo:
            CandidateStore.open(alias)
        assert "live V2 runtime database" in str(excinfo.value)
    finally:
        alias.unlink()

    v2_shaped = tmp_path / "v2-shaped.db"
    conn = sqlite3.connect(str(v2_shaped))
    try:
        conn.execute("CREATE TABLE markets (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE strategies (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(v2_shaped)
    assert excinfo.value.reason == "v2_store"

    mixed = tmp_path / "mixed.db"
    with CandidateStore.open(mixed):
        pass
    _mutate(
        mixed,
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)",
    )
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(mixed)
    assert excinfo.value.reason == "mixed_marker"

    foreign = tmp_path / "foreign.db"
    conn = sqlite3.connect(str(foreign))
    try:
        conn.execute("PRAGMA application_id = 12345")
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(V3StoreIdentityError) as excinfo:
        CandidateStore.open(foreign)
    assert excinfo.value.reason == "foreign_application_id"

    # A foreign-key-disabled connection can never construct the
    # sidecar repository even with the private token imported.
    from trader.persistence.sidecar_repository import (
        _SIDECAR_REPOSITORY_CAPABILITY,
        DailyReviewSidecarRepository,
    )

    guarded = tmp_path / "guarded.db"
    with CandidateStore.open(guarded):
        pass
    conn = sqlite3.connect(str(guarded), isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        with pytest.raises(V3StoreIdentityError) as excinfo:
            DailyReviewSidecarRepository(
                conn, _SIDECAR_REPOSITORY_CAPABILITY
            )
        assert excinfo.value.reason == "foreign_keys_disabled"
    finally:
        conn.close()
