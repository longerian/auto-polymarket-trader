"""Issue #77 Phase 1: delegation metadata for K3 specialist subagents.

Deterministic helpers used by the OpenClaw main orchestrator (GLM-5.2)
when routing bounded cognitive tasks to Kimi K3 specialist subagents
(``agentId=polymarket-specialist``). The contract this module implements
is pinned in ``openclaw/prompts/specialist-delegation.md``.

Scope guards (issue #77 hard boundaries):

- this module never talks to any model provider;
- it never touches trading/risk/scheduler/promotion state;
- it never records secrets (``DelegationRecord`` rejects secret-like
  values, and the ledger is a plain local JSONL artifact, not the
  production DB).

Model references:

- specialist primary is ``kimi/kimi-for-coding`` (K2.8 Preview,
  Coding Plan base tier — issue #287; config-driven via
  ``[k3_specialists].model_ref``, see :func:`resolve_k3_model_ref`).
  The Kimi Coding Plan context ceiling is 262144 tokens — that is a
  deployment constraint, NOT part of the model name; never append
  context-size suffixes to the model id.
- the K3→GLM native provider failover (Layer A) happens INSIDE the
  ``polymarket-specialist`` spawn (OpenClaw agent profile primary→
  fallback, turn-local — the next new specialist task starts from the
  K3 primary again). When it succeeds the parent receives a normal
  specialist result with ``effective_model=GLM`` recorded as
  ``fallback_layer=native_provider``; a provider failure surfacing to
  the parent means the native chain is already exhausted.
"""

from __future__ import annotations

import json
import os
import hashlib
import logging
import re
import threading
import time
from datetime import date
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from trader.models import ResearchAssessment
from trader.research import load_research

# Model references (issue #77 amendment: the model id is exactly "k3").
# Issue #287: K3_MODEL_REF stays as the LEGACY fallback default for
# config-less paths (historical receipts, unit-test stub configs). The
# production primary since 2026-09-20 is kimi/kimi-for-coding (K2.8
# Preview, Coding Plan base tier, 1M context); the live value is
# config-driven ([k3_specialists].model_ref) - metadata only, never a
# spawn parameter.
K3_MODEL_REF = "kimi/k3"
KIMI_FOR_CODING_MODEL_REF = "kimi/kimi-for-coding"
# Authoritative GLM fallback ref lives in openclaw/model-task-mapping.md
# (do not guess a different string here; update both together).
GLM_FALLBACK_MODEL_REF = "zai/glm-5.2"
# Issue #561: the upstream GLM default tier drifted 5.2 -> 5.3
# (2026-11-27 production: kimi-403 fallback receipts now resolve to
# zai/glm-5.3). The whole GLM family is the sanctioned fallback
# producer, so every current family member is trusted here; foreign
# providers stay rejected by the normalization table guard.
GLM_FAMILY_SANCTIONED_MODEL_REFS = (
    "zai/glm-5.2",
    "zai/glm-5.3",
)
SPECIALIST_AGENT_ID = "polymarket-specialist"
# Kimi Coding Plan context ceiling (tokens). Ceiling, not target.
K3_CONTEXT_LIMIT_TOKENS = 262144

LEDGER_FILE_NAME = "delegations.jsonl"


def resolve_k3_model_ref(config: object | None) -> str:
    """Issue #287: resolve the K3 delegation metadata model_ref.

    Single authority is ``[k3_specialists].model_ref`` in the loaded
    config (schema default ``kimi/kimi-for-coding``, matching the
    production primary since 2026-09-20). When the config object is
    absent or predates the field, fall back to the legacy constant
    :data:`K3_MODEL_REF` so historical behavior is preserved. The
    resolved value is METADATA ONLY (delegation envelope model_ref and
    ledger requested_model); it is NEVER passed as a spawn ``model``
    parameter - the actually executed model is decided by the OpenClaw
    agent config (spawn passes agentId only).
    """
    ref = getattr(getattr(config, "k3_specialists", None), "model_ref", None)
    return ref if ref else K3_MODEL_REF

logger = logging.getLogger(__name__)


class DelegationStatus(StrEnum):
    """Lifecycle status of one delegated task.

    Only ``COMPLETED_VALID`` (a deterministic validator passed on the
    output artifact) may advance downstream work. A subagent claiming
    "done" is not a checkpoint.
    """

    SPAWNED = "spawned"
    COMPLETED_VALID = "completed_valid"
    COMPLETED_INVALID = "completed_invalid"
    FAILED_PROVIDER = "failed_provider"
    TIMED_OUT = "timed_out"
    CANCELLED_DEADLINE = "cancelled_deadline"
    # Issue #116 R1: the whole-run budget guard REFUSED to start this
    # attempt (remaining budget cannot safely fit one more spawn).
    # NOT in-flight work, never dangling: no spawn was dispatched, no
    # terminal accounting is owed — the candidate simply stays pending
    # and the next occurrence resumes it via checkpoint/resume.
    DEFERRED_BUDGET = "deferred_budget"


class FallbackLayer(StrEnum):
    """Which fallback layer (if any) produced the effective result."""

    NONE = "none"
    NATIVE_PROVIDER = "native_provider"
    SEMANTIC_RETRY = "semantic_retry"


class FallbackReason(StrEnum):
    """Why a fallback happened (issue amendment §8 buckets)."""

    RATE_LIMIT = "rate_limit"
    QUOTA = "quota"
    BILLING = "billing"
    TIMEOUT = "timeout"
    PROVIDER = "provider"
    AUTH = "auth"
    INVALID_ARTIFACT = "invalid_artifact"


class FallbackAction(StrEnum):
    """Next action decided by the PARENT-workflow fallback state machine.

    Native provider failover is spawn-internal (Layer A, inside the
    polymarket-specialist agent profile) and is therefore deliberately
    NOT a parent action here.
    """

    NONE = "none"  # continue; no fallback needed
    SEMANTIC_RETRY = "semantic_retry"
    PENDING_FAIL_CLOSED = "pending_fail_closed"


class DelegationOutcome(StrEnum):
    """Input to the fallback state machine (issue amendment §4).

    ``PROVIDER_FAILURE`` is a TERMINAL provider failure surfacing to the
    parent workflow — the spawn-internal native chain (K3→GLM) has
    already been exhausted inside the specialist agent profile.
    """

    VALID = "valid"
    INVALID_ARTIFACT = "invalid_artifact"
    PROVIDER_FAILURE = "provider_failure"


# Secret-like value patterns with their categories. A record whose string
# fields match any of these is rejected instead of being persisted to the
# ledger. Only the CATEGORY is ever reported — the matched text itself is
# a secret and must never be echoed into any error message or log.
_SECRET_VALUE_PATTERN_CATEGORIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "api_key_prefix"),
    (
        re.compile(r"Bearer[ \t]+[A-Za-z0-9._~+/-]{16,}", re.IGNORECASE),
        "bearer_token",
    ),
    (
        re.compile(
            r"(?:api[\s_-]?key|secret|password|passphrase|authorization|token)"
            r"[ \t]*[=:][ \t]*[^\s,;]+",
            re.IGNORECASE,
        ),
        "credential_assignment",
    ),
    # Long opaque credential-shaped runs (no separators). Excluding `/` to
    # avoid false positives on filesystem paths like /home/user/.../runs/...
    (re.compile(r"[A-Za-z0-9+_=-]{40,}"), "opaque_credential"),
)

_SECRET_FIELD_NAME_PATTERN = re.compile(
    r"(?:api[\s_-]?key|secret|password|passphrase|authorization|token)",
    re.IGNORECASE,
)

#: Fields where long opaque-looking strings are legitimate identifiers,
#: paths, or model refs — the opaque-token heuristic must skip them
#: (R3 P2: 40+ char task_id/subject_id/workflow_id/output_artifact false
#: positives). Explicit credential patterns (sk-/Bearer/assignment) still
#: apply to ALL fields unconditionally.
_OPAQUE_EXEMPT_FIELDS = frozenset(
    {
        "task_id",
        "phase",
        "subject_id",
        "run_id",
        "workflow_id",
        "requested_model",
        "effective_model",
        "output_artifact",
        # Issue #112 R2 P0-2: dispatch ids are uuid4-hex occurrence
        # identifiers (32 hex chars), not credentials — the opaque-token
        # heuristic must not reject durable occurrence identity.
        "dispatch_id",
    }
)


def _secret_like_category(
    value: object, *, opaque_exempt: bool = False
) -> str | None:
    """Return the secret-like CATEGORY for ``value``, or ``None``.

    Never returns (and never materializes elsewhere) the matched
    substring: the rejection path must not echo the secret.

    ``opaque_exempt`` skips only the heuristic long-opaque-token pattern;
    the explicit credential patterns (api_key_prefix, bearer_token,
    credential_assignment) always run.
    """
    if not isinstance(value, str):
        return None
    for pattern, category in _SECRET_VALUE_PATTERN_CATEGORIES:
        if opaque_exempt and category == "opaque_credential":
            continue
        if pattern.search(value):
            return category
    return None


