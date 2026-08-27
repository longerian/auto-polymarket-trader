"""Issue #102: T-2 same-slot batch starvation — fairness, failure
accounting, safe concurrent claim lookahead, worker-lane isolation and
cohort capacity diagnostics.

Regression contracts (ChatGPT plan, acceptance 1-7):
- P0-A: same-deadline fairness — unattempted siblings before a
  requeued retrying candidate.
- P0-B: failure_count separated from audit claim_count; cooperative
  budget defers never consume the failure budget.
- P0-C: concurrent claim lookahead — no double claim, no wasted tick.
- P0-D/P1-A: two lanes over one SQLite authority; lane death never
  strands untouched siblings.
- P1-B: capacity pressure/overload diagnostics produced while the
  window is still remediable.

Ordering note: among rows with equal scheduled_for and claim_count the
claim order is the deterministic row-id hash order — tests are written
order-agnostic and only pin the FAIRNESS invariant (claim_count 0
before claim_count > 0 within the same slot).
"""

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest

import trader.automation as automation
from trader.automation import (
    T2_DISPATCH_MAX_FAILURES,
    T2_WORKER_CONCURRENCY,
    claim_due_t2_work,
    dispatch_due_t2_work,
    requeue_budget_deferred_t2_occurrence,
    build_t2_directive,
    persist_future_t2_directives,
    t2_capacity_view,
    t2_tick_budget,
)
from trader.operations_models import WorkflowSource
from trader.operations_storage import OperationsStorage
from trader.storage import Storage

NOW = datetime(2026, 8, 27, 12, 0, tzinfo=UTC)


@pytest.fixture
def operations(tmp_path):
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    result = OperationsStorage(storage)
    result.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    try:
        yield result
    finally:
        storage.close()


def _persist(operations, market_id: str, kickoff: datetime) -> str:
    directive = build_t2_directive("wf-1", market_id, kickoff)
    persisted = persist_future_t2_directives(operations, (directive,), now=NOW)
    assert len(persisted) == 1
    return persisted[0]


def _five_same_slot(operations, kickoff: datetime) -> dict[str, str]:
    return {
        f"market-{i}": _persist(operations, f"market-{i}", kickoff)
        for i in "abcde"
    }


def _row(operations, run_id: str):
    return operations.conn.execute(
        "SELECT status, claim_count, failure_count, claimed_at, "
        "lease_expires_at, finding_json FROM automation_runs WHERE id = ?",
        (run_id,),
    ).fetchone()


def _complete(operations, run_id: str, moment: datetime) -> None:
    operations.conn.execute(
        "UPDATE automation_runs SET status = 'completed', completed_at = ? "
        "WHERE id = ?",
        (automation._utc_stamp(moment), run_id),
    )
    operations.conn.commit()


def _defer(operations, job, moment: datetime) -> None:
    requeued = requeue_budget_deferred_t2_occurrence(
        operations,
        workflow_id=job.workflow_id,
        market_id=job.market_id,
        now=moment,
        run_id=job.run_id,
        claimed_at=automation._utc_stamp(job.claimed_at),
    )
    assert requeued == job.run_id


# ---------------------------------------------------------------- P0-A


def test_issue102_same_slot_fairness_prefers_unattempted_siblings(operations):
    """A budget-deferred requeued candidate (claim_count=1) must NOT be
    re-claimed before its never-attempted same-slot siblings."""
    kickoff = NOW + timedelta(hours=6)
    run_ids = _five_same_slot(operations, kickoff)
    due = kickoff - timedelta(hours=2)

    first = claim_due_t2_work(operations, now=due)
    assert len(first.claimed) == 1
    head = first.claimed[0].market_id
    assert head in run_ids

    # The worker hits the tick budget: cooperative defer, NOT a failure.
    _defer(operations, first.claimed[0], due + timedelta(seconds=5))
    row = _row(operations, run_ids[head])
    assert row["status"] == "scheduled"
    assert int(row["claim_count"]) == 1  # audit preserved
    assert int(row["failure_count"]) == 0  # P0-B: defer != failure

    # Fairness: the next five claims serve the four unattempted
    # siblings BEFORE re-serving the deferred head.
    served = []
    moment = due + timedelta(minutes=1)
    for _ in range(5):
        claim = claim_due_t2_work(operations, now=moment)
        assert len(claim.claimed) == 1
        served.append(claim.claimed[0].market_id)
        _complete(operations, claim.claimed[0].run_id, moment)
        moment += timedelta(seconds=1)
    assert set(served) == set(run_ids)
    assert served[-1] == head  # deferred candidate re-served LAST


