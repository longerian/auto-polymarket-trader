"""Issue #112 R3 (ChatGPT triage, comment 5452419542): proven mid-session
native provider fallback — runner-side evidence normalization (Option B).

Production incident (post-#113 canary, session
``b67a1257-199a-410a-9890-2b3519d76ef0``): a FRESH dispatch-scoped
specialist session actually started on ``kimi/k3``; K3 then hit a
structured weekly-quota ``permission_error``; the OpenClaw gateway
continued the SAME session on ``zai/glm-5.2``, which produced the final
answer. The top-level ``executionTrace`` still reported
``fallbackUsed=false`` because that flag does not cover MID-SESSION
failover — so the #112 P0-B guard failed closed on evidence that was
incomplete, not wrong.

This module implements the triage-approved Option B: when the
top-level result is ``effective=zai/glm-5.2, fallbackUsed=false``, the
runner resolves the EXACT dispatch/attempt session (via the session-key
→ sessionId index OpenClaw maintains) and inspects ONLY the
machine-readable routing/error metadata in the session event stream to
prove the ordered, same-session chain::

    session/dispatch/attempt identity matches this invocation
      -> model/provider = kimi/k3 (started)
      -> structured Kimi provider error (deterministic FallbackReason)
      -> model/provider switches to zai/glm-5.2
      -> final winner/effective = zai/glm-5.2
      -> no unsanctioned model anywhere in the route

If (and only if) that chain is proven, the SpawnOutcome is normalized
to the TRUTHFUL native fallback identity
(``fallback_used=true, fallback_layer=native_provider,
fallback_reason=<mapped>``) and the existing validation/promote path
proceeds normally. This is Layer A provider fallback — it never
consumes the Layer-B semantic retry budget.

Anything missing / malformed / ambiguous / cross-session / unbound
fails closed (proof is None) — the caller keeps the existing
``spawn_model_route_mismatch`` behavior. The rule is never weakened to
"effective GLM is allowed".

Privacy (triage regression 8): only bounded routing metadata is
extracted (event ids, provider/model ids, stopReason, the structured
error TYPE classification, a file sha256 as the proof hash). Model
message content, reasoning, tool results, and raw errorMessage text are
never ingested or re-persisted.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from trader.delegation import (
    FallbackReason,
    GLM_FALLBACK_MODEL_REF,
    K3_MODEL_REF,
    KIMI_FOR_CODING_MODEL_REF,
)
from trader.provenance import file_sha256

#: Issue #287: the K3-family request target is either the legacy
#: kimi/k3 ref or the production primary since 2026-09-20
#: (kimi/kimi-for-coding). Both count as the K3 leg of the route.
K3_FAMILY_MODEL_REFS = frozenset({K3_MODEL_REF, KIMI_FOR_CODING_MODEL_REF})

#: Production OpenClaw session store for the polymarket-specialist agent.
DEFAULT_SESSIONS_ROOT = (
    Path.home() / ".openclaw" / "agents" / "polymarket-specialist" / "sessions"
)

#: Session index file maintained by the OpenClaw CLI: session-key →
#: session metadata (sessionId, sessionFile, ...).
SESSIONS_INDEX_NAME = "sessions.json"

#: Only the model identities of the sanctioned route may appear in the
#: route (K3 request target, or the single GLM fallback). Anything else
#: (any provider or model id) is an unsanctioned model → fail closed.
SANCTIONED_ROUTE_MODELS = frozenset(
    {*K3_FAMILY_MODEL_REFS, GLM_FALLBACK_MODEL_REF, "kimi", "zai"}
)

#: Structured provider-error type classification → deterministic
#: FallbackReason mapping (triage: quota/rate-limit/auth/provider/
#: timeout as mapped to the existing fallback-reason enum). The
#: production incident is ``permission_error`` carrying the weekly
#: quota-exhaustion message → QUOTA.
_QUOTA_MARKERS = ("quota", "usage limit", "weekly", "7-day", "rate plan")
_RATE_LIMIT_MARKERS = ("rate limit", "rate_limit", "429", "too many requests")
_AUTH_MARKERS = ("authentication", "auth", "permission", "401", "403", "api key")
_TIMEOUT_MARKERS = ("timeout", "timed out", "deadline")

#: Hard cap on the structured error text inspected for classification
#: (bounded metadata — the full provider error payload is never copied).
_ERROR_TEXT_INSPECT_LIMIT = 512


@dataclass(frozen=True)
class NativeFallbackProof:
    """Bounded, machine-readable proof of a proven K3→GLM native
    provider fallback inside ONE session event stream.

    Contains ONLY routing metadata + a proof hash — never model
    message/reasoning content (triage regression 8).
    """

    fallback_reason: FallbackReason
    session_id: str
    session_key: str
    session_file_sha256: str
    error_event_id: str
    error_type: str
    matched_index_key: str = ""

    def to_sidecar_dict(self) -> dict:
        """Bounded sidecar projection (no content, no secrets)."""
        return {
            "proven": True,
            "fallback_layer": "native_provider",
            "fallback_reason": self.fallback_reason.value,
            "session_id": self.session_id,
            "session_key": self.session_key,
            "matched_index_key": self.matched_index_key or self.session_key,
            "session_file_sha256": self.session_file_sha256,
            "error_event_id": self.error_event_id,
            "error_type": self.error_type,
            "note": (
                "bounded routing metadata only; model message content "
                "is never copied (issue #112 R3 regression 8)"
            ),
        }


def classify_provider_error(*, error_type: str = "", error_text: str = "") -> FallbackReason:
    """Deterministic structured-error → FallbackReason mapping.

    Quota markers outrank auth markers because the production shape is
    a ``permission_error`` whose payload is weekly quota exhaustion.
    Unclassifiable structured errors map to PROVIDER (still in the
    existing enum) — never None, never a fabricated reason.
    """
    text = " ".join(
        part for part in (error_type, error_text[:_ERROR_TEXT_INSPECT_LIMIT])
        if part
    ).lower()
    if any(marker in text for marker in _QUOTA_MARKERS):
        return FallbackReason.QUOTA
    if any(marker in text for marker in _RATE_LIMIT_MARKERS):
        return FallbackReason.RATE_LIMIT
    if any(marker in text for marker in _TIMEOUT_MARKERS):
        return FallbackReason.TIMEOUT
    if any(marker in text for marker in _AUTH_MARKERS):
        return FallbackReason.AUTH
    return FallbackReason.PROVIDER


def resolve_session_file(
    session_key: str, sessions_root: str | Path | None = None
) -> tuple[Path, str, str] | None:
    """Resolve the exact session event-stream file for a session key.

    Uses the OpenClaw session index (``sessions.json``); the indexed
    entry must carry BOTH a sessionId and a sessionFile (or at least a
    sessionId the file is derived from), and the file must exist.
    Returns ``(path, indexed_session_id, matched_index_key)`` so the
    caller can require the session stream's in-file ``type=session`` id
    to MATCH the indexed id (R4 P0-1: a stale/inconsistent index must
    fail closed). Any mismatch / missing index / missing file → None.

    Issue #112 (triage comment 5454420399): the runner requests the
    dispatch-scoped key with the run/task id's original case (``...
    20260828T144244Z-t24-...:a1``) while the OpenClaw session index
    stores the same key's task segment lowercased. On an EXACT miss,
    a deterministic case-fold lookup is performed at this boundary
    ONLY: collect index keys whose ``key.casefold()`` equals
    ``session_key.casefold()`` and accept if and only if EXACTLY ONE
    matches (never a lowercased dict — silent-collision overwrite is
    forbidden; zero or multiple matches fail closed). The session id
    itself is NEVER case-folded: the indexed sessionId must still
    exactly equal the in-file session id.
    """
    root = Path(sessions_root) if sessions_root else DEFAULT_SESSIONS_ROOT
    index = root / SESSIONS_INDEX_NAME
    if not index.is_file():
        return None
    try:
        payload = json.loads(index.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(payload, dict):
        return None
    entry = payload.get(session_key)
    matched_index_key = session_key
    if not isinstance(entry, dict):
        # exact miss → deterministic case-fold fallback (issue #112):
        # accept only a UNIQUE case-fold match; 0 or >1 → fail closed.
        folded = session_key.casefold()
        candidates = [
            key for key in payload if isinstance(key, str) and key.casefold() == folded
        ]
        if len(candidates) != 1:
            return None
        matched_index_key = candidates[0]
        entry = payload[matched_index_key]
        if not isinstance(entry, dict):
            return None
    session_id = str(entry.get("sessionId") or "")
    if not session_id:
        # R4 P0-1: an indexed entry without a sessionId cannot bind the
        # exact dispatch key to an unambiguous session → fail closed.
        return None
    session_file = entry.get("sessionFile")
    if session_file:
        path = Path(str(session_file))
    else:
        path = root / f"{session_id}.jsonl"
    if not path.is_file():
        return None
    return path, session_id, matched_index_key


_ROUTING_EVENT_KEYS = frozenset(
    {"type", "id", "provider", "modelId", "customType", "data", "message"}
)
_ROUTING_MESSAGE_KEYS = frozenset(
    {"role", "provider", "model", "stopReason", "errorMessage"}
)


def _project_routing_fields(event: dict) -> dict:
    """Project ONLY routing-relevant fields out of a parsed event
    (R4 non-blocking: message content is never materialized — only
    role/provider/model/stopReason/errorMessage routing metadata)."""
    projected = {
        key: event.get(key) for key in _ROUTING_EVENT_KEYS if key in event
    }
    message = projected.get("message")
    if isinstance(message, dict):
        projected["message"] = {
            key: message.get(key)
            for key in _ROUTING_MESSAGE_KEYS
            if key in message
        }
    data = projected.get("data")
    if isinstance(data, dict):
        projected["data"] = {
            key: data.get(key) for key in ("provider", "modelId") if key in data
        }
    return projected


def _iter_events(session_file: Path):
    """Stream session events; only routing-relevant fields are kept."""
    try:
        with session_file.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    yield _project_routing_fields(event)
    except OSError:
        return


def _event_model_identity(event: dict) -> str | None:
    """Model identity (``provider/model``) a routing event establishes."""
    etype = event.get("type")
    if etype == "model_change":
        provider = str(event.get("provider") or "")
        model_id = str(event.get("modelId") or "")
        if provider and model_id:
            return f"{provider}/{model_id}"
        return None
    if etype == "custom" and event.get("customType") == "model-snapshot":
        data = event.get("data")
        if isinstance(data, dict):
            provider = str(data.get("provider") or "")
            model_id = str(data.get("modelId") or "")
            if provider and model_id:
                return f"{provider}/{model_id}"
            if provider:
                # provider-only routing event: sanctioned iff the
                # provider itself is on the K3/GLM route
                return provider
        return None
    if etype == "message":
        message = event.get("message")
        if isinstance(message, dict) and message.get("role") == "assistant":
            provider = str(message.get("provider") or "")
            model = str(message.get("model") or "")
            if provider and model:
                return f"{provider}/{model}"
        return None
    return None


def prove_native_fallback_chain(
    session_file: Path,
    *,
    session_key: str,
    expected_session_id: str = "",
    matched_index_key: str = "",
) -> NativeFallbackProof | None:
    """Prove the ordered same-session K3→error→GLM fallback chain.

    Chain requirements (all in file order, one event stream):

    1. K3 START: a ``model_change`` to a K3-family ref (``kimi/k3`` or,
       since Issue #287 / 2026-09-20, ``kimi/kimi-for-coding``) AND at
       least one assistant message executed on that ref (K3 actually
       started, not merely requested).
    2. STRUCTURED K3 ERROR: after the K3 start, an assistant message on
       ``kimi/k3`` with ``stopReason == "error"`` and a non-empty
       structured ``errorMessage`` classifiable to a FallbackReason.
    3. SANCTIONED SWITCH: after the error, the route switches to
       ``zai/glm-5.2`` (model_change or model-snapshot to zai/glm-5.2).
    4. FINAL WINNER: the last assistant message is on ``zai/glm-5.2``
       with a terminal (non-error) stopReason — final effective model.
    5. NO UNSANCTIONED MODEL: every route model identity observed
       (model_change, model-snapshot, assistant message) is one of
       ``{kimi/k3, zai/glm-5.2}``.

    Anything missing / out of order / ambiguous → None (fail closed).
    Only bounded routing metadata is returned (never message content).
    """
    events = list(_iter_events(session_file))
    if not events:
        return None

    k3_change_seen = False
    k3_assistant_seen = False
    error_reason: FallbackReason | None = None
    error_event_id = ""
    error_type = ""
    switch_seen = False
    last_assistant: dict | None = None
    session_ids: set[str] = set()

    for event in events:
        if event.get("type") == "session":
            sid = str(event.get("id") or "")
            if sid:
                session_ids.add(sid)

        identity = _event_model_identity(event)
        if identity is not None and identity not in SANCTIONED_ROUTE_MODELS:
            # unsanctioned intermediate/final model anywhere in the
            # route → fail closed (triage regression 5)
            return None

        if (
            event.get("type") == "model_change"
            and identity in K3_FAMILY_MODEL_REFS
        ):
            k3_change_seen = True

        if event.get("type") == "message":
            message = event.get("message")
            if not (isinstance(message, dict) and message.get("role") == "assistant"):
                continue
            last_assistant = message
            if identity in K3_FAMILY_MODEL_REFS:
                k3_assistant_seen = True
                if error_reason is None and message.get("stopReason") == "error":
                    raw_error = message.get("errorMessage")
                    raw_error = str(raw_error) if raw_error else ""
                    if not raw_error:
                        continue
                    parsed_type = ""
                    try:
                        parsed = json.loads(raw_error)
                        if isinstance(parsed, dict):
                            err = parsed.get("error")
                            if isinstance(err, dict):
                                parsed_type = str(err.get("type") or "")
                            elif isinstance(parsed, dict):
                                parsed_type = str(parsed.get("type") or "")
                    except (json.JSONDecodeError, TypeError):
                        parsed_type = ""
                    error_reason = classify_provider_error(
                        error_type=parsed_type, error_text=raw_error
                    )
                    error_event_id = str(event.get("id") or "")
                    error_type = parsed_type or "unstructured"
            elif (
                identity == GLM_FALLBACK_MODEL_REF
                and error_reason is not None
                and not switch_seen
            ):
                # a GLM assistant message after the structured K3 error
                # proves the sanctioned switch took effect
                switch_seen = True

        if (
            error_reason is not None
            and not switch_seen
            and identity == GLM_FALLBACK_MODEL_REF
            and event.get("type") != "message"
        ):
            # a routing event (model_change / model-snapshot) to the
            # sanctioned GLM fallback after the structured K3 error
            switch_seen = True

    if not (k3_change_seen and k3_assistant_seen):
        # no proven K3 start → fail closed (triage regression 2)
        return None
    if error_reason is None or not switch_seen:
        # K3 started but no structured provider error, or no sanctioned
        # GLM switch after it → fail closed (triage regressions 2/3)
        return None
    if last_assistant is None:
        return None
    final_identity = _assistant_identity(last_assistant)
    if final_identity != GLM_FALLBACK_MODEL_REF:
        # final winner is not the sanctioned fallback → fail closed
        return None
    if str(last_assistant.get("stopReason") or "") == "error":
        # the GLM leg itself ended in error → not a produced artifact
        return None
    if len(session_ids) != 1:
        # zero or MULTIPLE conflicting type=session ids → ambiguous
        # session identity → fail closed (R4 P0-1)
        return None
    session_id = next(iter(session_ids))
    if expected_session_id and session_id != expected_session_id:
        # the indexed sessionId does NOT match the session id inside the
        # resolved file → stale/inconsistent index binding → fail
        # closed (R4 P0-1: exact binding is index↔file, not file alone)
        return None
    return NativeFallbackProof(
        fallback_reason=error_reason,
        session_id=session_id,
        session_key=session_key,
        matched_index_key=matched_index_key,
        session_file_sha256=file_sha256(session_file),
        error_event_id=error_event_id,
        error_type=error_type,
    )


def _assistant_identity(message: dict) -> str:
    provider = str(message.get("provider") or "")
    model = str(message.get("model") or "")
    return f"{provider}/{model}" if provider and model else ""


def prove_native_fallback(
    *,
    task_id: str,
    dispatch_id: str,
    attempt: int = 1,
    session_key: str,
    sessions_root: str | Path | None = None,
) -> NativeFallbackProof | None:
    """Resolve the exact session for this invocation identity and prove
    the native fallback chain. Cross-session / unbound evidence → None.

    ``task_id``/``dispatch_id``/``attempt`` are accepted for interface
    clarity and future binding checks; the session-key itself is the
    dispatch-scoped identity (``agent:polymarket-specialist:<task_id>:
    <dispatch-id>:a<attempt>``), and the resolved session file must
    carry a session event whose id matches the indexed sessionId.
    """
    del task_id, dispatch_id, attempt  # binding is via session_key
    resolved = resolve_session_file(session_key, sessions_root)
    if resolved is None:
        return None
    session_file, indexed_session_id, matched_index_key = resolved
    return prove_native_fallback_chain(
        session_file,
        session_key=session_key,
        expected_session_id=indexed_session_id,
        matched_index_key=matched_index_key,
    )