class DelegationRecord(BaseModel):
    """One delegation attempt's non-sensitive metadata (ledger row).

    Records ``requested_model`` vs ``effective_model`` separately (a GLM
    fallback must never silently count as a K3 result), plus the fallback
    layer/reason and the deterministic validation result. Never stores
    API keys, authorization material, or reasoning traces.
    """

    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1)
    phase: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    run_id: str | None = None
    workflow_id: str | None = None
    # Issue #112 R2 P0-2: durable occurrence/attempt identity. The
    # ledger task_id is stable across occurrences, so SPAWNED intent
    # and terminal rows now carry the physical dispatch occurrence id
    # and the attempt number — reconcile can select the CURRENT
    # dangling occurrence's sidecar instead of task-scoped history.
    # Additive optional fields: pre-R2 rows simply read as None.
    dispatch_id: str | None = None
    attempt: int | None = None
    requested_model: str = Field(min_length=1)
    effective_model: str = Field(min_length=1)
    status: DelegationStatus
    fallback_used: bool = False
    fallback_layer: FallbackLayer = FallbackLayer.NONE
    fallback_reason: FallbackReason | None = None
    output_artifact: str | None = None
    # Issue #108: durable pointer to the LAST quarantined invalid
    # artifact (diagnostic evidence), kept SEPARATE from
    # output_artifact (which only ever names a promoted authoritative
    # output).
    quarantine_artifact: str | None = None
    # R1 P0-4: EVERY quarantined attempt of this task must be durably
    # reachable from accounting (no orphaned negative samples a
    # cleanup pass cannot distinguish from garbage).
    quarantine_artifacts: list[str] = []
    validation_result: str | None = None
    error_class: str | None = None
    resume_decision: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    elapsed_seconds: float | None = None
    # #126 Phase D: research caliber regime marker ("A" legacy /
    # "B" feature-snapshot wiring on). Regime A rows predate the
    # wiring — they simply read as None (interpreted as A).
    research_regime: str | None = None
    # #126 Phase D fail-closed audit: "ok" | "build_failed:<reason>"
    # | None (flag OFF / pre-wiring). Never blocks the delegation.
    feature_snapshot_status: str | None = None
    # #270 Phase A: lesson-wiring TREATMENT provenance — stamped on
    # EVERY row (flag ON and OFF alike) so the retro segmentation
    # (#270) has a durable control-group ground truth. Injection-side
    # metadata ONLY (status / reason / injected count / canonical
    # league / exclusion counters) — never market-price material.
    # ``None`` = pre-#270 rows.
    lesson_context_status: str | None = None
    # "wiring_off" (flag OFF control group; provider absent) |
    # "budget_deferred" (deferred before wiring; either flag state) |
    # "not_wired" (provider present, wiring never reached) |
    # "registry_missing" | "no_injectable_lessons" |
    # "registry_error:*" | "provider_error"
    lesson_context_reason: str | None = None
    lesson_injected_count: int | None = None
    lesson_league_canonical: str | None = None
    # exclusion counters (refuted / market_content / league /
    # superseded / domain_support / scene — #302 PR-D3) from the
    # injection-side retrieval wiring.
    lesson_excluded: dict[str, int] | None = None
    # #302 PR-D3: 注入发生时每条 lesson 的 id/type/support 引用
    # （metadata ONLY，无 statement、无价格/概率材料）。
    # ``None`` = pre-D3 / 未注入行（flag OFF 对照组不变）。
    lesson_refs: list[dict[str, str]] | None = None
    # #420 V1L: the ACTIVE hypothesis-carrier whitelist stamped on the
    # row (ids ONLY — never lesson content) so treatment segmentation
    # can prove which restraint produced the injected set. ``None`` =
    # no whitelist active (pre-#420 rows / live v1.1.1 rows).
    lesson_id_whitelist: list[str] | None = None
    # #420 V1L: shadow-arm identity ("v1l-shadow") for delegations
    # dispatched by the V1L hypothesis-carrier experiment. ``None`` =
    # every pre-#420 / live v1.1.1 row (baseline cohort). Metadata
    # ONLY — the arm changes which research prompt the specialist
    # saw, never any live decision path.
    experiment_arm: str | None = None

    @model_validator(mode="after")
    def reject_secret_like_content(self) -> DelegationRecord:
        for name, value in self.model_dump().items():
            if _SECRET_FIELD_NAME_PATTERN.search(name):
                raise ValueError(
                    f"delegation record field name '{name}' is secret-like"
                )
            category = _secret_like_category(
                value, opaque_exempt=name in _OPAQUE_EXEMPT_FIELDS
            )
            if category:
                # Field name + category ONLY; echoing the matched value
                # would put the secret into the error/stderr (R1 review).
                raise ValueError(
                    f"delegation record field '{name}' contains a "
                    f"secret-like value (category: {category})"
                )
        return self

    @model_validator(mode="after")
    def cross_field_consistency(self) -> DelegationRecord:
        """Pin cross-field invariants to prevent contradictory audit facts (R2/R3).

        Distinguishes "fallback happened" (fallback_used/fallback_layer) from
        "terminal failure reason": terminal failure statuses may carry
        fallback_reason with fallback_layer=none, because the reason documents
        the terminal provider failure bucket, not a fallback.
        """
        # Fallback layer and used flag must be consistent.
        has_fallback = self.fallback_layer != FallbackLayer.NONE
        if self.fallback_used != has_fallback:
            raise ValueError(
                f"fallback_used={self.fallback_used} must match "
                f"fallback_layer={self.fallback_layer.value}"
            )
        # Fallback reason is meaningful when a fallback happened, when the
        # status is a terminal failure (documents the failure bucket, R3 P1-2),
        # or when validation failed and no retry budget remained (R4 P1:
        # COMPLETED_INVALID + fallback_layer=none + INVALID_ARTIFACT is the
        # canonical fail-closed/no-retry outcome of decide_fallback()).
        # Only clean/no-fallback successes must not carry one.
        terminal_failure = self.status in (
            DelegationStatus.FAILED_PROVIDER,
            DelegationStatus.TIMED_OUT,
            DelegationStatus.CANCELLED_DEADLINE,
        )
        invalid_no_retry = (
            self.status == DelegationStatus.COMPLETED_INVALID
            and self.fallback_reason is FallbackReason.INVALID_ARTIFACT
        )
        if not self.fallback_used and not terminal_failure and not invalid_no_retry:
            if self.fallback_reason is not None:
                raise ValueError(
                    f"fallback_reason={self.fallback_reason.value} on status="
                    f"{self.status.value} without fallback or terminal failure"
                )
        # COMPLETED_VALID must have validation_result="valid" (and vice versa).
        if self.status == DelegationStatus.COMPLETED_VALID:
            if self.validation_result != "valid":
                raise ValueError(
                    f"status=COMPLETED_VALID requires validation_result='valid', "
                    f"got validation_result={self.validation_result}"
                )
        if self.validation_result == "valid":
            if self.status != DelegationStatus.COMPLETED_VALID:
                raise ValueError(
                    f"validation_result='valid' requires status=COMPLETED_VALID, "
                    f"got status={self.status.value}"
                )
        # COMPLETED_INVALID must not claim validation_result="valid".
        if self.status == DelegationStatus.COMPLETED_INVALID:
            if self.validation_result == "valid":
                raise ValueError(
                    f"status=COMPLETED_INVALID contradicts validation_result='valid'"
                )
        # native_provider fallback: requested/effective must differ and the
        # effective model must be the authoritative GLM ref (R3).
        if self.fallback_layer == FallbackLayer.NATIVE_PROVIDER:
            if self.effective_model == self.requested_model:
                raise ValueError(
                    "native_provider fallback requires effective_model != requested_model"
                )
            if self.effective_model != GLM_FALLBACK_MODEL_REF:
                raise ValueError(
                    f"native_provider fallback requires effective_model="
                    f"{GLM_FALLBACK_MODEL_REF}, got {self.effective_model}"
                )
        # semantic_retry fallback: a COUNTABLE (completed_valid) row
        # must carry the authoritative GLM machine identity (R3 P1-1).
        # Failure rows (R3 P0-2) must stay TRUTHFUL: if the enforced-GLM
        # retry round actually executed another model (routing
        # violation), the terminal row records that actual identity so
        # the violation is auditable — never fabricated as GLM.
        if self.fallback_layer == FallbackLayer.SEMANTIC_RETRY:
            if (
                self.status is DelegationStatus.COMPLETED_VALID
                and self.effective_model != GLM_FALLBACK_MODEL_REF
            ):
                raise ValueError(
                    f"semantic_retry fallback success requires effective_model="
                    f"{GLM_FALLBACK_MODEL_REF}, got {self.effective_model}"
                )
            if (
                self.status is not DelegationStatus.COMPLETED_VALID
                and self.effective_model == self.requested_model
                and self.error_class != "semantic_retry_model_violation"
            ):
                raise ValueError(
                    "semantic_retry failure row must not fabricate the "
                    "requested model as its actual execution identity"
                )
        return self


class FallbackDecision(BaseModel):
    """Result of the fallback state machine for one delegated task."""

    model_config = ConfigDict(extra="forbid")

    action: FallbackAction
    fallback_layer: FallbackLayer
    fallback_reason: FallbackReason | None
    candidate_advances: bool


def classify_provider_failure(message: str | Exception) -> FallbackReason:
    """Classify a provider-level failure into a fallback_reason bucket.

    Buckets: rate_limit | quota | billing | timeout | provider | auth.
    Classification only feeds observability and the fallback decision;
    the fail-closed boundary never depends on bucket precision.
    """
    text = str(message).lower()
    if any(
        marker in text
        for marker in (
            "quota",
            "usage window",
            "usage limit",
            "resource exhausted",
            "resource_exhausted",
        )
    ):
        return FallbackReason.QUOTA
    if any(
        marker in text
        for marker in (
        "429",
        "rate limit",
        "rate_limit",
        "ratelimit",
        "too many requests",
    )
    ):
        return FallbackReason.RATE_LIMIT
    if any(
        marker in text
        for marker in ("billing", "subscription", "payment", "insufficient credit")
    ):
        return FallbackReason.BILLING
    if any(
        marker in text
        for marker in ("401", "403", "unauthorized", "forbidden", "invalid api key")
    ):
        # #434 review P2-3: AUTH outranks TIMEOUT — a mixed stderr like
        # "request forbidden (403); context deadline exceeded" is a
        # provider rejection, not an ambiguous timeout; bucketing it
        # TIMEOUT would keep the V1S quota gate open on a dead account.
        return FallbackReason.AUTH
    if any(marker in text for marker in ("timeout", "timed out", "deadline exceeded")):
        return FallbackReason.TIMEOUT
    return FallbackReason.PROVIDER


def decide_fallback(
    outcome: DelegationOutcome,
    *,
    provider_error: str | Exception | None = None,
    deadline_sufficient: bool = True,
    semantic_retry_available: bool = True,
) -> FallbackDecision:
    """Decide the PARENT-workflow fallback action (amendment §4, R1 fix).

    State machine (T-24 policy):

    - valid -> continue, no fallback. This includes results produced by
      the spawn-internal native failover (requested=K3,
      effective=GLM, fallback_layer=native_provider): the parent just
      runs deterministic validation as for any other result;
    - provider failure surfacing to the parent -> the spawn-internal
      native chain (K3→GLM, Layer A inside the polymarket-specialist
      profile) is already exhausted: never spawn another fallback;
      the candidate stays pending (fail-closed);
    - deterministic validation failed (invalid artifact) -> if the
      phase budget/deadline still permits AND no semantic retry was
      used yet, exactly ONE GLM semantic retry; otherwise the candidate
      stays pending (fail-closed);
    - deadline insufficient for a fallback -> never start one; preserve
      pending / fail closed.
    """
    if outcome is DelegationOutcome.VALID:
        return FallbackDecision(
            action=FallbackAction.NONE,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            candidate_advances=True,
        )

    if outcome is DelegationOutcome.PROVIDER_FAILURE:
        # Terminal: the native chain was already exhausted inside the
        # spawn; the parent never starts a "native failover".
        return FallbackDecision(
            action=FallbackAction.PENDING_FAIL_CLOSED,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=classify_provider_failure(
                provider_error or "provider failure"
            ),
            candidate_advances=False,
        )

    # outcome is INVALID_ARTIFACT
    if deadline_sufficient and semantic_retry_available:
        return FallbackDecision(
            action=FallbackAction.SEMANTIC_RETRY,
            fallback_layer=FallbackLayer.SEMANTIC_RETRY,
            fallback_reason=FallbackReason.INVALID_ARTIFACT,
            candidate_advances=False,
        )
    return FallbackDecision(
        action=FallbackAction.PENDING_FAIL_CLOSED,
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.INVALID_ARTIFACT,
        candidate_advances=False,
    )


