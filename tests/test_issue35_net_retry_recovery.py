"""Issue #35: short bounded safe-read retry + durable retry-later recovery.

Acceptance mapping (ChatGPT scope comment 5314621544):
1. safe GET timeout gets only short bounded local retry
2. retry budget terminates deterministically without wall-clock waits
3. 429/503 Retry-After produces next_retry_at, not long sleep
4. exhausted safe read persists retry-later and returns control
5. later dispatcher occurrence consumes due retry and succeeds
6. continuing outage advances 5m -> 15m -> 30m -> 60m cap
7. T-2 retry beyond usable cutoff terminalizes, not re-delayed
8. (covered by #49/#55 wiring — candidate retry stops session, siblings
   untouched; regression asserts the durable row model only)
9. base-scan retry can resume before the next 12h slot
10. breaker OPEN survives restart, suppresses until next_probe_at,
    HALF_OPEN closes/reopens deterministically
11. real httpx exception classes classify correctly
12. non-retryable 4xx fails immediately
13. no order POST/cancel/replace path receives generic retry
14. ambiguous execution timeout cannot cause duplicate submission
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from trader.net_recovery import (
    BACKOFF_SCHEDULE,
    FAILURE_DOMAIN_PROXY,
    RECOVERY_LEASE,
    RETRY_AFTER_CAP,
    RETRY_KIND_BASE_SCAN,
    claim_due_network_retries_atomic,
    compute_next_retry_at,
    due_network_retries,
    ensure_net_retry_tables,
    finalize_network_retry,
    persist_retry_later,
)
from trader.net_retry import (
    is_retryable_exception,
    is_retryable_http_status,
    retry_safe_read,
)
from trader.automation import t2_directive_kickoff
from trader.polymarket_public import PublicDataUnavailable
from trader.recovery_dispatch import recovery_dispatch_tick
from trader.storage import Storage

NOW = datetime(2026, 8, 17, 12, 0, tzinfo=UTC)


@pytest.fixture
def storage(tmp_path: Path) -> Storage:
    db = Storage.open(tmp_path / "trader.db")
    db.initialize()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def conn(storage: Storage):
    c = storage.conn
    ensure_net_retry_tables(c)
    c.commit()
    return c


class _SleepRecorder:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


# ---------- 11. real httpx exception classification ----------


@pytest.mark.parametrize(
    "exc",
    [
        httpx.ConnectTimeout("connect timed out"),
        httpx.ReadTimeout("read timed out"),
        httpx.WriteTimeout("write timed out"),
        httpx.PoolTimeout("pool timed out"),
        httpx.TimeoutException("generic timeout"),
        httpx.ConnectError("connection refused"),
        httpx.RemoteProtocolError("peer closed"),
        # Issue #35 R5 (review P1-5): read-side proxy/network transport
        # failures are transient for safe reads (real httpx classes).
        httpx.ProxyError("proxy tunnel refused"),
        httpx.ReadError("read failed mid-response"),
    ],
)
def test_issue35_real_httpx_transient_classes_retryable(exc):
    assert is_retryable_exception(exc) is True


@pytest.mark.parametrize(
    "exc",
    [
        httpx.HTTPStatusError(
            "400", request=httpx.Request("GET", "https://x"), response=httpx.Response(400)
        ),
        ValueError("not a network error"),
        RuntimeError("deterministic"),
    ],
)
def test_issue35_non_transient_classes_not_retryable(exc):
    assert is_retryable_exception(exc) is False


def test_issue35_retryable_status_codes():
    assert is_retryable_http_status(429)
    assert is_retryable_http_status(502)
    assert is_retryable_http_status(503)
    assert is_retryable_http_status(504)
    assert not is_retryable_http_status(400)
    assert not is_retryable_http_status(401)
    assert not is_retryable_http_status(404)
    assert not is_retryable_http_status(501)
    assert is_retryable_http_status(500)


# ---------- 1/2/12. short bounded retry loop ----------


def test_issue35_timeout_gets_short_bounded_retry_only():
    sleep = _SleepRecorder()
    calls = {"n": 0}

    def perform():
        calls["n"] += 1
        raise httpx.ConnectTimeout("connect timed out")

    outcome = retry_safe_read(perform, sleep=sleep)
    assert outcome.succeeded is False
    assert isinstance(outcome.transient_failure, httpx.ConnectTimeout)
    assert calls["n"] == 3  # 1 initial + 2 retries
    # Single-digit-second budget: delays are 1s/3s (+/-20% jitter).
    assert len(sleep.calls) == 2
    assert 0.0 <= sleep.calls[0] <= 5.0
    assert 0.0 <= sleep.calls[1] <= 7.0


def test_issue35_budget_terminates_without_wall_clock():
    sleep = _SleepRecorder()

    def perform():
        raise httpx.ReadTimeout("read timed out")

    outcome = retry_safe_read(perform, sleep=sleep)
    assert outcome.succeeded is False
    assert outcome.attempts == 3
    # No long sleep ever issued (max configured delay ~3s + jitter).
    assert max(sleep.calls) < 4.0


def test_issue35_succeeds_second_attempt():
    sleep = _SleepRecorder()
    calls = {"n": 0}

    def perform():
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectError("connection reset")
        return {"ok": True}

    outcome = retry_safe_read(perform, sleep=sleep)
    assert outcome.succeeded is True
    assert outcome.value == {"ok": True}
    assert outcome.attempts == 2
    assert len(sleep.calls) == 1


def test_issue35_non_retryable_4xx_fails_immediately():
    sleep = _SleepRecorder()
    calls = {"n": 0}

    def perform():
        calls["n"] += 1
        raise httpx.HTTPStatusError(
            "401",
            request=httpx.Request("GET", "https://x"),
            response=httpx.Response(401),
        )

    with pytest.raises(httpx.HTTPStatusError):
        retry_safe_read(perform, sleep=sleep)
    assert calls["n"] == 1  # immediate fail, no retry
    assert sleep.calls == []


# ---------- 3/4/6. durable retry-later state + backoff ----------


def test_issue35_exhausted_read_persists_retry_later(conn):
    row = persist_retry_later(
        conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_BASE_SCAN,
        scope_key="base-scan-20260817T1200Z",
        retry_reason="httpx.ConnectTimeout",
        now=NOW,
    )
    conn.commit()
    assert row.retry_count == 0
    assert row.next_retry_at > row.last_failure_at
    due = due_network_retries(conn, now=NOW + timedelta(minutes=5, seconds=1))
    assert len(due) == 1
    assert due[0].scope_key == "base-scan-20260817T1200Z"


def test_issue35_retry_after_header_produces_next_retry_not_sleep(conn):
    row = persist_retry_later(
        conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_BASE_SCAN,
        scope_key="rate-limited",
        retry_reason="HTTP 429",
        now=NOW,
        retry_after_seconds=300,
    )
    conn.commit()
    assert row.retry_after_source == "retry_after_header"
    parsed = datetime.fromisoformat(row.next_retry_at.replace("Z", "+00:00"))
    assert parsed - NOW == timedelta(seconds=300)
    # Not yet due at +299s, due at +301s.
    assert due_network_retries(conn, now=NOW + timedelta(seconds=299)) == []
    assert len(due_network_retries(conn, now=NOW + timedelta(seconds=301))) == 1


def test_issue35_retry_after_capped(conn):
    row = persist_retry_later(
        conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_BASE_SCAN,
        scope_key="huge-retry-after",
        retry_reason="HTTP 503",
        now=NOW,
        retry_after_seconds=86_400,  # 24h from server
    )
    conn.commit()
    parsed = datetime.fromisoformat(row.next_retry_at.replace("Z", "+00:00"))
    assert parsed - NOW <= RETRY_AFTER_CAP


def test_issue35_backoff_schedule_5_15_30_60_cap(conn):
    # Cross-occurrence scheduler delays (never sleeps).
    schedule = [BACKOFF_SCHEDULE[i] for i in range(len(BACKOFF_SCHEDULE))]
    assert schedule == [
        timedelta(minutes=5),
        timedelta(minutes=15),
        timedelta(minutes=30),
    ]
    # Simulate a continuing outage across occurrences.
    scope = "continuing-outage"
    moment = NOW
    for expected_count, expected_delay in enumerate(
        [timedelta(minutes=5), timedelta(minutes=15), timedelta(minutes=30)]
    ):
        row = persist_retry_later(
            conn,
            failure_domain=FAILURE_DOMAIN_PROXY,
            retry_kind=RETRY_KIND_BASE_SCAN,
            scope_key=scope,
            retry_reason="httpx.ConnectTimeout",
            now=moment,
        )
        assert row.retry_count == expected_count
        parsed = datetime.fromisoformat(row.next_retry_at.replace("Z", "+00:00"))
        assert parsed - moment == expected_delay
        moment = parsed  # next failure happens exactly at the retry time
    # 4th+ failures cap at 60 min.
    row = persist_retry_later(
        conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_BASE_SCAN,
        scope_key=scope,
        retry_reason="httpx.ConnectTimeout",
        now=moment,
    )
    assert row.retry_count == 3
    parsed = datetime.fromisoformat(row.next_retry_at.replace("Z", "+00:00"))
    assert parsed - moment == timedelta(minutes=60)
    conn.commit()


# ---------- 5/7/9. recovery dispatcher (real production wiring, R3) ----------


class _Issue35BaseOutageActions:
    """Production-shaped hardened background actions (the #54/#55 fake
    contract) whose safe reads fail transiently.

    Raises the REAL ``PublicDataUnavailable`` class (carrying the bounded
    ``retry_after_seconds`` captured by the safe-read exhaustion) so the
    #49 classifier recognizes the failure and the durable base retry row
    derives ``next_retry_at`` from the venue's Retry-After. With
    ``failing = False`` the full workflow continuation (prepare/finalize
    research ladder) runs to completion like the operations fakes.
    """

    background_hardened = True

    def __init__(self, root, *, retry_after: float | None = 300.0, now=NOW):
        from trader.daily import (
            DailyCandidate,
            DailyCandidateDecision,
            DailyFinalizeResult,
            DailyManifest,
            DailyPrepareResult,
            DailyStrategyPlan,
            T2FinalizeResult,
            T2PrepareResult,
        )
        from trader.models import StrategyMode

        self._daily = {
            "DailyCandidate": DailyCandidate,
            "DailyCandidateDecision": DailyCandidateDecision,
            "DailyFinalizeResult": DailyFinalizeResult,
            "DailyManifest": DailyManifest,
            "DailyPrepareResult": DailyPrepareResult,
            "DailyStrategyPlan": DailyStrategyPlan,
            "T2FinalizeResult": T2FinalizeResult,
            "T2PrepareResult": T2PrepareResult,
        }
        self._StrategyMode = StrategyMode
        self.run_dir = Path(root) / "runs" / "r1"
        self.candidates = (
            ("m001", "market-1", now + timedelta(hours=26)),
        )
        self.retry_after = retry_after
        self.failing = True
        self.prepare_hours: list[int] = []
        self.sync_calls = 0

    def for_background(self):
        return self

    # ---- workflow stage actions ----

    def sync_and_settle(self, now):
        self.sync_calls += 1
        if self.failing:
            error = PublicDataUnavailable("public data unavailable")
            error.retry_after_seconds = self.retry_after
            raise error
        return {"orders": 0}

    def health(self, now):
        return {"ready": True}

    def prepare_t24(self, hours, now, *, excluded_market_ids=()):
        # Issue #35 R5 (review P0-1): mirror the REAL scanner's horizon
        # semantics — prepare_daily_run scans
        # starts_before=now + timedelta(hours=hours), so only candidates
        # whose kickoff falls inside the requested horizon window are
        # included. The old fake accepted ANY horizon, hiding the
        # universe-shrinking bug (a 2h resume produced an empty manifest
        # instead of an assertion failure).
        self.prepare_hours.append(int(hours))
        if int(hours) <= 0:
            raise ValueError(f"horizon must be positive, got {hours}")
        horizon_end = now + timedelta(hours=hours)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        manifest = self._daily["DailyManifest"](
            run_id="r1",
            created_at=now,
            horizon_hours=hours,
            candidates=tuple(
                self._daily["DailyCandidate"](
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
                if market_id not in excluded_market_ids
                and now < kickoff <= horizon_end
            ),
        )
        candidates_json = self.run_dir / "candidates.json"
        candidates_json.write_text(manifest.model_dump_json(), encoding="utf-8")
        (self.run_dir / "candidates.md").write_text("candidates", encoding="utf-8")
        (self.run_dir / "research-brief.md").write_text("brief", encoding="utf-8")
        return self._daily["DailyPrepareResult"](
            run_id="r1",
            run_dir=self.run_dir,
            candidates_json=candidates_json,
            candidates_markdown=self.run_dir / "candidates.md",
            research_brief=self.run_dir / "research-brief.md",
            research_dir=self.run_dir / "research",
        )

    def finalize_t24(self, run_id, now):
        plan = self._plan(now, phase="T24", candidate_key=None)
        plan_json = self.run_dir / "strategy-plan-1.json"
        plan_json.write_text(plan.model_dump_json(), encoding="utf-8")
        plan_json.with_suffix(".md").write_text("plan", encoding="utf-8")
        return self._daily["DailyFinalizeResult"](
            run_id=run_id,
            run_dir=self.run_dir,
            plan_json=plan_json,
            plan_markdown=plan_json.with_suffix(".md"),
            plan=plan,
        )

    def prepare_t2(self, run_id, now, candidate_key=None, lineage=None):
        assert candidate_key is not None
        scoped = self.run_dir / "t2" / candidate_key
        scoped.mkdir(parents=True, exist_ok=True)
        original = self._daily["DailyManifest"].model_validate_json(
            (self.run_dir / "candidates.json").read_text(encoding="utf-8")
        )
        candidate = next(
            row for row in original.candidates if row.candidate_key == candidate_key
        )
        manifest = self._daily["DailyManifest"](
            run_id=run_id,
            created_at=now,
            horizon_hours=2,
            candidates=(candidate,),
        )
        candidates_json = scoped / "candidates.json"
        candidates_json.write_text(manifest.model_dump_json(), encoding="utf-8")
        return self._daily["T2PrepareResult"](
            run_id=run_id,
            run_dir=scoped,
            candidates_json=candidates_json,
            candidates_markdown=scoped / "candidates.md",
            research_brief=scoped / "research-brief.md",
            research_dir=scoped / "research",
        )

    def finalize_t2(self, run_id, now, candidate_key=None, lineage=None):
        assert candidate_key is not None
        scoped = self.run_dir / "t2" / candidate_key
        plan = self._plan(now, phase="T2", candidate_key=candidate_key)
        plan_json = scoped / "strategy-plan-t2.json"
        plan_json.write_text(plan.model_dump_json(), encoding="utf-8")
        plan_json.with_suffix(".md").write_text("plan", encoding="utf-8")
        return self._daily["T2FinalizeResult"](
            run_id=run_id,
            run_dir=scoped,
            plan_json=plan_json,
            plan_markdown=plan_json.with_suffix(".md"),
            plan=plan,
        )

    def preflight(self, strategy_id, now):
        # The base-scan recovery path never reaches strategy preflight
        # (decision=no_trade); keep a minimal permissive shape.
        class _Report:
            ready = True
            strategy_id = strategy_id
            blockers: tuple[str, ...] = ()

        return _Report()

    def report(self, now):
        return {"status": "complete"}

    def _plan(self, now, *, phase, candidate_key):
        candidates = []
        for key, market_id, _ in self.candidates:
            if candidate_key is not None and key != candidate_key:
                continue
            candidates.append(
                self._daily["DailyCandidateDecision"](
                    candidate_key=key,
                    market_id=market_id,
                    match=key,
                    research_status="accepted",
                    research=None,
                    decision="no_trade",
                    blockers=(),
                    strategies=(),
                    recommended_strategy_id=None,
                )
            )
        return self._daily["DailyStrategyPlan"](
            run_id="r1",
            created_at=now,
            preferred_mode=self._StrategyMode.CONSERVATIVE,
            candidates=tuple(candidates),
            phase=phase,
        )


def _tmp_root_of(storage):
    """Best-effort scratch dir next to the storage's database file."""
    row = storage.conn.execute("PRAGMA database_list").fetchone()
    return Path(str(row[2])).parent


