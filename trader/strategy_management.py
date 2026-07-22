"""Strategy definition listing and lifecycle promotion/retirement.

Lifecycle is owned by ``config.toml``; ``Storage.initialize`` re-syncs the
``strategy_definitions`` table from config on every startup. Promote and retire
therefore edit the config file (preserving comments and unrelated sections),
then re-validate with ``load_config``. The caller is expected to re-register
definitions against storage so the database reflects the change immediately.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_TABLE_HEADER_RE = re.compile(r"^\s*\[\[?strategies\]\]?\s*$")
_ANY_TABLE_RE = re.compile(r"^\s*\[")
_KEY_RE = re.compile(r'^\s*key\s*=\s*"([^"]+)"')
_VERSION_RE = re.compile(r'^\s*version\s*=\s*"([^"]+)"')
_LIFECYCLE_RE = re.compile(r'^(\s*lifecycle\s*=\s*")[^"]*(")')


@dataclass(frozen=True)
class StrategyVersionRow:
    key: str
    version: str
    lifecycle: str
    payload_schema_version: int
    parameters: dict[str, str]
    generated_count: int
    executed_count: int


@dataclass(frozen=True)
class _StrategyBlock:
    key: str
    version: str
    lifecycle: str
    lifecycle_line_index: int


def _parse_strategy_blocks(text: str) -> list[_StrategyBlock]:
    lines = text.splitlines()
    blocks: list[_StrategyBlock] = []
    in_strategies = False
    current: dict[str, Any] | None = None
    for index, line in enumerate(lines):
        if _TABLE_HEADER_RE.match(line) and "[[" in line:
            if current is not None:
                blocks.append(_block_from(current))
            in_strategies = True
            current = {"lifecycle_line_index": None}
            continue
        if _ANY_TABLE_RE.match(line):
            if current is not None:
                blocks.append(_block_from(current))
                current = None
            in_strategies = False
            continue
        if not in_strategies or current is None:
            continue
        key_match = _KEY_RE.match(line)
        if key_match:
            current["key"] = key_match.group(1)
        version_match = _VERSION_RE.match(line)
        if version_match:
            current["version"] = version_match.group(1)
        lifecycle_match = _LIFECYCLE_RE.match(line)
        if lifecycle_match:
            current["lifecycle"] = _extract_lifecycle(line)
            current["lifecycle_line_index"] = index
    if current is not None:
        blocks.append(_block_from(current))
    return [block for block in blocks if block.key and block.version]


def _block_from(current: dict[str, Any]) -> _StrategyBlock:
    return _StrategyBlock(
        key=current.get("key", ""),
        version=current.get("version", ""),
        lifecycle=current.get("lifecycle", ""),
        lifecycle_line_index=current.get(
            "lifecycle_line_index", -1
        ),
    )


def _extract_lifecycle(line: str) -> str:
    match = re.search(r'"([^"]*)"', line)
    return match.group(1) if match else ""


def _require_block(
    blocks: list[_StrategyBlock], key: str, version: str
) -> _StrategyBlock:
    for block in blocks:
        if block.key == key and block.version == version:
            return block
    raise LookupError(
        f"strategy definition not found in config: {key}/{version}"
    )


def _replace_lifecycle(lines: list[str], index: int, new_lifecycle: str) -> None:
    match = _LIFECYCLE_RE.match(lines[index])
    if match is None:
        raise RuntimeError(
            f"lifecycle line missing at index {index}; config may be malformed"
        )
    lines[index] = match.group(1) + new_lifecycle + match.group(2)


def promote_strategy(text: str, key: str, version: str) -> str:
    """Set ``key/version`` live and retire any other live version of the same key.

    Preserves comments, unrelated sections, and parameter lines. The result is
    a full config document that satisfies one-live-per-key validation.
    """
    blocks = _parse_strategy_blocks(text)
    target = _require_block(blocks, key, version)
    lines = text.splitlines()
    if target.lifecycle != "live":
        _replace_lifecycle(lines, target.lifecycle_line_index, "live")
    for block in blocks:
        if (
            block.key == key
            and block.version != version
            and block.lifecycle == "live"
        ):
            _replace_lifecycle(lines, block.lifecycle_line_index, "retired")
    result = "\n".join(lines)
    return result + "\n" if text.endswith("\n") else result


def retire_strategy(text: str, key: str, version: str) -> str:
    """Set ``key/version`` retired. Does not promote any other version."""
    blocks = _parse_strategy_blocks(text)
    target = _require_block(blocks, key, version)
    lines = text.splitlines()
    if target.lifecycle != "retired":
        _replace_lifecycle(lines, target.lifecycle_line_index, "retired")
    result = "\n".join(lines)
    return result + "\n" if text.endswith("\n") else result


def list_strategy_versions(
    config: Any, storage: Any
) -> tuple[StrategyVersionRow, ...]:
    """List configured strategy definitions with generated/executed counts."""
    conn = storage.conn
    rows: list[StrategyVersionRow] = []
    for definition in config.strategies:
        definition_id = conn.execute(
            "SELECT id FROM strategy_definitions WHERE strategy_key = ? "
            "AND version = ?",
            (definition.key, definition.version),
        ).fetchone()
        if definition_id is None:
            rows.append(
                StrategyVersionRow(
                    key=definition.key,
                    version=definition.version,
                    lifecycle=definition.lifecycle.value,
                    payload_schema_version=definition.payload_schema_version,
                    parameters=dict(definition.parameters),
                    generated_count=0,
                    executed_count=0,
                )
            )
            continue
        generated = int(
            conn.execute(
                "SELECT COUNT(*) FROM strategies WHERE strategy_definition_id = ?",
                (definition_id["id"],),
            ).fetchone()[0]
        )
        executed = int(
            conn.execute(
                "SELECT COUNT(*) FROM strategy_results "
                "JOIN strategies ON strategies.id = strategy_results.strategy_id "
                "WHERE strategies.strategy_definition_id = ? "
                "AND strategy_results.execution_status = 'executed'",
                (definition_id["id"],),
            ).fetchone()[0]
        )
        rows.append(
            StrategyVersionRow(
                key=definition.key,
                version=definition.version,
                lifecycle=definition.lifecycle.value,
                payload_schema_version=definition.payload_schema_version,
                parameters=dict(definition.parameters),
                generated_count=generated,
                executed_count=executed,
            )
        )
    return tuple(rows)


__all__ = [
    "StrategyVersionRow",
    "list_strategy_versions",
    "promote_strategy",
    "retire_strategy",
]
