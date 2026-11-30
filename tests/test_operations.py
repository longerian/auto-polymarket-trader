import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from trader.daily import (
    DailyCandidate,
    DailyCandidateDecision,
    DailyFinalizeResult,
    DailyManifest,
    DailyPrepareResult,
    DailyQuote,
    DailyStrategyPlan,
    T2FinalizeResult,
    T2PrepareResult,
)
from trader.execution import ExecutionRejected
from trader.models import Outcome, StrategyMode
from trader.operations import DailyOperationsService
from trader.operations_models import (
    DiagnosticSeverity,
    WorkflowSource,
    WorkflowStage,
    WorkflowStatus,
)
from trader.operations_storage import OperationsStorage
from trader.storage import Storage

NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


@dataclass(frozen=True)
class FakePreflight:
    ready: bool
    strategy_id: str
    blockers: tuple[str, ...] = ()


class FakeActions:
    def __init__(self, root: Path, candidates=None):
        self.root = root
        self.candidates = candidates or (
            ("m001", "market-1", NOW + timedelta(hours=24)),
        )
        self.sync_calls = 0
        self.health_calls = 0
        self.prepare_t24_calls = 0
        self.finalize_t24_calls = 0
        self.prepare_t2_calls: dict[str, int] = {}
        self.finalize_t2_calls: dict[str, int] = {}
        self.preflight_calls: dict[str, int] = {}
        self.report_calls = 0
        self.fail_sync = False
        self.sync_error = "remote unavailable"
        self.sync_exception_type = RuntimeError
        self.recommend_t2 = True
        self.preflight_ready = True
        self.preflight_blockers: tuple[str, ...] = ()
        self.t2_dirs: dict[str, Path] = {}
        self.run_id = NOW.strftime("%Y%m%dT%H%M%SZ")
        self.run_dir = root / self.run_id

    def sync_and_settle(self, now):
        self.sync_calls += 1
        if self.fail_sync:
            raise self.sync_exception_type(self.sync_error)
        return {"orders": 0}

    def health(self, now):
        self.health_calls += 1
        return {"ready": True}

    def prepare_t24(self, hours, now, *, excluded_market_ids=()):
        self.prepare_t24_calls += 1
        self.run_dir.mkdir(parents=True, exist_ok=True)
        research_dir = self.run_dir / "research"
        research_dir.mkdir(exist_ok=True)
        excluded = frozenset(excluded_market_ids)
        manifest = DailyManifest(
            run_id=self.run_id,
            created_at=now,
            horizon_hours=hours,
            candidates=tuple(
                DailyCandidate(
                    candidate_key=key,
                    market_id=market_id,
                    event_id=f"event-{market_id}",
                    question=f"{key} winner?",
                    competition="epl",
                    home_team=f"Home {key}",
                    away_team=f"Away {key}",
                    kickoff_utc=kickoff,
                    kickoff_beijing=kickoff + timedelta(hours=8),
                    rules="90 minutes",
                    rules_verified=True,
                    quotes=(),
                )
                for key, market_id, kickoff in self.candidates
                if market_id not in excluded
            ),
        )
        candidates_json = self.run_dir / "candidates.json"
        candidates_json.write_text(manifest.model_dump_json(), encoding="utf-8")
        candidates_markdown = self.run_dir / "candidates.md"
        candidates_markdown.write_text("candidates", encoding="utf-8")
        research_brief = self.run_dir / "research-brief.md"
        research_brief.write_text("research", encoding="utf-8")
        return DailyPrepareResult(
            run_id=self.run_id,
            run_dir=self.run_dir,
            candidates_json=candidates_json,
            candidates_markdown=candidates_markdown,
            research_brief=research_brief,
            research_dir=research_dir,
        )

    def finalize_t24(self, run_id, now):
        self.finalize_t24_calls += 1
        plan = self._plan(now, phase="T24", candidate_key=None)
        plan_json = self.run_dir / f"strategy-plan-{self.finalize_t24_calls}.json"
        plan_json.write_text(plan.model_dump_json(), encoding="utf-8")
        plan_markdown = plan_json.with_suffix(".md")
        plan_markdown.write_text("plan", encoding="utf-8")
        return DailyFinalizeResult(
            run_id=run_id,
            run_dir=self.run_dir,
            plan_json=plan_json,
            plan_markdown=plan_markdown,
            plan=plan,
        )

    def prepare_t2(self, run_id, now, candidate_key=None, lineage=None):
        assert candidate_key is not None
        self.prepare_t2_calls[candidate_key] = (
            self.prepare_t2_calls.get(candidate_key, 0) + 1
        )
        scoped = self._t2_dir(candidate_key, lineage)
        self.t2_dirs[candidate_key] = scoped
        research_dir = scoped / "research"
        research_dir.mkdir(parents=True, exist_ok=True)
        original = DailyManifest.model_validate_json(
            (self.run_dir / "candidates.json").read_text(encoding="utf-8")
        )
        candidate = next(
            row for row in original.candidates if row.candidate_key == candidate_key
        )
        manifest = DailyManifest(
            run_id=run_id,
            created_at=now,
            horizon_hours=2,
            candidates=(candidate,),
        )
        candidates_json = scoped / "candidates.json"
        candidates_json.write_text(manifest.model_dump_json(), encoding="utf-8")
        research_brief = scoped / "research-brief.md"
        research_brief.write_text("late research", encoding="utf-8")
        return T2PrepareResult(
            run_id=run_id,
            run_dir=scoped,
            candidates_json=candidates_json,
            research_brief=research_brief,
            research_dir=research_dir,
        )

    def finalize_t2(self, run_id, now, candidate_key=None, lineage=None):
        assert candidate_key is not None
        self.finalize_t2_calls[candidate_key] = (
            self.finalize_t2_calls.get(candidate_key, 0) + 1
        )
        scoped = self._t2_dir(candidate_key, lineage)
        plan = self._plan(now, phase="T2", candidate_key=candidate_key)
        attempt = self.finalize_t2_calls[candidate_key]
        plan_json = scoped / f"strategy-plan-{attempt}.json"
        plan_json.write_text(plan.model_dump_json(), encoding="utf-8")
        plan_markdown = scoped / f"strategy-plan-{attempt}.md"
        plan_markdown.write_text("t2 plan", encoding="utf-8")
        return T2FinalizeResult(
            run_id=run_id,
            run_dir=scoped,
            plan_json=plan_json,
            plan_markdown=plan_markdown,
            plan=plan,
        )

    def preflight(self, strategy_id, now):
        key = strategy_id.removeprefix("strategy-")
        self.preflight_calls[key] = self.preflight_calls.get(key, 0) + 1
        return FakePreflight(
            ready=self.preflight_ready,
            strategy_id=strategy_id,
            blockers=self.preflight_blockers,
        )

    def report(self, now):
        self.report_calls += 1
        return {"status": "complete"}

    def _t2_dir(self, candidate_key, lineage):
        scoped = self.run_dir / "t2" / candidate_key
        if lineage is None:
            return scoped
        key = sha256(lineage.encode("utf-8")).hexdigest()
        return scoped / "lineages" / key

    def _plan(self, now, *, phase, candidate_key):
        candidates = []
        for key, market_id, _ in self.candidates:
            if candidate_key is not None and key != candidate_key:
                continue
            candidates.append(
                DailyCandidateDecision(
                    candidate_key=key,
                    market_id=market_id,
                    match=key,
                    research_status="accepted",
                    research=None,
                    decision=(
                        "recommend"
                        if phase == "T2" and self.recommend_t2
                        else "no_trade"
                    ),
                    blockers=(),
                    strategies=(),
                    recommended_strategy_id=(
                        f"strategy-{key}"
                        if phase == "T2" and self.recommend_t2
                        else None
                    ),
                )
            )
        return DailyStrategyPlan(
            run_id=self.run_id,
            created_at=now,
            preferred_mode=StrategyMode.CONSERVATIVE,
            candidates=tuple(candidates),
            phase=phase,
        )


class HardenedFakeActions(FakeActions):
    background_hardened = True

    def for_background(self):
        return self


class UnmarkedMutatingActions(FakeActions):
    def __init__(self, root):
        super().__init__(root)
        self.remote_mutation_calls = 0

    def sync_and_settle(self, now):
        self.remote_mutation_calls += 1
        return super().sync_and_settle(now)


@pytest.fixture
def harness(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    service = DailyOperationsService(operations, actions, horizon_hours=48)
    yield service, actions, operations
    storage.close()


def _write_research(actions: FakeActions, candidate_key: str, *, phase="T24"):
    folder = (
        actions.run_dir / "research"
        if phase == "T24"
        else actions.t2_dirs[candidate_key] / "research"
    )
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{candidate_key}.json"
    path.write_text(json.dumps({"candidate_key": candidate_key}), encoding="utf-8")
    return path


def test_resume_stops_at_t24_research_and_reuses_completed_stages(harness):
    service, actions, operations = harness

    first = service.create(source=WorkflowSource.INTERACTIVE, now=NOW)
    second = service.resume(first.workflow_id, now=NOW)

    assert first.stage is WorkflowStage.AWAITING_T24_RESEARCH
    assert first.required_action == "research_t24"
    assert second.required_action == "research_t24"
    assert actions.sync_calls == 1
    assert actions.prepare_t24_calls == 1
    persisted = operations.load_workflow(first.workflow_id)
    assert persisted.daily_run_id == actions.run_id
    assert persisted.run_dir == str(actions.run_dir)
    assert persisted.pending_action == "research_t24"


def test_resume_completes_t24_workflow_when_every_candidate_has_expired(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW - timedelta(hours=2)),
            ("m002", "market-2", NOW - timedelta(minutes=1)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)

    result = service.resume(created.workflow_id, now=NOW)

    assert result.status is WorkflowStatus.COMPLETED
    assert result.stage is WorkflowStage.COMPLETED
    assert result.required_action == "none"
    assert result.automation_directives == ()
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.pending_action is None
    audit = storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'workflow_expired_no_future_candidates'"
    ).fetchone()
    assert audit is not None
    assert json.loads(str(audit["payload_json"]))["candidate_count"] == 2
    storage.close()


@pytest.mark.parametrize(
    "error_type", [RuntimeError, ValueError, LookupError, ExecutionRejected]
)
def test_untrusted_stage_failure_does_not_persist_or_return_secret(
    harness, error_type
):
    service, actions, operations = harness
    sentinel = "SENTINEL-PRIVATE-CREDENTIAL"
    actions.fail_sync = True
    actions.sync_error = sentinel
    actions.sync_exception_type = error_type

    result = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    run = operations.load_workflow(result.workflow_id)
    attempt = operations.conn.execute(
        """
        SELECT error FROM workflow_stage_attempts
        WHERE workflow_id = ? ORDER BY id DESC LIMIT 1
        """,
        (result.workflow_id,),
    ).fetchone()

    assert sentinel not in " ".join(result.blockers)
    assert sentinel not in str(run.last_error)
    assert sentinel not in str(attempt["error"])
    assert result.blockers == (f"{error_type.__name__}: operation failed",)


def test_integrity_error_failure_persists_constraint_detail(harness):
    """Issue #80: the durable stage-attempt error must name the violated
    constraint (sqlite's message is table/column names only), otherwise
    the sanitized "IntegrityError: operation failed" hid which write
    collided and the incident had to be reconstructed by hand."""
    service, actions, operations = harness
    actions.fail_sync = True
    actions.sync_exception_type = sqlite3.IntegrityError
    actions.sync_error = "UNIQUE constraint failed: research_runs.id"

    result = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    run = operations.load_workflow(result.workflow_id)
    attempt = operations.conn.execute(
        """
        SELECT error FROM workflow_stage_attempts
        WHERE workflow_id = ? ORDER BY id DESC LIMIT 1
        """,
        (result.workflow_id,),
    ).fetchone()

    assert attempt["error"] == (
        "IntegrityError: UNIQUE constraint failed: research_runs.id"
    )
    assert run.last_error == attempt["error"]
    assert result.blockers == (
        "IntegrityError: UNIQUE constraint failed: research_runs.id",
    )


def test_integrity_error_with_untrusted_message_is_masked(harness):
    """Issue #80 R1 (5): sqlite's IntegrityError str() is untrusted — a
    CHECK constraint embeds its expression, which operators can seed with
    credential material. Only allowlisted constraint-name shapes
    (table.column lists) may be echoed into durable error rows."""
    service, actions, operations = harness
    sentinel = "SENTINEL-PRIVATE-CREDENTIAL"
    actions.fail_sync = True
    actions.sync_exception_type = sqlite3.IntegrityError
    actions.sync_error = (
        f"CHECK constraint failed: rules != '{sentinel}'"
    )

    result = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    run = operations.load_workflow(result.workflow_id)
    attempt = operations.conn.execute(
        """
        SELECT error FROM workflow_stage_attempts
        WHERE workflow_id = ? ORDER BY id DESC LIMIT 1
        """,
        (result.workflow_id,),
    ).fetchone()

    assert attempt["error"] == "IntegrityError: operation failed"
    assert run.last_error == "IntegrityError: operation failed"
    assert sentinel not in " ".join(result.blockers)
    assert sentinel not in str(run.last_error)
    assert sentinel not in str(attempt["error"])
    assert result.blockers == ("IntegrityError: operation failed",)


def test_t24_completion_emits_one_t2_directive_per_candidate(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=24)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
        ),
    )
    service = DailyOperationsService(OperationsStorage(storage), actions)
    first = service.create(source=WorkflowSource.INTERACTIVE, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")

    result = service.resume(first.workflow_id, now=NOW)

    assert result.stage is WorkflowStage.AWAITING_T2_WINDOW
    assert [row.market_id for row in result.automation_directives] == [
        "market-1",
        "market-2",
    ]
    assert [row.scheduled_for for row in result.automation_directives] == [
        NOW + timedelta(hours=22),
        NOW + timedelta(hours=28),
    ]
    pending = service.pending_t2_directives(NOW)
    assert [row.market_id for row in pending] == ["market-1"]
    storage.close()


def test_new_base_workflow_only_contains_markets_not_owned_by_active_workflows(
    tmp_path,
):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    first_actions = FakeActions(tmp_path / "runs")
    first_service = DailyOperationsService(operations, first_actions)
    first = first_service.create(source=WorkflowSource.INTERACTIVE, now=NOW)
    _write_research(first_actions, "m001")
    first_service.resume(first.workflow_id, now=NOW)

    second_actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=24)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
        ),
    )
    second_actions.run_id = (NOW + timedelta(hours=6)).strftime("%Y%m%dT%H%M%SZ")
    second_actions.run_dir = tmp_path / "runs" / second_actions.run_id
    second_service = DailyOperationsService(operations, second_actions)

    second = second_service.create(
        source=WorkflowSource.AUTOMATION, now=NOW + timedelta(hours=6)
    )

    manifest = DailyManifest.model_validate_json(
        Path(second.artifacts["candidates_json"]).read_text(encoding="utf-8")
    )
    assert second.required_action == "research_t24"
    assert [candidate.market_id for candidate in manifest.candidates] == ["market-2"]
    storage.close()


def test_staggered_candidates_finalize_independently_across_restarts(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=8)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)

    restarted = DailyOperationsService(operations, actions)
    first = restarted.resume(
        created.workflow_id, now=NOW + timedelta(hours=2), candidate_key="m001"
    )
    assert first.required_action == "research_t2"
    _write_research(actions, "m001", phase="T2")
    first_done = DailyOperationsService(operations, actions).resume(
        created.workflow_id, now=NOW + timedelta(hours=2), candidate_key="m001"
    )
    assert first_done.required_action == "approve_trade"
    assert first_done.stage is WorkflowStage.AWAITING_T2_WINDOW
    assert first_done.candidate_key == "m001"
    first_t2_dir = actions.t2_dirs["m001"]
    first_t2_plan = first_t2_dir / "strategy-plan-1.json"
    first_t2_research = first_t2_dir / "research" / "m001.json"
    first_t2_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    superseded = DailyOperationsService(operations, actions).resume(
        created.workflow_id, now=NOW + timedelta(hours=2), candidate_key="m001"
    )
    assert superseded.required_action == "approve_trade"
    assert actions.finalize_t2_calls["m001"] == 2
    assert first_t2_plan.exists()
    assert (first_t2_dir / "strategy-plan-2.json").exists()

    second = DailyOperationsService(operations, actions).resume(
        created.workflow_id, now=NOW + timedelta(hours=6), candidate_key="m002"
    )
    assert second.required_action == "research_t2"
    _write_research(actions, "m002", phase="T2")
    second_done = DailyOperationsService(operations, actions).resume(
        created.workflow_id, now=NOW + timedelta(hours=6), candidate_key="m002"
    )

    assert second_done.required_action == "approve_trade"
    assert second_done.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    assert actions.prepare_t2_calls == {"m001": 1, "m002": 1}
    assert actions.finalize_t2_calls == {"m001": 2, "m002": 1}
    assert first_t2_plan.exists()
    assert (actions.t2_dirs["m002"] / "strategy-plan-1.json").exists()

    repeated = DailyOperationsService(operations, actions).resume(
        created.workflow_id, now=NOW + timedelta(hours=6), candidate_key="m002"
    )
    assert repeated.required_action == "approve_trade"
    assert actions.prepare_t2_calls == {"m001": 1, "m002": 1}
    assert actions.finalize_t2_calls == {"m001": 2, "m002": 1}
    assert actions.preflight_calls == {"m001": 1, "m002": 1}
    storage.close()


def test_changed_t24_research_creates_new_attempt_and_preserves_prior_output(harness):
    service, actions, operations = harness
    created = service.create(source=WorkflowSource.INTERACTIVE, now=NOW)
    research = _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    first_output = actions.run_dir / "strategy-plan-1.json"

    research.write_text(json.dumps({"candidate_key": "m001", "revision": 2}))
    result = service.resume(created.workflow_id, now=NOW)

    assert result.required_action == "wait_t2"
    assert actions.finalize_t24_calls == 2
    assert first_output.exists()
    assert (actions.run_dir / "strategy-plan-2.json").exists()
    assert operations.storage.scalar(
        "SELECT COUNT(*) FROM workflow_stage_attempts "
        "WHERE workflow_id = ? AND stage = 't24_finalized'",
        (created.workflow_id,),
    ) == 2

    research.write_text(json.dumps({"candidate_key": "m001"}))
    reverted = service._advance_t2(
        operations.load_workflow(created.workflow_id), NOW, None
    )
    assert reverted.required_action == "wait_t2"
    assert actions.finalize_t24_calls == 2


def test_changed_t24_lineage_requires_new_scoped_t2_preparation(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    t24_research = _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    first = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    first_run_dir = Path(first.artifacts["run_dir"])

    t24_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    second = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )

    assert first.required_action == "research_t2"
    assert second.required_action == "research_t2"
    assert actions.prepare_t2_calls == {"m001": 2}
    assert Path(second.artifacts["run_dir"]) != first_run_dir
    assert first_run_dir.exists()


def test_status_artifacts_follow_reverted_t24_lineage(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    t24_research = _write_research(actions, "m001")
    original_research = t24_research.read_text(encoding="utf-8")
    service.resume(created.workflow_id, now=NOW)
    first = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    first_run_dir = Path(first.artifacts["run_dir"])

    t24_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    second = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    second_run_dir = Path(second.artifacts["run_dir"])
    assert second_run_dir != first_run_dir

    t24_research.write_text(original_research, encoding="utf-8")
    reverted = service.status(created.workflow_id, candidate_key="m001")

    assert Path(reverted.artifacts["run_dir"]) == first_run_dir
    assert Path(reverted.artifacts["run_dir"]) != second_run_dir


def test_approval_context_follows_current_lineage_after_a_b_a_revert(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    t24_research = _write_research(actions, "m001")
    original = t24_research.read_text(encoding="utf-8")
    service.resume(created.workflow_id, now=NOW)
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    first = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    first_context = first.approval_context

    t24_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": "B"}),
        encoding="utf-8",
    )
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    second = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    second_context = second.approval_context

    t24_research.write_text(original, encoding="utf-8")
    reverted = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )

    assert first_context is not None
    assert second_context is not None, repr(second)
    assert reverted.approval_context is not None
    assert first_context["t24_fingerprint"] != second_context["t24_fingerprint"]
    assert reverted.approval_context == first_context
    assert reverted.approval_context != second_context
    storage.close()


def test_latest_no_trade_supersedes_older_recommendation(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    t24_research = _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    recommended = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    assert recommended.required_action == "approve_trade"

    actions.recommend_t2 = False
    t24_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    awaiting = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    assert awaiting.required_action == "research_t2"
    _write_research(actions, "m001", phase="T2")
    latest = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )

    assert latest.required_action == "none"
    assert latest.stage is WorkflowStage.COMPLETED
    assert latest.preflight is None


def test_latest_recommendation_supersedes_older_no_trade(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=8)),
        ),
    )
    actions.recommend_t2 = False
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    t24_research = _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    no_trade = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    # #132 R2: the no_trade candidate's own resume returns its
    # candidate-scoped terminal action, never the workflow wait view.
    assert no_trade.required_action == "none"
    assert no_trade.candidate_terminal_no_trade is True

    actions.recommend_t2 = True
    t24_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    awaiting = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    assert awaiting.required_action == "research_t2"
    _write_research(actions, "m001", phase="T2")
    latest = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )

    assert latest.required_action == "approve_trade"
    assert latest.stage is WorkflowStage.AWAITING_T2_WINDOW


def test_scoped_resume_reopens_waiting_approval_for_new_t24_lineage(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=6)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    second_t24 = _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)

    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    first = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    assert first.required_action == "approve_trade"

    actions.recommend_t2 = False
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m002",
    )
    _write_research(actions, "m002", phase="T2")
    waiting = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m002",
    )
    persisted_waiting = operations.load_workflow(created.workflow_id)
    # #132 R2: the no_trade candidate's own view is its terminal
    # decision; the workflow row keeps the sibling-driven gate.
    assert waiting.required_action == "none"
    assert waiting.candidate_terminal_no_trade is True
    assert persisted_waiting.status is WorkflowStatus.WAITING
    assert persisted_waiting.stage is WorkflowStage.AWAITING_TRADE_APPROVAL

    second_t24.write_text(
        json.dumps({"candidate_key": "m002", "revision": 2}),
        encoding="utf-8",
    )
    reopened = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m002",
    )

    assert reopened.required_action == "research_t2"
    persisted_reopened = operations.load_workflow(created.workflow_id)
    assert persisted_reopened.status is WorkflowStatus.ACTIVE
    assert persisted_reopened.stage is WorkflowStage.AWAITING_T2_WINDOW
    assert reopened.preflight is None