def test_issue102_budget_defer_never_exhausts_failure_budget(operations):
    """Repeated legitimate budget defers (claim_count grows past
    T2_DISPATCH_MAX_CLAIMS) must never terminalize the candidate."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist(operations, "market-a", kickoff)
    due = kickoff - timedelta(hours=2)

    for cycle in range(T2_DISPATCH_MAX_FAILURES + 3):
        claim = claim_due_t2_work(
            operations, now=due + timedelta(seconds=cycle * 2)
        )
        assert len(claim.claimed) == 1, f"cycle {cycle} must stay claimable"
        job = claim.claimed[0]
        assert job.claim_count == cycle + 1  # audit keeps counting
        assert job.failure_count == 0
        _defer(operations, job, due + timedelta(seconds=cycle * 2 + 1))
        assert claim.missed == ()

    row = _row(operations, run_id)
    assert row["status"] == "scheduled"
    assert int(row["claim_count"]) == T2_DISPATCH_MAX_FAILURES + 3
    assert int(row["failure_count"]) == 0


# ------------------------------------------------- migration (P0-B)


def test_issue102_legacy_claim_count_never_backfilled_as_failures(tmp_path):
    """PR #105 blocker 1: a legacy database upgrading to the #102
    failure_count schema must NOT derive true failures from
    claim_count — claim_count mixes lease acquisitions with
    cooperative budget-deferred yields. A non-terminal legacy row
    (claim_count = 3, still scheduled, last outcome budget_deferred)
    upgrades to failure_count = 0 and stays claimable; terminal
    history keeps its status for audit only."""
    db_path = tmp_path / "legacy.db"
    storage = Storage.open(db_path)
    storage.initialize()
    kickoff = NOW + timedelta(hours=6)
    scheduled_for = kickoff - timedelta(hours=2)
    with storage.transaction() as conn:
        conn.execute(
            "INSERT INTO workflow_runs(id, source, status, stage, "
            "created_at, updated_at) VALUES ('wf-1', 'automation', "
            "'active', 'awaiting_t2_research', ?, ?)",
            (
                automation._utc_stamp(NOW),
                automation._utc_stamp(NOW),
            ),
        )
        legacy_finding = json.dumps(
            {
                "required_action": "research_t2",
                "reason": "budget_deferred",
                "kickoff": automation._utc_stamp(kickoff),
            },
            sort_keys=True,
        )
        conn.execute(
            "INSERT INTO automation_runs(id, kind, workflow_id, scope_key, "
            "scheduled_for, status, finding_json, claim_count) VALUES "
            "('legacy-live', 't2', 'wf-1', 'market-a', ?, 'scheduled', ?, 3)",
            (automation._utc_stamp(scheduled_for), legacy_finding),
        )
        conn.execute(
            "INSERT INTO automation_runs(id, kind, workflow_id, scope_key, "
            "scheduled_for, status, finding_json, claim_count) VALUES "
            "('legacy-terminal', 't2', 'wf-1', 'market-b', ?, 'completed', ?, 2)",
            (
                automation._utc_stamp(scheduled_for),
                json.dumps({"required_action": "none"}, sort_keys=True),
            ),
        )
        # Forge the pre-#102 shape: the failure_count column does not
        # exist yet (claim_count was the only durable counter).
        conn.execute("ALTER TABLE automation_runs DROP COLUMN failure_count")
    # Upgrade path: migrations re-add failure_count with NO claim_count
    # backfill.
    storage.initialize()
    live = storage.conn.execute(
        "SELECT status, claim_count, failure_count FROM automation_runs "
        "WHERE id = 'legacy-live'"
    ).fetchone()
    assert live["status"] == "scheduled"
    assert int(live["claim_count"]) == 3  # audit preserved
    assert int(live["failure_count"]) == 0  # never backfilled
    terminal = storage.conn.execute(
        "SELECT status, claim_count, failure_count FROM automation_runs "
        "WHERE id = 'legacy-terminal'"
    ).fetchone()
    assert terminal["status"] == "completed"  # audit-only history intact
    assert int(terminal["claim_count"]) == 2
    assert int(terminal["failure_count"]) == 0
    storage.close()

    # The upgraded non-terminal legacy row is still claimable: the
    # claim hands it out instead of terminalizing it exhausted.
    verify = Storage.open(db_path)
    verify.initialize()
    operations = OperationsStorage(verify)
    claim = claim_due_t2_work(
        operations, now=scheduled_for + timedelta(minutes=1)
    )
    assert [job.run_id for job in claim.claimed] == ["legacy-live"]
    assert claim.missed == ()
    verify.close()


# ---------------------------------------------------------------- P0-C


def test_issue102_concurrent_lanes_claim_distinct_candidates_no_double_claim(
    tmp_path,
):
    """Two dispatcher lanes (P0-D) over one SQLite authority: both claim
    exactly one candidate, the two claims are DIFFERENT rows, and no row
    is ever claimed twice (safe CAS lookahead, no head-of-line idling)."""
    db_path = tmp_path / "lanes.db"
    storage = Storage.open(db_path)
    storage.initialize()
    operations = OperationsStorage(storage)
    operations.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    kickoff = NOW + timedelta(hours=6)
    run_ids = _five_same_slot(operations, kickoff)
    due = kickoff - timedelta(hours=2)

    claims: list[object] = []
    claims_lock = threading.Lock()
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def lane() -> None:
        lane_storage = Storage.open(db_path)
        lane_ops = OperationsStorage(lane_storage)
        try:
            barrier.wait(timeout=5)
            claim = claim_due_t2_work(lane_ops, now=due)
            with claims_lock:
                claims.append(claim)
        except BaseException as exc:  # surfaced via parent assertion
            errors.append(exc)
        finally:
            lane_storage.close()

    threads = [threading.Thread(target=lane) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []

    claimed_rows = []
    for claim in claims:
        assert len(claim.claimed) == 1  # each lane: exactly one candidate
        claimed_rows.append(claim.claimed[0].run_id)
    assert len(set(claimed_rows)) == 2  # distinct candidates, no double claim
    rows = storage.conn.execute(
        "SELECT id, status, claim_count FROM automation_runs "
        "WHERE status = 'running'"
    ).fetchall()
    assert {str(row["id"]) for row in rows} == set(claimed_rows)
    assert all(int(row["claim_count"]) == 1 for row in rows)
    storage.close()


def test_issue102_lookahead_passes_over_gated_head_row(operations):
    """A network-gated requeued head candidate must not idle the whole
    lane: the bounded lookahead serves the next eligible sibling in the
    SAME tick (no wasted-tick starvation)."""
    from trader.net_recovery import persist_retry_later

    kickoff = NOW + timedelta(hours=6)
    _five_same_slot(operations, kickoff)
    due = kickoff - timedelta(hours=2)

    # Discover the true head row, then make it BOTH requeued (claim=1)
    # and network-gated: the same tick must still serve a sibling.
    head = claim_due_t2_work(operations, now=due).claimed[0]
    _defer(operations, head, due + timedelta(seconds=1))
    with operations.storage.transaction() as conn:
        persist_retry_later(
            conn,
            failure_domain="polymarket_proxy",
            retry_kind="t2_candidate",
            scope_key=head.run_id,
            retry_reason="transient_network_failure",
            now=due + timedelta(seconds=2),
            workflow_id="wf-1",
            payload={},
        )

    claim = claim_due_t2_work(operations, now=due + timedelta(seconds=3))
    assert len(claim.claimed) == 1
    assert claim.claimed[0].run_id != head.run_id  # sibling, not the gate


# ---------------------------------------------------------------- P0-D / P1-A


def test_issue102_dead_lane_never_strands_untouched_sibling(operations):
    """Lane A dies on its claimed candidate (lease still live): lane B /
    the next tick must still claim untouched siblings immediately, and
    no pre-claimed stranded lease exists for them."""
    kickoff = NOW + timedelta(hours=6)
    run_ids = _five_same_slot(operations, kickoff)
    due = kickoff - timedelta(hours=2)

    lane_a = claim_due_t2_work(operations, now=due)
    assert len(lane_a.claimed) == 1
    lane_a_market = lane_a.claimed[0].market_id
    # Lane A "dies": its row stays running with a live lease. Untouched
    # siblings hold NO lease and remain claimable right now.
    lane_b = claim_due_t2_work(operations, now=due + timedelta(seconds=1))
    assert len(lane_b.claimed) == 1
    lane_b_market = lane_b.claimed[0].market_id
    assert lane_b_market != lane_a_market
    for market in set(run_ids) - {lane_a_market, lane_b_market}:
        row = _row(operations, run_ids[market])
        assert row["status"] == "scheduled"
        assert row["claimed_at"] is None
        assert row["lease_expires_at"] is None


def test_issue102_expired_lane_death_counts_failure_and_stays_bounded(operations):
    """Worker-crash recovery (expired lease) is a TRUE failure: it
    increments failure_count, and after T2_DISPATCH_MAX_FAILURES such
    recoveries the row fails closed as t2_failures_exhausted."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist(operations, "market-a", kickoff)
    scheduled_for = kickoff - timedelta(hours=2)

    moment = scheduled_for
    for expected_failures in range(1, T2_DISPATCH_MAX_FAILURES + 1):
        claim = claim_due_t2_work(
            operations, now=moment, lease=timedelta(minutes=1)
        )
        assert len(claim.claimed) == 1
        # Lane dies; the short lease expires; bare reconcile re-arms the
        # row +1 failure (no same-tick reclaim claim here).
        moment += timedelta(minutes=2)
        automation.reconcile_t2_occurrences(operations, now=moment)
        row = _row(operations, run_id)
        if expected_failures < T2_DISPATCH_MAX_FAILURES:
            assert row["status"] == "scheduled"
            assert int(row["failure_count"]) == expected_failures

    # Exhausted: the next claim pass terminalizes as missed.
    exhausted = claim_due_t2_work(operations, now=moment + timedelta(seconds=1))
    assert exhausted.claimed == ()
    assert exhausted.missed == (run_id,)
    row = _row(operations, run_id)
    assert row["status"] == "missed"
    assert json.loads(row["finding_json"])["reason"] == "t2_failures_exhausted"
    assert int(row["claim_count"]) == T2_DISPATCH_MAX_FAILURES


