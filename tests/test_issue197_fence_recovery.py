"""Issue #197 regression suite: fence-root-cause observability and a
read-only recovery recipe for the claim-token fence.

Post-mortem gap (m015, 2026-09-12): the #127 R4 fence correctly
rejected a tokenless `daily-auto-execute` against a HEALTHY claimed
row (claim_count=1, running, unexpired lease — no ownership race),
but the blocker conflated "the worker dropped the token" with "the
row was reclaimed", and gave operators no executable recovery path
(the incident needed manual DB archaeology to reconstruct
`run_id:claimed_at`).

Fix under test (on top of the #198 relay/heartbeat double cover):
1. both fence exits (daily-run + daily-auto-execute) carry
   `fence_root_cause`: `orchestration_token_loss` (tokenless call
   against a live uncontested claim) vs `ownership_race` (row
   reclaimed/requeued/lease-expired/terminal) vs `token_malformed`
   vs `row_absent`;
2. ONLY the `orchestration_token_loss` case carries a recovery
   recipe with the token reconstructed VERBATIM from the
   authoritative row (`run_id:claimed_at`) plus the two verified
   recovery commands (read-only daily-run preflight refresh FIRST,
   then daily-auto-execute);
3. contested rows NEVER get a reconstructable token — a stale worker
   must not be handed the newer claim's identity;
4. the fence itself is unchanged: the fenced call mutates nothing,
   and the recipe is descriptive output only (never auto-executed).
"""

from datetime import UTC, datetime, timedelta

import trader.cli as cli
from trader.automation import automation_run_id, dispatch_due_t2_work
from trader.cli import CodexTraderApp
from trader.models import ExecutionMode

from test_issue198_claim_token_relay import (
    _claim_token_of,
    _fake_auto_execution_service,
    _harness,
    _hermetic_env,
)


def _durable_row(storage, workflow_id, market_id):
    return storage.conn.execute(
        """
        SELECT id, status, claimed_at, lease_expires_at, claim_count
        FROM automation_runs
        WHERE kind = 't2' AND workflow_id = ? AND scope_key = ?
        """,
        (workflow_id, market_id),
    ).fetchone()


def test_issue197_tokenless_vs_live_claim_gets_recovery_recipe(tmp_path):
    """m015 replay: tokenless daily-run + daily-auto-execute against a
    live, uncontested claim (the worker lost the token, NOT a race).
    blocker_code stays claim_token_missing, root cause is
    orchestration_token_loss, and the payload carries the verified
    recovery recipe: token reconstructed verbatim from the durable row,
    read-only refresh FIRST, auto-execute second. Zero mutation."""
    h = _harness(tmp_path)
    storage, service, app = h["storage"], h["service"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    row = _durable_row(storage, workflow_id, market_id)
    assert row["status"] == "running"
    assert row["claim_count"] == 1
    expected_token = f"{row['id']}:{row['claimed_at']}"

    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=None,
    )
    assert payload["blocker_code"] == "claim_token_missing"
    assert payload["fence_root_cause"] == "orchestration_token_loss"
    recovery = payload["recovery"]
    assert recovery["reconstructable"] is True
    assert recovery["claim_token"] == expected_token
    assert len(recovery["steps"]) == 2
    assert recovery["steps"][0].startswith("python trader.py daily-run ")
    assert "--read-only" in recovery["steps"][0]
    assert f"--claim-token {expected_token}" in recovery["steps"][0]
    assert recovery["steps"][1].startswith("python trader.py daily-auto-execute ")
    assert f"--claim-token {expected_token}" in recovery["steps"][1]
    assert payload["remote_writes_allowed"] is False
    # the fenced call mutated nothing
    assert _durable_row(storage, workflow_id, market_id)["status"] == "running"

    result = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id=market_id,
        claim_token=None,
    )
    assert result["blocker_code"] == "claim_token_missing"
    assert result["fence_root_cause"] == "orchestration_token_loss"
    assert result["recovery"]["reconstructable"] is True
    assert result["recovery"]["claim_token"] == expected_token
    assert result["remote_writes_allowed"] is False
    assert _durable_row(storage, workflow_id, market_id)["status"] == "running"
    storage.close()


def test_issue197_recovery_recipe_end_to_end(tmp_path, monkeypatch):
    """The recipe actually works: replaying its step-1 (read-only
    daily-run with the reconstructed token) refreshes the preflight
    WITHOUT tripping the fence, and step-2 (daily-auto-execute with
    the same token) passes ownership — the exact manual catch-up path
    verified in the m015 incident."""
    _hermetic_env(monkeypatch)
    h = _harness(tmp_path)
    storage, service, app = h["storage"], h["service"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    result = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id=market_id,
        claim_token=None,
    )
    token = result["recovery"]["claim_token"]

    # step 1: read-only refresh passes the fence; drive the ladder to
    # approve_trade using ONLY the token the recipe reconstructed.
    from test_end_to_end import FakeApprovalService  # noqa: F401
    from test_operations import _write_research

    for _ in range(6):
        payload = app.daily_run(
            workflow_id=workflow_id,
            source="automation",
            hours=48,
            remote_writes_allowed=False,
            market_id=market_id,
            claim_token=token,
        )
        assert payload["session_reason"] != "claim_ownership_lost"
        if payload["required_action"] == "research_t2":
            candidate_key = service.candidate_key_for_market(
                workflow_id, market_id
            )
            _write_research(h["actions"], candidate_key, phase="T2")
            continue
        break
    assert payload["required_action"] == "approve_trade"

    # step 2: auto-execute passes ownership (FakeAutoExecutionService)
    _fake_auto_execution_service(monkeypatch, app)
    executed = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id=market_id,
        claim_token=token,
    )
    assert executed.get("session_reason") != "claim_ownership_lost"
    assert executed["remote_order_id"] == "remote-198"
    storage.close()