def _waiting_approval_workflow(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=6)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    t24_research = _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    recommended = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    assert recommended.required_action == "approve_trade"
    actions.recommend_t2 = False
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m002",
    )
    _write_research(actions, "m002", phase="T2")
    waiting = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m002",
    )
    assert waiting.status is WorkflowStatus.WAITING
    # #132 R2: the no_trade sibling's own view is its terminal decision
    # (none + explicit signal), never the sibling-driven approve_trade.
    assert waiting.required_action == "none"
    assert waiting.candidate_terminal_no_trade is True
    current = service.status(created.workflow_id, candidate_key="m001")
    assert current.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    assert current.required_action == "approve_trade"
    assert current.preflight is not None
    return service, actions, operations, created.workflow_id, t24_research


def test_ready_preflight_still_allows_staggered_trade_approval(tmp_path):
    service, _, _, workflow_id, _ = _waiting_approval_workflow(tmp_path)

    result = service.status(workflow_id, candidate_key="m001")

    assert result.status is WorkflowStatus.WAITING
    assert result.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    assert result.required_action == "approve_trade"
    assert result.preflight["ready"] is True


def test_truthy_non_boolean_preflight_readiness_fails_closed(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    actions.preflight_ready = "false"
    actions.preflight_blockers = ("preflight readiness is not Boolean",)

    result = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )

    assert result.required_action == "investigate"
    assert result.status is not WorkflowStatus.WAITING
    assert result.preflight["ready"] == "false"
    assert "preflight readiness is not Boolean" in result.blockers


def test_blocked_preflight_never_becomes_approval_after_other_candidate_finishes(
    tmp_path,
):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=6)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    _write_research(actions, "m001", phase="T2")
    actions.preflight_ready = False
    actions.preflight_blockers = ("risk controls blocked preflight",)
    blocked = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=2),
        candidate_key="m001",
    )
    assert blocked.required_action == "investigate"
    assert blocked.preflight["ready"] is False

    actions.recommend_t2 = False
    service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m002",
    )
    _write_research(actions, "m002", phase="T2")
    final = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m002",
    )

    assert final.required_action == "none"
    # #132 R2 (review P0-1): B does NOT inherit the sibling-driven
    # workflow-level investigate — it returns its own terminal decision.
    assert final.candidate_terminal_no_trade is True
    assert "risk controls blocked preflight" not in " ".join(final.blockers)
    assert final.preflight is None
    persisted = service.status(created.workflow_id, candidate_key="m001")
    assert persisted.required_action == "investigate"
    assert persisted.preflight is None
    assert "risk controls blocked preflight" in persisted.blockers


def test_waiting_approval_returns_to_t24_research_when_research_is_missing(
    tmp_path,
):
    service, _, operations, workflow_id, t24_research = (
        _waiting_approval_workflow(tmp_path)
    )
    t24_research.unlink()

    preview = service.status(workflow_id, candidate_key="m001")
    assert preview.stage is WorkflowStage.AWAITING_T24_RESEARCH
    assert preview.required_action == "research_t24"
    assert preview.preflight is None
    assert "plan_json" not in preview.artifacts

    result = service.resume(
        workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m001",
    )

    assert result.status is WorkflowStatus.ACTIVE
    assert result.stage is WorkflowStage.AWAITING_T24_RESEARCH
    assert result.required_action == "research_t24"
    assert result.preflight is None
    assert "plan_json" not in result.artifacts
    assert "plan_markdown" not in result.artifacts
    assert result.automation_directives == ()
    persisted = operations.load_workflow(workflow_id)
    assert persisted.pending_action == "research_t24"


def test_waiting_approval_fails_closed_when_t24_research_is_malformed(tmp_path):
    service, _, operations, workflow_id, t24_research = (
        _waiting_approval_workflow(tmp_path)
    )
    t24_research.write_text("{malformed", encoding="utf-8")

    preview = service.status(workflow_id, candidate_key="m001")
    assert preview.stage is WorkflowStage.AWAITING_T24_RESEARCH
    assert preview.required_action == "investigate"
    assert preview.preflight is None
    assert "plan_json" not in preview.artifacts
    assert preview.blockers

    result = service.resume(
        workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m001",
    )

    assert result.status is WorkflowStatus.FAILED
    assert result.stage is WorkflowStage.AWAITING_T24_RESEARCH
    assert result.required_action == "investigate"
    assert result.preflight is None
    assert "plan_json" not in result.artifacts
    assert "plan_markdown" not in result.artifacts
    assert result.automation_directives == ()
    assert result.blockers
    assert "malformed" in result.blockers[0]
    diagnostic = operations.storage.conn.execute(
        "SELECT evidence_json FROM diagnostics "
        "WHERE code = 'workflow_t24_lineage_invalid' AND scope_id = ?",
        (workflow_id,),
    ).fetchone()
    assert diagnostic is not None
    assert "m001.json" in diagnostic["evidence_json"]


def test_t24_lineage_error_does_not_persist_untrusted_exception_text(
    tmp_path, monkeypatch
):
    service, _, operations, workflow_id, _ = _waiting_approval_workflow(tmp_path)
    sentinel = "SENTINEL-PRIVATE-CREDENTIAL"

    def fail_manifest_load(_path):
        raise ValueError(sentinel)

    monkeypatch.setattr("trader.operations._load_manifest", fail_manifest_load)

    result = service.resume(
        workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m001",
    )

    persisted = operations.load_workflow(workflow_id)
    diagnostic = operations.storage.conn.execute(
        "SELECT evidence_json FROM diagnostics "
        "WHERE code = 'workflow_t24_lineage_invalid' AND scope_id = ?",
        (workflow_id,),
    ).fetchone()
    rendered = " ".join(result.blockers)
    assert sentinel not in rendered
    assert persisted.last_error is not None
    assert sentinel not in persisted.last_error
    assert diagnostic is not None
    assert sentinel not in diagnostic["evidence_json"]
    assert "ValueError" in diagnostic["evidence_json"]


def test_repeated_malformed_t24_lineage_blocks_on_third_failure(tmp_path):
    service, _, operations, workflow_id, t24_research = (
        _waiting_approval_workflow(tmp_path)
    )
    t24_research.write_text("{malformed", encoding="utf-8")

    first = service.resume(
        workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m001",
    )
    second = service.resume(
        workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m001",
    )
    third = service.resume(
        workflow_id,
        now=NOW + timedelta(hours=4),
        candidate_key="m001",
    )

    assert first.status is WorkflowStatus.FAILED
    assert second.status is WorkflowStatus.FAILED
    assert third.status is WorkflowStatus.BLOCKED
    assert third.required_action == "investigate"
    persisted = operations.load_workflow(workflow_id)
    assert persisted.consecutive_failures == 3
    assert operations.storage.scalar(
        "SELECT occurrence_count FROM diagnostics "
        "WHERE code = 'workflow_t24_lineage_invalid' AND scope_id = ?",
        (workflow_id,),
    ) == 3
    assert operations.storage.scalar(
        "SELECT COUNT(*) FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' AND scope_id = ?",
        (workflow_id,),
    ) == 1


def test_third_consecutive_same_stage_failure_blocks_and_diagnoses(harness):
    service, actions, operations = harness
    actions.fail_sync = True

    first = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    second = service.resume(first.workflow_id, now=NOW)
    third = service.resume(first.workflow_id, now=NOW)

    assert first.required_action == "investigate"
    assert second.required_action == "investigate"
    assert third.status is WorkflowStatus.BLOCKED
    assert third.required_action == "investigate"
    assert actions.sync_calls == 3
    assert operations.storage.scalar(
        "SELECT COUNT(*) FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' "
        "AND scope_id = ? AND status = 'open'",
        (first.workflow_id,),
    ) == 1


def test_blocked_workflow_recovers_for_distinct_future_t2_candidate(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=24)),
            ("m002", "market-2", NOW + timedelta(hours=26)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    with storage.transaction() as conn:
        conn.execute(
            """
            UPDATE workflow_runs
            SET status = 'blocked', stage = 'awaiting_t2_research',
                pending_action = 'investigate', consecutive_failures = 3,
                last_error = 'PublicDataUnavailable', updated_at = ?
            WHERE id = ?
            """,
            (NOW.isoformat().replace("+00:00", "Z"), created.workflow_id),
        )
    operations.upsert_diagnostic(
        code="workflow_stage_repeated_failure",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="workflow",
        scope_id=created.workflow_id,
        approval_required=False,
        evidence={"candidate_key": "m001", "consecutive_failures": 3},
        recommendation="Investigate before resuming.",
        now=NOW,
    )

    result = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=1),
        candidate_key="m002",
    )

    recovered = operations.load_workflow(created.workflow_id)
    diagnostic = operations.conn.execute(
        "SELECT status FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure'"
    ).fetchone()
    assert result.required_action == "wait_t2"
    assert recovered.status is WorkflowStatus.ACTIVE
    assert recovered.consecutive_failures == 0
    assert recovered.last_error is None
    assert diagnostic["status"] == "resolved"
    storage.close()


def test_background_resume_rejects_unmarked_actions_before_any_action(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = UnmarkedMutatingActions(tmp_path / "runs")
    service = DailyOperationsService(operations, actions)
    operations.create_workflow("wf-unmarked", WorkflowSource.AUTOMATION, NOW)

    with pytest.raises(PermissionError, match="hardened background"):
        service.resume("wf-unmarked", now=NOW, background=True)

    assert actions.remote_mutation_calls == 0
    assert actions.sync_calls == 0
    assert storage.scalar("SELECT COUNT(*) FROM automation_runs") == 0
    storage.close()


def test_background_occurrence_is_stable_within_slot_and_distinct_next_slot(
    tmp_path,
):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(tmp_path / "runs")
    service = DailyOperationsService(operations, actions)
    # 12h cadence (issue #75): first_at 12:01Z is Beijing 20:01 → the
    # 20:00 occurrence (12:00Z); retry_at 23:59:59Z is Beijing next-day
    # 07:59:59 — still the same 12h slot; next_slot_at crosses Beijing
    # 08:00 (00:00Z) into the next occurrence.
    first_at = datetime(2026, 7, 20, 12, 1, tzinfo=UTC)
    retry_at = datetime(2026, 7, 20, 23, 59, 59, tzinfo=UTC)
    next_slot_at = datetime(2026, 7, 21, 0, 0, tzinfo=UTC)

    first = service.create(
        source=WorkflowSource.AUTOMATION,
        now=first_at,
        background=True,
    )
    service.resume(first.workflow_id, now=retry_at, background=True)

    # Issue #55: the base occurrence also persists the workflow's future
    # T-2 directive as a durable scheduled row, so base-occurrence
    # stability is asserted over kind = 'base' rows only.
    assert (
        storage.scalar(
            "SELECT COUNT(*) FROM automation_runs WHERE kind = 'base'"
        )
        == 1
    )
    service.resume(first.workflow_id, now=next_slot_at, background=True)
    rows = storage.conn.execute(
        "SELECT scheduled_for FROM automation_runs "
        "WHERE kind = 'base' ORDER BY scheduled_for"
    ).fetchall()
    assert [row["scheduled_for"] for row in rows] == [
        "2026-07-20T12:00:00Z",
        "2026-07-21T00:00:00Z",
    ]
    assert (
        storage.scalar(
            "SELECT COUNT(*) FROM automation_runs WHERE kind = 'base'"
        )
        == 2
    )
    storage.close()


def test_candidate_scoped_background_run_records_exact_t2_occurrence(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(tmp_path / "runs")
    service = DailyOperationsService(operations, actions)
    first = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(first.workflow_id, now=NOW)

    candidate_key = service.candidate_key_for_market(first.workflow_id, "market-1")
    result = service.resume(
        first.workflow_id,
        now=NOW + timedelta(hours=22),
        candidate_key=candidate_key,
        background=True,
    )

    occurrence = storage.conn.execute(
        "SELECT kind, scope_key, scheduled_for, status, finding_json "
        "FROM automation_runs WHERE kind = 't2'"
    ).fetchone()
    assert result.candidate_key == "m001"
    assert result.required_action == "research_t2"
    assert occurrence["kind"] == "t2"
    assert occurrence["scope_key"] == "market-1"
    assert occurrence["scheduled_for"] == "2026-07-21T10:00:00Z"
    assert occurrence["status"] == "running"
    assert json.loads(occurrence["finding_json"])["required_action"] == "research_t2"
    storage.close()


def test_early_candidate_background_run_keeps_t2_occurrence_scheduled(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(tmp_path / "runs")
    service = DailyOperationsService(operations, actions)
    first = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(first.workflow_id, now=NOW)
    candidate_key = service.candidate_key_for_market(first.workflow_id, "market-1")

    result = service.resume(
        first.workflow_id,
        now=NOW + timedelta(hours=1),
        candidate_key=candidate_key,
        background=True,
    )

    occurrence = storage.conn.execute(
        "SELECT status, started_at, completed_at, finding_json "
        "FROM automation_runs WHERE kind = 't2'"
    ).fetchone()
    assert result.required_action == "wait_t2"
    assert occurrence["status"] == "scheduled"
    assert occurrence["started_at"] is None
    assert occurrence["completed_at"] is None
    assert json.loads(occurrence["finding_json"])["required_action"] == "wait_t2"
    storage.close()


def test_background_failure_exposes_blocked_and_preserves_retry_state(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(tmp_path / "runs")
    actions.fail_sync = True
    service = DailyOperationsService(operations, actions)

    result = service.create(
        source=WorkflowSource.AUTOMATION,
        now=NOW,
        background=True,
    )

    persisted = operations.load_workflow(result.workflow_id)
    occurrence = storage.conn.execute(
        "SELECT status, finding_json FROM automation_runs"
    ).fetchone()
    assert result.status is WorkflowStatus.BLOCKED
    assert result.required_action == "investigate"
    assert persisted.status is WorkflowStatus.FAILED
    assert persisted.consecutive_failures == 1
    assert occurrence["status"] == "failed"
    assert json.loads(occurrence["finding_json"]) == {
        "blockers": ["RuntimeError: operation failed"],
        "persisted_workflow_status": "failed",
        "required_action": "investigate",
        "workflow_stage": "syncing",
        "workflow_status": "blocked",
    }
    storage.close()


# ── Issue #47: candidate-scoped approval must not wait for later matches ──


def _staggered_service(tmp_path, *, recommend_first=True):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=8)),
        ),
    )
    actions.recommend_t2 = recommend_first
    service = DailyOperationsService(operations, actions)
    return storage, operations, actions, service


def test_issue47_status_returns_approve_trade_for_early_ready_candidate(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    first = service.resume(created.workflow_id, now=early, candidate_key="m001")
    assert first.required_action == "research_t2"
    _write_research(actions, "m001", phase="T2")
    first_done = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert first_done.required_action == "approve_trade"

    # m002 has not reached T-2, so the batch stage stays AWAITING_T2_WINDOW,
    # but the candidate-scoped status() must still report approve_trade.
    run = operations.load_workflow(created.workflow_id)
    assert run.stage is WorkflowStage.AWAITING_T2_WINDOW
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "approve_trade"
    assert scoped.candidate_key == "m001"
    assert scoped.approval_context is not None
    assert scoped.approval_context["candidate_key"] == "m001"
    assert scoped.approval_context["strategy_id"] == "strategy-m001"
    assert scoped.preflight is not None
    assert scoped.preflight["ready"] is True
    # Batch workflow is not completed or waiting approval: one candidate
    # being actionable must not complete the daily batch.
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.stage is WorkflowStage.AWAITING_T2_WINDOW
    assert persisted.status is WorkflowStatus.ACTIVE
    storage.close()


def test_issue47_later_candidate_status_still_waits_while_pending(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    service.resume(created.workflow_id, now=early, candidate_key="m001")

    # m002 kickoff is NOW+8h; at NOW+2h its own status must stay wait_t2.
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m002"
    )
    assert scoped.required_action == "wait_t2"
    storage.close()


def test_issue47_later_candidate_proceeds_independently_and_batch_completes(
    tmp_path,
):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    service.resume(created.workflow_id, now=early, candidate_key="m001")

    late = NOW + timedelta(hours=6)
    second = service.resume(created.workflow_id, now=late, candidate_key="m002")
    assert second.required_action == "research_t2"
    _write_research(actions, "m002", phase="T2")
    second_done = service.resume(
        created.workflow_id, now=late, candidate_key="m002"
    )

    # With every candidate terminal the batch reaches the workflow-wide
    # approval stage exactly as before.
    assert second_done.required_action == "approve_trade"
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    assert persisted.status is WorkflowStatus.ACTIVE
    assert persisted.pending_action == "approve_trade"
    storage.close()


def test_issue47_no_trade_candidate_does_not_block_ready_candidate(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)

    # m001 finalizes as NO_TRADE; m002 finalizes with a recommendation.
    early = NOW + timedelta(hours=2)
    first = service.resume(created.workflow_id, now=early, candidate_key="m001")
    assert first.required_action == "research_t2"
    actions.recommend_t2 = False
    _write_research(actions, "m001", phase="T2")
    first_done = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    # #132 R2: the no_trade candidate's own view is terminal (none).
    assert first_done.required_action == "none"
    assert first_done.candidate_terminal_no_trade is True

    late = NOW + timedelta(hours=6)
    actions.recommend_t2 = True
    service.resume(created.workflow_id, now=late, candidate_key="m002")
    _write_research(actions, "m002", phase="T2")
    service.resume(created.workflow_id, now=late, candidate_key="m002")

    # The NO_TRADE candidate reports none under candidate scoping…
    scoped_first = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped_first.required_action == "none"
    # …and the ready candidate is immediately approvable.
    scoped_second = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m002"
    )
    assert scoped_second.required_action == "approve_trade"
    assert scoped_second.approval_context["strategy_id"] == "strategy-m002"
    storage.close()