def test_issue102_same_workflow_two_lanes_claim_tokens_do_not_cross(operations):
    """P1-A dispatcher-level isolation: same workflow, candidates A+B,
    two claims — different automation rows, distinct claim tokens
    (run_id:claimed_at), candidate-scoped commands, and a budget defer
    of one leaves the other lane's live claim untouched."""
    kickoff = NOW + timedelta(hours=6)
    run_ids = [
        _persist(operations, "market-a", kickoff),
        _persist(operations, "market-b", kickoff),
    ]
    due = kickoff - timedelta(hours=2)

    first = claim_due_t2_work(operations, now=due)
    second = claim_due_t2_work(operations, now=due + timedelta(seconds=1))
    assert {first.claimed[0].run_id, second.claimed[0].run_id} == set(run_ids)
    token_a = (
        f"{first.claimed[0].run_id}:"
        f"{automation._utc_stamp(first.claimed[0].claimed_at)}"
    )
    token_b = (
        f"{second.claimed[0].run_id}:"
        f"{automation._utc_stamp(second.claimed[0].claimed_at)}"
    )
    assert token_a != token_b
    # Candidate-scoped commands: each lane's research targets its own
    # market + lineage-scoped claim token only.
    assert f"--market {first.claimed[0].market_id}" in first.claimed[0].command
    assert f"--claim-token {token_a}" in first.claimed[0].command
    assert f"--market {second.claimed[0].market_id}" in second.claimed[0].command
    assert token_a not in second.claimed[0].command

    # Lane A defers for budget reasons: lane B's live claim is untouched.
    _defer(operations, first.claimed[0], due + timedelta(seconds=2))
    row_b = _row(operations, second.claimed[0].run_id)
    assert row_b["status"] == "running"
    assert row_b["claimed_at"] is not None
    assert row_b["lease_expires_at"] is not None
    budget = t2_tick_budget(
        operations,
        workflow_id=second.claimed[0].workflow_id,
        market_id=second.claimed[0].market_id,
        now=due + timedelta(seconds=3),
    )
    assert budget is not None  # lane B still owns its live claim