def test_issue197_reclaimed_row_never_hands_reconstructed_token(tmp_path):
    """Ownership race guard: after a newer tick reclaimed the row
    (claim_count=2, new claim stamp), a tokenless call is classified
    ownership_race and the recovery is explicitly NOT reconstructable —
    a stale worker must never adopt the newer claim's identity."""
    h = _harness(tmp_path)
    storage, operations, app = h["storage"], h["operations"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    later = h["scheduled_for"] + timedelta(minutes=70)
    reclaim = dispatch_due_t2_work(operations, now=later)
    assert [job.market_id for job in reclaim.claimed] == ["market-1"]
    assert _durable_row(storage, workflow_id, market_id)["claim_count"] == 2

    app._wall_clock = lambda: later
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=None,
    )
    assert payload["blocker_code"] == "claim_token_missing"
    assert payload["fence_root_cause"] == "ownership_race"
    assert payload["recovery"]["reconstructable"] is False
    assert "claim_token" not in payload["recovery"]

    result = app.daily_auto_execute(
        workflow_id=workflow_id,
        market_id=market_id,
        claim_token=None,
    )
    assert result["fence_root_cause"] == "ownership_race"
    assert result["recovery"]["reconstructable"] is False
    storage.close()


def test_issue197_released_lease_tokenless_is_ownership_race(tmp_path):
    """Lease-expired-but-not-yet-reclaimed (running, single claim,
    lease past) tokenless call: the original claim is dead — classify
    ownership_race, no reconstructable recipe."""
    h = _harness(tmp_path)
    storage, app = h["storage"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    expired = h["scheduled_for"] + timedelta(minutes=61)
    app._wall_clock = lambda: expired
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=None,
    )
    assert payload["fence_root_cause"] == "ownership_race"
    assert payload["recovery"]["reconstructable"] is False
    storage.close()


def test_issue197_requeued_row_tokenless_is_ownership_race(
    tmp_path, monkeypatch
):
    """Budget-defer released the claim (status scheduled, claimed_at
    NULL): tokenless call is ownership_race, never a recipe."""
    _hermetic_env(monkeypatch)
    h = _harness(tmp_path)
    storage, app = h["storage"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    app._wall_clock = lambda: h["scheduled_for"] + timedelta(seconds=830)
    payload = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=h["claim_token"],
    )
    assert payload["session_reason"] == "budget_deferred"
    assert _durable_row(storage, workflow_id, market_id)["status"] == "scheduled"

    app._wall_clock = lambda: h["scheduled_for"] + timedelta(seconds=900)
    tokenless = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=None,
    )
    assert tokenless["blocker_code"] == "claim_token_missing"
    assert tokenless["fence_root_cause"] == "ownership_race"
    assert tokenless["recovery"]["reconstructable"] is False
    storage.close()


def test_issue197_superseded_and_malformed_token_root_causes(tmp_path):
    """Presented-but-rejected tokens split into token_malformed vs
    ownership_race; neither gets a reconstructable recipe."""
    h = _harness(tmp_path)
    storage, app = h["storage"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    malformed = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token="not-a-token",
    )
    assert malformed["blocker_code"] == "claim_token_superseded"
    assert malformed["fence_root_cause"] == "token_malformed"
    assert malformed["recovery"]["reconstructable"] is False

    stale = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=f"{_durable_row(storage, workflow_id, market_id)['id']}"
        ":1999-01-01T00:00:00Z",
    )
    assert stale["blocker_code"] == "claim_token_superseded"
    assert stale["fence_root_cause"] == "ownership_race"
    assert stale["recovery"]["reconstructable"] is False
    storage.close()


def test_issue197_terminal_row_tokenless_reason_names_terminal(
    tmp_path, monkeypatch
):
    """P3-1 regression: a tokenless call against a TERMINAL durable row
    stays ownership_race (no recipe), and the reason explicitly says
    the row is terminal — instead of the misleading 'reclaimed,
    requeued, terminal, or lease expired' catch-all that implies a
    future dispatcher tick might rearm it."""
    _hermetic_env(monkeypatch)
    h = _harness(tmp_path)
    storage, app = h["storage"], h["app"]
    workflow_id, market_id = h["workflow_id"], "market-1"

    storage.conn.execute(
        "UPDATE automation_runs SET status = 'missed' "
        "WHERE kind = 't2' AND workflow_id = ? AND scope_key = ?",
        (workflow_id, market_id),
    )
    storage.conn.commit()

    tokenless = app.daily_run(
        workflow_id=workflow_id,
        source="automation",
        hours=48,
        remote_writes_allowed=False,
        market_id=market_id,
        claim_token=None,
    )
    assert tokenless["blocker_code"] == "claim_token_missing"
    assert tokenless["fence_root_cause"] == "ownership_race"
    assert tokenless["recovery"]["reconstructable"] is False
    assert "TERMINAL" in tokenless["recovery"]["reason"]
    # the catch-all "recovery belongs to the next fixed dispatcher
    # tick" wording must NOT appear for terminal rows — nothing to rearm
    assert "recovery belongs to the next" not in tokenless["recovery"]["reason"]
    assert "requeued" not in tokenless["recovery"]["reason"]
    storage.close()