def test_issue47_stale_t24_lineage_invalidates_candidate_approval(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    t24_research_m001 = _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    service.resume(created.workflow_id, now=early, candidate_key="m001")

    # Changing T24 research after finalization invalidates the lineage.
    t24_research_m001.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "investigate"
    assert any(
        "T24/T2 lineage changed" in blocker for blocker in scoped.blockers
    )
    storage.close()


def test_issue47_preflight_blockers_prevent_candidate_scoped_approval(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    actions.preflight_ready = False
    actions.preflight_blockers = ("order book too thin",)
    first_done = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert first_done.required_action == "investigate"

    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "investigate"
    assert "order book too thin" in scoped.blockers
    storage.close()


def test_issue47_unfinalized_candidate_keeps_global_wait_t2(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    # m001 enters its window but has not produced T2 research yet.
    pending = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert pending.required_action == "research_t2"

    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    # The scoped derivation is now evidence-exact: prepare_t2 completed
    # but the T2 research files are missing, so the candidate fails
    # closed to research_t2 (matching what a resume would require)
    # instead of the stage-derived wait_t2.
    assert scoped.required_action == "research_t2"
    storage.close()


# ── Issue #47 R2: T2 evidence freshness binding ──


def _issue47_ready_early_candidate(storage, operations, actions, service):
    """Drive m001 (early kickoff) to candidate-scoped READY."""
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    finalized = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert finalized.required_action == "approve_trade"
    return created


def test_issue47_r2_t2_research_change_invalidates_approval(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = _issue47_ready_early_candidate(storage, operations, actions, service)

    # Mutate the scoped T2 research content; T24 lineage is unchanged.
    t2_research = (
        actions.t2_dirs["m001"] / "research" / "m001.json"
    )
    t2_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "investigate"
    assert any(
        "T24/T2 lineage changed" in blocker for blocker in scoped.blockers
    )
    storage.close()


def test_issue47_r2_t2_manifest_change_invalidates_approval(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = _issue47_ready_early_candidate(storage, operations, actions, service)

    # Mutate the scoped T2 manifest (same T24 lineage).
    t2_manifest = actions.t2_dirs["m001"] / "candidates.json"
    payload = json.loads(t2_manifest.read_text(encoding="utf-8"))
    payload["horizon_hours"] = 3
    t2_manifest.write_text(json.dumps(payload), encoding="utf-8")
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "investigate"
    assert any(
        "T24/T2 lineage changed" in blocker for blocker in scoped.blockers
    )
    storage.close()


def test_issue47_r2_newer_finalize_without_new_preflight_is_not_approved(
    tmp_path,
):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = _issue47_ready_early_candidate(storage, operations, actions, service)

    # Finalize again under new T2 research (v2) and let its preflight
    # complete, then delete that newest preflight attempt. The remaining
    # older preflight (bound to finalize v1) must not approve the
    # candidate against finalize v2.
    t2_research = actions.t2_dirs["m001"] / "research" / "m001.json"
    t2_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}),
        encoding="utf-8",
    )
    # A later `now` forces a fresh preflight attempt (the preflight
    # fingerprint includes `now`), so finalize v2 gets its own preflight.
    later = NOW + timedelta(hours=2, minutes=30)
    redone = service.resume(
        created.workflow_id, now=later, candidate_key="m001"
    )
    assert redone.required_action == "approve_trade"

    newest_preflight_id = storage.conn.execute(
        "SELECT id FROM workflow_stage_attempts "
        "WHERE stage = 'preflight_ready' "
        "ORDER BY id DESC LIMIT 1"
    ).fetchone()["id"]
    storage.conn.execute(
        "DELETE FROM workflow_stage_attempts WHERE id = ?",
        (newest_preflight_id,),
    )
    storage.conn.commit()

    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action != "approve_trade"
    assert scoped.required_action == "investigate"
    assert any(
        "preflight predates" in blocker for blocker in scoped.blockers
    )
    storage.close()


def test_issue47_r2_unchanged_evidence_still_approves(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = _issue47_ready_early_candidate(storage, operations, actions, service)

    # No evidence changes: the scoped status must still approve.
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "approve_trade"
    assert scoped.approval_context is not None
    assert scoped.approval_context["strategy_id"] == "strategy-m001"
    storage.close()


# ── Issue #47 R3: plan file freshness binding ──


def _issue47_plan_path(storage, operations, workflow_id):
    """Return the finalized plan_json path for the exact current attempt."""
    from trader.operations import WorkflowStage

    row = storage.conn.execute(
        "SELECT id FROM workflow_stage_attempts "
        "WHERE workflow_id = ? AND stage = ? AND status = 'completed' "
        "ORDER BY id DESC LIMIT 1",
        (workflow_id, WorkflowStage.T2_FINALIZED.value),
    ).fetchone()
    attempt = operations._load_stage_attempt(int(row["id"]))
    return Path(str(attempt.output["plan_json"]))


def test_issue47_r3_plan_change_invalidates_approval(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = _issue47_ready_early_candidate(storage, operations, actions, service)

    plan_path = _issue47_plan_path(storage, operations, created.workflow_id)
    payload = json.loads(plan_path.read_text(encoding="utf-8"))
    payload["phase"] = "tampered"
    plan_path.write_text(json.dumps(payload), encoding="utf-8")

    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "investigate"
    assert any(
        "plan file changed" in blocker for blocker in scoped.blockers
    )
    storage.close()


def test_issue47_r3_plan_missing_invalidates_approval(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = _issue47_ready_early_candidate(storage, operations, actions, service)

    plan_path = _issue47_plan_path(storage, operations, created.workflow_id)
    plan_path.unlink()

    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "investigate"
    assert any(
        "plan file changed" in blocker for blocker in scoped.blockers
    )
    storage.close()


def test_issue47_r3_unchanged_plan_still_approves(tmp_path):
    storage, operations, actions, service = _staggered_service(tmp_path)
    created = _issue47_ready_early_candidate(storage, operations, actions, service)

    # Plan file untouched: the positive path must still approve.
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "approve_trade"
    assert scoped.approval_context is not None
    assert scoped.approval_context["strategy_id"] == "strategy-m001"
    storage.close()


# ── Issue #49: bounded auto-recovery, no infinite retry loops ──


class PublicDataUnavailable(Exception):
    """Transient public-data failure matching the retry-later class."""


class _FakeIntegrityError(Exception):
    """Deterministic integrity failure that must escalate, not loop."""


def _issue49_set_failures(storage, workflow_id, *, failures, last_error):
    timestamp = NOW.isoformat().replace("+00:00", "Z")
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status = 'failed', "
            "consecutive_failures = ?, last_error = ?, updated_at = ? "
            "WHERE id = ?",
            (failures, last_error, timestamp, workflow_id),
        )


def test_issue49_retry_later_failure_is_bounded_within_one_resume(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = PublicDataUnavailable
    actions.sync_error = "public api down"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    assert actions.sync_calls == 1

    # Pre-seed one more historical failure, then one resume must be
    # bounded: fail #3 -> single budgeted recovery -> fail #4 -> BLOCKED.
    _issue49_set_failures(
        storage, created.workflow_id, failures=2, last_error="stub"
    )
    result = service.resume(created.workflow_id, now=NOW)

    assert result.required_action == "investigate"
    assert actions.sync_calls == 3  # create(1) + fail#3 + fail#4
    run = operations.load_workflow(created.workflow_id)
    # Issue #49 R2: exhausted retry-later persists FAILED (retryable by a
    # later occurrence), not a permanently-locked BLOCKED state.
    assert run.status is WorkflowStatus.FAILED
    assert run.consecutive_failures >= 3
    diagnostic = operations.conn.execute(
        "SELECT evidence_json, severity FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' AND status = 'open'"
    ).fetchone()
    evidence = json.loads(str(diagnostic["evidence_json"]))
    assert evidence["stage"] == "syncing"
    assert evidence["retry_later"] is True
    assert evidence["exhausted"] is True
    assert evidence["recoveries_used"] == 1
    assert "PublicDataUnavailable" in str(evidence["last_error"])
    assert str(diagnostic["severity"]) == "warning"
    storage.close()


def test_issue49_no_reset_loop_across_scheduler_occurrences(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = PublicDataUnavailable
    actions.sync_error = "public api down"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)

    # Simulate repeated cron occurrences against a permanently failing
    # retry-later stage: every call must return, and the workflow must
    # stay in the retryable-later FAILED state (never permanently
    # BLOCKED), with a bounded number of action calls per occurrence.
    for _ in range(6):
        result = service.resume(created.workflow_id, now=NOW)
        assert result.required_action == "investigate"

    run = operations.load_workflow(created.workflow_id)
    # Failed-occurrence trace: create=fail#1; occ1=fail#2 (<3, returns);
    # occ2=fail#3 + budgeted recovery retry fail#4 (exhausted → FAILED);
    # occ3..occ6 each retry once + one budgeted recovery retry (2 calls).
    # Every occurrence returns after finite calls; no in-process spin.
    assert run.status is WorkflowStatus.FAILED
    assert actions.sync_calls == 12
    storage.close()


def test_issue49_later_occurrence_retries_when_repaired(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = PublicDataUnavailable
    actions.sync_error = "public api down"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    first = operations.load_workflow(created.workflow_id)
    assert first.status is WorkflowStatus.FAILED
    assert first.consecutive_failures == 1

    # The transient fault is repaired before the next scheduled
    # occurrence: policy allows a retry, and it succeeds.
    actions.fail_sync = False
    result = service.resume(created.workflow_id, now=NOW)
    assert result.required_action == "research_t24"
    recovered = operations.load_workflow(created.workflow_id)
    assert recovered.status is WorkflowStatus.ACTIVE
    assert recovered.stage is WorkflowStage.AWAITING_T24_RESEARCH
    storage.close()


def test_issue49_integrity_failure_escalates_without_recovery(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = _FakeIntegrityError
    actions.sync_error = "checksum mismatch"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    assert actions.sync_calls == 1
    _issue49_set_failures(
        storage, created.workflow_id, failures=2, last_error="stub"
    )
    result = service.resume(created.workflow_id, now=NOW)

    assert result.required_action == "investigate"
    # No budgeted recovery happened: the deterministic failure escalated
    # straight to BLOCKED after its third occurrence.
    assert actions.sync_calls == 2
    run = operations.load_workflow(created.workflow_id)
    assert run.status is WorkflowStatus.BLOCKED
    diagnostic = operations.conn.execute(
        "SELECT evidence_json FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' AND status = 'open'"
    ).fetchone()
    evidence = json.loads(str(diagnostic["evidence_json"]))
    assert evidence["retry_later"] is False
    assert evidence["recoveries_used"] == 0
    storage.close()


@pytest.mark.parametrize(
    "error_type",
    [
        type("FileExistsError", (Exception,), {}),
        ValueError,
    ],
)
def test_issue49_removed_retryable_prefixes_escalate(tmp_path, error_type):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = error_type
    actions.sync_error = "deterministic"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue49_set_failures(
        storage, created.workflow_id, failures=2, last_error="stub"
    )
    result = service.resume(created.workflow_id, now=NOW)

    assert result.required_action == "investigate"
    assert actions.sync_calls == 2  # no recovery retry for removed classes
    run = operations.load_workflow(created.workflow_id)
    assert run.status is WorkflowStatus.BLOCKED
    storage.close()


def test_issue49_classifier_is_conservative():
    from trader.operations import _RETRY_LATER_ERROR_PREFIXES as prefixes

    text = " ".join(prefixes)
    # Broad string matches and deterministic file/integrity failures must
    # not appear in the retry-later classification.
    for removed in (
        "FileExistsError",
        "IntegrityError",
        "ValueError: operation failed",
    ):
        assert removed not in text
    # Clearly transient infrastructure classes remain retry-later.
    for kept in ("PublicDataUnavailable", "TimeoutException", "ConnectionError"):
        assert kept in prefixes


def _issue49_drive_to_exhausted(service, storage, created):
    """Drive a retry-later stage past the threshold and the exhausted
    per-invocation budget: create=fail#1, seeded #2, resume → fail#3 →
    budgeted recovery → fail#4 → exhausted → persisted FAILED."""
    _issue49_set_failures(
        storage, created.workflow_id, failures=2, last_error="stub"
    )
    service.resume(created.workflow_id, now=NOW)


def test_issue49_exhausted_retry_later_recovers_on_next_occurrence(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = PublicDataUnavailable
    actions.sync_error = "public api down"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue49_drive_to_exhausted(service, storage, created)
    exhausted = operations.load_workflow(created.workflow_id)
    assert exhausted.status is WorkflowStatus.FAILED
    assert exhausted.consecutive_failures == 4
    assert actions.sync_calls == 3

    # Issue #49 R3: BEFORE repair, the exhausted retry-later failure must
    # have left an open WARNING diagnostic on the control plane.
    diagnostic = operations.conn.execute(
        "SELECT status, evidence_json FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' "
        "AND scope_type = 'workflow' AND scope_id = ?",
        (created.workflow_id,),
    ).fetchone()
    assert str(diagnostic["status"]) == "open"
    evidence = json.loads(str(diagnostic["evidence_json"]))
    assert evidence["retry_later"] is True

    # The transient fault is repaired before the next scheduled
    # occurrence: the persisted FAILED (retryable-later) state must allow
    # one bounded retry that now succeeds and advances the workflow.
    actions.fail_sync = False
    result = service.resume(created.workflow_id, now=NOW)
    assert result.required_action == "research_t24"
    assert actions.sync_calls == 4  # exactly one bounded retry
    recovered = operations.load_workflow(created.workflow_id)
    assert recovered.status is WorkflowStatus.ACTIVE
    assert recovered.stage is WorkflowStage.AWAITING_T24_RESEARCH
    # A successful stage completion clears the failure counter.
    assert recovered.consecutive_failures == 0
    assert recovered.last_error is None
    # Issue #49 R3: the later successful occurrence must also resolve the
    # previously-open retry-later repeated-failure diagnostic, with
    # evidence attributing the resolution to the recovery.
    diagnostic = operations.conn.execute(
        "SELECT status FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' "
        "AND scope_type = 'workflow' AND scope_id = ?",
        (created.workflow_id,),
    ).fetchone()
    assert str(diagnostic["status"]) == "resolved"
    resolution = operations.conn.execute(
        "SELECT evidence_json FROM diagnostic_events "
        "WHERE diagnostic_id IN (SELECT id FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure') "
        "AND event_type = 'resolved' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert json.loads(str(resolution["evidence_json"])) == {
        "auto_recovered": True,
        "reason": "later scheduled occurrence recovered the stage",
        "stage": "syncing",
        "last_error": evidence["last_error"],
    }
    storage.close()


def test_issue49_exhausted_retry_later_recovers_with_candidate_key(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=24)),
        ),
    )
    actions.fail_sync = True
    actions.sync_exception_type = PublicDataUnavailable
    actions.sync_error = "public api down"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue49_drive_to_exhausted(service, storage, created)
    assert (
        operations.load_workflow(created.workflow_id).status
        is WorkflowStatus.FAILED
    )
    diagnostic = operations.conn.execute(
        "SELECT status FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' "
        "AND scope_type = 'workflow' AND scope_id = ?",
        (created.workflow_id,),
    ).fetchone()
    assert str(diagnostic["status"]) == "open"

    # Repaired fault + candidate-scoped occurrence: the same-stage retry
    # must also work when the scheduler passes candidate_key (the base
    # sync stage is candidate-agnostic; no distinct-candidate release is
    # involved, so the retry-later path itself unblocks it).
    actions.fail_sync = False
    result = service.resume(
        created.workflow_id, now=NOW, candidate_key="m001"
    )
    assert result.required_action == "research_t24"
    assert actions.sync_calls == 4
    recovered = operations.load_workflow(created.workflow_id)
    assert recovered.status is WorkflowStatus.ACTIVE
    # Issue #49 R3: candidate-scoped recovery resolves the diagnostic too.
    diagnostic = operations.conn.execute(
        "SELECT status FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' "
        "AND scope_type = 'workflow' AND scope_id = ?",
        (created.workflow_id,),
    ).fetchone()
    assert str(diagnostic["status"]) == "resolved"
    storage.close()


def test_issue49_deterministic_blocked_never_retries_on_later_occurrence(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = _FakeIntegrityError
    actions.sync_error = "checksum mismatch"
    service = DailyOperationsService(operations, actions)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue49_set_failures(
        storage, created.workflow_id, failures=2, last_error="stub"
    )
    service.resume(created.workflow_id, now=NOW)
    blocked = operations.load_workflow(created.workflow_id)
    assert blocked.status is WorkflowStatus.BLOCKED
    assert actions.sync_calls == 2

    # Even after the fault would be "repaired", a deterministic BLOCKED
    # workflow must not auto-retry on later occurrences: no stage action
    # runs and the state stays BLOCKED (human investigation required).
    actions.fail_sync = False
    for _ in range(3):
        result = service.resume(created.workflow_id, now=NOW)
        assert result.required_action == "investigate"

    run = operations.load_workflow(created.workflow_id)
    assert run.status is WorkflowStatus.BLOCKED
    assert actions.sync_calls == 2  # no retries ever happened
    # Issue #49 R3: the deterministic BLOCKED repeated-failure diagnostic
    # must remain open (no auto-resolution from a later occurrence).
    diagnostic = operations.conn.execute(
        "SELECT status, evidence_json FROM diagnostics "
        "WHERE code = 'workflow_stage_repeated_failure' "
        "AND scope_type = 'workflow' AND scope_id = ?",
        (created.workflow_id,),
    ).fetchone()
    assert str(diagnostic["status"]) == "open"
    evidence = json.loads(str(diagnostic["evidence_json"]))
    assert evidence["retry_later"] is False
    storage.close()


# ── Issue #53: candidate-scoped T24 lineage, expired-candidate
#    terminality, no born-expired strategies ──


def _issue53_service(tmp_path, candidates):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs", candidates=candidates)
    service = DailyOperationsService(operations, actions)
    return storage, operations, actions, service


def test_issue53_partial_t24_research_lets_ready_candidate_enter_t2(tmp_path):
    """Requirement 1: A has T24 research, B missing research → A can still
    enter T2 at its scheduled time (the batch gate no longer blocks A)."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    assert created.required_action == "research_t24"

    # Only m001's T24 research exists; m002 is still missing.
    _write_research(actions, "m001")
    batch = service.resume(created.workflow_id, now=NOW)

    # The batch finalizes the researched subset and advances past the
    # T24 research gate instead of staying stuck in awaiting_t24_research.
    assert batch.required_action == "research_t24"  # m002 still pending
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.stage is WorkflowStage.AWAITING_T2_WINDOW
    assert actions.finalize_t24_calls == 1

    # m001 enters its own T-2 track at kickoff − 2h despite m002 missing.
    early = NOW + timedelta(hours=2)
    first = service.resume(created.workflow_id, now=early, candidate_key="m001")
    assert first.required_action == "research_t2"

    # m002 (kickoff NOW+30h) still waits for its own window.
    second = service.resume(created.workflow_id, now=early, candidate_key="m002")
    assert second.required_action == "wait_t2"
    storage.close()


def test_issue53_sibling_research_arrival_keeps_completed_t2_valid(tmp_path):
    """Requirement 2: B research arriving later does not invalidate A's
    completed T2/preflight (candidate-scoped lineage)."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    done = service.resume(created.workflow_id, now=early, candidate_key="m001")
    assert done.required_action == "approve_trade"
    fingerprint_before = done.approval_context["t24_fingerprint"]

    # m002's research arrives AFTER m001 completed T2 + preflight.
    _write_research(actions, "m002")

    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "approve_trade"
    assert scoped.preflight is not None and scoped.preflight["ready"] is True
    assert scoped.approval_context["t24_fingerprint"] == fingerprint_before
    repeated = DailyOperationsService(operations, actions).resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert repeated.required_action == "approve_trade"
    # No evidence was invalidated: nothing re-ran for m001.
    assert actions.prepare_t2_calls == {"m001": 1}
    assert actions.finalize_t2_calls == {"m001": 1}
    assert actions.preflight_calls == {"m001": 1}
    storage.close()


def test_issue53_own_t24_research_change_fails_closed_candidate(tmp_path):
    """Requirement 3: A's own T24 research change invalidates A's
    downstream lineage (fail closed) without touching sibling B."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=8)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    m001_research = _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    done = service.resume(created.workflow_id, now=early, candidate_key="m001")
    assert done.required_action == "approve_trade"

    # A's own T24 research changes → A's lineage is stale and must fail
    # closed; the stale preflight must not be reused for approval.
    m001_research.write_text(
        json.dumps({"candidate_key": "m001", "revision": 2}), encoding="utf-8"
    )
    scoped = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "investigate"
    assert any(
        "T24/T2 lineage changed" in blocker for blocker in scoped.blockers
    )
    assert scoped.preflight is None

    # The sibling is unaffected by m001's change.
    sibling = DailyOperationsService(operations, actions).status(
        created.workflow_id, candidate_key="m002"
    )
    assert sibling.required_action == "wait_t2"

    # Resuming m001 must rebuild its chain from scratch under the new
    # lineage: new scoped T2 preparation, new research required.
    reopened = DailyOperationsService(operations, actions).resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    assert reopened.required_action == "research_t2"
    assert actions.prepare_t2_calls["m001"] == 2
    assert actions.finalize_t2_calls["m001"] == 1  # old finalize not reused
    storage.close()


def test_issue53_t2_directives_available_before_full_batch_finalize(tmp_path):
    """Requirement 4: T2 directives are produced from the prepared
    manifest and do not require a full-batch T24 finalize first."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    assert actions.finalize_t24_calls == 0

    status = service.status(created.workflow_id)
    assert [(row.market_id, row.scheduled_for) for row in
            status.automation_directives] == [
        ("market-1", NOW + timedelta(hours=2)),
        ("market-2", NOW + timedelta(hours=28)),
    ]
    pending = service.pending_t2_directives(NOW)
    assert [row.market_id for row in pending] == ["market-1"]
    assert actions.finalize_t24_calls == 0

    # Even with only partial research the directives stay available and
    # the ready candidate's T-2 one-shot is scheduled.
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    pending = DailyOperationsService(operations, actions).pending_t2_directives(
        NOW
    )
    assert [row.market_id for row in pending] == ["market-1"]
    storage.close()


def test_issue53_expired_candidate_is_terminal_and_batch_completes(tmp_path):
    """Requirement 5: a candidate past its usable trading window becomes
    terminal (expired_no_trade) so the batch cannot wait forever."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=5)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    actions.recommend_t2 = False
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    first_done = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    # #132 R2: the no_trade candidate's own view is terminal (none).
    assert first_done.required_action == "none"
    assert first_done.candidate_terminal_no_trade is True

    # m002 never got research; past its window (kickoff − 60s) it must be
    # terminally expired_no_trade and complete the batch via report.
    late = NOW + timedelta(hours=5)
    expired = service.resume(
        created.workflow_id, now=late, candidate_key="m002"
    )
    assert expired.status is WorkflowStatus.COMPLETED
    assert expired.required_action == "none"
    assert actions.report_calls == 1
    assert "m002" not in actions.prepare_t2_calls
    assert "m002" not in actions.finalize_t2_calls
    audit = storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'candidate_expired_no_trade'"
    ).fetchone()
    assert audit is not None
    payload = json.loads(str(audit["payload_json"]))
    assert payload["candidate_key"] == "m002"
    assert payload["workflow_id"] == created.workflow_id
    storage.close()


def test_issue53_expired_candidate_stops_research_and_finalize_churn(tmp_path):
    """Requirement 6: expired candidates stop research/finalize churn —
    late-arriving research must not trigger re-finalization or re-research
    loops, and window aging must not re-finalize covered candidates."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=5)),
            ("m003", "market-3", NOW + timedelta(hours=30)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m003")
    service.resume(created.workflow_id, now=NOW)
    assert actions.finalize_t24_calls == 1

    # m002's research lands AFTER its window closed (the incident's
    # 08:03 case); m001 also aged out of its window by now.
    late = NOW + timedelta(hours=5, minutes=30)
    _write_research(actions, "m002")
    for _ in range(3):
        result = service.resume(created.workflow_id, now=late)
        assert result.required_action == "wait_t2"

    # No churn: the late research triggered no re-finalize (m001/m002 are
    # window-closed and excluded; m003's digest was already covered).
    assert actions.finalize_t24_calls == 1
    assert actions.prepare_t2_calls == {}
    assert actions.finalize_t2_calls == {}
    attempts = operations.storage.scalar(
        "SELECT COUNT(*) FROM workflow_stage_attempts "
        "WHERE workflow_id = ? AND stage = 't24_finalized'",
        (created.workflow_id,),
    )
    assert attempts == 1

    # A scoped resume of the expired candidate records its terminal
    # outcome and runs nothing for it. Issue #53 R2: the base occurrence
    # already reconciled both window-closed candidates (m001 and m002
    # expired_no_trade, idempotently), so the scoped resume adds no new
    # audit event and runs nothing for m002.
    service.resume(created.workflow_id, now=late, candidate_key="m002")
    assert "m002" not in actions.prepare_t2_calls
    assert "m002" not in actions.finalize_t2_calls
    audit = storage.conn.execute(
        "SELECT COUNT(*) FROM audit_events "
        "WHERE kind = 'candidate_expired_no_trade'"
    ).fetchone()
    assert audit[0] == 2
    storage.close()


def test_issue53_batch_report_waits_for_all_candidates_terminal(tmp_path):
    """Requirement 8: batch report/completion remains workflow-wide —
    only after ALL candidates are terminal."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    actions.recommend_t2 = False
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    first_done = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )

    # m001 is terminal (no recommendation) but m002's window has not
    # opened yet: the batch must keep waiting, no report, not completed.
    # #132 R2: the no_trade candidate's own view is terminal (none).
    assert first_done.required_action == "none"
    assert first_done.candidate_terminal_no_trade is True
    assert actions.report_calls == 0
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.ACTIVE

    # Only after m002 also becomes terminal does the batch report and
    # complete.
    _write_research(actions, "m002")
    later = NOW + timedelta(hours=28)
    service.resume(created.workflow_id, now=later, candidate_key="m002")
    _write_research(actions, "m002", phase="T2")
    final = service.resume(created.workflow_id, now=later, candidate_key="m002")
    assert final.status is WorkflowStatus.COMPLETED
    assert actions.report_calls == 1
    storage.close()


def test_issue53_incident_t2_fires_after_t24_expiry_with_missing_siblings(
    tmp_path,
):
    """End-to-end reproduction of the #53 incident: the T-2 one-shot fires
    10 minutes past the T24 valid_until while most siblings' research is
    still missing. The early candidate must still trade through its own
    candidate-scoped track instead of NO_TRADE(strategy expired)."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=26)),
            ("m003", "market-3", NOW + timedelta(hours=30)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)

    # Evening: only the early candidate's research completed (12/23 in
    # the incident); the workflow must not stick in awaiting_t24_research.
    _write_research(actions, "m001")
    evening = service.resume(created.workflow_id, now=NOW)
    assert evening.required_action == "research_t24"
    assert operations.load_workflow(
        created.workflow_id
    ).stage is WorkflowStage.AWAITING_T2_WINDOW

    # 00:10 Beijing: T-2 fires 10 min past the T24 valid_until
    # (kickoff − 2h). The candidate enters its own T-2 track.
    t2_fire = NOW + timedelta(hours=2, minutes=10)
    fired = service.resume(
        created.workflow_id, now=t2_fire, candidate_key="m001"
    )
    assert fired.required_action == "research_t2"
    _write_research(actions, "m001", phase="T2")
    done = service.resume(
        created.workflow_id, now=t2_fire, candidate_key="m001"
    )

    # T2 strategy valid_until is kickoff − 60s (still future), so the
    # recommendation survives preflight and stays approvable.
    assert done.required_action == "approve_trade"
    assert done.preflight is not None and done.preflight["ready"] is True
    assert done.approval_context["strategy_id"] == "strategy-m001"
    # The batch itself is still waiting on the siblings (workflow-wide
    # completion only after all candidates terminal — requirement 8).
    assert operations.load_workflow(
        created.workflow_id
    ).stage is WorkflowStage.AWAITING_T2_WINDOW
    storage.close()


def test_issue53_base_resume_completes_batch_after_candidate_expires_unresearched(
    tmp_path,
):
    """Review R2 blocker 1, no-ready variant. B's T-2 one-shot fires while
    its T24 research is missing (→ research_t24); after the window closes,
    ONLY the base occurrence reconciles B to idempotent expired_no_trade
    and reports/completes the batch — no second candidate-scoped resume.
    """
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=5)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    actions.recommend_t2 = False
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    first_done = service.resume(
        created.workflow_id, now=early, candidate_key="m001"
    )
    # #132 R2: the no_trade candidate's own view is terminal (none).
    assert first_done.required_action == "none"
    assert first_done.candidate_terminal_no_trade is True

    # 1. B's one-shot fires at kickoff − 2h while its T24 research is
    #    still missing: it asks for research and runs nothing for B.
    t2_fire = NOW + timedelta(hours=3)
    fired = service.resume(
        created.workflow_id, now=t2_fire, candidate_key="m002"
    )
    assert fired.required_action == "research_t24"
    assert "m002" not in actions.prepare_t2_calls
    assert "m002" not in actions.finalize_t2_calls

    # 2./3./4. Advance past kickoff − 60s; do NOT resume m002 again; only
    #    the base/background occurrence runs.
    late = NOW + timedelta(hours=5, minutes=15)
    result = service.resume(created.workflow_id, now=late)

    # 5. B is terminally expired_no_trade and the batch completes via
    #    report because no recommendation is ready.
    assert result.status is WorkflowStatus.COMPLETED
    assert result.required_action == "none"
    assert actions.report_calls == 1
    assert "m002" not in actions.prepare_t2_calls
    assert "m002" not in actions.finalize_t2_calls
    assert actions.finalize_t24_calls == 1  # no re-finalize churn

    def _expired_events():
        rows = storage.conn.execute(
            "SELECT payload_json FROM audit_events "
            "WHERE kind = 'candidate_expired_no_trade'"
        ).fetchall()
        return [json.loads(str(row["payload_json"])) for row in rows]

    events = _expired_events()
    assert [event["candidate_key"] for event in events] == ["m002"]
    assert events[0]["workflow_id"] == created.workflow_id

    # Idempotency: re-running the base occurrence churns nothing.
    repeated = service.resume(created.workflow_id, now=late)
    assert repeated.status is WorkflowStatus.COMPLETED
    assert repeated.required_action == "none"
    assert actions.report_calls == 1
    assert actions.finalize_t24_calls == 1
    assert _expired_events() == events
    storage.close()


def test_issue53_base_resume_moves_batch_to_approval_after_candidate_expires(
    tmp_path,
):
    """Review R2 blocker 1, ready-sibling variant. With A finalized READY
    and B expiring unresearched, ONLY the base occurrence drives the batch
    into WAITING/AWAITING_TRADE_APPROVAL (approve_trade)."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=5)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    done = service.resume(created.workflow_id, now=early, candidate_key="m001")
    assert done.required_action == "approve_trade"

    # 1. B's one-shot fires with research still missing → research_t24.
    fired = service.resume(
        created.workflow_id,
        now=NOW + timedelta(hours=3),
        candidate_key="m002",
    )
    assert fired.required_action == "research_t24"

    # 2./3./4. Past kickoff − 60s, only the base occurrence runs.
    late = NOW + timedelta(hours=5, minutes=15)
    result = service.resume(created.workflow_id, now=late)

    # 5. The batch moves to trade approval because A is READY.
    assert result.required_action == "approve_trade"
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.WAITING
    assert persisted.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    assert actions.report_calls == 0
    scoped = service.status(created.workflow_id, candidate_key="m001")
    assert scoped.required_action == "approve_trade"
    assert scoped.preflight is not None and scoped.preflight["ready"] is True

    # Idempotency: the repeated base occurrence reports the allowed
    # workflow-wide investigate without churning any state or evidence.
    counters = (
        actions.finalize_t24_calls,
        dict(actions.prepare_t2_calls),
        dict(actions.finalize_t2_calls),
        dict(actions.preflight_calls),
        actions.report_calls,
    )
    again = service.resume(created.workflow_id, now=late)
    assert again.required_action == "investigate"  # allowed batch view
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.WAITING
    assert persisted.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    assert (
        actions.finalize_t24_calls,
        dict(actions.prepare_t2_calls),
        dict(actions.finalize_t2_calls),
        dict(actions.preflight_calls),
        actions.report_calls,
    ) == counters
    storage.close()


def _issue53_approval_state(tmp_path):
    """Review R2 blocker 2 setup: A (m001) finalized T2 with a READY
    preflight, B (m002) finalized T2 with no trade, and the batch is
    WAITING/AWAITING_TRADE_APPROVAL."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=5)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)
    early = NOW + timedelta(hours=2)
    service.resume(created.workflow_id, now=early, candidate_key="m001")
    _write_research(actions, "m001", phase="T2")
    ready = service.resume(created.workflow_id, now=early, candidate_key="m001")
    assert ready.required_action == "approve_trade"
    b_fire = NOW + timedelta(hours=3)
    service.resume(created.workflow_id, now=b_fire, candidate_key="m002")
    _write_research(actions, "m002", phase="T2")
    actions.recommend_t2 = False  # B finalizes with no recommendation
    terminal = service.resume(created.workflow_id, now=b_fire, candidate_key="m002")
    # #132 R2: B's own view is its terminal decision; the shared row
    # keeps the sibling-driven approval gate for A.
    assert terminal.required_action == "none"
    assert terminal.candidate_terminal_no_trade is True
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.WAITING
    assert persisted.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    return storage, operations, actions, service, created.workflow_id


def test_issue53_mutated_sibling_research_keeps_ready_candidate_approvable(
    tmp_path,
):
    """Review R2 blocker 2: at the approval state, mutating only B's T24
    research fails B closed while A's unchanged evidence chain stays
    approve_trade (same lineage/preflight); the workflow-wide view may
    still report investigate."""
    storage, operations, actions, service, workflow_id = (
        _issue53_approval_state(tmp_path)
    )
    before = service.status(workflow_id, candidate_key="m001")
    assert before.required_action == "approve_trade"
    fingerprint = before.approval_context["t24_fingerprint"]
    strategy_id = before.approval_context["strategy_id"]

    # Mutate only B's T24 research (valid JSON, new content).
    (actions.run_dir / "research" / "m002.json").write_text(
        json.dumps({"candidate_key": "m002", "revision": 2}),
        encoding="utf-8",
    )

    # A's own evidence chain is unchanged: still approvable, same
    # lineage/preflight, no re-run of any A evidence.
    scoped = DailyOperationsService(operations, actions).status(
        workflow_id, candidate_key="m001"
    )
    assert scoped.required_action == "approve_trade"
    assert scoped.preflight is not None and scoped.preflight["ready"] is True
    assert scoped.approval_context["t24_fingerprint"] == fingerprint
    assert scoped.approval_context["strategy_id"] == strategy_id

    # B itself fails closed: stale lineage investigate, no preflight.
    sibling = DailyOperationsService(operations, actions).status(
        workflow_id, candidate_key="m002"
    )
    assert sibling.required_action == "investigate"
    assert any(
        "T24/T2 lineage changed" in blocker for blocker in sibling.blockers
    )
    assert sibling.preflight is None

    # Workflow-wide status may still report the batch inconsistency.
    batch = DailyOperationsService(operations, actions).status(workflow_id)
    assert batch.required_action == "investigate"
    assert any(
        "T24 lineage changed" in blocker for blocker in batch.blockers
    )

    # A candidate-scoped resume keeps A approvable without re-running
    # any of A's evidence.
    counters = (
        dict(actions.prepare_t2_calls),
        dict(actions.finalize_t2_calls),
        dict(actions.preflight_calls),
    )
    resumed = DailyOperationsService(operations, actions).resume(
        workflow_id,
        now=NOW + timedelta(hours=3, minutes=30),
        candidate_key="m001",
    )
    assert resumed.required_action == "approve_trade"
    assert (
        dict(actions.prepare_t2_calls),
        dict(actions.finalize_t2_calls),
        dict(actions.preflight_calls),
    ) == counters
    storage.close()


def test_issue53_missing_or_malformed_sibling_research_fails_sibling_not_ready_candidate(
    tmp_path,
):
    """Review R2 blocker 2: deleted or malformed B research likewise
    fails B closed and never invalidates A's ready approval."""
    storage, operations, actions, service, workflow_id = (
        _issue53_approval_state(tmp_path)
    )
    before = service.status(workflow_id, candidate_key="m001")
    assert before.required_action == "approve_trade"
    fingerprint = before.approval_context["t24_fingerprint"]
    m002_research = actions.run_dir / "research" / "m002.json"

    # Deleted B research: A stays approvable; B falls back to research.
    m002_research.unlink()
    deleted = DailyOperationsService(operations, actions)
    scoped = deleted.status(workflow_id, candidate_key="m001")
    assert scoped.required_action == "approve_trade"
    assert scoped.approval_context["t24_fingerprint"] == fingerprint
    sibling = deleted.status(workflow_id, candidate_key="m002")
    assert sibling.required_action == "research_t24"
    assert sibling.preflight is None
    assert deleted.status(workflow_id).required_action == "research_t24"

    # Malformed B research: A stays approvable (the malformed sibling no
    # longer aggregates into a workflow-wide INVALID on A's own path);
    # B itself fails closed with the malformed error.
    m002_research.write_text("{malformed", encoding="utf-8")
    malformed = DailyOperationsService(operations, actions)
    scoped = malformed.status(workflow_id, candidate_key="m001")
    assert scoped.required_action == "approve_trade"
    assert scoped.approval_context["t24_fingerprint"] == fingerprint
    assert scoped.preflight is not None and scoped.preflight["ready"] is True
    sibling = malformed.status(workflow_id, candidate_key="m002")
    assert sibling.required_action == "investigate"
    assert any("malformed" in blocker for blocker in sibling.blockers)
    assert sibling.preflight is None
    # The workflow-wide view keeps its strict fail-closed gate.
    batch = malformed.status(workflow_id)
    assert batch.required_action == "investigate"
    storage.close()


def test_issue53_candidate_key_for_strategy_binds_evidence_and_fails_closed(
    tmp_path,
):
    """Issue #53 R3: candidate_key_for_strategy resolves the approval
    strategy to its candidate from the workflow's own completed stage
    evidence and fails closed on unknown/empty/wrong-workflow/ambiguous
    bindings (the strategy-id string is never parsed)."""
    storage, operations, actions, service, workflow_id = (
        _issue53_approval_state(tmp_path)
    )

    # A's own preflight evidence binds strategy-m001 to candidate m001.
    assert (
        service.candidate_key_for_strategy(workflow_id, "strategy-m001")
        == "m001"
    )

    # Unknown strategy: nothing in this workflow binds it.
    with pytest.raises(LookupError):
        service.candidate_key_for_strategy(workflow_id, "strategy-none")
    # Empty id fails closed before any lookup.
    with pytest.raises(ValueError):
        service.candidate_key_for_strategy(workflow_id, "   ")
    # Wrong workflow: the strategy is not bound inside that workflow.
    operations.create_workflow("wf-other", WorkflowSource.AUTOMATION, NOW)
    with pytest.raises(LookupError):
        service.candidate_key_for_strategy("wf-other", "strategy-m001")

    # Ambiguous binding: a second completed preflight attempt binds the
    # same strategy id to another candidate -> fail closed.
    seeded = operations.begin_stage(
        workflow_id,
        WorkflowStage.PREFLIGHT_READY,
        "sha256:ambiguous-binding",
        NOW,
    )
    operations.complete_stage(
        seeded.id,
        {
            "operation": "preflight",
            "candidate_key": "m002",
            "strategy_id": "strategy-m001",
            "ready": True,
            "blockers": [],
        },
        WorkflowStage.AWAITING_TRADE_APPROVAL,
        NOW,
    )
    with pytest.raises(ValueError):
        service.candidate_key_for_strategy(workflow_id, "strategy-m001")
    storage.close()


# ── Issue #55: durable T-2 scheduler state survives research Agent death ──


def test_issue55_base_scan_persists_future_t2_jobs_despite_agent_timeout(
    tmp_path,
):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=24)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
            ("m003", "market-3", NOW + timedelta(hours=40)),
        ),
    )
    service = DailyOperationsService(operations, actions)

    # The base occurrence completes only the scan; the long research phase
    # has not run at all yet (the Agent would do it next and may time out).
    first = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    assert first.required_action == "research_t24"
    rows = storage.conn.execute(
        """
        SELECT scope_key, scheduled_for, status, claim_count, finding_json
        FROM automation_runs WHERE kind = 't2' ORDER BY scheduled_for
        """
    ).fetchall()
    assert [row["scope_key"] for row in rows] == [
        "market-1",
        "market-2",
        "market-3",
    ]
    for row, candidate in zip(
        rows, ("market-1", "market-2", "market-3"), strict=False
    ):
        assert row["status"] == "scheduled"
        assert int(row["claim_count"]) == 0
        assert json.loads(row["finding_json"])["required_action"] == "wait_t2"

    # A later occurrence fails hard after research was written (the
    # simulated Agent death): the durable scheduled work must still be
    # there, untouched.
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    _write_research(actions, "m003")

    def die_mid_research(run_id: str, now: datetime):
        raise RuntimeError("research agent timed out")

    actions.finalize_t24 = die_mid_research
    failed = service.resume(
        first.workflow_id, now=NOW + timedelta(minutes=5), background=True
    )
    assert failed.status is WorkflowStatus.BLOCKED
    assert failed.required_action == "investigate"
    rows = storage.conn.execute(
        "SELECT scope_key, status FROM automation_runs "
        "WHERE kind = 't2' ORDER BY scheduled_for"
    ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("market-1", "scheduled"),
        ("market-2", "scheduled"),
        ("market-3", "scheduled"),
    ]
    storage.close()


def test_issue55_base_occurrence_repersists_directives_idempotently(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=24)),
            ("m002", "market-2", NOW + timedelta(hours=30)),
        ),
    )
    service = DailyOperationsService(operations, actions)

    first = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    service.resume(first.workflow_id, now=NOW + timedelta(minutes=10), background=True)
    service.resume(first.workflow_id, now=NOW + timedelta(minutes=20), background=True)

    # Repeated base occurrences never duplicate durable scheduled rows, and a
    # claimed row keeps its claim through later base scans.
    rows = storage.conn.execute(
        "SELECT scope_key, status FROM automation_runs "
        "WHERE kind = 't2' ORDER BY scheduled_for"
    ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("market-1", "scheduled"),
        ("market-2", "scheduled"),
    ]
    storage.close()