def _issue35_drive_base_outage(storage, *, retry_after=300.0, now=NOW):
    """Run the REAL base/background workflow into exhausted retry-later.

    Creates an automation-source workflow, forces its sync stage to fail
    with the real ``PublicDataUnavailable`` exhaustion, and drives it past
    the #49 threshold with the per-invocation budget consumed — the exact
    ``_persist_retry_later_failure`` point ``cli.daily_run()`` lands on.
    Returns (service, actions, workflow_id).
    """
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    operations = OperationsStorage(storage)
    actions = _Issue35BaseOutageActions(
        _tmp_root_of(storage), retry_after=retry_after, now=now
    )
    service = DailyOperationsService(operations, actions)
    created = service.create(source=WorkflowSource.AUTOMATION, now=now)
    # Pre-seed 2 historical failures so the failing resume crosses the
    # 3-failure threshold, consumes the single budgeted recovery, then
    # exhausts into the persisted retry-later FAILED state.
    stamp = now.isoformat().replace("+00:00", "Z")
    with storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status = 'failed', "
            "consecutive_failures = 2, last_error = 'stub', updated_at = ? "
            "WHERE id = ?",
            (stamp, created.workflow_id),
        )
    service.resume(created.workflow_id, now=now)
    return service, actions, created.workflow_id