# ---------------------------------------------------------------- P1-B


def _set_required_action(operations, run_id: str, action: str) -> None:
    with operations.storage.transaction() as conn:
        row = conn.execute(
            "SELECT finding_json FROM automation_runs WHERE id = ?", (run_id,)
        ).fetchone()
        finding = json.loads(str(row["finding_json"]))
        finding["required_action"] = action
        conn.execute(
            "UPDATE automation_runs SET finding_json = ? WHERE id = ?",
            (json.dumps(finding, sort_keys=True), run_id),
        )


def test_issue102_capacity_view_fields_and_overload_diagnostic(operations):
    """The #102 shape: 5 same-slot candidates (two needing 2 heavy
    steps) near their cutoff — the overload diagnostic must appear
    WHILE the window still has time left, not after window_passed."""
    kickoff = NOW + timedelta(hours=6)
    run_ids = _five_same_slot(operations, kickoff)
    for market in ("market-a", "market-b"):
        _set_required_action(operations, run_ids[market], "research_t24")
    for market in ("market-c", "market-d", "market-e"):
        _set_required_action(operations, run_ids[market], "research_t2")

    # Late in the window: ~17 minutes of usable window left -> 1 slot
    # per worker x 2 lanes = 2 capacity slots < 7 required heavy steps.
    now = kickoff - timedelta(minutes=18)
    views = t2_capacity_view(operations, now=now)
    assert len(views) == 1  # one cohort, one deadline
    view = views[0]
    assert view["due_cohort_size"] == 5
    assert view["worker_concurrency"] == T2_WORKER_CONCURRENCY
    assert view["estimated_remaining_heavy_steps"] == 7
    assert view["capacity_slots"] < 7
    assert view["remaining_window_seconds"] > 0  # still remediable
    assert view["severity"] == "t2_capacity_overload"

    result = dispatch_due_t2_work(operations, now=now)
    # The view is computed at tick start (pre-claim): the full cohort.
    assert result.capacity == views
    open_diagnostic = operations.conn.execute(
        "SELECT code, severity FROM diagnostics WHERE status = 'open' "
        "AND code IN ('t2_capacity_pressure', 't2_capacity_overload')"
    ).fetchone()
    assert open_diagnostic is not None
    assert open_diagnostic["code"] == "t2_capacity_overload"
    assert open_diagnostic["severity"] == "critical"