def test_issue55_scan_persists_due_now_candidates_inside_usable_window(tmp_path):
    """Issue #55 R2 (review blocker 3): after a long scan outage (#54
    failure mode) a manifest prepared at kickoff − 90 minutes must create
    a durable due-now row that the next dispatcher tick claims, and the
    candidate-scoped daily-run flow can proceed on it."""
    from trader.automation import claim_due_t2_work

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-due", NOW + timedelta(minutes=90)),),
    )
    service = DailyOperationsService(operations, actions)

    # The manifest is prepared 90 minutes before kickoff: the T-2 moment
    # (kickoff − 2h) already passed, but the candidate is still tradable.
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    rows = storage.conn.execute(
        "SELECT scope_key, status, claim_count FROM automation_runs "
        "WHERE kind = 't2'"
    ).fetchall()
    assert [tuple(row) for row in rows] == [("market-due", "scheduled", 0)]

    # The base occurrence completes the T-24 track; the durable due row
    # survives untouched (idempotent persist never downgrades it).
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)

    # The next dispatcher tick claims the due-now row immediately.
    claim = claim_due_t2_work(operations, now=NOW)
    assert [job.market_id for job in claim.claimed] == ["market-due"]
    run_id = claim.claimed[0].run_id

    # The candidate-scoped daily-run flow proceeds on the claimed row.
    result = service.resume(
        created.workflow_id,
        now=NOW + timedelta(minutes=1),
        candidate_key="m001",
        background=True,
    )
    assert result.required_action == "research_t2"
    row = storage.conn.execute(
        "SELECT id, status FROM automation_runs WHERE kind = 't2'"
    ).fetchone()
    assert row["id"] == run_id
    assert row["status"] == "running"
    storage.close()


def test_issue55_scan_skips_candidates_past_the_usable_cutoff(tmp_path):
    """Issue #55 R2: a candidate first discovered only after its usable
    trading window closed creates no runnable durable row — the existing
    #53 expired_no_trade semantics own it instead of double-failing."""
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-expired", NOW + timedelta(seconds=30)),),
    )
    service = DailyOperationsService(operations, actions)

    service.create(source=WorkflowSource.AUTOMATION, now=NOW, background=True)

    rows = storage.conn.execute(
        "SELECT scope_key FROM automation_runs WHERE kind = 't2'"
    ).fetchall()
    assert rows == []
    storage.close()


def test_issue55_retry_later_failure_requeues_durable_row_for_later_tick(tmp_path):
    """Issue #55 R2 (review blocker 1) integration regression.

    Drives the real #49 lifecycle through the actual candidate-scoped
    workflow path — not a synthetic row mutation: a claimed T-2 occurrence
    exhausts a transient PublicDataUnavailable failure; the same durable
    row must stay retryable (re-queued ``scheduled`` with the lease
    released and claim accounting preserved), a later dispatcher tick
    reclaims the same logical occurrence, and after the fault is repaired
    the row completes with a consistent retry diagnostic lifecycle.
    """
    from trader.automation import claim_due_t2_work, dispatch_due_t2_work

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)

    # 1. Persist + claim the candidate (the base scan durably schedules it).
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    claim = claim_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=5)
    )
    assert len(claim.claimed) == 1
    run_id = claim.claimed[0].run_id
    assert claim.claimed[0].claim_count == 1

    # 2. The claimed occurrence hits a transient public-data failure
    #    through the real workflow path. First failing occurrence: the
    #    workflow is persisted FAILED (retryable-by-design, consecutive
    #    failures below the threshold) and the result is investigate —
    #    the exact retry-later shape the review blocked on.
    original_prepare_t2 = actions.prepare_t2

    def failing_prepare_t2(run_id_, now_, candidate_key=None, lineage=None):
        raise PublicDataUnavailable("public data unavailable")

    actions.prepare_t2 = failing_prepare_t2
    first = service.resume(
        created.workflow_id,
        now=scheduled_for + timedelta(minutes=10),
        candidate_key="m001",
        background=True,
    )
    assert first.required_action == "investigate"
    first_run = operations.load_workflow(created.workflow_id)
    assert first_run.status is WorkflowStatus.FAILED
    assert first_run.last_error is not None
    assert first_run.last_error.startswith("PublicDataUnavailable")

    def durable_row():
        return storage.conn.execute(
            "SELECT status, claimed_at, lease_expires_at, claim_count, "
            "failure_count, finding_json FROM automation_runs WHERE id = ?",
            (run_id,),
        ).fetchone()

    row = durable_row()
    assert row["status"] == "scheduled"  # retryable, not terminal failed
    assert row["claimed_at"] is None  # claim lease released
    assert row["lease_expires_at"] is None
    assert int(row["claim_count"]) == 1  # bounded claim accounting preserved
    assert json.loads(row["finding_json"])["retry_later"] is True

    # 3. Keep failing across occurrences (issue #102 P0-B: every
    # retry-later requeue now increments the durable failure_count —
    # the true-failure budget; claim_count stays audit-only). Two
    # failing occurrences leave the row retryable scheduled work with
    # failure_count = 2 < T2_DISPATCH_MAX_FAILURES; a third would fail
    # closed as t2_failures_exhausted (bounded recovery).
    for _ in range(1):
        service.resume(
            created.workflow_id,
            now=scheduled_for + timedelta(minutes=15),
            candidate_key="m001",
            background=True,
        )
    exhausted = operations.load_workflow(created.workflow_id)
    assert exhausted.consecutive_failures >= 2  # workflow-level failures
    assert exhausted.last_error is not None
    assert exhausted.last_error.startswith("PublicDataUnavailable")
    assert exhausted.status in (
        WorkflowStatus.ACTIVE,
        WorkflowStatus.FAILED,
    )  # retryable, never deterministically BLOCKED
    row = durable_row()
    assert row["status"] == "scheduled"
    assert int(row["claim_count"]) == 1
    assert int(row["failure_count"]) == 2  # #102: true failures counted
    # No terminal T-2 blocker: the durable scheduler still owns the retry.
    assert (
        storage.conn.execute(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 't2_recheck_missing' AND status = 'open'"
        ).fetchone()[0]
        == 0
    )
    assert (
        storage.conn.execute(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 'workflow_stage_repeated_failure' "
            "AND status = 'open'"
        ).fetchone()[0]
        == 0
    )

    # 4. Next dispatcher tick reclaims the same logical occurrence.
    actions.prepare_t2 = original_prepare_t2  # repair the transient fault
    recovered = dispatch_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=40)
    )
    assert len(recovered.claimed) == 1
    assert recovered.claimed[0].run_id == run_id
    assert recovered.claimed[0].claim_count == 2

    # 5. Repair holds: the reclaimed occurrence completes the T-2 loop on
    #    the same durable row; the stage success clears the failure
    #    counter and last_error (#49 recovery semantics).
    resumed = service.resume(
        created.workflow_id,
        now=scheduled_for + timedelta(minutes=45),
        candidate_key="m001",
        background=True,
    )
    assert resumed.required_action == "research_t2"
    recovered_run = operations.load_workflow(created.workflow_id)
    assert recovered_run.consecutive_failures == 0
    assert recovered_run.last_error is None
    _write_research(actions, "m001", phase="T2")
    final = service.resume(
        created.workflow_id,
        now=scheduled_for + timedelta(minutes=50),
        candidate_key="m001",
        background=True,
    )
    assert final.required_action == "approve_trade"
    row = durable_row()
    assert row["status"] == "completed"
    assert int(row["claim_count"]) == 2
    assert (
        storage.conn.execute(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 't2_recheck_missing'"
        ).fetchone()[0]
        == 0
    )
    storage.close()


def test_issue55_deterministic_failure_stays_terminal_failed(tmp_path):
    """Issue #55 R2 contrast: a deterministic (non-retry-later) failure of
    a claimed T-2 occurrence stays terminal ``failed`` with the normal
    blocker — the requeue path is reserved for real #49 retry-later
    failures classified from the workflow's own evidence."""
    from trader.automation import claim_due_t2_work, dispatch_due_t2_work

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    claim = claim_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=5)
    )
    assert len(claim.claimed) == 1

    def corrupt_prepare_t2(run_id_, now_, candidate_key=None, lineage=None):
        raise _FakeIntegrityError("checksum mismatch")

    actions.prepare_t2 = corrupt_prepare_t2
    failed = service.resume(
        created.workflow_id,
        now=scheduled_for + timedelta(minutes=10),
        candidate_key="m001",
        background=True,
    )
    assert failed.required_action == "investigate"
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?",
        (claim.claimed[0].run_id,),
    ).fetchone()
    assert row["status"] == "failed"  # terminal, never requeued
    assert (
        storage.conn.execute(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 't2_recheck_missing' AND status = 'open'"
        ).fetchone()[0]
        == 1
    )
    later = dispatch_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=40)
    )
    assert later.claimed == ()
    assert later.reconciled == ()
    storage.close()