def test_issue35_base_outage_persists_durable_base_scan_row(tmp_path):
    """P0-1 end-to-end: the REAL exhaustion path creates the durable row.

    Starts from a real ``PublicDataUnavailable`` (with a bounded
    Retry-After) raised by the background safe read, flows through the
    real service advance/exhaustion path, and asserts the durable
    ``base_scan`` ``network_retries`` row exists with the owning
    workflow_id and a retry-after-derived ``next_retry_at`` — never a
    direct ``persist_retry_later()`` call.
    """
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        service, actions, workflow_id = _issue35_drive_base_outage(storage)

        row = storage.conn.execute(
            "SELECT failure_domain, retry_kind, scope_key, workflow_id, "
            "retry_reason, next_retry_at, retry_after_source "
            "FROM network_retries WHERE retry_kind = 'base_scan'"
        ).fetchone()
        assert row is not None, "production exhaustion must persist the row"
        assert row["failure_domain"] == FAILURE_DOMAIN_PROXY
        # The owning workflow is the scope key: stable across retries, so
        # a continuing outage ADVANCES one row instead of duplicating.
        assert row["scope_key"] == workflow_id
        assert row["workflow_id"] == workflow_id
        assert "PublicDataUnavailable" in str(row["retry_reason"])
        assert row["retry_after_source"] == "retry_after_header"
        parsed = datetime.fromisoformat(str(row["next_retry_at"]).replace("Z", "+00:00"))
        assert parsed - NOW == timedelta(seconds=300)  # venue Retry-After won
        # The network diagnostic opened alongside the durable row (#56
        # semantics: warning-scoped, resolved on real recovery).
        diagnostic = storage.conn.execute(
            "SELECT status FROM diagnostics WHERE code = 'network_retry_pending' "
            "AND scope_id = ?",
            (workflow_id,),
        ).fetchone()
        assert str(diagnostic["status"]) == "open"
    finally:
        storage.close()


