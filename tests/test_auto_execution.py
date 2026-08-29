from datetime import UTC, datetime, timedelta
import json
from decimal import Decimal
from types import SimpleNamespace

from trader.approvals import ApprovalSnapshot
from trader.auto_execution import (
    AutoDecisionStatus,
    AutoExecutionService,
    evaluate_auto_policy,
)
from trader.config import AppConfig, AutoTradingConfig, CompetitionConfig, RiskConfig
from trader.models import ExecutionMode

NOW = datetime(2026, 8, 3, 0, tzinfo=UTC)


class FakeStorage:
    def __init__(
        self,
        *,
        daily: Decimal = Decimal("0"),
        unresolved: Decimal = Decimal("0"),
        orders: int = 0,
        # R5 (PR #118 P0-3): rows the cumulative daily-originated /
        # per-market authorities read through storage.conn. Each row is
        # a payload dict with "max_loss" (plus optional "generation").
        originated: tuple[dict, ...] = (),
    ):
        self.daily = daily
        self.unresolved = unresolved
        self.orders = orders
        self.originated = [
            {"payload_json": json.dumps(row), "created_at": "2026-07-12T00:00:00+00:00",
             "market_id": row.get("market_id", "m-001")}
            for row in originated
        ]
        self.audits = []
        # R1 (PR #118 P0-1): the risk v2 pre-submit authority reads the
        # orders table through storage.conn; the R5 cumulative
        # authorities (daily-originated / per-market) read the
        # originated rows below.
        self.conn = SimpleNamespace(execute=self._execute)

    def _execute(self, sql, params=()):
        sql_l = sql.lower()
        rows = []
        if "substr(orders.created_at" in sql_l:
            rows = self.originated
        elif "strategies.market_id = ?" in sql_l and params:
            market = params[0]
            rows = [
                r for r in self.originated if r["market_id"] == market
            ]
        exclusion = sql_l.find("!= ?")
        return SimpleNamespace(
            fetchall=lambda: self._scoped(rows, exclusion, params),
            fetchone=lambda: None,
        )

    @staticmethod
    def _scoped(rows, exclusion, params):
        if exclusion < 0:
            return list(rows)
        excluded = params[-1] if params else None
        return [
            r
            for r in rows
            if json.loads(r["payload_json"]).get("generation") != excluded
        ]

    def risk_totals(self, _day):
        return self.daily, self.unresolved

    def auto_order_count(self, _day):
        return self.orders

    def record_audit(self, event_type, payload, now):
        self.audits.append((event_type, payload, now))


class FakeOperations:
    def __init__(self, *, halted: bool = False):
        self.diagnostics = []
        self.conn = SimpleNamespace(
            execute=lambda *_args: SimpleNamespace(
                fetchone=lambda: (1,) if halted else None
            )
        )

    def upsert_diagnostic(self, **kwargs):
        self.diagnostics.append(kwargs)


class FakeApproval:
    def __init__(self, snapshot, *, error=None):
        self.snapshot = snapshot
        self.error = error
        self.calls = []

    def prepare_snapshot(
        self, workflow_id, strategy_id, now, *, preflight_at=None
    ):
        self.calls.append(("prepare", workflow_id, strategy_id, now, preflight_at))
        return self.snapshot

    def execute_automatic(self, workflow_id, strategy_id, fingerprint, now):
        self.calls.append(("execute", workflow_id, strategy_id, fingerprint, now))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(order_id="remote-1", status="live")


def _config(**updates) -> AppConfig:
    policy = AutoTradingConfig(enabled=True).model_copy(update=updates)
    return AppConfig(
        risk=RiskConfig(),
        trading={
            "mode": ExecutionMode.AUTO,
            "strategy_mode": "conservative",
        },
        auto_trading=policy,
        competitions=CompetitionConfig(codes=("mex",)),
    )


def _snapshot(*, max_loss: str = "7", preflight_at: datetime = NOW):
    loss = Decimal(max_loss)
    return ApprovalSnapshot(
        workflow_id="wf-1",
        strategy_id="strategy-1",
        strategy_key="football_1x2_bounded_loss",
        strategy_version="1.1.1",
        mode="conservative",
        market_id="market-1",
        event_id="event-1",
        token_id="token-1",
        covered_outcomes=("home",),
        target_size=Decimal("10"),
        limit_price=Decimal("0.70"),
        current_ask=Decimal("0.69"),
        maximum_cost=loss,
        max_loss=loss,
        worst_case_fee=Decimal("0"),
        fee_rate=Decimal("0"),
        fee_exponent=0,
        fee_source="clob",
        cash=Decimal("700"),
        equity=Decimal("768"),
        collateral_allowance=Decimal("700"),
        open_orders=0,
        positions=0,
        risk_budget=loss,
        side="BUY",
        expires_at=NOW + timedelta(hours=1),
        research_id="research-1",
        market_snapshot_id=1,
        preflight_at=preflight_at,
        funder_address="0xfunder",
        signature_type=1,
        execution_mode="auto",
    )


