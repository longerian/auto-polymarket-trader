"""#662 (i658 PR-2): the real ``LLMDecideHook`` for the T-40~T-30 live
micro-decision — a MINUTE-LEVEL single OpenClaw agent call.

Channel choice (aligned with the existing delegation stack): this is
NOT the 17-minute k3 research delegation (no envelope, no staging
output path, no spawn budget). It reuses the lightest deterministic
surface the production stack already trusts — one ``openclaw agent``
CLI invocation per fixture (``trader.k3_dispatch.spawn_specialist``
invokes the identical CLI shape), with a fresh attempt-scoped session
key so every live-gate firing is its own session:

    openclaw agent --agent polymarket-specialist \\
        --session-key agent:polymarket-specialist:live-gate:<fixture>:<at> \\
        --message-file <payload+contract> --json --timeout <seconds>

Contract (frozen in ``trader/football/live_gate.py``): the hook
receives the assembled payload (delta + t24_contingent + t2_revision)
and must return the three-state decision dict. This module's job is
mechanical fidelity, not judgment:

- the prompt carries the PIT discipline (decide ONLY from payload
  facts — no web research, no memory) and puts rotation scale /
  park-the-bus motivation / key absences first (the #658 draw-thesis
  root causes);
- every failure mode — agent-exec environment (the gateway refuses
  nested spawns, #487), CLI nonzero exit, timeout, unparseable reply,
  missing JSON — raises :class:`LiveGateLLMError`, which
  ``run_micro_decision``'s existing handler converts into the honest
  ``system_failure`` abstain. The iron-rule coercion lives in
  ``live_gate.py`` and is NOT re-implemented here.

Cost guard: one call per fixture is structural (one micro decision
per fixture per window firing); the per-WINDOW call budget is enforced
by the window runner (``[live_gate] llm_max_calls_per_window``).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path

#: Default per-call timeout (minute-level; the window budget — not this
#: timeout — is the primary guard against a stuck call chain).
DEFAULT_LLM_TIMEOUT_SECONDS = 120

#: Subprocess kill margin on top of the CLI timeout (mirrors the k3
#: spawn runner's grace).
_SUBPROCESS_GRACE_SECONDS = 30

#: Default OpenClaw agent routing the call.
DEFAULT_LLM_AGENT_ID = "polymarket-specialist"

#: Session-key namespace (attempt identity = fixture + decision
#: instant; every window firing gets its own session).
_SESSION_KEY_PREFIX = "live-gate"

_SESSION_KEY_SAFE_RE = re.compile(r"[^a-z0-9._-]+")

Runner = Callable[..., subprocess.CompletedProcess]


class LiveGateLLMError(RuntimeError):
    """Any LLM-path failure — converted upstream into the honest
    ``system_failure`` abstain, never into a fabricated decision."""


PROMPT_HEADER = """\
You are the T-40~T-30 live micro-decision step of an audited Polymarket
football workflow (#658). A 90-minute win/draw/loss position was already
researched at T-24 (contingent conditions attached), revised at T-2, and
you now make the FINAL pre-kickoff call with the freshly published
official lineups.

POINT-IN-TIME DISCIPLINE (red line): decide ONLY from the facts inside
the JSON payload below. Do NOT browse the web, do NOT run tools, do NOT
rely on your own memory of these clubs, and do NOT invent data. Missing
data is missing — report it in `data_gaps`, never fabricate it.

FIRST-CLASS SIGNALS (the draw thesis this gate exists for — weigh these
above everything else):
1. Rotation scale: how many starters differ from the expected XI /
   how heavily the lined-up XI is rotated (dead-rubber, congested
   schedule, next-match priorities).
2. Park-the-bus motivation: does either side have a structural reason
   to sit deep and play for a point (away-goals logic, title-race
   caution, relegation math, gulf in class away from home)?
3. Key absences: injury/suspension additions vs the T-24 baseline
   (`delta.injuries_diff.added`), especially to the selected outcome's
   attacking/creative core.

DECISION SEMANTICS (iron rules, enforced again in code after you):
- `confirm` — no materially adverse live signal: keep the T-2-revised
  conclusion at full stake.
- `downgrade` — adverse live signal OR data gap (lineups not published,
  missing injuries/weather): keep the T-2-revised conclusion at a
  REDUCED stake. A data gap may NEVER produce an abstain.
- `abstain` — decision-system failure ONLY (malformed payload, missing
  t2_revision). If you abstain, `abstain_ground` MUST be
  "system_failure"; an abstain without that ground is coerced to a
  downgrade downstream.
- Never invent a new probability, a new selection, or a price. Echo
  the T-2 ask in `executed_price_hint` only if you confirm/downgrade
  and the payload carries one.

OUTPUT CONTRACT — reply with EXACTLY ONE JSON object and NOTHING else
(no prose, no code fences):
{"action": "confirm" | "downgrade" | "abstain",
 "reason": "<short, evidence-anchored, cites payload fields>",
 "confidence_delta": <number in [-1, 1]; 0 for a plain confirm>,
 "data_gaps": ["<gap codes you observed, from delta.data_gaps or new>"],
 "executed_price_hint": "<t2_revision.selected_best_ask or null>",
 "abstain_ground": "system_failure"  // omit unless action == "abstain"
}

The decision payload:
"""


def build_llm_prompt(payload: dict) -> str:
    """Frozen prompt: header contract + verbatim payload JSON."""
    return PROMPT_HEADER + json.dumps(payload, sort_keys=True, ensure_ascii=False)


def session_key_for(payload: dict, *, agent_id: str = DEFAULT_LLM_AGENT_ID) -> str:
    """Attempt-scoped session key: one live-gate firing, one session."""
    fixture = str((payload.get("delta") or {}).get("fixture_id") or "unknown")
    decided_at = str((payload.get("delta") or {}).get("decision_at") or "")
    safe_fixture = _SESSION_KEY_SAFE_RE.sub("-", fixture.lower())
    safe_at = _SESSION_KEY_SAFE_RE.sub("-", decided_at.lower()).replace(".", "-")
    return f"agent:{agent_id}:{_SESSION_KEY_PREFIX}:{safe_fixture}:{safe_at}"


def extract_decision_json(text: str) -> dict:
    """Extract the decision JSON object from the agent reply.

    Tolerates the two realities of agent replies — bare JSON, or JSON
    wrapped in prose/code fences — and always returns the LAST balanced
    top-level object (the final answer), or raises
    :class:`LiveGateLLMError`. Semantic validation is NOT done here;
    ``live_gate.run_micro_decision`` owns the contract + coercion.
    """
    stripped = (text or "").strip()
    if not stripped:
        raise LiveGateLLMError("llm reply empty")
    candidate = stripped
    fence = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.DOTALL)
    if fence:
        candidate = fence.group(1).strip()
    try:
        parsed = json.loads(candidate)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        return parsed
    # scan for balanced objects; keep the last one that parses
    last: dict | None = None
    depth = 0
    start = -1
    for index, char in enumerate(stripped):
        if char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    obj = json.loads(stripped[start : index + 1])
                except ValueError:
                    obj = None
                if isinstance(obj, dict):
                    last = obj
                start = -1
    if last is not None:
        return last
    raise LiveGateLLMError("llm reply carries no JSON object")


def _message_file(payload: dict) -> Path:
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".md", prefix="live-gate-llm-", delete=False,
        encoding="utf-8",
    )
    try:
        handle.write(build_llm_prompt(payload))
        handle.flush()
    finally:
        handle.close()
    return Path(handle.name)


def openclaw_llm_decide(
    payload: dict,
    *,
    runner: Runner | None = None,
    cli_argv: list[str] | None = None,
    timeout_seconds: int | None = None,
    agent_id: str = DEFAULT_LLM_AGENT_ID,
) -> dict:
    """The real hook: one ``openclaw agent`` CLI call → decision dict.

    ``runner``/``cli_argv`` are test injection points (same convention
    as ``k3_dispatch.spawn_specialist``); production uses the plain
    ``openclaw`` CLI. Any failure raises :class:`LiveGateLLMError` —
    the caller-facing system-failure abstain path.
    """
    if os.environ.get("OPENCLAW_SHELL", "") == "exec":
        # #487: the gateway refuses nested agent spawns from agent-exec
        # environments — fail fast with the honest error instead of
        # burning a refused subprocess.
        raise LiveGateLLMError(
            "agent-exec environment: nested openclaw agent spawns are "
            "refused (issue #487); run the live-gate window from cron "
            "or a plain shell"
        )
    timeout = int(timeout_seconds or DEFAULT_LLM_TIMEOUT_SECONDS)
    message_path = _message_file(payload)
    argv = cli_argv or ["openclaw"]
    command = [
        *argv,
        "agent",
        "--agent",
        agent_id,
        "--session-key",
        session_key_for(payload, agent_id=agent_id),
        "--message-file",
        str(message_path),
        "--json",
        "--timeout",
        str(timeout),
    ]
    run = runner or subprocess.run
    try:
        completed = run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout + _SUBPROCESS_GRACE_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise LiveGateLLMError(f"llm call timed out after {timeout}s") from exc
    except OSError as exc:
        raise LiveGateLLMError(f"llm cli failed: {exc}") from exc
    finally:
        try:
            message_path.unlink()
        except OSError:
            pass
    if completed.returncode != 0:
        raise LiveGateLLMError(
            f"llm cli exited {completed.returncode}"
        )
    reply = _result_text(completed.stdout)
    if not reply:
        raise LiveGateLLMError("llm cli output carries no result text")
    return extract_decision_json(reply)


def _result_text(stdout: str | None) -> str:
    """The agent reply text from a CLI ``--json`` payload.

    The CLI prints one JSON object whose ``result`` field carries the
    agent's final reply (the same field the spawn-bridge response
    persists). A well-formed envelope without reply text is an explicit
    failure; unparseable output degrades to the raw stdout so the JSON
    scanner can still find a fenced/bare decision object.
    """
    if not stdout:
        return ""
    try:
        parsed = json.loads(stdout)
    except ValueError:
        return stdout.strip()
    if isinstance(parsed, dict):
        result = parsed.get("result")
        if isinstance(result, str) and result.strip():
            return result.strip()
        raise LiveGateLLMError(
            "llm cli envelope carries no result text"
        )
    return stdout.strip()


__all__ = [
    "DEFAULT_LLM_AGENT_ID",
    "DEFAULT_LLM_TIMEOUT_SECONDS",
    "LiveGateLLMError",
    "build_llm_prompt",
    "extract_decision_json",
    "openclaw_llm_decide",
    "session_key_for",
]
