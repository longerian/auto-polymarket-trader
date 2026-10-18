# tests/test_i434_v1s_timeout_gate.py
"""Issue #434 regression: V1S shadow daily sampling closed early by a
timeout misjudged as provider death.

Two directions pinned:

- a LATE/AMBIGUOUS completion (timeout-class terminal record, however
  it surfaces — ``timed_out`` status, ``fallback_reason=timeout`` or a
  timeout ``error_class``) must NEVER close the day as NO_RUN;
- a GENUINE provider failure (non-timeout) on the GLM producer still
  closes the day (fail-closed philosophy preserved).
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from conftest import _candidate, _WritingSpawn  # noqa: E402

from trader.delegation import (  # noqa: E402
    GLM_FALLBACK_MODEL_REF,
    FallbackLayer,
    FallbackReason,
)
from trader.k3_dispatch import delegate_t24_candidate, spawn_specialist  # noqa: E402
from trader.satdata import (  # noqa: E402
    QUOTA_GLM,
    QUOTA_KIMI,
    QUOTA_NO_RUN,
    classify_delegation,
    load_quota_state,
    quota_state_path,
)

# ── unit: classify_delegation timeout semantics ───────────────────────────


def test_timeout_like_failures_never_close_the_day():
    """#434 P1: a timeout is AMBIGUOUS evidence — the stateful
    specialist session may complete after the parent-side timeout
    (observed 2026-10-17/18: GLM landed ~5 min after the failed_provider
    row closed the day). No timeout-class record may close NO_RUN."""
    # exact #434 shape: failed_provider + fallback_layer=none + timeout
    # reason, day already degraded to GLM (the pre-fix closer)
    timeout_reason = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.TIMEOUT,
        error_class="spawn_nonzero",
    )
    assert classify_delegation(timeout_reason, state=QUOTA_GLM) is None
    # timed_out terminal status → ambiguous, day stays open
    timed_out = SimpleNamespace(
        status=SimpleNamespace(value="timed_out"),
        effective_model="",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.TIMEOUT,
        error_class="spawn_timeout",
    )
    assert classify_delegation(timed_out, state=QUOTA_GLM) is None
    # timeout surfacing only via error_class also stays open
    timeout_class = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="zai/glm-5.2",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.PROVIDER,
        error_class="spawn_timeout",
    )
    assert classify_delegation(timeout_class, state=QUOTA_GLM) is None
    # and even on the kimi state a timeout never closes the day —
    # #434 review P2-2: it DEGRADES to GLM (a hanging kimi must not
    # pin the whole day on the dead primary channel)
    assert classify_delegation(timeout_reason, state=QUOTA_KIMI) == QUOTA_GLM
    assert classify_delegation(timed_out, state=QUOTA_KIMI) == QUOTA_GLM
    # no state supplied → conservative GLM retry, same direction
    assert classify_delegation(timeout_reason) == QUOTA_GLM


def test_kimi_state_timeout_degrades_glm_glm_state_timeout_stays_open():
    """#434 review P2-2 双向: on the kimi channel a timeout-class
    failure degrades the day to GLM (the fallback producer gets the
    retry); once GLM is ALREADY the producer a timeout is ambiguous
    evidence — None, day stays open (strike counter watches it)."""
    timeout_record = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.TIMEOUT,
        error_class="spawn_timeout",
    )
    # kimi → glm: the next spawn is pinned to the GLM fallback ref
    assert classify_delegation(timeout_record, state=QUOTA_KIMI) == QUOTA_GLM
    # glm → open: ambiguous, neither degrade (already degraded) nor close
    assert classify_delegation(timeout_record, state=QUOTA_GLM) is None
    assert classify_delegation(timeout_record, state=QUOTA_NO_RUN) is None


def test_mixed_403_timeout_stderr_classifies_auth_not_timeout():
    """#434 review P2-3: a mixed stderr ("forbidden (403); context
    deadline exceeded") must bucket AUTH — a provider rejection is
    NOT an ambiguous timeout, otherwise the gate never closes on a
    dead account that also leaks deadline text."""
    from trader.delegation import classify_provider_failure

    assert (
        classify_provider_failure(
            "error: request forbidden (403); context deadline exceeded"
        )
        is FallbackReason.AUTH
    )
    assert (
        classify_provider_failure("401 unauthorized; request timed out")
        is FallbackReason.AUTH
    )
    # pure timeout text still buckets TIMEOUT
    assert (
        classify_provider_failure("turn timed out after 600s")
        is FallbackReason.TIMEOUT
    )
    # and the mixed 403 spawn outcome must close (not stay open)
    mixed = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.AUTH,
        error_class="spawn_nonzero",
    )
    assert classify_delegation(mixed, state=QUOTA_GLM) == QUOTA_NO_RUN


def test_real_glm_provider_death_still_closes_the_day():
    """#434 fail-closed backstop: a NON-timeout provider failure with
    GLM-tried evidence still closes the day as NO_RUN."""
    glm_dead = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="zai/glm-5.2",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.AUTH,
        error_class="spawn_nonzero",
    )
    assert classify_delegation(glm_dead, state=QUOTA_GLM) == QUOTA_NO_RUN
    assert classify_delegation(glm_dead, state=QUOTA_KIMI) == QUOTA_NO_RUN


# ── unit: spawn_specialist CLI-internal timeout classification ────────────


def test_spawn_specialist_nonzero_cli_timeout_is_bucketed_timeout():
    """#434 P1: the OpenClaw CLI exits NONZERO on its own internal
    --timeout (while the agent session keeps running). The spawn
    outcome must classify that as TIMEOUT from the stderr text, not
    PROVIDER — otherwise the dispatch loop records failed_provider
    with no timeout evidence and the day closes."""

    def _runner(cmd, capture_output, text, timeout):
        return SimpleNamespace(
            returncode=1,
            stdout="",
            stderr=(
                "error: agent run aborted: turn timed out after 600s "
                "(session continues server-side)"
            ),
        )

    outcome = spawn_specialist(
        task_id="t434",
        message_path=_envelope_path(),
        timeout_seconds=600,
        cli_argv=["false-bin"],
        runner=_runner,
    )
    assert outcome.returncode == 1
    assert outcome.fallback_reason is FallbackReason.TIMEOUT


def test_spawn_specialist_nonzero_provider_error_stays_provider():
    def _runner(cmd, capture_output, text, timeout):
        return SimpleNamespace(
            returncode=2,
            stdout="",
            stderr="error: model provider connection refused",
        )

    outcome = spawn_specialist(
        task_id="t434b",
        message_path=_envelope_path(),
        timeout_seconds=600,
        cli_argv=["false-bin"],
        runner=_runner,
    )
    assert outcome.returncode == 2
    assert outcome.fallback_reason is FallbackReason.PROVIDER


def _envelope_path(tmp=None) -> Path:
    import json
    import tempfile

    tmp = Path(tmp or tempfile.mkdtemp())
    body = json.dumps(
        {
            "candidate": {"market_id": "m1"},
            "output_path": str(tmp / "out.json"),
            "created_at": "2026-10-18T00:00:00Z",
        }
    )
    path = tmp / "envelope.ndjson"
    path.write_text("header\n" + body, encoding="utf-8")
    return path


# ── end-to-end: the phase must not close the day on a pinned-GLM timeout ──


def test_v1s_pinned_glm_timeout_does_not_close_day(tmp_path, monkeypatch):
    """#434 e2e: candidate 1 degrades the day to GLM (kimi 403 native
    failover), candidate 2's pinned-GLM spawn times out (the #434
    incident shape) — the day must STAY OPEN and candidate 3 still
    dispatches pinned to GLM. Only a non-timeout GLM death closes."""
    import trader.k3_dispatch as k3
    from trader.cli import V1S_GLM_SPAWN_BUDGET_SECONDS, _v1s_shadow_phase

    class _ScenarioSpawn(_WritingSpawn):
        """kimi 403→GLM ok; pinned GLM timeout; pinned GLM ok; (4th:
        pinned GLM real provider death closes the day)."""

        def __init__(self):
            super().__init__(effective_model=GLM_FALLBACK_MODEL_REF)
            self.calls = 0
            self.spawn_timeouts: list[int] = []

        def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
            self.calls += 1
            self.spawn_timeouts.append(timeout_seconds)
            if self.calls == 1:
                # proven kimi-quota native failover → degrade to GLM
                outcome = super().__call__(
                    task_id=task_id,
                    message_path=message_path,
                    timeout_seconds=timeout_seconds,
                    **kw,
                )
                outcome.fallback_used = True
                outcome.fallback_layer = FallbackLayer.NATIVE_PROVIDER
                outcome.fallback_reason = FallbackReason.QUOTA
                return outcome
            if self.calls == 2:
                # the #434 incident: CLI-internal timeout — nonzero
                # exit, no winner, timeout-classified failure
                return SimpleNamespace(
                    returncode=1,
                    effective_model="",
                    fallback_used=False,
                    fallback_layer=FallbackLayer.NONE,
                    fallback_reason=FallbackReason.TIMEOUT,
                    raw_trace=None,
                )
            if self.calls == 4:
                # genuine GLM provider death (non-timeout)
                return SimpleNamespace(
                    returncode=1,
                    effective_model="",
                    fallback_used=False,
                    fallback_layer=FallbackLayer.NONE,
                    fallback_reason=FallbackReason.PROVIDER,
                    raw_trace=None,
                )
            outcome = super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kw,
            )
            # pinned-GLM retry succeeds as a PROVEN native failover
            # (a bare GLM win without fallback proof on a kimi-ref
            # request is the #112 route-mismatch fail-closed law)
            outcome.fallback_used = True
            outcome.fallback_layer = FallbackLayer.NATIVE_PROVIDER
            outcome.fallback_reason = FallbackReason.QUOTA
            return outcome

    spawn = _ScenarioSpawn()
    monkeypatch.setattr(k3, "spawn_specialist", spawn)
    budget_guard: dict = {}
    results: list[dict] = []
    runs_dir = tmp_path / "runs"
    now = datetime.now(tz=UTC)
    _v1s_shadow_phase(
        enabled=True,
        delegate=delegate_t24_candidate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-1",
        workflow_id="wf-1",
        ordered_keys=["k1", "k2", "k3", "k4"],
        by_key={
            k: _candidate(key=k, market_id=f"m{i}")
            for i, k in enumerate(("k1", "k2", "k3", "k4"))
        },
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=runs_dir,
        time_budget_seconds=30,
        now=now,
        budget_probe=lambda: 5000.0,
        promote_lock=None,
        wall_remaining=lambda: 5000.0,
        budget_allows=lambda remaining: True,
        budget_guard=budget_guard,
        results_out=results,
    )
    # all four candidates dispatched: the timeout did NOT break the
    # loop nor close the day early; the 4th (real death) closed it
    assert spawn.calls == 4
    statuses = [row["status"] for row in results]
    assert statuses == [
        "completed_valid",
        "timed_out",
        "completed_valid",
        "failed_provider",
    ]
    # #434 P1b: GLM-producer spawns are floored at the measured budget
    # (30s phase budget → 900s requested; the wall clamp keeps it ≤ the
    # probe window minus the finalize reserve = 5000-60-240 = 4700)
    assert spawn.spawn_timeouts[1] == V1S_GLM_SPAWN_BUDGET_SECONDS
    assert all(t >= V1S_GLM_SPAWN_BUDGET_SECONDS for t in spawn.spawn_timeouts[1:])
    # day closed only by the genuine provider death (candidate 4)
    assert budget_guard["v1s_no_run"]["stopped_at_candidate"] == "k4"
    state = load_quota_state(quota_state_path(runs_dir, now))
    assert state["state"] == QUOTA_NO_RUN
    # intermediate check pre-4th: candidates 2 and 3 kept the day at
    # GLM (the timeout sample logged quota_state=glm, not no_run)
    samples_path = runs_dir / "run-1" / "v1s-samples.jsonl"
    import json as _json

    samples = [
        _json.loads(line)
        for line in samples_path.read_text(encoding="utf-8").splitlines()
    ]
    # the closing candidate (k4) breaks the loop BEFORE its sample is
    # appended — the NO_RUN close is recorded in budget_guard above
    assert [s["quota_state"] for s in samples] == [
        QUOTA_GLM,
        QUOTA_GLM,
        QUOTA_GLM,
    ]


def test_v1s_production_model_ref_pins_glm_directly(tmp_path, monkeypatch):
    """#434 P2: with the V1S model_ref pinned to GLM, the FIRST spawn
    already carries the GLM override (no wasted kimi-403 probe) and a
    clean direct-GLM completion is NOT a route mismatch."""
    import trader.k3_dispatch as k3
    from trader.cli import V1S_GLM_SPAWN_BUDGET_SECONDS, _v1s_shadow_phase

    spawn = _WritingSpawn(effective_model=GLM_FALLBACK_MODEL_REF)
    monkeypatch.setattr(k3, "spawn_specialist", spawn)
    budget_guard: dict = {}
    results: list[dict] = []
    runs_dir = tmp_path / "runs"
    now = datetime.now(tz=UTC)
    _v1s_shadow_phase(
        enabled=True,
        delegate=delegate_t24_candidate,
        model_ref=GLM_FALLBACK_MODEL_REF,
        run_id="run-1",
        workflow_id="wf-1",
        ordered_keys=["k1"],
        by_key={"k1": _candidate(key="k1")},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=runs_dir,
        time_budget_seconds=30,
        now=now,
        budget_probe=lambda: 5000.0,
        promote_lock=None,
        wall_remaining=lambda: 5000.0,
        budget_allows=lambda remaining: True,
        budget_guard=budget_guard,
        results_out=results,
    )
    assert spawn.model_overrides == [GLM_FALLBACK_MODEL_REF]
    assert results[0]["status"] == "completed_valid"
    assert "v1s_no_run" not in budget_guard
    # GLM producer → budget floored for the spawn request
    state = load_quota_state(quota_state_path(runs_dir, now))
    assert state["state"] == QUOTA_KIMI  # no degradation evidence — gate idle
    assert V1S_GLM_SPAWN_BUDGET_SECONDS == 900


# ── e2e: consecutive-timeout circuit breaker (#434 review P2-1) ────────────


class _AlwaysTimeoutSpawn:
    """Every spawn returns a timeout-class failure (network black hole)."""

    def __init__(self):
        self.calls = 0

    def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
        self.calls += 1
        return SimpleNamespace(
            returncode=1,
            effective_model="",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=FallbackReason.TIMEOUT,
            raw_trace=None,
        )


def _run_strike_phase(tmp_path, monkeypatch, spawn, ordered_keys):
    import trader.k3_dispatch as k3
    from trader.cli import _v1s_shadow_phase

    monkeypatch.setattr(k3, "spawn_specialist", spawn)
    budget_guard: dict = {}
    results: list[dict] = []
    runs_dir = tmp_path / "runs"
    now = datetime.now(tz=UTC)
    _v1s_shadow_phase(
        enabled=True,
        delegate=delegate_t24_candidate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-1",
        workflow_id="wf-1",
        ordered_keys=ordered_keys,
        by_key={k: _candidate(key=k, market_id=f"m{i}")
                for i, k in enumerate(ordered_keys)},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=runs_dir,
        time_budget_seconds=30,
        now=now,
        budget_probe=lambda: 5000.0,
        promote_lock=None,
        wall_remaining=lambda: 5000.0,
        budget_allows=lambda remaining: True,
        budget_guard=budget_guard,
        results_out=results,
    )
    return budget_guard, results, load_quota_state(quota_state_path(runs_dir, now))


def test_consecutive_timeouts_strike_closes_the_day(tmp_path, monkeypatch):
    """#434 review P2-1: a provider that only ever presents as timeout
    (network black hole / persistent 504) must not keep the gate open
    all day — after 5 consecutive timeout-class records with no valid
    completion the day closes NO_RUN (reason timeout_strike)."""
    spawn = _AlwaysTimeoutSpawn()
    budget_guard, results, state = _run_strike_phase(
        tmp_path, monkeypatch, spawn, [f"k{i}" for i in range(1, 7)]
    )
    # closed exactly at the 5th consecutive timeout; k6 never spawned
    assert spawn.calls == 5
    assert budget_guard["v1s_no_run"]["reason"] == "timeout_strike"
    assert budget_guard["v1s_no_run"]["stopped_at_candidate"] == "k5"
    assert state["state"] == QUOTA_NO_RUN
    assert state["timeout_streak"] == 5


def test_valid_completion_resets_the_timeout_strike(tmp_path, monkeypatch):
    """#434 review P2-1: any completed_valid resets the streak — a
    provider still landing (late) winners stays open per the #434
    root-cause semantics; 4 timeouts + 1 valid + 4 more timeouts does
    NOT close the day (streak never reached 5 consecutively)."""

    class _StrikeResetSpawn(_WritingSpawn):
        def __init__(self):
            super().__init__(effective_model=GLM_FALLBACK_MODEL_REF)
            self.calls = 0

        def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
            self.calls += 1
            if self.calls in (1, 2, 3, 4, 6, 7, 8, 9):
                return SimpleNamespace(
                    returncode=1,
                    effective_model="",
                    fallback_used=False,
                    fallback_layer=FallbackLayer.NONE,
                    fallback_reason=FallbackReason.TIMEOUT,
                    raw_trace=None,
                )
            outcome = super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kw,
            )
            # valid GLM completion (proven native failover shape so the
            # #112 route guard accepts the glm winner)
            outcome.fallback_used = True
            outcome.fallback_layer = FallbackLayer.NATIVE_PROVIDER
            outcome.fallback_reason = FallbackReason.QUOTA
            return outcome

    spawn = _StrikeResetSpawn()
    budget_guard, results, state = _run_strike_phase(
        tmp_path, monkeypatch, spawn, [f"k{i}" for i in range(1, 10)]
    )
    assert spawn.calls == 9  # never struck
    assert "v1s_no_run" not in budget_guard
    assert state["state"] != QUOTA_NO_RUN
    assert state["timeout_streak"] == 4
