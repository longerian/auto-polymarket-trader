"""Issue #130 + #132 regressions: candidate-terminal no_trade must
terminalize the durable T-2 row and clean up the workflow-level
required_action advertisement.

#130: a candidate that finalizes no_trade inside its T-2 window used to
loop its durable automation_runs row back to claimable ``scheduled``
work (via the completed+wait_t2 premature-completion re-arm), so both
dispatcher lanes reclaimed it every 15 minutes (claim_count 8-9) until
reconcile mislabeled the correct fail-closed decision ``missed``.
#132 (same root cause, read side): ``daily-run`` for that candidate
fell through to the workflow-level stage/pending_action and advertised
``approve_trade`` while ``daily-auto-execute`` correctly fail-closed
with ``not_at_approval_gate``.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest

from trader.automation import (
    claim_due_t2_work,
    reconcile_t2_occurrences,
    t2_occurrence_outcome,
)
from trader.operations import DailyOperationsService
from trader.operations_models import WorkflowSource
from trader.operations_storage import OperationsStorage
from trader.storage import Storage
from test_operations import NOW, HardenedFakeActions, _write_research

A_KICKOFF = NOW + timedelta(hours=4)
B_KICKOFF = NOW + timedelta(hours=5)
A_T2 = A_KICKOFF - timedelta(hours=2)
B_T2 = B_KICKOFF - timedelta(hours=2)


def _service(tmp_path, candidates):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = HardenedFakeActions(tmp_path / "runs", candidates=candidates)
    service = DailyOperationsService(operations, actions)
    return storage, operations, actions, service


def _row(operations, workflow_id, market_id):
    return operations.conn.execute(
        "SELECT * FROM automation_runs "
        "WHERE kind = 't2' AND workflow_id = ? AND scope_key = ?",
        (workflow_id, market_id),
    ).fetchone()


def _claim_token(operations, workflow_id, market_id):
    row = _row(operations, workflow_id, market_id)
    assert row is not None and row["claimed_at"] is not None
    return f"{row['id']}:{row['claimed_at']}"


def _drive_candidate_to_no_trade(service, actions, workflow_id, key, at):
    """Claim the durable row and run the candidate ladder to a
    finalized no_trade decision inside its T-2 window.

    Issue #132 R2 (review P0-1): the finalize-resume itself must return
    the candidate-scoped terminal view (required_action none) — never a
    workflow-level advertisement a sibling left on the shared row."""
    claim = claim_due_t2_work(service.operations, now=at)
    assert [job.market_id for job in claim.claimed] == [
        f"market-{key[-1]}"
    ]
    actions.recommend_t2 = False
    first = service.resume(
        workflow_id, now=at, candidate_key=key, background=True
    )
    assert first.required_action == "research_t2"
    _write_research(actions, key, phase="T2")
    result = service.resume(
        workflow_id,
        now=at + timedelta(minutes=5),
        candidate_key=key,
        background=True,
    )
    # P0-1: the view is correct at the FIRST finalize occurrence, no
    # matter what the siblings advertise at the workflow level.
    assert result.required_action == "none"
    assert result.candidate_terminal_no_trade is True
    assert any("no_trade" in blocker for blocker in result.blockers)
    return result

@pytest.mark.v3_characterization
def test_issue130_no_trade_candidate_terminalizes_row_and_stops_reclaim(
    tmp_path,
):
    """Mixed siblings: A finalizes no_trade inside its window → A's
    durable T-2 run is immediately terminal (completed +
    terminal_no_trade), never reclaimed, never mislabeled missed; sibling
    B keeps advancing its own ladder undisturbed."""
    storage, operations, actions, service = _service(
        tmp_path,
        (
            ("m001", "market-1", A_KICKOFF),
            ("m002", "market-2", B_KICKOFF),
        ),
    )
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    base = service.resume(workflow_id, now=NOW, background=True)
    assert base.required_action == "wait_t2"

    result = _drive_candidate_to_no_trade(
        service, actions, workflow_id, "m001", A_T2
    )
    # #132 R2 (P0-1): the candidate-scoped view is terminal at the
    # finalize occurrence itself — the review completed and maintains
    # no_trade, never the workflow-level wait/approval advertisement.
    assert result.required_action == "none"
    assert result.candidate_terminal_no_trade is True
    assert any("no_trade" in blocker for blocker in result.blockers)

    row = _row(operations, workflow_id, "market-1")
    assert row["status"] == "completed"
    finding = json.loads(str(row["finding_json"]))
    assert finding["reason"] == "terminal_no_trade"
    assert finding["required_action"] == "none"
    assert row["completed_at"] is not None
    assert int(row["claim_count"]) == 1

    action, reason = t2_occurrence_outcome(
        operations, workflow_id=workflow_id, market_id="market-1"
    )
    assert (action, reason) == ("stop", "terminal_no_trade")

    # Later dispatcher ticks (B not due yet) must not reclaim A.
    later = claim_due_t2_work(
        operations, now=A_T2 + timedelta(minutes=15)
    )
    assert later.claimed == ()
    assert int(_row(operations, workflow_id, "market-1")["claim_count"]) == 1

    # Missed reconcile past A's usable window must keep the correct
    # fail-closed decision terminal — never missed, no blocker opened.
    reconcile_t2_occurrences(operations, now=A_KICKOFF + timedelta(minutes=5))
    row = _row(operations, workflow_id, "market-1")
    assert row["status"] == "completed"
    assert json.loads(str(row["finding_json"]))["reason"] == "terminal_no_trade"
    blockers = operations.conn.execute(
        "SELECT COUNT(*) AS c FROM diagnostics "
        "WHERE code = 't2_recheck_missing' AND scope_type = 'automation_run' "
        "AND scope_id = ?",
        (str(row["id"]),),
    ).fetchone()
    assert int(blockers["c"]) == 0

    # Sibling B is untouched by A's terminal outcome and advances its
    # own research → recommend → approve_gate ladder normally.
    actions.recommend_t2 = True
    claim_b = claim_due_t2_work(operations, now=B_T2)
    assert [job.market_id for job in claim_b.claimed] == ["market-2"]
    first = service.resume(
        workflow_id, now=B_T2, candidate_key="m002", background=True
    )
    assert first.required_action == "research_t2"
    _write_research(actions, "m002", phase="T2")
    second = service.resume(
        workflow_id,
        now=B_T2 + timedelta(minutes=5),
        candidate_key="m002",
        background=True,
    )
    assert second.required_action == "approve_trade"
    assert actions.preflight_calls.get("m002") == 1
    assert actions.finalize_t2_calls["m001"] == 1
    storage.close()


def _approval_gate_state(tmp_path):
    """#132 m010 shape: sibling A recommended with a READY preflight
    (workflow WAITING at the approval gate advertising approve_trade),
    sibling B finalized no_trade under its current lineage, and B has
    no approval snapshot.

    Issue #132 R2 (review P0-1): B's finalize-resume itself must return
    the candidate-scoped terminal view — the workflow-level gate that
    sibling A justified stays on the shared row (A keeps approve_trade)
    but can no longer leak into B's own required_action."""
    storage, operations, actions, service = _service(
        tmp_path,
        (
            ("m001", "market-1", A_KICKOFF),
            ("m002", "market-2", B_KICKOFF),
        ),
    )
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(workflow_id, now=NOW, background=True)

    # A: recommend → preflight READY → approval gate advertisement.
    claim = claim_due_t2_work(operations, now=A_T2)
    assert [job.market_id for job in claim.claimed] == ["market-1"]
    service.resume(workflow_id, now=A_T2, candidate_key="m001", background=True)
    _write_research(actions, "m001", phase="T2")
    approved = service.resume(
        workflow_id,
        now=A_T2 + timedelta(minutes=5),
        candidate_key="m001",
        background=True,
    )
    assert approved.required_action == "approve_trade"

    # B: finalize no_trade inside its own window (durable row claimed).
    # P0-1: B's OWN finalize-resume returns B's terminal decision
    # (none + explicit signal) even though sibling A leaves the shared
    # workflow row WAITING at the approval gate, and B's durable row
    # terminalizes from the candidate-scoped finalize decision.
    result = _drive_candidate_to_no_trade(
        service, actions, workflow_id, "m002", B_T2
    )
    assert result.required_action == "none"
    row = _row(operations, workflow_id, "market-2")
    assert row["status"] == "completed"
    assert json.loads(str(row["finding_json"]))["reason"] == "terminal_no_trade"
    return storage, operations, actions, service, workflow_id


