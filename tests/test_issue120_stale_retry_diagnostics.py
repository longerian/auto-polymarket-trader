"""Issue #120 regressions: historical retry diagnostics must never act
as a current-occurrence T-2 control signal.

Contract under test (ChatGPT triage comment 5466699747):

- ``workflow_runs.last_error`` is *diagnostic history* (#49 keeps it
  deliberately through ACTIVE revival). It must never be projected as a
  current blocker for healthy handoffs (``research_t24`` / ``research_t2``
  / ``wait_t2`` / ``approve_trade`` / normal ``none``).
- The durable T-2 retry-later requeue decision consumes ONLY the
  explicit current-occurrence signal (``AdvanceResult.current_retry_later``),
  set exclusively by THIS occurrence's ``_perform()`` catching a NEW
  retry-later-classified exception (or a real exhausted
  ``_persist_retry_later_failure``).
- A genuine NEW transient failure this tick — even with error text
  IDENTICAL to the stale historical ``last_error`` — still requeues
  ``scheduled`` and stops the session (#49/#55/#102 semantics intact).
- A deterministic blocker this tick is never misclassified retry-later
  from stale transient history; it fails closed exactly as before.

REG-1..REG-6 below follow the triage's numbered regressions.
"""

import json
from datetime import UTC, datetime, timedelta

import trader.k3_dispatch as k3mod
from trader.automation import dispatch_due_t2_work, t2_occurrence_outcome
from trader.polymarket_public import DeterministicPublicDataError, PublicDataUnavailable

from test_issue121_t24_catchup import _i121_env, _k3_dispatch, _scoped_run
from test_k3_dispatch_cli_e2e import _ModuleSpawn  # noqa: F401
from test_operations import HardenedFakeActions

NOW = datetime(2026, 8, 25, 12, tzinfo=UTC)

#: Serialized form ``_safe_operation_error`` produces for a raised
#: ``PublicDataUnavailable("operation failed")`` — the exact stale text
#: the 8/29 incident left behind in ``workflow_runs.last_error``.
STALE_TRANSIENT = "PublicDataUnavailable: operation failed"


def _poison_workflow(service, wf, *, error=STALE_TRANSIENT, consecutive=2):
    """Reproduce the 8/29 pre-state: the workflow is persisted FAILED
    (retry-later class) with a historical transient ``last_error`` and a
    non-zero ``consecutive_failures`` counter, exactly as
    ``_persist_retry_later_failure`` leaves it."""
    service.operations.conn.execute(
        "UPDATE workflow_runs SET status = 'failed', last_error = ?, "
        "consecutive_failures = ?, pending_action = 'investigate' WHERE id = ?",
        (error, consecutive, wf),
    )
    service.operations.conn.commit()


def _t2_row(service, wf, market="market-1"):
    return service.operations.conn.execute(
        "SELECT * FROM automation_runs WHERE kind = 't2' AND workflow_id = ? "
        "AND scope_key = ? ORDER BY scheduled_for DESC, id DESC LIMIT 1",
        (wf, market),
    ).fetchone()


def _workflow_row(service, wf):
    return service.operations.conn.execute(
        "SELECT * FROM workflow_runs WHERE id = ?", (wf,)
    ).fetchone()


# ── REG-1: poison state self-heals into the #121 sanctioned catch-up ──


def test_reg1_poison_state_self_heals_to_research_t24(tmp_path):
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    _poison_workflow(service, wf)

    out = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))

    assert out["required_action"] == "research_t24"
    # Historical last_error must NOT be projected as a current blocker.
    assert all(
        "PublicDataUnavailable" not in str(b) for b in out.get("blockers", ())
    )

    # Durable T-2 row stays the claimed RUNNING ladder (never requeued).
    row = _t2_row(service, wf)
    assert str(row["status"]) == "running"
    action, reason = t2_occurrence_outcome(
        service.operations, workflow_id=wf, market_id="market-1"
    )
    assert (action, reason) == ("continue", "candidate_ladder_in_progress")

    # No new failure obligation: counters untouched, history preserved.
    workflow = _workflow_row(service, wf)
    assert workflow["consecutive_failures"] == 2
    assert workflow["last_error"] == STALE_TRANSIENT
    assert int(row["failure_count"]) == 0
    finding = json.loads(str(row["finding_json"]))
    assert finding.get("retry_later") is not True
    assert finding.get("claim_released") is not True


# ── REG-2: #120 + #121 converge end to end from the poison state ──