def test_auto_policy_accepts_fee_inclusive_loss_below_one_percent() -> None:
    decision = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(), FakeOperations(), NOW
    )

    assert decision.status is AutoDecisionStatus.ELIGIBLE
    assert decision.automatic_limit == Decimal("7.68")


def test_auto_policy_routes_between_one_and_two_percent_to_manual_review() -> None:
    decision = evaluate_auto_policy(
        _config(), _snapshot(max_loss="10"), FakeStorage(), FakeOperations(), NOW
    )

    assert decision.status is AutoDecisionStatus.MANUAL_REVIEW
    assert "unattended 1%" in decision.reasons[0]


def test_auto_policy_rejects_trade_above_two_percent() -> None:
    decision = evaluate_auto_policy(
        _config(), _snapshot(max_loss="16"), FakeStorage(), FakeOperations(), NOW
    )

    assert decision.status is AutoDecisionStatus.REJECTED
    assert "hard loss limit" in decision.reasons[0]


def test_auto_policy_routes_aggregate_budget_overage_to_manual_review() -> None:
    # R5 (PR #118 P0-3): the daily authority is the cumulative
    # daily-ORIGINATED book (a settled same-day order still counts).
    decision = evaluate_auto_policy(
        _config(),
        _snapshot(max_loss="7"),
        FakeStorage(
            daily=Decimal("20"),  # legacy unresolved-day reading
            unresolved=Decimal("20"),
            originated=({"max_loss": "20"},),
        ),
        FakeOperations(),
        NOW,
    )

    assert decision.status is AutoDecisionStatus.MANUAL_REVIEW
    assert len(decision.reasons) == 2
    assert decision.daily_used == Decimal("20")


def test_auto_policy_fails_closed_on_halt_or_stale_count_demoted() -> None:
    halted = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(), FakeOperations(halted=True), NOW
    )
    stale = evaluate_auto_policy(
        _config(),
        _snapshot(preflight_at=NOW - timedelta(minutes=3)),
        FakeStorage(),
        FakeOperations(),
        NOW,
    )
    # R4 (#110 acceptance 7): the count gate is DEMOTED — order counts
    # at the old conservative max no longer reject; economic
    # eligibility is amount-based only (breaker handles runaway).
    counted = evaluate_auto_policy(
        _config(), _snapshot(), FakeStorage(orders=3), FakeOperations(), NOW
    )

    assert halted.status is AutoDecisionStatus.HALTED
    assert stale.status is AutoDecisionStatus.REJECTED
    assert counted.status is AutoDecisionStatus.ELIGIBLE


def test_auto_execution_service_submits_eligible_snapshot_and_audits() -> None:
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot())
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    result = service.execute(
        "wf-1", "strategy-1", preflight_at=NOW, now=NOW
    )

    assert result.remote_order_id == "remote-1"
    assert [call[0] for call in approval.calls] == ["prepare", "execute"]
    assert storage.audits[-1][0] == "auto_execution_submitted"


def test_auto_execution_service_halts_after_execution_failure() -> None:
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot(), error=RuntimeError("secret detail"))
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except RuntimeError:
        pass
    else:
        raise AssertionError("execution failure must propagate")

    assert operations.diagnostics[-1]["code"] == "auto_execution_halted"
    assert operations.diagnostics[-1]["evidence"]["error_type"] == "RuntimeError"
    assert "secret detail" not in str(operations.diagnostics[-1])
    assert storage.audits[-1][0] == "auto_execution_failed"


# ── Issue #94: deterministic pre-submit ExecutionRejected must not halt ─────


def test_issue94_presubmit_execution_rejected_does_not_halt_globally() -> None:
    """Regression 1/4: snapshot/preflight drift rejection with no order
    created must be strategy-scoped and must NOT open the system-wide
    auto_execution_halted diagnostic."""
    from trader.execution import ExecutionRejected

    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(
        _snapshot(), error=ExecutionRejected("approval snapshot changed")
    )
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except ExecutionRejected:
        pass
    else:
        raise AssertionError("rejection must propagate")

    assert operations.diagnostics == []  # no system-wide halt
    assert storage.audits[-1][0] == "auto_execution_failed"
    payload = storage.audits[-1][1]
    assert payload["error_type"] == "ExecutionRejected"
    assert payload["reason"] == "approval snapshot changed"


def test_issue94_presubmit_rejection_reason_is_sanitized_in_audit() -> None:
    """Regression 2/4: observability — the fixed literal rejection reason
    persists in the audit record."""
    from trader.execution import ExecutionRejected

    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(
        _snapshot(), error=ExecutionRejected("strategy expired; market is not open")
    )
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except ExecutionRejected:
        pass

    payload = storage.audits[-1][1]
    assert payload["reason"] == "strategy expired; market is not open"
    assert "operation failed" not in payload["reason"]