def default_ledger_path(runs_dir: str | Path, run_id: str) -> Path:
    """Ledger path for one run: ``runs/<RUN_ID>/delegations.jsonl``."""
    return Path(runs_dir) / run_id / LEDGER_FILE_NAME


# Issue #77 R1 (PR #79 review): specialist artifacts land on a STAGING
# path first. Only validation-passed artifacts are promoted atomically to
# the authoritative research path, so a parseable-but-schema-invalid
# artifact can never reach ``scan_batch_view``'s completed_keys and
# break pending/resume.
RESEARCH_STAGING_DIRNAME = ".staging"


def research_staging_path(research_dir: str | Path, candidate_key: str) -> Path:
    """Staging artifact path: ``research_dir/.staging/<candidate-key>.json``.

    The staging directory is invisible to ``scan_batch_view`` (which only
    looks at ``research_dir/<candidate-key>.json``), so a staged file is
    never a durable checkpoint.
    """
    return Path(research_dir) / RESEARCH_STAGING_DIRNAME / f"{candidate_key}.json"


def _stamp_promote_researched_at(staging_path: Path) -> None:
    """Rewrite ``researched_at`` with the deterministic promote-time UTC stamp.

    Issue #158 SLA audit (2026-09-13): the specialist producer sometimes
    wrote a LOCAL wall-clock time suffixed with ``Z`` into the assessment
    (ambiguous/mislabeled), so downstream consumers cannot trust the
    model-authored field. The promote step is the single deterministic
    authority for when the artifact became authoritative: stamp the real
    UTC promote time into the JSON before the atomic replace. This is a
    metadata normalization only — every research field is preserved.
    """
    payload = json.loads(staging_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return
    payload["researched_at"] = (
        datetime.now(UTC).isoformat().replace("+00:00", "Z")
    )
    tmp = staging_path.with_name(staging_path.name + ".stamp.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, staging_path)


def promote_valid_research(
    staging_path: str | Path,
    authoritative_path: str | Path,
    expected_market_id: str,
) -> ResearchAssessment:
    """Deterministically validate a staged artifact, then promote it.

    Runs :func:`trader.research.load_research` on the staging file (the
    same validation authority as ``scripts/openclaw_research.py
    --validate-only``); only on success does ``os.replace`` atomically
    move it to the authoritative research path. On ``ResearchError`` the
    staging file is left in place for the caller's semantic-retry /
    discard decision — the authoritative path is never touched.
    """
    assessment = load_research(Path(staging_path), expected_market_id)
    _stamp_promote_researched_at(Path(staging_path))
    final = Path(authoritative_path)
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staging_path, final)
    return assessment


def promote_valid_research_v2(
    staging_path: str | Path,
    authoritative_path: str | Path,
    expected_market_id: str,
):
    """Issue #110 R2 (PR #118 P0-2): v2 twin of promote_valid_research.

    Same deterministic validate-then-atomic-promote contract, but the
    validation authority is ``trader.research_v2.load_research_v2``
    (market-blind v2 schema) instead of the v1 ResearchAssessment —
    used when the T-24 delegation dispatches the v2 envelope
    (``config.strategy_v2.enabled``). Raises ``ResearchV2Error`` on
    semantic invalidity with identical fail-closed semantics.
    """
    from trader.research_v2 import load_research_v2

    assessment = load_research_v2(Path(staging_path), expected_market_id)
    _stamp_promote_researched_at(Path(staging_path))
    final = Path(authoritative_path)
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staging_path, final)
    return assessment


def discard_staged_research(staging_path: str | Path) -> None:
    """Deterministically remove a staged artifact (fail-closed pending).

    Called when validation failed and no semantic-retry budget remains:
    the candidate stays pending and the next occurrence's
    ``scan_batch_view`` still sees it as unfinished.
    """
    Path(staging_path).unlink(missing_ok=True)


#: Issue #108: quarantine root for invalid staged artifacts. Layout
#: (per triage): ``.staging/.invalid/<task_id>/attempt-N.json`` plus
#: ``attempt-N.meta.json`` — non-authoritative, invisible to the scan
#: loop, per-attempt files never overwrite each other, exact producer
#: bytes preserved via atomic rename.
INVALID_QUARANTINE_DIRNAME = ".invalid"


#: R5 P0-3: append-only quarantine event log. One JSON line per
#: quarantine, written BEFORE any terminal ledger row exists, so a
#: crash between the quarantine move and the terminal record append
#: still leaves a durable accounting reference on disk.
QUARANTINE_EVENTS_FILENAME = "quarantine-events.jsonl"


#: Issue #158 P2: process-local mutex serializing JSONL appends to
#: the shared delegation ledger and the quarantine event log. With
#: bounded-concurrency T-24 dispatch (two in-flight delegations) both
#: files are appended from worker threads; each append is a single
#: flushed line, and the lock guarantees no interleave even on
#: platforms without atomic O_APPEND single-write semantics.
_JSONL_APPEND_LOCK = threading.Lock()


def _append_quarantine_event(
    quarantine_root: Path, event: dict[str, object]
) -> None:
    """Crash-durable append-only record of one quarantine (R5 P0-3).

    Issue #158 P2: serialized by the same process-local JSONL lock as
    the delegation ledger (concurrent quarantines from two in-flight
    delegations must never interleave lines)."""
    events = quarantine_root / QUARANTINE_EVENTS_FILENAME
    with _JSONL_APPEND_LOCK:
        with events.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, sort_keys=True) + "\n")