def test_reg2_poison_state_converges_through_k3_producer(tmp_path, monkeypatch):
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    _poison_workflow(service, wf)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)

    # Healthy tick: research_t24 handoff, session continues.
    first = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))
    assert first["required_action"] == "research_t24"
    assert t2_occurrence_outcome(
        service.operations, workflow_id=wf, market_id="market-1"
    )[0] == ("continue")

    # Catch-up through the sanctioned single-candidate producer.
    out = _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=40)
    )
    assert out["results"][0]["status"] == "completed_valid"
    research_dir = actions.run_dir / "research"
    assert (research_dir / "m001.json").is_file()
    violations = research_dir / ".routing-violations"
    assert not violations.exists() or not list(violations.glob("m001-*.json"))

    # Rerun the ORIGINAL scoped daily-run: the workflow leaves the
    # research_t24 handoff and enters the normal T-2 ladder.
    rerun = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=60))
    assert rerun["required_action"] == "research_t2"
    assert t2_occurrence_outcome(
        service.operations, workflow_id=wf, market_id="market-1"
    ) == ("continue", "candidate_ladder_in_progress")


# ── REG-3: a REAL new transient failure this tick still stops ──


def test_reg3_real_new_transient_failure_still_requeues_and_stops(
    tmp_path, monkeypatch
):
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    # Legitimately promote the candidate's T-24 research through the
    # sanctioned producer first, so the poisoned scoped run performs a
    # real finalize_t24 action instead of the no-IO research_t24 handoff.
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=20)
    )
    _poison_workflow(service, wf)

    def raise_identical_transient(run_id, now):
        # IDENTICAL text to the stale historical last_error: proves the
        # signal is occurrence-local, not a string comparison.
        raise PublicDataUnavailable("operation failed")

    monkeypatch.setattr(actions, "finalize_t24", raise_identical_transient)

    out = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))

    assert out["required_action"] in ("investigate", "none")
    row = _t2_row(service, wf)
    assert str(row["status"]) == "scheduled", "durable retry-later requeue"
    finding = json.loads(str(row["finding_json"]))
    assert finding.get("retry_later") is True
    assert finding.get("claim_released") is True
    assert finding.get("last_error") == STALE_TRANSIENT
    action, reason = t2_occurrence_outcome(
        service.operations, workflow_id=wf, market_id="market-1"
    )
    assert action == "stop"
    assert reason == "retry_later_requeued"

    # #49 bounded accounting: one budgeted in-process retry per
    # occurrence, real failure recorded, workflow stays retryable-FAILED.
    workflow = _workflow_row(service, wf)
    assert workflow["status"] == "failed"
    assert workflow["consecutive_failures"] > 2
    assert int(row["failure_count"]) >= 1


