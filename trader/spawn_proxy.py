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
BRIDGE_GRACE_SECONDS = 60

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


def spawn_outcome_from_bridge_response(payload: dict) -> SpawnOutcome:
    """Map a bridge response to the same SpawnOutcome the CLI path
    produced - identical identity extraction semantics (provider/model
    join, fallback layer, provider-failure classification) so every
    downstream gate (_trustworthy_identity, route guards, sidecar
    capture) behaves unchanged."""
    try:
        returncode = int(payload.get(RESPONSE_RETURN_CODE, 1))
    except (TypeError, ValueError):
        returncode = 1
    if returncode != 0:
        error_text = str(payload.get(RESPONSE_ERROR) or "") or "provider failure"
        raw = payload.get(RESPONSE_RESULT) or ""
        return SpawnOutcome(
            returncode=returncode,
            effective_model="",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=classify_provider_failure(error_text),
            raw_trace=None,
            raw_response=(raw.encode("utf-8", "replace") if raw else None),
        )
    provider = str(payload.get(RESPONSE_RESOLVED_PROVIDER) or "")
    model = str(payload.get(RESPONSE_RESOLVED_MODEL) or "")
    fallback_used = bool(payload.get(RESPONSE_FALLBACK_USED, False))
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
            return spawn_outcome_from_bridge_response(payload)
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