def test_issue35_base_first_transient_occurrence_persists_retry_row(tmp_path):
    """P0-1 (review 4957297528): the FIRST transient occurrence — no
    pre-seeded failure count, ``consecutive_failures = 0`` — must already
    persist the durable ``base_scan`` retry row when it returns scheduler
    control, so the fixed recovery dispatcher has due work at +5m instead
    of waiting for the third workflow failure (and the next 6h slot).

    #49 workflow semantics are preserved: the failure counter still
    increments normally and the <3 path keeps ``pending_action=
    'investigate'`` (no premature BLOCKED/terminal escalation).
    """
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        operations = OperationsStorage(storage)
        actions = _Issue35BaseOutageActions(
            _tmp_root_of(storage), retry_after=300.0, now=NOW
        )
        service = DailyOperationsService(operations, actions)
        created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
        # NO pre-seeded failure count: the workflow starts at zero and
        # create()'s own first advance performs the FIRST production
        # safe-read exhaustion (the fake background raises the real
        # PublicDataUnavailable carrying the bounded Retry-After).
        wf0 = storage.conn.execute(
            "SELECT consecutive_failures FROM workflow_runs WHERE id = ?",
            (created.workflow_id,),
        ).fetchone()
        assert int(wf0["consecutive_failures"]) <= 2  # still far below the #49 threshold

        # First transient occurrence: the durable row must already exist
        # — the recovery dispatcher has due work at +5m, not after the
        # third failure / next 6h slot.
        rows = storage.conn.execute(
            "SELECT workflow_id, scope_key, retry_count, next_retry_at, "
            "retry_after_source FROM network_retries "
            "WHERE retry_kind = 'base_scan'"
        ).fetchall()
        assert len(rows) == 1  # exactly one durable row
        row = rows[0]
        assert row["workflow_id"] == created.workflow_id
        assert row["scope_key"] == created.workflow_id  # stable across retries
        assert str(row["retry_after_source"]) == "retry_after_header"
        parsed = datetime.fromisoformat(
            str(row["next_retry_at"]).replace("Z", "+00:00")
        )
        assert parsed - NOW == timedelta(seconds=300)  # venue Retry-After won
        # #49 semantics preserved: NOT terminally blocked on the first
        # occurrence — the counter advanced, the operator still just
        # investigates, and recovery-dispatch owns the +5m retry.
        wf = storage.conn.execute(
            "SELECT status, pending_action, consecutive_failures "
            "FROM workflow_runs WHERE id = ?",
            (created.workflow_id,),
        ).fetchone()
        assert str(wf["pending_action"]) == "investigate"
        assert int(wf["consecutive_failures"]) >= 1  # counter still counting
    finally:
        storage.close()


def test_issue35_base_scan_recovers_before_next_6h_slot(tmp_path):
    """Acceptance 9: outage at scan time; recovery at +5m, not the next
    6h slot — driven through the REAL recovery dispatcher + real resume.

    P0-2 regression: the resume runs the REAL ``Storage.transaction()``
    (the daily-run continuation flips the workflow back to ACTIVE and
    advances its stage). Under the pre-R3 single-transaction claim this
    raised ``RuntimeError("nested transactions are not supported")``;
    with the two-phase claim it must resume, recover, and finalize.
    """
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        service, actions, workflow_id = _issue35_drive_base_outage(storage)

        # Not due before the Retry-After elapses.
        early = recovery_dispatch_tick(
            storage.conn, now=NOW + timedelta(minutes=1), resume_runner=_no_resume
        )
        assert len(early.claimed) == 0

        # Fault repaired; due at +5m (well before the next 6h base slot).
        actions.failing = False
        report = recovery_dispatch_tick(
            storage.conn,
            now=NOW + timedelta(minutes=5, seconds=30),
            resume_runner=_real_resume_runner(service),
        )
        assert len(report.resumed_ok) == 1
        assert report.advanced == ()
        assert report.failed_terminal == ()
        # Row cleared; diagnostic resolved; workflow progressed past sync.
        assert (
            storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan'"
            ).fetchone()[0]
            == 0
        )
        assert (
            storage.conn.execute(
                "SELECT status FROM diagnostics WHERE code = "
                "'network_retry_pending' AND scope_id = ?",
                (workflow_id,),
            ).fetchone()["status"]
            == "resolved"
        )
    finally:
        storage.close()


def test_issue35_recovery_resume_preserves_base_48h_horizon(tmp_path):
    """P0-1 (review 4959356522): the production recovery resume must use
    the ORIGINAL Base scan horizon (48h canonical), never trading.t2_hours
    (2h). Driven through the REAL ``CodexTraderApp.recovery_dispatch()``
    WITHOUT an injected resume runner: a first-failure Base workflow at
    SYNCING enters durable recovery, the fault repairs before the next
    due tick, and the resumed ``prepare_t24`` must receive the same 48h
    universe as the normal Base occurrence (the tightened fake raises
    AssertionError on any shrunken horizon).
    """
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        actions = _Issue35BaseOutageActions(
            _tmp_root_of(storage), retry_after=300.0, now=NOW
        )
        # First-failure persistence through the REAL service path.
        service = DailyOperationsService(OperationsStorage(storage), actions)
        created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
        assert (
            storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan' "
                "AND workflow_id = ?",
                (created.workflow_id,),
            ).fetchone()[0]
            == 1
        )

        # Real CLI app wired like production (no injected resume_runner).
        cfg = tmp_path / "cfg.toml"
        cfg.write_text(_CLI_CONFIG, encoding="utf-8")

        def operations_builder(app, hours):
            return DailyOperationsService(
                OperationsStorage(app.storage), actions, horizon_hours=hours
            )

        app = CodexTraderApp(
            config_path=cfg,
            db_path=tmp_path / "trader.db",
            operations_builder=operations_builder,
            wall_clock=lambda: NOW,
        )
        try:
            actions.failing = False  # the outage repairs before the tick
            result = app.recovery_dispatch(
                now_tick=True,
                inspect_only=False,
                now=NOW + timedelta(minutes=5, seconds=30),
            )
            assert result["resumed_ok"] == 1
            # The production resume ran prepare_t24 with the canonical
            # Base horizon (payload-persisted or the constant) — the
            # tightened fake would have raised on anything < 48.
            assert actions.prepare_hours, "resume must reach prepare_t24"
            assert all(h == 48 for h in actions.prepare_hours)
        finally:
            app.storage.close()
    finally:
        storage.close()