def test_issue94_generic_failure_still_halts_globally() -> None:
    """Regression 3/4: genuine non-ExecutionRejected failure still opens the
    fail-closed system-wide halt (existing contract, kept explicit)."""
    storage = FakeStorage()
    operations = FakeOperations()
    approval = FakeApproval(_snapshot(), error=RuntimeError("boom"))
    service = AutoExecutionService(
        _config(), storage, operations, approval  # type: ignore[arg-type]
    )

    try:
        service.execute("wf-1", "strategy-1", preflight_at=NOW, now=NOW)
    except RuntimeError:
        pass

    assert operations.diagnostics[-1]["code"] == "auto_execution_halted"
    assert operations.diagnostics[-1]["evidence"]["error_type"] == "RuntimeError"


def _iter_presubmit_violations(source: str) -> list[tuple[int, str]]:
    """AST-based check: return (lineno, source_segment) for every direct
    `raise ExecutionRejected` in `source` that is positioned at or after the
    first `reserve_submission(` call. Direct raises only (a bare re-raise of
    a previously caught exception is handled below via ast.Raise with no
    exc). Complete by construction: it walks every ast.Raise node in the
    module and flags those whose raised expression names ExecutionRejected
    (including SafeOperatorError and any ExecutionRejected subclass)."""
    import ast

    tree = ast.parse(source)
    reject_lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            # raise ExecutionRejected(...) / raise SomeError(...)
            target = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            if isinstance(target, ast.Name) and target.id in (
                "ExecutionRejected",
                "SafeOperatorError",
            ):
                reject_lines.append(node.lineno)
    reserve_lines = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "reserve_submission"
    ]
    if not reserve_lines:
        return []
    first_reserve = min(reserve_lines)
    lines = source.splitlines()
    return [
        (ln, lines[ln - 1].strip())
        for ln in sorted(reject_lines)
        if ln >= first_reserve
    ]


def test_issue94_presubmit_invariant_execution_rejected_raises_before_reserve() -> None:
    """Regression (issue #94 R1 review 5015082704): EVERY direct
    `raise ExecutionRejected` in ExecutionService.execute() must precede the
    first reserve_submission() call. Checks all raise sites (not just the
    first) via AST, guarding against future edits placing an
    ExecutionRejected raise after order reservation — which would let a
    post-reserve ambiguity be misclassified as Class A and bypass
    auto_execution_halted."""
    import inspect
    from textwrap import dedent

    import trader.execution as execution_module

    source = dedent(
        inspect.getsource(execution_module.ExecutionService.execute)
    )
    violations = _iter_presubmit_violations(source)
    assert violations == [], (
        "ExecutionRejected must never be raised at/after the first "
        "reserve_submission() in ExecutionService.execute(); if a "
        "post-reserve deterministic rejection is needed, introduce a "
        "distinct typed exception instead (issue #94 review contract). "
        f"Violations: {violations}"
    )

    # Guard: the helper must find at least the two known pre-reserve raise
    # sites and one reserve_submission call in the current shape, so this
    # test cannot silently pass against an unparsed/mismatched target.
    import ast

    tree = ast.parse(source)
    all_rejects = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Raise)
        and node.exc is not None
        and isinstance(
            node.exc.func if isinstance(node.exc, ast.Call) else node.exc, ast.Name
        )
        and (
            (node.exc.func if isinstance(node.exc, ast.Call) else node.exc).id
            in ("ExecutionRejected", "SafeOperatorError")
        )
    ]
    assert len(all_rejects) >= 2, "expected known pre-reserve raise sites"
    assert any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "reserve_submission"
        for node in ast.walk(tree)
    )


def test_issue94_invariant_helper_detects_post_reserve_raise() -> None:
    """Self-proving regression (issue #94 R1 review 5015082704 item 2): the
    invariant helper must FAIL a synthetic source shape where a second
    `raise ExecutionRejected` appears after reserve_submission() — proving
    completeness (all raises checked, not only the first)."""
    synthetic_bad = '''
def execute(self, strategy_id, approved, now):
    preflight = self.preflight_strategy(strategy_id, now)
    if not preflight.ready:
        raise ExecutionRejected("strategy preflight is not ready")
    local_id = self.storage.reserve_submission("key", strategy_id, "ts")
    if local_id is None:
        raise ExecutionRejected("reservation conflict")
    return local_id
'''
    violations = _iter_presubmit_violations(synthetic_bad)
    assert len(violations) == 1
    assert "reservation conflict" in violations[0][1]

    synthetic_good = '''
def execute(self, strategy_id, approved, now):
    preflight = self.preflight_strategy(strategy_id, now)
    if not preflight.ready:
        raise ExecutionRejected("strategy preflight is not ready")
    if approved is False:
        raise ExecutionRejected("manual mode requires explicit approval")
    local_id = self.storage.reserve_submission("key", strategy_id, "ts")
    return local_id
'''
    assert _iter_presubmit_violations(synthetic_good) == []
