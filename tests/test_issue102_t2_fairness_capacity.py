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
from decimal import Decimal

import pytest

import trader.automation as automation
from trader.automation import (
    T2_DISPATCH_MAX_FAILURES,
    T2_WORKER_CONCURRENCY,
    TICK_BUDGET_SECONDS,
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
    # per worker x 3 lanes = 3 capacity slots < 7 required heavy steps.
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
    # 8 required heavy steps (3x research_t24 @ 2 steps + 2x research_t2
    # @ 1 step); exactly 2700s of usable window left -> 3 dispatch slots
    # per worker x 3 lanes = 9 capacity -> 8/9 ~= 0.8889 >= 0.8 (and
    # required <= capacity): the pressure WARNING path, not critical.
    for market in ("market-a", "market-b", "market-c"):
        _set_required_action(operations, run_ids[market], "research_t24")
    for market in ("market-d", "market-e"):
        _set_required_action(operations, run_ids[market], "research_t2")
    now = kickoff - timedelta(minutes=46)
    views = t2_capacity_view(operations, now=now)
    assert len(views) == 1
    view = views[0]
    assert view["remaining_window_seconds"] == 2700
    assert view["remaining_dispatch_slots_per_worker"] == 3
    assert view["capacity_slots"] == 9
    assert view["estimated_remaining_heavy_steps"] == 8
    assert view["utilization"] == round(8 / 9, 4)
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
    """Acceptance 5 (PR #105 blocker 3 rewrite): deterministic tick
    simulation of the #102 production shape — 5 same-slot candidates
    (two owing the full T-24 catch-up ladder = 2 heavy steps each,
    three owing research_t2 = 1 heavy step), a fixed scheduler every
    15 minutes from the T-2 due moment, TWO lanes per tick each claiming
    at most one candidate, each lane completing at most ONE heavy step
    per tick. A research_t24 step that completes leaves the durable row
    still owing research_t2 and cooperatively yields to the next tick.
    Every candidate must finish before the canonical cutoff
    (kickoff - 60s) with a sane claim spread (no 3/0 starvation)."""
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
    cutoff = automation.t2_usable_until(kickoff)  # canonical cutoff

    served: dict[str, int] = {market: 0 for market in run_ids}
    completed: set[str] = set()
    missed: list[str] = []
    tick = due
    while tick < cutoff and len(completed) < len(run_ids):
        for _lane in range(T2_WORKER_CONCURRENCY):
            claim = claim_due_t2_work(operations, now=tick)
            missed.extend(claim.missed)
            if not claim.claimed:
                continue  # nothing claimable for this lane this tick
            job = claim.claimed[0]
            served[job.market_id] += 1
            finding = json.loads(str(_row(operations, job.run_id)["finding_json"]))
            action = str(finding.get("required_action") or "")
            assert action in {"research_t24", "research_t2"}
            if action == "research_t24":
                # One heavy step completes: the durable row still owes
                # research_t2 — record that and cooperatively yield the
                # lane back to the scheduler until the next tick.
                _set_required_action(
                    operations, job.run_id, "research_t2"
                )
                _defer(operations, job, tick + timedelta(seconds=5))
            else:
                # research_t2: the single heavy step plus finalize fit
                # in this tick — terminal completion.
                _complete(operations, job.run_id, tick)
                completed.add(job.market_id)
        tick += timedelta(seconds=TICK_BUDGET_SECONDS)

    # No candidate fail-closed during the window.
    assert missed == []
    # Every candidate completed before the canonical cutoff.
    assert set(completed) == set(run_ids)
    statuses = {
        str(row["status"])
        for row in storage.conn.execute(
            "SELECT status FROM automation_runs"
        ).fetchall()
    }
    assert statuses == {"completed"}
    # Claim distribution: the two 2-heavy-step candidates needed exactly
    # two claims each; the others one — no 3/0 starvation, every
    # candidate served at least once.
    counts = {
        str(row["id"]): int(row["claim_count"])
        for row in storage.conn.execute(
            "SELECT id, claim_count FROM automation_runs"
        ).fetchall()
    }
    assert min(counts.values()) >= 1
    assert max(counts.values()) <= 2
    assert sum(counts.values()) == sum(served.values()) == 7
    assert all(
        counts[run_ids[market]] == 2 for market in heavy_markets
    )
    assert all(
        counts[run_ids[market]] == 1
        for market in set(run_ids) - heavy_markets
    )
    # No failure budget was ever consumed (defers are cooperative).
    assert all(
        int(row["failure_count"]) == 0
        for row in storage.conn.execute(
            "SELECT failure_count FROM automation_runs"
        ).fetchall()
    )
    storage.close()


# --------------------------------------- PR #105 blocker 4: real dual-worker


class _WorkerPublic:
    """Thread-local minimal public-data stub for the real daily path."""

    def __init__(self, market):
        self.market = market

    def scan(self, codes, *, starts_after, starts_before):
        return [self.market]

    def refresh_market(self, market_id, *, event_id, league):
        assert market_id == self.market.market_id
        return self.market


def _worker_market(market_id: str, kickoff):
    from trader.models import FootballMarket, Outcome, OutcomeQuote

    def _quote(outcome, yes_bid, yes_ask):
        bid = Decimal(yes_bid)
        ask = Decimal(yes_ask)
        return OutcomeQuote(
            outcome=outcome,
            token_id=f"yes-{outcome.value}",
            no_token_id=f"no-{outcome.value}",
            best_bid=bid,
            best_ask=ask,
            no_bid=Decimal("1") - ask,
            no_ask=Decimal("1") - bid,
            min_order_size=Decimal("1"),
            tick_size=Decimal("0.01"),
        )

    return FootballMarket(
        market_id=market_id,
        event_id=f"event-{market_id}",
        question=f"{market_id} winner?",
        competition="epl",
        home_team=f"Home {market_id}",
        away_team=f"Away {market_id}",
        kickoff_at=kickoff,
        rules="Regulation time including stoppage; extra time does not count.",
        rules_verified=True,
        quotes=tuple(
            _quote(outcome, bid, ask)
            for outcome, bid, ask in (
                (Outcome.HOME, "0.50", "0.52"),
                (Outcome.DRAW, "0.28", "0.30"),
                (Outcome.AWAY, "0.19", "0.21"),
            )
        ),
    )


def _worker_research(path, market_id: str) -> None:
    path.write_text(
        json.dumps(
            {
                "market_id": market_id,
                "researched_at": NOW.isoformat().replace("+00:00", "Z"),
                "ranking": ["home", "draw", "away"],
                "confidence": "high",
                "market_consistency": "aligned",
                "evidence": [
                    {
                        "claim": f"{market_id}: home side is stronger.",
                        "source_url": "https://example.com/team-news",
                        "source_name": "Example Team News",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                        "supports": "home",
                        "reliability_note": "Independent test fixture.",
                    },
                    {
                        "claim": f"{market_id}: away side is fatigued.",
                        "source_url": "https://example.org/schedule",
                        "source_name": "Example Schedule",
                        "published_at": NOW.isoformat().replace("+00:00", "Z"),
                        "supports": "home",
                        "reliability_note": "Second independent test fixture.",
                    },
                ],
                "veto_reasons": [],
                "limitations": [],
                "contrary_case": "Away transitions remain the main threat.",
                "summary": "Home or draw is preferred.",
            }
        ),
        encoding="utf-8",
    )


def _worker_preflight(strategy_id, now):
    from trader.execution import StrategyPreflightReport
    from trader.models import ExecutionMode, OrderDraft, StrategyMode

    mode = StrategyMode(strategy_id.rsplit("-", 1)[-1])
    return StrategyPreflightReport(
        ready=True,
        strategy_id=strategy_id,
        mode=mode.value,
        covered_outcomes=("home", "draw"),
        execution_mode=ExecutionMode.MANUAL.value,
        geo_blocked=False,
        account_config_matches=True,
        cash=Decimal("100"),
        equity=Decimal("100"),
        collateral_allowance=Decimal("100"),
        open_orders=0,
        positions=0,
        limit_price=Decimal("0.80"),
        current_ask=Decimal("0.80"),
        tick_size=Decimal("0.01"),
        min_order_size=Decimal("1"),
        minimum_required_cost=Decimal("0.80"),
        risk_budget=Decimal("1"),
        target_size=Decimal("1.25"),
        principal=Decimal("1.00"),
        worst_case_fee=Decimal("0"),
        maximum_cost=Decimal("1.00"),
        fee_rate=Decimal("0"),
        fee_exponent=0,
        share_shortfall=Decimal("0"),
        budget_shortfall=Decimal("0"),
        max_loss=Decimal("1.00"),
        profit_if_hit=Decimal("0.25"),
        blockers=(),
        draft=OrderDraft(
            strategy_id=strategy_id,
            token_id="selected-token",
            side="BUY",
            price=Decimal("0.80"),
            size=Decimal("1"),
            max_loss=Decimal("0.80"),
            expires_at=now + timedelta(hours=1),
        ),
    )


def _worker_config():
    from trader.config import AppConfig

    return AppConfig.model_validate(
        {
            "risk": {},
            "trading": {"strategy_mode": "conservative"},
            "competitions": {"codes": ["epl"]},
        }
    )


def test_issue102_real_same_workflow_dual_worker_t2_ladder_no_crosstalk(tmp_path):
    """PR #105 blocker 4: two INDEPENDENT workers (threads, each with its
    own sqlite connection) drive the REAL candidate-scoped T-2 ladder
    (prepare_t2 -> research artifact -> finalize_t2) for two candidates
    of the SAME daily workflow simultaneously. Each worker actually
    produces and consumes artifacts; the durable rows, research files,
    and finalize plans must stay candidate-scoped with no
    StorageConflictError, no path overwrites, and no stage crosstalk."""
    from trader.daily import finalize_t2_run, prepare_daily_run, prepare_t2_run

    db_path = tmp_path / "dual.db"
    runs_dir = tmp_path / "runs"
    kickoff = NOW + timedelta(hours=2)
    markets = {
        "m001": _worker_market("market-1", kickoff),
        "m002": _worker_market("market-2", kickoff),
    }

    # The shared daily workflow (base scan) is prepared once, before the
    # two T-2 lanes start.
    lead = Storage.open(db_path)
    lead.initialize(_worker_config().strategies)

    class _BothPublic:
        def scan(self, codes, *, starts_after, starts_before):
            return [markets["m001"], markets["m002"]]

        def refresh_market(self, market_id, *, event_id, league):
            return next(
                market
                for market in (markets["m001"], markets["m002"])
                if market.market_id == market_id
            )

    prepared = prepare_daily_run(
        lead, _BothPublic(), ("epl",), runs_dir, 48, NOW - timedelta(hours=22)
    )
    lead.close()
    prepare_moment = NOW + timedelta(minutes=30)
    finalize_moment = NOW + timedelta(minutes=45)

    results: dict[str, object] = {}
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def worker(candidate_key: str, market_id: str) -> None:
        worker_storage = None
        try:
            worker_storage = Storage.open(db_path)
            public = _WorkerPublic(markets[candidate_key])
            barrier.wait(timeout=10)
            t2 = prepare_t2_run(
                worker_storage,
                public,
                runs_dir,
                prepared.run_id,
                2,
                prepare_moment,
                candidate_key=candidate_key,
            )
            _worker_research(t2.research_dir / f"{candidate_key}.json", market_id)
            plan = finalize_t2_run(
                worker_storage,
                _worker_config(),
                runs_dir,
                prepared.run_id,
                finalize_moment,
                _worker_preflight,
                candidate_key=candidate_key,
            )
            results[candidate_key] = (t2, plan)
        except BaseException as exc:  # surfaced via parent assertion
            errors.append(exc)
        finally:
            if worker_storage is not None:
                worker_storage.close()

    threads = [
        threading.Thread(target=worker, args=(key, markets[key].market_id))
        for key in ("m001", "m002")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []

    first, second = results["m001"], results["m002"]
    # Distinct candidate-scoped research runs and finalize plans — no
    # path overlap, no clobbered artifacts.
    assert first[0].research_dir != second[0].research_dir
    assert first[0].candidates_json != second[0].candidates_json
    assert first[1].plan_json != second[1].plan_json
    for key, market_id in (("m001", "market-1"), ("m002", "market-2")):
        t2, plan = results[key]
        research = json.loads(
            (t2.research_dir / f"{key}.json").read_text(encoding="utf-8")
        )
        assert research["market_id"] == market_id  # content not overwritten
        manifest = json.loads(
            t2.candidates_json.read_text(encoding="utf-8")
        )
        assert [item["candidate_key"] for item in manifest["candidates"]] == [key]
        plan_payload = json.loads(plan.plan_json.read_text(encoding="utf-8"))
        assert [item["candidate_key"] for item in plan_payload["candidates"]] == [
            key
        ]
        assert (t2.run_dir / "prepared-manifest.sha256").is_file()
    # Both workers durably recorded their own T2 research lineage.
    audit = Storage.open(db_path)
    rows = audit.conn.execute(
        "SELECT market_id FROM research_runs WHERE phase = 'T2' "
        "ORDER BY market_id"
    ).fetchall()
    assert [str(row["market_id"]) for row in rows] == ["market-1", "market-2"]
    audit.close()


def test_issue102_dual_worker_claim_ownership_and_stale_token_isolation(tmp_path):
    """PR #105 blocker 4 (dispatcher level): two workers over one SQLite
    authority — A's cooperative defer/crash never changes B's claim
    ownership or next action, and a stale A claim token can neither
    validate nor mutate B's row or a newer owner's durable row."""
    db_path = tmp_path / "ownership.db"
    storage = Storage.open(db_path)
    storage.initialize()
    operations = OperationsStorage(storage)
    operations.create_workflow("wf-1", WorkflowSource.AUTOMATION, NOW)
    kickoff = NOW + timedelta(hours=6)
    run_a = _persist(operations, "market-a", kickoff)
    run_b = _persist(operations, "market-b", kickoff)
    due = kickoff - timedelta(hours=2)

    lane_a = OperationsStorage(Storage.open(db_path))
    lane_b = OperationsStorage(Storage.open(db_path))
    try:
        claim_a = claim_due_t2_work(lane_a, now=due)
        claim_b = claim_due_t2_work(lane_b, now=due + timedelta(seconds=1))
        assert len(claim_a.claimed) == 1 and len(claim_b.claimed) == 1
        job_a, job_b = claim_a.claimed[0], claim_b.claimed[0]
        assert {job_a.market_id, job_b.market_id} == {"market-a", "market-b"}

        # Lane A cooperatively defers (budget): lane B's live claim is
        # untouched — same ownership, same next action.
        _defer(lane_a, job_a, due + timedelta(seconds=2))
        row_b = _row(lane_b, job_b.run_id)
        assert row_b["status"] == "running"
        assert row_b["claimed_at"] == automation._utc_stamp(job_b.claimed_at)
        assert row_b["lease_expires_at"] is not None

        # Next tick: a NEW owner claims lane A's requeued candidate.
        reclaim = claim_due_t2_work(
            lane_b, now=due + timedelta(seconds=3)
        )
        assert len(reclaim.claimed) == 1
        new_job = reclaim.claimed[0]
        assert new_job.market_id == job_a.market_id
        assert new_job.claimed_at != job_a.claimed_at  # newer owner

        # Stale lane-A token: fails ownership validation against BOTH
        # the other worker's row and the new owner's row...
        stale_token = (
            f"{job_a.run_id}:{automation._utc_stamp(job_a.claimed_at)}"
        )
        assert (
            automation.validate_t2_claim_token(
                operations,
                workflow_id="wf-1",
                market_id=job_b.market_id,
                claim_token=stale_token,
            )
            is False
        )
        assert (
            automation.validate_t2_claim_token(
                operations,
                workflow_id="wf-1",
                market_id=job_a.market_id,
                claim_token=stale_token,
            )
            is False
        )
        # ...and the budget-defer CAS cannot release either durable row.
        assert (
            requeue_budget_deferred_t2_occurrence(
                operations,
                workflow_id="wf-1",
                market_id=job_b.market_id,
                now=due + timedelta(seconds=4),
                run_id=job_b.run_id,
                claimed_at=automation._utc_stamp(job_a.claimed_at),
            )
            is None
        )
        assert (
            requeue_budget_deferred_t2_occurrence(
                operations,
                workflow_id="wf-1",
                market_id=job_a.market_id,
                now=due + timedelta(seconds=5),
                run_id=job_a.run_id,
                claimed_at=automation._utc_stamp(job_a.claimed_at),
            )
            is None
        )
        row_b_after = _row(lane_b, job_b.run_id)
        assert row_b_after["status"] == "running"
        assert row_b_after["claimed_at"] == automation._utc_stamp(
            job_b.claimed_at
        )
        row_new = _row(lane_b, new_job.run_id)
        assert row_new["status"] == "running"
        assert row_new["claimed_at"] == automation._utc_stamp(
            new_job.claimed_at
        )
    finally:
        lane_a.storage.close()
        lane_b.storage.close()
    storage.close()


# ---------------------- PR #105 P0 blocker 5438014001: production-path
# concurrent candidate-scoped resume() over the REAL daily-run control
# path (_resume -> _perform -> begin_stage/complete_stage/fail_stage).


class _HookLaneActions:
    """FakeActions-style lane wrapper with thread hooks for controlled
    overlap between two independent DailyOperationsService workers.

    Deliberately built on tests/test_operations.FakeActions so both
    lanes run the REAL service/_perform/stage-transaction machinery;
    only the hook points (and an optional candidate-scoped retryable
    finalize failure) are test-controlled.
    """

    def __init__(self, root, candidates, *, finalize_t24_hook=None,
                 failing_finalize=None, fail_hook=None):
        from test_operations import FakeActions

        self._inner = FakeActions(root, candidates=candidates)
        self.finalize_t24_hook = finalize_t24_hook
        self.failing_finalize = failing_finalize or frozenset()
        self.fail_hook = fail_hook

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def finalize_t24(self, run_id, now):
        if self.finalize_t24_hook is not None:
            self.finalize_t24_hook()
        return self._inner.finalize_t24(run_id, now)

    def finalize_t2(self, run_id, now, candidate_key=None, lineage=None):
        if candidate_key in self.failing_finalize:
            if self.fail_hook is not None:
                self.fail_hook()
            raise ConnectionError(
                "ConnectionError: public-data gateway unreachable "
                "(retry_after=30)"
            )
        return self._inner.finalize_t2(
            run_id, now, candidate_key=candidate_key, lineage=lineage
        )


def _production_base(tmp_path, *, both_researched):
    """Prepare one shared automation workflow through the real service.

    Returns (db_path, workflow_id, base_actions). The workflow stops at
    ``awaiting_t2_window`` with the batch finalize covering exactly the
    candidates whose T24 research existed at base-resume time.
    """
    from test_operations import NOW as OPS_NOW
    from test_operations import FakeActions, _write_research
    from trader.operations import DailyOperationsService

    kickoff = OPS_NOW + timedelta(hours=4)
    candidates = (
        ("m001", "market-1", kickoff),
        ("m002", "market-2", kickoff),
    )
    db_path = tmp_path / "ops.db"
    storage = Storage.open(db_path)
    storage.initialize()
    operations = OperationsStorage(storage)
    actions = FakeActions(tmp_path / "runs", candidates=candidates)
    service = DailyOperationsService(operations, actions, horizon_hours=48)
    workflow_id = service.create(
        source=WorkflowSource.AUTOMATION, now=OPS_NOW
    ).workflow_id
    _write_research(actions, "m001")
    if both_researched:
        _write_research(actions, "m002")
    service.resume(workflow_id, now=OPS_NOW)
    run = operations.load_workflow(workflow_id)
    assert run.stage.value == "awaiting_t2_window", run.stage
    assert run.consecutive_failures == 0
    storage.close()
    return db_path, workflow_id, actions, candidates


def _lane_worker(db_path, actions):
    """One independent worker: own SQLite connection + own service."""
    from trader.operations import DailyOperationsService

    storage = Storage.open(db_path)
    operations = OperationsStorage(storage)
    service = DailyOperationsService(operations, actions, horizon_hours=48)
    return storage, operations, service


_T2_REGION_MIN_RANK = 7  # awaiting_t2_window and every later T-2 stage


def _stage_rank(value: str) -> int:
    try:
        from trader.operations_storage import _STAGE_PROGRESS_RANK
        from trader.operations_models import WorkflowStage

        return _STAGE_PROGRESS_RANK[WorkflowStage(value)]
    except ImportError:  # pre-fix red run: fall back to the literal ladder
        return {
            "created": 1,
            "syncing": 2,
            "health_checked": 3,
            "scanned": 4,
            "awaiting_t24_research": 5,
            "t24_finalized": 6,
            "awaiting_t2_window": 7,
            "awaiting_t2_research": 7,
            "t2_finalized": 7,
            "preflight_ready": 7,
            "awaiting_trade_approval": 8,
            "executing": 9,
            "monitoring": 9,
            "reporting": 9,
            "completed": 10,
        }[value]


def test_issue102_production_path_success_success_late_earlier_stage_no_control_regression(
    tmp_path,
):
    """PR #105 blocker 5438014001 (success/success overlap): two real
    workers resume candidate-scoped lanes of ONE workflow through the
    production path. Lane B runs an earlier control stage (the
    candidate-scoped T24 catch-up finalize) whose commit is deliberately
    held until lane A has already advanced deep into the later T-2
    region. A sibling's in-flight earlier-stage begin/complete must
    never regress or pollute the shared workflow control state, and
    both lanes' stage attempts/artifacts stay valid."""
    from test_operations import NOW as OPS_NOW
    from test_operations import _write_research

    db_path, workflow_id, base_actions, candidates = _production_base(
        tmp_path, both_researched=False
    )
    t2_moment = OPS_NOW + timedelta(hours=2)
    # Lane B's late T24 research exists on disk (shared runs dir) but is
    # NOT covered by the batch finalize -> B's lane performs the
    # candidate-scoped T24 catch-up finalize (an earlier-rank stage).
    _write_research(base_actions, "m002")

    errors: list[BaseException] = []
    snapshots: list[str] = []
    a_prepare_done = threading.Event()
    a_ladder_done = threading.Event()

    def lane_a() -> None:
        actions = _HookLaneActions(tmp_path / "runs", candidates)
        storage = None
        try:
            storage, _, service = _lane_worker(db_path, actions)
            first = service.resume(
                workflow_id, now=t2_moment, candidate_key="m001"
            )
            assert first.required_action == "research_t2"
            a_prepare_done.set()
            _write_research(actions, "m001", phase="T2")
            second = service.resume(
                workflow_id, now=t2_moment, candidate_key="m001"
            )
            assert second.required_action == "approve_trade"
            a_ladder_done.set()
        except BaseException as exc:
            errors.append(exc)
        finally:
            if storage is not None:
                storage.close()

    def lane_b() -> None:
        def hook() -> None:
            # Runs INSIDE the finalize_t24 action: begin_stage(T24_FINALIZED)
            # has already committed. Snapshot the shared control stage now,
            # then hold this earlier-stage commit until A's ladder is done.
            row = service.operations.conn.execute(
                "SELECT stage FROM workflow_runs WHERE id = ?",
                (workflow_id,),
            ).fetchone()
            snapshots.append(str(row["stage"]))
            assert a_ladder_done.wait(timeout=30)

        actions = _HookLaneActions(
            tmp_path / "runs", candidates, finalize_t24_hook=hook
        )
        # Keep the catch-up plan artifact away from the base plan file.
        actions.finalize_t24_calls = 10
        storage = None
        try:
            storage, _, service = _lane_worker(db_path, actions)
            assert a_prepare_done.wait(timeout=30)
            first = service.resume(
                workflow_id, now=t2_moment, candidate_key="m002"
            )
            assert first.required_action == "research_t2"
            _write_research(actions, "m002", phase="T2")
            second = service.resume(
                workflow_id, now=t2_moment, candidate_key="m002"
            )
            assert second.required_action == "approve_trade"
        except BaseException as exc:
            errors.append(exc)
        finally:
            if storage is not None:
                storage.close()

    threads = [threading.Thread(target=lane_a), threading.Thread(target=lane_b)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []

    # The shared control-flow authority never regressed out of the T-2
    # region once a lane had reached it (the pre-fix code wrote
    # 't24_finalized' from the sibling's in-flight earlier-stage begin).
    assert snapshots, "lane B never reached its catch-up finalize"
    for stage in snapshots:
        assert _stage_rank(stage) >= _T2_REGION_MIN_RANK, stage

    audit = Storage.open(db_path)
    try:
        run = OperationsStorage(audit).load_workflow(workflow_id)
        assert run.stage.value == "awaiting_trade_approval"
        assert run.status.value in ("active", "waiting")
        assert run.consecutive_failures == 0
        assert run.last_error is None
        rows = audit.conn.execute(
            "SELECT stage, candidate_key, status FROM workflow_stage_attempts "
            "WHERE workflow_id = ? AND status = 'completed' AND stage IN "
            "('awaiting_t2_research', 't2_finalized', 'preflight_ready') "
            "ORDER BY id",
            (workflow_id,),
        ).fetchall()
        by_candidate: dict[str, set[str]] = {}
        for row in rows:
            by_candidate.setdefault(str(row["candidate_key"]), set()).add(
                str(row["stage"])
            )
        assert by_candidate["m001"] == {
            "awaiting_t2_research",
            "t2_finalized",
            "preflight_ready",
        }
        assert by_candidate["m002"] == {
            "awaiting_t2_research",
            "t2_finalized",
            "preflight_ready",
        }
        catchup = audit.conn.execute(
            "SELECT candidate_key, status FROM workflow_stage_attempts "
            "WHERE workflow_id = ? AND stage = 't24_finalized' "
            "AND candidate_key = 'm002'",
            (workflow_id,),
        ).fetchall()
        assert catchup and catchup[0]["status"] == "completed"
    finally:
        audit.close()


def _failure_success_overlap(tmp_path, *, fail_first: bool) -> None:
    """Shared body for both failure/success commit orders.

    Lane A hits a real retryable ConnectionError inside its
    candidate-scoped finalize_t2; lane B completes its own full T-2
    ladder. Whichever order the two stage transactions commit in, B's
    success must not silently clear A's durable failure/retry
    obligation, and A must retain retry authority (its next occurrence
    genuinely re-attempts and completes the failed stage)."""
    from test_operations import NOW as OPS_NOW
    from test_operations import _write_research

    db_path, workflow_id, base_actions, candidates = _production_base(
        tmp_path, both_researched=True
    )
    t2_moment = OPS_NOW + timedelta(hours=2)
    errors: list[BaseException] = []
    a_failed = threading.Event()
    b_ladder_done = threading.Event()

    def lane_a(failing: bool, fail_wait: threading.Event | None) -> None:
        actions = _HookLaneActions(
            tmp_path / "runs",
            candidates,
            failing_finalize=frozenset({"m001"}) if failing else frozenset(),
            fail_hook=(
                (lambda: fail_wait is None or fail_wait.wait(timeout=30))
                if failing
                else None
            ),
        )
        storage = None
        try:
            storage, _, service = _lane_worker(db_path, actions)
            first = service.resume(
                workflow_id, now=t2_moment, candidate_key="m001"
            )
            assert first.required_action == "research_t2"
            _write_research(actions, "m001", phase="T2")
            second = service.resume(
                workflow_id, now=t2_moment, candidate_key="m001"
            )
            if failing:
                assert second.required_action == "investigate"
                a_failed.set()
            else:
                assert second.required_action == "approve_trade"
                assert actions.finalize_t2_calls["m001"] == 2
        except BaseException as exc:
            errors.append(exc)
        finally:
            if storage is not None:
                storage.close()

    def lane_b(wait_for: threading.Event | None) -> None:
        actions = _HookLaneActions(tmp_path / "runs", candidates)
        storage = None
        try:
            storage, _, service = _lane_worker(db_path, actions)
            first = service.resume(
                workflow_id, now=t2_moment, candidate_key="m002"
            )
            assert first.required_action == "research_t2"
            _write_research(actions, "m002", phase="T2")
            if wait_for is not None:
                assert wait_for.wait(timeout=30)
            second = service.resume(
                workflow_id, now=t2_moment, candidate_key="m002"
            )
            assert second.required_action == "approve_trade"
            b_ladder_done.set()
        except BaseException as exc:
            errors.append(exc)
        finally:
            if storage is not None:
                storage.close()

    if fail_first:
        # A's retryable failure commits first; B's full-ladder success
        # completes strictly afterwards.
        threads = [
            threading.Thread(target=lane_a, args=(True, None)),
            threading.Thread(target=lane_b, args=(a_failed,)),
        ]
    else:
        # Reverse commit order: B's success lands first, then A fails.
        threads = [
            threading.Thread(target=lane_b, args=(None,)),
            threading.Thread(target=lane_a, args=(True, b_ladder_done)),
        ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)
    assert errors == []

    # --- invariant: B's success did not clear A's failure obligation ---
    audit = Storage.open(db_path)
    try:
        operations = OperationsStorage(audit)
        run = operations.load_workflow(workflow_id)
        assert run.consecutive_failures >= 1, (
            "sibling success silently cleared the failed candidate's "
            "consecutive_failures"
        )
        assert run.last_error is not None
        assert "ConnectionError" in str(run.last_error)
        failed = audit.conn.execute(
            "SELECT candidate_key, status, error FROM workflow_stage_attempts "
            "WHERE workflow_id = ? AND status = 'failed'",
            (workflow_id,),
        ).fetchall()
        assert failed and failed[0]["candidate_key"] == "m001"
        assert failed[0]["error"] is not None
    finally:
        audit.close()

    # --- A retains retry authority: a later occurrence genuinely
    # re-attempts the failed stage and completes it. ---
    lane_a(False, None)
    assert b_ladder_done.wait(timeout=30)

    audit = Storage.open(db_path)
    try:
        run = OperationsStorage(audit).load_workflow(workflow_id)
        assert run.consecutive_failures == 0
        assert run.last_error is None
        assert run.stage.value == "awaiting_trade_approval"
        completed = audit.conn.execute(
            "SELECT candidate_key, stage FROM workflow_stage_attempts "
            "WHERE workflow_id = ? AND status = 'completed' AND stage IN "
            "('t2_finalized', 'preflight_ready')",
            (workflow_id,),
        ).fetchall()
        per_candidate = {str(row["candidate_key"]) for row in completed}
        assert per_candidate == {"m001", "m002"}
    finally:
        audit.close()


def test_issue102_production_path_failure_then_success_keeps_retry_obligation(
    tmp_path,
):
    """Failure/success overlap, A-fails-first commit order."""
    _failure_success_overlap(tmp_path, fail_first=True)


def test_issue102_production_path_success_then_failure_keeps_retry_obligation(
    tmp_path,
):
    """Failure/success overlap, reverse commit order: B's success
    commits first, A's retryable failure lands afterwards and must be
    durably recorded (not masked by the earlier sibling success)."""
    _failure_success_overlap(tmp_path, fail_first=False)