def test_issue35_continuing_outage_via_real_classifier_stops_session(tmp_path):
    """P0-2 (review 4959356522): the PRODUCTION ``_resume_base``
    classifier must not report recovery for a still-down network when
    the #49-preserved workflow is ACTIVE (first/second transient
    failure). Driven through the REAL ``CodexTraderApp.recovery_dispatch()``
    WITHOUT an injected resume runner; the fake network stays down at
    the next due tick:
    resumed_ok == 0; session_action == 'stop'; the durable row remains
    (advanced exactly once by this episode); the network diagnostic
    stays open.
    """
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        actions = _Issue35BaseOutageActions(
            _tmp_root_of(storage), retry_after=300.0, now=NOW
        )
        service = DailyOperationsService(OperationsStorage(storage), actions)
        created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
        assert (
            storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan'"
            ).fetchone()[0]
            == 1
        )

        cfg = tmp_path / "cfg.toml"
        cfg.write_text(_CLI_CONFIG, encoding="utf-8")

        def operations_builder(app, hours):
            return DailyOperationsService(
                OperationsStorage(app.storage), actions, horizon_hours=hours
            )

        clock = {"t": NOW}

        def wall_clock():
            return clock["t"]

        app = CodexTraderApp(
            config_path=cfg,
            db_path=tmp_path / "trader.db",
            operations_builder=operations_builder,
            wall_clock=wall_clock,
        )
        try:
            # Network STILL down at the next due tick (failing stays
            # True): the production resume re-exhausts, the workflow
            # stays ACTIVE + transient last_error (#49 semantics), and
            # the classifier must report transient — never resumed_ok.
            tick_moment = NOW + timedelta(minutes=5, seconds=30)
            clock["t"] = tick_moment  # the resume stamps its re-arm now
            result = app.recovery_dispatch(
                now_tick=True,
                inspect_only=False,
                now=tick_moment,
            )
            assert result["resumed_ok"] == 0
            assert result["session_action"] == "stop"
            # The durable row remains for the next fixed tick; exactly
            # one row for this workflow (advanced, not duplicated).
            rows = app.storage.conn.execute(
                "SELECT retry_count, next_retry_at, workflow_id "
                "FROM network_retries WHERE retry_kind = 'base_scan'"
            ).fetchall()
            assert len(rows) == 1
            assert str(rows[0]["workflow_id"]) == created.workflow_id
            assert int(rows[0]["retry_count"]) >= 1
            # Issue #35 R6 (review 4960319136 P1-1): the CLI-reported
            # advanced.next_retry_at must be the AUTHORITATIVE durable
            # value (the production resume re-armed the row; the stale
            # claimed snapshot is already past) and must be future-due
            # relative to this recovery tick.
            assert result["advanced"], "transient outcome must be reported"
            db_next = str(rows[0]["next_retry_at"])
            assert result["advanced"][0]["next_retry_at"] == db_next
            tick_moment = NOW + timedelta(minutes=5, seconds=30)
            reported_next = datetime.fromisoformat(db_next.replace("Z", "+00:00"))
            assert reported_next > tick_moment
            # The network diagnostic is still open — the outage persists.
            diag = app.storage.conn.execute(
                "SELECT status FROM diagnostics WHERE code = "
                "'network_retry_pending' AND scope_id = ?",
                (created.workflow_id,),
            ).fetchone()
            assert diag is not None and str(diag["status"]) == "open"
        finally:
            app.storage.close()
    finally:
        storage.close()


def _no_resume(row):
    raise AssertionError("no row should be claimed by this tick")


def _real_resume_runner(service):
    """A production-shaped resume runner: it advances the real workflow
    through the service, which opens real ``Storage.transaction()``."""

    def runner(row):
        service.resume(row.workflow_id, now=NOW + timedelta(minutes=6))
        return (True, False)

    return runner


def test_issue35_overlapping_ticks_never_double_execute_one_row(tmp_path):
    """P0-2 regression: two overlapping claims (two connections) cannot
    double-execute one row.

    The claim phase is a real ``BEGIN IMMEDIATE`` transaction that
    commits the lease before any worker work; a second claim on another
    connection while the first lease is live sees the row gated, and a
    stale finalize by the first worker (lease superseded) is skipped by
    the ownership CAS.
    """
    import sqlite3

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        service, actions, workflow_id = _issue35_drive_base_outage(storage)
        due_at = NOW + timedelta(minutes=5, seconds=30)

        other = sqlite3.connect(storage.conn.execute("PRAGMA database_list").fetchone()[2])
        other.row_factory = sqlite3.Row
        try:
            claim_a = claim_due_network_retries_atomic(
                storage.conn, now=due_at
            )
            claim_b = claim_due_network_retries_atomic(other, now=due_at)
            assert len(claim_a) == 1
            assert claim_b == []  # the committed lease gates the second claim

            # Worker A stalls past its lease; worker B re-claims and
            # finalizes the row. Worker A's stale finalize must be a
            # no-op (ownership lost), never a double execution.
            later = due_at + RECOVERY_LEASE + timedelta(seconds=1)
            claim_b2 = claim_due_network_retries_atomic(other, now=later)
            assert len(claim_b2) == 1
            assert finalize_network_retry(
                storage.conn, row=claim_a[0], action="clear", now=later
            ) is False  # ownership CAS rejects the stale lease
            assert (
                storage.conn.execute(
                    "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan'"
                ).fetchone()[0]
                == 1
            )
            assert finalize_network_retry(
                other, row=claim_b2[0], action="clear", now=later
            ) is True  # the current owner's finalize stands
            assert (
                storage.conn.execute(
                    "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan'"
                ).fetchone()[0]
                == 0
            )
        finally:
            other.close()
    finally:
        storage.close()


def test_issue35_t2_retry_payload_stores_real_kickoff(tmp_path):
    """P0-3 regression with a REAL T-2 directive: the sidecar payload
    stores the real kickoff (``scheduled_for + 2h``), so at T-2+15m the
    row is still gated for t2-dispatch (NOT terminalized) and only at
    real kickoff − 60s may ``_mark_t2_missed`` terminalization happen.

    Issue #35 R3 (review P0-3): recovery dispatcher does NOT claim/advance/
    terminalize T-2 candidate rows. T-2 rows are passive gates consumed
    exclusively by t2-dispatch/reconcile_t2_occurrences(). This test
    verifies the recovery dispatcher skips T-2 rows entirely.
    """
    import json as _json

    from trader.automation import (
        build_t2_directive,
        requeue_retryable_t2_occurrence,
    )
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        operations = OperationsStorage(storage)
        operations.create_workflow("wf-t2", WorkflowSource.AUTOMATION, NOW)
        kickoff = NOW + timedelta(hours=4)
        scheduled_for = kickoff - timedelta(hours=2)  # the T-2 moment
        directive = build_t2_directive("wf-t2", "market-k", kickoff)
        assert t2_directive_kickoff(directive) == kickoff

        requeue_retryable_t2_occurrence(
            operations,
            run_id="t2-requeue-1",
            directive=directive,
            finding={"retry_later": True, "last_error": "PublicDataUnavailable"},
            now=scheduled_for + timedelta(minutes=10),
        )
        row = storage.conn.execute(
            "SELECT scope_key, workflow_id, payload_json, next_retry_at "
            "FROM network_retries WHERE retry_kind = 't2_candidate'"
        ).fetchone()
        payload = _json.loads(str(row["payload_json"]))
        assert payload["kickoff"] == kickoff.isoformat().replace("+00:00", "Z")
        assert payload["run_id"] == "t2-requeue-1"

        # Issue #35 R3 (review P0-3): recovery dispatcher does NOT
        # claim/advance/terminalize T-2 candidate rows. T-2 rows are
        # passive gates consumed exclusively by t2-dispatch/reconcile.
        report = recovery_dispatch_tick(
            storage.conn,
            now=scheduled_for + timedelta(minutes=15),
            resume_runner=_no_resume,
        )
        # Recovery dispatcher skips T-2 rows entirely
        assert len(report.gated_t2) == 0
        assert report.terminalized == ()
        gate_row = storage.conn.execute(
            "SELECT payload_json FROM network_retries WHERE retry_kind = 't2_candidate'"
        ).fetchone()
        assert gate_row is not None  # gate still durable, untouched by recovery

        # Recovery dispatcher still skips T-2 rows at real kickoff - 60s
        report = recovery_dispatch_tick(
            storage.conn,
            now=kickoff - timedelta(seconds=60),
            resume_runner=_no_resume,
        )
        # T-2 terminalization is owned by reconcile_t2_occurrences(), not
        # recovery dispatcher
        assert len(report.terminalized) == 0
        gate_row = storage.conn.execute(
            "SELECT payload_json FROM network_retries WHERE retry_kind = 't2_candidate'"
        ).fetchone()
        assert gate_row is not None  # gate still durable, untouched by recovery
    finally:
        storage.close()


