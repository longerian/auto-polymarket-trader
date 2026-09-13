"""Issue #198 regression suite: claim-token persistence across the
multi-stage T-2 worker loop.

Production incidents (2026-09-12 m015, 2026-09-13 m022): the cron
worker deep in the research -> rerun -> auto-execute ladder lost the
ORIGINAL t2-dispatch claim token and called daily-auto-execute
tokenless, tripping the #127 R4 fence
(`claim ownership lost before auto execution`) on a candidate THIS
worker still owned.

Root cause: nothing in the machine-readable payload carried the token
between ladder steps — the claim command embeds it, but the directive
prompt's daily-run template and the auto_tail fallback command are
tokenless, so a worker rerunning "the command from the prompt"
(the #54 k3 producer path explicitly says "rerun the original
candidate-scoped daily-run command from this directive") drops the
token.

Fix under test (structural relay, fence unchanged):
1. every candidate-scoped automation daily-run payload echoes
   `claim_token` + a `rerun_command` embedding it;
2. the fence blockers are distinguishable (`claim_token_missing` vs
   `claim_token_superseded`) and actionable (name the durable run id,
   point back to the claim command);
3. the #127 R3/R4 stale-replay fence still fails closed.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

import trader.cli as cli
from trader.automation import automation_run_id, dispatch_due_t2_work
from trader.auto_execution import (
    AutoDecisionStatus,
    AutoExecutionResult,
    AutoPolicyDecision,
)
from trader.cli import CodexTraderApp
from trader.models import ExecutionMode
from trader.operations import DailyOperationsService
from trader.operations_models import WorkflowSource
from trader.operations_storage import OperationsStorage
from trader.storage import Storage
from test_automation import _auto_enabled_config
from test_end_to_end import FakeApprovalService
from test_operations import HardenedFakeActions, _write_research

NOW = datetime(2026, 9, 12, 12, 0, tzinfo=UTC)


def _hermetic_env(monkeypatch):
    monkeypatch.setenv("POLYMARKET_PRIVATE_KEY", "11" * 32)
    monkeypatch.setenv(
        "POLYMARKET_FUNDER_ADDRESS",
        "0x0000000000000000000000000000000000000001",
    )
    monkeypatch.setenv("POLYMARKET_SIGNATURE_TYPE", "0")


def _claim_token_of(tick):
    return tick.claimed[0].command.split("--claim-token ", 1)[1].split()[0]


def _harness(tmp_path, *, auto_execute=True):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=(("m001", "market-1", kickoff),),
    )
    service = DailyOperationsService(operations, actions, auto_execute=auto_execute)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    service.resume(workflow_id, now=NOW)
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    token = _claim_token_of(tick)
    approval = FakeApprovalService()
    app = CodexTraderApp(
        config_path=_auto_enabled_config(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        approval_builder=lambda _app: approval,
        wall_clock=lambda: scheduled_for,
    )
    app.config.trading.mode = ExecutionMode.AUTO
    app.config.auto_trading.enabled = True
    return {
        "storage": storage,
        "operations": operations,
        "service": service,
        "actions": actions,
        "workflow_id": workflow_id,
        "scheduled_for": scheduled_for,
        "claim_token": token,
        "app": app,
    }


def _fake_auto_execution_service(monkeypatch, app, *, sentinel=None):
    decision = AutoPolicyDecision(
        status=AutoDecisionStatus.ELIGIBLE,
        reasons=(),
        max_loss=Decimal("1"),
        max_loss_fraction=Decimal("0.01"),
        automatic_limit=Decimal("1"),
        hard_limit=Decimal("2"),
        daily_used=Decimal("0"),
        daily_limit=Decimal("3"),
        unresolved_used=Decimal("0"),
        unresolved_limit=Decimal("3"),
        orders_today=0,
    )

    class FakeAutoExecutionService:
        def __init__(self, *_args):
            pass

        def execute(self, workflow_id, strategy_id, *, preflight_at, now):
            if sentinel is not None:
                sentinel.append((workflow_id, strategy_id))
            return AutoExecutionResult(
                decision=decision,
                snapshot=SimpleNamespace(fingerprint="f" * 64),
                remote_order_id="remote-198",
                remote_status="live",
            )

    monkeypatch.setattr(cli, "AutoExecutionService", FakeAutoExecutionService)
    monkeypatch.setattr(app, "sync", lambda: "synced open_orders=0")


def test_issue198_token_survives_rerun_loop_via_payload_commands(
    tmp_path, monkeypatch
):
    """(i) Structural relay: EVERY candidate-scoped automation daily-run
    payload (research ladder steps AND the approve_trade step) echoes
    claim_token + rerun_command embedding the ORIGINAL token; the
    approve_trade payload's auto_execute_command embeds the same token;
    and a daily-auto-execute driven purely by those payload commands
    passes the R4 fence and submits cleanly (no ownership loss)."""
    _hermetic_env(monkeypatch)
    h = _harness(tmp_path)
    storage, service, app = h["storage"], h["service"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"
    token = h["claim_token"]

    # The worker loop ONLY consumes payload commands: each rerun uses
    # the token extracted from the previous payload's rerun_command —
    # never memory, never the tokenless directive prompt template.
    carried_token = token
    saw_research_step = False
    final_payload = None
    for _ in range(6):
        payload = app.daily_run(
            workflow_id=workflow_id,
            source="automation",
            hours=48,
            remote_writes_allowed=False,
            market_id=market_id,
            claim_token=carried_token,
        )
        assert payload["claim_token"] == carried_token
        assert payload["rerun_command"].startswith("python trader.py daily-run ")
        assert f"--claim-token {carried_token}" in payload["rerun_command"]
        if payload["required_action"] == "research_t2":
            saw_research_step = True
            candidate_key = service.candidate_key_for_market(
                workflow_id, market_id
            )
            _write_research(h["actions"], candidate_key, phase="T2")
            # simulate the worker re-reading the command from the payload
            carried_token = (
                payload["rerun_command"].split("--claim-token ", 1)[1].split()[0]
            )
            continue
        final_payload = payload
        break
    assert final_payload is not None
    assert saw_research_step
    assert final_payload["required_action"] == "approve_trade"
    assert final_payload["auto_execute_command"].startswith(
        "python trader.py daily-auto-execute "
    )
    assert f"--claim-token {carried_token}" in final_payload["auto_execute_command"]

    # The auto-execute tail driven by the payload command passes the
    # fence THIS worker still owns — the m015/m022 regression.
    _fake_auto_execution_service(monkeypatch, app)
    result = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id=market_id,
        claim_token=carried_token,
    )
    assert result.get("session_reason") != "claim_ownership_lost"
    assert result["remote_order_id"] == "remote-198"
    storage.close()


def test_issue198_tokenless_rerun_fails_closed_distinguishable(tmp_path):
    """(ii) A tokenless daily-run rerun (worker reconstructed the
    command from the tokenless prompt template) is fenced at entry:
    fail-closed stop with a DISTINGUISHABLE, actionable blocker
    (claim_token_missing), and a tokenless daily-auto-execute at the
    approve_trade step is likewise fenced with claim_token_missing and
    the durable run id named — zero remote writes."""
    h = _harness(tmp_path)
    storage, service, app = h["storage"], h["service"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=None,
    )
    assert payload["session_action"] == "stop"
    assert payload["continue_dispatch"] is False
    assert payload["session_reason"] == "claim_ownership_lost"
    assert payload["blocker_code"] == "claim_token_missing"
    assert "claim_token" not in payload
    assert "rerun_command" not in payload

    # Drive the ladder to approve_trade via the service (bypassing the
    # fenced CLI path), then replay the m015/m022 failure mode: the
    # worker calls daily-auto-execute WITHOUT a token.
    candidate_key = service.candidate_key_for_market(workflow_id, market_id)
    gated = None
    for _ in range(5):
        gated = service.resume(
            workflow_id,
            now=h["scheduled_for"],
            candidate_key=candidate_key,
            background=True,
        )
        if gated.required_action != "research_t2":
            break
        _write_research(h["actions"], candidate_key, phase="T2")
    assert gated.required_action == "approve_trade"

    directive = service._t2_directive(workflow_id, candidate_key)
    run_id = automation_run_id(directive)

    result = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id=market_id,
        claim_token=None,
    )
    assert result["status"] == "no_action"
    assert result["session_reason"] == "claim_ownership_lost"
    assert result["blocker_code"] == "claim_token_missing"
    assert result["remote_writes_allowed"] is False
    assert len(result["blockers"]) == 1
    assert run_id in result["blockers"][0]
    assert "--claim-token" in result["blockers"][0]
    # the durable row is untouched by the fenced call
    row = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE id = ?", (run_id,)
    ).fetchone()
    assert row["status"] == "running"
    storage.close()


def test_issue198_stale_token_replay_fenced_superseded(tmp_path):
    """(iii) The #127 R4 stale-replay fence is intact and now
    distinguishable: after a newer dispatcher tick reclaimed the row
    (lease expiry -> requeue -> re-claim), the ORIGINAL worker's token
    is rejected with claim_token_superseded at BOTH daily-run and
    daily-auto-execute, and the real execution seam is never invoked."""
    h = _harness(tmp_path)
    storage, operations, service, app = (
        h["storage"],
        h["operations"],
        h["service"],
        h["app"],
    )
    workflow_id, market_id = h["workflow_id"], "market-1"
    stale_token = h["claim_token"]

    # lease expiry -> reconcile requeues -> next tick reclaims with a
    # NEW claim stamp: the original worker is now stale.
    later = h["scheduled_for"] + timedelta(minutes=70)
    reclaim = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in reclaim.claimed] == ["market-1"]
    assert _claim_token_of(reclaim) != stale_token

    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=stale_token,
    )
    assert payload["session_reason"] == "claim_ownership_lost"
    assert payload["blocker_code"] == "claim_token_superseded"

    result = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id=market_id,
        claim_token=stale_token,
    )
    assert result["session_reason"] == "claim_ownership_lost"
    assert result["blocker_code"] == "claim_token_superseded"
    assert result["remote_writes_allowed"] is False
    storage.close()


def test_issue198_budget_deferred_payload_has_no_runnable_rerun(
    tmp_path, monkeypatch
):
    """Review P2 + P3-2 (#198): the budget_deferred early-exit RELEASED
    this worker's claim lease, so the token is expired from that
    instant. The deferred payload must still echo claim_token (for the
    audit trail) but must NOT carry a runnable rerun_command — instead
    it states "do not rerun; the next tick reclaims". A blind replay
    of the stale token is correctly fenced (P3-1 wording covers the
    requeued-lease-release cause)."""
    _hermetic_env(monkeypatch)
    h = _harness(tmp_path)
    storage, operations, app = h["storage"], h["operations"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"
    token = h["claim_token"]

    # Burn the tick budget past the heavy-research start threshold
    # (900s budget; 830s elapsed leaves 70s < 720s + 120s reserve)
    # while the next action is still heavy research.
    app._wall_clock = lambda: h["scheduled_for"] + timedelta(seconds=830)
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=token,
    )
    assert payload["session_action"] == "stop"
    assert payload["continue_dispatch"] is False
    assert payload["session_reason"] == "budget_deferred"
    # claim_token is still echoed for traceability ...
    assert payload["claim_token"] == token
    # ... but NO runnable rerun command survives on this path.
    assert payload["rerun_command"] is None
    assert len(payload["blockers"]) == 1
    blocker = payload["blockers"][0].lower()
    assert "do not rerun" in blocker
    assert "next" in blocker and "tick" in blocker

    # The durable row was requeued with the lease released.
    row = storage.conn.execute(
        """
        SELECT status, claimed_at FROM automation_runs
        WHERE kind = 't2' AND workflow_id = ? AND scope_key = ?
        """,
        (workflow_id, market_id),
    ).fetchone()
    assert row["status"] == "scheduled"
    assert row["claimed_at"] is None

    # A blind replay of the (now expired) token is correctly fenced —
    # and the superseded blocker wording covers the requeued-release
    # cause (P3-1), staying distinct from claim_token_missing.
    replay = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=token,
    )
    assert replay["session_reason"] == "claim_ownership_lost"
    assert replay["blocker_code"] == "claim_token_superseded"
    assert "requeue" in replay["blockers"][0].lower()
    storage.close()


def test_issue198_auto_tail_tokenless_fallback_scoped_to_non_durable_flows():
    """Review P3-3 (#198): the build_t2_directive auto_tail points
    every re-invocation at the payload's rerun_command, and the
    tokenless daily-auto-execute fallback appears ONLY as a scoped
    command restricted to flows without a durable T-2 occurrence —
    never as a general-purpose recovery command against the ladder."""
    from trader.automation import build_t2_directive

    directive = build_t2_directive(
        "wf-198",
        "market-198",
        datetime(2026, 9, 12, 16, 0, tzinfo=UTC),
        auto_execute=True,
    )
    prompt = directive.prompt

    # Every ladder re-invocation goes through the payload's embedded
    # tokened rerun_command, never a prompt-reconstructed command.
    assert "use that exact `rerun_command`" in prompt
    assert "never a command reconstructed from this prompt" in prompt

    # The tokenless fallback command exists but is scoped: it is only
    # valid for flows WITHOUT a durable T-2 occurrence, and any use
    # against a durable occurrence is explicitly called out as fenced.
    fallback = (
        "python trader.py daily-auto-execute --workflow wf-198 "
        "--market market-198 --json"
    )
    assert fallback in prompt
    scoped = prompt.split(fallback, 1)[1]
    assert "only valid for a flow without a durable T-2 occurrence" in scoped
    assert "against a durable occurrence it is fenced" in scoped
    assert "never drop or re-derive the token" in prompt