def test_issue55_r4_retry_later_stops_dispatcher_session_preserving_cadence(
    tmp_path,
):
    """Issue #55 R4 (review 4943390797) integration regression.

    Cross-feature root cause: R2 requeues a #49 retry-later T-2 failure
    back to ``scheduled`` immediately (lease released, claim_count
    preserved), while the R3 loop-until-empty prompt re-invoked
    t2-dispatch after ANY terminal-looking outcome — so one dispatcher
    session could reclaim the same still-earliest retryable row over and
    over and burn the bounded claim budget in minutes instead of
    spreading retries across 15-minute scheduler occurrences.

    This drives the REAL retry-later path (actual PublicDataUnavailable
    through the candidate-scoped workflow) while a sibling is also due,
    models the production consumption contract exactly (claim one;
    process; re-invoke t2-dispatch ONLY while the state-driven
    session_action output says continue), and asserts the retryable
    candidate is not reclaimed — and its claim_count not incremented —
    within the same dispatcher occurrence, while a later tick can still
    reclaim it and a subsequent successful terminal lets the session
    move on to the sibling.
    """
    from trader.automation import (
        dispatch_due_t2_work,
        inspect_t2_dispatch_state,
        t2_occurrence_session_action,
    )

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", kickoff),
            ("m002", "market-2", kickoff + timedelta(minutes=2)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)  # persists both rows

    def scheduler_row(market_id):
        return storage.conn.execute(
            "SELECT status, claimed_at, lease_expires_at, claim_count, "
            "finding_json FROM automation_runs WHERE scope_key = ?",
            (market_id,),
        ).fetchone()

    def run_production_dispatcher_session(now, *, write_t2_research):
        """Model the R4 production consumption contract verbatim.

        Claim one candidate, run its candidate-scoped daily-run loop to
        terminal (writing research between rungs), then re-invoke
        t2-dispatch ONLY while the processed output's state-driven
        session_action says "continue". A "stop" signal ends the session
        with no further t2-dispatch call, exactly like the operator
        prompt.
        """
        decisions = []
        tick = dispatch_due_t2_work(operations, now=now)
        while tick.session_action == "continue" and tick.claimed:
            job = tick.claimed[0]
            candidate_key = service.candidate_key_for_market(
                job.workflow_id, job.market_id
            )
            for _ in range(5):  # bounded research ladder
                result = service.resume(
                    job.workflow_id,
                    now=now,
                    candidate_key=candidate_key,
                    background=True,
                )
                if result.required_action != "research_t2":
                    break
                write_t2_research(job)
            action = t2_occurrence_session_action(
                operations,
                workflow_id=job.workflow_id,
                market_id=job.market_id,
            )
            decisions.append((job.market_id, action))
            if action == "stop":
                return decisions
            tick = dispatch_due_t2_work(operations, now=now)
        return decisions

    # Dispatcher occurrence 1: claim market-1 (earliest due); market-2 is
    # the simultaneously-due sibling.
    t1 = scheduled_for + timedelta(minutes=5)
    original_prepare_t2 = actions.prepare_t2

    def failing_prepare_t2(run_id_, now_, candidate_key=None, lineage=None):
        raise PublicDataUnavailable("public data unavailable")

    actions.prepare_t2 = failing_prepare_t2

    decisions = run_production_dispatcher_session(
        t1,
        write_t2_research=lambda job: None,  # never reached before failure
    )

    # The claimed candidate hit the real #49 retry-later path and the
    # state-driven loop signal says STOP: the session ended without any
    # further t2-dispatch invocation in this occurrence.
    assert decisions == [("market-1", "stop")]

    # market-1 stays retryable scheduled work: lease released, claim
    # accounting NOT incremented again inside the stopped session.
    row = scheduler_row("market-1")
    assert row["status"] == "scheduled"
    assert row["claimed_at"] is None
    assert row["lease_expires_at"] is None
    assert int(row["claim_count"]) == 1
    assert json.loads(row["finding_json"])["retry_later"] is True

    # The conservative stop also leaves the untouched sibling waiting for
    # the next fixed tick (throughput yields to retry-cadence protection).
    sibling = scheduler_row("market-2")
    assert sibling["status"] == "scheduled"
    assert int(sibling["claim_count"]) == 0
    assert sibling["lease_expires_at"] is None

    # SQLite remains authoritative and WOULD still hand the retryable row
    # out — the burn is prevented purely by the stop signal, which is
    # exactly why the signal must be part of the consumption contract.
    state = inspect_t2_dispatch_state(operations, now=t1 + timedelta(minutes=1))
    due = {job["market_id"]: job["due_now"] for job in state["jobs"]}
    assert due["market-1"] is True
    assert due["market-2"] is True

    # Dispatcher occurrence 2 (the next fixed 15-minute tick): the fault
    # is repaired and the later tick CAN reclaim the retryable candidate.
    # Issue #63 P1-2: the reclaimed occurrence completes the research
    # ladder and reaches approve_trade (successful terminal durable
    # outcome) — the session now STOPS with an explicit terminal reason
    # instead of chaining the sibling in the same occurrence; the waiting
    # sibling is owned by the NEXT fixed tick (never rerun, never
    # starved).
    assert int(scheduler_row("market-1")["claim_count"]) == 1
    actions.prepare_t2 = original_prepare_t2
    t2_tick = t1 + timedelta(minutes=15)
    decisions_2 = run_production_dispatcher_session(
        t2_tick,
        write_t2_research=lambda job: _write_research(
            actions, service.candidate_key_for_market(
                job.workflow_id, job.market_id
            ),
            phase="T2",
        ),
    )
    assert decisions_2 == [("market-1", "stop")]
    # The retryable row was reclaimed exactly once more by the later tick.
    assert int(scheduler_row("market-1")["claim_count"]) == 2

    # Dispatcher occurrence 3: the sibling is claimed by the next fixed
    # tick, reaches its own terminal outcome, and stops cleanly too.
    decisions_3 = run_production_dispatcher_session(
        t2_tick + timedelta(minutes=15),
        write_t2_research=lambda job: _write_research(
            actions, service.candidate_key_for_market(
                job.workflow_id, job.market_id
            ),
            phase="T2",
        ),
    )
    assert decisions_3 == [("market-2", "stop")]
    assert int(scheduler_row("market-2")["claim_count"]) == 1

    for market_id in ("market-1", "market-2"):
        final_row = scheduler_row(market_id)
        assert final_row["status"] == "completed"
    assert (
        storage.conn.execute(
            "SELECT COUNT(*) FROM diagnostics "
            "WHERE code = 't2_recheck_missing' AND status = 'open'"
        ).fetchone()[0]
        == 0
    )
    storage.close()


# ── Issue #57: deterministic workflow lifecycle reconcile + retirement ──


def _issue57_audit_events(storage, kind):
    return storage.conn.execute(
        "SELECT payload_json FROM audit_events WHERE kind = ? ORDER BY id",
        (kind,),
    ).fetchall()


def _issue57_forge_state(operations, workflow_id, *, status, stage, updated_at=None):
    timestamp = (
        NOW.isoformat().replace("+00:00", "Z")
        if updated_at is None
        else updated_at.isoformat().replace("+00:00", "Z")
    )
    with operations.storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status = ?, stage = ?, updated_at = ? "
            "WHERE id = ?",
            (status, stage, timestamp, workflow_id),
        )


def test_issue57_historical_waiting_t24_finalized_completes_on_lifecycle_reconcile(
    tmp_path,
):
    """Criterion 1: a historical WAITING/t24_finalized row with all
    candidates expired completes on lifecycle reconcile alone — no
    candidate-specific resume is involved."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    assert created.required_action == "research_t24"
    # Forge the pre-#53 odd state the incident showed on 8/8.
    _issue57_forge_state(
        operations, created.workflow_id, status="waiting", stage="t24_finalized"
    )

    late = NOW + timedelta(hours=4, minutes=5)
    report = service.reconcile_workflow_lifecycle(late)

    assert [proposal.workflow_id for proposal in report.applied] == [
        created.workflow_id
    ]
    assert (
        report.applied[0].terminal_reason == "workflow_expired_all_candidates_terminal"
    )
    assert report.applied[0].evidence["expired_candidate_keys"] == ["m001"]
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.stage is WorkflowStage.COMPLETED
    assert persisted.pending_action is None
    # Stage attempts, diagnostics and artifacts are preserved as history.
    completed_attempts = storage.conn.execute(
        "SELECT COUNT(*) FROM workflow_stage_attempts "
        "WHERE workflow_id = ? AND status = 'completed'",
        (created.workflow_id,),
    ).fetchone()[0]
    assert completed_attempts >= 3
    closures = _issue57_audit_events(storage, "workflow_lifecycle_closed")
    assert len(closures) == 1
    payload = json.loads(str(closures[0]["payload_json"]))
    assert payload["workflow_id"] == created.workflow_id
    assert payload["terminal_reason"] == "workflow_expired_all_candidates_terminal"
    assert payload["from_status"] == "waiting"
    assert payload["from_stage"] == "t24_finalized"
    # The unresearched expired candidate also gets its idempotent
    # per-candidate expired_no_trade evidence (#53 semantics).
    expired = _issue57_audit_events(storage, "candidate_expired_no_trade")
    assert len(expired) == 1
    # A later resume observes the terminal state without any work.
    resumed = service.resume(created.workflow_id, now=late)
    assert resumed.status is WorkflowStatus.COMPLETED
    assert resumed.required_action == "none"
    assert resumed.automation_directives == ()
    storage.close()


def test_issue57_approval_gate_expires_after_usable_window_stops_advertising(
    tmp_path,
):
    """Criterion 2: WAITING/AWAITING_TRADE_APPROVAL expires after its
    exact executable window (last candidate kickoff − 60s) and no longer
    returns approve_trade from resume or candidate-scoped status."""
    storage, operations, actions, service, workflow_id = _issue53_approval_state(
        tmp_path
    )
    run = operations.load_workflow(workflow_id)
    assert run.status is WorkflowStatus.WAITING
    assert run.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    # No execution evidence exists: closure is unambiguous.
    approvals = storage.conn.execute(
        "SELECT COUNT(*) FROM execution_approvals WHERE workflow_id = ?",
        (workflow_id,),
    ).fetchone()[0]
    assert approvals == 0

    # Both windows (kickoff − 60s) are closed at NOW + 5h.
    late = NOW + timedelta(hours=5)
    report = service.reconcile_workflow_lifecycle(late)
    assert [proposal.terminal_reason for proposal in report.applied] == [
        "approval_expired_no_trade"
    ]
    persisted = operations.load_workflow(workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.stage is WorkflowStage.COMPLETED
    assert persisted.pending_action is None

    scoped = service.status(workflow_id, candidate_key="m001")
    assert scoped.required_action == "none"
    assert scoped.approval_context is None
    resumed = service.resume(workflow_id, now=late)
    assert resumed.required_action == "none"
    assert resumed.status is WorkflowStatus.COMPLETED
    assert resumed.automation_directives == ()
    closures = _issue57_audit_events(storage, "workflow_lifecycle_closed")
    assert len(closures) == 1
    payload = json.loads(str(closures[0]["payload_json"]))
    assert payload["terminal_reason"] == "approval_expired_no_trade"
    storage.close()


def test_issue57_valid_approval_before_cutoff_remains_approvable(tmp_path):
    """Criterion 3: an otherwise-valid approval BEFORE the cutoff stays
    approvable — #47/#53 evidence freshness and approval safety are not
    weakened by lifecycle reconciliation."""
    storage, operations, actions, service, workflow_id = _issue53_approval_state(
        tmp_path
    )

    # Inside every candidate's usable window: reconcile proposes nothing.
    in_window = NOW + timedelta(hours=3, minutes=30)
    report = service.reconcile_workflow_lifecycle(in_window)
    assert report.proposals == ()
    assert report.applied == ()
    persisted = operations.load_workflow(workflow_id)
    assert persisted.status is WorkflowStatus.WAITING
    assert persisted.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    assert persisted.pending_action == "approve_trade"
    assert _issue57_audit_events(storage, "workflow_lifecycle_closed") == []

    # The exact-window boundary: 60s before kickoff the strategy is
    # still executable, so nothing is proposed yet.
    boundary = NOW + timedelta(hours=5) - timedelta(seconds=61)
    assert service.reconcile_workflow_lifecycle(boundary).proposals == ()

    scoped = service.status(workflow_id, candidate_key="m001")
    assert scoped.required_action == "approve_trade"
    assert scoped.approval_context is not None
    assert scoped.preflight is not None and scoped.preflight["ready"] is True
    resumed = service.resume(workflow_id, now=in_window)
    assert resumed.required_action == "approve_trade"
    storage.close()


def test_issue57_active_pretrade_zombie_all_candidates_terminal_completes(tmp_path):
    """Criterion 4: an ACTIVE pre-trade zombie whose candidates are all
    terminal (past their usable windows) completes on lifecycle
    reconcile, preserving every stage attempt and artifact row."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (
            ("m001", "market-1", NOW + timedelta(hours=4)),
            ("m002", "market-2", NOW + timedelta(hours=6)),
        ),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    assert created.status is WorkflowStatus.ACTIVE
    assert created.stage is WorkflowStage.AWAITING_T24_RESEARCH
    attempts_before = storage.conn.execute(
        "SELECT COUNT(*) FROM workflow_stage_attempts WHERE workflow_id = ?",
        (created.workflow_id,),
    ).fetchone()[0]

    late = NOW + timedelta(hours=6, minutes=2)
    report = service.reconcile_workflow_lifecycle(late)
    assert [proposal.workflow_id for proposal in report.applied] == [
        created.workflow_id
    ]
    assert (
        report.applied[0].terminal_reason
        == "workflow_expired_all_candidates_terminal"
    )
    assert report.applied[0].evidence["expired_candidate_keys"] == ["m001", "m002"]
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.pending_action is None
    attempts_after = storage.conn.execute(
        "SELECT COUNT(*) FROM workflow_stage_attempts WHERE workflow_id = ?",
        (created.workflow_id,),
    ).fetchone()[0]
    assert attempts_after == attempts_before
    expired = _issue57_audit_events(storage, "candidate_expired_no_trade")
    assert {json.loads(str(row["payload_json"]))["candidate_key"] for row in expired} == {
        "m001",
        "m002",
    }
    storage.close()


def _issue57_insert_execution_approval(storage, workflow_id):
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES ('market-1','event-1','epl','match','2026-07-20T00:00:00Z',
                      '90 minutes',1,0,'{}')
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES ('r-issue57','market-1','T2','2026-07-20T00:00:00Z','{}')
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json
            ) VALUES ('strategy-m001','r-issue57','market-1','conservative',0,
                      'executed','2026-07-21T00:00:00Z','{}')
            """
        )
        conn.execute(
            """
            INSERT INTO execution_approvals(
                workflow_id, strategy_id, fingerprint, phrase, status,
                approved_at
            ) VALUES (?, 'strategy-m001', ?, 'approve the current strategy',
                      'approved', ?)
            """,
            (
                workflow_id,
                "f" * 64,
                NOW.isoformat().replace("+00:00", "Z"),
            ),
        )


def test_issue57_workflow_with_remote_obligation_is_never_auto_completed(tmp_path):
    """Criterion 5: workflows with ambiguous submitted/open remote
    obligation fail closed — reported as skipped, state untouched."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    executing = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, executing.workflow_id, status="active", stage="executing"
    )
    approved_gate = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_insert_execution_approval(storage, approved_gate.workflow_id)
    _issue57_forge_state(
        operations,
        approved_gate.workflow_id,
        status="waiting",
        stage="awaiting_trade_approval",
    )

    late = NOW + timedelta(hours=5)
    report = service.reconcile_workflow_lifecycle(late)

    assert report.proposals == ()
    assert report.applied == ()
    skip_reasons = {skip.reason for skip in report.skipped}
    assert skip_reasons == {
        "workflow_stage_has_remote_obligation",
        "workflow_has_execution_evidence",
    }
    skipped_ids = {skip.workflow_id for skip in report.skipped}
    assert skipped_ids == {executing.workflow_id, approved_gate.workflow_id}
    evidence_by_id = {skip.workflow_id: skip.evidence for skip in report.skipped}
    assert evidence_by_id[approved_gate.workflow_id]["approval_statuses"] == [
        "approved"
    ]
    for workflow_id in (executing.workflow_id, approved_gate.workflow_id):
        persisted = operations.load_workflow(workflow_id)
        assert persisted.status is not WorkflowStatus.COMPLETED
    assert _issue57_audit_events(storage, "workflow_lifecycle_closed") == []
    storage.close()


def _issue57_credential_era_blocked(tmp_path):
    from trader.polymarket_live import MissingCredentials

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs")
    actions.fail_sync = True
    actions.sync_exception_type = MissingCredentials
    actions.sync_error = "missing required credential: POLYMARKET_PRIVATE_KEY"
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    service.resume(created.workflow_id, now=NOW)  # failure 2
    blocked = service.resume(created.workflow_id, now=NOW)  # failure 3
    assert blocked.required_action == "investigate"
    run = operations.load_workflow(created.workflow_id)
    assert run.status is WorkflowStatus.BLOCKED
    assert run.last_error is not None and "MissingCredentials" in run.last_error
    return storage, operations, actions, service, created.workflow_id