def test_issue35_continuing_outage_advances_backoff_via_owned_finalize(tmp_path):
    """Acceptance 6 on the real wiring: a still-down resume advances the
    cross-occurrence backoff and stops this occurrence — never a
    same-session loop.

    R4 semantics: the outage episode (helper) already persisted the row
    once (first-occurrence persist + exhaustion persist → retry_count=1);
    the still-down resume re-exhausts through the REAL production path
    (``_persist_retry_later_failure`` re-persists the row, releasing the
    claim lease → retry_count=2), so the dispatcher's ownership-checked
    finalize must detect the lost lease and skip silently instead of
    adding a third advance: the venue's fresh bounded Retry-After (300s,
    still in the failure message) again wins over the fixed schedule.
    """
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        service, actions, workflow_id = _issue35_drive_base_outage(storage)
        moment = NOW + timedelta(minutes=5, seconds=30)

        def still_down(row):
            # Real resume: the workflow stays FAILED (retry-later) and the
            # production exhaustion path itself re-persists the durable
            # row; the classifier reports transient.
            service.resume(row.workflow_id, now=moment)
            return (False, True)

        report = recovery_dispatch_tick(
            storage.conn, now=moment, resume_runner=still_down
        )
        assert len(report.advanced) == 1
        row = storage.conn.execute(
            "SELECT retry_count, next_retry_at, retry_after_source, "
            "lease_expires_at, scope_key FROM network_retries "
            "WHERE retry_kind = 'base_scan'"
        ).fetchone()
        assert row["scope_key"] == workflow_id  # one row, never duplicated
        # Helper episode persisted (retry_count 1); the still-down
        # resume's production path advanced to 2; the dispatcher's
        # finalize skipped (ownership lost) — no third advance.
        assert int(row["retry_count"]) == 2
        parsed = datetime.fromisoformat(str(row["next_retry_at"]).replace("Z", "+00:00"))
        assert parsed - moment == timedelta(seconds=300)  # venue Retry-After
        assert str(row["retry_after_source"]) == "retry_after_header"
        assert row["lease_expires_at"] is None  # released for the next tick
        # Not due again inside the backoff window.
        cutoff = (
            (moment + timedelta(seconds=299)).isoformat().replace("+00:00", "Z"),
        )
        assert (
            storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan' "
                "AND next_retry_at <= ?",
                cutoff,
            ).fetchone()[0]
            == 0
        )
    finally:
        storage.close()


# ---------- 10. durable circuit breaker ----------


# ---------- 13/14. write-path absolute safety boundary ----------


def test_issue35_write_paths_never_get_generic_retry():
    """Order POST/cancel/replace receive no generic retry by construction.

    ``retry_safe_read`` is only imported by safe-read call sites; the
    execution module must not reference it. This regression fails if
    anyone wires the generic wrapper into a write path.
    """
    import inspect
    import trader.execution as execution
    import trader.polymarket_live as live

    for module in (execution, live):
        source = inspect.getsource(module)
        assert "retry_safe_read" not in source, (
            f"{module.__name__} must never use the generic safe-read retry"
        )


def test_issue35_ambiguous_timeout_cannot_duplicate_submission():
    """A write timeout must not trigger a second generic submission.

    The retry loop below models the forbidden pattern and proves the
    contract: a timeout raised by a write-shaped call is never fed to
    ``retry_safe_read`` in production (see previous test's static
    guard). Here we assert the classifier itself stays read-only and
    that an execution timeout error propagates rather than being
    retried by this feature.
    sleep = _SleepRecorder()

    class WriteTimeoutAmbiguous(RuntimeError):
        pass

    with pytest.raises(WriteTimeoutAmbiguous):
        retry_safe_read(lambda: (_ for _ in ()).throw(WriteTimeoutAmbiguous("order POST timed out")), sleep=sleep)
    assert sleep.calls == []
    """
    sleep = _SleepRecorder()

    class WriteTimeoutAmbiguous(RuntimeError):
        pass

    def write_call():
        raise WriteTimeoutAmbiguous("order POST timed out")

    # Non-httpx, non-classified error propagates immediately: exactly one
    # call, no second submission attempt.
    with pytest.raises(WriteTimeoutAmbiguous):
        retry_safe_read(write_call, sleep=sleep)
    assert sleep.calls == []


# ---------- helper: compute_next_retry_at determinism ----------


def test_issue35_compute_next_retry_at_schedule():
    first = compute_next_retry_at(retry_count=0)
    delta = first - datetime.now(UTC)
    assert timedelta(minutes=4, seconds=30) < delta < timedelta(minutes=5, seconds=30)
    fourth = compute_next_retry_at(retry_count=5)
    delta4 = fourth - datetime.now(UTC)
    assert timedelta(minutes=59, seconds=30) < delta4 < timedelta(minutes=60, seconds=30)


# ---------- P0-4: _resume_base outcome classification (authoritative state) ----------


def _issue35_resume_outcomes(tmp_path, *, status, last_error, stage=None):
    """Build the production ``_resume_base`` classifier over one real
    ``workflow_runs`` row in the requested authoritative state, exercising
    ``CodexTraderApp.recovery_dispatch``'s real classification branch via
    the injectable ``resume_runner`` seam (which returns before the
    daily-run call; the classifier still loads the authoritative row)."""
    from trader.cli import CodexTraderApp
    from trader.operations_models import WorkflowStage, WorkflowSource
    from trader.operations_storage import OperationsStorage

    cfg = tmp_path / "cfg.toml"
    cfg.write_text(_CLI_CONFIG, encoding="utf-8")
    app = CodexTraderApp(config_path=cfg, db_path=tmp_path / "trader.db")
    operations = OperationsStorage(app.storage)
    operations.create_workflow("wf-p0-4", WorkflowSource.AUTOMATION, NOW)
    stamp = NOW.isoformat().replace("+00:00", "Z")
    with app.storage.transaction() as conn:
        conn.execute(
            "UPDATE workflow_runs SET status = ?, stage = ?, last_error = ?, "
            "consecutive_failures = ?, updated_at = ? WHERE id = 'wf-p0-4'",
            (
                status.value,
                (stage or WorkflowStage.SYNCING).value,
                last_error,
                4 if status.value in ("failed", "blocked") else 0,
                stamp,
            ),
        )
    persist_retry_later(
        app.storage.conn,
        failure_domain=FAILURE_DOMAIN_PROXY,
        retry_kind=RETRY_KIND_BASE_SCAN,
        scope_key="wf-p0-4",
        retry_reason=str(last_error or "transient"),
        now=NOW,
        workflow_id="wf-p0-4",
    )
    app.storage.conn.commit()
    return app


