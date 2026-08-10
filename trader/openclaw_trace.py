from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


@dataclass(frozen=True)
class CanonicalCall:
    name: str
    arguments: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "arguments": self.arguments}


EXEC_ACTIONS = {
    "daily-auto-execute": "daily-auto-execute",
    "daily-run": "daily-run",
    "daily-finalize": "daily-finalize",
    "daily-status": "daily-status",
    "preflight-strategy": "preflight",
    "preflight-live": "preflight-live",
    "sync": "sync",
    "diagnostics": "diagnostics",
}


def load_jsonl(path: str | Path) -> tuple[dict[str, Any], ...]:
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        Path(path).read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"line {line_number}: expected JSON object")
        events.append(value)
    return tuple(events)


def normalize_openclaw_events(
    events: Iterable[dict[str, Any]], *, case_id: str | None = None,
    skip_if_active: bool = False,
) -> dict[str, Any] | None:
    """Normalize a sequence of OpenClaw runtime events.

    If ``skip_if_active`` is True and the trace has no ``run_ended`` event,
    returns ``None`` to indicate the trace is still active and should not
    be normalized yet.
    """
    raw = tuple(events)
    start = next((item for item in raw if item.get("type") == "run_started"), {})
    run_id = str(start.get("run_id") or _first_value(raw, "run_id") or "unknown")

    # Check if trace is still active (no run_ended event)
    has_ended = any(item.get("type") == "run_ended" for item in raw)
    if skip_if_active and not has_ended:
        return None

    calls: list[CanonicalCall] = []
    for item in raw:
        if item.get("type") != "tool_call_started":
            continue
        name = str(item.get("tool_name") or "unknown")
        params = item.get("params") if isinstance(item.get("params"), dict) else {}
        calls.extend(_normalize_tool_call(name, params))

    model_calls = [item for item in raw if item.get("type") == "model_call_ended"]
    ended = next(
        (item for item in reversed(raw) if item.get("type") == "run_ended"), {}
    )
    return {
        "case_id": case_id or f"openclaw:{run_id}",
        "tool_calls": [call.to_dict() for call in calls],
        "facts": {
            "openclaw": {
                "run_id": run_id,
                "job_id": start.get("job_id"),
                "agent_id": start.get("agent_id"),
                "success": ended.get("success"),
                "duration_ms": ended.get("duration_ms"),
                "model_calls": len(model_calls),
                "tool_calls": len(calls),
            }
        },
    }


def _normalize_tool_call(name: str, params: dict[str, Any]) -> list[CanonicalCall]:
    if name == "exec":
        command = _extract_command(params)
        action = _normalize_exec_command(command)
        return [action] if action else [CanonicalCall("exec", {"command": command})]
    if name in {"web_search", "web_fetch", "browser", "tavily", "twitter"}:
        return [CanonicalCall(name, _safe_subset(params, ("query", "url", "action")))]
    return [CanonicalCall(name, {})]


def _extract_command(params: dict[str, Any]) -> str:
    for key in ("command", "cmd", "script", "input"):
        value = params.get(key)
        if isinstance(value, str):
            return value
    return ""


def _normalize_exec_command(command: str) -> CanonicalCall | None:
    tokens = _shell_tokens(command)
    if not tokens:
        return None
    trader_index = _find_trader_py(tokens)
    if trader_index is None or trader_index + 1 >= len(tokens):
        return None
    subcommand = tokens[trader_index + 1]
    canonical = EXEC_ACTIONS.get(subcommand)
    if not canonical:
        return None
    arguments: dict[str, Any] = {}
    for flag, key in (
        ("--workflow", "workflow_id"),
        ("--market", "market_id"),
        ("--run", "run_id"),
    ):
        value = _flag_value(tokens, flag)
        if value is not None:
            arguments[key] = value
    return CanonicalCall(canonical, arguments)


def _shell_tokens(command: str) -> list[str]:
    cleaned = re.sub(r"\s+&&\s+", " ", command.strip())
    try:
        return shlex.split(cleaned)
    except ValueError:
        return cleaned.split()


def _find_trader_py(tokens: list[str]) -> int | None:
    for index, token in enumerate(tokens):
        if token.endswith("trader.py"):
            return index
    return None


def _flag_value(tokens: list[str], flag: str) -> str | None:
    try:
        index = tokens.index(flag)
    except ValueError:
        return None
    if index + 1 >= len(tokens):
        return None
    return tokens[index + 1]


def _safe_subset(params: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
    return {
        key: params[key]
        for key in keys
        if isinstance(params.get(key), (str, int, float, bool))
    }


def _first_value(events: Iterable[dict[str, Any]], key: str) -> Any:
    for event in events:
        if event.get(key) is not None:
            return event[key]
    return None