def test_issue57_old_blocked_credential_era_workflow_retires_after_ttl(tmp_path):
    """Criterion 6: a credential-era BLOCKED workflow (the canonical
    zombie) retires only after the documented 7-day TTL, with audit
    evidence and all history preserved."""
    storage, operations, actions, service, workflow_id = (
        _issue57_credential_era_blocked(tmp_path)
    )
    diagnostic = storage.conn.execute(
        "SELECT id FROM diagnostics WHERE scope_type = 'workflow' "
        "AND scope_id = ? AND status = 'open'",
        (workflow_id,),
    ).fetchone()
    assert diagnostic is not None
    attempts_before = storage.conn.execute(
        "SELECT COUNT(*) FROM workflow_stage_attempts WHERE workflow_id = ?",
        (workflow_id,),
    ).fetchone()[0]

    # Six days of silence: still inside the TTL, nothing happens.
    within_ttl = NOW + timedelta(days=6)
    report = service.reconcile_workflow_lifecycle(within_ttl)
    assert report.proposals == ()
    assert operations.load_workflow(workflow_id).status is WorkflowStatus.BLOCKED

    # Past the TTL: retired to COMPLETED with evidence.
    past_ttl = NOW + timedelta(days=7, minutes=1)
    report = service.reconcile_workflow_lifecycle(past_ttl)
    assert [proposal.terminal_reason for proposal in report.applied] == [
        "workflow_retired_abandoned_ttl"
    ]
    evidence = report.applied[0].evidence
    assert evidence["ttl_seconds"] == 7 * 24 * 3600
    assert evidence["last_error"].startswith("MissingCredentials")
    persisted = operations.load_workflow(workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.stage is WorkflowStage.COMPLETED
    assert persisted.pending_action is None
    # History preserved: failure counter, last_error, stage attempts.
    assert persisted.consecutive_failures >= 3
    assert persisted.last_error is not None
    attempts_after = storage.conn.execute(
        "SELECT COUNT(*) FROM workflow_stage_attempts WHERE workflow_id = ?",
        (workflow_id,),
    ).fetchone()[0]
    assert attempts_after == attempts_before
    closures = _issue57_audit_events(storage, "workflow_lifecycle_closed")
    assert len(closures) == 1
    payload = json.loads(str(closures[0]["payload_json"]))
    assert payload["terminal_reason"] == "workflow_retired_abandoned_ttl"
    assert payload["from_status"] == "blocked"
    # The permanent investigate noise is gone: the workflow-scoped
    # repeated-failure diagnostic resolves with the terminal reason,
    # while its full history (events) is preserved (issue #57 F/D).
    resolved = storage.conn.execute(
        "SELECT status, resolved_at FROM diagnostics "
        "WHERE scope_type = 'workflow' AND scope_id = ?",
        (workflow_id,),
    ).fetchone()
    assert str(resolved["status"]) == "resolved"
    assert resolved["resolved_at"] is not None
    resolution = storage.conn.execute(
        "SELECT de.evidence_json AS evidence_json FROM diagnostic_events de "
        "JOIN diagnostics d ON d.id = de.diagnostic_id "
        "WHERE d.scope_id = ? AND de.event_type = 'resolved' "
        "ORDER BY de.id DESC LIMIT 1",
        (workflow_id,),
    ).fetchone()
    assert json.loads(str(resolution["evidence_json"]))["reason"] == (
        "workflow_retired_abandoned_ttl"
    )
    storage.close()


def test_issue57_recent_blocked_and_failed_workflows_untouched(tmp_path):
    """Criterion 7: recent BLOCKED/FAILED workflows are never retired —
    only abandoned ones age out."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    blocked = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, blocked.workflow_id, status="blocked", stage="syncing"
    )
    failed = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, failed.workflow_id, status="failed", stage="health_checked"
    )

    report = service.reconcile_workflow_lifecycle(NOW + timedelta(days=2))

    assert report.proposals == ()
    assert report.applied == ()
    assert operations.load_workflow(blocked.workflow_id).status is (
        WorkflowStatus.BLOCKED
    )
    assert operations.load_workflow(failed.workflow_id).status is (
        WorkflowStatus.FAILED
    )
    assert _issue57_audit_events(storage, "workflow_lifecycle_closed") == []
    storage.close()


def test_issue57_dry_run_changes_nothing_apply_is_exact_and_idempotent(tmp_path):
    """Criterion 8: dry-run mutates nothing and reports deterministic
    proposals; apply performs exactly those transitions; repeated apply
    is a no-op."""
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    # W1: historical WAITING/t24_finalized with all candidates expired.
    actions_w1 = FakeActions(
        tmp_path / "runs-w1",
        candidates=(("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    service_w1 = DailyOperationsService(operations, actions_w1)
    w1 = service_w1.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(operations, w1.workflow_id, status="waiting", stage="t24_finalized")
    # W2: credential-era BLOCKED abandoned a week ago.
    actions_w2 = FakeActions(tmp_path / "runs-w2")
    actions_w2.fail_sync = True
    actions_w2.sync_exception_type = RuntimeError
    actions_w2.sync_error = "deterministic failure"
    service_w2 = DailyOperationsService(operations, actions_w2)
    w2 = service_w2.create(source=WorkflowSource.AUTOMATION, now=NOW)
    service_w2.resume(w2.workflow_id, now=NOW)
    service_w2.resume(w2.workflow_id, now=NOW)
    assert operations.load_workflow(w2.workflow_id).status is WorkflowStatus.BLOCKED
    _issue57_forge_state(
        operations,
        w2.workflow_id,
        status="blocked",
        stage="syncing",
        updated_at=NOW - timedelta(days=8),
    )
    # W3: live workflow with a future candidate — must stay untouched.
    actions_w3 = FakeActions(
        tmp_path / "runs-w3",
        candidates=(("m003", "market-3", NOW + timedelta(hours=30)),),
    )
    service_w3 = DailyOperationsService(operations, actions_w3)
    w3 = service_w3.create(source=WorkflowSource.AUTOMATION, now=NOW)
    assert operations.load_workflow(w3.workflow_id).status is WorkflowStatus.ACTIVE

    def _snapshot():
        return {
            row["id"]: (row["status"], row["stage"], row["pending_action"], row["updated_at"])
            for row in storage.conn.execute("SELECT * FROM workflow_runs").fetchall()
        }

    late = NOW + timedelta(hours=5)
    dry = service_w1.reconcile_workflow_lifecycle(late, dry_run=True)
    assert sorted(proposal.workflow_id for proposal in dry.proposals) == sorted(
        [w1.workflow_id, w2.workflow_id]
    )
    reasons = {
        proposal.workflow_id: proposal.terminal_reason
        for proposal in dry.proposals
    }
    assert reasons[w1.workflow_id] == "workflow_expired_all_candidates_terminal"
    assert reasons[w2.workflow_id] == "workflow_retired_abandoned_ttl"
    assert dry.applied == ()
    # The live future-candidate workflow is neither proposed nor skipped.
    assert all(
        skip.workflow_id != w3.workflow_id for skip in dry.skipped
    )
    # Deterministic: the same inputs produce the same proposals.
    again = service_w1.reconcile_workflow_lifecycle(late, dry_run=True)
    assert again.proposals == dry.proposals

    before = _snapshot()
    applied = service_w1.reconcile_workflow_lifecycle(late)
    assert sorted(proposal.workflow_id for proposal in applied.applied) == sorted(
        [w1.workflow_id, w2.workflow_id]
    )
    after = _snapshot()
    assert after[w1.workflow_id] == ("completed", "completed", None, after[w1.workflow_id][3])
    assert after[w2.workflow_id][:3] == ("completed", "completed", None)
    assert after[w3.workflow_id] == before[w3.workflow_id]
    assert len(_issue57_audit_events(storage, "workflow_lifecycle_closed")) == 2

    # Repeated apply over unchanged state is a no-op.
    repeat = service_w1.reconcile_workflow_lifecycle(late)
    assert repeat.proposals == ()
    assert repeat.applied == ()
    assert len(_issue57_audit_events(storage, "workflow_lifecycle_closed")) == 2
    storage.close()


def test_issue57_selectors_and_health_exclude_retired_workflows(tmp_path):
    """Criterion 9: active/latest selectors and health-facing live views
    stop surfacing retired (and completed) rows after reconciliation."""
    from trader.health import HealthService

    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    blocked_zombie = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations,
        blocked_zombie.workflow_id,
        status="blocked",
        stage="syncing",
        updated_at=NOW - timedelta(days=8),
    )
    failed_zombie = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations,
        failed_zombie.workflow_id,
        status="failed",
        stage="awaiting_t24_research",
        updated_at=NOW - timedelta(days=8),
    )
    # Before reconciliation the zombies own every live surface.
    assert (
        operations.latest_active_workflow().id == blocked_zombie.workflow_id
    )
    assert (
        operations.latest_automation_pre_t2_workflow().id
        == failed_zombie.workflow_id
    )
    health = HealthService(storage).check(NOW)
    failed_check = next(
        check for check in health.checks if check.name == "failed_workflows"
    )
    assert failed_check.status == "warn"

    # A fresh live workflow joins the population.
    fresh_actions = FakeActions(
        tmp_path / "runs-fresh",
        candidates=(("m002", "market-2", NOW + timedelta(hours=26)),),
    )
    fresh_service = DailyOperationsService(operations, fresh_actions)
    fresh = fresh_service.create(source=WorkflowSource.AUTOMATION, now=NOW)

    late = NOW + timedelta(hours=5)
    report = service.reconcile_workflow_lifecycle(late)
    assert sorted(
        proposal.workflow_id for proposal in report.applied
    ) == sorted([blocked_zombie.workflow_id, failed_zombie.workflow_id])

    # Retired rows are invisible to every selector surface.
    assert operations.latest_active_workflow().id == fresh.workflow_id
    assert operations.latest_automation_pre_t2_workflow().id == fresh.workflow_id
    assert all(
        workflow.id not in {blocked_zombie.workflow_id, failed_zombie.workflow_id}
        for workflow in operations.active_workflows()
    )
    assert all(
        workflow.id not in {blocked_zombie.workflow_id, failed_zombie.workflow_id}
        for workflow in operations.non_terminal_workflows()
    )
    health = HealthService(storage).check(late)
    failed_check = next(
        check for check in health.checks if check.name == "failed_workflows"
    )
    assert failed_check.status == "ok"
    storage.close()


def test_issue57_only_workflow_scoped_diagnostics_resolve_on_terminalization(
    tmp_path,
):
    """Criterion 10/F: terminalizing a workflow resolves only its own
    workflow-scoped open diagnostics (the workflow can provably no
    longer act); market-scoped and other-workflow diagnostics remain
    open — no blanket age-based resolution."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    expired = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    other = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, other.workflow_id, status="blocked", stage="syncing"
    )
    upsert = operations.upsert_diagnostic
    upsert(
        code="workflow_stage_repeated_failure",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="workflow",
        scope_id=expired.workflow_id,
        approval_required=False,
        evidence={"stage": "awaiting_t24_research"},
        recommendation="Investigate the failed stage before resuming.",
        now=NOW,
    )
    upsert(
        code="t2_recheck_missing",
        severity=DiagnosticSeverity.WARNING,
        scope_type="market",
        scope_id="market-1",
        approval_required=False,
        evidence={"candidate_key": "m001"},
        recommendation="Recheck the T-2 window for this market.",
        now=NOW,
    )
    upsert(
        code="workflow_stage_repeated_failure",
        severity=DiagnosticSeverity.BLOCKER,
        scope_type="workflow",
        scope_id=other.workflow_id,
        approval_required=False,
        evidence={"stage": "syncing"},
        recommendation="Investigate the failed stage before resuming.",
        now=NOW,
    )

    late = NOW + timedelta(hours=4, minutes=5)
    report = service.reconcile_workflow_lifecycle(late)
    # Only the expired pre-trade workflow terminalizes; the recent
    # blocked sibling stays non-terminal with its diagnostic open.
    assert [proposal.workflow_id for proposal in report.applied] == [
        expired.workflow_id
    ]

    def _diagnostic_status(scope_type, scope_id, code):
        return storage.conn.execute(
            "SELECT status, resolved_at, evidence_json FROM diagnostics "
            "WHERE scope_type = ? AND scope_id = ? AND code = ?",
            (scope_type, scope_id, code),
        ).fetchone()

    resolved = _diagnostic_status(
        "workflow", expired.workflow_id, "workflow_stage_repeated_failure"
    )
    assert str(resolved["status"]) == "resolved"
    assert resolved["resolved_at"] is not None
    event = storage.conn.execute(
        "SELECT de.event_type AS event_type, de.evidence_json AS evidence_json "
        "FROM diagnostic_events de "
        "JOIN diagnostics d ON d.id = de.diagnostic_id "
        "WHERE d.scope_type = 'workflow' AND d.scope_id = ? "
        "ORDER BY de.id DESC LIMIT 1",
        (expired.workflow_id,),
    ).fetchone()
    assert str(event["event_type"]) == "resolved"
    evidence = json.loads(str(event["evidence_json"]))
    assert evidence["reason"] == "workflow_expired_all_candidates_terminal"
    assert evidence["resolved_by"] == "workflow_lifecycle_reconcile"
    # Unrelated diagnostics remain open.
    market_scoped = _diagnostic_status("market", "market-1", "t2_recheck_missing")
    assert str(market_scoped["status"]) == "open"
    assert market_scoped["resolved_at"] is None
    sibling = _diagnostic_status(
        "workflow", other.workflow_id, "workflow_stage_repeated_failure"
    )
    assert str(sibling["status"]) == "open"
    assert sibling["resolved_at"] is None
    storage.close()


def test_issue57_active_approval_gate_zombie_boundary_is_exact_usable_window(
    tmp_path,
):
    """Live-incident shape: an ACTIVE workflow stuck at the approval
    gate whose matches already kicked off closes with
    approval_expired_no_trade. The boundary is exactly the last
    candidate's kickoff − 60s — the #53 kickoff-relative terminality /
    #55 durable-scheduler cutoff, neither earlier nor later."""
    storage, operations, actions, service, workflow_id = _issue53_approval_state(
        tmp_path
    )
    # The odd historical combination seen live: ACTIVE at the gate.
    _issue57_forge_state(
        operations,
        workflow_id,
        status="active",
        stage="awaiting_trade_approval",
    )

    # m001 kickoff = NOW+4h, m002 kickoff = NOW+5h: the workflow-wide
    # executable window ends at m002's kickoff − 60s.
    cutoff = NOW + timedelta(hours=5) - timedelta(seconds=60)
    one_second_early = cutoff - timedelta(seconds=1)

    still_live = service.reconcile_workflow_lifecycle(
        one_second_early, dry_run=True
    )
    assert still_live.proposals == ()

    at_cutoff = service.reconcile_workflow_lifecycle(cutoff)
    assert [proposal.terminal_reason for proposal in at_cutoff.applied] == [
        "approval_expired_no_trade"
    ]
    persisted = operations.load_workflow(workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.stage is WorkflowStage.COMPLETED
    assert persisted.pending_action is None
    scoped = service.status(workflow_id, candidate_key="m001")
    assert scoped.required_action != "approve_trade"
    assert scoped.approval_context is None
    storage.close()
# Regression tests for R2 fix to be appended to tests/test_operations.py


def test_issue57_r2_background_base_occurrence_auto_closes_zombie(tmp_path):
    """Issue #57 R2 blocker 1: normal background occurrence auto-closes zombies.

    A historical WAITING/t24_finalized row with all candidates expired
    gets closed by a normal background base occurrence (resume with
    background=True) WITHOUT manually invoking lifecycle-reconcile.
    The zombie leaves the active selectors, and a subsequent occurrence
    creates a new workflow instead of reusing the completed one.
    """
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, created.workflow_id, status="waiting", stage="t24_finalized"
    )
    late = NOW + timedelta(hours=4, minutes=5)
    # Normal background occurrence (resume with background=True) — not
    # the explicit lifecycle-reconcile maintenance command.
    result = service.resume(created.workflow_id, now=late, background=True)
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.stage is WorkflowStage.COMPLETED
    assert result.status is WorkflowStatus.COMPLETED
    closures = _issue57_audit_events(storage, "workflow_lifecycle_closed")
    assert len(closures) == 1
    payload = json.loads(str(closures[0]["payload_json"]))
    assert (
        payload["terminal_reason"]
        == "workflow_expired_all_candidates_terminal"
    )
    # The zombie left the active selectors.
    assert created.workflow_id not in [
        w.id for w in operations.active_workflows()
    ]
    # A fresh base occurrence creates a NEW workflow (does not reuse
    # the completed zombie).
    new_created = service.create(source=WorkflowSource.AUTOMATION, now=late)
    assert new_created.workflow_id != created.workflow_id
    storage.close()


def test_issue57_r2_candidate_scoped_expiry_stops_advertising_after_cutoff(
    tmp_path,
):
    """Issue #57 R2 blocker 2: candidate-scoped status/resume stops
    advertising approval at the candidate's own usable window boundary,
    while later siblings remain live.

    Regression with staggered kickoffs (A earlier than B): before A cutoff
    status(A)=approve_trade; after A cutoff and before B cutoff status(A)
    is terminal/non-approvable, status(B) remains unchanged, and the
    workflow itself is NOT prematurely completed.
    """
    storage, operations, actions, service, workflow_id = _issue53_approval_state(
        tmp_path
    )
    # Verify A is approvable before its cutoff (NOW+4h kickoff).
    before_a_cutoff = NOW + timedelta(hours=3, minutes=30)
    scoped_a = service.status(
        workflow_id, candidate_key="m001", now=before_a_cutoff
    )
    assert scoped_a.required_action == "approve_trade"
    assert scoped_a.approval_context is not None
    # B has no recommendation (none).
    scoped_b = service.status(
        workflow_id, candidate_key="m002", now=before_a_cutoff
    )
    assert scoped_b.required_action == "none"
    # Workflow-wide answer still approves (A is still live).
    workflow_wide = service.status(workflow_id, now=before_a_cutoff)
    assert workflow_wide.required_action == "approve_trade"

    # At A's exact cutoff boundary (kickoff-60s = NOW+4h-60s): still
    # inside the usable window, so A remains approvable.
    a_boundary = NOW + timedelta(hours=4) - timedelta(seconds=61)
    scoped_a_boundary = service.status(
        workflow_id, candidate_key="m001", now=a_boundary
    )
    assert scoped_a_boundary.required_action == "approve_trade"

    # After A's cutoff (NOW+4h+5s) but before B's cutoff (B kickoff NOW+5h).
    after_a_cutoff = NOW + timedelta(hours=4, seconds=5)
    scoped_a_expired = service.status(
        workflow_id, candidate_key="m001", now=after_a_cutoff
    )
    # A is now terminal/non-approvable.
    assert scoped_a_expired.required_action == "none"
    assert scoped_a_expired.approval_context is None
    # B is unchanged.
    scoped_b_live = service.status(
        workflow_id, candidate_key="m002", now=after_a_cutoff
    )
    assert scoped_b_live.required_action == "none"
    # Workflow itself is NOT completed (B is still future).
    run = operations.load_workflow(workflow_id)
    assert run.status is WorkflowStatus.WAITING
    assert run.stage is WorkflowStage.AWAITING_TRADE_APPROVAL
    # Workflow-wide status reflects the waiting state (still at the
    # approval gate); candidate-scoped expiry is enforced when a
    # specific candidate is queried (status(A) above).
    workflow_wide_after = service.status(
        workflow_id, now=after_a_cutoff
    )
    assert workflow_wide_after.required_action == "approve_trade"
    # Resume with candidate A also stops advertising approval after expiry.
    resumed_a = service.resume(workflow_id, now=after_a_cutoff, candidate_key="m001")
    assert resumed_a.required_action == "none"
    storage.close()


def test_issue57_r2_atomic_apply_fails_closed_on_state_change(tmp_path):
    """Issue #57 R2 blocker 3: proposal apply fails closed when the
    workflow state changes between proposal creation and apply.

    Regression: simulate a workflow's status changing (e.g., T2 worker
    enters executing) between lifecycle scan and apply. The proposal must
    become a reported skip and the workflow is NOT completed.
    """
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, created.workflow_id, status="waiting", stage="t24_finalized"
    )
    late = NOW + timedelta(hours=4, minutes=5)
    # Dry-run proves the deterministic proposal exists.
    report_dry = service.reconcile_workflow_lifecycle(late, dry_run=True)
    assert len(report_dry.proposals) == 1
    assert (
        report_dry.proposals[0].terminal_reason
        == "workflow_expired_all_candidates_terminal"
    )
    proposal = report_dry.proposals[0]

    # Inject the race at the exact scan->apply seam: reconcile collects
    # ALL proposals first, then applies them, so a writer that commits
    # between those two phases is a genuine version conflict. Wrapping
    # the apply call simulates that concurrent scheduler retry (its
    # committed updated_at refresh lands AFTER the apply pass built its
    # proposal, BEFORE the guarded terminal UPDATE re-reads the row).
    original_apply = service._apply_lifecycle_proposal

    def race_then_apply(raced_proposal, apply_now):
        with storage.transaction() as conn:
            conn.execute(
                "UPDATE workflow_runs SET updated_at = ? WHERE id = ?",
                (
                    (apply_now + timedelta(seconds=1))
                    .isoformat()
                    .replace("+00:00", "Z"),
                    raced_proposal.workflow_id,
                ),
            )
        return original_apply(raced_proposal, apply_now)

    service._apply_lifecycle_proposal = race_then_apply
    try:
        report_apply = service.reconcile_workflow_lifecycle(late, dry_run=False)
    finally:
        service._apply_lifecycle_proposal = original_apply

    # No proposals applied; one skip recorded.
    assert report_apply.applied == ()
    assert len(report_apply.skipped) == 1
    skip = report_apply.skipped[0]
    assert skip.workflow_id == created.workflow_id
    assert skip.reason == "lifecycle_proposal_superseded"
    assert skip.evidence["terminal_reason"] == proposal.terminal_reason
    # Workflow remains non-terminal.
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.WAITING
    assert persisted.stage is WorkflowStage.T24_FINALIZED
    storage.close()


def test_issue57_r2_atomic_apply_fails_closed_on_execution_evidence(tmp_path):
    """Issue #57 R2 blocker 3: proposal apply fails closed when execution
    evidence appears between proposal creation and apply.

    Regression: simulate T2 worker creating an execution_approvals row
    during the apply window. The proposal must become a reported skip and
    the workflow is NOT completed.
    """
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, created.workflow_id, status="waiting", stage="t24_finalized"
    )
    late = NOW + timedelta(hours=4, minutes=5)
    report_dry = service.reconcile_workflow_lifecycle(late, dry_run=True)
    assert len(report_dry.proposals) == 1

    # Inject the race at the exact scan->apply seam: a T2 worker commits
    # an execution_approvals row AFTER the apply pass built its proposal
    # (scan saw no evidence) and BEFORE the guarded terminal UPDATE
    # re-reads the evidence. Same committed-transaction interleaving a
    # concurrent worker produces in production.
    original_apply = service._apply_lifecycle_proposal

    def race_then_apply(raced_proposal, apply_now):
        _issue57_insert_execution_approval(
            storage, raced_proposal.workflow_id
        )
        return original_apply(raced_proposal, apply_now)

    service._apply_lifecycle_proposal = race_then_apply
    try:
        report_apply = service.reconcile_workflow_lifecycle(late, dry_run=False)
    finally:
        service._apply_lifecycle_proposal = original_apply

    # Apply fails closed due to execution evidence.
    assert report_apply.applied == ()
    assert len(report_apply.skipped) == 1
    skip = report_apply.skipped[0]
    assert skip.workflow_id == created.workflow_id
    assert skip.reason == "lifecycle_proposal_superseded"
    assert skip.evidence["has_execution_approvals"] is True
    # Workflow remains non-terminal.
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.WAITING
    assert persisted.stage is WorkflowStage.T24_FINALIZED
    storage.close()

# ── Issue #57 R3: pre-selection reconcile + atomic closure audit ──


def test_issue57_r3_select_base_occurrence_workflow_reconciles_before_selection(
    tmp_path,
):
    """Issue #57 R3 (review 4943797761 blocker 1, service level): the
    no-explicit-id base selection helper reconciles lifecycle FIRST, so
    an eligible stale zombie never satisfies the selection — the caller
    creates/continues with a fresh live workflow in the same call."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    zombie = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    # A fresh live pre-T2 workflow the selection should prefer instead.
    fresh_actions = FakeActions(
        tmp_path / "runs-fresh",
        candidates=(("m002", "market-2", NOW + timedelta(hours=30)),),
    )
    fresh_service = DailyOperationsService(operations, fresh_actions)
    fresh = fresh_service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    # Forge the zombie AFTER the fresh workflow exists so it is the
    # most recently updated eligible row: without reconciliation the
    # base selector would pick the zombie, not the fresh workflow.
    _issue57_forge_state(
        operations,
        zombie.workflow_id,
        status="waiting",
        stage="t24_finalized",
        updated_at=NOW + timedelta(minutes=1),
    )

    late = NOW + timedelta(hours=4, minutes=5)
    assert (
        operations.latest_automation_pre_t2_workflow().id == zombie.workflow_id
    )
    selected = service.select_base_occurrence_workflow(late)
    assert selected is not None
    assert selected.id == fresh.workflow_id
    persisted = operations.load_workflow(zombie.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.stage is WorkflowStage.COMPLETED
    assert len(_issue57_audit_events(storage, "workflow_lifecycle_closed")) == 1
    # The fresh live workflow is untouched by the reconcile pass.
    fresh_row = operations.load_workflow(fresh.workflow_id)
    assert fresh_row.status is not WorkflowStatus.COMPLETED
    storage.close()


def test_issue57_r3_closure_audit_rolls_back_with_terminal_state(
    tmp_path, monkeypatch
):
    """Issue #57 R3 (review 4943797761 blocker 2): an injected audit
    write failure inside the guarded transaction rolls the terminal
    workflow UPDATE back with it — the row is never left COMPLETED
    without its closure reason, and a later pass repairs it."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, created.workflow_id, status="waiting", stage="t24_finalized"
    )
    late = NOW + timedelta(hours=4, minutes=5)

    def exploding_audit(operations_storage, conn, kind, payload, created_at):
        raise RuntimeError("audit write failed")

    monkeypatch.setattr(
        OperationsStorage, "record_audit_in_transaction", exploding_audit
    )
    with pytest.raises(RuntimeError, match="audit write failed"):
        service.reconcile_workflow_lifecycle(late)

    # Nothing committed: no partial terminal state, no audit, and the
    # post-commit enrichment never ran either.
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.WAITING
    assert persisted.stage is WorkflowStage.T24_FINALIZED
    assert persisted.pending_action == "research_t24"
    assert _issue57_audit_events(storage, "workflow_lifecycle_closed") == []
    assert _issue57_audit_events(storage, "candidate_expired_no_trade") == []

    # Repair: once the audit path works again, the same deterministic
    # proposal applies and row + audit commit together.
    monkeypatch.undo()
    report = service.reconcile_workflow_lifecycle(late)
    assert [p.workflow_id for p in report.applied] == [created.workflow_id]
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    closures = _issue57_audit_events(storage, "workflow_lifecycle_closed")
    assert len(closures) == 1
    storage.close()