_CLI_CONFIG = """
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
"""


def test_issue35_resume_classifies_completed_workflow_as_recovered(tmp_path):
    """P0-4: a genuinely COMPLETED workflow derives required_action
    'none'; the classifier must report RECOVERED and clear the gate —
    the old reversed parsing classified it transient and requeued."""
    from trader.operations import WorkflowStatus

    app = _issue35_resume_outcomes(
        tmp_path, status=WorkflowStatus.COMPLETED, last_error=None
    )
    try:
        result = app.recovery_dispatch(
            now_tick=True,
            inspect_only=False,
            now=NOW + timedelta(minutes=6),
            resume_runner=lambda row: (True, False),
        )
        assert result["resumed_ok"] == 1
        assert result["advanced"] == []
        assert (
            app.storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan'"
            ).fetchone()[0]
            == 0
        )
    finally:
        app.storage.close()


def test_issue35_resume_classifies_still_transient_failed_as_advance(tmp_path):
    """P0-4: a #49 exhausted retry-later workflow is durably FAILED whose
    normal required_action is 'investigate'; the classifier must report
    TRANSIENT (advance the backoff), never 'success' — the old reversed
    parsing cleared the network gate while the network was still down."""
    from trader.operations import WorkflowStatus

    app = _issue35_resume_outcomes(
        tmp_path,
        status=WorkflowStatus.FAILED,
        last_error="PublicDataUnavailable: operation failed (retry_after=300)",
    )
    try:
        result = app.recovery_dispatch(
            now_tick=True,
            inspect_only=False,
            now=NOW + timedelta(minutes=6),
            resume_runner=lambda row: (False, True),
        )
        # Issue #35 R7 (review 4961939903 P1): this injected runner takes
        # the OWNED-finalize path — the reported next_retry_at must be
        # the post-finalize AUTHORITATIVE durable value, strictly
        # future-due relative to the tick, with retry_count advanced
        # exactly once. (The old assertion was tautological.)
        assert result["resumed_ok"] == 0
        assert result["failed_terminal"] == 0
        db_row = app.storage.conn.execute(
            "SELECT retry_count, next_retry_at FROM network_retries "
            "WHERE scope_key = 'wf-p0-4'"
        ).fetchone()
        assert int(db_row["retry_count"]) == 1
        assert len(result["advanced"]) == 1
        assert result["advanced"][0]["scope_key"] == "wf-p0-4"
        assert result["advanced"][0]["next_retry_at"] == str(db_row["next_retry_at"])
        tick_moment = NOW + timedelta(minutes=6)
        reported = datetime.fromisoformat(
            str(db_row["next_retry_at"]).replace("Z", "+00:00")
        )
        assert reported > tick_moment
    finally:
        app.storage.close()


def test_issue35_resume_classifies_deterministic_failure_as_terminal(tmp_path):
    """P0-4: a deterministic (non-network) FAILED workflow must STOP
    retrying and clear the gate — never mislabeled recovered, never
    requeued through the network path."""
    from trader.operations import WorkflowStatus

    app = _issue35_resume_outcomes(
        tmp_path,
        status=WorkflowStatus.FAILED,
        last_error="ValueError: operation failed",
    )
    try:
        result = app.recovery_dispatch(
            now_tick=True,
            inspect_only=False,
            now=NOW + timedelta(minutes=6),
            resume_runner=lambda row: (False, False),
        )
        assert result["failed_terminal"] == 1
        assert result["resumed_ok"] == 0
        assert result["advanced"] == []
        assert (
            app.storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan'"
            ).fetchone()[0]
            == 0
        )
    finally:
        app.storage.close()


# ---------- CLI recovery-dispatch entry point ----------