@pytest.mark.v3_characterization
def test_issue132_candidate_scoped_resume_reports_no_trade_not_approve(
    tmp_path,
):
    """At the shared approval gate, a candidate-scoped resume for the
    no_trade candidate reports the candidate's own terminal decision
    (none), never the sibling-driven workflow-level approve_trade."""
    storage, operations, actions, service, workflow_id = (
        _approval_gate_state(tmp_path)
    )
    at = B_T2 + timedelta(minutes=30)
    scoped = service.resume(workflow_id, now=at, candidate_key="m002")
    assert scoped.required_action == "none"
    assert scoped.candidate_terminal_no_trade is True
    assert scoped.approval_context is None

    # The recommended sibling keeps its own advertisement untouched.
    sibling = service.resume(workflow_id, now=at, candidate_key="m001")
    assert sibling.required_action == "approve_trade"
    storage.close()


def test_issue132_daily_run_and_auto_execute_agree_on_no_trade_candidate(
    tmp_path,
):
    """Gate consistency: for the same candidate the two commands must
    agree — daily-run must NOT advertise approve_trade while
    daily-auto-execute fail-closes with not_at_approval_gate."""
    from trader.cli import CodexTraderApp

    storage, operations, actions, service, workflow_id = (
        _approval_gate_state(tmp_path)
    )
    token = _claim_token(operations, workflow_id, "market-2")
    at = B_T2 + timedelta(minutes=30)

    config_path = tmp_path / "auto-config.toml"
    config_path.write_text(
        """
        [risk]
        per_match_fraction = "0.02"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "auto"
        strategy_mode = "conservative"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [auto_trading]
        enabled = true

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    app = CodexTraderApp(
        config_path=config_path,
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: at,
    )

    run_payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-2",
        claim_token=token,
    )
    # Pre-#132 this was the m010 symptom: approve_trade +
    # session_reason terminal_completed for a no_trade candidate.
    assert run_payload["required_action"] == "none"
    assert run_payload["session_reason"] == "terminal_no_trade"

    auto_payload = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id="market-2",
        claim_token=token,
    )
    assert auto_payload["session_reason"] == "not_at_approval_gate"
    # The two commands agree on the same candidate.
    assert auto_payload["required_action"] == run_payload["required_action"]

    # No approval snapshot exists for the no_trade candidate: the
    # auto-execute gate correctly fail-closed with zero submission.
    snapshots = operations.conn.execute(
        "SELECT COUNT(*) AS c FROM execution_approvals WHERE workflow_id = ?",
        (workflow_id,),
    ).fetchone()
    assert int(snapshots["c"]) == 0
    storage.close()


C_KICKOFF = NOW + timedelta(hours=7)
C_T2 = C_KICKOFF - timedelta(hours=2)


def _config_at(tmp_path, service, at):
    from trader.cli import CodexTraderApp

    config_path = tmp_path / "auto-config.toml"
    config_path.write_text(
        """
        [risk]
        per_match_fraction = "0.02"
        per_match_cap_usd = "5"
        daily_fraction = "0.05"
        daily_cap_usd = "25"
        unresolved_fraction = "0.10"
        unresolved_cap_usd = "50"

        [trading]
        mode = "auto"
        strategy_mode = "conservative"
        balanced_single_threshold = "0.60"
        t24_hours = 24
        t2_hours = 2

        [auto_trading]
        enabled = true

        [competitions]
        codes = ["epl"]
        """,
        encoding="utf-8",
    )
    return CodexTraderApp(
        config_path=config_path,
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: at,
    )


def test_issue132_r2_mixed_siblings_no_trade_candidate_view_is_own(
    tmp_path,
):
    """P0-1 mixed-sibling regression (three brothers): A recommends
    (READY/approve_trade), B finalizes no_trade, C is still T-2 pending.
    On B's exact finalize-resume and CLI daily-run: B returns its own
    terminal action (none), never emits auto_execute_command, and B's
    durable row stays completed and unclaimed; A keeps approve_trade; C
    remains normally claimable."""
    storage, operations, actions, service = _service(
        tmp_path,
        (
            ("m001", "market-1", A_KICKOFF),
            ("m002", "market-2", B_KICKOFF),
            ("m003", "market-3", C_KICKOFF),
        ),
    )
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    _write_research(actions, "m003")
    base = service.resume(workflow_id, now=NOW, background=True)
    assert base.required_action == "wait_t2"

    # A: recommend → READY preflight → workflow approval gate.
    claim = claim_due_t2_work(operations, now=A_T2)
    assert [job.market_id for job in claim.claimed] == ["market-1"]
    service.resume(
        workflow_id, now=A_T2, candidate_key="m001", background=True
    )
    _write_research(actions, "m001", phase="T2")
    approved = service.resume(
        workflow_id,
        now=A_T2 + timedelta(minutes=5),
        candidate_key="m001",
        background=True,
    )
    assert approved.required_action == "approve_trade"

    # B: finalize no_trade while A holds the workflow-level gate.
    finalize = _drive_candidate_to_no_trade(
        service, actions, workflow_id, "m002", B_T2
    )
    assert finalize.required_action == "none"
    assert finalize.candidate_terminal_no_trade is True

    # The exact CLI daily-run for B (the dispatcher command contract):
    # no approve_trade, no auto_execute_command handed to the Agent.
    token = _claim_token(operations, workflow_id, "market-2")
    at = B_T2 + timedelta(minutes=10)
    app = _config_at(tmp_path, service, at)
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-2",
        claim_token=token,
    )
    assert payload["required_action"] == "none"
    assert payload["session_reason"] == "terminal_no_trade"
    assert "auto_execute_command" not in payload

    # B's durable row: completed, terminal_no_trade, never reclaimed.
    row = _row(operations, workflow_id, "market-2")
    assert row["status"] == "completed"
    assert json.loads(str(row["finding_json"]))["reason"] == "terminal_no_trade"
    later = claim_due_t2_work(operations, now=at + timedelta(minutes=15))
    assert [job.market_id for job in later.claimed] == []
    assert int(_row(operations, workflow_id, "market-2")["claim_count"]) == 1

    # A keeps the workflow-level approval gate advertisement.
    sibling = service.resume(workflow_id, now=at, candidate_key="m001")
    assert sibling.required_action == "approve_trade"

    # C (T-2 pending) is still normally claimable and researchable.
    claim_c = claim_due_t2_work(operations, now=C_T2)
    assert [job.market_id for job in claim_c.claimed] == ["market-3"]
    c_first = service.resume(
        workflow_id, now=C_T2, candidate_key="m003", background=True
    )
    assert c_first.required_action == "research_t2"
    storage.close()


def test_issue132_r2_preflight_blocked_sibling_does_not_leak_investigate(
    tmp_path,
):
    """P0-1 preflight-blocked regression: sibling A recommended but
    preflight-blocked (workflow-level investigate) — B's finalize
    occurrence and later reads must return B's own terminal ``none``,
    never inherit the sibling-driven workflow-level investigate."""
    storage, operations, actions, service = _service(
        tmp_path,
        (
            ("m001", "market-1", A_KICKOFF),
            ("m002", "market-2", B_KICKOFF),
        ),
    )
    created = service.create(
        source=WorkflowSource.AUTOMATION, now=NOW, background=True
    )
    workflow_id = created.workflow_id
    _write_research(actions, "m001")
    _write_research(actions, "m002")
    service.resume(workflow_id, now=NOW, background=True)

    claim = claim_due_t2_work(operations, now=A_T2)
    assert [job.market_id for job in claim.claimed] == ["market-1"]
    service.resume(
        workflow_id, now=A_T2, candidate_key="m001", background=True
    )
    _write_research(actions, "m001", phase="T2")
    actions.preflight_ready = False
    actions.preflight_blockers = ("risk controls blocked preflight",)
    blocked = service.resume(
        workflow_id,
        now=A_T2 + timedelta(minutes=5),
        candidate_key="m001",
        background=True,
    )
    assert blocked.required_action == "investigate"

    # B finalizes no_trade under the workflow-level investigate state.
    finalize = _drive_candidate_to_no_trade(
        service, actions, workflow_id, "m002", B_T2
    )
    assert finalize.required_action == "none"
    assert finalize.candidate_terminal_no_trade is True
    assert "risk controls blocked preflight" not in " ".join(
        finalize.blockers
    )

    # Later reads of B also keep the candidate-scoped terminal view.
    at = B_T2 + timedelta(minutes=30)
    scoped = service.resume(workflow_id, now=at, candidate_key="m002")
    assert scoped.required_action == "none"
    assert scoped.candidate_terminal_no_trade is True
    read = service.status(workflow_id, candidate_key="m002", now=at)
    assert read.required_action == "none"
    assert read.candidate_terminal_no_trade is True

    # B's durable row is terminal from its own decision.
    row = _row(operations, workflow_id, "market-2")
    assert row["status"] == "completed"
    finding = json.loads(str(row["finding_json"]))
    assert finding["reason"] == "terminal_no_trade"
    assert finding["required_action"] == "none"
    storage.close()