def test_issue57_r3_closure_audit_commits_in_same_transaction_as_update(
    tmp_path, monkeypatch
):
    """Issue #57 R3 (review 4943797761 blocker 2): on the happy path the
    closure audit executes inside the SAME open write transaction as the
    guarded terminal UPDATE (the uncommitted COMPLETED row is already
    visible on that connection), and both commit together."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _issue57_forge_state(
        operations, created.workflow_id, status="waiting", stage="t24_finalized"
    )
    late = NOW + timedelta(hours=4, minutes=5)

    observed = []
    original = OperationsStorage.record_audit_in_transaction

    def probing_audit(operations_storage, conn, kind, payload, created_at):
        if kind == "workflow_lifecycle_closed":
            assert conn.in_transaction
            row = conn.execute(
                "SELECT status, stage FROM workflow_runs WHERE id = ?",
                (payload["workflow_id"],),
            ).fetchone()
            observed.append((row["status"], row["stage"]))
        return original(operations_storage, conn, kind, payload, created_at)

    monkeypatch.setattr(
        OperationsStorage, "record_audit_in_transaction", probing_audit
    )
    report = service.reconcile_workflow_lifecycle(late)
    assert [p.workflow_id for p in report.applied] == [created.workflow_id]

    # The audit insert saw the terminal row mid-transaction: one
    # BEGIN IMMEDIATE transaction owns both writes.
    assert observed == [("completed", "completed")]
    persisted = operations.load_workflow(created.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    closures = _issue57_audit_events(storage, "workflow_lifecycle_closed")
    assert len(closures) == 1
    payload = json.loads(str(closures[0]["payload_json"]))
    assert payload["workflow_id"] == created.workflow_id
    assert (
        payload["terminal_reason"]
        == "workflow_expired_all_candidates_terminal"
    )
    storage.close()


# ── Issue #54: bounded scan batches + durable checkpoint/resume ──


def _issue54_candidates(count: int = 23):
    return tuple(
        (f"m{index:03d}", f"market-{index}", NOW + timedelta(hours=6 + index))
        for index in range(1, count + 1)
    )


def _issue54_service(tmp_path, count: int = 23):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs", candidates=_issue54_candidates(count)
    )
    service = DailyOperationsService(operations, actions, horizon_hours=48)
    return service, actions, operations, storage


def test_issue54_occurrence_hands_out_bounded_batch_and_preserves_rest(
    tmp_path,
):
    """Criterion 1: 23 candidates, one occurrence completes only a bounded
    batch (SCAN_RESEARCH_BATCH_LIMIT), the remaining work is reliably
    preserved as durable unfinished state."""
    from trader.daily import SCAN_RESEARCH_BATCH_LIMIT

    service, actions, operations, storage = _issue54_service(tmp_path)

    first = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    assert first.required_action == "research_t24"
    view = service.scan_batch_view(first.workflow_id, now=NOW)
    assert view is not None
    assert view.batch_limit == SCAN_RESEARCH_BATCH_LIMIT == 8
    assert view.total_candidates == 23
    assert view.completed_keys == ()
    assert len(view.remaining_keys) == 23
    # Deterministic priority order (no quotes -> earlier kickoff first).
    assert view.batch_keys == tuple(f"m{index:03d}" for index in range(1, 9))
    assert view.remaining_keys[:8] == view.batch_keys
    assert view.research_complete is False
    storage.close()


def test_issue54_next_occurrence_resumes_from_durable_checkpoint(tmp_path):
    """Criterion 2: the next occurrence resumes from the checkpoint — the
    manifest is never re-prepared, completed research is never re-demanded,
    and the next bounded batch continues down the same order."""
    service, actions, operations, storage = _issue54_service(tmp_path)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    # Occurrence 1 "agent": research exactly the handed-out batch.
    first_view = service.scan_batch_view(created.workflow_id, now=NOW)
    for key in first_view.batch_keys:
        _write_research(actions, key)

    resumed = service.resume(
        created.workflow_id, now=NOW + timedelta(minutes=30), background=True
    )

    # finalize covered the finished candidates exactly once; the scan
    # itself was never redone.
    assert actions.prepare_t24_calls == 1
    assert actions.finalize_t24_calls == 1
    assert resumed.workflow_id == created.workflow_id
    second_view = service.scan_batch_view(
        created.workflow_id, now=NOW + timedelta(minutes=30)
    )
    assert second_view.completed_keys == first_view.batch_keys
    assert len(second_view.remaining_keys) == 15
    # The next bounded batch is the next slice of the same order —
    # no candidate is ever handed out twice.
    assert second_view.batch_keys == tuple(
        f"m{index:03d}" for index in range(9, 17)
    )
    assert not set(second_view.batch_keys) & set(first_view.batch_keys)
    # A further occurrence asks for research again only because siblings
    # remain unfinished — never for the completed ones.
    third = service.resume(
        created.workflow_id, now=NOW + timedelta(hours=1), background=True
    )
    assert third.required_action == "research_t24"
    assert actions.prepare_t24_calls == 1
    assert actions.finalize_t24_calls == 1
    storage.close()


def test_issue54_mid_batch_failure_keeps_completed_candidates(tmp_path):
    """Criterion 3: a failure/exception mid-batch never repeats the
    already-completed candidates — their research files stay byte-stable
    and later work continues from the durable remaining set."""
    service, actions, operations, storage = _issue54_service(tmp_path)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    # The occurrence dies after 5 of the 8 handed-out candidates.
    view = service.scan_batch_view(created.workflow_id, now=NOW)
    for key in view.batch_keys[:5]:
        _write_research(actions, key)
    before = {
        key: (actions.run_dir / "research" / f"{key}.json").read_bytes()
        for key in view.batch_keys[:5]
    }

    def die_mid_finalize(run_id: str, now: datetime):
        raise RuntimeError("scan occurrence timed out mid-batch")

    actions.finalize_t24 = die_mid_finalize
    failed = service.resume(
        created.workflow_id, now=NOW + timedelta(minutes=5), background=True
    )
    assert failed.status is WorkflowStatus.BLOCKED
    assert failed.required_action == "investigate"

    # The durable checkpoint still counts the 5 finished candidates and
    # hands out the next bounded batch from the remaining 18 — including
    # the 3 interrupted batch siblings, never the completed 5.
    after_failure = service.scan_batch_view(
        created.workflow_id, now=NOW + timedelta(minutes=5)
    )
    assert after_failure.completed_keys == view.batch_keys[:5]
    assert len(after_failure.remaining_keys) == 18
    assert after_failure.batch_keys == tuple(
        f"m{index:03d}" for index in range(6, 14)
    )
    for key, content in before.items():
        assert (
            actions.run_dir / "research" / f"{key}.json"
        ).read_bytes() == content

    # Recovery: a later occurrence finishes the interrupted work; the
    # completed candidates are finalized from their untouched files.
    del actions.finalize_t24
    for key in view.batch_keys[5:8]:
        _write_research(actions, key)
    recovered = service.resume(
        created.workflow_id, now=NOW + timedelta(hours=1), background=True
    )
    assert recovered.status is not WorkflowStatus.FAILED
    final_view = service.scan_batch_view(
        created.workflow_id, now=NOW + timedelta(hours=1)
    )
    assert final_view.completed_keys == view.batch_keys[:8]
    for key, content in before.items():
        assert (
            actions.run_dir / "research" / f"{key}.json"
        ).read_bytes() == content
    storage.close()


def test_issue54_repeated_invocations_do_not_duplicate_t2_rows(tmp_path):
    """Criterion 4: multiple retries / repeated invocations never create
    duplicate durable T-2 rows (idempotent #55 persistence through the
    bounded-batch handouts)."""
    service, actions, operations, storage = _issue54_service(tmp_path, count=3)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    # Retry the same occurrence repeatedly while research trickles in.
    for round_index in range(4):
        view = service.scan_batch_view(
            created.workflow_id, now=NOW + timedelta(minutes=round_index)
        )
        if view.batch_keys:
            _write_research(actions, view.batch_keys[0])
        service.resume(
            created.workflow_id,
            now=NOW + timedelta(minutes=round_index),
            background=True,
        )

    rows = storage.conn.execute(
        "SELECT scope_key, status, claim_count FROM automation_runs "
        "WHERE kind = 't2' ORDER BY scope_key"
    ).fetchall()
    assert [tuple(row) for row in rows] == [
        ("market-1", "scheduled", 0),
        ("market-2", "scheduled", 0),
        ("market-3", "scheduled", 0),
    ]
    storage.close()


def test_issue54_multiple_occurrences_converge_all_eligible_candidates(
    tmp_path,
):
    """Criterion 5: repeated bounded occurrences eventually converge to
    complete every eligible (window-open) candidate — 23 candidates in
    three batches, no re-runs. The slot grid below (t₀ → t₀+6h →
    t₀+12h) is the ACTUAL deployed production cadence (issue #54 R2:
    00/06/12/18 Beijing, cron `0 */6 * * *`), not a favorable
    simulation."""
    service, actions, operations, storage = _issue54_service(tmp_path)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    researched: list[str] = []
    occurrences = 0
    while True:
        view = service.scan_batch_view(created.workflow_id, now=NOW)
        if view.research_complete:
            break
        assert occurrences < 5, "bounded batches must converge"
        assert len(view.batch_keys) <= view.batch_limit
        assert not set(view.batch_keys) & set(researched)
        for key in view.batch_keys:
            _write_research(actions, key)
        researched.extend(view.batch_keys)
        service.resume(
            created.workflow_id,
            now=NOW + timedelta(hours=occurrences * 6),
            background=True,
        )
        occurrences += 1

    assert occurrences == 3  # 23 candidates / 8 per bounded batch
    assert len(researched) == 23
    final = service.resume(
        created.workflow_id, now=NOW + timedelta(hours=24), background=True
    )
    assert final.required_action == "wait_t2"
    view = service.scan_batch_view(created.workflow_id, now=NOW)
    assert view.research_complete is True
    assert len(view.completed_keys) == 23
    assert view.remaining_keys == ()
    assert view.window_closed_keys == ()
    # The scan itself never re-ran. Finalize is idempotent and ran once
    # for the first batch (stage still awaiting_t24_research) and once
    # more at convergence when the last pending research landed — the
    # per-candidate checkpoint in between is the durable research file
    # itself, finalized lazily per candidate by the T-2 dispatcher path.
    assert actions.prepare_t24_calls == 1
    assert actions.finalize_t24_calls == 2
    storage.close()


def test_issue54_scan_progress_is_machine_readable_and_audited(tmp_path):
    """Criterion 6: progress/failure carries a machine-readable state —
    the scan_batch payload block plus a durable base_scan_batch_progress
    audit event on every base occurrence, success or failure alike."""
    service, actions, operations, storage = _issue54_service(tmp_path, count=5)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    view = service.scan_batch_view(created.workflow_id, now=NOW)
    for key in view.batch_keys[:2]:
        _write_research(actions, key)

    # A failing occurrence still leaves the durable progress trail with
    # the blocker visible — never a silent gap again.
    def die(run_id: str, now: datetime):
        raise RuntimeError("boom")

    actions.finalize_t24 = die
    service.resume(
        created.workflow_id, now=NOW + timedelta(minutes=10), background=True
    )
    events = storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'base_scan_batch_progress' ORDER BY id"
    ).fetchall()
    assert len(events) >= 2  # the create occurrence and the failing resume
    failing = json.loads(str(events[-1]["payload_json"]))
    assert failing["completed"] == 2
    assert failing["required_action"] == "investigate"
    assert failing["blockers"]

    # Recovery: the next occurrence resumes from the same checkpoint.
    del actions.finalize_t24
    service.resume(
        created.workflow_id, now=NOW + timedelta(minutes=20), background=True
    )

    payload = service.scan_batch_view(
        created.workflow_id, now=NOW + timedelta(minutes=20)
    ).payload()
    assert set(payload) >= {
        "workflow_id",
        "manifest_run_id",
        "research_dir",
        "workflow_stage",
        "batch_limit",
        "total_candidates",
        "completed",
        "completed_keys",
        "remaining",
        "remaining_keys",
        "batch_keys",
        "window_closed_keys",
        "malformed_keys",
        "research_complete",
    }
    assert payload["completed"] == 2
    assert payload["remaining"] == 3
    assert payload["batch_limit"] == 8

    events = storage.conn.execute(
        "SELECT payload_json FROM audit_events "
        "WHERE kind = 'base_scan_batch_progress' ORDER BY id"
    ).fetchall()
    audited = json.loads(str(events[-1]["payload_json"]))
    assert audited["completed"] == 2
    assert audited["required_action"] in {"research_t24", "wait_t2"}
    assert isinstance(audited["blockers"], list)
    storage.close()


def test_issue54_base_scan_failure_preserves_durable_t2_scheduler_state(
    tmp_path,
):
    """Criterion 7: a base scan failure never corrupts the already
    persisted #55 scheduler state — rows stay scheduled and untouched."""
    service, actions, operations, storage = _issue54_service(tmp_path, count=2)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    _write_research(actions, "m001")

    def die(run_id: str, now: datetime):
        raise RuntimeError("base scan crashed mid-research")

    actions.finalize_t24 = die
    failed = service.resume(
        created.workflow_id, now=NOW + timedelta(minutes=5), background=True
    )
    assert failed.status is WorkflowStatus.BLOCKED

    rows = storage.conn.execute(
        "SELECT scope_key, status, claim_count, finding_json "
        "FROM automation_runs WHERE kind = 't2' ORDER BY scope_key"
    ).fetchall()
    assert [tuple(row)[:3] for row in rows] == [
        ("market-1", "scheduled", 0),
        ("market-2", "scheduled", 0),
    ]
    assert json.loads(str(rows[0]["finding_json"]))["required_action"] == "wait_t2"
    # The scan state itself is still readable for the next occurrence.
    view = service.scan_batch_view(
        created.workflow_id, now=NOW + timedelta(minutes=5)
    )
    assert view.completed_keys == ("m001",)
    assert view.remaining_keys == ("m002",)
    storage.close()


def test_issue54_expired_checkpoint_owner_is_not_resurrected_by_selection(
    tmp_path,
):
    """Issue #54 R2 (review 4943983201 blocker 1, safety): an
    `awaiting_t2_window + pending_action='research_t24'` workflow whose
    manifest candidates are ALL past kickoff-60s must NOT be
    resurrected by the canonical base selector — the #57 lifecycle
    reconcile that `select_base_occurrence_workflow` runs FIRST
    terminalizes it, so selection continues on the fresh live workflow.
    The checkpoint-ownership rule never weakens the fail-closed
    lifecycle semantics."""
    storage, operations, actions, service = _issue53_service(
        tmp_path,
        (("m001", "market-1", NOW + timedelta(hours=4)),),
    )
    checkpoint = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    # A fresh live workflow the selection should continue on instead.
    fresh_actions = FakeActions(
        tmp_path / "runs-fresh",
        candidates=(("m002", "market-2", NOW + timedelta(hours=30)),),
    )
    fresh_service = DailyOperationsService(operations, fresh_actions)
    fresh = fresh_service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    # Forge the exact post-partial-finalize checkpoint state, newest.
    with operations.storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status = 'active', "
            "stage = 'awaiting_t2_window', "
            "pending_action = 'research_t24', "
            "updated_at = ? WHERE id = ?",
            (
                (NOW + timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
                checkpoint.workflow_id,
            ),
        )
    assert (
        operations.latest_automation_pre_t2_workflow().id
        == checkpoint.workflow_id
    )

    late = NOW + timedelta(hours=4, minutes=5)
    selected = service.select_base_occurrence_workflow(late)
    assert selected is not None
    assert selected.id == fresh.workflow_id
    persisted = operations.load_workflow(checkpoint.workflow_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.pending_action is None
    assert len(_issue57_audit_events(storage, "workflow_lifecycle_closed")) == 1
    storage.close()


# ── Issue #54 R2 (review 4943983201 blocker 2): real cadence + deadline ──


def _issue54_leadership_quotes(gap: Decimal):
    """Two-sided quotes whose top-quote gap is exactly `gap` (HOME mid
    0.50 + gap/2, AWAY mid 0.50 − gap/2), so the manifest's market
    leadership ranking can diverge from kickoff order on purpose."""

    def quote(outcome, bid, ask):
        return DailyQuote(
            outcome=outcome,
            yes_token_id=f"yes-{outcome.value}",
            no_token_id=f"no-{outcome.value}",
            best_bid=bid,
            best_ask=ask,
            no_bid=Decimal("1") - ask,
            no_ask=Decimal("1") - bid,
            yes_spread=ask - bid,
            no_spread=ask - bid,
            min_order_size=Decimal("1"),
            tick_size=Decimal("0.01"),
        )

    top_mid = Decimal("0.50") + gap / Decimal("2")
    second_mid = Decimal("0.50") - gap / Decimal("2")
    half_spread = Decimal("0.01")
    return (
        quote(
            Outcome.HOME,
            top_mid - half_spread,
            top_mid + half_spread,
        ),
        quote(
            Outcome.AWAY,
            second_mid - half_spread,
            second_mid + half_spread,
        ),
    )


class _Issue54QuotedActions(HardenedFakeActions):
    """Manifest candidates carry explicit quotes: leadership (top-quote
    gap) is `index/100` for candidate number `index`, decoupled from
    kickoff order."""

    def prepare_t24(self, hours, now, *, excluded_market_ids=()):
        result = super().prepare_t24(
            hours, now, excluded_market_ids=excluded_market_ids
        )
        manifest = DailyManifest.model_validate_json(
            result.candidates_json.read_text(encoding="utf-8")
        )
        quoted = tuple(
            candidate.model_copy(
                update={
                    "quotes": _issue54_leadership_quotes(
                        Decimal(index) / Decimal("100")
                    )
                }
            )
            for index, candidate in enumerate(
                manifest.candidates, start=1
            )
        )
        manifest = manifest.model_copy(update={"candidates": quoted})
        result.candidates_json.write_text(
            manifest.model_dump_json(), encoding="utf-8"
        )
        return result


def _issue54_quoted_service(tmp_path, count: int = 23):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = _Issue54QuotedActions(
        tmp_path / "runs", candidates=_issue54_candidates(count)
    )
    service = DailyOperationsService(operations, actions, horizon_hours=48)
    return service, actions, operations, storage


def test_issue54_real_cadence_no_initially_serviceable_candidate_starves(
    tmp_path,
):
    """Issue #54 R2 (review 4943983201 blocker 2, regression 1): at the
    ACTUAL deployed cadence (one base occurrence every 6h — the
    00/06/12/18 contract) with market leadership INVERSE to deadlines
    (m001 kicks off first and weakest, m023 last and strongest), every
    initially serviceable candidate must be handed out strictly before
    its kickoff−60s cutoff. Leadership-only ordering starves m001..m006
    behind stronger later-kickoff siblings; the deadline tier must not.
    """
    service, actions, operations, storage = _issue54_quoted_service(tmp_path)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    kickoffs = {
        f"m{index:03d}": NOW + timedelta(hours=6 + index)
        for index in range(1, 24)
    }

    handed_out_at: dict[str, datetime] = {}
    occurrences = 0
    while True:
        # The deployed slot grid: t0, t0+6h, t0+12h, ...
        slot = NOW + timedelta(hours=occurrences * 6)
        view = service.scan_batch_view(created.workflow_id, now=slot)
        if view.research_complete:
            break
        assert occurrences < 5, "bounded batches must converge"
        assert len(view.batch_keys) <= view.batch_limit
        for key in view.batch_keys:
            assert key not in handed_out_at, "candidate re-handed out"
            handed_out_at[key] = slot
            _write_research(actions, key)
        service.resume(
            created.workflow_id, now=slot, background=True
        )
        occurrences += 1

    # All 23 candidates converged in three 6-hour slots — none was
    # silently dropped as window-closed backlog starvation.
    assert occurrences == 3
    assert len(handed_out_at) == 23
    final_view = service.scan_batch_view(created.workflow_id, now=NOW)
    assert final_view.research_complete is True
    assert final_view.window_closed_keys == ()
    assert len(final_view.completed_keys) == 23
    # The deadline contract itself: every candidate was handed out
    # strictly before its kickoff−60s usable cutoff.
    for key, handed_at in handed_out_at.items():
        assert handed_at < kickoffs[key] - timedelta(seconds=60)
    storage.close()


def test_issue54_deadline_tier_outranks_leadership_within_batch(tmp_path):
    """Issue #54 R2 (review 4943983201 blocker 2, regression 2; issue #75
    re-anchored to the 12h cadence): a weaker-market but earlier-deadline
    candidate (cutoff before the NEXT 12-hour occurrence) competes with 8
    later stronger-market candidates: the deterministic ranking must serve
    it in the CURRENT batch — first, ahead of every stronger sibling —
    instead of silently starving the deadline behind the leadership queue."""
    service, actions, operations, storage = _issue54_quoted_service(
        tmp_path, count=9
    )
    # Fixture: 23-style keys m001..m009 and leadership m001 weakest ..
    # m009 strongest. Re-anchor m001 to NOW+11h30m: its cutoff
    # (NOW+11h29m) falls before the next slot (NOW+12h), so the current
    # occurrence is its last serviceable one. The strong siblings are
    # anchored past NOW+12h so only m001 occupies the deadline tier.
    actions.candidates = tuple(
        (
            f"m{index:03d}",
            f"market-{index}",
            NOW + timedelta(minutes=690) if index == 1 else NOW
            + timedelta(hours=12 + index),
        )
        for index in range(1, 10)
    )
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    view = service.scan_batch_view(created.workflow_id, now=NOW)
    assert len(view.batch_keys) == view.batch_limit == 8
    # The weak-leadership urgent candidate is served FIRST in batch 1.
    assert view.batch_keys[0] == "m001"
    assert "m001" in view.batch_keys
    # The remaining strong-leadership candidates fill the rest of the
    # batch in leadership order (m009 strongest first).
    assert view.batch_keys[1:] == tuple(
        f"m{index:03d}" for index in range(9, 2, -1)
    )
    assert view.remaining_keys[-1] == "m002"

    # Research batch 1 exactly as the occurrence Agent does; the next
    # slot then never sees m001 as window-closed backlog starvation.
    for key in view.batch_keys:
        _write_research(actions, key)
    next_slot = NOW + timedelta(hours=12)
    service.resume(created.workflow_id, now=next_slot, background=True)
    second = service.scan_batch_view(created.workflow_id, now=next_slot)
    assert "m001" in second.completed_keys
    assert "m001" not in second.window_closed_keys
    assert second.batch_keys == ("m002",)
    storage.close()


# ── Issue #54 R3 (review 4945041512 blocker 1): T24-at-T2 catch-up ──


def test_issue54_deferred_candidate_t2_claim_stays_running_through_t24_catch_up(
    tmp_path,
):
    """A candidate deliberately deferred from batch 1 whose T-2 fires
    before the next base slot: the REAL dispatcher tick
    (dispatch_due_t2_work — reconcile then claim, one claim with a live
    lease) claims it, the first candidate-scoped daily-run returns
    research_t24, and the durable T-2 row must remain non-terminal
    ``running`` (never falsely ``completed``). After the T-24 checkpoint
    lands and the same candidate command reruns, the row advances
    through the T-2 ladder to a legitimate terminal outcome — with no
    duplicate T-2 row and no sibling preclaim (issue #54 R3 blocker 1 +
    R4 test-realism note, review 4945411142)."""
    from trader.automation import (
        dispatch_due_t2_work,
        t2_occurrence_session_action,
    )

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=13, minutes=30)),
            ("m002", "market-2", NOW + timedelta(hours=24)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    workflow_id = created.workflow_id

    def t2_row(scope):
        return storage.conn.execute(
            "SELECT id, status, finding_json FROM automation_runs "
            "WHERE kind = 't2' AND scope_key = ?",
            (scope,),
        ).fetchone()

    def all_t2_rows():
        return storage.conn.execute(
            "SELECT id FROM automation_runs WHERE kind = 't2' "
            "AND scope_key = 'market-1'"
        ).fetchall()

    # No T-24 research file exists for m001 (deliberately deferred);
    # its T-2 due time (NOW+11h30m) is before the next 6h base slot
    # boundary that would have researched it. The fixed dispatcher tick
    # claims exactly this one candidate with a real lease.
    t2_due = NOW + timedelta(hours=11, minutes=30)
    tick = dispatch_due_t2_work(operations, now=t2_due)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    job = tick.claimed[0]
    assert job.claim_count == 1
    assert job.lease_expires_at > t2_due
    assert job.run_id == t2_row("market-1")["id"]
    assert tick.session_action == "continue"
    # No sibling preclaim: the later candidate stays untouched scheduled.
    sibling = t2_row("market-2")
    assert sibling["status"] == "scheduled"

    # The claimed job's command runs the candidate-scoped occurrence:
    # missing T-24 research is in-candidate catch-up, never terminal.
    result = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=1),
        candidate_key="m001",
        background=True,
    )
    assert result.required_action == "research_t24"
    row = t2_row("market-1")
    assert row is not None
    assert len(all_t2_rows()) == 1
    assert row["status"] == "running", (
        "missing T-24 inside the claimed candidate is in-candidate "
        "catch-up, not a terminal outcome (review 4945041512 blocker 1)"
    )
    assert (
        json.loads(str(row["finding_json"]))["required_action"]
        == "research_t24"
    )
    assert (
        t2_occurrence_session_action(
            operations, workflow_id=workflow_id, market_id="market-1"
        )
        == "continue"
    )

    # The dispatcher session catches the T-24 checkpoint up in the SAME
    # claimed row (no second claim, no new durable row), then reruns the
    # same candidate command: the ladder advances to T-2 research.
    _write_research(actions, "m001")
    caught_up = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=5),
        candidate_key="m001",
        background=True,
    )
    assert caught_up.required_action == "research_t2"
    assert len(all_t2_rows()) == 1
    assert t2_row("market-1")["status"] == "running"

    # Complete the T-2 research and rerun: the candidate reaches a
    # legitimate terminal outcome and only THEN the durable row is
    # completed.
    _write_research(actions, "m001", phase="T2")
    terminal = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=10),
        candidate_key="m001",
        background=True,
    )
    assert terminal.required_action == "approve_trade"
    assert len(all_t2_rows()) == 1
    assert t2_row("market-1")["status"] == "completed"
    assert sibling["status"] == "scheduled"
    storage.close()