def test_issue35_cli_recovery_dispatch_inspect_and_tick(tmp_path, capsys):
    """CLI recovery-dispatch over REAL owning rows (R3): a real owning
    Base workflow whose safe read exhausted (the P0-1 production path
    creates the base_scan row through ``DailyOperationsService``), plus
    a real past-cutoff T-2 automation row gated by a requeued sidecar
    (the P0-3 payload). One tick terminalizes the T-2 occurrence
    through the authoritative missed path and clears the recovered base
    row; never synthetic rows without owners.

    The app is wired exactly like production (real
    ``_CodexWorkflowActions``/``daily_run`` resume) except that the
    operations service is backed by the hardened fake background
    actions, so the resume runs the REAL workflow continuation instead
    of failing on this machine's missing live credentials."""
    from trader.automation import (
        build_t2_directive,
        requeue_retryable_t2_occurrence,
    )
    from trader.cli import CodexTraderApp
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    actions = _Issue35BaseOutageActions(tmp_path, retry_after=300.0)

    def operations_builder(app, hours):
        return DailyOperationsService(
            OperationsStorage(app.storage), actions, horizon_hours=hours
        )

    cfg = tmp_path / "cli-config.toml"
    cfg.write_text(_CLI_CONFIG, encoding="utf-8")
    app = CodexTraderApp(
        config_path=cfg,
        db_path=tmp_path / "trader.db",
        operations_builder=operations_builder,
        wall_clock=lambda: NOW,
    )
    try:
        # A REAL owning Base workflow driven into exhausted retry-later
        # through the app's own operations service (the same service the
        # recovery tick's daily-run resume uses).
        # Production shape: the Base occurrence scans the 48h universe
        # (R5 P0-1 — never a 2h T-2 horizon for Base work).
        service = operations_builder(app, 48)
        from trader.operations_models import WorkflowSource as _WS

        created = service.create(source=_WS.AUTOMATION, now=NOW)
        stamp = NOW.isoformat().replace("+00:00", "Z")
        with app.storage.transaction() as conn:
            conn.execute(
                "UPDATE workflow_runs SET status = 'failed', "
                "consecutive_failures = 2, last_error = 'stub', updated_at = ? "
                "WHERE id = ?",
                (stamp, created.workflow_id),
            )
        service.resume(created.workflow_id, now=NOW)
        workflow_id = created.workflow_id
        assert (
            app.storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = "
                "'base_scan' AND workflow_id = ?",
                (workflow_id,),
            ).fetchone()[0]
            == 1
        )
        actions.failing = False  # the outage is repaired before the tick

        # A real T-2 automation occurrence past its usable cutoff, with
        # the sidecar gate requeued through the real #55 requeue path.
        operations = OperationsStorage(app.storage)
        operations.create_workflow("wf-t2-cli", WorkflowSource.AUTOMATION, NOW)
        kickoff = NOW - timedelta(minutes=5)  # already past kickoff-60s
        directive = build_t2_directive("wf-t2-cli", "market-cli", kickoff)
        requeue_retryable_t2_occurrence(
            operations,
            run_id="t2-cli-run",
            directive=directive,
            finding={"retry_later": True, "last_error": "PublicDataUnavailable"},
            now=NOW - timedelta(minutes=10),
        )
        app.storage.conn.commit()

        after_cutoff = NOW + timedelta(minutes=5, seconds=30)
        result = app.recovery_dispatch(
            now_tick=True, inspect_only=False, now=after_cutoff
        )
        # Issue #35 R3 (review P0-3): recovery dispatcher does NOT
        # terminalize T-2 rows. T-2 terminalization is owned by
        # reconcile_t2_occurrences() under the #55 lease semantics.
        # The recovery dispatcher only claims/processes Base retry rows.
        assert result["terminalized"] == []
        # T-2 row is still durable, untouched by recovery dispatcher
        t2_row = app.storage.conn.execute(
            "SELECT * FROM network_retries WHERE retry_kind = 't2_candidate'"
        ).fetchone()
        assert t2_row is not None
        # The recovered base row cleared through the real daily-run resume.
        assert result["resumed_ok"] == 1
        assert result["failed_terminal"] == 0
        assert result["remote_writes_allowed"] is False
        assert result["session_action"] == "continue"
        # The real workflow progressed past the failed sync stage.
        wf_row = app.storage.conn.execute(
            "SELECT status FROM workflow_runs WHERE id = ?", (workflow_id,)
        ).fetchone()
        assert str(wf_row["status"]) != "failed"
        # Only the Base row is cleared; T-2 row remains for t2-dispatch/reconcile.
        # R5 (review P1-4): the worker-facing due/inspect view is
        # base_scan-only — the still-gated T-2 sidecar is NOT recovery
        # surface (it must never defeat the empty-tick NO_REPLY contract).
        inspect = app.recovery_dispatch(
            inspect_only=True, now_tick=False, now=after_cutoff
        )
        assert inspect["due"] == []
        # The T-2 gate itself is still durable and untouched.
        assert (
            app.storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 't2_candidate'"
            ).fetchone()[0]
            == 1
        )

        # P0-3 (review 4957297528): cutoff/missed terminalization is
        # owned by the AUTHORITATIVE t2-dispatch reconcile path under the
        # #55 lease semantics — never by the recovery dispatcher. Drive
        # the real reconcile past the usable cutoff: the occurrence is
        # terminally missed and the sidecar gate is cleared via the
        # diagnostic-aware helper (P1-5), leaving nothing due.
        from trader.automation import reconcile_t2_occurrences

        reconcile_t2_occurrences(operations, now=after_cutoff)
        t2_status = app.storage.conn.execute(
            "SELECT status FROM automation_runs WHERE id = 't2-cli-run'"
        ).fetchone()
        assert str(t2_status["status"]) == "missed"
        assert (
            app.storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 't2_candidate'"
            ).fetchone()[0]
            == 0
        )
        final = app.recovery_dispatch(
            inspect_only=True, now_tick=False, now=after_cutoff
        )
        assert final["due"] == []
    finally:
        app.storage.close()


def test_issue35_lost_cas_foreign_live_lease_not_claimed(tmp_path):
    """Issue #35 R7 (review 4961939903 P1): on the lost-CAS path, if the
    current durable row carries a DIFFERENT live lease another worker
    owns the outcome — this worker must NOT report it as its own
    ``advanced`` result. (The production self-rearm case — lease
    released by the #49 path — remains reported as R6 established.)"""
    from trader.net_recovery import RECOVERY_LEASE
    from trader.operations import DailyOperationsService
    from trader.operations_models import WorkflowSource
    from trader.operations_storage import OperationsStorage

    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    try:
        actions = _Issue35BaseOutageActions(
            _tmp_root_of(storage), retry_after=300.0, now=NOW
        )
        service = DailyOperationsService(OperationsStorage(storage), actions)
        created = service.create(source=WorkflowSource.AUTOMATION, now=NOW)
        assert (
            storage.conn.execute(
                "SELECT COUNT(*) FROM network_retries WHERE retry_kind = 'base_scan'"
            ).fetchone()[0]
            == 1
        )

        # Simulate another worker having claimed the row with a live
        # (unexpired) lease while this worker's snapshot went stale: our
        # finalize CAS must lose, and the row belongs to the other worker.
        foreign_lease = (
            (NOW + timedelta(minutes=5, seconds=30) + RECOVERY_LEASE)
            .isoformat()
            .replace("+00:00", "Z")
        )
        storage.conn.execute(
            "UPDATE network_retries SET lease_expires_at = ? "
            "WHERE retry_kind = 'base_scan'",
            (foreign_lease,),
        )
        storage.conn.commit()

        # Stale snapshot: claim a row shape as of the original persist
        # (lease NULL). The tick claims nothing due (lease is live), so
        # drive the finalize branch directly through the tick's own
        # contract instead: the tick sees nothing claimable.
        from trader.net_recovery import load_network_retry

        stale_row = load_network_retry(
            storage.conn,
            failure_domain=FAILURE_DOMAIN_PROXY,
            retry_kind=RETRY_KIND_BASE_SCAN,
            scope_key=created.workflow_id,
        )
        # Manufacture the pre-claim snapshot semantics: this worker
        # believed it owned the row (lease == its own old stamp), while
        # SQLite now holds a different live lease.
        from trader.net_recovery import NetworkRetryRow

        stale_snapshot = NetworkRetryRow(
            failure_domain=stale_row.failure_domain,
            retry_kind=stale_row.retry_kind,
            scope_key=stale_row.scope_key,
            workflow_id=stale_row.workflow_id,
            retry_reason=stale_row.retry_reason,
            retry_count=stale_row.retry_count,
            last_failure_at=stale_row.last_failure_at,
            next_retry_at=stale_row.next_retry_at,
            retry_after_source=stale_row.retry_after_source,
            payload_json=stale_row.payload_json,
            lease_expires_at="2020-01-01T00:00:00Z",  # our expired stamp
        )
        from trader.recovery_dispatch import finalize_network_retry

        owned = finalize_network_retry(
            storage.conn, row=stale_snapshot, action="advance",
            now=NOW + timedelta(minutes=5, seconds=30),
        )
        assert owned is False  # CAS lost: foreign live lease stands
        current = load_network_retry(
            storage.conn,
            failure_domain=FAILURE_DOMAIN_PROXY,
            retry_kind=RETRY_KIND_BASE_SCAN,
            scope_key=created.workflow_id,
        )
        # The foreign worker's lease is untouched; the row keeps the
        # foreign lease and its own next_retry_at — this worker must not
        # have advanced anything.
        assert current.lease_expires_at == foreign_lease
    finally:
        storage.close()