def test_reg3b_later_occurrence_retries_after_real_transient(tmp_path, monkeypatch):
    """REG-5 continuation: after the requeue, a later healthy occurrence
    retries the same stage and converges (#49/#55 later-occurrence retry)."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=20)
    )
    _poison_workflow(service, wf)

    def raise_transient(run_id, now):
        raise PublicDataUnavailable("operation failed")

    monkeypatch.setattr(actions, "finalize_t24", raise_transient)
    _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))
    assert str(_t2_row(service, wf)["status"]) == "scheduled"

    # Network heals: the real finalize_t24 (unpatched) now succeeds.
    monkeypatch.undo()
    # The requeue released the old claim; a later 15-minute tick
    # reclaims the same durable row — exactly the #55/#49 cadence.
    later = t2_due + timedelta(minutes=15)
    tick = dispatch_due_t2_work(service.operations, now=later)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    job = tick.claimed[0]
    claimed_at = service.operations.conn.execute(
        "SELECT claimed_at FROM automation_runs WHERE id = ?", (job.run_id,)
    ).fetchone()["claimed_at"]
    token2 = f"{job.run_id}:{claimed_at}"
    rerun = _scoped_run(
        app, wf=wf, token=token2, at=later + timedelta(seconds=30)
    )
    assert rerun["required_action"] == "research_t2"
    action, reason = t2_occurrence_outcome(
        service.operations, workflow_id=wf, market_id="market-1"
    )
    assert (action, reason) == ("continue", "candidate_ladder_in_progress")


# ── REG-4: stale transient history + current deterministic blocker ──


def test_reg4_deterministic_blocker_not_misclassified_retry_later(
    tmp_path, monkeypatch
):
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=20)
    )
    _poison_workflow(service, wf)

    def raise_deterministic(run_id, now):
        raise DeterministicPublicDataError("operation failed")

    monkeypatch.setattr(actions, "finalize_t24", raise_deterministic)

    out = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))

    assert out["required_action"] == "investigate"
    row = _t2_row(service, wf)
    assert str(row["status"]) == "failed", "fail-closed terminal, never scheduled"
    finding = json.loads(str(row["finding_json"]))
    assert finding.get("retry_later") is not True
    assert finding.get("claim_released") is not True
    assert (
        t2_occurrence_outcome(
            service.operations, workflow_id=wf, market_id="market-1"
        )[0]
        == "stop"
    )


# ── REG-5: #49 bounded semantics ──


def test_reg5_bounded_in_process_retry_for_persistent_transient(tmp_path, monkeypatch):
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=20)
    )
    _poison_workflow(service, wf)

    calls = {"n": 0}

    def raise_transient(run_id, now):
        calls["n"] += 1
        raise PublicDataUnavailable("operation failed")

    monkeypatch.setattr(actions, "finalize_t24", raise_transient)
    _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))

    # Exactly one budgeted in-process retry — never an internal loop.
    assert calls["n"] == 2
    workflow = _workflow_row(service, wf)
    assert workflow["status"] == "failed"


# ── REG-7 (review P0): a transient recovered by the SAME occurrence's
# bounded #49 retry must not survive as a terminal retry-later signal ─


def test_reg7_recovered_transient_not_terminalized(tmp_path, monkeypatch):
    """ChatGPT R1 P0 (review 5059978567): first stage action raises a
    transient (consecutive_failures 2 → 3 → one budgeted in-process
    recovery), the SECOND attempt SUCCEEDS. complete_stage clears the
    lane's error/counter, so the occurrence-local retry-later signal
    must reset to False — the durable T-2 row must NOT be failed or
    requeued scheduled-retry; the normal ladder continues."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    # T-24 research already sanctioned-promoted so this tick truly
    # executes a _perform() stage (finalize_t24) instead of the no-IO
    # research_t24 handoff.
    _k3_dispatch(app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=20))
    # One transient away from the 3-failure recovery trigger.
    _poison_workflow(service, wf, consecutive=2)

    calls = {"n": 0}

    def fail_once_then_succeed(run_id, now):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PublicDataUnavailable("operation failed")
        return HardenedFakeActions.finalize_t24(actions, run_id, now)

    monkeypatch.setattr(actions, "finalize_t24", fail_once_then_succeed)
    out = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))

    # The transient triggered exactly one budgeted in-process retry
    # that then SUCCEEDED.
    assert calls["n"] == 2
    # The recovered transient is NOT an unresolved occurrence failure.
    assert out["current_retry_later"] is False
    # The normal ladder continues past finalize_t24.
    assert out["required_action"] == "research_t2"

    # Durable T-2 row: still the claimed RUNNING ladder — not failed,
    # not requeued as scheduled retry.
    row = _t2_row(service, wf)
    assert str(row["status"]) == "running"
    assert int(row["failure_count"]) == 0
    finding = json.loads(str(row["finding_json"]))
    assert finding.get("retry_later") is not True
    assert finding.get("claim_released") is not True
    action, reason = t2_occurrence_outcome(
        service.operations, workflow_id=wf, market_id="market-1"
    )
    assert (action, reason) == ("continue", "candidate_ladder_in_progress")

    # #49/#105 recovery semantics preserved: complete_stage cleared the
    # current lane's last_error and failure counter.
    workflow = _workflow_row(service, wf)
    assert workflow["last_error"] is None
    assert workflow["consecutive_failures"] == 0


# ── REG-6: healthy handoff adds no new failure observability rows ──


def test_reg6_healthy_handoff_creates_no_new_failure_rows(tmp_path):
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    _poison_workflow(service, wf)

    def counts():
        conn = service.operations.conn
        return (
            conn.execute("SELECT COUNT(*) c FROM diagnostics").fetchone()["c"],
            conn.execute("SELECT COUNT(*) c FROM automation_runs").fetchone()["c"],
            conn.execute("SELECT COUNT(*) c FROM audit_events").fetchone()["c"],
        )

    before = counts()
    out = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))
    after = counts()

    assert out["required_action"] == "research_t24"
    d_before, a_before, audit_before = before
    d_after, a_after, audit_after = after
    # No new workflow failure diagnostic was opened for this occurrence.
    open_failures = service.operations.conn.execute(
        "SELECT COUNT(*) c FROM diagnostics WHERE code = "
        "'workflow_stage_repeated_failure' AND status = 'open'"
    ).fetchone()["c"]
    assert open_failures == 0
    # No new durable rows of any failure kind; the same claimed T-2 row
    # was merely updated to running.
    assert a_after == a_before
    # The healthy no-IO handoff wrote no new retry/audit failure record
    # beyond the (allowed) research_t24 running update.
    assert audit_after == audit_before