def test_issue102_capacity_pressure_warning_threshold(operations):
    kickoff = NOW + timedelta(hours=6)
    run_ids = _five_same_slot(operations, kickoff)
    for run_id in run_ids.values():
        _set_required_action(operations, run_id, "research_t2")
    # 5 required heavy steps; exactly 2700s of usable window left ->
    # 3 dispatch slots per worker x 2 lanes = 6 capacity -> 5/6 =
    # 0.8333 >= 0.8 (and required <= capacity): warning, not critical.
    now = kickoff - timedelta(minutes=46)
    views = t2_capacity_view(operations, now=now)
    assert len(views) == 1
    view = views[0]
    assert view["remaining_window_seconds"] == 2700
    assert view["remaining_dispatch_slots_per_worker"] == 3
    assert view["capacity_slots"] == 6
    assert view["estimated_remaining_heavy_steps"] == 5
    assert view["utilization"] == round(5 / 6, 4)
    assert view["severity"] == "t2_capacity_pressure"
    dispatch_due_t2_work(operations, now=now)
    row = operations.conn.execute(
        "SELECT code, severity FROM diagnostics WHERE status = 'open' "
        "AND code = 't2_capacity_pressure'"
    ).fetchone()
    assert row is not None
    assert row["severity"] == "warning"


