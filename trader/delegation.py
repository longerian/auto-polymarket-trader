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

- specialist primary is ``kimi/k3`` (provider=kimi, model id=k3). The
  Kimi Coding Plan context ceiling is 262144 tokens — that is a
  deployment constraint, NOT part of the model name; never append
  context-size suffixes to the model id.
- the GLM fallback reuses the current production orchestrator model
  (see ``openclaw/model-task-mapping.md``; fallback is turn-local — the
  next new specialist task starts from the K3 primary again).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Model references (issue #77 amendment: the model id is exactly "k3").
K3_MODEL_REF = "kimi/k3"
# Authoritative GLM fallback ref lives in openclaw/model-task-mapping.md
# (do not guess a different string here; update both together).
GLM_FALLBACK_MODEL_REF = "zai/glm-5.2"
SPECIALIST_AGENT_ID = "polymarket-specialist"
# Kimi Coding Plan context ceiling (tokens). Ceiling, not target.
K3_CONTEXT_LIMIT_TOKENS = 262144

LEDGER_FILE_NAME = "delegations.jsonl"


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
    """Next action decided by the fallback state machine."""

    NONE = "none"  # continue; no fallback needed
    NATIVE_PROVIDER_FAILOVER = "native_provider_failover"
    SEMANTIC_RETRY = "semantic_retry"
    PENDING_FAIL_CLOSED = "pending_fail_closed"


class DelegationOutcome(StrEnum):
    """Input to the fallback state machine (issue amendment §4)."""

    VALID = "valid"
    INVALID_ARTIFACT = "invalid_artifact"
    PROVIDER_FAILURE = "provider_failure"


# Secret-like value patterns. A record whose string fields contain any of
# these is rejected instead of being persisted to the ledger.
_SECRET_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"Bearer[ \t]+[A-Za-z0-9._~+/-]{16,}", re.IGNORECASE),
    re.compile(
        r"(?:api[\s_-]?key|secret|password|passphrase|authorization|token)"
        r"[ \t]*[=:][ \t]*[^\s,;]+",
        re.IGNORECASE,
    ),
    # Long opaque credential-shaped runs (no separators).
    re.compile(r"[A-Za-z0-9+/_=-]{40,}"),
)

_SECRET_FIELD_NAME_PATTERN = re.compile(
    r"(?:api[\s_-]?key|secret|password|passphrase|authorization|token)",
    re.IGNORECASE,
)


def _contains_secret_like(value: object) -> str | None:
    """Return the offending pattern snippet if ``value`` looks secret-like."""
    if not isinstance(value, str):
        return None
    for pattern in _SECRET_VALUE_PATTERNS:
        match = pattern.search(value)
        if match:
            return match.group(0)[:32]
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
    requested_model: str = Field(min_length=1)
    effective_model: str = Field(min_length=1)
    status: DelegationStatus
    fallback_used: bool = False
    fallback_layer: FallbackLayer = FallbackLayer.NONE
    fallback_reason: FallbackReason | None = None
    output_artifact: str | None = None
    validation_result: str | None = None
    error_class: str | None = None
    resume_decision: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    elapsed_seconds: float | None = None

    @model_validator(mode="after")
    def reject_secret_like_content(self) -> DelegationRecord:
        for name, value in self.model_dump().items():
            if _SECRET_FIELD_NAME_PATTERN.search(name):
                raise ValueError(
                    f"delegation record field name '{name}' is secret-like"
                )
            offending = _contains_secret_like(value)
            if offending:
                raise ValueError(
                    "delegation record refuses secret-like content in "
                    f"'{name}': '{offending}...'"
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
    if any(marker in text for marker in ("timeout", "timed out", "deadline exceeded")):
        return FallbackReason.TIMEOUT
    if any(
        marker in text
        for marker in ("401", "403", "unauthorized", "forbidden", "invalid api key")
    ):
        return FallbackReason.AUTH
    return FallbackReason.PROVIDER


def decide_fallback(
    outcome: DelegationOutcome,
    *,
    provider_error: str | Exception | None = None,
    deadline_sufficient: bool = True,
    semantic_retry_available: bool = True,
) -> FallbackDecision:
    """Decide the fallback action per issue amendment §4 state machine.

    State machine (T-24 policy):

    - valid -> continue, no fallback;
    - provider failover-worthy error -> GLM native fallback in the SAME
      specialist task (turn-local; the next new task starts from K3
      again), unless the deadline gate says there is no room for any
      fallback spawn;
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
        if not deadline_sufficient:
            return FallbackDecision(
                action=FallbackAction.PENDING_FAIL_CLOSED,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=classify_provider_failure(
                    provider_error or "provider failure"
                ),
                candidate_advances=False,
            )
        return FallbackDecision(
            action=FallbackAction.NATIVE_PROVIDER_FAILOVER,
            fallback_layer=FallbackLayer.NATIVE_PROVIDER,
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


def append_delegation_record(
    record: DelegationRecord, ledger_path: str | Path
) -> Path:
    """Append one record to the durable local JSONL ledger.

    Phase 1 writes a run-local artifact only (never a production DB
    table). The record itself carries the no-secrets assertion.
    """
    path = Path(ledger_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as ledger:
        ledger.write(record.model_dump_json() + "\n")
    return path


def record_from_mapping(payload: dict[str, object]) -> DelegationRecord:
    """Build a record from a plain mapping (CLI path), fail-closed.

    Unknown keys raise ``ValidationError``; secret-like keys or values
    raise ``ValueError``/``ValidationError`` before anything is persisted.
    The secret-like *key* check runs before model validation so that a
    secret-named extra field is reported as secret-like (not merely as an
    unknown field, whose message would not name the violation).
    """
    for key in payload:
        if _SECRET_FIELD_NAME_PATTERN.search(str(key)):
            raise ValueError(
                f"delegation record refuses secret-like field name: '{key}'"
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
