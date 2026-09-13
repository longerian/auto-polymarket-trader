"""Issue #198: T-2 dispatch lease heartbeat renewal regression tests.

Root cause (m015/m022): t2-dispatch hands the worker a 60-minute lease
(T2_DISPATCH_LEASE_MINUTES). A long multi-stage worker flow (research →
rerun → auto-execute) can outlive that lease; reconcile_t2_occurrences
then rearms the running row to scheduled (claim cleared), and the
worker's daily-auto-execute call — still carrying the ORIGINAL claim
token — is rejected by the #127 R4 fence with
"claim ownership lost before auto execution" (fail-closed, zero remote
writes, but the trade is lost).

Fix (plan A, lease heartbeat): every candidate-scoped daily-run
(source=automation + market) whose claim token still matches the live
running row atomically renews lease_expires_at = now + 60min via CAS
(WHERE status='running' AND claimed_at=token stamp). Renewal failure is
non-blocking (pre-#198 lease state) and the R4 fence semantics in
validate_t2_claim_token are NOT weakened in any way.
"""

from datetime import datetime, timedelta, timezone

from trader.automation import (
    T2_DISPATCH_LEASE_MINUTES,
    dispatch_due_t2_work,
    reconcile_t2_occurrences,
    renew_t2_claim_lease,
    validate_t2_claim_token,
)

UTC = timezone.utc
NOW = datetime(2026, 7, 20, 12, 0, tzinfo=UTC)