def test_issue102_capacity_cleared_resolves_open_diagnostic(operations):
    kickoff = NOW + timedelta(hours=6)
    run_ids = _five_same_slot(operations, kickoff)
    for run_id in run_ids.values():
        _set_required_action(operations, run_id, "research_t2")
    late = kickoff - timedelta(minutes=18)
    dispatch_due_t2_work(operations, now=late)
    assert (
        operations.conn.execute(
            "SELECT COUNT(*) FROM diagnostics WHERE status = 'open' "
            "AND code = 't2_capacity_overload'"
        ).fetchone()[0]
        == 1
    )
    # Complete every due row TERMINALLY (required_action none, so
    # reconcile cannot re-arm the rows): pressure clears, the open
    # capacity diagnostic resolves on the next tick.
    with operations.storage.transaction() as conn:
        for run_id in run_ids.values():
            finding = json.loads(
                str(
                    conn.execute(
                        "SELECT finding_json FROM automation_runs WHERE id = ?",
                        (run_id,),
                    ).fetchone()[0]
                )
            )
            finding["required_action"] = "none"
            conn.execute(
                "UPDATE automation_runs SET status = 'completed', "
                "completed_at = ?, finding_json = ? WHERE id = ?",
                (
                    automation._utc_stamp(late),
                    json.dumps(finding, sort_keys=True),
                    run_id,
                ),
            )
    early = kickoff - timedelta(hours=1)
    dispatch_due_t2_work(operations, now=early)
    assert (
        operations.conn.execute(
            "SELECT COUNT(*) FROM diagnostics WHERE status = 'open' "
            "AND code IN ('t2_capacity_pressure', 't2_capacity_overload')"
        ).fetchone()[0]
        == 0
    )


def test_issue102_capacity_view_cohorts_are_per_deadline(operations):
    """PR #105 blocker 2: two different same-day kickoff cohorts that
    are due at the same moment are NEVER merged — each deadline is its
    own cohort with its own scope and demand."""
    kickoff_a = NOW + timedelta(hours=1)
    kickoff_b = kickoff_a + timedelta(minutes=30)
    run_a = _persist(operations, "market-a", kickoff_a)
    run_b = _persist(operations, "market-b", kickoff_b)
    _set_required_action(operations, run_a, "research_t24")
    _set_required_action(operations, run_b, "research_t2")
    now = NOW  # both cohorts are due and inside their usable windows
    views = t2_capacity_view(operations, now=now)
    assert len(views) == 2
    assert (
        views[0]["cohort_scheduled_for"] != views[1]["cohort_scheduled_for"]
    )
    assert views[0]["cohort_scheduled_for"] == automation._utc_stamp(
        kickoff_a - timedelta(hours=2)
    )
    # Each view covers ONLY its own cohort's demand (diagnostic scope
    # follows the same per-cohort id).
    assert views[0]["due_cohort_size"] == 1
    assert views[0]["estimated_remaining_heavy_steps"] == 2
    assert views[1]["due_cohort_size"] == 1
    assert views[1]["estimated_remaining_heavy_steps"] == 1


