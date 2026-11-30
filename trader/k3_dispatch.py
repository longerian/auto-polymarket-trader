"""Issue #96: deterministic K3 T-24 specialist dispatch runner.

Root cause of #96: the k3-on routing decision and the delegation ledger
write both lived in prompt-instructed session steps, so the cron session
model could (and did) skip them — parent GLM silently researched the
candidate itself (no specialist spawn) and even successful delegations
never wrote ``delegations.jsonl``.

This module moves the whole T-24 delegation lifecycle out of prompt
compliance into deterministic code, without expanding architecture:

- Routing decision: when ``k3_specialists.enabled`` and
  ``t24_research`` are both on, every ``scan_batch.batch_keys``
  candidate MUST go through a ``polymarket-specialist`` spawn. The
  parent session directly researching a candidate is not a valid
  success path — enforced at the authoritative completion projection
  (``scan_batch_view`` excludes receipt-less artifacts, R1 P0-2) and by
  this runner being the only promote path.
- Dispatch: this runner builds the Phase 1 envelope per candidate,
  persists the delegation intent (``SPAWNED`` ledger row) BEFORE the
  spawn, invokes the deployed OpenClaw CLI deterministically
  (``openclaw agent --agent polymarket-specialist --message-file …
  --session-key … --json``), persists the actual spawn execution
  identity (effective model / fallback layer) to a per-task sidecar
  BEFORE the promote→terminal crash window (R1 P1-4), then
  deterministically validates the staging artifact and atomically
  promotes it, finally persisting the terminal outcome. The model
  requested/effective identity comes from the CLI's native
  ``executionTrace`` (winnerProvider/winnerModel/fallbackUsed).
- Crash/restart reconciliation: ``reconcile_terminal_accounting``
  re-derives the outcome from durable artifacts for ANY manifest
  candidate with a dangling SPAWNED row (including already-promoted
  candidates that disappeared from ``batch_keys``, R1 P0-3), using the
  sidecar identity so a recovered native-fallback sample is never
  falsely counted as pure K3 (R1 P1-4). ``TimeoutExpired`` maps to a
  terminal TIMED_OUT row, never an unhandled escape (R1 P1-6).

Scope guards (unchanged #77 boundaries): no trading/risk/execution/
lifecycle authority, no scheduler redesign, no new generic agent
framework, no provider HTTP clients.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import uuid
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import NamedTuple

from trader.delegation import (
    GLM_FAMILY_SANCTIONED_MODEL_REFS,
    GLM_FALLBACK_MODEL_REF,
    K3_MODEL_REF,
    KIMI_FOR_CODING_MODEL_REF,
    SPECIALIST_AGENT_ID,
    DelegationOutcome,
    DelegationRecord,
    DelegationStatus,
    FallbackAction,
    FallbackLayer,
    FallbackReason,
    append_delegation_record,
    classify_provider_failure,
    collect_quarantine_artifacts,
    decide_fallback,
    default_ledger_path,
    discard_staged_research,
    parse_ledger,
    promote_valid_research,
    promote_valid_research_v2,
    quarantine_invalid_research,
    research_staging_path,
    utc_now_iso,
)
from trader.football.research_wiring import attach_feature_snapshot
from trader.k3_route_proof import (
    NativeFallbackProof,
    prove_native_fallback,
)
from trader.lessons.injection import (  # #253 wiring / #270 provenance
    STATUS_UNAVAILABLE,
    attach_lesson_context,  # #551 PR-3: V1 envelope injection
    lesson_ledger_provenance,
)
from trader.market_blind import assert_market_blind, build_t24_envelope_v2
from trader.provenance import (
    REPO_ROOT,
    file_sha256,
    git_head_revision,
)
from trader.research import ResearchError
from trader.research_contract import research_schema_descriptor
from trader.research_v2 import (
    ResearchV2Error,
    research_v2_schema_descriptor,
)

#: Dispatch phase identifier pinned by the Phase 1 contract.
#: R2 P1-4: explicit non-countable identity for reconciled outputs
#: whose true effective model is unknowable (sidecar absent).
UNKNOWN_IDENTITY_MODEL_REF = "unknown/unrecoverable"
T24_DELEGATION_PHASE = "t24_research"

#: Issue #116: whole-run budget guard defaults. The production scan
#: cron timeoutSeconds is raised 900 -> 1800 (see
#: openclaw/cron/cron-manifest.yaml); this guard makes the runner
#: itself stop starting NEW T-24 delegations when the remaining
#: whole-run execution budget cannot safely fit one more delegation,
#: so the run ends via the normal checkpoint/finalize path instead of
#: being killed mid-delegation by the cron timeout.
# 2026-11-02 (#506): 1800 -> 3600. The deterministic bridge drain
# (#504) spawns serially (each candidate ~60-120s incl. agents_wait);
# a 23-candidate batch + the v1s shadow phase needs ~3600s, matching
# the raised cron timeoutSeconds=3600 and the 4-lane topology.
DEFAULT_WHOLE_RUN_BUDGET_SECONDS = 3600
#: Issue #116 R1: floor for a budget-clamped per-attempt spawn
#: timeout. Below this the attempt cannot run meaningfully and the
#: caller must REFUSE to spawn (fail-closed; candidate stays pending
#: for the next occurrence).
MIN_SPAWN_TIMEOUT_SECONDS = 60
#: The spawn runner (spawn_specialist) allows ``timeout + 60s`` of
#: subprocess grace before SIGKILL, so the budget-clamped execution
#: window must reserve the same margin (R1 blocker 2: never start a
#: task whose allowed execution time can exceed the cron remaining
#: budget).
SPAWN_GRACE_SECONDS = 60
#: Issue #116 R2 blocker 1: the whole-run budget must also cover the
#: NON-delegation tail of the run (validation/promote, checkpoint,
#: reconcile, report aggregation, delivery). A fixed 240s
#: finalize/report reserve is subtracted from the spawn window for
#: EVERY real spawn (attempt-1 and the semantic retry alike).
FINALIZE_RESERVE_SECONDS = 240
#: Minimum remaining seconds required to start a NEW delegation.
#: Issue acceptance set 240s; R2 review (5056470633) added the fixed
#: 240s finalize/report reserve on top of the 60s subprocess grace, so
#: the SINGLE shared floor for a spawn to be worth starting is
#: grace + finalize + MIN_SPAWN_TIMEOUT (60+240+60 = 360). Below it
#: the loop stops starting new delegations (and the delegate-level
#: clamp refuses independently — defense in depth).
MIN_NEW_DELEGATION_REMAINING_SECONDS = (
    SPAWN_GRACE_SECONDS + FINALIZE_RESERVE_SECONDS + MIN_SPAWN_TIMEOUT_SECONDS
)

#: Issue #545 A: per-candidate budget reserved for the v1s shadow arm
#: BEFORE the main batch admits new delegations. The shadow arm runs
#: strictly post-live (sequential, budget-guarded); without a reserve
#: the main arm's timeout-class overruns burn the whole-run budget and
#: the shadow loop fail-closes on arrival (2026-11-24: 18 candidates,
#: 8 completed + 4 timeouts x 17-21min -> v1s got 0 spawns all day,
#: starving the Gate2 ds cohort). The reserve is consumed by the v1s
#: phase itself and never relaxes the fail-closed contract: the main
#: admission gate simply treats reserved seconds as already spoken
#: for while the shadow arm is enabled. Sizing: three delegations at
#: the ledger p95 latency — computed at dispatch time by the caller
#: so it adapts to the measured latency, floored at one delegation.
V1S_SHADOW_BUDGET_RESERVE_DELEGATIONS = 3


#: Directory (inside the run dir) holding per-task spawn identity
#: sidecars, persisted after the spawn returns but BEFORE promote so a
#: crash between promote and terminal accounting can still recover the
#: actual requested/effective/fallback identity (R1 P1-4).
SPAWN_SIDECAR_DIRNAME = "delegation-attempts"

#: Quarantine directory for authoritative artifacts that lack a valid
#: delegation receipt under k3-on (parent direct research writes).
ROUTING_VIOLATION_DIRNAME = ".routing-violations"

_ENVELOPE_HEADER = (
    "You are the polymarket-specialist agent. Execute this bounded "
    "T-24 research task per openclaw/prompts/specialist-delegation.md. "
    "Write your ONLY output artifact to the exact staging output_path "
    "below (an absolute path). The forbidden_path field names the "
    "authoritative research location — writing there invalidates the "
    "task. Do not write to the authoritative "
    "research/<candidate-key>.json path under any circumstance: any "
    "generic repo instruction that names research/<candidate-key>.json "
    "as the save location does NOT apply to this delegated specialist "
    "task — the envelope output_path is the single write authority. "
    "Do not touch any other file, do not spawn subagents, do not run "
    "trading or configuration commands.\n"
)

#: Issue #104: identity of the versioned prompt template the envelope
#: renders against. R1 (Kimi review): the hash covers the CONTENT of
#: this git-tracked file — the template id and the hashed entity are
#: the same object, so a future reader can open the file by id and
#: verify the hash. The in-code ``_ENVELOPE_HEADER`` is a fixed
#: dispatch preamble, NOT the versioned prompt template; it is
#: intentionally not hashed into ``prompt_hash``.
PROMPT_TEMPLATE_ID = "openclaw/prompts/specialist-delegation.md"
PROMPT_TEMPLATE_PATH = REPO_ROOT / PROMPT_TEMPLATE_ID


def prompt_template_hash(
    path: Path | None = None,
) -> str:
    """sha256 of the git-tracked prompt template file (fail-closed).

    Kimi R1: hash the actual ``specialist-delegation.md`` content —
    aligning with the eval-side rubric file-hash convention — instead
    of hashing the in-code header constant. A missing file records an
    explicit ``unavailable:`` marker (the envelope still dispatches;
    the sample is simply non-replayable).
    """
    return file_sha256(path or PROMPT_TEMPLATE_PATH)


@dataclass(frozen=True)
class SpawnOutcome:
    """Machine-readable result of one specialist spawn invocation.

    #236 PR-C2: ``raw_response`` carries the exact producer stdout
    bytes (CLI ``--json`` payload) for fail-open decision-time
    capture; ``None`` on failure/timeout paths where no trusted
    payload exists. Never logged, never persisted unbounded — the
    capture layer caps/excerpt-degrades and secret-scans it.
    """

    returncode: int
    effective_model: str
    fallback_used: bool
    fallback_layer: FallbackLayer
    fallback_reason: FallbackReason | None
    raw_trace: dict | None
    raw_response: bytes | None = None


def k3_t24_enabled(config) -> bool:
    """True when T-24 research must be routed to the specialist."""
    k3 = getattr(config, "k3_specialists", None)
    return bool(k3 is not None and k3.enabled and k3.t24_research)


def whole_run_budget_remaining(
    *,
    run_started_at_epoch: float | None,
    now_epoch: float,
    whole_run_budget_seconds: int | None = None,
) -> float | None:
    """Issue #116: remaining whole-run budget in seconds, or ``None``.

    ``None`` means the budget estimation is UNAVAILABLE (missing
    anchor); callers must treat that fail-closed — do NOT start any
    new delegation. The anchor is the epoch recorded at run start
    (cron session step 0) and the budget defaults to the production
    scan cron ``timeoutSeconds`` (1800, kept in lockstep with the
    manifest).
    """
    if run_started_at_epoch is None:
        return None
    budget = (
        whole_run_budget_seconds
        if whole_run_budget_seconds is not None
        else DEFAULT_WHOLE_RUN_BUDGET_SECONDS
    )
    return float(budget) - (float(now_epoch) - float(run_started_at_epoch))


CATCHUP_BUDGET_ANCHOR_RUN_START = "run_start"
CATCHUP_BUDGET_ANCHOR_DISPATCH_SESSION = "dispatch_session"


def budget_anchor_epoch_for_dispatch(
    *,
    candidate_key: str | None,
    run_started_at_epoch: float | None,
    dispatch_started_epoch: float | None,
) -> tuple[float | None, str]:
    """Issue #292: effective whole-run budget anchor for one k3-dispatch.

    Structural fix for the catch-up deadlock: the #116 anchor (workflow
    run start, 1800s cron-session budget) was designed for the ORIGINAL
    scan cron session. Durable T-2 candidates delegate their T-24
    catch-up HOURS after that anchor, so ``remaining = 1800 - elapsed``
    was mathematically negative for every catch-up delegation past the
    30-minute mark (issue #292: -37,553s observed 19h after run start).

    Resolution (preferred direction from the issue):

    * ``candidate_key is None`` (batch mode, the original scan cron
      session): anchor is UNCHANGED — the caller's
      ``run_started_at_epoch`` (#116 semantics, ``None`` → fail
      closed). No relaxation of the in-session budget.
    * ``candidate_key is not None`` (#121 single-candidate catch-up
      producer, invoked by the T-2 dispatcher long after workflow
      creation): each k3-dispatch invocation gets its OWN independent
      budget window anchored at ``dispatch_started_epoch`` (the
      command-entry wall clock), still sized by the same
      ``whole_run_budget_seconds`` (default 1800) and the same
      ``MIN_NEW_DELEGATION_REMAINING_SECONDS`` floor — never an
      unbounded budget.

    Fail-closed is preserved on both paths: an anchor that is missing
    (``None``) propagates as ``None`` and callers must refuse every
    new delegation.

    Design note (issue #292 review, P3-2): the per-dispatch budget
    reset is INTENTIONAL (operator ruling 2026-09-20) — a failed
    catch-up candidate may retry on a later dispatch with a fresh
    1800s window. Total catch-up spend stays bounded by the outer
    schedulers, not by this budget: T-2 claim caps (3 claims per
    candidate) plus kickoff-window expiry (window_passed) terminate
    retries; ``already_completed`` idempotency blocks re-dispatch of
    promoted research. A global catch-up budget cap is deliberately
    NOT added here; reopen #292 if retry storms are ever observed.

    Returns ``(anchor_epoch_or_None, anchor_kind)`` where anchor_kind
    is :data:`CATCHUP_BUDGET_ANCHOR_RUN_START` or
    :data:`CATCHUP_BUDGET_ANCHOR_DISPATCH_SESSION` (observability:
    budget_guard consumers record which anchor produced the window).
    """
    if candidate_key is not None:
        if dispatch_started_epoch is None:
            return None, CATCHUP_BUDGET_ANCHOR_DISPATCH_SESSION
        return float(dispatch_started_epoch), CATCHUP_BUDGET_ANCHOR_DISPATCH_SESSION
    if run_started_at_epoch is None:
        return None, CATCHUP_BUDGET_ANCHOR_RUN_START
    return float(run_started_at_epoch), CATCHUP_BUDGET_ANCHOR_RUN_START


def budget_allows_new_delegation(remaining: float | None) -> bool:
    """Issue #116 fail-safe gate: start a NEW delegation only when the
    remaining budget is known AND >= the 240s floor."""
    return remaining is not None and remaining >= MIN_NEW_DELEGATION_REMAINING_SECONDS


def clamp_spawn_timeout(
    *,
    requested_timeout_seconds: int,
    remaining: float | None,
) -> int | None:
    """Issue #116 R1 blocker 2 + R2 blocker 1: clamp the ACTUAL spawn
    timeout to the whole-run remaining budget (never start a task
    whose allowed execution time exceeds the cron remaining budget).

    Reserves :data:`SPAWN_GRACE_SECONDS` (the spawn runner's
    subprocess kill margin) PLUS :data:`FINALIZE_RESERVE_SECONDS`
    (the run's non-delegation tail: validation/promote, checkpoint,
    reconcile, report) so ``timeout + grace + finalize <= remaining``.
    Returns ``None`` when the clamped window falls below
    :data:`MIN_SPAWN_TIMEOUT_SECONDS` — the caller must REFUSE to
    spawn and keep the candidate pending (fail-closed). Budget
    estimation unavailable (``remaining is None``) also refuses.
    """
    if remaining is None:
        return None
    allowed = (
        int(remaining) - SPAWN_GRACE_SECONDS - FINALIZE_RESERVE_SECONDS
    )
    if allowed < MIN_SPAWN_TIMEOUT_SECONDS:
        return None
    return min(int(requested_timeout_seconds), allowed)


#: Issue #158 P1: conservative default per-delegation duration used by
#: the T-24 capacity prediction when no ledger history exists yet
#: (first occurrence of a dense cohort). Production #90 observation:
#: p50 ~100s, p95 ~173s, max ~425s — 150s sits between p50 and p95.
DEFAULT_T24_DELEGATION_SECONDS = 150.0

#: Issue #158 P1: percentile (0-1) of historical delegation latency used
#: as the per-delegation capacity estimate (conservative sizing).
T24_CAPACITY_LATENCY_PERCENTILE = 0.95

#: Issue #158 P2: bounded T-24 dispatch concurrency — at most this many
#: T-24 delegations may be in flight (spawned -> completed) at once.
#: User ruling 2026-09: concurrency 2 is acceptable (K3 quota peak
#: doubling confirmed); 2026-09-04 dense cohort of 21 candidates took
#: 21 × ~150s ≈ 3150s serial and breached the 1800s T-24 SLA, while
#: bounded-2 ≈ 1600s fits one slot. This is a HARD CAP: it is exposed
#: as a constant (not unbounded config) and MUST NOT be raised without
#: an explicit user ruling (K3 quota + budget semantics review).
T24_DISPATCH_MAX_CONCURRENCY = 2

#: Issue #158 P2 review P1-2: wall-clock budget a worker thread waits
#: for the dispatcher thread to execute its queued scan-note marker
#: before abandoning the marker (diagnostic recorded) and returning.
#: Healthy dispatch drains the marker queue every loop iteration
#: (~50ms), so this only ever fires when the dispatcher thread has
#: crashed or is tearing down — the worker must never hang on it.
T24_MARKER_DRAIN_TIMEOUT_SECONDS = 30.0


class T24InflightDelegation(NamedTuple):
    """Issue #158 P2: one registered in-flight T-24 delegation."""

    candidate_key: str
    started_epoch: float
    #: conservative remaining-duration estimate for the reservation
    #: model (p95/default per-delegation latency); decays with wall
    #: clock so a long-running delegation frees budget gradually.
    estimate_seconds: float


class T24InflightRegistry:
    """Issue #158 P2: thread-safe registry of in-flight T-24 delegations.

    Budget-reservation model for bounded-concurrency dispatch: a NEW
    delegation may spawn only when the whole-run remaining budget
    MINUS the summed remaining estimates of the currently in-flight
    delegations still clears the #116/#117 shared floor
    (``MIN_NEW_DELEGATION_REMAINING_SECONDS``). This is deliberately
    NOT 2× serial accumulation: in-flight delegations run in parallel
    on the wall clock, so each reserves only its own remaining window
    (decaying as the wall clock advances), and the reservation is a
    belt-and-suspenders admission gate on top of the per-delegation
    spawn clamp (each spawn window is already individually clamped to
    the whole-run remaining budget minus grace+finalize). Fail-closed
    semantics are unchanged: a missing budget anchor refuses new
    spawns regardless of the registry state.
    """

    def __init__(self, per_delegation_estimate_seconds: float):
        self._default_estimate = float(per_delegation_estimate_seconds)
        self._lock = threading.Lock()
        self._inflight: dict[str, T24InflightDelegation] = {}

    def register(
        self,
        candidate_key: str,
        *,
        started_epoch: float,
        estimate_seconds: float | None = None,
    ) -> None:
        entry = T24InflightDelegation(
            candidate_key=candidate_key,
            started_epoch=float(started_epoch),
            estimate_seconds=(
                float(estimate_seconds)
                if estimate_seconds is not None
                else self._default_estimate
            ),
        )
        with self._lock:
            self._inflight[candidate_key] = entry

    def release(self, candidate_key: str) -> None:
        with self._lock:
            self._inflight.pop(candidate_key, None)

    def reserved_remaining_seconds(
        self, *, now_epoch: float, exclude_key: str | None = None
    ) -> float:
        """Summed remaining-duration estimates of in-flight delegations.

        Each in-flight delegation reserves
        ``max(0, estimate - (now - started))``: a delegation that has
        already consumed most of its estimated window releases its
        reservation accordingly (fail-safe in the conservative
        direction — the estimate never grows)."""
        now = float(now_epoch)
        total = 0.0
        with self._lock:
            for entry in self._inflight.values():
                if exclude_key is not None and entry.candidate_key == exclude_key:
                    continue
                total += max(
                    0.0,
                    entry.estimate_seconds - (now - entry.started_epoch),
                )
        return total

    def inflight_count(self) -> int:
        with self._lock:
            return len(self._inflight)


def concurrency_adjusted_remaining(
    wall_remaining: float | None,
    inflight_reserved_seconds: float,
) -> float | None:
    """Issue #158 P2: budget remaining for a NEW delegation spawn.

    ``None`` (missing #116 anchor) propagates — fail closed, zero
    relaxation. Otherwise the in-flight reservation is subtracted
    from the wall-clock remaining budget before the #116/#117 floor
    check / spawn clamp."""
    if wall_remaining is None:
        return None
    return float(wall_remaining) - float(inflight_reserved_seconds)


def t24_delegation_latency_samples(
    runs_dir: str | Path,
    run_id: str,
) -> list[float]:
    """Issue #158 P1: historical per-delegation durations for one run.

    Deterministic read over the run's ``delegations.jsonl`` ledger:
    for every terminal T-24 delegation row the duration is
    ``finished_at - started_at`` of the matching SPAWNED intent row
    (matched by the durable dispatch_id + attempt identity, with the
    legacy task_id fallback for pre-#112 rows). Returns a sorted list
    of durations in seconds; empty when the run has no terminal
    history yet (callers fall back to the default estimate)."""
    ledger = default_ledger_path(runs_dir, run_id)
    if not ledger.is_file():
        return []
    try:
        records = parse_ledger(ledger)
    except (OSError, ValueError):
        return []
    spawned_at: dict[tuple, float] = {}
    samples: list[float] = []
    for record in records:
        if record.phase != T24_DELEGATION_PHASE:
            continue
        if record.status is DelegationStatus.SPAWNED:
            if record.started_at:
                try:
                    ts = datetime.fromisoformat(record.started_at).timestamp()
                except ValueError:
                    continue
                spawned_at[(record.task_id, record.dispatch_id, record.attempt)] = ts
            continue
        if record.finished_at:
            # Issue #532: reconciliation settlements (error_class=reconciled_*)
            # close delegations that were stranded across scan cycles by drain
            # outages; their finished_at - started_at is backlog waiting time,
            # not real research latency. Including them poisons the p95 and
            # starves the whole-run budget guard (observed 24061s p95 → 0/23
            # batch serviced). Exclude them from the latency history.
            if (record.error_class or "").startswith("reconciled_"):
                continue
            # Issue #580 ③ (superset of #577/PR #578): rate-limit and
            # timeout-class terminal rows carry QUOTA-WAIT wall clock,
            # not research latency. During the 2026-11-28 429 windows a
            # killed 900s tick's terminal row had finished_at stamped
            # hours later (401min observed); the fake duration poisoned
            # ledger_p95 and the budget guard judged overload with only
            # 2 candidates. Exempt, fail-closed for the latency
            # distribution only (the ledger rows themselves are kept):
            #   - error_class spawn_timeout (whole-spawn timeout);
            #   - error_class mentioning rate_limit / 429 (provider-side
            #     limiter killed the attempt);
            #   - terminal fallback_reason rate_limit / timeout bucket.
            _ec = (record.error_class or "")
            _fr = getattr(record.fallback_reason, "value", None) or (
                record.fallback_reason
                if isinstance(record.fallback_reason, str)
                else None
            )
            if (
                "timeout" in _ec
                or "rate_limit" in _ec
                or "429" in _ec
                # PR #582 review P2-2: quota-class failures are also
                # limiter quota-wait (classify_provider_failure puts a
                # 429-with-quota-text into the QUOTA bucket before the
                # 429/rate-limit branch ever runs) — exempt it too.
                or _fr in ("rate_limit", "timeout", "quota")
            ):
                continue
            try:
                finished = datetime.fromisoformat(record.finished_at).timestamp()
            except ValueError:
                continue
            start = spawned_at.get(
                (record.task_id, record.dispatch_id, record.attempt)
            )
            if start is not None:
                duration = finished - start
                if duration > 0:
                    samples.append(duration)
    samples.sort()
    return samples


def percentile_of(sorted_samples: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile over an already-sorted sample list."""
    if not sorted_samples:
        return None
    rank = max(
        1,
        min(len(sorted_samples), int(fraction * len(sorted_samples) + 0.999999)),
    )
    return sorted_samples[rank - 1]


def t24_capacity_estimate(
    runs_dir: str | Path,
    run_id: str,
) -> tuple[float, str]:
    """Issue #158 P1: ``(per_delegation_seconds, latency_source)``.

    Prefers the deterministic p95 of the run's own terminal delegation
    history (``ledger_p95``); falls back to the conservative production
    default (``default``) when the ledger has no durations yet."""
    p95 = percentile_of(
        t24_delegation_latency_samples(runs_dir, run_id),
        T24_CAPACITY_LATENCY_PERCENTILE,
    )
    if p95 is not None:
        return float(p95), "ledger_p95"
    return DEFAULT_T24_DELEGATION_SECONDS, "default"


def predict_t24_capacity(
    *,
    pending_count: int,
    per_delegation_seconds: float,
    remaining_seconds: float | None,
    max_concurrent_delegations: int = 1,
) -> dict:
    """Issue #158 P1: deterministic dense-cohort capacity prediction.

    Compares the predicted service time of the pending batch against
    the remaining whole-run budget, BEFORE dispatch. When the prediction
    says the batch cannot be fully serviced this occurrence, the
    ``overload`` flag and the deterministic deferred-prefix count are
    the audit record (#158 acceptance 3: the deadline risk is emitted
    BEFORE the SLA breach, not discovered on the next scan).

    Issue #158 P2: ``max_concurrent_delegations`` updates the service
    model to the bounded-concurrency dispatch timeline — delegations
    are serviced in waves of at most ``max_concurrent_delegations``
    running in PARALLEL on the wall clock (serial sum only within the
    wave count). The admission rule is the SAME deterministic budget
    model as the live #116/#117 gate, applied per candidate through
    the shared helpers (``concurrency_adjusted_remaining`` +
    ``budget_allows_new_delegation``): a candidate counts as
    serviceable only while its effective budget — wave-remaining
    minus the per-delegation reservations of its already-counted
    wave siblings — clears the shared floor
    (``MIN_NEW_DELEGATION_REMAINING_SECONDS`` = 360s), and each fully
    counted wave consumes one ``per_delegation_seconds`` from the
    wave-remaining budget. This matches the live admission pass when
    delegations run to their per-delegation estimate (the
    conservative direction: live overruns only shrink the budget
    further). Default 1 keeps the P1 (serial) prediction semantics
    byte-for-byte.

    ``remaining_seconds=None`` (missing #116 anchor) keeps the
    prediction deterministic: budget unavailable -> nothing is
    serviceable this occurrence and the existing fail-closed loop owns
    the behavior. """
    predicted_total = (
        float(pending_count) * float(per_delegation_seconds)
        + FINALIZE_RESERVE_SECONDS
    )
    concurrency = max(1, int(max_concurrent_delegations))
    if remaining_seconds is None:
        serviceable = 0
        overload = pending_count > 0
    else:
        serviceable = 0
        remaining_budget = float(remaining_seconds)
        pending = int(pending_count)
        wave_inflight = 0
        while pending > 0:
            # Same deterministic budget model as the live admission
            # pass: the candidate's effective budget is the wave
            # remaining budget minus the per-delegation reservations
            # of its already-counted wave siblings, checked against
            # the shared #116/#117 floor via the shared helpers.
            effective = concurrency_adjusted_remaining(
                remaining_budget,
                wave_inflight * float(per_delegation_seconds),
            )
            if not budget_allows_new_delegation(effective):
                break
            serviceable += 1
            pending -= 1
            wave_inflight += 1
            if wave_inflight >= concurrency:
                # wave fully counted on the parallel timeline: the
                # wall clock advanced one per-delegation window
                remaining_budget -= float(per_delegation_seconds)
                wave_inflight = 0
        overload = pending_count > serviceable
    return {
        "pending_count": int(pending_count),
        "per_delegation_seconds": float(per_delegation_seconds),
        "remaining_seconds": (
            None if remaining_seconds is None else float(remaining_seconds)
        ),
        "predicted_total_seconds": predicted_total,
        "serviceable_estimate": serviceable,
        "expected_deferred_count": max(0, pending_count - serviceable),
        "overload": overload,
        "max_concurrent_delegations": concurrency,
    }


def t24_deadline_pressure_limit(
    *,
    remaining_keys,
    candidates_by_key: dict,
    now: datetime,
    base_limit: int,
) -> dict:
    """Issue #158 P1: deadline-pressure adaptive batch limit.

    ``remaining_keys`` arrives in ``rank_research_candidates`` order
    (deadline tier FIRST — a candidate whose usable cutoff falls
    before the next scheduled base occurrence is served by the current
    slot or not at all). When the deadline-pressure (tier-0) prefix
    exceeds the base ``SCAN_RESEARCH_BATCH_LIMIT``, the batch limit is
    raised to cover the whole tier-0 prefix so deadline-critical
    candidates are dispatched in the CURRENT slot instead of silently
    rolling to a slot past their T-24 SLA. Ordering semantics are
    untouched: the expanded batch is still the same deterministic
    ranked prefix, and the #116/#117 per-candidate budget guard still
    stops the loop fail-safely when the run budget runs out."""
    # Same import cycle pattern as trader/daily.py rank_research_candidates
    from trader.automation import next_base_occurrence
    from trader.risk import strategy_expiry

    next_occurrence = next_base_occurrence(now)
    tier0_count = 0
    for key in remaining_keys:
        candidate = candidates_by_key.get(key)
        if candidate is None:
            continue
        if strategy_expiry(candidate.kickoff_utc, "T2") < next_occurrence:
            tier0_count += 1
        else:
            # ranked order: tier-0 is a prefix, stop at the first tier-1
            break
    expanded_limit = max(base_limit, tier0_count)
    return {
        "base_limit": int(base_limit),
        "deadline_pressure_count": tier0_count,
        "batch_limit": expanded_limit,
        "expanded": expanded_limit > base_limit,
    }


def t24_task_id(run_id: str, candidate_key: str) -> str:
    """Envelope task id: ``<RUN_ID>-t24-<candidate-key>`` (§1)."""
    return f"{run_id}-t24-{candidate_key}"


def new_dispatch_id() -> str:
    """Issue #112 P0-A: unique id for ONE physical dispatch occurrence.

    ``delegate_t24_candidate()`` generates one dispatch-id per
    occurrence and persists it BEFORE any spawn, so every producer
    invocation gets a fresh OpenClaw session identity even though the
    ledger task_id stays stable across occurrences."""
    return uuid.uuid4().hex


def t24_session_key(task_id: str, dispatch_id: str, attempt: int = 1) -> str:
    """Issue #112 P0-A: attempt-scoped OpenClaw session identity.

    The stable ledger ``task_id`` is NOT a safe session identity —
    OpenClaw sessions are stateful (``modelOverrideSource=auto``
    fallback selection persists as session state), so a later
    occurrence on the same session can start directly on the fallback
    model with ``fallbackUsed=false``. Every physical producer
    invocation therefore spawns under
    ``agent:polymarket-specialist:<task_id>:<dispatch-id>:a<attempt>``
    — fresh per occurrence AND per attempt. This is a local
    k3_dispatch fix, not a generic session framework."""
    return f"agent:{SPECIALIST_AGENT_ID}:{task_id}:{dispatch_id}:a{attempt}"


def _sidecar_path(
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    *,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> Path:
    """Attempt-scoped sidecar path (R4 P0; #112 R2 P0-2 dispatch-scoped).

    Every dispatch round writes its own sidecar — the initial K3
    round is ``attempt=1`` and the GLM semantic retry is
    ``attempt=2``. The old single ``<task_id>.json`` sidecar aliased
    both rounds into one file, leaving a crash window where a stale
    K3 identity could validate/promote a GLM retry artifact.

    Issue #112 R2 P0-2: when the physical occurrence is durably
    identified (dispatch_id from the ledger SPAWNED row), the sidecar
    is DISPATCH-SCOPED —
    ``<task_id>.<dispatch_id>.attempt<n>.json`` — so a later
    occurrence of the SAME stable task can never overwrite the
    previous occurrence's provenance, and reconcile can select the
    current dangling occurrence's identity by its durable dispatch
    id. The legacy task+attempt shape is kept only for rows/sidecars
    written before the dispatch-id existed.
    """
    if dispatch_id:
        name = f"{task_id}.{dispatch_id}.attempt{max(1, attempt)}.json"
    else:
        suffix = "" if attempt <= 1 else f".attempt{attempt}"
        name = f"{task_id}{suffix}.json"
    return (
        Path(runs_dir)
        / run_id
        / SPAWN_SIDECAR_DIRNAME
        / name
    )


def _reconcile_spawn_intent(
    task_id: str, records
) -> tuple[bool, int, str | None]:
    """Derive the CURRENT dangling occurrence's attempt identity.

    Issue #112 R2 P0-2: the durable SPAWNED row now carries the
    physical occurrence identity (``dispatch_id`` + ``attempt``), so
    the current dangling round is read DIRECTLY from that row. The
    legacy fallback (rows without an attempt field) keeps the old
    heuristic — a semantic-retry SPAWNED row anywhere in the task's
    history proves a retry round was dispatched — but for NEW rows
    the cross-occurrence ``any(...)`` scan is forbidden: a prior
    occurrence's retry history must never relabel a fresh attempt-1
    crash as a semantic-retry round. Returns
    ``(semantic_retry_intent, attempt, dispatch_id)``.
    """
    spawned = records[-1] if records else None
    attempt = getattr(spawned, "attempt", None) if spawned else None
    dispatch_id = getattr(spawned, "dispatch_id", None) if spawned else None
    if attempt is not None:
        retry_intent = bool(
            attempt >= 2
            or (
                spawned.fallback_layer  # type: ignore[union-attr]
                is FallbackLayer.SEMANTIC_RETRY
            )
        )
        return retry_intent, int(attempt), dispatch_id
    # legacy rows (pre-dispatch-id ledger history)
    retry_intent = any(
        r.task_id == task_id
        and r.status is DelegationStatus.SPAWNED
        and r.fallback_layer is FallbackLayer.SEMANTIC_RETRY
        for r in records
    )
    return retry_intent, (2 if retry_intent else 1), None


def _default_git_head() -> str:
    """Real git HEAD revision for this checkout (fail-closed marker)."""
    return git_head_revision(REPO_ROOT)


def research_envelope_provenance(
    *,
    model_ref: str,
    git_head: Callable[[], str] | None = None,
) -> dict:
    """Issue #104 provenance block for one research envelope.

    Kimi acceptance 1: every new research run envelope records the
    prompt template identity (id + revision + sha256), the effective
    model params, and the config/harness git revisions. ``prompt_revision``,
    ``config_revision`` and ``harness_revision`` all resolve to the
    repo git HEAD because the prompt, the config and the harness code
    are versioned by the same git checkout. Fail-closed: a git failure
    is persisted as an explicit ``unavailable:*`` marker (the envelope
    still dispatches — provenance gaps must not block the run, they
    only make the sample non-replayable).
    """
    revision = (git_head or _default_git_head)()
    return {
        "issue": 104,
        "prompt_template_id": PROMPT_TEMPLATE_ID,
        "prompt_revision": revision,
        "prompt_hash": prompt_template_hash(),
        "model_params": {
            "model_ref": model_ref,
            "reasoning_effort": "medium",
            # R1 (Kimi review): the specialist delegation surface exposes
            # NO sampling knobs — provider defaults are used. Record that
            # explicitly so backtests can distinguish "provider default"
            # from "not captured" (null would be ambiguous).
            "sampling_params": "provider-default",
        },
        "config_revision": revision,
        "harness_revision": revision,
    }


def empty_context_manifest() -> dict:
    """Issue #104 context manifest skeleton (references only).

    The T-24 specialist runs with a fixed, session-scoped tool set and
    no per-run parent-side memory injection, so the default manifest is
    empty lists — the shape is the contract. Callers with richer
    context pass their own manifest; content is never copied, only
    ids/queries/tool names are recorded so git can recover the rest.
    """
    return {
        "memory_entry_ids": [],
        "retrieval_queries": [],
        "tools": [],
        "note": (
            "references only; content is recoverable from git/repo state"
        ),
    }


def build_t24_envelope(
    *,
    run_id: str,
    workflow_id: str,
    candidate,
    research_dir: str | Path,
    time_budget_seconds: int,
    now: datetime | None = None,
    model_ref: str = K3_MODEL_REF,
    git_head: Callable[[], str] | None = None,
    context_manifest: dict | None = None,
    attempt: int = 1,
    dispatch_id: str | None = None,
    feature_snapshot: dict | None = None,
    lesson_context: dict | None = None,
) -> tuple[str, Path]:
    """Deterministically render the Phase 1 envelope for one candidate.

    Returns ``(task_id, message_path)`` where the message file is the
    exact payload handed to the specialist spawn (idempotent rewrite,
    parent does not compose it by hand).
    Issue #112 P0-C: the message file is ATTEMPT-SCOPED
    (``<candidate>.envelope.attempt-<n>.json``) so the K3 round and
    the GLM semantic retry round never overwrite each other's exact
    producer payload — schema-parity audits (#90) can replay both.
    """
    task_id = t24_task_id(run_id, candidate.candidate_key)
    # #99 P0-2: hand the specialist an ABSOLUTE resolved staging path so
    # a different specialist cwd can never reinterpret a relative path.
    staging = research_staging_path(research_dir, candidate.candidate_key).resolve()
    # R2 P1: defense-in-depth — the authoritative location is also
    # named explicitly (absolute resolved) as a forbidden path.
    forbidden = (
        (Path(research_dir) / f"{candidate.candidate_key}.json").resolve()
    )
    deadline = candidate.kickoff_utc.timestamp() - 60
    manifest = empty_context_manifest()
    if context_manifest:
        manifest.update(context_manifest)
    # Issue #108: machine-readable producer contract descriptor.
    descriptor = research_schema_descriptor()
    envelope = {
        "task_id": task_id,
        "phase": T24_DELEGATION_PHASE,
        "parent_run_id": run_id,
        "workflow_id": workflow_id,
        "subject_id": candidate.candidate_key,
        "model_ref": model_ref,
        "reasoning_effort": "medium",
        "candidate": {
            "competition": candidate.competition,
            "home_team": candidate.home_team,
            "away_team": candidate.away_team,
            "kickoff_utc": candidate.kickoff_utc.isoformat(),
            "question": candidate.question,
            "market_id": candidate.market_id,
            "rules": candidate.rules,
        },
        "deadline_epoch": deadline,
        "time_budget_seconds": time_budget_seconds,
        "output_path": str(staging),
        "forbidden_path": str(forbidden),
        "forbidden_path_contract": (
            "writing to forbidden_path invalidates the task; the "
            "envelope output_path is the single write authority"
        ),
        "output_contract": (
            "research JSON per trader.research.load_research: ranking, "
            "confidence, market_consistency, veto_reasons, limitations, "
            "evidence[], non-empty contrary_case, summary"
        ),
        # Issue #108: machine-readable producer contract (normative).
        # Additive per triage: output_contract stays as human-readable
        # prose for compatibility; output_schema* fields are the
        # authority. Derived from the Pydantic ResearchAssessment model
        # (single source of truth) — never hand-written.
        "output_schema_id": descriptor["schema_id"],
        "output_schema_version": descriptor["schema_version"],
        "output_schema_hash": descriptor["schema_hash"],
        "output_schema": descriptor["json_schema"],
        # R1 P0-1: task-bound acceptance constraints that cannot live in
        # the versioned schema (they differ per delegation): load_research
        # enforces market_id == the requested market exactly.
        "output_constraints": {
            "expected_market_id": candidate.market_id,
        },
        "authority_boundary": (
            "specialist has zero trading/config/scheduler authority"
        ),
        # Issue #104: full provenance snapshot so future harness
        # evolution can distinguish "strategy was bad" from "prompt /
        # params / config were different" (Kimi acceptance 1).
        "provenance": research_envelope_provenance(
            model_ref=model_ref, git_head=git_head
        ),
        # Issue #104: decision-time context references (ids/queries /
        # tool names only — never content copies).
        "context_manifest": manifest,
    }
    # #126 Phase D: attach the FootballFeatureSnapshotV1 wiring to the
    # research INPUT (input_refs + feature block). ``None`` (flag OFF)
    # leaves the envelope byte-identical to the pre-wiring shape.
    attach_feature_snapshot(envelope, feature_snapshot)
    # #551 PR-3: market-blind lesson-context wiring into the V1 (v1.1.1
    # live) T-24 research prompt — the primary #551 injection target
    # (the V2 main-chain assembly point is retired). ``None`` (flag
    # OFF, the default) leaves the envelope byte-identical to the
    # pre-PR-3 v1.1.1 shape. The v1 envelope itself is NOT
    # market-blind-scanned whole (its producer contract still includes
    # market_consistency on the OUTPUT side — the blindness contract
    # applies to the INPUT side); the lesson block is scanned in
    # isolation, exactly like the v2 builder's defense-in-depth.
    lesson_envelope_probe: dict = {}
    attach_lesson_context(lesson_envelope_probe, lesson_context)
    assert_market_blind(lesson_envelope_probe)
    attach_lesson_context(envelope, lesson_context)
    lines = [_ENVELOPE_HEADER, json.dumps(envelope, indent=2, sort_keys=True)]
    # Issue #112 R2 P0-2: the exact producer payload is DISPATCH-scoped
    # — the same stable task's later occurrence never overwrites the
    # previous occurrence's a1/a2 envelope (provenance stays auditable).
    if dispatch_id:
        envelope_name = (
            f"{candidate.candidate_key}.envelope.{dispatch_id}"
            f".attempt-{max(1, attempt)}.json"
        )
    else:
        envelope_name = (
            f"{candidate.candidate_key}.envelope.attempt-{max(1, attempt)}.json"
        )
    msg_path = staging.parent / envelope_name
    msg_path.parent.mkdir(parents=True, exist_ok=True)
    msg_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return task_id, msg_path


def _trace_model(trace: dict | None) -> tuple[str, bool, FallbackLayer]:
    """Extract (effective_model, fallback_used, layer) from the CLI trace."""
    if not isinstance(trace, dict):
        return "", False, FallbackLayer.NONE
    provider = str(trace.get("winnerProvider") or "")
    model = str(trace.get("winnerModel") or "")
    fallback_used = bool(trace.get("fallbackUsed"))
    # Issue #496: the gateway executionTrace winnerModel is sometimes
    # already fully qualified (contains "/", e.g. "kimi/kimi-for-coding").
    # Naive f"{provider}/{model}" concatenation produced a triple-segment
    # effective_model ("kimi/kimi/kimi-for-coding") that fails DelegationRecord
    # validation and the sanctioned-identity check. Normalize: when the model
    # is already fully qualified, it wins as-is; only bare model names get the
    # provider prefix. A fully-qualified model that DISAGREES with the trace
    # provider is still used as-is (fail-closed downstream on sanction check).
    # Deliberately NO provider/model cross-validation: the provider label and
    # the model prefix legitimately disagree after rebrands (see #542 moonshot
    # rebrand) — adding a cross-check would regress those traces.
    if provider and model:
        if "/" in model:
            effective = model
        else:
            effective = f"{provider}/{model}"
    else:
        effective = model or provider
    layer = FallbackLayer.NATIVE_PROVIDER if fallback_used else FallbackLayer.NONE
    return effective, fallback_used, layer


def _trustworthy_identity(
    outcome: SpawnOutcome, *, request_model_ref: str | None = None
) -> bool:
    """R2 P0-2: rc=0 success requires a recognized execution identity.

    The trace-extracted effective model must be exactly one of the
    sanctioned identities (K3 request target, or the single GLM
    fallback). An empty / unrecognized winner means the CLI exited 0
    without a trustworthy ``executionTrace`` — never a success path.
    """
    # Issue #287: the sanctioned K3 request target is either the legacy
    # kimi/k3 ref or the production primary since 2026-09-20
    # (kimi/kimi-for-coding) — both recognized K3-family request
    # targets alongside the single GLM fallback.
    sanctioned = {
        K3_MODEL_REF,
        KIMI_FOR_CODING_MODEL_REF,
        GLM_FALLBACK_MODEL_REF,
    }
    # Issue #561: the GLM default tier drifted to glm-5.3; the whole
    # GLM family is the sanctioned fallback producer.
    sanctioned.update(GLM_FAMILY_SANCTIONED_MODEL_REFS)
    # Issue #540: the consumer loop knows the model THIS delegation
    # actually requested. A pinned non-K3 producer (e.g. the V1S
    # deepseek-v4-pro arm) is sanctioned exactly when the effective
    # identity equals that request — the dispatcher transparently
    # routes the request, so an exact match is the same trust root as
    # the K3 family check. Anything else (including empty or foreign
    # identities) still fails closed.
    if request_model_ref:
        sanctioned.add(request_model_ref)
    return outcome.effective_model in sanctioned


def _bridge_queue_root():
    """Issue #487: the armed spawn-bridge queue root (call-time env).

    bridge_transport_active() already verified the root is set, so a
    missing root here is an internal invariant violation - raise
    rather than silently fall back to a transport the gateway will
    reject.
    """
    from trader.spawn_proxy import bridge_root_from_env

    root = bridge_root_from_env()
    if root is None:
        raise RuntimeError(
            "spawn bridge transport active but queue root missing "
            "(K3_SPAWN_BRIDGE_ROOT) - internal invariant violation"
        )
    return root


def spawn_specialist(
    *,
    task_id: str,
    message_path: str | Path,
    timeout_seconds: int,
    cli_argv: list[str] | None = None,
    runner=subprocess.run,
    model_override: str | None = None,
    dispatch_id: str | None = None,
    attempt: int = 1,
) -> SpawnOutcome:
    """Invoke the deployed OpenClaw CLI deterministically.

    Default entry point (verified on production OpenClaw 2026.7.1-2)::

        openclaw agent --agent polymarket-specialist \\
            --session-key agent:polymarket-specialist:<task_id> \\
            --message-file <envelope> --json --timeout <seconds>

    ``model_override`` appends ``--model <id>`` — a REAL execution
    control (R3 P0-2), not message content. The #96 GLM semantic
    retry must be enforced at the runner boundary so the specialist
    profile's K3 primary can never win the retry round.

    Issue #112 P0-A: when ``dispatch_id`` is supplied the session key
    is attempt-scoped
    (``agent:polymarket-specialist:<task_id>:<dispatch-id>:a<n>``);
    the bare-task_id shape is only kept for legacy direct calls.

    ``cli_argv``/``runner`` are injection points for tests only. A
    ``TimeoutExpired`` is mapped to a deterministic timeout outcome
    (terminal TIMED_OUT accounting happens in the caller), never an
    unhandled escape (R1 P1-6).
    """
    # Issue #487: agent-exec environments must not nest gateway-agent
    # CLI spawns (2026.10.7 inter-session attribution guard). When the
    # dispatch entry armed the spawn-bridge queue root, route this one
    # spawn through the attributed file-queue transport instead of the
    # CLI subprocess: identical call/return contract, identical
    # fail-closed timeout mapping. Test injections (cli_argv/runner)
    # and explicit cli transport keep the subprocess path untouched.
    from trader.spawn_proxy import (
        bridge_transport_active,
        wait_for_bridge_response,
        write_bridge_request,
    )

    if dispatch_id:
        session_key = t24_session_key(task_id, dispatch_id, attempt)
    else:
        session_key = f"agent:{SPECIALIST_AGENT_ID}:{task_id}"
    if bridge_transport_active(cli_argv=cli_argv, runner=runner):
        message = Path(message_path).read_text(encoding="utf-8")
        write_bridge_request(
            _bridge_queue_root(),
            dispatch_id=dispatch_id or task_id,
            attempt=attempt,
            task_id=task_id,
            session_key=session_key,
            message=message,
            timeout_seconds=timeout_seconds,
            model_override=model_override,
        )
        return wait_for_bridge_response(
            _bridge_queue_root(),
            dispatch_id=dispatch_id or task_id,
            attempt=attempt,
            timeout_seconds=timeout_seconds,
        )
    argv = cli_argv or ["openclaw"]
    cmd = [
        *argv,
        "agent",
        "--agent",
        SPECIALIST_AGENT_ID,
        "--session-key",
        session_key,
        "--message-file",
        str(message_path),
        "--json",
        "--timeout",
        str(timeout_seconds),
    ]
    if model_override:
        cmd.extend(["--model", model_override])
    try:
        completed = runner(
            cmd, capture_output=True, text=True, timeout=timeout_seconds + 60
        )
    except subprocess.TimeoutExpired:
        return SpawnOutcome(
            returncode=124,
            effective_model="",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=FallbackReason.TIMEOUT,
            raw_trace=None,
        )
    trace = None
    raw_response: bytes | None = None
    if completed.returncode == 0:
        raw_response = (completed.stdout or "").encode("utf-8", "replace")
        try:
            payload = json.loads(completed.stdout)
            trace = _find_execution_trace(payload)
        except (json.JSONDecodeError, TypeError):
            trace = None
    if completed.returncode != 0 or trace is None:
        # #434 P1: a nonzero CLI exit is NOT automatically a provider
        # death — the OpenClaw CLI exits nonzero on its own internal
        # ``--timeout`` while the underlying agent session keeps
        # running (observed in #434: the specialist finished GLM ~5
        # minutes AFTER the parent recorded failed_provider and the
        # V1S quota gate closed the whole day). Classify the failure
        # bucket from the actual stderr/stdout text so a CLI-internal
        # timeout stays durably distinguishable from a real provider
        # fault.
        failure_text = " ".join(
            part for part in (completed.stderr, completed.stdout) if part
        ) or "provider failure"
        return SpawnOutcome(
            returncode=completed.returncode,
            effective_model="",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=classify_provider_failure(failure_text),
            raw_trace=None,
            # #236 PR-C2: rc!=0 / trace-unparseable stdout is still
            # exact negative evidence — persisted (bounded) by the
            # capture layer for Gate-0 audits.
            raw_response=(
                completed.stdout.encode("utf-8", "replace")
                if completed.stdout
                else None
            ),
        )
    effective, fallback_used, layer = _trace_model(trace)
    reason = FallbackReason.PROVIDER if fallback_used else None
    return SpawnOutcome(
        returncode=0,
        effective_model=effective,
        fallback_used=fallback_used,
        fallback_layer=layer,
        fallback_reason=reason,
        raw_trace=trace,
        raw_response=raw_response,
    )


def _find_execution_trace(payload: object) -> dict | None:
    """Locate the ``executionTrace`` block in a CLI --json payload."""
    if isinstance(payload, dict):
        if "executionTrace" in payload:
            trace = payload["executionTrace"]
            return trace if isinstance(trace, dict) else None
        for value in payload.values():
            found = _find_execution_trace(value)
            if found is not None:
                return found
    elif isinstance(payload, list):
        for item in payload:
            found = _find_execution_trace(item)
            if found is not None:
                return found
    return None


def _persist_spawn_identity(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    outcome: SpawnOutcome,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> None:
    """Durably record the actual spawn execution identity (R1 P1-4).

    Attempt-scoped (R4 P0): the initial K3 round and the GLM retry
    round each get their own sidecar, so a stale K3 identity can
    never be mistaken for the identity of a GLM retry artifact.
    """
    sidecar = _sidecar_path(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    layer = outcome.fallback_layer
    if not isinstance(layer, FallbackLayer):
        # tolerate duck-typed injected outcomes (tests pass raw strings)
        layer = FallbackLayer(layer or FallbackLayer.NONE.value)
    payload = {
        "task_id": task_id,
        "recorded_at": utc_now_iso(),
        "returncode": outcome.returncode,
        "effective_model": outcome.effective_model,
        "fallback_used": outcome.fallback_used,
        "fallback_layer": layer.value,
    }
    sidecar.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )


def _load_spawn_identity(
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    *,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> dict | None:
    # Issue #112 R2 P0-2: when the occurrence is durably identified
    # (dispatch_id from the dangling SPAWNED row), ONLY that
    # occurrence's dispatch-scoped sidecar is a valid identity source.
    # A missing scoped sidecar (hard kill between the SPAWNED ledger
    # append and _persist_pre_spawn_provenance) must fail closed as
    # identity-unknown — NEVER fall back to the legacy task+attempt
    # path, which may hold a PRIOR occurrence's stale identity.
    sidecar = _sidecar_path(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )
    if not sidecar.is_file():
        return None
    try:
        payload = json.loads(sidecar.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (json.JSONDecodeError, OSError):
        return None


def _bridge_response_outcome_for_identity(
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    *,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> SpawnOutcome | None:
    """Issue #581 P1: derive a SpawnOutcome from the spawn-bridge
    response.json of THIS dispatch occurrence, when one exists.

    Production root cause (2026-11-27/28 run 20261127T120025Z): the
    dispatcher's ``wait_for_bridge_response`` deadline expires while
    the orchestrating cron session's deterministic drain loop is
    STILL waiting on agents_wait (serial drain of a large batch:
    response.json lands minutes or hours after request.json). The
    dispatcher records TIMED_OUT / the sidecar never gets an
    execution identity, the later reconciler then fail-closes with
    reconciled_identity_untrusted even though the bridge response —
    receipt-verified by ``spawn_outcome_from_bridge_response``
    (#489/#500 linkage gate) — proves a sanctioned identity.

    This is a READ-ONLY recovery: it maps the response through the
    SAME authority the live wait loop used (request linkage check,
    identity normalization, fail-closed untrusted mapping). A
    missing request/response, or an unlinked response, returns None
    (or an explicit untrusted outcome for a malformed pair) so the
    caller keeps its fail-closed behavior.

    A response whose rc!=0 (drain-side failure) is returned as an
    outcome too — the caller can record the truthful provider
    failure instead of an identity guess.
    """
    if dispatch_id is None:
        # pre-dispatch-id ledger history: no bridge queue entry can be
        # attributed to this occurrence — never guess one.
        return None
    attempt_dir = (
        Path(runs_dir)
        / run_id
        / "spawn-bridge"
        / dispatch_id
        / f"a{max(1, int(attempt))}"
    )
    response_path = attempt_dir / "response.json"
    if not response_path.is_file():
        return None
    try:
        payload = json.loads(response_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    # The request session_key is re-read from request.json (the SAME
    # fail-closed discipline as wait_for_bridge_response): a missing
    # or corrupt request.json cannot silently disable linkage.
    request_path = attempt_dir / "request.json"
    try:
        request_payload = json.loads(request_path.read_text(encoding="utf-8"))
        request_key = (
            str(request_payload["session_key"])
            if isinstance(request_payload, dict)
            and request_payload.get("session_key")
            else None
        )
    except (OSError, json.JSONDecodeError, KeyError):
        # mirror wait_for_bridge_response: unreadable request ->
        # explicit untrusted outcome, never a silent pass
        from trader.spawn_proxy import (
            _bridge_identity_untrusted_outcome,
        )

        return _bridge_identity_untrusted_outcome(
            "bridge request unreadable during identity recovery (#581)"
        )
    from trader.spawn_proxy import spawn_outcome_from_bridge_response

    return spawn_outcome_from_bridge_response(
        payload, request_session_key=request_key
    )


def _recover_bridge_execution_identity(
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    *,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> bool:
    """Issue #581 P1: merge the bridge response identity into the
    attempt sidecar when the sidecar carries NO execution identity.

    Returns True when a sidecar identity merge happened (the caller
    should RELOAD the identity). Fail-closed: never called for a
    sidecar that already has an effective_model record (the live
    dispatcher's own write wins), never fabricates an identity when
    the bridge has no response (caller keeps identity-unknown).
    """
    sidecar = _sidecar_path(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )
    existing: dict | None = None
    if sidecar.is_file():
        try:
            loaded = json.loads(sidecar.read_text(encoding="utf-8"))
            existing = loaded if isinstance(loaded, dict) else None
        except (json.JSONDecodeError, OSError):
            existing = None
    if existing is not None and existing.get("effective_model") is not None:
        return False  # live dispatcher already recorded the identity
    outcome = _bridge_response_outcome_for_identity(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )
    if outcome is None:
        return False
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id=run_id,
        task_id=task_id,
        outcome=outcome,
        attempt=attempt,
        dispatch_id=dispatch_id,
        route_proof=None,
    )
    return True


def _persist_pre_spawn_provenance(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    authoritative_absent: bool,
    authoritative_stat: dict | None,
    attempt: int = 1,
    dispatch_id: str | None = None,
    requested_model: str | None = None,
    message_path: str | Path | None = None,
    session_key: str | None = None,
) -> None:
    """R2 P0-3b: durable, attempt-scoped pre-spawn provenance.

    Issue #112 P0-A/P0-C additions: the dispatch-id (persisted BEFORE
    spawn so every physical invocation is durably identified), the
    requested model, the attempt-scoped message file identity
    (path + sha256), the actual OpenClaw session key, and the
    producer-contract schema descriptor (id/version/hash). All
    additive fields — the crash/restart provenance gate semantics
    are unchanged.

    Written to the same delegation-attempts sidecar authority BEFORE
    each dispatch round (attempt 1 = K3, attempt 2 = enforced-GLM
    semantic retry). The in-process snapshot alone cannot protect the
    crash/restart reconciliation window: a specialist that miswrites
    the authoritative path, followed by a parent crash before the
    synchronous recovery, must NOT be laundered by
    ``reconcile_terminal_accounting`` inferring COMPLETED_VALID from
    ``final_path + trusted identity`` alone.
    """
    sidecar = _sidecar_path(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {
        "pre_spawn_authoritative_absent": bool(authoritative_absent),
        "attempt": attempt,
    }
    if dispatch_id:
        payload["dispatch_id"] = dispatch_id
    if requested_model:
        payload["requested_model"] = requested_model
    if message_path is not None:
        payload["message_path"] = str(message_path)
        payload["message_sha256"] = file_sha256(Path(message_path))
    if session_key:
        payload["session_key"] = session_key
    # Issue #112 P0-C: machine-readable producer contract identity so
    # K3/GLM schema parity (#90) is auditable per attempt without
    # relying on an overwritten latest envelope.
    descriptor = research_schema_descriptor()
    payload["output_schema_id"] = descriptor["schema_id"]
    payload["output_schema_version"] = descriptor["schema_version"]
    payload["output_schema_hash"] = descriptor["schema_hash"]
    if authoritative_stat is not None:
        payload["pre_spawn_authoritative_stat"] = authoritative_stat
    sidecar.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )


def _normalize_native_fallback_outcome(
    outcome: SpawnOutcome,
    *,
    task_id: str,
    dispatch_id: str | None,
    attempt: int,
    sessions_root: str | Path | None = None,
) -> tuple[SpawnOutcome, dict | None]:
    """Issue #112 R3 (triage comment 5452419542, Option B): when the
    top-level result is ``effective=zai/glm-5.2, fallbackUsed=false``
    (mid-session native failover invisible to the trace flag), prove
    the ordered same-session K3→structured-error→GLM chain from the
    exact dispatch/attempt session's routing metadata and normalize
    the outcome to the TRUTHFUL native fallback identity.

    Proof failure (missing/malformed/ambiguous/cross-session/
    unbound, or no dispatch-id binding) returns the outcome unchanged
    — the caller's existing ``spawn_model_route_mismatch`` fail-closed
    guard then applies. Only attempt-1 K3-request rounds are
    normalizable (the enforced-GLM semantic retry round is attempt 2
    and never needs it). Only bounded routing metadata/proof hash is
    returned (never model message content)."""
    if (
        dispatch_id is None
        or attempt != 1
        or outcome.returncode != 0
        or outcome.effective_model != GLM_FALLBACK_MODEL_REF
        or outcome.fallback_used
    ):
        return outcome, None
    session_key = t24_session_key(task_id, dispatch_id, attempt)
    proof: NativeFallbackProof | None = prove_native_fallback(
        task_id=task_id,
        dispatch_id=dispatch_id,
        attempt=attempt,
        session_key=session_key,
        sessions_root=sessions_root,
    )
    if proof is None:
        return outcome, None
    normalized = SpawnOutcome(
        returncode=outcome.returncode,
        effective_model=GLM_FALLBACK_MODEL_REF,
        fallback_used=True,
        fallback_layer=FallbackLayer.NATIVE_PROVIDER,
        fallback_reason=proof.fallback_reason,
        raw_trace=getattr(outcome, "raw_trace", None),
    )
    return normalized, proof.to_sidecar_dict()


def _merge_execution_identity(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    outcome: SpawnOutcome,
    attempt: int = 1,
    dispatch_id: str | None = None,
    route_proof: dict | None = None,
) -> None:
    """R2 P0-3b: merge the execution identity INTO the attempt sidecar
    that already holds the pre-spawn provenance — never overwrite/drop
    the provenance fields. Missing sidecar (unexpected) falls back to
    writing identity-only content, which reconcile treats as
    provenance-unknown (fail closed).

    Issue #112 R3: ``route_proof`` (when a proven native provider
    fallback was normalized from session routing evidence) is
    persisted as a BOUNDED proof block — provider/model ids, mapped
    fallback reason, session binding, and a proof hash only; never
    model message content (triage regression 8)."""
    sidecar = _sidecar_path(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )
    payload: dict[str, object] = {}
    if sidecar.is_file():
        try:
            loaded = json.loads(sidecar.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = loaded
        except (json.JSONDecodeError, OSError):
            payload = {}
    layer = outcome.fallback_layer
    if not isinstance(layer, FallbackLayer):
        layer = FallbackLayer(layer or FallbackLayer.NONE.value)
    payload.update(
        {
            "task_id": task_id,
            "recorded_at": utc_now_iso(),
            "returncode": outcome.returncode,
            "effective_model": outcome.effective_model,
            "fallback_used": outcome.fallback_used,
            "fallback_layer": layer.value,
        }
    )
    if outcome.fallback_reason is not None:
        payload["fallback_reason"] = outcome.fallback_reason.value
    if route_proof is not None:
        payload["native_fallback_proof"] = route_proof
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )


def _mark_attempt_recovery(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> None:
    """R2 observability: flag that the terminal artifact for this
    attempt arrived via defensive authoritative-miswrite recovery
    instead of the normal staging path. Machine-readable provenance
    (NOT a new terminal status) so canaries can assert
    ``artifact_recovery_used == 0`` before #90 resumes."""
    sidecar = _sidecar_path(
        runs_dir, run_id, task_id, attempt=attempt, dispatch_id=dispatch_id
    )
    payload: dict[str, object] = {}
    if sidecar.is_file():
        try:
            loaded = json.loads(sidecar.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                payload = loaded
        except (json.JSONDecodeError, OSError):
            payload = {}
    payload["artifact_recovery_used"] = True
    payload["artifact_route"] = "authoritative_recovered"
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )


def attempt_recovery_used(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    attempt: int = 1,
) -> bool:
    """True when the attempt sidecar flags artifact recovery (#99
    machine-readable recovery provenance, consumed by k3-dispatch
    output and canary acceptance). Dispatch-scoped sidecars of any
    occurrence are included (#112 R2 P0-2)."""
    for sidecar in _iter_attempt_sidecars(
        runs_dir, run_id, task_id, attempt
    ):
        try:
            payload = json.loads(sidecar.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(payload, dict) and payload.get(
            "artifact_recovery_used"
        ):
            return True
    return False


def _iter_attempt_sidecars(
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
    attempt: int,
) -> list[Path]:
    """Existing sidecar files for one (task, attempt) — dispatch-scoped
    (#112 R2 P0-2: one file per physical occurrence) plus the legacy
    task+attempt path. Aggregated read used by the canary-facing
    recovery flags, which must observe any occurrence's attempt."""
    attempt = max(1, attempt)
    sidecar_dir = Path(runs_dir) / run_id / SPAWN_SIDECAR_DIRNAME
    found: list[Path] = []
    if sidecar_dir.is_dir():
        found.extend(
            sorted(
                sidecar_dir.glob(f"{task_id}.*.attempt{attempt}.json")
            )
        )
    legacy = _sidecar_path(runs_dir, run_id, task_id, attempt=attempt)
    if legacy.is_file() and legacy not in found:
        found.append(legacy)
    return found


def task_recovery_used(
    *,
    runs_dir: str | Path,
    run_id: str,
    task_id: str,
) -> bool:
    """R2-P1-BLOCKER: task-level ANY-ATTEMPT recovery semantics.

    The canary-facing ``artifact_recovery_used`` field must be true
    when ANY dispatched attempt (K3 attempt-1 or GLM semantic-retry
    attempt-2) used the defensive recovery guard — e.g. an attempt-1
    authoritative miswrite recovery followed by a clean attempt-2
    staging success still counts as recovery-used for rollout
    acceptance."""
    for attempt in (1, 2):
        for sidecar in _iter_attempt_sidecars(
            runs_dir, run_id, task_id, attempt
        ):
            try:
                payload = json.loads(
                    sidecar.read_text(encoding="utf-8")
                )
            except (json.JSONDecodeError, OSError):
                continue
            if isinstance(payload, dict) and payload.get(
                "artifact_recovery_used"
            ):
                return True
    return False


def _spawn_wrapped(
    spawn: Callable[..., SpawnOutcome],
    task_id: str,
    message_path: Path,
    timeout_seconds: int,
    *,
    model_override: str | None = None,
    attempt: int = 1,
    dispatch_id: str | None = None,
) -> SpawnOutcome:
    """Invoke the spawn and persist its identity sidecar immediately.

    TimeoutExpired from injected/in-process spawns is converted to a
    deterministic timeout outcome (R1 P1-6). The sidecar write stays
    inside this wrapper so EVERY dispatch round (K3 request or GLM
    semantic retry) persists its durable identity before the promote
    crash window (R1 P1-4).
    """
    try:
        outcome = spawn(
            task_id=task_id,
            message_path=message_path,
            timeout_seconds=timeout_seconds,
            model_override=model_override,
            attempt=attempt,
            dispatch_id=dispatch_id,
        )
    except subprocess.TimeoutExpired:
        outcome = SpawnOutcome(
            returncode=124,
            effective_model="",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=FallbackReason.TIMEOUT,
            raw_trace=None,
        )
    return outcome


def delegate_t24_candidate(
    *,
    run_id: str,
    workflow_id: str,
    candidate,
    research_dir: str | Path,
    runs_dir: str | Path,
    time_budget_seconds: int = 600,
    now: datetime | None = None,
    spawn: Callable[..., SpawnOutcome] | None = None,
    marker: Callable[[str, str], None] | None = None,
    sessions_root: str | Path | None = None,
    budget_probe: Callable[[], float | None] | None = None,
    research_contract: str = "v1",
    promote_lock: threading.Lock | None = None,
    feature_snapshot_provider: Callable[[], dict | None] | None = None,
    lesson_context_provider: Callable[[], dict | None] | None = None,
    # #420 V1L: shadow-arm identity. When set ("v1l-shadow"), the
    # delegation runs under an ISOLATED task/subject identity
    # (``<key>::<arm>``) and the envelope is stamped with the arm —
    # live v1.1.1 rows/envelopes are byte-identical to pre-#420
    # (arm=None adds nothing). v1 contract + arm is rejected
    # fail-closed: the v1 envelope has no lesson block, an arm would
    # be a silent no-treatment mislabel.
    experiment_arm: str | None = None,
    # Issue #287: metadata-only model ref (envelope model_ref + ledger
    # requested_model). The CLI entry resolves [k3_specialists].model_ref
    # from config and passes it down; None falls back to the legacy
    # K3_MODEL_REF constant. NEVER a spawn ``model`` parameter — the
    # executed model is decided by the OpenClaw agent config.
    model_ref: str | None = None,
) -> DelegationRecord:
    """Full deterministic lifecycle for ONE k3-on T-24 candidate.

    1. persist SPAWNED intent (durable, before dispatch)
    2. scan-note ``started`` marker (issue #54 hard-kill observability)
    3. deterministic specialist spawn (native CLI)
    4. persist actual spawn identity to the sidecar (before promote)
    5. deterministic validation of the staging artifact
    6. atomic promote on validity; discard on invalid. Invalid via the
       K3 request → ONE deadline-gated GLM semantic retry
       (:func:`trader.delegation.decide_fallback`, issue #77 R2
       contract preserved — no K3↔GLM ping-pong); scan-note
       ``completed`` only after a successful promote
    7. persist terminal outcome (crash between 6 and 7 is repaired by
       :func:`reconcile_terminal_accounting`)

    Issue #158 P2: ``promote_lock`` optionally serializes the critical
    validate→atomic-promote section across concurrent in-flight
    delegations (bounded-concurrency dispatch). The lock NEVER covers
    a spawn: parallel delegations only serialize the authoritative
    write itself, preserving the single-writer promote authority while
    the subprocess waits overlap in wall-clock time.
    """
    now = now or datetime.now(UTC)
    if research_contract not in ("v1", "v2"):
        raise ValueError(
            f"unknown research_contract {research_contract!r} (v1|v2)"
        )
    # Issue #287: config-driven metadata model ref (metadata ONLY —
    # never passed to spawn as a model parameter).
    k3_ref = model_ref or K3_MODEL_REF
    # R2 (PR #118 P0-2): the T-24 delegation dispatches the market-
    # blind v2 envelope (schema descriptor + market_blind_contract)
    # when the v2 strategy generation is enabled; the artifact still
    # promotes to the SAME authoritative research path so the scan/
    # receipt/lineage machinery sees an identical layout.
    contract_is_v2 = research_contract == "v2"
    if experiment_arm is not None and not contract_is_v2:
        raise ValueError(
            "experiment_arm requires the v2 research contract "
            "(v1 contract has no experiment-arm identity slot)"
        )
    arm_subject = (
        f"{candidate.candidate_key}::{experiment_arm}"
        if experiment_arm is not None
        else candidate.candidate_key
    )
    task_id = t24_task_id(run_id, arm_subject)
    # #270 Phase A: ledger-side lesson-treatment provenance — stamped
    # on EVERY delegation row, flag ON and OFF alike. Flag-OFF rows
    # (provider absent → status "unavailable", reason "wiring_off")
    # are the durable ground truth of the future lesson-off control
    # group. Refreshed after the provider call below. Injection-side
    # metadata ONLY — never market/price material.
    # P3 (PR #283 review): this FIRST stamp only ever reaches the
    # budget-deferred early return below — the delegation never
    # reached the wiring stage, so the reason is the explicit
    # "budget_deferred" (both flag ON and OFF), keeping "wiring_off"
    # strictly for the normal flag-OFF control path and "not_wired"
    # for provider-present-but-unwired. Segmentation is by STATUS
    # (deferred rows are lesson_off either way); the reason breakdown
    # keeps the three cases distinguishable.
    lesson_provenance = lesson_ledger_provenance(
        None,
        competition=candidate.competition,
        provider_present=lesson_context_provider is not None,
        unwired_reason="budget_deferred",
    )
    # Issue #116 R1 blocker 2: the whole-run deadline constrains EVERY
    # real spawn, not just the candidate outer loop. Re-check right
    # here — the loop's pre-candidate check is stale once a previous
    # candidate's spawn consumed time — and CLAMP the actual spawn
    # timeout so the allowed execution window (timeout + subprocess
    # grace) can never exceed the cron remaining budget. When a probe
    # is configured (production CLI always configures one),
    # insufficient or unavailable budget REFUSES to spawn: no ledger
    # row, no marker, candidate stays pending for the next occurrence.
    # ``budget_probe=None`` (component-level unit default) keeps the
    # pre-#116 behavior — the anchor-missing fail-closed gate lives in
    # the CLI dispatch loop.
    if budget_probe is not None:
        remaining_1 = budget_probe()  # sample ONCE per boundary (R2)
        spawn_timeout_1 = clamp_spawn_timeout(
            requested_timeout_seconds=time_budget_seconds,
            remaining=remaining_1,
        )
        if spawn_timeout_1 is None:
            error_class = (
                "budget_unavailable_fail_closed"
                if remaining_1 is None
                else "spawn_budget_insufficient"
            )
            return DelegationRecord(
                task_id=task_id,
                phase=T24_DELEGATION_PHASE,
                subject_id=arm_subject,
                run_id=run_id,
                workflow_id=workflow_id,
                requested_model=k3_ref,
                effective_model=k3_ref,
                status=DelegationStatus.DEFERRED_BUDGET,
                error_class=error_class,
                started_at=utc_now_iso(),
                research_regime=(
                    "B" if feature_snapshot_provider is not None else "A"
                ),
                experiment_arm=experiment_arm,
                **lesson_provenance,
            )
    else:
        spawn_timeout_1 = time_budget_seconds
    # Issue #112 P0-A: one dispatch-id per physical occurrence,
    # persisted BEFORE any spawn — the OpenClaw session identity is
    # derived from (task_id, dispatch-id, attempt), so no later
    # occurrence and no retry round can ever reuse a prior stateful
    # session. The ledger task_id stays stable for durable history.
    dispatch_id = new_dispatch_id()
    ledger = default_ledger_path(runs_dir, run_id)
    staging = research_staging_path(research_dir, candidate.candidate_key).resolve()
    # R2 P0-1: ONLY the path handed to the model is resolved absolute.
    # The durable authoritative-path representation stays exactly as
    # callers/receipts record it (relative ``runs/<RUN_ID>/research`` in
    # production) — resolving here would break
    # candidate_has_valid_delegation_receipt()'s string comparison and
    # quarantine valid receipts on the next gate pass.
    final_path = Path(research_dir) / f"{candidate.candidate_key}.json"
    # #99 P0-3: provenance snapshot for defensive authoritative-miswrite
    # recovery — taken BEFORE any dispatch, so only a file that appears
    # during THIS dispatch window can ever be recovered. R2 P0-3b: the
    # snapshot is persisted attempt-scoped in the durable sidecar (not
    # merely process-local) so crash/restart reconciliation can consume
    # the same provenance gate.
    authoritative_preexisting = final_path.is_file()

    # #126 Phase D: build + persist the FootballFeatureSnapshotV1 for
    # this candidate BEFORE the envelope render (flag ON only). The
    # provider returns the wiring dict; a provider-side failure is
    # already fail-closed ("build_failed:<reason>") — an unexpected
    # provider exception is likewise converted so a snapshot problem
    # can NEVER block the research delegation itself.
    feature_snapshot_wiring: dict | None = None
    if feature_snapshot_provider is not None:
        try:
            feature_snapshot_wiring = feature_snapshot_provider()
        except Exception:  # noqa: BLE001 — fail-closed, never block
            feature_snapshot_wiring = {
                "status": "build_failed:provider_error",
                "regime": "B",
                "input_ref": None,
                "feature_snapshot": None,
            }
    research_regime = (
        feature_snapshot_wiring["regime"]
        if feature_snapshot_wiring is not None
        else "A"
    )
    feature_snapshot_status = (
        feature_snapshot_wiring["status"]
        if feature_snapshot_wiring is not None
        else None
    )

    # #253: V2 experience-loop wiring — market-blind lesson context
    # from the #215 registry into the v2 research delegation prompt.
    # Fail-open: a provider-side failure degrades the delegation (no
    # lesson block, status "unavailable") and NEVER blocks it.
    lesson_context_wiring: dict | None = None
    if lesson_context_provider is not None:
        try:
            lesson_context_wiring = lesson_context_provider()
        except Exception:  # noqa: BLE001 — fail-open, never block
            lesson_context_wiring = {
                "status": STATUS_UNAVAILABLE,
                "reason": "provider_error",
            }
    lesson_provenance = lesson_ledger_provenance(
        lesson_context_wiring,
        competition=candidate.competition,
        provider_present=lesson_context_provider is not None,
    )

    if contract_is_v2:
        # Issue #580 ②: pointer-based snapshot delivery. An experiment
        # arm (v1s-shadow / v1l-shadow) delegating with a saturated
        # snapshot gets its payload persisted to a file next to the
        # staging artifact and the envelope carries path + sha256 +
        # size_bytes instead of the inline block — the inline 17k+
        # character block pushed the v1s envelope past the
        # sessions_spawn task length cap (issue #576: deepseek received
        # only a truncated candidate block). Live v1.1.1 (arm=None)
        # keeps the historical inline shape byte-for-byte.
        _snapshot_pointer: dict | None = None
        if (
            experiment_arm is not None
            and feature_snapshot_wiring is not None
            and feature_snapshot_wiring.get("feature_snapshot") is not None
        ):
            from trader.snapshot_pointer import write_snapshot_file

            _payload = feature_snapshot_wiring["feature_snapshot"]
            _snapshot_file = (
                Path(research_staging_path(research_dir, arm_subject))
                .with_name(
                    f"{arm_subject}.feature-snapshot.json"
                )
                .resolve()
            )
            _snapshot_pointer = write_snapshot_file(
                _payload, _snapshot_file
            )
        _, message_path = build_t24_envelope_v2(
            run_id=run_id,
            workflow_id=workflow_id,
            candidate=candidate,
            research_dir=research_dir,
            time_budget_seconds=spawn_timeout_1,
            now=now,
            dispatch_id=dispatch_id,
            feature_snapshot=feature_snapshot_wiring,
            lesson_context=lesson_context_wiring,
            experiment_arm=experiment_arm,
            snapshot_pointer=_snapshot_pointer,
        )
    else:
        _, message_path = build_t24_envelope(
            run_id=run_id,
            workflow_id=workflow_id,
            candidate=candidate,
            research_dir=research_dir,
            # R1 blocker 2: the envelope is truthful about the ACTUAL
            # budget-clamped execution window, not the nominal request.
            time_budget_seconds=spawn_timeout_1,
            now=now,
            model_ref=k3_ref,
            dispatch_id=dispatch_id,
            feature_snapshot=feature_snapshot_wiring,
            # #551 PR-3: the v1 (v1.1.1 live) T-24 research prompt
            # lesson block — the SAME wiring the v2 branch consumes
            # (market-blind projection; flag OFF → None → byte-
            # identical envelope).
            lesson_context=lesson_context_wiring,
        )

    # 1. durable intent BEFORE dispatch (#96: no silent spawn skip).
    append_delegation_record(
        DelegationRecord(
            task_id=task_id,
            phase=T24_DELEGATION_PHASE,
            subject_id=arm_subject,
            run_id=run_id,
            workflow_id=workflow_id,
            requested_model=k3_ref,
            effective_model=k3_ref,
            status=DelegationStatus.SPAWNED,
            dispatch_id=dispatch_id,
            attempt=1,
            started_at=utc_now_iso(),
            research_regime=research_regime,
            feature_snapshot_status=feature_snapshot_status,
            experiment_arm=experiment_arm,
            **lesson_provenance,
        ),
        ledger,
    )

    # 2. hard-kill observability marker (#54, preserved R1 P1-6).
    if marker is not None:
        marker(candidate.candidate_key, "started")

    # R2 P0-3b: durable attempt-1 pre-spawn provenance BEFORE dispatch
    # (crash/restart reconcile consumes the same gate).
    try:
        _stat = final_path.stat()
        pre_stat = {"size": _stat.st_size, "mtime_ns": _stat.st_mtime_ns}
    except OSError:
        pre_stat = None
    _persist_pre_spawn_provenance(
        runs_dir=runs_dir,
        run_id=run_id,
        task_id=task_id,
        authoritative_absent=not authoritative_preexisting,
        authoritative_stat=pre_stat,
        attempt=1,
        dispatch_id=dispatch_id,
        requested_model=k3_ref,
        message_path=message_path,
        session_key=t24_session_key(task_id, dispatch_id, 1),
    )

    # PR-C (#236): durable exact-bytes capture BEFORE spawn (fail-open;
    # the replay bundle consumes these in pipeline_v2 at join time).
    try:
        from trader.replay.pipeline_hooks import persist_dispatch_capture

        persist_dispatch_capture(
            runs_dir=runs_dir,
            run_id=run_id,
            task_id=task_id,
            envelope_path=message_path,
            message_path=message_path,
            requested_model=k3_ref,
            effective_model=k3_ref,
            fallback_used=False,
            attempt=1,
            dispatch_id=dispatch_id,
        )
    except Exception:  # noqa: BLE001 — capture must never block dispatch
        import logging

        logging.getLogger(__name__).exception(
            "dispatch capture sidecar failed (fail-open)"
        )

    # 3. deterministic dispatch (call-time resolution keeps the
    # production entry point monkeypatch-able for CLI e2e tests).
    if spawn is None:
        spawn = spawn_specialist
    deadline_ts = candidate.kickoff_utc.timestamp() - 60
    outcome = _spawn_wrapped(
        spawn, task_id, message_path, spawn_timeout_1,
        attempt=1, dispatch_id=dispatch_id,
    )
    # #236 PR-C2 (raw producer response): fail-open write-once
    # capture of the exact spawn stdout bytes, SAME dispatch_id +
    # attempt sidecar scope as the envelope/prompt triple.
    try:
        from trader.replay.pipeline_hooks import persist_raw_producer_response

        persist_raw_producer_response(
            runs_dir=runs_dir,
            run_id=run_id,
            task_id=task_id,
            dispatch_id=dispatch_id,
            attempt=1,
            raw=getattr(outcome, "raw_response", None),
        )
    except Exception:  # noqa: BLE001 — capture must never block dispatch
        import logging

        logging.getLogger(__name__).exception(
            "raw producer response capture failed (fail-open)"
        )
    # #236 PR-C3 (producer-session retrieval bytes): fail-open
    # write-once freeze of the retrieval tool results from the
    # dispatch-scoped specialist session — same sidecar scope, the
    # exact bytes the producer context consumed.
    try:
        from trader.replay.pipeline_hooks import persist_retrieval_capture

        persist_retrieval_capture(
            runs_dir=runs_dir,
            run_id=run_id,
            task_id=task_id,
            dispatch_id=dispatch_id,
            attempt=1,
            session_key=t24_session_key(task_id, dispatch_id, 1),
            sessions_root=sessions_root,
        )
    except Exception:  # noqa: BLE001 — capture never blocks dispatch
        import logging

        logging.getLogger(__name__).exception(
            "retrieval capture failed (fail-open)"
        )
    # Issue #112 R3: a proven mid-session K3→GLM native provider
    # fallback (quota/rate-limit/auth/provider/timeout inside the
    # SAME dispatch-scoped session) is normalized to the truthful
    # native-fallback identity BEFORE the sidecar merge and BEFORE
    # the P0-B route guard — so the durable sidecar identity (which
    # crash/restart reconciliation consumes) is the SAME normalized
    # identity, and the promoted artifact flows through the ordinary
    # validation/promote path without consuming the Layer-B semantic
    # retry budget. Unprovable chains keep the raw outcome and the
    # existing fail-closed route-mismatch behavior.
    outcome, route_proof = _normalize_native_fallback_outcome(
        outcome,
        task_id=task_id,
        dispatch_id=dispatch_id,
        attempt=1,
        sessions_root=sessions_root,
    )
    # PR-C (#236 review P1-1): a proven native fallback rewrote the
    # truthful identity in the ledger — mirror it into the dispatch
    # capture sidecar (write-once ``identity-fallback.json``) so the
    # replay bundle never misattributes the producer. Fail-open:
    # capture bookkeeping must never block the dispatch lifecycle.
    if outcome.fallback_used or outcome.effective_model != k3_ref:
        try:
            from trader.replay.pipeline_hooks import (
                record_dispatch_capture_fallback,
            )

            record_dispatch_capture_fallback(
                runs_dir=runs_dir,
                run_id=run_id,
                task_id=task_id,
                effective_model=outcome.effective_model,
                fallback_used=outcome.fallback_used,
                fallback_reason=(
                    getattr(outcome.fallback_reason, "value", None)
                    if outcome.fallback_reason is not None
                    else None
                ),
                attempt=1,
                dispatch_id=dispatch_id,
            )
        except Exception:  # noqa: BLE001 — capture must never block dispatch
            import logging

            logging.getLogger(__name__).exception(
                "dispatch capture fallback update failed (fail-open)"
            )
    # 4. durable spawn identity BEFORE the promote crash window
    #    (R1 P1-4, kept for every dispatch round). R2 P0-3b: merged
    #    INTO the attempt sidecar so pre-spawn provenance survives.
    _merge_execution_identity(
        runs_dir=runs_dir,
        run_id=run_id,
        task_id=task_id,
        outcome=outcome,
        attempt=1,
        dispatch_id=dispatch_id,
        route_proof=route_proof,
    )
    # R2 P1-3: the #77 amendment §4 fallback state machine runs the
    # SAME deterministic lifecycle for the one GLM semantic retry —
    # bounded by deadline/budget and never K3↔GLM ping-pong (the retry
    # spawn targets GLM directly; an invalid retry artifact fails
    # closed pending, exactly as decide_fallback() prescribes).
    semantic_retry_used = False
    fallback_layer = None
    fallback_reason = None
    terminal_status: DelegationStatus | None = None
    validation_result: str | None = None
    output_artifact: str | None = None
    quarantine_artifact: str | None = None
    quarantine_artifacts: list[str] = []
    error_class: str | None = None
    effective = outcome.effective_model
    fallback_used = outcome.fallback_used

    while True:
        # R4 P1: distinguish WHOLE-SPAWN timeout (rc==124, or TIMEOUT
        # without a proven native fallback) from a PROVEN provider-leg
        # timeout — a normalized fallback_used=true + native_provider +
        # timeout + rc=0 + effective=GLM outcome is a SUCCESSFUL GLM
        # result that must flow through ordinary validation/promote,
        # never be reclassified as whole-spawn TIMED_OUT.
        _proven_native_timeout = (
            outcome.returncode == 0
            and outcome.fallback_used
            and outcome.fallback_layer is FallbackLayer.NATIVE_PROVIDER
            and outcome.fallback_reason is FallbackReason.TIMEOUT
            and outcome.effective_model == GLM_FALLBACK_MODEL_REF
        )
        if (
            outcome.returncode == 124
            or (
                outcome.fallback_reason is FallbackReason.TIMEOUT
                and not _proven_native_timeout
            )
        ):
            terminal_status = DelegationStatus.TIMED_OUT
            error_class = "spawn_timeout"
            break
        if outcome.returncode != 0:
            terminal_status = DelegationStatus.FAILED_PROVIDER
            error_class = "spawn_nonzero"
            break
        if not _trustworthy_identity(outcome, request_model_ref=k3_ref):
            # R2 P0-2: rc=0 with a missing/unparseable executionTrace
            # (or an unrecognized winner identity) is NOT a success
            # path — fail closed before validation/promote so an
            # identity-unknown artifact can never be promoted or
            # counted as a K3 sample.
            terminal_status = DelegationStatus.FAILED_PROVIDER
            error_class = "spawn_identity_untrusted"
            if staging.is_file():
                discard_staged_research(staging)
            # #99 P1-1: also quarantine a direct authoritative miswrite
            # so an identity-untrusted artifact can never be laundered
            # by a later reconciliation pass.
            if final_path.is_file() and not authoritative_preexisting:
                quarantine_unauthorized_artifact(
                    research_dir, candidate.candidate_key
                )
            break
        if (
            not semantic_retry_used
            and k3_ref != GLM_FALLBACK_MODEL_REF
            and outcome.effective_model == GLM_FALLBACK_MODEL_REF
            and not outcome.fallback_used
        ):
            # Issue #112 P0-B: attempt-1 requested K3 but executed GLM
            # with NO fallback proof. Issue #112 R3 narrows this guard:
            # a PROVEN mid-session K3→GLM native fallback (session
            # routing evidence chain, normalized above) already set
            # fallback_used=true and never reaches this branch. Only
            # genuinely unprovable GLM-without-K3-proof routes fail
            # closed here.
            if staging.is_file():
                _q = quarantine_invalid_research(
                    staging,
                    task_id=task_id,
                    attempt=1,
                    effective_model=outcome.effective_model,
                    error_class="spawn_model_route_mismatch",
                )
                if _q is not None:
                    quarantine_artifact = _q
                    quarantine_artifacts.append(str(_q))
            if final_path.is_file() and not authoritative_preexisting:
                quarantine_unauthorized_artifact(
                    research_dir, candidate.candidate_key
                )
            terminal_status = DelegationStatus.FAILED_PROVIDER
            error_class = "spawn_model_route_mismatch"
            # effective/fallback_used stay TRUTHFUL: GLM executed,
            # fallback NOT proven (fallback_layer=none is the honest
            # record here — it must never be rewritten to
            # native_provider).
            break
        # #99 P0-3: defensive recovery for an authoritative miswrite —
        # ONLY when the authoritative file did NOT exist before this
        # dispatch (provenance gate). A pre-existing authoritative file
        # plus a missing staging artifact stays a routing violation.
        # #99 P0-3 / R2 P0-2: coexistence is a fail-closed conflict
        # REGARDLESS of whether the authoritative file pre-existed the
        # dispatch — the promoter must never overwrite an unauthorized
        # authoritative write (pre-existing or not).
        if staging.is_file() and final_path.is_file():
            if authoritative_preexisting:
                # pre-existing unauthorized authoritative + correct
                # specialist staging: never promote over it; discard the
                # staging artifact, keep the authoritative file auditable.
                discard_staged_research(staging)
                terminal_status = DelegationStatus.COMPLETED_INVALID
                error_class = "staging_auth_preexisting_conflict"
                break
            # both appeared inside this dispatch window — provenance is
            # ambiguous, fail closed with no guessing. The stray
            # authoritative write is left for the routing-violation
            # quarantine machinery (no receipt can ever reference it).
            discard_staged_research(staging)
            terminal_status = DelegationStatus.COMPLETED_INVALID
            error_class = "staging_authoritative_ambiguous"
            break
        if not staging.is_file() and final_path.is_file():
            if authoritative_preexisting:
                terminal_status = DelegationStatus.COMPLETED_INVALID
                error_class = "staging_missing_preexisting"
                break
            # new file inside this dispatch window → recover to staging
            staging.parent.mkdir(parents=True, exist_ok=True)
            os.replace(final_path, staging)
            _mark_attempt_recovery(
                runs_dir=runs_dir,
                run_id=run_id,
                task_id=task_id,
                attempt=2 if semantic_retry_used else 1,
                dispatch_id=dispatch_id,
            )
        if not staging.is_file():
            terminal_status = DelegationStatus.COMPLETED_INVALID
            error_class = "staging_artifact_missing"
            break
        # 5+6. deterministic validate → atomic promote (or quarantine).
        # Issue #108 (triage §5): error_class must not change factual
        # semantics — semantic-invalid / I/O / internal are different
        # buckets and only the FIRST consumes the GLM semantic retry.
        try:
            _promote_guard = (
                promote_lock if promote_lock is not None else nullcontext()
            )
            with _promote_guard:
                if contract_is_v2:
                    promote_valid_research_v2(staging, final_path, candidate.market_id)
                else:
                    promote_valid_research(staging, final_path, candidate.market_id)
        except (ResearchError, ResearchV2Error) as exc:
            if isinstance(exc.__cause__, OSError):
                # R1 P0-5: read-side I/O failure (load_research wraps
                # OSError into ResearchError WITH cause preserved) —
                # this is NOT model semantic invalidity: no quarantine
                # fiction, no semantic retry, artifact stays in place,
                # fail closed pending.
                terminal_status = DelegationStatus.COMPLETED_INVALID
                error_class = "artifact_read_io_error"
                break
            # deterministic research validation failure: producer wrote
            # output that violates the contract — quarantine the exact
            # bytes with provenance (never unlink), then the single
            # #77 GLM semantic retry decision applies.
            _descriptor = (
                research_v2_schema_descriptor()
                if contract_is_v2
                else research_schema_descriptor()
            )
            _q = quarantine_invalid_research(
                staging,
                task_id=task_id,
                attempt=2 if semantic_retry_used else 1,
                effective_model=effective or "",
                error_class="schema_invalid",
                validation_errors=(str(exc)[:2000],),
                schema_version=_descriptor["schema_version"],
                schema_hash=_descriptor["schema_hash"],
            )
            quarantine_artifact = _q
            if _q is not None:
                quarantine_artifacts.append(str(_q))
            # R2 P1-3: preserve the #77 decide_fallback contract —
            # invalid artifact → exactly ONE deadline-gated GLM
            # semantic retry, else fail-closed pending.
            if semantic_retry_used:
                terminal_status = DelegationStatus.COMPLETED_INVALID
                validation_result = "invalid"
                error_class = "schema_invalid_after_retry"
                break
            decision = decide_fallback(
                DelegationOutcome.INVALID_ARTIFACT,
                deadline_sufficient=(
                    datetime.now(UTC).timestamp() + time_budget_seconds
                )
                < deadline_ts,
                semantic_retry_available=True,
            )
            if decision.action is not FallbackAction.SEMANTIC_RETRY:
                terminal_status = DelegationStatus.COMPLETED_INVALID
                validation_result = "invalid"
                error_class = "schema_invalid"
                break
            # R3 P1-3: at-most-one semantic retry enforced from DURABLE
            # ledger history, not just process-local state — a prior
            # occurrence's retry row (any status) closes the door.
            history = (
                parse_ledger(ledger) if ledger.is_file() else []
            )
            already_retried = any(
                r.task_id == task_id
                and r.fallback_layer is FallbackLayer.SEMANTIC_RETRY
                for r in history
            )
            if already_retried:
                terminal_status = DelegationStatus.COMPLETED_INVALID
                validation_result = "invalid"
                error_class = "schema_invalid_retry_already_used"
                break
            # Issue #116 R1 blocker 2: re-check the whole-run budget
            # right BEFORE the retry spawn — attempt-1's execution time
            # has already been charged against it. Insufficient (or
            # unavailable) remaining budget means NO retry this
            # occurrence: fail closed pending (terminal row below), the
            # next occurrence re-attempts from the durable checkpoint.
            if budget_probe is not None:
                remaining_2 = budget_probe()  # sample ONCE (R2)
                spawn_timeout_2 = clamp_spawn_timeout(
                    requested_timeout_seconds=time_budget_seconds,
                    remaining=remaining_2,
                )
                if spawn_timeout_2 is None:
                    terminal_status = DelegationStatus.COMPLETED_INVALID
                    validation_result = "invalid"
                    error_class = "schema_invalid_retry_budget_exhausted"
                    break
            else:
                spawn_timeout_2 = time_budget_seconds
            # R3 P1-3: the retry is durable IN-FLIGHT work — a SPAWNED
            # retry row keeps the task dangling (reconcilable by the
            # receipt gate) until its terminal accounting lands. It is
            # NOT a terminal row.
            append_delegation_record(
                DelegationRecord(
                    task_id=task_id,
                    phase=T24_DELEGATION_PHASE,
                    subject_id=arm_subject,
                    run_id=run_id,
                    workflow_id=workflow_id,
                    requested_model=k3_ref,
                    effective_model=GLM_FALLBACK_MODEL_REF,
                    status=DelegationStatus.SPAWNED,
                    fallback_used=True,
                    fallback_layer=FallbackLayer.SEMANTIC_RETRY,
                    fallback_reason=FallbackReason.INVALID_ARTIFACT,
                    validation_result="invalid",
                    error_class="schema_invalid_semantic_retry",
                    started_at=utc_now_iso(),
                    dispatch_id=dispatch_id,
                    attempt=2,
                    experiment_arm=experiment_arm,
                    # Review P2-1: this durable in-flight row must carry
                    # the same regime/snapshot provenance as the
                    # attempt-1 intent record — otherwise an append-only
                    # audit read sees None (= regime A) during the retry
                    # window for a regime-B delegation.
                    research_regime=research_regime,
                    feature_snapshot_status=feature_snapshot_status,
                    **lesson_provenance,
                ),
                ledger,
            )
            semantic_retry_used = True
            fallback_layer = FallbackLayer.SEMANTIC_RETRY
            fallback_reason = FallbackReason.INVALID_ARTIFACT
            _, message_path = build_t24_envelope(
                run_id=run_id,
                workflow_id=workflow_id,
                candidate=candidate,
                research_dir=research_dir,
                time_budget_seconds=spawn_timeout_2,
                now=now,
                model_ref=GLM_FALLBACK_MODEL_REF,
                attempt=2,
                dispatch_id=dispatch_id,
                feature_snapshot=feature_snapshot_wiring,
            ) if not contract_is_v2 else build_t24_envelope_v2(
                run_id=run_id,
                workflow_id=workflow_id,
                candidate=candidate,
                research_dir=research_dir,
                time_budget_seconds=spawn_timeout_2,
                now=now,
                attempt=2,
                dispatch_id=dispatch_id,
                feature_snapshot=feature_snapshot_wiring,
                lesson_context=lesson_context_wiring,
                experiment_arm=experiment_arm,
                snapshot_pointer=_snapshot_pointer,
            )
            # PR-C (#236, #249 R1 P0-1): the attempt-2 semantic-retry
            # round persists its OWN dispatch-scoped sidecar — a
            # bundle bound to this winning attempt gets the attempt-2
            # envelope/identity (GLM), never attempt-1's stale bytes.
            try:
                from trader.replay.pipeline_hooks import (
                    persist_dispatch_capture,
                )

                persist_dispatch_capture(
                    runs_dir=runs_dir,
                    run_id=run_id,
                    task_id=task_id,
                    envelope_path=message_path,
                    message_path=message_path,
                    requested_model=k3_ref,
                    effective_model=GLM_FALLBACK_MODEL_REF,
                    fallback_used=True,
                    attempt=2,
                    dispatch_id=dispatch_id,
                    fallback_reason=FallbackReason.INVALID_ARTIFACT.value,
                )
            except Exception:  # noqa: BLE001 — capture never blocks retry
                import logging

                logging.getLogger(__name__).exception(
                    "attempt-2 dispatch capture sidecar failed (fail-open)"
                )
            # R2 P0-3b: attempt-2 pre-spawn provenance — snapshot taken
            # at the retry dispatch boundary.
            try:
                _stat2 = final_path.stat()
                pre_stat2 = {
                    "size": _stat2.st_size, "mtime_ns": _stat2.st_mtime_ns
                }
            except OSError:
                pre_stat2 = None
            _persist_pre_spawn_provenance(
                runs_dir=runs_dir,
                run_id=run_id,
                task_id=task_id,
                authoritative_absent=not final_path.is_file(),
                authoritative_stat=pre_stat2,
                attempt=2,
                dispatch_id=dispatch_id,
                requested_model=GLM_FALLBACK_MODEL_REF,
                message_path=message_path,
                session_key=t24_session_key(task_id, dispatch_id, 2),
            )
            # R3 P0-2: the retry round is GLM-ENFORCED at the runner
            # boundary (--model is an execution control, not message
            # content) — the specialist profile's K3 primary cannot
            # win the retry round.
            outcome = _spawn_wrapped(
                spawn,
                task_id,
                message_path,
                spawn_timeout_2,
                model_override=GLM_FALLBACK_MODEL_REF,
                attempt=2,
                dispatch_id=dispatch_id,
            )
            # #236 PR-C2 (raw producer response, attempt-2 round):
            try:
                from trader.replay.pipeline_hooks import (
                    persist_raw_producer_response,
                )

                persist_raw_producer_response(
                    runs_dir=runs_dir,
                    run_id=run_id,
                    task_id=task_id,
                    dispatch_id=dispatch_id,
                    attempt=2,
                    raw=getattr(outcome, "raw_response", None),
                )
            except Exception:  # noqa: BLE001 — capture never blocks retry
                import logging

                logging.getLogger(__name__).exception(
                    "attempt-2 raw producer response capture failed "
                    "(fail-open)"
                )
            # #236 PR-C3 (producer-session retrieval bytes, attempt-2
            # semantic-retry round): same fail-open capture under the
            # attempt-2 sidecar scope.
            try:
                from trader.replay.pipeline_hooks import (
                    persist_retrieval_capture,
                )

                persist_retrieval_capture(
                    runs_dir=runs_dir,
                    run_id=run_id,
                    task_id=task_id,
                    dispatch_id=dispatch_id,
                    attempt=2,
                    session_key=t24_session_key(task_id, dispatch_id, 2),
                    sessions_root=sessions_root,
                )
            except Exception:  # noqa: BLE001 — capture never blocks retry
                import logging

                logging.getLogger(__name__).exception(
                    "attempt-2 retrieval capture failed (fail-open)"
                )
            _merge_execution_identity(
                runs_dir=runs_dir,
                run_id=run_id,
                task_id=task_id,
                outcome=outcome,
                attempt=2,
                dispatch_id=dispatch_id,
            )
            effective = outcome.effective_model or GLM_FALLBACK_MODEL_REF
            fallback_used = True
            # R3 P0-2: the retry round was dispatched with an enforced
            # GLM model override. If its actual execution trace reports
            # any non-GLM identity, that is a routing violation — fail
            # closed IMMEDIATELY (any terminal bucket), never promote
            # and never count the sample.
            if (
                outcome.effective_model
                and outcome.effective_model != GLM_FALLBACK_MODEL_REF
            ):
                # R3-review P0-2: a wrong-model retry artifact is
                # high-value negative evidence — quarantine it
                # (attempt=2, truthful effective model), NEVER unlink.
                if staging.is_file():
                    _q = quarantine_invalid_research(
                        staging,
                        task_id=task_id,
                        attempt=2,
                        effective_model=outcome.effective_model,
                        error_class="semantic_retry_model_violation",
                    )
                    if _q is not None:
                        quarantine_artifact = _q
                        quarantine_artifacts.append(str(_q))
                terminal_status = DelegationStatus.FAILED_PROVIDER
                error_class = "semantic_retry_model_violation"
                # effective stays TRUTHFUL (the actual non-GLM model)
                break
            continue
        except OSError:
            # Issue #108 (triage §5): I/O failure (read/rename/permission/
            # disk) is NOT a semantic model failure — the staged
            # artifact stays in place for reconciliation, the GLM
            # semantic retry is NOT consumed, fail closed pending.
            terminal_status = DelegationStatus.COMPLETED_INVALID
            error_class = "artifact_promotion_io_error"
            break
        except Exception:
            # unexpected internal exception: fail closed, keep the
            # evidence exactly where it is, never masquerade as a
            # schema failure, never consume the semantic retry.
            terminal_status = DelegationStatus.COMPLETED_INVALID
            error_class = "dispatcher_internal_error"
            break
        else:
            terminal_status = DelegationStatus.COMPLETED_VALID
            validation_result = "valid"
            output_artifact = str(final_path)
            if semantic_retry_used:
                # success came from the GLM retry: record the actual
                # retry identity on the terminal row
                fallback_used = True
                fallback_layer = FallbackLayer.SEMANTIC_RETRY
                fallback_reason = FallbackReason.INVALID_ARTIFACT
                effective = outcome.effective_model or GLM_FALLBACK_MODEL_REF
            break

    # 7. durable terminal outcome (BEFORE the completed marker so the
    #    scan-note receipt guard sees its own receipt).
    if semantic_retry_used:
        # R3 P0-2: terminal identity must be TRUTHFUL — derived from
        # the retry round's actual execution trace, never fabricated
        # from the requested envelope. If the enforced-GLM retry round
        # nonetheless reports a non-GLM effective model (routing
        # violation), fail closed: quarantine the artifact and record
        # the violation; it must never be counted as a GLM semantic
        # retry sample nor promoted as valid research.
        retry_effective = effective or GLM_FALLBACK_MODEL_REF
        if (
            terminal_status is DelegationStatus.COMPLETED_VALID
            and retry_effective != GLM_FALLBACK_MODEL_REF
        ):
            if final_path.is_file():
                quarantine_unauthorized_artifact(
                    research_dir, candidate.candidate_key
                )
            terminal_status = DelegationStatus.FAILED_PROVIDER
            validation_result = None
            output_artifact = None
            error_class = "semantic_retry_model_violation"
            # R3-review P0-2: defense-in-depth terminal guard — same
            # quarantine-not-unlink rule for any staged bytes on this
            # routing-violation path.
            if staging.is_file():
                _q = quarantine_invalid_research(
                    staging,
                    task_id=task_id,
                    attempt=2,
                    effective_model=retry_effective,
                    error_class="semantic_retry_model_violation",
                )
                if _q is not None:
                    quarantine_artifact = _q
                    quarantine_artifacts.append(str(_q))
    record = DelegationRecord(
        task_id=task_id,
        phase=T24_DELEGATION_PHASE,
        subject_id=arm_subject,
        run_id=run_id,
        workflow_id=workflow_id,
        dispatch_id=dispatch_id,
        attempt=2 if semantic_retry_used else 1,
        requested_model=k3_ref,
        effective_model=effective or k3_ref,
        status=terminal_status,
        fallback_used=fallback_used,
        fallback_layer=(
            outcome.fallback_layer if fallback_layer is None else fallback_layer
        ),
        fallback_reason=(
            outcome.fallback_reason if fallback_reason is None else fallback_reason
        ),
        output_artifact=output_artifact,
        quarantine_artifact=(
            str(quarantine_artifact) if quarantine_artifact else None
        ),
        quarantine_artifacts=list(quarantine_artifacts),
        validation_result=validation_result,
        error_class=error_class,
        finished_at=utc_now_iso(),
        research_regime=research_regime,
        feature_snapshot_status=feature_snapshot_status,
        experiment_arm=experiment_arm,
        **lesson_provenance,
    )
    append_delegation_record(record, ledger)
    # 6b. completed marker ONLY after a successful promote AND its
    # terminal receipt row is durable.
    if (
        marker is not None
        and terminal_status is DelegationStatus.COMPLETED_VALID
    ):
        marker(candidate.candidate_key, "completed")
    return record


def candidate_has_valid_delegation_receipt(
    *,
    run_id: str,
    candidate_key: str,
    runs_dir: str | Path,
    research_dir: str | Path,
    workflow_id: str | None = None,
) -> bool:
    """True when the ledger holds a fully-valid t24 receipt (R1 P1-5).

    The complete #96 acceptance invariant requires more than a
    ``COMPLETED_VALID`` status row: ``requested_model`` matching the
    K3-family primary ref (legacy ``kimi/k3`` receipts, or the
    config-driven ``kimi/kimi-for-coding`` primary since Issue #287 /
    2026-09-20), a
    matching workflow identity (when provided), and an
    ``output_artifact`` that resolves to the authoritative research
    artifact for this candidate.
    """
    ledger = default_ledger_path(runs_dir, run_id)
    if not ledger.is_file():
        return False
    task_id = t24_task_id(run_id, candidate_key)
    authoritative = str(Path(research_dir) / f"{candidate_key}.json")
    for record in parse_ledger(ledger):
        if (
            record.task_id == task_id
            and record.phase == T24_DELEGATION_PHASE
            and record.subject_id == candidate_key
            and record.status is DelegationStatus.COMPLETED_VALID
            and record.requested_model
            in (K3_MODEL_REF, KIMI_FOR_CODING_MODEL_REF)
            and record.output_artifact == authoritative
            and (workflow_id is None or record.workflow_id == workflow_id)
        ):
            return True
    return False


def quarantine_unauthorized_artifact(
    research_dir: str | Path, candidate_key: str
) -> Path | None:
    """Move a receipt-less authoritative artifact aside (R1 P0-2).

    Under k3-on, an authoritative research file with no valid
    delegation receipt is parent direct research — a routing invariant
    violation, not a completed candidate. It is moved (never deleted)
    to ``research/.routing-violations/`` so the candidate returns to
    pending and the specialist path can redo it properly.
    """
    authoritative = Path(research_dir) / f"{candidate_key}.json"
    if not authoritative.is_file():
        return None
    quarantine_dir = Path(research_dir) / ROUTING_VIOLATION_DIRNAME
    quarantine_dir.mkdir(parents=True, exist_ok=True)
    destination = (
        quarantine_dir / f"{candidate_key}-{utc_now_iso().replace(':', '')}.json"
    )
    authoritative.replace(destination)
    return destination


def dangling_spawned_tasks(
    *, run_id: str, runs_dir: str | Path
) -> dict[str, DelegationRecord]:
    """Latest SPAWNED row per candidate with no terminal row (R1 P0-3).

    Includes candidates whose artifact was already promoted (they left
    ``batch_keys`` but their terminal accounting may still be missing).
    """
    ledger = default_ledger_path(runs_dir, run_id)
    if not ledger.is_file():
        return {}
    latest: dict[str, DelegationRecord] = {}
    for record in parse_ledger(ledger):
        if record.phase != T24_DELEGATION_PHASE:
            continue
        if record.status is DelegationStatus.SPAWNED:
            latest[record.subject_id] = record
        else:
            latest.pop(record.subject_id, None)
    return latest


def _reconcile_validate_promote(
    *,
    staging: Path,
    final_path: Path,
    market_id: str,
    task_id: str,
    effective_model: str,
    attempt: int = 1,
    quarantine_artifacts: list[str],
    research_contract: str = "v1",
) -> tuple[bool, str, str | None]:
    """R1 P0-2: typed validate->promote used by BOTH reconcile sites.

    Mirrors the live dispatch loop's classification so crash recovery
    can never reintroduce #108's unlink-the-evidence behavior:

    returns ``(promoted, error_class, quarantine_path)`` —
    - promoted=True                -> caller records COMPLETED_VALID
    - ResearchError (no OSError cause) -> quarantine + reconciled_schema_invalid
    - OSError (read or rename)     -> reconciled artifact_io_error, file kept
    - unexpected                   -> reconciled_internal_error, file kept
    """
    contract_is_v2 = research_contract == "v2"
    try:
        if contract_is_v2:
            promote_valid_research_v2(staging, final_path, market_id)
        else:
            promote_valid_research(staging, final_path, market_id)
    except (ResearchError, ResearchV2Error) as exc:
        if isinstance(exc.__cause__, OSError):
            return False, "reconciled_artifact_read_io_error", None
        _descriptor = (
            research_v2_schema_descriptor()
            if contract_is_v2
            else research_schema_descriptor()
        )
        q = quarantine_invalid_research(
            staging,
            task_id=task_id,
            attempt=attempt,
            effective_model=effective_model,
            error_class="reconciled_schema_invalid",
            validation_errors=(str(exc)[:2000],),
            schema_version=_descriptor["schema_version"],
            schema_hash=_descriptor["schema_hash"],
        )
        if q is not None:
            quarantine_artifacts.append(str(q))
        return False, "reconciled_schema_invalid", q
    except OSError:
        return False, "reconciled_promotion_io_error", None
    except Exception:
        return False, "reconciled_internal_error", None
    return True, "reconciled_promoted", None


def _reconcile_lesson_provenance(
    spawned: DelegationRecord, *, competition: str | None
) -> dict[str, object]:
    """#270 Phase A: lesson provenance for a reconciled terminal row.

    Inherit the dangling SPAWNED row's REAL wiring state (post-#270
    spawns stamped it at intent time, so a crash-recovered terminal
    row reports the same treatment as its intent row). A pre-#270
    spawn carries nothing — the reconciled row is written by the
    current build in the flag-OFF era, so it is stamped as the
    lesson_off control group ("unavailable" / "wiring_off") rather
    than left None (which treatment_of() would misfile as
    pre_wiring).
    """
    if spawned.lesson_context_status is None:
        return lesson_ledger_provenance(
            None,
            competition=competition,
            provider_present=False,
            unwired_reason="wiring_off",
        )
    return {
        "lesson_context_status": spawned.lesson_context_status,
        "lesson_context_reason": spawned.lesson_context_reason,
        "lesson_injected_count": spawned.lesson_injected_count,
        "lesson_league_canonical": spawned.lesson_league_canonical,
        "lesson_excluded": dict(spawned.lesson_excluded or {}),
        # #302 PR-D3: per-lesson refs survive reconciliation (the
        # terminal row inherits the intent row's injection refs).
        "lesson_refs": [dict(ref) for ref in (spawned.lesson_refs or ())]
        or None,
        # #420 V1L: the active carrier whitelist survives
        # reconciliation the same way.
        "lesson_id_whitelist": list(spawned.lesson_id_whitelist or ())
        or None,
    }


def reconcile_terminal_accounting(
    *,
    run_id: str,
    workflow_id: str,
    candidate,
    research_dir: str | Path,
    runs_dir: str | Path,
    now: datetime | None = None,
    marker: Callable[[str, str], None] | None = None,
    sessions_root: str | Path | None = None,
    research_contract: str = "v1",
    # Issue #287: config-driven metadata model ref (requested_model on
    # reconciled rows). Metadata ONLY — never a spawn parameter.
    model_ref: str | None = None,
) -> DelegationRecord | None:
    """Idempotently repair a crash between promote and terminal record.

    Uses the spawn-identity sidecar (R1 P1-4) so the recovered row
    carries the ACTUAL effective model / fallback identity rather than
    the SPAWNED row's K3 placeholder. Re-derives the outcome from
    durable artifacts: authoritative file (promote succeeded) →
    COMPLETED_VALID; staging file → validate/promote/discard; neither →
    FAILED_PROVIDER fail-closed pending. No-op when a terminal row
    already exists (idempotent).

    R2 P1-4: when output exists but the sidecar (durable execution
    identity) is ABSENT, the true effective model is unknowable — a
    hard kill may have struck between the specialist writing staging
    and the parent persisting the sidecar (possibly after a GLM
    fallback). Never fabricate K3 identity: the artifact is moved to
    the routing-violations quarantine (auditable, candidate returns
    to pending for re-dispatch) and a terminal failed row records
    ``reconciled_identity_unknown``. When reconciliation completes a
    task, the #54 ``completed`` marker is closed idempotently.
    """
    now = now or datetime.now(UTC)
    # Issue #287: config-driven metadata model ref (metadata ONLY).
    k3_ref = model_ref or K3_MODEL_REF
    ledger = default_ledger_path(runs_dir, run_id)
    task_id = t24_task_id(run_id, candidate.candidate_key)
    records = (
        [r for r in parse_ledger(ledger) if r.task_id == task_id]
        if ledger.is_file()
        else []
    )
    if records and records[-1].status != DelegationStatus.SPAWNED:
        return records[-1]

    spawned = records[-1] if records else None
    if spawned is None:
        return None

    # #270 Phase A (PR #283 review P1): crash-recovered terminal rows
    # must carry the same lesson-treatment provenance as the live
    # dispatch path — a None lesson_context_status would make
    # treatment_of() misfile these rows as pre_wiring. The dangling
    # SPAWNED row is the durable replay context: a post-#270 spawn
    # already stamped its REAL wiring state there, so inherit it
    # verbatim. A pre-#270 spawn has nothing to inherit; that
    # reconciled row is written by the current build in the flag-OFF
    # era, so it belongs to the lesson_off control group (status
    # "unavailable", reason "wiring_off") — never None.
    lesson_provenance = _reconcile_lesson_provenance(
        spawned, competition=candidate.competition
    )

    # R4 P0: attempt-aware identity. A durable retry SPAWNED row
    # proves a semantic-retry dispatch round exists; the CURRENT
    # execution identity must then come from the attempt-2 sidecar
    # (written after the GLM retry spawn). The stale attempt-1 K3
    # sidecar is no longer a valid identity source when a retry was
    # dispatched, and an attempt-scoped missing/untrustworthy
    # identity fails closed — never a K3 success.
    # Issue #112 R2 P0-2: the CURRENT dangling occurrence's identity
    # (attempt + dispatch id) comes from the latest SPAWNED row —
    # never from cross-occurrence task history. The dispatch-scoped
    # sidecar is then the ONLY identity source; a missing scoped
    # sidecar fails closed as identity-unknown (a prior occurrence's
    # legacy sidecar must never be resurrected for this occurrence).
    semantic_retry_intent, attempt, occurrence_dispatch_id = (
        _reconcile_spawn_intent(task_id, records)
    )
    identity = _load_spawn_identity(
        runs_dir, run_id, task_id, attempt=attempt,
        dispatch_id=occurrence_dispatch_id,
    )
    # Issue #581 P1/P2: the dispatcher's wait deadline can expire
    # while the orchestrating cron session's deterministic drain loop
    # is still serially draining the batch — the bridge response.json
    # lands AFTER the dispatcher gave up, so the sidecar never got an
    # execution identity. When THIS occurrence has a bridge response
    # (receipt-verified inside spawn_outcome_from_bridge_response)
    # but the sidecar carries no execution identity, merge the
    # response-derived identity now: a research artifact already
    # written to staging must be validated/promoted on its real
    # identity instead of fail-closing as identity-untrusted. A
    # sidecar the live dispatcher already stamped is authoritative
    # and never overwritten (the recovery is a no-op for it).
    if identity is None or identity.get("effective_model") is None:
        if _recover_bridge_execution_identity(
            runs_dir, run_id, task_id,
            attempt=attempt, dispatch_id=occurrence_dispatch_id,
        ):
            identity = _load_spawn_identity(
                runs_dir, run_id, task_id, attempt=attempt,
                dispatch_id=occurrence_dispatch_id,
            )
    retry_violation = False
    # Issue #112 R2 P0-1: reconciliation applies the SAME attempt-1
    # route matrix as the synchronous dispatch loop BEFORE any
    # validation/promote. A dangling attempt-1 occurrence whose
    # durable sidecar records GLM execution with NO fallback proof
    # (the exact #112 canary defect) must be quarantined + failed
    # closed with the truthful spawn_model_route_mismatch class — it
    # must never be laundered into COMPLETED_VALID / reconciled_promoted.
    route_mismatch = (
        not semantic_retry_intent
        and k3_ref != GLM_FALLBACK_MODEL_REF
        and identity is not None
        and str(identity.get("effective_model") or "")
        == GLM_FALLBACK_MODEL_REF
        and not bool(identity.get("fallback_used"))
    )
    if route_mismatch:
        # Issue #112 R3 (triage regression 7): reconciliation must
        # consume the SAME normalized durable identity as the live
        # dispatch loop — never reinterpret the raw
        # ``fallbackUsed=false`` trace on its own. A sidecar that
        # still records GLM-without-fallback-proof can only exist
        # when the live normalization failed (crash before the
        # normalized merge, or an older build); re-derive the SAME
        # proof from the same durable session evidence. Proven → the
        # sidecar is rewritten with the normalized identity + bounded
        # proof block and the route is trusted exactly as the live
        # path would have trusted it. Unproven → fail closed below.
        rederived, reproof = _normalize_native_fallback_outcome(
            SpawnOutcome(
                returncode=int(identity.get("returncode") or 0),
                effective_model=GLM_FALLBACK_MODEL_REF,
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace=None,
            ),
            task_id=task_id,
            dispatch_id=occurrence_dispatch_id,
            attempt=attempt,
            sessions_root=sessions_root,
        )
        if reproof is not None:
            _merge_execution_identity(
                runs_dir=runs_dir,
                run_id=run_id,
                task_id=task_id,
                outcome=rederived,
                attempt=attempt,
                dispatch_id=occurrence_dispatch_id,
                route_proof=reproof,
            )
            identity = _load_spawn_identity(
                runs_dir, run_id, task_id, attempt=attempt,
                dispatch_id=occurrence_dispatch_id,
            )
            route_mismatch = (
                identity is None
                or not bool(identity.get("fallback_used"))
            )
    identity_trusted = (
        identity is not None
        and str(identity.get("effective_model") or "")
        in (
            K3_MODEL_REF,
            KIMI_FOR_CODING_MODEL_REF,
            GLM_FALLBACK_MODEL_REF,
            # Issue #561/#581: the whole GLM family is the sanctioned
            # fallback producer (glm-5.3 drift); reconcile must apply
            # the SAME sanction set as the live _trustworthy_identity
            # gate — a narrower set here fail-closed glm-5.3 receipts
            # as reconciled_identity_untrusted (2026-11-28 production:
            # 30 rows).
            *GLM_FAMILY_SANCTIONED_MODEL_REFS,
        )
        and not route_mismatch
    )
    if semantic_retry_intent and identity_trusted:
        effective_model = str(identity["effective_model"])
        if effective_model != GLM_FALLBACK_MODEL_REF:
            # the retry round was dispatched with an enforced GLM
            # override; a non-GLM trace is a routing violation
            identity_trusted = False
            retry_violation = True

    staging = research_staging_path(research_dir, candidate.candidate_key)
    final_path = Path(research_dir) / f"{candidate.candidate_key}.json"
    status = DelegationStatus.FAILED_PROVIDER
    validation_result: str | None = None
    output_artifact: str | None = None
    # Issue #108 / R1 P0-2: reconcile now uses the SAME typed
    # validation/quarantine semantics as the live dispatch loop.
    quarantine_artifact: str | None = None
    quarantine_artifacts: list[str] = []
    error_class: str | None = "reconciled_no_artifact"
    fallback_reason: FallbackReason | None = None

    def _merge_durable_quarantine_refs() -> None:
        """R5 P0-3: re-project crash-durable quarantine events into the
        terminal row. A process death between a quarantine move and the
        terminal ledger append leaves the event log as the only durable
        accounting reference; reconcile must rebuild it here."""
        nonlocal quarantine_artifact
        for ref in collect_quarantine_artifacts(staging, task_id):
            if ref not in quarantine_artifacts:
                quarantine_artifacts.append(ref)
        if quarantine_artifact is None and quarantine_artifacts:
            quarantine_artifact = quarantine_artifacts[-1]

    has_output = final_path.is_file() or staging.is_file()
    if identity is None and has_output:
        # R2 P1-4: output exists but the durable execution identity is
        # ABSENT — the true effective model (possibly GLM fallback) is
        # unknowable. Never fabricate K3 identity: quarantine the
        # artifact (auditable, candidate returns to pending for
        # re-dispatch) and fail closed with an explicit
        # non-countable state.
        if final_path.is_file():
            quarantine_unauthorized_artifact(research_dir, candidate.candidate_key)
        else:
            # R1 P0-2: quarantine (never unlink) — the producer bytes
            # are retained evidence even when identity is unknowable.
            _q = quarantine_invalid_research(
                staging,
                task_id=task_id,
                attempt=attempt,
                effective_model=UNKNOWN_IDENTITY_MODEL_REF,
                error_class="reconciled_identity_unknown",
            )
            if _q is not None:
                quarantine_artifacts.append(str(_q))
                quarantine_artifact = _q
        status = DelegationStatus.FAILED_PROVIDER
        error_class = "reconciled_identity_unknown"
        fallback_reason = FallbackReason.PROVIDER
        _merge_durable_quarantine_refs()
        record = DelegationRecord(
            task_id=task_id,
            phase=T24_DELEGATION_PHASE,
            subject_id=candidate.candidate_key,
            run_id=run_id,
            workflow_id=workflow_id,
            dispatch_id=occurrence_dispatch_id,
            attempt=attempt,
            requested_model=k3_ref,
            effective_model=UNKNOWN_IDENTITY_MODEL_REF,
            status=status,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=fallback_reason,
            output_artifact=None,
            quarantine_artifact=(
                str(quarantine_artifact) if quarantine_artifact else None
            ),
            quarantine_artifacts=list(quarantine_artifacts),
            validation_result=None,
            error_class=error_class,
            finished_at=utc_now_iso(),
            **lesson_provenance,
        )
        append_delegation_record(record, ledger)
        return record

    if not identity_trusted:
        # R4 P0: ambiguous/untrusted identity — retry round sidecar
        # missing or non-GLM trace. Fail closed: quarantine/discard the
        # artifact, candidate returns to pending. Never a K3 success,
        # never a fabricated retry success.
        if final_path.is_file():
            quarantine_unauthorized_artifact(research_dir, candidate.candidate_key)
        elif staging.is_file():
            # R1 P0-2: quarantine instead of unlink. R5 P0-1: the
            # untrusted-identity early return runs BEFORE `effective`
            # is assigned below — use the identity sidecar's own value
            # when present, else the explicit unknown marker (never an
            # unbound name).
            _q = quarantine_invalid_research(
                staging,
                task_id=task_id,
                attempt=attempt,
                effective_model=(
                    str(identity.get("effective_model") or "")
                    if identity is not None
                    else UNKNOWN_IDENTITY_MODEL_REF
                ),
                error_class=(
                    "spawn_model_route_mismatch"
                    if route_mismatch
                    else "reconciled_identity_untrusted"
                ),
            )
            if _q is not None:
                quarantine_artifacts.append(str(_q))
                quarantine_artifact = _q
        status = DelegationStatus.FAILED_PROVIDER
        error_class = (
            "spawn_model_route_mismatch"
            if route_mismatch
            else "semantic_retry_model_violation"
            if retry_violation
            else "reconciled_identity_untrusted"
        )
        fallback_reason = FallbackReason.PROVIDER
        _merge_durable_quarantine_refs()
        record = DelegationRecord(
            task_id=task_id,
            phase=T24_DELEGATION_PHASE,
            subject_id=candidate.candidate_key,
            run_id=run_id,
            workflow_id=workflow_id,
            dispatch_id=occurrence_dispatch_id,
            attempt=attempt,
            requested_model=k3_ref,
            # truthful identity on the route-mismatch path: GLM
            # executed, fallback NOT proven (never the unknown marker
            # and never a fabricated K3 identity)
            effective_model=(
                GLM_FALLBACK_MODEL_REF
                if route_mismatch
                else UNKNOWN_IDENTITY_MODEL_REF
            ),
            status=status,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=fallback_reason,
            output_artifact=None,
            quarantine_artifact=(
                str(quarantine_artifact) if quarantine_artifact else None
            ),
            quarantine_artifacts=list(quarantine_artifacts),
            validation_result=None,
            error_class=error_class,
            finished_at=utc_now_iso(),
            **lesson_provenance,
        )
        append_delegation_record(record, ledger)
        return record

    if identity is not None:
        effective = str(identity.get("effective_model") or "") or k3_ref
        fallback_used = bool(identity.get("fallback_used"))
        fallback_layer = FallbackLayer(
            identity.get("fallback_layer") or FallbackLayer.NONE.value
        )
        # Issue #112 R3 parity: the normalized durable identity carries
        # the mapped native-fallback reason (e.g. quota) — consume it
        # verbatim instead of leaving it blank on the recovered row.
        raw_reason = identity.get("fallback_reason")
        if raw_reason:
            try:
                fallback_reason = FallbackReason(raw_reason)
            except ValueError:
                fallback_reason = None
        if semantic_retry_intent:
            # R4 P0: reconcile the durable retry intent TOGETHER with
            # the actual execution identity. An explicit --model GLM
            # run is a semantic retry, not a native provider
            # fallback — the trace's raw fallback_layer (often
            # "none") must not erase the durable SPAWNED row's
            # semantic_retry provenance.
            fallback_used = True
            fallback_layer = FallbackLayer.SEMANTIC_RETRY
            fallback_reason = FallbackReason.INVALID_ARTIFACT
    else:
        effective = spawned.effective_model
        fallback_used = spawned.fallback_used
        fallback_layer = spawned.fallback_layer

    if final_path.is_file() and not staging.is_file():
        # R2 P0-3b: an authoritative-only artifact can NO LONGER be
        # accepted at face value — it may be the specialist's direct
        # miswrite (crash before the synchronous recovery). The
        # attempt's durable pre-spawn provenance decides: recovery is
        # allowed ONLY when it records the authoritative path as ABSENT
        # before the spawn (and the execution identity is trusted,
        # checked above). Missing/malformed provenance or a pre-spawn
        # EXISTING authoritative file => provenance unknown/forbidden
        # => fail closed, quarantine the artifact.
        absent_flag = identity.get("pre_spawn_authoritative_absent")
        if absent_flag is True:
            # R2-P1-BLOCKER: mark the selected attempt's sidecar — a
            # reconciled authoritative-only path is recovery from the
            # canary's perspective, never a clean normal-path sample.
            _mark_attempt_recovery(
                runs_dir=runs_dir,
                run_id=run_id,
                task_id=task_id,
                attempt=attempt,
                dispatch_id=occurrence_dispatch_id,
            )
            # deterministic recovery: route the file back through the
            # SAME staging validation/promote path — never accept it
            # directly as valid.
            staging.parent.mkdir(parents=True, exist_ok=True)
            os.replace(final_path, staging)
            promoted, classify, q = _reconcile_validate_promote(
                staging=staging,
                final_path=final_path,
                market_id=candidate.market_id,
                task_id=task_id,
                effective_model=effective,
                attempt=attempt,
                quarantine_artifacts=quarantine_artifacts,
                research_contract=research_contract,
            )
            if q is not None:
                quarantine_artifact = q
            if promoted:
                status = DelegationStatus.COMPLETED_VALID
                validation_result = "valid"
                output_artifact = str(final_path)
                error_class = "reconciled_recovered_promoted"
            elif classify == "reconciled_schema_invalid":
                status = DelegationStatus.COMPLETED_INVALID
                validation_result = "invalid"
                error_class = classify
            else:
                # I/O or internal: fail closed, evidence retained
                status = DelegationStatus.COMPLETED_INVALID
                validation_result = None
                error_class = classify
        else:
            quarantine_unauthorized_artifact(
                research_dir, candidate.candidate_key
            )
            status = DelegationStatus.FAILED_PROVIDER
            error_class = (
                "reconciled_provenance_forbidden"
                if absent_flag is False
                else "reconciled_provenance_unknown"
            )
            fallback_reason = FallbackReason.PROVIDER
    elif final_path.is_file():
        # staging ALSO present + trusted identity: ambiguous double
        # write (R2 P0-2 semantics) — never promote over the
        # authoritative file; fail closed, discard staging, quarantine
        # the authoritative artifact for audit.
        _q = quarantine_invalid_research(
            staging,
            task_id=task_id,
            attempt=attempt,
            effective_model=effective or "",
            error_class="reconciled_auth_conflict",
        )
        if _q is not None:
            quarantine_artifacts.append(str(_q))
            quarantine_artifact = _q
        quarantine_unauthorized_artifact(
            research_dir, candidate.candidate_key
        )
        status = DelegationStatus.COMPLETED_INVALID
        validation_result = None
        error_class = "reconciled_auth_conflict"
    elif staging.is_file():
        promoted, classify, q = _reconcile_validate_promote(
            staging=staging,
            final_path=final_path,
            market_id=candidate.market_id,
            task_id=task_id,
            effective_model=effective,
            attempt=attempt,
            quarantine_artifacts=quarantine_artifacts,
            research_contract=research_contract,
        )
        if q is not None:
            quarantine_artifact = q
        if promoted:
            status = DelegationStatus.COMPLETED_VALID
            validation_result = "valid"
            output_artifact = str(final_path)
            error_class = classify  # reconciled_promoted
        elif classify == "reconciled_schema_invalid":
            status = DelegationStatus.COMPLETED_INVALID
            validation_result = "invalid"
            error_class = classify
        else:
            # I/O or internal: fail closed, evidence retained
            status = DelegationStatus.COMPLETED_INVALID
            validation_result = None
            error_class = classify

    if status is DelegationStatus.FAILED_PROVIDER:
        # terminal failure bucket only — no fallback actually happened
        fallback_reason = (
            spawned.fallback_reason
            if spawned.fallback_reason is not None
            else FallbackReason.PROVIDER
        )
    _merge_durable_quarantine_refs()

    record = DelegationRecord(
        task_id=task_id,
        phase=T24_DELEGATION_PHASE,
        subject_id=candidate.candidate_key,
        run_id=run_id,
        workflow_id=workflow_id,
        dispatch_id=occurrence_dispatch_id,
        attempt=attempt,
        requested_model=k3_ref,
        effective_model=effective,
        status=status,
        fallback_used=fallback_used,
        fallback_layer=fallback_layer,
        fallback_reason=fallback_reason,
        output_artifact=output_artifact,
        quarantine_artifact=(
            str(quarantine_artifact) if quarantine_artifact else None
        ),
        quarantine_artifacts=list(quarantine_artifacts),
        validation_result=validation_result,
        error_class=error_class,
        finished_at=utc_now_iso(),
        **lesson_provenance,
    )
    append_delegation_record(record, ledger)
    # R2 P1-4: close the #54 progress marker idempotently — a
    # previously recorded ``started`` marker must never stay
    # observably in-flight after a successful recovery.
    if marker is not None and status is DelegationStatus.COMPLETED_VALID:
        marker(candidate.candidate_key, "completed")
    return record