def test_issue54_legacy_completed_research_t24_row_rearmed_and_reclaimed(
    tmp_path,
):
    """Issue #54 R4 (review 4945411142, blocker 1): the real production
    legacy shape — a T-2 row falsely terminalized ``completed`` with
    required_action=research_t24 by the pre-R3 recorder after one
    dispatcher claim, now PAST DUE but still inside its usable window
    (scheduled_for <= now < kickoff − 60s) — must be repaired by the
    same real dispatcher tick: reconcile re-arms it as claimable
    scheduled work (terminal/lease timestamps cleared, claim_count
    preserved), claim hands it back with a real lease, and the storage
    repair predicate allows the row to move off the false completion.
    The reclaimed candidate then completes the whole T24 catch-up →
    T-2 ladder to a legitimate terminal outcome."""
    from trader.automation import dispatch_due_t2_work

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=13, minutes=30)),
            ("m002", "market-2", NOW + timedelta(hours=24)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    workflow_id = created.workflow_id

    t2_due = NOW + timedelta(hours=11, minutes=30)
    row = storage.conn.execute(
        "SELECT id FROM automation_runs "
        "WHERE kind = 't2' AND scope_key = 'market-1'"
    ).fetchone()
    legacy_id = str(row["id"])
    # Seed the legacy false completion exactly as the pre-R3 recorder
    # left it: completed while required_action was research_t24, one
    # claim already used, stale lease from the dead session.
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE automation_runs SET status = 'completed', "
            "started_at = ?, completed_at = ?, claimed_at = ?, "
            "lease_expires_at = ?, claim_count = 1, finding_json = ? "
            "WHERE id = ?",
            (
                "2026-07-20T23:30:00Z",
                "2026-07-20T23:31:00Z",
                "2026-07-20T23:30:00Z",
                "2026-07-21T00:30:00Z",
                json.dumps({"required_action": "research_t24"}),
                legacy_id,
            ),
        )

    # The fixed dispatcher tick at the due time (still 2h29m inside the
    # usable window) repairs and reclaims the row in one pass.
    tick = dispatch_due_t2_work(operations, now=t2_due + timedelta(minutes=2))
    assert legacy_id in tick.reconciled
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    job = tick.claimed[0]
    assert job.run_id == legacy_id
    assert job.claim_count == 2  # legacy claim preserved + real reclaim
    assert job.lease_expires_at > tick.now
    repaired = storage.conn.execute(
        "SELECT status, completed_at, lease_expires_at FROM automation_runs "
        "WHERE id = ?",
        (legacy_id,),
    ).fetchone()
    assert repaired["status"] == "running"  # re-armed then claimed

    # The reclaimed job runs the full catch-up ladder on the SAME row:
    # research_t24 (running) → T-24 checkpoint → research_t2 (running)
    # → T-2 research → approve_trade terminal (completed).
    first = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=3),
        candidate_key="m001",
        background=True,
    )
    assert first.required_action == "research_t24"
    assert (
        storage.conn.execute(
            "SELECT status FROM automation_runs WHERE id = ?", (legacy_id,)
        ).fetchone()["status"]
        == "running"
    )
    _write_research(actions, "m001")
    second = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=6),
        candidate_key="m001",
        background=True,
    )
    assert second.required_action == "research_t2"
    _write_research(actions, "m001", phase="T2")
    terminal = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=9),
        candidate_key="m001",
        background=True,
    )
    assert terminal.required_action == "approve_trade"
    final = storage.conn.execute(
        "SELECT status, finding_json FROM automation_runs WHERE id = ?",
        (legacy_id,),
    ).fetchone()
    assert final["status"] == "completed"
    assert (
        json.loads(str(final["finding_json"]))["required_action"]
        == "approve_trade"
    )
    # Exactly one row for this candidate the entire time.
    assert (
        storage.conn.execute(
            "SELECT COUNT(*) FROM automation_runs "
            "WHERE kind = 't2' AND scope_key = 'market-1'"
        ).fetchone()[0]
        == 1
    )
    storage.close()


def test_issue54_t24_catchup_finalize_failure_keeps_scope_and_requeues(
    tmp_path,
):
    """Issue #54 R5 (review 4945518927, P0): candidate-scoped T-24
    catch-up must preserve the candidate scope through the finalize_t24
    _perform call too. Real dispatcher path: claim → research_t24 →
    write the T-24 checkpoint → finalize_t24 fails with a known
    retry-later error → the candidate result RETAINS candidate_key, the
    SAME claimed T-2 row is requeued scheduled (lease released,
    claim_count preserved) with session_action=stop, the base
    occurrence row absorbs nothing, and a later dispatcher tick reclaims
    the row per #49/#55."""
    from trader.automation import (
        dispatch_due_t2_work,
        t2_occurrence_session_action,
    )

    class PublicDataUnavailable(Exception):
        pass

    class FailingFinalizeActions(HardenedFakeActions):
        def __init__(self, root, candidates):
            super().__init__(root, candidates)
            self.fail_finalize_t24 = False

        def finalize_t24(self, run_id, now):
            if self.fail_finalize_t24:
                raise PublicDataUnavailable("public data unavailable")
            return super().finalize_t24(run_id, now)

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FailingFinalizeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", NOW + timedelta(hours=13, minutes=30)),
            ("m002", "market-2", NOW + timedelta(hours=24)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    workflow_id = created.workflow_id

    def t2_row():
        return storage.conn.execute(
            "SELECT id, status, lease_expires_at, claim_count, finding_json "
            "FROM automation_runs WHERE kind = 't2' AND scope_key = 'market-1'"
        ).fetchone()

    def base_row():
        return storage.conn.execute(
            "SELECT finding_json FROM automation_runs "
            "WHERE kind = 'base' ORDER BY id DESC"
        ).fetchone()

    t2_due = NOW + timedelta(hours=11, minutes=30)
    tick = dispatch_due_t2_work(operations, now=t2_due)
    claimed_id = tick.claimed[0].run_id
    assert tick.claimed[0].claim_count == 1

    # First candidate-scoped occurrence: missing T-24 research is
    # in-candidate catch-up (row stays running).
    first = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=1),
        candidate_key="m001",
        background=True,
    )
    assert first.required_action == "research_t24"
    assert first.candidate_key == "m001"

    # The dispatcher session writes the T-24 checkpoint, then reruns —
    # and finalize_t24 now fails with a retry-later error.
    _write_research(actions, "m001")
    actions.fail_finalize_t24 = True
    base_finding_before = str(base_row()["finding_json"])

    failure = service.resume(
        workflow_id,
        now=t2_due + timedelta(minutes=4),
        candidate_key="m001",
        background=True,
    )

    # The failure result RETAINS the candidate scope — without the fix
    # this returned base-scoped (candidate_key=None) and the base row
    # absorbed the candidate failure.
    assert failure.required_action == "investigate"
    assert failure.candidate_key == "m001"

    # The SAME claimed T-2 row is requeued as retryable scheduled work:
    # lease released, claim_count preserved, retry-later finding.
    row = t2_row()
    assert str(row["id"]) == claimed_id
    assert row["status"] == "scheduled"
    assert row["lease_expires_at"] is None
    assert row["claim_count"] == 1
    finding = json.loads(str(row["finding_json"]))
    assert finding["retry_later"] is True
    assert "PublicDataUnavailable" in str(finding.get("last_error"))

    # The dispatcher session stops on this non-success outcome.
    assert (
        t2_occurrence_session_action(
            operations, workflow_id=workflow_id, market_id="market-1"
        )
        == "stop"
    )

    # The base occurrence row absorbed nothing.
    assert str(base_row()["finding_json"]) == base_finding_before

    # A later dispatcher tick reclaims the same row (#49/#55 cadence).
    actions.fail_finalize_t24 = False
    later = dispatch_due_t2_work(
        operations, now=t2_due + timedelta(minutes=19)
    )
    assert [job.run_id for job in later.claimed] == [claimed_id]
    assert later.claimed[0].claim_count == 2
    storage.close()


def test_issue63_r2_daily_run_payload_reports_terminal_reason_with_sibling_pending(
    tmp_path,
):
    """Issue #63 R2 review P1-3: a REAL candidate-scoped CodexTraderApp
    daily_run() payload for a candidate that reached its own terminal
    completed outcome — while a sibling candidate is still pending in
    the same workflow — must carry session_action=stop,
    continue_dispatch=false, and a TERMINAL session_reason (never a
    stale non-terminal wait_t2-style required_action)."""
    from trader.automation import (
        dispatch_due_t2_work,
        t2_occurrence_outcome,
    )
    from trader.cli import CodexTraderApp

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(
            ("m001", "market-1", kickoff),
            ("m002", "market-2", kickoff + timedelta(minutes=30)),
        ),
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)

    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(created.workflow_id, now=NOW)  # persists both rows
    workflow_id = created.workflow_id

    # The dispatcher claims market-1 and drives it to its own terminal
    # completed outcome (approve_trade report with auto disabled).
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    candidate_key = service.candidate_key_for_market(workflow_id, "market-1")
    for _ in range(5):  # bounded research ladder
        result = service.resume(
            workflow_id,
            now=scheduled_for,
            candidate_key=candidate_key,
            background=True,
        )
        if result.required_action != "research_t2":
            break
        _write_research(actions, candidate_key, phase="T2")
    action, reason = t2_occurrence_outcome(
        operations, workflow_id=workflow_id, market_id="market-1"
    )
    assert action == "stop"
    assert reason
    assert not reason.startswith("wait_t2")

    # Sibling still pending: the terminal signal is candidate-scoped.
    sibling = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE scope_key = 'market-2'"
    ).fetchone()
    assert sibling["status"] == "scheduled"

    # R4: the production command carries the handoff claim token; this
    # worker legitimately owns the claim it was handed.
    from test_automation import _claim_token_of

    token = _claim_token_of(tick)

    # Real app payload: the dispatcher Agent consumes exactly this.
    app = CodexTraderApp(
        config_path=_cli_minimal_config(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
    )
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    assert payload["session_action"] == "stop"
    assert payload["continue_dispatch"] is False
    session_reason = str(payload["session_reason"])
    assert session_reason
    assert not session_reason.startswith("wait_t2")
    assert "terminal" in session_reason or session_reason == reason

    storage.close()


def _cli_minimal_config(tmp_path):
    path = tmp_path / "cli-config.toml"
    path.write_text(
        """
        [risk]
        per_match_fraction = "0.02"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "manual"
        strategy_mode = "conservative"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    return path


def test_issue54_schema_invalid_staging_keeps_candidate_resumable(tmp_path):
    """Issue #77 R3: a parseable-but-schema-invalid staging artifact must
    keep the candidate in the real ``scan_batch_view`` remaining/batch
    keys (never completed_keys), so the next occurrence resumes it."""
    from trader.delegation import (
        discard_staged_research,
        research_staging_path,
    )

    service, actions, operations, storage = _issue54_service(tmp_path)
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )

    # m001 completes normally (valid artifact on authoritative path).
    _write_research(actions, "m001")

    # m002: schema-invalid staging exists, authoritative path empty.
    staging = research_staging_path(actions.run_dir / "research", "m002")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(
        json.dumps({"market_id": "wrong-market"}), encoding="utf-8"
    )

    view = service.scan_batch_view(created.workflow_id, now=NOW)
    assert view is not None
    assert "m001" in view.completed_keys
    assert "m002" not in view.completed_keys
    assert "m002" in view.remaining_keys
    assert "m002" in view.batch_keys

    # Discard the invalid staging: final path still absent, next
    # occurrence still sees m002 unfinished.
    discard_staged_research(staging)
    assert not staging.exists()
    assert not (actions.run_dir / "research" / "m002.json").exists()
    resumed_view = service.scan_batch_view(created.workflow_id, now=NOW)
    assert "m002" not in resumed_view.completed_keys
    assert "m002" in resumed_view.batch_keys
    storage.close()


# ── Issue #589: stale-with-evidence bulk retire ──


def _issue589_service(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs", candidates=())
    service = DailyOperationsService(operations, actions)
    return storage, operations, actions, service


def _issue589_stale_workflow(operations, workflow_id, *, status, stage, updated_at):
    operations.create_workflow(workflow_id, WorkflowSource.AUTOMATION, NOW)
    if isinstance(updated_at, str):
        updated_at = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
    _issue57_forge_state(
        operations, workflow_id, status=status, stage=stage, updated_at=updated_at
    )


def _issue589_insert_evidence_approval(storage, workflow_id, *, status):
    with storage.transaction() as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES ('market-1','event-1','epl','match','2026-07-20T00:00:00Z',
                      '90 minutes',1,0,'{}')
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES ('r-issue589','market-1','T2','2026-07-20T00:00:00Z','{}')
            """
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json
            ) VALUES ('strategy-issue589','r-issue589','market-1','conservative',0,
                      'executed','2026-07-21T00:00:00Z','{}')
            """
        )
        conn.execute(
            """
            INSERT INTO execution_approvals(
                workflow_id, strategy_id, fingerprint, phrase, status,
                approved_at
            ) VALUES (?, 'strategy-issue589', ?, 'approve the current strategy',
                      ?, ?)
            """,
            (
                workflow_id,
                "a" * 64,
                status,
                NOW.isoformat().replace("+00:00", "Z"),
            ),
        )



def test_issue589_stale_with_evidence_workflow_is_bulk_retired(tmp_path):
    """Requirement 1: a TTL-overdue non-terminal workflow carrying
    consumed/invalidated execution evidence is bulk-retired to
    COMPLETED with the bulk-marked terminal reason and audit evidence."""
    storage, operations, actions, service = _issue589_service(tmp_path)
    stale_stamp = (NOW - timedelta(days=10)).isoformat().replace("+00:00", "Z")
    stale_id = "wf-issue589-stale"
    _issue589_stale_workflow(
        operations, stale_id,
        status="waiting", stage="awaiting_trade_approval",
        updated_at=stale_stamp,
    )
    _issue589_insert_evidence_approval(storage, stale_id, status="consumed")

    late = NOW + timedelta(days=3)
    dry = service.retire_stale_with_evidence(late, dry_run=True)
    assert [p.workflow_id for p in dry.proposals] == [stale_id]
    assert dry.applied == ()
    assert dry.proposals[0].terminal_reason == (
        "workflow_retired_stale_with_evidence_bulk"
    )
    assert dry.proposals[0].evidence["execution_evidence_statuses"] == [
        "consumed"
    ]
    assert dry.proposals[0].evidence["bulk_marker"] == (
        "issue589_stale_with_evidence_bulk"
    )
    # Dry-run mutates nothing.
    assert operations.load_workflow(stale_id).status is WorkflowStatus.WAITING

    applied = service.retire_stale_with_evidence(late)
    assert [p.workflow_id for p in applied.applied] == [stale_id]
    persisted = operations.load_workflow(stale_id)
    assert persisted.status is WorkflowStatus.COMPLETED
    assert persisted.stage is WorkflowStage.COMPLETED
    assert persisted.pending_action is None
    closures = _issue57_audit_events(storage, "workflow_lifecycle_closed")
    assert len(closures) == 1
    payload = json.loads(str(closures[0]["payload_json"]))
    assert payload["terminal_reason"] == (
        "workflow_retired_stale_with_evidence_bulk"
    )
    assert payload["bulk_retire"] is True
    assert payload["evidence"]["approval_statuses"] == ["consumed"]
    storage.close()


def test_issue589_recently_active_row_is_never_bulk_retired(tmp_path):
    """Requirement 2 (hard guard): a workflow updated within the last
    7 days is skipped even when it carries execution evidence; exactly
    at the guard boundary it becomes eligible."""
    storage, operations, actions, service = _issue589_service(tmp_path)
    recent_id = "wf-issue589-recent"
    _issue589_stale_workflow(
        operations, recent_id,
        status="active", stage="awaiting_trade_approval",
        updated_at=(NOW - timedelta(days=6)).isoformat().replace("+00:00", "Z"),
    )
    _issue589_insert_evidence_approval(storage, recent_id, status="consumed")

    report = service.retire_stale_with_evidence(NOW)
    assert report.proposals == ()
    assert report.applied == ()
    assert [skip.reason for skip in report.skipped] == [
        "workflow_recently_active"
    ]
    assert operations.load_workflow(recent_id).status is WorkflowStatus.ACTIVE

    # Boundary: exactly guard_seconds old becomes eligible.
    boundary_id = "wf-issue589-boundary"
    boundary_stamp = (NOW - timedelta(days=7)).isoformat().replace(
        "+00:00", "Z"
    )
    _issue589_stale_workflow(
        operations, boundary_id,
        status="waiting", stage="awaiting_trade_approval",
        updated_at=boundary_stamp,
    )
    _issue589_insert_evidence_approval(storage, boundary_id, status="invalidated")
    report = service.retire_stale_with_evidence(NOW)
    assert [p.workflow_id for p in report.applied] == [boundary_id]
    assert (
        operations.load_workflow(boundary_id).status is WorkflowStatus.COMPLETED
    )
    storage.close()



def test_issue589_bulk_retire_is_idempotent_and_reports_stats_impact(tmp_path):
    """Requirement 3+4: repeated apply never double-lands audit rows, and
    the report carries the before/after statistics denominator summary."""
    storage, operations, actions, service = _issue589_service(tmp_path)
    stale_stamp = (NOW - timedelta(days=9)).isoformat().replace("+00:00", "Z")
    a_id = "wf-issue589-idem-a"
    b_id = "wf-issue589-idem-b"
    for wf in (a_id, b_id):
        _issue589_stale_workflow(
            operations, wf,
            status="waiting", stage="awaiting_trade_approval",
            updated_at=stale_stamp,
        )
        _issue589_insert_evidence_approval(storage, wf, status="consumed")

    late = NOW + timedelta(days=1)
    first = service.retire_stale_with_evidence(late)
    assert [p.workflow_id for p in first.applied] == [a_id, b_id]
    assert first.stats_impact["non_terminal_before"] == 2
    assert first.stats_impact["non_terminal_after"] == 0
    assert first.stats_impact["retired_count"] == 2
    assert len(_issue57_audit_events(storage, "workflow_lifecycle_closed")) == 2

    # Re-run: nothing left to do, no duplicate audit rows.
    repeat = service.retire_stale_with_evidence(late)
    assert repeat.proposals == ()
    assert repeat.applied == ()
    assert repeat.stats_impact["non_terminal_before"] == 0
    assert repeat.stats_impact["non_terminal_after"] == 0
    assert len(_issue57_audit_events(storage, "workflow_lifecycle_closed")) == 2
    storage.close()


def test_issue589_no_evidence_and_normal_active_rows_are_untouched(tmp_path):
    """Requirement 2: rows WITHOUT consumed/invalidated evidence (bare
    'approved' or no approvals at all) are never closed by the bulk
    pass; they stay owned by the ordinary #57 reconcile path."""
    storage, operations, actions, service = _issue589_service(tmp_path)
    stale_stamp = (NOW - timedelta(days=10)).isoformat().replace("+00:00", "Z")
    approved_only_id = "wf-issue589-approved-only"
    _issue589_stale_workflow(
        operations, approved_only_id,
        status="waiting", stage="awaiting_trade_approval",
        updated_at=stale_stamp,
    )
    _issue589_insert_evidence_approval(
        storage, approved_only_id, status="approved"
    )
    plain_stale_id = "wf-issue589-plain"
    _issue589_stale_workflow(
        operations, plain_stale_id,
        status="blocked", stage="syncing", updated_at=stale_stamp,
    )

    late = NOW + timedelta(days=1)
    report = service.retire_stale_with_evidence(late)
    assert report.proposals == ()
    assert report.applied == ()
    assert report.skipped == ()
    assert (
        operations.load_workflow(approved_only_id).status
        is WorkflowStatus.WAITING
    )
    assert operations.load_workflow(plain_stale_id).status is (
        WorkflowStatus.BLOCKED
    )
    assert _issue57_audit_events(storage, "workflow_lifecycle_closed") == []
    storage.close()