def _setup_claimed(tmp_path):
    """Shared fixture: one candidate workflow with a live T-2 claim.

    Returns (storage, operations, service, workflow_id, token,
    claimed_row) where token is the REAL handoff token embedded in the
    dispatcher command for the claimed row.
    """
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage
    from trader.storage import Storage
    from test_operations import HardenedFakeActions, _write_research

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    operations = OperationsStorage(storage)
    kickoff = NOW + timedelta(hours=4)
    actions = HardenedFakeActions(
        tmp_path / "runs", candidates=(("m001", "market-1", kickoff),)
    )
    service = DailyOperationsService(operations, actions)
    scheduled_for = kickoff - timedelta(hours=2)
    created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
    _write_research(actions, "m001")
    service.resume(created.workflow_id, now=NOW)
    tick = dispatch_due_t2_work(operations, now=scheduled_for)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    token = tick.claimed[0].command.split("--claim-token ", 1)[1].split()[0]
    row = storage.conn.execute(
        "SELECT id, status, claimed_at, lease_expires_at, claim_count "
        "FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row["status"] == "running"
    return storage, operations, service, created.workflow_id, token, row


def test_i198_matching_token_renews_lease(tmp_path):
    """(a) A worker whose token matches the live running row renews the
    lease: lease_expires_at moves to now + 60min; status, claimed_at and
    claim_count are untouched."""
    storage, operations, _service, workflow_id, token, row = _setup_claimed(
        tmp_path
    )
    original_expiry = str(row["lease_expires_at"])
    heartbeat_at = NOW + timedelta(minutes=40)  # mid-flow, 20min left

    assert renew_t2_claim_lease(
        operations,
        workflow_id=workflow_id,
        market_id="market-1",
        claim_token=token,
        now=heartbeat_at,
    ) is True

    after = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, claim_count "
        "FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert after["status"] == "running"
    assert str(after["claimed_at"]) == str(row["claimed_at"])
    assert int(after["claim_count"]) == int(row["claim_count"])
    expected = (heartbeat_at + timedelta(minutes=T2_DISPATCH_LEASE_MINUTES)).strftime(
        "%Y-%m-%dT%H:%M"
    )
    assert str(after["lease_expires_at"]) != original_expiry
    assert str(after["lease_expires_at"]).startswith(expected)
    storage.close()


def test_i198_mismatched_token_or_scheduled_row_never_renews(tmp_path):
    """(b) Fence integrity: a stale token (wrong claimed_at stamp), a
    mismatched run id, a rearmed scheduled row, and a missing token all
    fail the CAS — nothing is renewed, and validate_t2_claim_token keeps
    its exact fail-closed behavior for each of those shapes."""
    storage, operations, _s, workflow_id, token, row = _setup_claimed(tmp_path)
    run_id, stamp = token.split(":", 1)

    # Stale stamp (a newer worker owns the row under a different stamp).
    assert (
        renew_t2_claim_lease(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=f"{run_id}:2099-01-01T00:00:00Z",
            now=NOW + timedelta(minutes=10),
        )
        is False
    )
    # Wrong run id / missing token.
    assert (
        renew_t2_claim_lease(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=None,
            now=NOW + timedelta(minutes=10),
        )
        is False
    )
    assert (
        renew_t2_claim_lease(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token="bogus",
            now=NOW + timedelta(minutes=10),
        )
        is False
    )

    # Rearmed scheduled row (reconcile reclaimed the expired lease):
    # renewal must fail AND the R4 fence must still reject the stale
    # token — the reclaim belongs to the next fixed tick's worker.
    later = NOW + timedelta(hours=4, minutes=75)
    reconcile_t2_occurrences(operations, now=later)
    rearmed = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert rearmed["status"] == "scheduled"
    assert rearmed["claimed_at"] is None
    assert rearmed["lease_expires_at"] is None
    assert (
        renew_t2_claim_lease(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=token,
            now=later + timedelta(minutes=1),
        )
        is False
    )
    assert (
        validate_t2_claim_token(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=token,
        )
        is False
    )
    final = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert final["status"] == "scheduled"  # untouched by the renewal attempt
    assert final["lease_expires_at"] is None
    storage.close()


def test_i198_renewed_lease_blocks_reconcile_rearm_and_token_validates(tmp_path):
    """(c) End-to-end #198 regression: with the heartbeat applied, a
    worker whose flow outlives the ORIGINAL 60-minute lease is NOT
    rearmed by reconcile (the renewal pushed the expiry out), and its
    original token still passes validate_t2_claim_token — no
    "claim ownership lost" at the auto-execute tail."""
    storage, operations, _s, workflow_id, token, row = _setup_claimed(tmp_path)
    claimed_at_time = NOW + timedelta(hours=2)  # scheduled_for == claim tick

    # Original lease would expire here (claim + 75min); the worker's
    # daily-run heartbeat at claim + 45min renewed it for another 60.
    heartbeat_at = claimed_at_time + timedelta(minutes=45)
    assert (
        renew_t2_claim_lease(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=token,
            now=heartbeat_at,
        )
        is True
    )
    # Original expiry passed, but the renewed lease is still live:
    # reconcile must leave the running row alone.
    past_original_lease = claimed_at_time + timedelta(minutes=75)
    reconcile_t2_occurrences(operations, now=past_original_lease)
    row_after = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at FROM automation_runs "
        "WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row_after["status"] == "running"
    assert str(row_after["claimed_at"]) == str(row["claimed_at"])
    # The worker's ORIGINAL token still validates (ownership intact).
    assert (
        validate_t2_claim_token(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=token,
        )
        is True
    )
    # And without the heartbeat the same timeline WOULD have rearmed
    # (control: the renewal is what made the difference).
    storage.conn.execute(
        "UPDATE automation_runs SET lease_expires_at = ? "
        "WHERE scope_key = 'market-1'",
        (str(row["lease_expires_at"]),),
    )
    storage.conn.commit()
    reconcile_t2_occurrences(operations, now=past_original_lease)
    control = storage.conn.execute(
        "SELECT status FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert control["status"] == "scheduled"
    storage.close()


def test_i198_concurrent_reclaim_heartbeat_does_not_adopt_new_owner(tmp_path):
    """(d) Concurrency CAS: worker A's flow stalls past its lease,
    reconcile rearms and worker B reclaims (claim_count=2, new stamp).
    A's late heartbeat with A's ORIGINAL token must miss — it can never
    extend B's lease or adopt B's identity — and B's row survives
    untouched."""
    storage, operations, _s, workflow_id, token_a, row_a = _setup_claimed(tmp_path)
    claimed_at_time = NOW + timedelta(hours=2)  # scheduled_for == claim tick

    # A stalls past its 60-minute lease; reconcile rearms; B reclaims.
    later = claimed_at_time + timedelta(minutes=75)
    reconcile_t2_occurrences(operations, now=later)
    tick_b = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in tick_b.claimed] == ["market-1"]
    row_b = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, claim_count "
        "FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert row_b["status"] == "running"
    assert int(row_b["claim_count"]) == int(row_a["claim_count"]) + 1
    assert str(row_b["claimed_at"]) != str(row_a["claimed_at"])

    # A's stale heartbeat: CAS must miss; B's fresh lease survives.
    assert (
        renew_t2_claim_lease(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=token_a,
            now=later + timedelta(minutes=30),
        )
        is False
    )
    after = storage.conn.execute(
        "SELECT status, claimed_at, lease_expires_at, claim_count "
        "FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert after["status"] == "running"
    assert str(after["claimed_at"]) == str(row_b["claimed_at"])
    assert str(after["lease_expires_at"]) == str(row_b["lease_expires_at"])
    assert int(after["claim_count"]) == int(row_b["claim_count"])
    # R4 fence still rejects A's stale token against B's live claim.
    assert (
        validate_t2_claim_token(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=token_a,
        )
        is False
    )
    storage.close()


def test_i198_daily_run_heartbeat_wired_and_non_blocking(tmp_path, monkeypatch):
    """The production daily-run path performs the heartbeat: the renewal
    helper is invoked with the caller's live token (wiring), and a
    heartbeat exception is swallowed (non-blocking: the flow continues
    exactly as pre-#198). Fence stays intact for a stale token."""
    import trader.cli as cli

    storage, operations, service, workflow_id, token, row = _setup_claimed(tmp_path)

    calls = []
    real_renew = cli.renew_t2_claim_lease

    def _spy(operations_, **kwargs):
        calls.append(dict(kwargs))
        return real_renew(operations_, **kwargs)

    monkeypatch.setattr(cli, "renew_t2_claim_lease", _spy)

    heartbeat_at = NOW + timedelta(hours=2, minutes=50)  # claim + 50min
    app = cli.CodexTraderApp(
        config_path=_auto_config(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: heartbeat_at,
    )
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    assert payload.get("session_reason") != "claim_ownership_lost"
    assert len(calls) == 1
    assert calls[0]["workflow_id"] == workflow_id
    assert calls[0]["market_id"] == "market-1"
    assert calls[0]["claim_token"] == token

    # Non-blocking: a heartbeat that raises must not break daily-run.
    def _boom(operations_, **kwargs):
        raise RuntimeError("storage hiccup")

    monkeypatch.setattr(cli, "renew_t2_claim_lease", _boom)
    payload2 = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    assert "error" not in payload2
    assert payload2.get("command") == "daily-run"
    storage.close()


def test_i198_terminal_rows_never_renew(tmp_path):
    """#201 review P3-1: a row already driven to a terminal outcome
    (completed/failed/missed) must fail the renewal CAS — there is no
    live lease to extend, and the UPDATE's status='running' guard
    keeps it that way. The token may still validate for payload reads
    (R4 terminal replay), but renewal stays a miss and the row is
    untouched."""
    for terminal in ("completed", "failed", "missed"):
        case_dir = tmp_path / terminal
        case_dir.mkdir()
        storage, operations, _s, workflow_id, token, row = _setup_claimed(case_dir)
        storage.conn.execute(
            "UPDATE automation_runs SET status = ? WHERE scope_key = 'market-1'",
            (terminal,),
        )
        storage.conn.commit()
        assert (
            renew_t2_claim_lease(
                operations,
                workflow_id=workflow_id,
                market_id="market-1",
                claim_token=token,
                now=NOW + timedelta(minutes=10),
            )
            is False
        )
        after = storage.conn.execute(
            "SELECT status, claimed_at, lease_expires_at FROM automation_runs "
            "WHERE scope_key = 'market-1'"
        ).fetchone()
        assert after["status"] == terminal
        assert str(after["claimed_at"]) == str(row["claimed_at"])
        assert str(after["lease_expires_at"]) == str(row["lease_expires_at"])
        storage.close()


def test_i198_renewal_scoped_to_candidate_gate_no_useless_cas(
    tmp_path, monkeypatch
):
    """#201 review P3-2: the heartbeat CAS is invoked ONLY under the
    candidate-level gate (source=automation + market). A non-candidate
    daily-run carrying a claim token (manual source / no market scope)
    must not fire the guaranteed-miss renewal at all — zero useless DB
    writes. Automation+market with a token still fires exactly once."""
    import trader.cli as cli

    storage, operations, service, workflow_id, token, _row = _setup_claimed(
        tmp_path
    )

    calls = []
    monkeypatch.setattr(
        cli, "renew_t2_claim_lease", lambda operations_, **kwargs: calls.append(1)
    )

    app = cli.CodexTraderApp(
        config_path=_auto_config(tmp_path),
        db_path=tmp_path / "trader.db",
        operations_builder=lambda a, hours: service,
        wall_clock=lambda: NOW + timedelta(hours=3),
    )
    # Interactive source + token: outside the gate — no renewal call.
    app.daily_run(
        workflow_id=workflow_id,
        source="interactive",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    assert calls == []
    # Automation source but no market scope: still outside the gate.
    app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        claim_token=token,
    )
    assert calls == []
    # Candidate-level (automation + market + token): fires exactly once.
    app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id="market-1",
        claim_token=token,
    )
    assert len(calls) == 1
    storage.close()


def test_i198_naive_now_rejected(tmp_path):
    """#201 review P3-3 (#202 timezone discipline): a naive `now` must
    be rejected with ValueError BEFORE any DB write — same guard as
    every other time-boundary helper."""
    import pytest

    storage, operations, _s, workflow_id, token, _row = _setup_claimed(tmp_path)
    naive = datetime(2026, 7, 20, 12, 10)  # no tzinfo
    with pytest.raises(ValueError, match="timezone-aware"):
        renew_t2_claim_lease(
            operations,
            workflow_id=workflow_id,
            market_id="market-1",
            claim_token=token,
            now=naive,
        )
    # Rejected before the CAS: lease state untouched.
    after = storage.conn.execute(
        "SELECT lease_expires_at FROM automation_runs WHERE scope_key = 'market-1'"
    ).fetchone()
    assert after["lease_expires_at"] is not None
    storage.close()


def _auto_config(tmp_path):
    from test_end_to_end import _daily_config

    return _daily_config(tmp_path)