def test_issue102_capacity_view_keeps_other_lane_running_demand(operations):
    """PR #105 blocker 2: a candidate claimed by lane A (running, still
    executing) keeps its remaining heavy demand in lane B's view."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist(operations, "market-a", kickoff)
    _set_required_action(operations, run_id, "research_t24")
    due = kickoff - timedelta(hours=2)
    before = t2_capacity_view(operations, now=due)
    assert before[0]["estimated_remaining_heavy_steps"] == 2

    claim = claim_due_t2_work(operations, now=due)
    assert len(claim.claimed) == 1
    after = t2_capacity_view(operations, now=due + timedelta(seconds=1))
    assert len(after) == 1
    assert after[0]["running_cohort_size"] == 1
    assert after[0]["scheduled_cohort_size"] == 0
    assert after[0]["due_cohort_size"] == 1
    assert after[0]["estimated_remaining_heavy_steps"] == 2  # not vanished


def test_issue102_capacity_slots_follow_heavy_start_contract(operations):
    """PR #105 blocker 2: slots_per_worker follows the #63 heavy-start
    contract — 0 if remaining < 840 (720 heavy + 120 reserve), else
    1 + floor((remaining - 840) / 900), including the current tick's
    startable slot."""
    kickoff = NOW + timedelta(hours=6)
    run_id = _persist(operations, "market-a", kickoff)
    _set_required_action(operations, run_id, "research_t2")
    usable_until = kickoff - timedelta(seconds=60)

    # 7140s remaining (the full 2h window minus the 60s cutoff):
    # 1 current-tick slot + 7 further 900s slots = 8 per worker.
    view = t2_capacity_view(
        operations, now=usable_until - timedelta(seconds=7140)
    )[0]
    assert view["remaining_window_seconds"] == 7140
    assert view["remaining_dispatch_slots_per_worker"] == 8

    # 840..899s remaining: exactly one startable heavy slot.
    for remaining in (840, 899):
        view = t2_capacity_view(
            operations, now=usable_until - timedelta(seconds=remaining)
        )[0]
        assert view["remaining_window_seconds"] == remaining
        assert view["remaining_dispatch_slots_per_worker"] == 1

    # Below the heavy-start floor: no heavy slot can start at all.
    view = t2_capacity_view(
        operations, now=usable_until - timedelta(seconds=839)
    )[0]
    assert view["remaining_dispatch_slots_per_worker"] == 0


def test_issue102_full_scenario_five_same_slot_two_lanes_served(tmp_path):
    """Acceptance 5: the #102 production shape — 5 same-slot candidates
    (two needing an extra heavy leg), concurrency=2 lanes, cooperative
    budget defers — every candidate gets served before the canonical
    cutoff; no single row hoards claims while siblings stay at 0."""
    db_path = tmp_path / "scenario.db"
    storage = Storage.open(db_path)
    storage.initialize()
    operations = OperationsStorage(storage)
    operations.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    kickoff = NOW + timedelta(hours=6)
    run_ids = _five_same_slot(operations, kickoff)
    heavy_markets = set(list(run_ids)[:2])  # two candidates owe T-24 catch-up
    for market in heavy_markets:
        _set_required_action(operations, run_ids[market], "research_t24")
    for market in set(run_ids) - heavy_markets:
        _set_required_action(operations, run_ids[market], "research_t2")
    due = kickoff - timedelta(hours=2)

    served: list[str] = []
    completed: set[str] = set()
    deferred: set[str] = set()
    moment = due
    while (
        len(completed) < len(run_ids)
        and moment < kickoff - timedelta(minutes=2)
    ):
        claim = claim_due_t2_work(operations, now=moment)
        if claim.claimed:
            job = claim.claimed[0]
            served.append(job.market_id)
            # Simulate the worker's durable outcome. The first two heavy
            # candidates defer once (budget), then complete on their
            # next service; everything else completes immediately.
            finding = json.loads(str(_row(operations, job.run_id)["finding_json"]))
            heavy = finding.get("required_action") in {"research_t24", "research_t2"}
            if heavy and job.market_id not in deferred and len(deferred) < 2:
                _defer(operations, job, moment + timedelta(seconds=30))
                deferred.add(job.market_id)
            else:
                _complete(operations, job.run_id, moment)
                completed.add(job.market_id)
        moment += timedelta(seconds=30)

    # Every candidate was served (the two deferred ones twice) and all
    # five reached a terminal completed outcome before the cutoff.
    assert set(completed) == set(run_ids)
    assert set(deferred) <= set(served)
    assert len(served) == len(run_ids) + len(deferred)  # no double claims
    # Fairness invariant from #102's incident: no row claim_count=3 with
    # siblings at 0 — claims are spread across the cohort.
    counts = {
        str(row["id"]): int(row["claim_count"])
        for row in storage.conn.execute(
            "SELECT id, claim_count FROM automation_runs"
        ).fetchall()
    }
    assert max(counts.values()) <= 2
    assert sum(1 for value in counts.values() if value == 0) <= 1
    # Every row ends healthy (completed), none missed/exhausted.
    statuses = {
        str(row["status"])
        for row in storage.conn.execute(
            "SELECT status FROM automation_runs"
        ).fetchall()
    }
    assert statuses == {"completed"}
    storage.close()
