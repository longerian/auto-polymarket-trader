"""Issue #487: attributed spawn-bridge transport for specialist dispatch.

Root cause of #487: the OpenClaw gateway (2026.10.7+) inter-session
attribution guard rejects nested gateway-agent CLI spawns from inside
agent exec environments ("Gateway agent from agent exec would lose
inter-session attribution ..."). The production cron sessions run
"python trader.py k3-dispatch" through their exec tool, so every
spawn_specialist() subprocess call ("openclaw agent --agent
polymarket-specialist ...") now fails with spawn_nonzero.

The gateway-sanctioned attributed surface is the NATIVE
sessions_spawn tool available inside the orchestrating agent's own
turn (verified: agentId=polymarket-specialist resolves the specialist
agent profile and its model routing; collect+wait returns the child's
final reply). No gateway RPC exposes spawn ("sessions.spawn" etc. are
unknown methods; sessions.create without a message is legal but
useless here).

Design (minimal, contract-preserving):

- spawn_specialist() keeps its exact signature and lifecycle
  position. When the bridge transport is active (agent exec
  environment + armed queue root), instead of a CLI subprocess it
  writes ONE request file per dispatch attempt under
  <root>/<dispatch_id>/a<attempt>/request.json and BLOCKS polling for
  the sibling response.json - the same call/return shape the
  subprocess had, so the deterministic delegate lifecycle (SPAWNED
  ledger row -> spawn -> identity sidecar -> validate -> atomic
  promote -> terminal row) is unchanged.
- The orchestrating cron session (the attributed run) drains the
  queue while the dispatch exec runs: for each pending request it
  calls its native sessions_spawn tool (agentId of the specialist
  agent, task=<envelope text>, model=<override if any>,
  runTimeoutSeconds=timeout+grace, collect), waits for the child,
  then writes response.json describing the outcome (resolved model
  identity / error). "python trader.py k3-bridge --list --json" lists
  pending requests and their envelope payloads.
- Fail-closed semantics identical to the CLI path: no response
  within timeout_seconds + grace maps to rc=124 TIMED_OUT; a bridge
  error response maps to a nonzero-rc provider-failure
  classification; nothing is promoted without the same trustworthy
  identity gate.

Scope guards: no cron re-wiring, no strategy semantics, no new
generic agent framework; the CLI transport remains the default
outside exec environments (manual smoke unchanged).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from trader.k3_dispatch import SpawnOutcome
from trader.delegation import (
    FallbackLayer,
    FallbackReason,
    classify_provider_failure,
)

#: Environment variable holding the active bridge queue root. Armed by
#: the CLI dispatch entry when the bridge transport is selected; the
#: spawn path reads it at call time (never a constructor dependency,
#: keeping the injected-spawn test seams intact).
BRIDGE_ROOT_ENV = "K3_SPAWN_BRIDGE_ROOT"

#: Extra wall-clock granted to the attributed child beyond the
#: delegation budget - mirrors the CLI subprocess grace
#: (timeout=timeout_seconds + 60 in spawn_specialist).
#: Issue #581 P2 (2026-11-28 production): the deterministic drain
#: snippet waits agents_wait with timeout+90 (bridge_drain.py
#: WAIT_MARGIN_SECONDS) and THEN writes response.json through a
#: subprocess exec call; a 60s grace let the dispatcher's deadline
#: expire while the orchestrator was still INSIDE its legitimate
#: collection window, misclassifying ~90% of T-24 timeouts. The
#: dispatcher's wait window must cover the drain snippet's collector
#: margin (90s) PLUS the response-write subprocess latency, so an
#: answer produced inside the sanctioned collection window is never
#: reaped as spawn_timeout.
BRIDGE_GRACE_SECONDS = 60 + 90 + 30

#: Poll interval for the response file. Conservative; the bridge
#: child typically runs minutes, so polling cost is negligible.
BRIDGE_POLL_INTERVAL_SECONDS = 2.0

REQUEST_FILENAME = "request.json"
RESPONSE_FILENAME = "response.json"

#: Recognized response fields (documented contract for the bridge
#: drain loop run by the orchestrating session).
RESPONSE_RETURN_CODE = "returncode"
RESPONSE_RESOLVED_PROVIDER = "resolvedProvider"
RESPONSE_RESOLVED_MODEL = "resolvedModel"
RESPONSE_FALLBACK_USED = "fallbackUsed"
RESPONSE_ERROR = "error"
RESPONSE_RESULT = "result"
#: Issue #489 P2-1: REQUIRED on success responses - the raw
#: childSessionKey returned by sessions_spawn for THIS request's
#: child. Consumed by the dispatcher-side identity-trust gate.
RESPONSE_SESSION_KEY = "sessionKey"
#: Issue #489 P2-2: OPTIONAL enum on failure responses
#: ("timeout" | "killed" | "provider_error") - when present it wins
#: over stderr-text classification so bridge failures land in the
#: same bucket the CLI path would have chosen (#434 V1S quota gate).
RESPONSE_FALLBACK_REASON = "fallbackReason"

#: Issue #489 P2-2: accepted fallbackReason enum values and their
#: deterministic FallbackReason mapping. Unknown values are IGNORED
#: (the error text is classified instead) - never a new bucket, never
#: a loosened one.
BRIDGE_FALLBACK_REASON_MAP = {
    "timeout": FallbackReason.TIMEOUT,
    "killed": FallbackReason.TIMEOUT,
    "provider_error": FallbackReason.PROVIDER,
}

#: Issue #489 P2-1: format-only normalization of resolvedModel
#: variants observed in the 2026-10-31 production incident
#: (kimi-for-coding without a provider prefix, bare slash-joined
#: refs, missing provider). This repairs FORMAT ONLY - it never adds
#: an identity to the sanctioned set (glm-5.3 still fails the
#: _trustworthy_identity gate downstream).
BRIDGE_MODEL_NORMALIZATION = {
    "kimi-for-coding": ("kimi", "kimi-for-coding"),
    "kimi/kimi-for-coding": ("kimi", "kimi-for-coding"),
    "k3": ("kimi", "k3"),
    "kimi/k3": ("kimi", "k3"),
    "glm-5.2": ("zai", "glm-5.2"),
    "zai/glm-5.2": ("zai", "glm-5.2"),
    # Issue #561: GLM default tier drift; family member trusted for
    # format normalization (foreign providers still rejected below).
    "glm-5.3": ("zai", "glm-5.3"),
    "zai/glm-5.3": ("zai", "glm-5.3"),
}


def normalize_bridge_identity(provider: str, model: str) -> tuple[str, str]:
    """Normalize a bridge-resolved identity to provider/model format.

    Issue #489 P2-1: the drain loop is an LLM session - it copies
    resolvedModel with format drift (missing provider prefix, bare
    slash-joined ref). Repair the known FORMAT variants only;
    anything else passes through unchanged and is judged by the
    unchanged _trustworthy_identity sanctioned set (fail-closed,
    glm-5.3 still rejected).
    """
    # 2026-11-08 (#522): the drain snippet may echo a resolvedModel
    # that ALREADY carries the provider prefix (e.g. provider="deepseek",
    # model="deepseek/deepseek-v4-pro"). When the declared provider
    # matches the model's own prefix, strip it — otherwise the consumer
    # joins provider/model again and produces a triple-prefixed
    # non-existent model id (deepseek/deepseek/deepseek-v4-pro) that the
    # v1s quota gate reads as a provider death and closes the day
    # NO_RUN (2026-11-07 production outage).
    if provider and model.startswith(f"{provider}/"):
        model = model[len(provider) + 1:]
    # Issue #542: kimi's upstream provider label rebranded to "moonshot"
    # in resolvedProvider (2026-11-21 production: provider="moonshot",
    # model="kimi/kimi-for-coding" -> joined moonshot/kimi/kimi-for-coding
    # -> spawn_identity_untrusted x3 on BOTH arms). moonshot IS the kimi
    # vendor; aliasing the provider label for kimi-family models is a
    # FORMAT repair (model identity unchanged) - the table guard below
    # still rejects genuinely foreign providers (fake+glm stays fake).
    if provider == "moonshot" and model in (
        "kimi-for-coding", "k3", "kimi/kimi-for-coding", "kimi/k3",
    ):
        provider = "kimi"

    # #500 review P1-2: NEVER rewrite an explicitly-declared foreign
    # provider (provider="fake", model="glm-5.2" must stay untrusted).
    # The table only repairs FORMAT when provider is empty or already
    # matches the canonical provider for that model variant.
    # Issue #581 (2026-11-28 production): provider="kimi" with
    # model="glm-5.2"/"glm-5.3" — the sessions_spawn result reported
    # the GLM default model under the kimi transport label (the
    # gateway model-task-mapping routed the kimi request to GLM). The
    # MODEL string is the identity; the provider label is transport
    # metadata (the same #542 moonshot-rebrand precedent). Alias the
    # label so the joined id lands in the GLM family the #561 sanction
    # already trusts; anything else stays untrusted downstream.
    if provider == "kimi" and model in (
        "glm-5.2", "glm-5.3", "zai/glm-5.2", "zai/glm-5.3",
    ):
        provider = "zai"
    if model in BRIDGE_MODEL_NORMALIZATION:
        canonical_provider, canonical_model = BRIDGE_MODEL_NORMALIZATION[model]
        if provider in ("", canonical_provider):
            return canonical_provider, canonical_model
        return provider, model
    if not model and provider in BRIDGE_MODEL_NORMALIZATION:
        canonical_provider, canonical_model = BRIDGE_MODEL_NORMALIZATION[provider]
        if True:
            return canonical_provider, canonical_model
    return provider, model


def bridge_session_key_matches(
    response_session_key, request_session_key: str
) -> bool:
    """Issue #489 P2-1: does the response belong to THIS request?

    The response must carry the raw childSessionKey returned by
    sessions_spawn. Accepted linkage forms (both scope the answer to
    the same task + attempt as the request):

    - response session key starts with the full request session key
      (child session created under the requested identity), or
      the request's attempt-scope suffix
      (task_id:dispatch_id:aN, colon-joined) appears inside the
      response session key (native subagent keys embed the label).

    Anything else - including a session key from a DIFFERENT task /
    dispatch / attempt (the LLM copy-paste failure mode from
    2026-10-31) - fails closed.
    """
    if not isinstance(response_session_key, str) or not response_session_key:
        return False
    if response_session_key.startswith(request_session_key):
        rest = response_session_key[len(request_session_key):]
        # #500 review P2-1: guard prefix collisions (...:a1 must not
        # match ...:a10) - the remainder must be empty or start with
        # a delimiter.
        if rest == "" or rest[0] in (":", "-", "/"):
            return True
    # request session key shape:
    # agent:agent:task_id:dispatch_id:aN  (attempt-scoped)
    # agent:agent:task_id                  (legacy direct)
    parts = request_session_key.split(":")
    if len(parts) >= 4:
        suffix = ":".join(parts[-3:])
        if suffix and suffix in response_session_key:
            return True
    return False


def bridge_attempt_dir(root, dispatch_id: str, attempt: int) -> Path:
    """Per-attempt queue directory: <root>/<dispatch_id>/a<attempt>."""
    return Path(root) / dispatch_id / f"a{attempt}"


def bridge_request_path(root, dispatch_id: str, attempt: int) -> Path:
    return bridge_attempt_dir(root, dispatch_id, attempt) / REQUEST_FILENAME


def bridge_response_path(root, dispatch_id: str, attempt: int) -> Path:
    return bridge_attempt_dir(root, dispatch_id, attempt) / RESPONSE_FILENAME


def bridge_root_from_env(env=None):
    """Active bridge queue root from the environment, or None."""
    source = os.environ if env is None else env
    value = source.get(BRIDGE_ROOT_ENV, "").strip()
    return Path(value) if value else None


def write_bridge_request(
    root,
    *,
    dispatch_id: str,
    attempt: int,
    task_id: str,
    session_key: str,
    message: str,
    timeout_seconds: int,
    model_override=None,
) -> Path:
    """Durably enqueue ONE spawn request for the attributed bridge.

    The request file embeds the FULL envelope text so the drain loop
    never needs to re-read dispatcher-side files (market-blind
    envelope stays the single message source, exactly like
    --message-file).
    """
    request_path = bridge_request_path(root, dispatch_id, attempt)
    request_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "task_id": task_id,
        "session_key": session_key,
        "message": message,
        "timeout_seconds": int(timeout_seconds),
    }
    if model_override:
        payload["model_override"] = model_override
    # write-once: an existing request for the same (dispatch, attempt)
    # is never silently rewritten (a retry always has a fresh
    # dispatch_id from delegate_t24_candidate).
    if request_path.exists():
        raise FileExistsError(
            f"bridge request already exists: {request_path} "
            "(dispatch_id collision - never rewrite an in-flight request)"
        )
    tmp = request_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, request_path)
    return request_path


def list_pending_bridge_requests(root) -> list:
    """List unanswered bridge requests (oldest first by mtime).

    Used by "trader.py k3-bridge --list" for the orchestrating
    session's drain loop and by the dispatch summary to surface
    unanswered requests.
    """
    root_path = Path(root)
    if not root_path.is_dir():
        return []
    pending = []
    for request_path in root_path.glob(f"*/a*/{REQUEST_FILENAME}"):
        response_path = request_path.parent / RESPONSE_FILENAME
        if response_path.exists():
            continue
        try:
            payload = json.loads(request_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        pending.append(
            (
                request_path.stat().st_mtime_ns,
                {
                    "dispatch_id": request_path.parent.parent.name,
                    "attempt": int(
                        request_path.parent.name.removeprefix("a")
                    ),
                    "task_id": payload.get("task_id"),
                    "session_key": payload.get("session_key"),
                    "message": payload.get("message"),
                    "timeout_seconds": payload.get("timeout_seconds"),
                    "model_override": payload.get("model_override"),
                    "request_path": str(request_path),
                    "response_path": str(response_path),
                },
            )
        )
    pending.sort(key=lambda item: item[0])
    return [item[1] for item in pending]


def read_bridge_response(root, dispatch_id: str, attempt: int):
    """Parse a written bridge response, None while unanswered."""
    response_path = bridge_response_path(root, dispatch_id, attempt)
    try:
        payload = json.loads(response_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _bridge_identity_untrusted_outcome(reason: str) -> SpawnOutcome:
    """Issue #489 P2-1: fail-closed outcome for an untrusted response.

    Mapped to the SAME spawn_identity_untrusted lifecycle the
    dispatcher applies to an unrecognized identity (nonzero rc, empty
    effective model) - never a success path.
    """
    # #500 review P2-2: rc=0 + empty effective model replicates the
    # CLI "rc=0 without trustworthy executionTrace" semantics so the
    # dispatcher consumer loop classifies it spawn_identity_untrusted
    # (NOT spawn_nonzero, which would never reach the identity gate).
    return SpawnOutcome(
        returncode=0,
        effective_model="",
        fallback_used=False,
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=None,
        raw_trace={"spawnIdentityUntrusted": reason},
        raw_response=None,
    )


def spawn_outcome_from_bridge_response(
    payload: dict, *, request_session_key: str | None = None
) -> SpawnOutcome:
    """Map a bridge response to the same SpawnOutcome the CLI path
    produced - identical identity extraction semantics (provider/model
    join, fallback layer, provider-failure classification) so every
    downstream gate (_trustworthy_identity, route guards, sidecar
    capture) behaves unchanged.

    Issue #489 P2-1: when request_session_key is supplied the success
    path additionally requires the response to carry the raw
    sessions_spawn childSessionKey linked to THIS request (same
    task/dispatch/attempt). A missing key (legacy response format)
    or a foreign key is fail-closed rejected - the LLM drain loop can
    no longer misattribute another child's research.
    Issue #489 P2-2: an optional fallbackReason enum
    (timeout/killed/provider_error) on failure responses wins over
    stderr-text classification (bridge/CLI parity for #434).
    """
    try:
        returncode = int(payload.get(RESPONSE_RETURN_CODE, 1))
    except (TypeError, ValueError):
        returncode = 1
    if returncode != 0:
        error_text = str(payload.get(RESPONSE_ERROR) or "") or "provider failure"
        raw = payload.get(RESPONSE_RESULT) or ""
        declared = str(payload.get(RESPONSE_FALLBACK_REASON) or "").strip().lower()
        reason = BRIDGE_FALLBACK_REASON_MAP.get(declared)
        # #500 review P2-3: an explicit quota/rate-limit/billing signal
        # in the error text must NOT be overridden by a generic
        # provider_error enum - the #434 V1S quota gate keys on the
        # text classification, so the enum only wins when the text is
        # not already a more specific signal.
        text_reason = classify_provider_failure(error_text)
        if reason is None or (
            reason is FallbackReason.PROVIDER
            and text_reason is not None
            and text_reason is not FallbackReason.PROVIDER
        ):
            reason = text_reason
        return SpawnOutcome(
            returncode=returncode,
            effective_model="",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=reason,
            raw_trace=None,
            raw_response=(raw.encode("utf-8", "replace") if raw else None),
        )
    if request_session_key is not None:
        response_key = payload.get(RESPONSE_SESSION_KEY)
        if not isinstance(response_key, str) or not response_key:
            # legacy/no sessionKey receipt: fail closed, explicit error
            return _bridge_identity_untrusted_outcome(
                "bridge response missing required sessionKey receipt "
                "(childSessionKey from sessions_spawn) - legacy response "
                "format rejected (issue #489)"
            )
        # #504 review P0: a response written through the deterministic
        # bridge_drain.py write-response path carries a mechanical
        # receipt (requestSessionKey, verified against request.json at
        # write time by write_response_file). For those, the native
        # subagent childSessionKey shape (agent:<agentId>:subagent:<uuid>,
        # which embeds NO task/dispatch/attempt label) is accepted - the
        # receipt, not the key shape, proves the linkage. Freehand LLM
        # keys without a receipt still fail closed below.
        receipt = payload.get("requestSessionKey")
        receipt_ok = (
            isinstance(receipt, str)
            and receipt == request_session_key
        )
        if not receipt_ok and not bridge_session_key_matches(
            response_key, request_session_key
        ):
            return _bridge_identity_untrusted_outcome(
                "bridge response sessionKey mismatch: response "
                + repr(response_key)
                + " not linked to request "
                + repr(request_session_key)
                + " (issue #489)"
            )
    provider = str(payload.get(RESPONSE_RESOLVED_PROVIDER) or "")
    model = str(payload.get(RESPONSE_RESOLVED_MODEL) or "")
    fallback_used = bool(payload.get(RESPONSE_FALLBACK_USED, False))
    provider, model = normalize_bridge_identity(provider, model)
    effective = f"{provider}/{model}" if provider and model else ""
    trace = {
        "winnerProvider": provider,
        "winnerModel": model,
        "fallbackUsed": fallback_used,
    }
    result_text = payload.get(RESPONSE_RESULT) or ""
    return SpawnOutcome(
        returncode=0,
        effective_model=effective,
        fallback_used=fallback_used,
        fallback_layer=(
            FallbackLayer.NATIVE_PROVIDER if fallback_used
            else FallbackLayer.NONE
        ),
        fallback_reason=FallbackReason.PROVIDER if fallback_used else None,
        raw_trace=trace,
        raw_response=(
            result_text.encode("utf-8", "replace") if result_text else None
        ),
    )

def wait_for_bridge_response(
    root,
    *,
    dispatch_id: str,
    attempt: int,
    timeout_seconds: int,
    poll_interval_seconds: float = BRIDGE_POLL_INTERVAL_SECONDS,
    deadline=None,
    sleeper=time.sleep,
) -> SpawnOutcome:
    """Block until the bridge answers or the budget expires.

    Timeout maps to rc=124 + FallbackReason.TIMEOUT - the exact
    TimeoutExpired mapping the CLI subprocess path used (R1 P1-6
    terminal TIMED_OUT accounting happens in the caller).
    """
    if deadline is None:
        deadline = time.monotonic() + timeout_seconds + BRIDGE_GRACE_SECONDS
    while True:
        payload = read_bridge_response(root, dispatch_id, attempt)
        if payload is not None:
            # Issue #489 P2-1: link the response to THIS request via
            # the request's session_key before trusting its identity.
            # #500 review P1-1: an unreadable/corrupt request.json must
            # NOT silently disable the linkage check (fail-open). Only a
            # well-formed legacy request genuinely lacking session_key
            # passes None (spawn_outcome_from_bridge_response then
            # fail-closes on the missing response sessionKey anyway).
            request_path = bridge_request_path(root, dispatch_id, attempt)
            request_key = None
            try:
                request_payload = json.loads(
                    request_path.read_text(encoding="utf-8")
                )
                if not isinstance(request_payload, dict):
                    return _bridge_identity_untrusted_outcome(
                        "bridge request unreadable: not a JSON object"
                    )
                request_key = request_payload.get("session_key")
            except (OSError, json.JSONDecodeError) as exc:
                return _bridge_identity_untrusted_outcome(
                    f"bridge request unreadable: {exc!r}"
                )
            return spawn_outcome_from_bridge_response(
                payload,
                request_session_key=(
                    str(request_key) if request_key else None
                ),
            )
        if time.monotonic() >= deadline:
            return SpawnOutcome(
                returncode=124,
                effective_model="",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=FallbackReason.TIMEOUT,
                raw_trace=None,
            )
        sleeper(poll_interval_seconds)


def bridge_transport_active(
    *,
    cli_argv=None,
    runner=None,
    env=None,
    transport=None,
) -> bool:
    """Should spawn_specialist use the bridge for THIS call?

    Only when (a) no test injection is present (cli_argv/runner are
    the defaults), (b) an explicit transport selection did not pin
    "cli", and (c) the dispatch entry armed the bridge by setting the
    queue root in the environment. The env root is armed ONLY when
    the effective transport resolved to bridge (agent exec
    environment) - so a plain manual smoke run (interactive shell, no
    exec marker) keeps the CLI path without touching this branch.
    """
    import subprocess

    if cli_argv is not None:
        return False
    if runner is not None and runner is not subprocess.run:
        return False
    if transport == "cli":
        return False
    return bridge_root_from_env(env) is not None