def _backfill_missing_quarantine_sidecar(artifact: Path, task_id: str) -> None:
    """R3-review P0-1: an artifact renamed into the task-id quarantine
    namespace whose sidecar write never landed (hard kill between the
    rename and the metadata write) must never stay a metadata-less
    orphan — backfill a minimal sidecar with the provable facts."""
    sidecar = artifact.with_suffix(".meta.json")
    if sidecar.is_file():
        return
    attempt = 1
    match = re.match(r"attempt-(\d+)", artifact.name)
    if match:
        attempt = int(match.group(1))
    try:
        sidecar.write_text(
            json.dumps(
                {
                    "quarantined_at": utc_now_iso(),
                    "task_id": task_id,
                    "attempt": attempt,
                    "effective_model": None,
                    "error_class": "recovered_quarantine_missing_metadata",
                    "validation_errors": [],
                    "schema_version": None,
                    "schema_hash": None,
                    "original_staging_path": None,
                    "sha256": hashlib.sha256(artifact.read_bytes()).hexdigest(),
                    "issue": 108,
                    "backfilled": True,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
    except OSError:
        # fail-closed: artifact retention itself is the invariant; a
        # failed backfill must not break reference discovery
        logger.warning(
            "quarantine sidecar backfill failed for %s", artifact
        )


def collect_quarantine_artifacts(
    staging_path: str | Path, task_id: str
) -> list[str]:
    """Durable on-disk quarantine references for one task.

    R3-review P0-1: the task-id quarantine directory itself is durable
    truth — ``quarantine_invalid_research`` renames the artifact into
    ``.staging/.invalid/<task_id>/attempt-*.json`` BEFORE any sidecar
    or event write, so a hard kill in that window still leaves the
    bytes reachable from this namespace. Discovery therefore scans
    the task directory (sidecars excluded) AND merges the append-only
    quarantine event log, deduped, order-stable. A sidecar missing
    after the rename gets a minimal backfill — never an orphan.
    """
    quarantine_root = (
        Path(staging_path).parent / INVALID_QUARANTINE_DIRNAME
    )
    refs: list[str] = []
    task_dir = quarantine_root / task_id
    if task_dir.is_dir():
        try:
            entries = sorted(task_dir.iterdir())
        except OSError:
            entries = []
        for entry in entries:
            if not entry.is_file() or entry.name.endswith(".meta.json"):
                continue
            _backfill_missing_quarantine_sidecar(entry, task_id)
            if str(entry) not in refs:
                refs.append(str(entry))
    events = quarantine_root / QUARANTINE_EVENTS_FILENAME
    try:
        lines = events.read_text(encoding="utf-8").splitlines()
    except OSError:
        return refs
    for line in lines:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict) or event.get("task_id") != task_id:
            continue
        artifact = event.get("artifact")
        if (
            isinstance(artifact, str)
            and artifact not in refs
            and Path(artifact).is_file()
        ):
            refs.append(artifact)
    return refs


def quarantine_invalid_research(
    staging_path: str | Path,
    *,
    task_id: str,
    attempt: int,
    effective_model: str,
    error_class: str,
    validation_errors: tuple[str, ...] | list[str] = (),
    schema_version: int | None = None,
    schema_hash: str | None = None,
) -> Path | None:
    """Move an invalid staged artifact aside, NEVER delete it.

    Issue #108 root-cause evidence chain: the specialist DID write the
    artifact, the dispatcher's validation rejected it, and the old
    ``discard_staged_research`` unlink destroyed the evidence. This
    quarantine keeps the original bytes plus a meta sidecar (producer
    identity, error class, validation errors, content hash) under
    ``research/.staging/.invalid/<task_id>/attempt-<N>.json`` so every
    failure is auditable and reusable as a regression fixture
    (#104 data-completeness principles).

    Returns the artifact destination path (ledger ``quarantine_artifact``
    pointer), or ``None`` when there was no staged file — a genuinely
    missing artifact is ``staging_artifact_missing``, NOT a quarantine
    case.
    """
    staging = Path(staging_path)
    if not staging.is_file():
        return None
    task_dir = staging.parent / INVALID_QUARANTINE_DIRNAME / task_id
    task_dir.mkdir(parents=True, exist_ok=True)
    # R1 P0-3: append-only — the same task_id CAN recur across scans
    # (m013 was delegated five times), and two model runs are not
    # byte-identical, so a fixed attempt-N path would overwrite earlier
    # evidence. First occurrence keeps attempt-N.json; collisions get a
    # deterministic next round suffix (r2, r3, ...).
    destination = task_dir / f"attempt-{attempt}.json"
    round_no = 2
    while destination.exists():
        destination = task_dir / f"attempt-{attempt}.r{round_no}.json"
        round_no += 1
    staging.replace(destination)
    meta = {
        "quarantined_at": utc_now_iso(),
        "task_id": task_id,
        "attempt": attempt,
        "effective_model": effective_model or None,
        "error_class": error_class,
        "validation_errors": list(validation_errors),
        "schema_version": schema_version,
        "schema_hash": schema_hash,
        "original_staging_path": str(staging),
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "issue": 108,
    }
    # R5 P0-2: the sidecar name is derived from the SELECTED
    # destination stem so a second occurrence (.r2) gets its own
    # paired metadata — a fixed attempt-N.meta.json would overwrite
    # the first occurrence's provenance while its bytes survive.
    # R3-review P0-1: the artifact is ALREADY moved at this point — a
    # sidecar/event persistence failure must fail closed (never
    # propagate as an unhandled exception out of the caller's
    # ``except ResearchError`` handler): the bytes stay quarantined,
    # the task-id namespace keeps the reference discoverable, and
    # collect_quarantine_artifacts() backfills the missing sidecar.
    try:
        sidecar = destination.with_suffix(".meta.json")
        sidecar.write_text(
            json.dumps(meta, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        # R5 P0-3: crash-durable reference — must be on disk BEFORE any
        # terminal ledger row can exist, covering the crash window
        # between the quarantine move and the terminal record append.
        _append_quarantine_event(
            staging.parent / INVALID_QUARANTINE_DIRNAME,
            {
                "quarantined_at": meta["quarantined_at"],
                "task_id": task_id,
                "attempt": attempt,
                "effective_model": effective_model or None,
                "error_class": error_class,
                "artifact": str(destination),
                "sha256": meta["sha256"],
            },
        )
    except OSError:
        logger.warning(
            "quarantine metadata/event persistence failed for %s "
            "(artifact retained in task namespace)",
            destination,
        )
    return destination


def append_delegation_record(
    record: DelegationRecord, ledger_path: str | Path
) -> Path:
    """Append one record to the durable local JSONL ledger.

    Phase 1 writes a run-local artifact only (never a production DB
    table). The record itself carries the no-secrets assertion.

    Issue #158 P2 review P1-1: the append runs under the same
    process-local ``_JSONL_APPEND_LOCK`` as the quarantine event log
    — under bounded-concurrency dispatch two worker threads append
    ledger rows concurrently and each append must remain a single
    flushed line (no interleave, even on platforms without atomic
    O_APPEND single-write semantics)."""
    path = Path(ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _JSONL_APPEND_LOCK:
        with path.open("a", encoding="utf-8") as ledger:
            ledger.write(record.model_dump_json() + "\n")
    return path


def record_from_mapping(payload: dict[str, object]) -> DelegationRecord:
    """Build a record from a plain mapping (CLI path), fail-closed.

    Unknown keys raise ``ValidationError``; secret-like keys or values
    raise ``ValueError`` before anything is persisted. Both the key and
    the value checks run BEFORE model validation so that the rejection
    message reports only the field name and the secret-like category —
    pydantic's own error text echoes the raw input payload and must
    never reach stderr for the secret case.
    """
    for key in payload:
        if _SECRET_FIELD_NAME_PATTERN.search(str(key)):
            # Never echo the raw key: the key itself may embed secret
            # material (R4 hardening).
            raise ValueError(
                "delegation record refuses secret-like field name (redacted)"
            )
    for key, value in payload.items():
        category = _secret_like_category(
            value, opaque_exempt=key in _OPAQUE_EXEMPT_FIELDS
        )
        if category:
            raise ValueError(
                f"delegation record field '{key}' contains a secret-like "
                f"value (category: {category})"
            )
    return DelegationRecord.model_validate(payload)


def utc_now_iso() -> str:
    """UTC timestamp helper for started_at/finished_at fields."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def parse_ledger(ledger_path: str | Path) -> list[DelegationRecord]:
    """Read a ledger back (diagnostics/tests only)."""
    records: list[DelegationRecord] = []
    for line in Path(ledger_path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(DelegationRecord.model_validate(json.loads(line)))
    return records


# ── Phase 2 (issue #77): hindsight attribution delegation ──────────────

#: Root for hindsight delegation artifacts (durable, git-ignored).
HINDSIGHT_GAPS_DIRNAME = "hindsight-gaps"
HINDSIGHT_STAGING_DIRNAME = ".staging"
HINDSIGHT_ATTRIBUTIONS_DIRNAME = "attributions"

#: Attribution classes (daily-review.md 3a variance-vs-gap taxonomy).
HINDSIGHT_ATTRIBUTION_CLASSES = frozenset(
    {
        "research_gap",
        "execution_of_known_risk",
        "match_variance",
        "post_decision_information",
    }
)

#: Required structured post-match evidence fields (daily-review.md 3a).
_HINDSIGHT_EVIDENCE_REQUIRED_FIELDS = (
    "post_match_claim",
    "post_match_source_url",
    "post_match_source_name",
    "post_match_source_type",
    "post_match_published_at",
    "reliability_note",
)

_HINDSIGHT_EVIDENCE_SOURCE_TYPES = frozenset(
    {
        "official_club",
        "coach_presser",
        "player_interview",
        "official_match_report",
        "professional_media",
        "beat_reporter",
        "tactical_analysis",
        "match_data",
    }
)

#: Fields required for a research_gap claim to be eligible for the
#: must-check register (anti-leakage: pre-match signal must be proven
#: published before decision_cutoff_at). The candidate must also carry
#: the linked post_match_claim and an original_evidence_ref so the full
#: claim -> backsearch -> evidence-diff chain is deterministic (R1 P1-4).
_HINDSIGHT_BACKSEARCH_FIELDS = (
    "post_match_claim",
    "pre_match_source_url",
    "pre_match_published_at",
    "decision_cutoff_at",
    "evidence_diff_class",
    "original_evidence_ref",
)

#: Register-eligible diff classes only (R2 taxonomy hole): `观察` is
#: post-mortem-only and may never found a must-check register item.
HINDSIGHT_REGISTER_DIFF_CLASSES = frozenset(
    {
        "未查",
        "被淹没",
        "源质量",
    }
)


class HindsightValidationError(ValueError):
    """Deterministic validation of a staged hindsight artifact failed."""


def hindsight_gaps_root(data_dir: str | Path) -> Path:
    return Path(data_dir) / HINDSIGHT_GAPS_DIRNAME


def hindsight_staging_path(data_dir: str | Path, market_id: str) -> Path:
    """Staging path for one wrong-market hindsight attribution task.

    ``data/hindsight-gaps/.staging/<market_id>.json`` — invisible to the
    pending/resume checkpoint semantics of ``state.json``; only a
    validated+promoted attribution counts as analyzed.

    ``market_id`` must be a clean single path component (same discipline
    as ``t2_staging_path`` / ``evolution_staging_path``): a ``../`` in the
    id is a path-traversal escape out of the staging zone (review #341
    P1-2), so it raises ``ValueError`` instead of composing a path.
    """
    _require_clean_component(market_id, "market_id")
    return (
        hindsight_gaps_root(data_dir)
        / HINDSIGHT_STAGING_DIRNAME
        / f"{market_id}.json"
    )


def hindsight_authoritative_path(data_dir: str | Path, market_id: str) -> Path:
    """Authoritative path for a promoted hindsight attribution.

    Same clean-component discipline as :func:`hindsight_staging_path`
    (review #341 P1-2): ``market_id`` traversal raises ``ValueError``.
    """
    _require_clean_component(market_id, "market_id")
    return (
        hindsight_gaps_root(data_dir)
        / HINDSIGHT_ATTRIBUTIONS_DIRNAME
        / f"{market_id}.json"
    )


def hindsight_ledger_path(data_dir: str | Path, review_date: str) -> Path:
    """Deterministic daily delegation ledger path for hindsight tasks.

    ``data/hindsight-gaps/delegations-<YYYY-MM-DD>.jsonl`` — one file per
    review date; append-only attempt ledger (one row per delegation
    attempt, task_id disambiguates retries), NOT idempotent append
    (R2 P1-2: an attempt ledger must not silently dedupe).
    ``review_date`` must match ``YYYY-MM-DD``.
    """
    try:
        parsed_date = date.fromisoformat(review_date)
    except ValueError as exc:
        raise ValueError(
            "review_date must be a real calendar date in YYYY-MM-DD form"
        ) from exc
    if parsed_date.isoformat() != review_date:
        raise ValueError(
            "review_date must be a real calendar date in YYYY-MM-DD form"
        )
    return hindsight_gaps_root(data_dir) / f"delegations-{review_date}.jsonl"


#: Canonical hindsight task_id format (R3 ledger identity):
#: ``<YYYY-MM-DD>-hindsight-<market_id>-a<attempt>`` — the attempt
#: suffix makes retry rows uniquely identifiable in the append-only
#: attempt ledger.
HINDSIGHT_TASK_ID_PATTERN = (
    r"(?P<date>\d{4}-\d{2}-\d{2})"
    r"-hindsight-(?P<market_id>[^/\s]+)"
    r"-a(?P<attempt>[1-9]\d*)"
)


def hindsight_task_id(review_date: str, market_id: str, attempt: int) -> str:
    """Build a canonical hindsight task_id with explicit attempt."""
    if attempt < 1:
        raise ValueError("attempt must be >= 1")
    # validate date through the ledger path helper (same rule)
    hindsight_ledger_path(".", review_date)
    return f"{review_date}-hindsight-{market_id}-a{attempt}"


def validate_hindsight_task_identity(
    *, task_id: str, phase: str, subject_id: str, review_date: str
) -> None:
    """Deterministic cross-check for --hindsight-date CLI mode (R3).

    The record must be a hindsight_attribution task whose task_id date
    matches the ledger date, whose subject_id equals the market_id in
    the task_id, and whose attempt suffix is a positive integer.
    """
    if phase != "hindsight_attribution":
        raise ValueError(
            "hindsight ledger records must have phase=hindsight_attribution"
        )
    match = re.fullmatch(HINDSIGHT_TASK_ID_PATTERN, task_id)
    if match is None:
        raise ValueError(
            "task_id must match <YYYY-MM-DD>-hindsight-<market_id>-a<attempt>"
        )
    # ledger date itself already validated by hindsight_ledger_path
    hindsight_ledger_path(".", review_date)
    if match.group("date") != review_date:
        raise ValueError(
            "task_id date does not match --hindsight-date ledger date"
        )
    if match.group("market_id") != subject_id:
        raise ValueError(
            "task_id market_id does not match subject_id"
        )


def validate_hindsight_attribution(
    staging_path: str | Path, expected_market_id: str
) -> dict[str, object]:
    """Deterministically validate a staged hindsight attribution artifact.

    Enforces the daily-review.md 3a structured contract: market identity,
    attribution class taxonomy, per-claim structured post-match evidence
    with source types, and — for ``research_gap`` claims only — the
    anti-leakage backsearch chain (pre-match source, publish times,
    ``pre_match_published_at <= decision_cutoff_at``, evidence diff
    class). Raises :class:`HindsightValidationError` on any violation;
    never mutates the staging file.
    """
    path = Path(staging_path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise HindsightValidationError(
            f"hindsight artifact is not readable JSON: {type(exc).__name__}"
        ) from exc
    if not isinstance(payload, dict):
        raise HindsightValidationError(
            "hindsight artifact must be a JSON object"
        )

    market_id = payload.get("market_id")
    if market_id != expected_market_id:
        raise HindsightValidationError(
            "hindsight artifact market_id mismatch"
        )

    attribution_class = payload.get("attribution_class")
    if attribution_class not in HINDSIGHT_ATTRIBUTION_CLASSES:
        raise HindsightValidationError(
            "attribution_class not in taxonomy"
        )

    # Only research_gap may register missing signals, and research_gap
    # without any verified gap candidate is contradictory (R1 P1-4).
    candidates = payload.get("missing_signal_candidates", [])
    if attribution_class != "research_gap":
        if candidates:
            raise HindsightValidationError(
                "missing_signal_candidates only allowed for research_gap"
            )
    if attribution_class == "research_gap" and not candidates:
        raise HindsightValidationError(
            "research_gap requires at least one missing_signal_candidate"
        )

    evidence = payload.get("post_match_evidence")
    if not isinstance(evidence, list) or not evidence:
        raise HindsightValidationError(
            "post_match_evidence must be a non-empty list"
        )
    for index, item in enumerate(evidence):
        if not isinstance(item, dict):
            raise HindsightValidationError(
                f"post_match_evidence[{index}] must be an object"
            )
        for field in _HINDSIGHT_EVIDENCE_REQUIRED_FIELDS:
            value = item.get(field)
            if not isinstance(value, str) or not value.strip():
                raise HindsightValidationError(
                    f"post_match_evidence[{index}] missing '{field}'"
                )
        source_type = item.get("post_match_source_type")
        if source_type not in _HINDSIGHT_EVIDENCE_SOURCE_TYPES:
            raise HindsightValidationError(
                f"post_match_evidence[{index}] source_type invalid"
            )
        published = _parse_iso_or_none(item.get("post_match_published_at"))
        if published is None or published.tzinfo is None:
            raise HindsightValidationError(
                f"post_match_evidence[{index}] post_match_published_at must "
                "be a parseable timezone-aware timestamp"
            )

    # research_gap candidates must carry the full anti-leakage backsearch
    # chain per claim; the linked post_match_claim must exist in evidence.
    register_items = candidates
    evidence_claims = {
        item.get("post_match_claim") for item in evidence
    }
    for index, item in enumerate(register_items):
        if not isinstance(item, dict):
            raise HindsightValidationError(
                f"missing_signal_candidates[{index}] must be an object"
            )
        # Issue #316 one-shot compat: early daily-review LLM runs named
        # the linked claim field ``linked_post_match_claim`` instead of
        # the canonical ``post_match_claim``. Read-time fallback for
        # validation only — the staging file is never rewritten here.
        # Semantics (intentional): the fallback fires whenever the
        # canonical value is absent OR blank — a blank canonical claim
        # carries no signal, so an empty string must not block recovery
        # of a well-formed legacy value.
        claim_value = item.get("post_match_claim")
        if not (isinstance(claim_value, str) and claim_value.strip()):
            legacy_value = item.get("linked_post_match_claim")
            if isinstance(legacy_value, str) and legacy_value.strip():
                claim_value = legacy_value
        for field in _HINDSIGHT_BACKSEARCH_FIELDS:
            value = (
                claim_value if field == "post_match_claim" else item.get(field)
            )
            if not isinstance(value, str) or not value.strip():
                raise HindsightValidationError(
                    f"missing_signal_candidates[{index}] missing '{field}'"
                )
        if (
            item.get("evidence_diff_class")
            not in HINDSIGHT_REGISTER_DIFF_CLASSES
        ):
            raise HindsightValidationError(
                f"missing_signal_candidates[{index}] evidence_diff_class "
                "must be one of 未查/被淹没/源质量 (观察 is post-mortem-only "
                "and may not enter the register)"
            )
        if claim_value not in evidence_claims:
            raise HindsightValidationError(
                f"missing_signal_candidates[{index}] post_match_claim "
                "not found in post_match_evidence (chain broken)"
            )
        cutoff = _parse_iso_or_none(item.get("decision_cutoff_at"))
        published = _parse_iso_or_none(item.get("pre_match_published_at"))
        if cutoff is None or published is None:
            raise HindsightValidationError(
                f"missing_signal_candidates[{index}] timestamps unparseable"
            )
        if cutoff.tzinfo is None or published.tzinfo is None:
            raise HindsightValidationError(
                f"missing_signal_candidates[{index}] timestamps must be "
                "timezone-aware (naive input rejected, fail closed)"
            )
        if published > cutoff:
            raise HindsightValidationError(
                f"missing_signal_candidates[{index}] pre_match_published_at "
                "is after decision_cutoff_at (hindsight leakage, fail closed)"
            )
    return payload


def await_hindsight_staging(
    staging_path: str | Path,
    timeout_seconds: float = 0.0,
    poll_interval_seconds: float = 2.0,
) -> dict[str, object]:
    """Bounded wait for a specialist staging file to appear (#341).

    The 21:00 review cron previously had no escape hatch while waiting
    for a specialist sub-session: when the staging artifact landed in the
    sandbox instead of the repo, the orchestration layer waited until the
    whole 1200s run budget burned out. This helper enforces the repair
    contract: the wait itself is bounded by ``timeout_seconds`` (default 0
    = single existence check, never blocks) and the caller is always
    returned an honest state to bail out with.

    Never raises for a missing file — absence is a reportable state
    (``staging_exists: False``), not an exception.
    """
    path = Path(staging_path)
    started = time.monotonic()
    deadline = started + max(0.0, timeout_seconds)
    while True:
        # honest elapsed-time reporting (review #341 P3-1): measure from
        # loop entry, never hard-code — the hit-after-wait branch used to
        # report a fictional ``waited_seconds: 0.0``.
        elapsed = time.monotonic() - started
        if path.is_file():
            return {
                "staging_exists": True,
                "staging_path": str(path),
                "waited_seconds": round(elapsed, 1),
            }
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return {
                "staging_exists": False,
                "staging_path": str(path),
                "waited_seconds": round(max(0.0, elapsed), 1),
            }
        time.sleep(min(poll_interval_seconds, remaining))


def hindsight_staging_timestamp_precheck(
    staging_path: str | Path,
) -> dict[str, object]:
    """Issue #383 — tz-aware timestamp precheck for a staged hindsight
    artifact (spawn-completion-time interception).

    Two production incidents (10/05 #333 line, 10/11 market 4319490)
    shipped ``post_match_evidence[].post_match_published_at`` as a
    date-only string (``"2026-09-20"``). The staging passed the
    existence check, the run spent its full await budget, and only
    ``promote`` — via :func:`validate_hindsight_attribution` — rejected
    the artifact with exit 4. This precheck moves that specific failure
    class to the earliest deterministic observation point (the
    ``check`` subcommand right after spawn completion) without weakening
    the fail-closed promote-side validation, which remains the single
    authority.

    Checks ONLY timestamp tz-awareness (a cheap subset of the full
    contract) on:

    - ``post_match_evidence[].post_match_published_at``
    - ``missing_signal_candidates[].pre_match_published_at``
    - ``missing_signal_candidates[].decision_cutoff_at``

    Never raises: unreadable/mid-write JSON is reported as
    ``{"ok": False, "errors": [...], "readable": False}`` so the
    ``check`` command stays an honest always-terminating state probe
    (#341). Missing candidates list is fine (only research_gap needs
    one) and is not an error here — full validation stays at promote.
    """
    path = Path(staging_path)
    errors: list[str] = []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        return {
            "ok": False,
            "readable": False,
            "errors": [
                "staging JSON not readable yet "
                f"({type(exc).__name__}); precheck deferred to promote"
            ],
        }
    if not isinstance(payload, dict):
        return {
            "ok": False,
            "readable": True,
            "errors": ["staging artifact is not a JSON object"],
        }

    def _require_tz_aware(
        container: object, index: int, field: str, label: str
    ) -> None:
        if not isinstance(container, dict):
            return  # shape errors are promote-side business
        value = container.get(field)
        parsed = _parse_iso_or_none(value)
        if parsed is None or parsed.tzinfo is None:
            errors.append(
                f"{label}[{index}].{field} must be a timezone-aware "
                "ISO-8601 timestamp like 2026-09-20T17:30:00Z or "
                "2026-09-20T17:30:00+02:00 (date-only \"2026-09-20\" and "
                "naive \"2026-09-20T17:30:00\" are rejected); got "
                f"{value!r} (issue #383 precheck)"
            )

    evidence = payload.get("post_match_evidence")
    if isinstance(evidence, list):
        for index, item in enumerate(evidence):
            _require_tz_aware(
                item, index, "post_match_published_at", "post_match_evidence"
            )
    candidates = payload.get("missing_signal_candidates")
    if isinstance(candidates, list):
        for index, item in enumerate(candidates):
            _require_tz_aware(
                item, index, "pre_match_published_at",
                "missing_signal_candidates",
            )
            _require_tz_aware(
                item, index, "decision_cutoff_at", "missing_signal_candidates"
            )
    return {"ok": not errors, "readable": True, "errors": errors}


def hindsight_staging_divergence_report(
    repo_data_dir: str | Path,
    sandbox_roots: list[str | Path] | tuple[str | Path, ...] = (),
) -> dict[str, object]:
    """Deterministic post-hoc diagnosis of sandbox-vs-repo staging drift
    (#341 root cause 3 / promote-miss detection).

    Compares hindsight staging files stranded in specialist sandbox roots
    against the repo hindsight zone and reports, per sandbox root:

    - ``sandbox_stranded``: staging files present in the sandbox whose
      market is neither staged nor promoted in the repo — i.e. work the
      orchestrator can never promote (the 9/20–9/29 forensics pattern:
      the specialist succeeded, the artifact was unreachable).
    - ``already_promoted``: sandbox staging whose market is already
      authoritative in the repo (safe to discard).
    - ``repo_staged_unpromoted``: repo staging files without a matching
      authoritative artifact — candidates for promote or discard.

    Read-only; never mutates anything. Missing roots/dirs are reported
    as empty lists, not errors (a clean environment is a valid state).
    """
    repo_root = hindsight_gaps_root(repo_data_dir)
    repo_staging_dir = repo_root / HINDSIGHT_STAGING_DIRNAME
    repo_authoritative_dir = repo_root / HINDSIGHT_ATTRIBUTIONS_DIRNAME

    def _market_ids(directory: Path) -> set[str]:
        if not directory.is_dir():
            return set()
        return {
            p.name[: -len(".json")]
            for p in directory.glob("*.json")
            if p.name.endswith(".json")
        }

    repo_staged = _market_ids(repo_staging_dir)
    repo_promoted = _market_ids(repo_authoritative_dir)

    per_root: list[dict[str, object]] = []
    total_stranded = 0
    for root in sandbox_roots:
        sandbox_dir = (
            Path(root) / HINDSIGHT_GAPS_DIRNAME / HINDSIGHT_STAGING_DIRNAME
        )
        sandbox_ids = _market_ids(sandbox_dir)
        stranded = sorted(sandbox_ids - repo_staged - repo_promoted)
        already = sorted(sandbox_ids & repo_promoted)
        per_root.append(
            {
                "sandbox_root": str(root),
                "sandbox_staging_dir": str(sandbox_dir),
                "sandbox_staging_exists": sandbox_dir.is_dir(),
                "sandbox_staged_markets": sorted(sandbox_ids),
                "sandbox_stranded": stranded,
                "already_promoted": already,
            }
        )
        total_stranded += len(stranded)

    return {
        "repo_root": str(repo_root),
        "repo_staged_unpromoted": sorted(repo_staged - repo_promoted),
        "repo_promoted_count": len(repo_promoted),
        "sandbox_roots": per_root,
        "sandbox_stranded_total": total_stranded,
    }


def _parse_iso_or_none(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def promote_hindsight_attribution(
    staging_path: str | Path,
    data_dir: str | Path,
    expected_market_id: str,
) -> Path:
    """Validate then atomically promote a hindsight attribution artifact."""
    validate_hindsight_attribution(staging_path, expected_market_id)
    final = hindsight_authoritative_path(data_dir, expected_market_id)
    final.parent.mkdir(parents=True, exist_ok=True)
    os.replace(staging_path, final)
    return final


# ---------------------------------------------------------------------------
# Phase 3 (issue #77): Evolution review — K3 pattern-synthesis delegation.
#
# K3 is a hypothesis generator ONLY. The authoritative evidence snapshot
# comes from the deterministic ``run_evolution_review.py``; the structured
# proposal artifact K3 produces is staged, deterministically validated,
# and atomically promoted. Submission still goes through the unchanged
# ``submit_proposal`` firewall (dry-run → submit); no auto promotion.
# ---------------------------------------------------------------------------

EVOLUTION_DIRNAME = "evolution"
EVOLUTION_STAGING_DIRNAME = ".staging"
EVOLUTION_PROPOSALS_DIRNAME = "k3-proposals"

#: Envelope required fields for a staged K3 evolution artifact (R1 P1-1:
#: the submittable payload must be an exact canonical StrategyProposal —
#: no parallel schema, no drift).
EVOLUTION_ENVELOPE_REQUIRED_FIELDS = (
    "snapshot_id",
    "synthesis",
    "proposal",
)

#: Phase 3 structured synthesis fields (issue #77 §7.4 K3 responsibility).
EVOLUTION_SYNTHESIS_REQUIRED_FIELDS = (
    "persistent_patterns",
    "known_confounders",
    "expected_effect",
)

#: The only authoritative evidence source for a K3 evolution task is the
#: deterministic run_evolution_review.py snapshot (never Agent prose).
EVOLUTION_PROPOSAL_SOURCE = "k3-evolution-specialist"


class EvolutionProposalValidationError(ValueError):
    """Deterministic validation failure for a staged K3 proposal."""


def evolution_staging_path(data_dir: str | Path, snapshot_id: str) -> Path:
    """Staging artifact path for one K3 evolution task.

    ``data/evolution/.staging/<snapshot_id>.json`` — one authoritative
    evidence snapshot = one K3 task (issue #77 §7.4 granularity).
    """
    _require_clean_component(snapshot_id, "snapshot_id")
    return (
        Path(data_dir)
        / EVOLUTION_DIRNAME
        / EVOLUTION_STAGING_DIRNAME
        / f"{snapshot_id}.json"
    )


def evolution_authoritative_path(data_dir: str | Path, snapshot_id: str) -> Path:
    """Authoritative promoted proposal path (valid-only zone)."""
    _require_clean_component(snapshot_id, "snapshot_id")
    return (
        Path(data_dir)
        / EVOLUTION_DIRNAME
        / EVOLUTION_PROPOSALS_DIRNAME
        / f"{snapshot_id}.json"
    )


def evolution_snapshot_path(data_dir: str | Path, snapshot_id: str) -> Path:
    """Immutable evidence snapshot path produced by run_evolution_review."""
    _require_clean_component(snapshot_id, "snapshot_id")
    return (
        Path(data_dir)
        / EVOLUTION_DIRNAME
        / "snapshots"
        / f"{snapshot_id}.json"
    )


#: Snapshot ids are content hashes minted by the deterministic
#: producer: exactly ``evo-`` + 16 lowercase hex chars.
EVOLUTION_SNAPSHOT_ID_PATTERN = r"evo-[0-9a-f]{16}"


def evolution_snapshot_identity(rendered: str) -> str:
    """Deterministic snapshot id for canonical rendered evidence bytes."""
    digest = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    return f"evo-{digest[:16]}"


def persist_evolution_snapshot(
    rendered: str, output_parent: Path
) -> tuple[str, Path]:
    """Mint and persist an immutable evidence snapshot (R1/R2 authority).

    The snapshot id is a pure content hash; identical content always
    yields the same identity. An existing snapshot with different
    content is a collision — fail loudly, never rewrite history. Returns
    ``(snapshot_id, snapshot_path)``.
    """
    output_parent = Path(output_parent)
    snapshot_id = evolution_snapshot_identity(rendered)
    snapshots_dir = output_parent / "snapshots"
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = snapshots_dir / f"{snapshot_id}.json"
    if snapshot_path.exists():
        if snapshot_path.read_text(encoding="utf-8") != rendered:
            raise RuntimeError(
                f"snapshot content collision at {snapshot_path}"
            )
    else:
        snapshot_path.write_text(rendered, encoding="utf-8")
    return snapshot_id, snapshot_path


def validate_evolution_snapshot_binding(
    data_dir: str | Path, snapshot_id: str
) -> tuple[Path, str]:
    """Verify a snapshot id against its immutable artifact content (R2 P1).

    Enforces:
    1. snapshot_id exact pattern ``evo-[0-9a-f]{16}``;
    2. the immutable snapshot file exists;
    3. sha256 of the stored bytes re-derives the SAME id (content-hash
       authority — a same-named file with unrelated content fails closed).

    Returns ``(snapshot_path, digest)`` for downstream binding.
    """
    if not re.fullmatch(EVOLUTION_SNAPSHOT_ID_PATTERN, snapshot_id):
        raise EvolutionProposalValidationError(
            "snapshot_id must match evo-[0-9a-f]{16} (producer-minted "
            "content hash, never invented)"
        )
    snapshot = evolution_snapshot_path(data_dir, snapshot_id)
    if not snapshot.is_file():
        raise EvolutionProposalValidationError(
            f"evidence snapshot {snapshot} does not exist — snapshot_id "
            "must come from run_evolution_review.py output, never invented"
        )
    content = snapshot.read_text(encoding="utf-8")
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    if snapshot_id != f"evo-{digest[:16]}":
        raise EvolutionProposalValidationError(
            "snapshot content does not re-derive the snapshot_id "
            "(content-hash mismatch, fail closed)"
        )
    return snapshot, digest


def _require_clean_component(value: str, name: str) -> None:
    if not value or not re.fullmatch(r"[A-Za-z0-9._-]+", value):
        raise ValueError(f"{name} must be a clean path component")


def validate_evolution_proposal(
    staging_path: str | Path,
    *,
    expected_snapshot_id: str,
    data_dir: str | Path,
) -> dict[str, object]:
    """Deterministic validation for a staged K3 evolution proposal envelope.

    Envelope shape (R1 P1-1)::

        {
          "snapshot_id": "<matches expected>",
          "synthesis": {persistent_patterns, known_confounders, expected_effect},
          "proposal": {exact canonical StrategyProposal fields}
        }

    Fail-closed checks:
    - snapshot binding: expected snapshot must exist as an immutable
      artifact, and the envelope snapshot_id must match it;
    - the inner ``proposal`` must pass the REAL canonical
      ``trader.proposal.StrategyProposal.model_validate()`` (single
      schema authority — no parallel validator drift);
    - ``proposal.source`` must be the K3 evolution specialist marker;
    - structured synthesis fields present (non-empty persistent_patterns
      with descriptions, known_confounders, expected_effect);
    - forbidden envelope keys that would bypass the submit firewall
      (auto_promote/promote/lifecycle/threshold_weaken/skip_validation/force).

    Returns ``{"synthesis": ..., "proposal": StrategyProposal}``.
    """
    from trader.proposal import StrategyProposal

    path = Path(staging_path)
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvolutionProposalValidationError(
            f"staged artifact unreadable/unparseable: {exc}"
        ) from exc
    if not isinstance(envelope, dict):
        raise EvolutionProposalValidationError("staged artifact must be a JSON object")

    for field in EVOLUTION_ENVELOPE_REQUIRED_FIELDS:
        if field not in envelope or envelope[field] in (None, "", [], {}):
            raise EvolutionProposalValidationError(f"missing envelope field: {field}")

    # snapshot identity is producer-minted and content-verified
    snapshot_path, _digest = validate_evolution_snapshot_binding(
        data_dir, expected_snapshot_id
    )
    snapshot_ref = (
        f"data/evolution/snapshots/{expected_snapshot_id}.json"
    )
    if envelope["snapshot_id"] != expected_snapshot_id:
        raise EvolutionProposalValidationError(
            "envelope snapshot_id does not match the delegated evidence "
            "snapshot (task identity broken, fail closed)"
        )

    forbidden = {
        "auto_promote",
        "promote",
        "lifecycle",
        "threshold_weaken",
        "skip_validation",
        "force",
    }
    illegal = forbidden & set(envelope)
    if illegal:
        raise EvolutionProposalValidationError(
            f"forbidden envelope keys (submit firewall cannot be bypassed): "
            f"{sorted(illegal)}"
        )

    synthesis = envelope["synthesis"]
    if not isinstance(synthesis, dict):
        raise EvolutionProposalValidationError("synthesis must be a JSON object")
    for field in EVOLUTION_SYNTHESIS_REQUIRED_FIELDS:
        if field not in synthesis or synthesis[field] in (None, "", [], {}):
            raise EvolutionProposalValidationError(
                f"synthesis missing required field: {field}"
            )
    patterns = synthesis["persistent_patterns"]
    if not isinstance(patterns, list):
        raise EvolutionProposalValidationError(
            "persistent_patterns must be a list"
        )
    for index, pattern in enumerate(patterns):
        if not isinstance(pattern, dict) or not pattern.get("description"):
            raise EvolutionProposalValidationError(
                f"persistent_patterns[{index}] must carry a description"
            )

    proposal_payload = envelope["proposal"]
    if not isinstance(proposal_payload, dict):
        raise EvolutionProposalValidationError("proposal must be a JSON object")
    if proposal_payload.get("source") != EVOLUTION_PROPOSAL_SOURCE:
        raise EvolutionProposalValidationError(
            f"proposal.source must be {EVOLUTION_PROPOSAL_SOURCE!r}"
        )
    # THE canonical schema authority — the submittable payload must be
    # accepted by the real StrategyProposal model (extra="forbid").
    try:
        proposal = StrategyProposal.model_validate(proposal_payload)
    except Exception as exc:
        raise EvolutionProposalValidationError(
            "inner proposal rejected by canonical StrategyProposal schema: "
            f"{exc}"
        ) from exc

    # R2 P1: the submittable proposal must reference the authoritative
    # snapshot it synthesizes (audit chain: proposal → immutable evidence).
    references = list(
        getattr(proposal.evidence, "references", []) or []
    )
    if snapshot_ref not in references:
        raise EvolutionProposalValidationError(
            "proposal.evidence.references must include the authoritative "
            f"snapshot path: {snapshot_ref}"
        )

    return {"synthesis": synthesis, "proposal": proposal}


def promote_evolution_proposal(
    staging_path: str | Path,
    data_dir: str | Path,
    *,
    expected_snapshot_id: str,
) -> Path:
    """Validate then atomically promote a staged K3 proposal.

    The promoted file contains ONLY the canonical StrategyProposal JSON
    (exactly what ``submit_proposal.py`` consumes); the synthesis
    envelope is not written to the submittable artifact. Promotion
    (os.replace-style atomic write via a temp file) never rewrites
    existing snapshots. Validation failure raises — the caller keeps no
    proposal this run (issue #77 §8.4).
    """
    result = validate_evolution_proposal(
        staging_path, expected_snapshot_id=expected_snapshot_id,
        data_dir=data_dir,
    )
    proposal = result["proposal"]
    destination = evolution_authoritative_path(data_dir, expected_snapshot_id)
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(proposal.model_dump(), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp, destination)
    # staging is not a checkpoint: a successful promote consumes staging
    Path(staging_path).unlink(missing_ok=True)
    return destination


#: Canonical evolution task_id format (R1 P2 ledger identity):
#: ``<snapshot_id>-a<attempt>`` — same attempt-suffix convention as
#: hindsight tasks.
EVOLUTION_TASK_ID_SUFFIX = "-a"


def evolution_ledger_path(data_dir: str | Path) -> Path:
    """Deterministic evolution delegation ledger path.

    ``data/evolution/delegations.jsonl`` — append-only attempt ledger;
    the snapshot id in task_id disambiguates tasks, the attempt suffix
    disambiguates retries. Evolution review is not naturally tied to a
    calendar date, so a single ledger file is the stable audit surface.
    """
    return (
        Path(data_dir) / EVOLUTION_DIRNAME / "delegations.jsonl"
    )


def validate_evolution_task_identity(
    *,
    task_id: str,
    phase: str,
    subject_id: str,
    snapshot_id: str,
    data_dir: str | Path,
) -> tuple[Path, str | None]:
    """Deterministic cross-check for --evolution-snapshot CLI mode.

    Returns ``(ledger_path, error)``; error is None when every identity
    rule passes. The snapshot must exist as an immutable artifact (the
    caller cannot invent ids), phase must be evolution_review, subject
    must equal the snapshot id, and task_id must be
    ``<snapshot_id>-a<positive attempt>``.
    """
    if phase != "evolution_review":
        return (
            evolution_ledger_path(data_dir),
            "evolution ledger records must have phase=evolution_review",
        )
    try:
        validate_evolution_snapshot_binding(data_dir, snapshot_id)
    except EvolutionProposalValidationError as exc:
        return evolution_ledger_path(data_dir), str(exc)
    if not re.fullmatch(
        re.escape(snapshot_id) + r"-a[1-9]\d*", task_id
    ):
        return (
            evolution_ledger_path(data_dir),
            "task_id must be <snapshot_id>-a<attempt>",
        )
    if subject_id != snapshot_id:
        return (
            evolution_ledger_path(data_dir),
            "subject_id must equal the evidence snapshot id",
        )
    return evolution_ledger_path(data_dir), None


# ---------------------------------------------------------------------------
# Phase 4 (issue #77 §7.2): T-2 selective K3 escalation.
#
# T-2 stays GLM-default. K3 may only be spawned for ONE material
# ambiguity after the deterministic deadline gate passes. K3 resolves
# the ambiguity only — it never rewrites the whole T-2 research
# artifact, so a native K3→GLM fallback can never produce a second
# authoritative GLM cognition or a double write.
# ---------------------------------------------------------------------------

#: Material ambiguity taxonomy (issue §7.2 — exactly these classes may
#: trigger an escalation; anything else is not escalatable).
T2_AMBIGUITY_CLASSES = frozenset(
    {
        "key_absence_lineup_conflict",  # official/reliable source conflict on key absence/lineup
        "major_late_injury_suspension",  # major late injury or suspension
        "lineup_ambiguity",  # lineup not settled
        "coach_rotation_intent_unclear",  # rotation intent unclear
        "must_check_unconfirmable",  # must-check hit but GLM cannot reliably confirm
        "ranking_veto_source_conflict",  # source conflict that may change ranking/veto
    }
)

#: Decision-authority keys that must NEVER appear anywhere in a T-2
#: resolution artifact (top-level OR nested — recursive scan, R1 P1-3).
_T2_FORBIDDEN_DECISION_KEYS = frozenset(
    {
        "ranking", "veto", "order", "confidence", "decision",
        "approve", "trade", "execute",
    }
)


class T2EscalationError(ValueError):
    """Deterministic failure of the T-2 escalation gate or artifact."""


# ---------------------------------------------------------------------------
# Deterministic ambiguity identity (R1 P1-2)
# ---------------------------------------------------------------------------

def t2_ambiguity_id(
    market_id: str, ambiguity_class: str, question: str
) -> str:
    """Deterministic identity for ONE concrete ambiguity question.

    Hashed from market + taxonomy class + the normalized concrete
    question text, so two different questions under the same class get
    different ids (no same-class scope widening) and the same question
    is stable across attempts/ticks.
    """
    if ambiguity_class not in T2_AMBIGUITY_CLASSES:
        raise T2EscalationError(
            "ambiguity_class not in issue #77 §7.2 taxonomy"
        )
    normalized = " ".join(question.strip().split()).lower()
    if not normalized:
        raise T2EscalationError("ambiguity question must be non-empty")
    digest = hashlib.sha256(
        f"{market_id}|{ambiguity_class}|{normalized}".encode("utf-8")
    ).hexdigest()
    return f"amb-{digest[:16]}"


def t2_staging_path(data_dir: str | Path, market_id: str, ambiguity_id: str) -> Path:
    """Staging path for one T-2 ambiguity-resolution artifact."""
    _require_clean_component(market_id, "market_id")
    _require_clean_component(ambiguity_id, "ambiguity_id")
    return (
        Path(data_dir) / "t2-escalations" / ".staging"
        / market_id / f"{ambiguity_id}.json"
    )


def t2_resolution_path(data_dir: str | Path, market_id: str, ambiguity_id: str) -> Path:
    """Authoritative promoted T-2 ambiguity-resolution path.

    Keyed by ``<market_id>/<ambiguity_id>.json`` — distinct ambiguities
    (and stale artifacts from failed attempts) never overwrite each
    other; the main flow consumes only the exact path returned by
    validation/promotion (R1 P1-2).
    """
    _require_clean_component(market_id, "market_id")
    _require_clean_component(ambiguity_id, "ambiguity_id")
    return (
        Path(data_dir) / "t2-escalations" / "resolutions"
        / market_id / f"{ambiguity_id}.json"
    )


# ---------------------------------------------------------------------------
# Deterministic deadline gate (R1 P1-1)
# ---------------------------------------------------------------------------

#: Post-specialist reserve: after the specialist returns, the
#: orchestrator still needs validate + atomic promote + main-GLM final
#: T-2 decision/checkpoint time inside the SAME tick (R2 P1-2).
T2_POST_RETURN_RESERVE_SECONDS = 120


def t2_escalation_gate(
    *,
    enabled: bool,
    t2_escalation: bool,
    kickoff: datetime,
    now: datetime,
    minimum_window_seconds: int,
    tick_budget_remaining_seconds: float,
    specialist_time_budget_seconds: int = 300,
    post_return_reserve_seconds: int = T2_POST_RETURN_RESERVE_SECONDS,
) -> tuple[bool, str, float]:
    """Deterministic deadline gate for any T-2 K3 escalation spawn.

    The cutoff is AUTHORITATIVE: computed from the durable T-2 job's
    kickoff via the canonical ``trader.automation.t2_usable_until``
    (kickoff − 60s) — never Agent-supplied. The current dispatcher tick
    budget is REQUIRED (no None fail-open) and must accommodate the
    specialist budget PLUS the post-return reserve (validate/promote/
    final-decision), so a spawn can never consume the whole tick.
    Returns ``(allowed, reason, time_budget_seconds)``; failing the gate
    means DO NOT SPAWN: existing T-2 fail-closed / no-trade semantics
    apply.
    """
    from trader.automation import t2_usable_until

    if not enabled or not t2_escalation:
        return False, "t2_escalation disabled (default-off)", 0
    if kickoff.tzinfo is None or now.tzinfo is None:
        raise T2EscalationError("kickoff and now must be timezone-aware")
    if tick_budget_remaining_seconds is None:
        # fail closed: the tick budget is a required input, never optional
        return (
            False,
            "tick budget gate: tick_budget_remaining_seconds is required "
            "(no None fail-open) — DO NOT SPAWN",
            0,
        )
    cutoff = t2_usable_until(kickoff)
    remaining = (cutoff - now).total_seconds()
    required = max(
        minimum_window_seconds,
        specialist_time_budget_seconds + post_return_reserve_seconds,
    )
    if remaining < required:
        return (
            False,
            f"deadline gate: remaining {remaining:.0f}s < required "
            f"{required:.0f}s (minimum window {minimum_window_seconds}s, "
            f"specialist budget {specialist_time_budget_seconds}s) — "
            "DO NOT SPAWN, fail-closed/no-trade semantics apply",
            0,
        )
    tick_needed = specialist_time_budget_seconds + post_return_reserve_seconds
    if tick_budget_remaining_seconds < tick_needed:
        return (
            False,
            f"tick budget gate: remaining {tick_budget_remaining_seconds:.0f}s "
            f"< specialist budget {specialist_time_budget_seconds}s + "
            f"post-return reserve {post_return_reserve_seconds}s — "
            "DO NOT SPAWN",
            0,
        )
    # bounded budget: never outlive the trading window, the tick window
    # (each minus the SAME post-return reserve), or the specialist budget
    budget = int(
        min(
            remaining - post_return_reserve_seconds,
            specialist_time_budget_seconds,
            tick_budget_remaining_seconds - post_return_reserve_seconds,
        )
    )
    if budget <= 0:
        return (
            False,
            "deadline gate: no positive budget after reserves — "
            "DO NOT SPAWN",
            0,
        )
    return True, "gate passed", budget


def t2_consume_gate(
    *, kickoff: datetime, now: datetime
) -> tuple[bool, str]:
    """Re-check BEFORE promote/consume: the resolution must not be
    consumed once the canonical cutoff has passed (R1 P1-1)."""
    from trader.automation import t2_usable_until

    cutoff = t2_usable_until(kickoff)
    if now.tzinfo is None:
        raise T2EscalationError("now must be timezone-aware")
    if now >= cutoff:
        return (
            False,
            "post-cutoff resolution must not be consumed (fail closed)",
        )
    return True, "pre-cutoff"


# ---------------------------------------------------------------------------
# Validation / promotion
# ---------------------------------------------------------------------------

def _reject_nested_decision_keys(node: object, path: str) -> None:
    """Recursive decision-field firewall (R1 P1-3)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _T2_FORBIDDEN_DECISION_KEYS:
                raise T2EscalationError(
                    f"decision-authority key '{key}' at {path or 'root'} "
                    "(decision stays with the main GLM T-2 workflow)"
                )
            _reject_nested_decision_keys(value, f"{path}.{key}" if path else key)
    elif isinstance(node, list):
        for index, item in enumerate(node):
            _reject_nested_decision_keys(item, f"{path}[{index}]")


#: Strict allowlist schema (R2 P1-3): ambiguity evidence ONLY — any
#: field outside these names is rejected (extra="forbid" semantics),
#: so real decision keys (approve_trade/no_trade/veto_reasons/
#: recommendation/...) can never ride along nested or top-level.
class _T2ResolutionSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1)
    published_at: str = Field(min_length=1)
    note: str | None = None


class _T2ResolutionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    sources: list[_T2ResolutionSource] = Field(min_length=1)


class _T2ResolutionEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market_id: str = Field(min_length=1)
    ambiguity_id: str = Field(min_length=1)
    ambiguity_class: str = Field(min_length=1)
    resolved: bool
    resolution: _T2ResolutionBody | None = None

    @model_validator(mode="after")
    def resolution_presence_matches_resolved(self) -> "_T2ResolutionEnvelope":
        if self.resolved and self.resolution is None:
            raise ValueError(
                "resolved=True requires a resolution body"
            )
        if not self.resolved and self.resolution is not None:
            raise ValueError(
                "resolved=False must not carry a resolution (unresolved "
                "artifacts express an open ambiguity only — no partial "
                "evidence can ride along unvalidated)"
            )
        return self


def validate_t2_resolution(
    staging_path: str | Path,
    *,
    expected_market_id: str,
    expected_ambiguity_id: str,
    expected_ambiguity_class: str,
    expected_question: str,
    kickoff: datetime,
) -> dict[str, object]:
    """Deterministic validation for a staged T-2 ambiguity resolution.

    Fail-closed checks:
    - ambiguity_id re-derived from market + class + normalized question
      matches the escalated identity (same-class scope widening fails);
    - ambiguity_class ∈ §7.2 taxonomy and matches the escalated class;
    - ``resolved`` is an explicit boolean; resolved=True requires a
      non-empty resolution.summary + at least one source with url and a
      timezone-aware ``published_at`` that is NOT after the canonical
      cutoff (post-cutoff evidence rejected);
    - NO decision fields anywhere (recursive scan);
    - market_id binding matches the escalated market.
    """
    from trader.automation import t2_usable_until

    if expected_ambiguity_class not in T2_AMBIGUITY_CLASSES:
        raise T2EscalationError(
            "expected_ambiguity_class not in issue #77 §7.2 taxonomy"
        )
    derived = t2_ambiguity_id(
        expected_market_id, expected_ambiguity_class, expected_question
    )
    if derived != expected_ambiguity_id:
        raise T2EscalationError(
            "expected_ambiguity_id does not re-derive from market/class/"
            "question (identity broken, fail closed)"
        )

    path = Path(staging_path)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise T2EscalationError(f"staged resolution unreadable: {exc}") from exc
    if not isinstance(payload, dict):
        raise T2EscalationError("staged resolution must be a JSON object")

    # R2 P1-3: strict allowlist schema — anything outside the contract
    # (including real decision keys like approve_trade/no_trade) fails
    # closed BEFORE identity checks.
    try:
        _T2ResolutionEnvelope.model_validate(payload)
    except Exception as exc:
        raise T2EscalationError(
            "resolution envelope rejected by strict allowlist schema "
            "(extra fields / decision-shaped extras forbidden): "
            f"{getattr(exc, 'title', exc)}"
        ) from exc

    if payload.get("market_id") != expected_market_id:
        raise T2EscalationError(
            "market_id does not match the escalated market (fail closed)"
        )
    if payload.get("ambiguity_id") != expected_ambiguity_id:
        raise T2EscalationError(
            "ambiguity_id does not match the escalated ambiguity (fail closed)"
        )

    ambiguity = payload.get("ambiguity_class")
    if ambiguity not in T2_AMBIGUITY_CLASSES:
        raise T2EscalationError(
            "ambiguity_class not in issue #77 §7.2 taxonomy"
        )
    if ambiguity != expected_ambiguity_class:
        raise T2EscalationError(
            "ambiguity_class differs from the escalated class (scope widening)"
        )

    if not isinstance(payload.get("resolved"), bool):
        raise T2EscalationError("resolved must be an explicit boolean")

    _reject_nested_decision_keys(payload, "")

    cutoff = t2_usable_until(kickoff)
    if payload["resolved"]:
        resolution = payload.get("resolution")
        if not isinstance(resolution, dict):
            raise T2EscalationError(
                "resolved=True requires a structured resolution object"
            )
        summary = resolution.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            raise T2EscalationError(
                "resolved=True requires a non-empty resolution.summary"
            )
        sources = resolution.get("sources")
        if not isinstance(sources, list) or not sources:
            raise T2EscalationError(
                "resolution must cite at least one source"
            )
        for index, source in enumerate(sources):
            if not isinstance(source, dict) or not source.get("url"):
                raise T2EscalationError(
                    f"resolution.sources[{index}] must carry a url"
                )
            ts = _parse_iso_or_none(source.get("published_at"))
            if ts is None or ts.tzinfo is None:
                raise T2EscalationError(
                    f"resolution.sources[{index}] published_at must be "
                    "timezone-aware"
                )
            if ts > cutoff:
                raise T2EscalationError(
                    f"resolution.sources[{index}] published_at is after "
                    "the canonical cutoff (post-cutoff evidence rejected)"
                )
    return payload


def promote_t2_resolution(
    staging_path: str | Path,
    data_dir: str | Path,
    *,
    expected_market_id: str,
    expected_ambiguity_id: str,
    expected_ambiguity_class: str,
    expected_question: str,
    kickoff: datetime,
    now: datetime,
) -> Path:
    """Validate then atomically promote a T-2 ambiguity resolution.

    Re-checks the consume gate (now < canonical cutoff) BEFORE
    promoting. The promoted artifact is ambiguity-scoped evidence for
    the main T-2 workflow to consume via this exact path; it is NOT a
    T-2 decision artifact. Validation failure raises — the caller
    returns to the main flow and makes the existing fail-closed/no-trade
    decision (issue §8.5).
    """
    ok, reason = t2_consume_gate(kickoff=kickoff, now=now)
    if not ok:
        raise T2EscalationError(reason)
    validate_t2_resolution(
        staging_path,
        expected_market_id=expected_market_id,
        expected_ambiguity_id=expected_ambiguity_id,
        expected_ambiguity_class=expected_ambiguity_class,
        expected_question=expected_question,
        kickoff=kickoff,
    )
    destination = t2_resolution_path(
        data_dir, expected_market_id, expected_ambiguity_id
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(".json.tmp")
    tmp.write_text(Path(staging_path).read_text(encoding="utf-8"))
    os.replace(tmp, destination)
    Path(staging_path).unlink(missing_ok=True)
    return destination


# ---------------------------------------------------------------------------
# Ledger identity (R1 P1-4)
# ---------------------------------------------------------------------------

#: Canonical T-2 escalation task_id:
#: ``<ambiguity_id>-a<attempt>`` — same attempt convention as other phases.
T2_ESCALATION_LEDGER_FILENAME = "delegations.jsonl"


def t2_escalation_ledger_path(data_dir: str | Path) -> Path:
    """Deterministic T-2 escalation delegation ledger path."""
    return Path(data_dir) / "t2-escalations" / T2_ESCALATION_LEDGER_FILENAME


def validate_t2_task_identity(
    *,
    task_id: str,
    phase: str,
    subject_id: str,
    ambiguity_id: str,
    market_id: str,
    expected_workflow_id: str,
    workflow_id: str | None = None,
) -> str | None:
    """Deterministic identity check for --t2-escalation CLI mode.

    Returns an error string, or None when every rule passes:
    phase == t2_escalation; task_id == ``<ambiguity_id>-a<attempt>``
    with positive attempt; subject_id == market_id; the record's
    workflow_id must be present and equal the expected OWNING T-2
    workflow (R2 P1-4 — no None fail-open, no wrong-workflow rows).
    """
    if phase != "t2_escalation":
        return "t2 escalation ledger records must have phase=t2_escalation"
    if not re.fullmatch(
        re.escape(ambiguity_id) + r"-a[1-9]\d*", task_id
    ):
        return "task_id must be <ambiguity_id>-a<attempt>"
    if subject_id != market_id:
        return "subject_id must equal the escalated market_id"
    if not workflow_id or not workflow_id.strip():
        return "workflow_id is required (owning T-2 workflow binding)"
    if workflow_id != expected_workflow_id:
        return "workflow_id does not match the owning T-2 workflow"
    return None
