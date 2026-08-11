"""Deterministic shadow strategy materializer.

Consumes a validated proposal and appends a new shadow-only strategy
definition to the config file.  No path in this module can set
lifecycle=live or alter live parameters.

Safety rules enforced:
- only append lifecycle = "shadow"
- never edit live definition parameters
- never retire or promote
- validate full config before write
- atomic write (temp + rename)
- idempotent (same fingerprint → no duplicate)
- at most one active shadow per strategy key
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path

from trader.config import AppConfig, StrategyDefinitionConfig, load_config
from trader.models import StrategyLifecycle
from trader.proposal import (
    ProposalValidationResult,
    ProposalValidationStatus,
    StrategyProposal,
    validate_proposal,
)
from trader.strategy_versions import strategy_code_revision

SHADOW_DIR = Path("data/evolution")
PROPOSALS_DIR = SHADOW_DIR / "proposals"
RECEIPTS_DIR = SHADOW_DIR / "receipts"


class MaterializationStatus(StrEnum):
    CREATED = "created"
    BLOCKED = "blocked"
    INVALID = "invalid"
    DUPLICATE = "duplicate"


@dataclass(frozen=True)
class MaterializationResult:
    status: MaterializationStatus
    proposal_id: str
    fingerprint: str
    message: str
    shadow_version: str | None = None
    receipt_path: str | None = None


def next_minor_version(
    strategy_key: str,
    definitions: Sequence[StrategyDefinitionConfig],
) -> str:
    """Compute the next minor version from the highest released version.

    Example: if highest is 1.1.1 → next is 1.2.0.
    Fails closed if the computed version already exists.
    """
    versions_for_key = [
        d.version for d in definitions if d.key == strategy_key
    ]
    if not versions_for_key:
        raise ValueError(
            f"no existing versions for strategy key '{strategy_key}'"
        )

    parsed = []
    for v in versions_for_key:
        parts = v.split(".")
        parsed.append((int(parts[0]), int(parts[1]), int(parts[2])))
    parsed.sort()
    highest_major, highest_minor, _ = parsed[-1]

    next_version = f"{highest_major}.{highest_minor + 1}.0"

    # Collision check
    if next_version in versions_for_key:
        raise ValueError(
            f"version collision: v{next_version} already exists "
            f"for strategy key '{strategy_key}'"
        )
    return next_version


def _find_live_definition(
    config: AppConfig,
    strategy_key: str,
) -> StrategyDefinitionConfig | None:
    for d in config.strategies:
        if d.key == strategy_key and d.lifecycle is StrategyLifecycle.LIVE:
            return d
    return None


def _has_active_shadow(
    config: AppConfig,
    strategy_key: str,
) -> bool:
    return any(
        d.key == strategy_key and d.lifecycle is StrategyLifecycle.SHADOW
        for d in config.strategies
    )


def _existing_fingerprints(receipts_dir: Path) -> frozenset[str]:
    if not receipts_dir.exists():
        return frozenset()
    fingerprints: set[str] = set()
    for path in receipts_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text())
            fp = data.get("fingerprint")
            if fp:
                fingerprints.add(fp)
        except (json.JSONDecodeError, OSError):
            continue
    return frozenset(fingerprints)


def _resolved_parameters(
    live_def: StrategyDefinitionConfig,
    changes: dict[str, str],
) -> dict[str, str]:
    """Copy live params and apply proposal changes on top."""
    resolved = dict(live_def.parameters)
    resolved.update(changes)
    return resolved


def _serialize_strategy_block(
    definition: StrategyDefinitionConfig,
    indent: str = "",
) -> str:
    """Serialize a single strategy definition to TOML [[strategies]] block."""
    lines = [
        f"{indent}[[strategies]]",
        f'{indent}key = "{definition.key}"',
        f'{indent}version = "{definition.version}"',
        f'{indent}lifecycle = "{definition.lifecycle.value}"',
        f"{indent}payload_schema_version = {definition.payload_schema_version}",
    ]
    params = ", ".join(
        f'{k} = "{v}"' for k, v in definition.parameters.items()
    )
    lines.append(f"{indent}parameters = {{ {params} }}")
    return "\n".join(lines)


def _insert_shadow_into_toml(
    config_text: str,
    shadow_def: StrategyDefinitionConfig,
) -> str:
    """Append a new [[strategies]] block after the last existing one.

    This preserves comments and unrelated sections. We find the last
    [[strategies]] block and insert after it.
    """
    shadow_block = "\n" + _serialize_strategy_block(shadow_def) + "\n"

    # Find all [[strategies]] block positions
    pattern = re.compile(r"^\[\[strategies\]\]", re.MULTILINE)
    matches = list(pattern.finditer(config_text))
    if not matches:
        # No existing strategies — append at end before any trailing whitespace
        return config_text.rstrip() + "\n" + shadow_block

    # Find the end of the last strategies block
    last_match = matches[-1]
    # The block extends until the next section header or EOF
    remaining = config_text[last_match.start():]
    # Find the next section header (single [) that's not [[
    section_pattern = re.compile(r"^\[(?!\[)", re.MULTILINE)
    section_matches = list(section_pattern.finditer(remaining))

    if section_matches:
        insert_pos = last_match.start() + section_matches[0].start()
        return config_text[:insert_pos] + shadow_block + config_text[insert_pos:]
    else:
        # Strategies are at the end of file
        return config_text.rstrip() + "\n" + shadow_block


def _write_audit_receipt(
    receipt_dir: Path,
    *,
    proposal: StrategyProposal,
    fingerprint: str,
    shadow_def: StrategyDefinitionConfig,
    live_def: StrategyDefinitionConfig,
    code_revision: str,
    timestamp: str,
) -> Path:
    """Persist audit artifact for the shadow creation."""
    receipt_dir.mkdir(parents=True, exist_ok=True)

    param_diff = {
        k: {
            "from": live_def.parameters.get(k),
            "to": v,
        }
        for k, v in proposal.changes.items()
    }

    receipt = {
        "proposal_id": proposal.proposal_id,
        "fingerprint": fingerprint,
        "base_strategy": {
            "key": live_def.key,
            "version": live_def.version,
            "lifecycle": live_def.lifecycle.value,
        },
        "shadow_strategy": {
            "key": shadow_def.key,
            "version": shadow_def.version,
            "lifecycle": shadow_def.lifecycle.value,
        },
        "parameter_diff": param_diff,
        "resolved_parameters": dict(shadow_def.parameters),
        "implementation_generation": "bounded_loss_market_consensus_v1_1",
        "code_revision": code_revision,
        "created_at": timestamp,
        "status": "active_shadow",
    }

    filename = f"{proposal.proposal_id}.json"
    path = receipt_dir / filename
    path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return path


def materialize_shadow(
    proposal: StrategyProposal,
    config_path: str | Path = "config.toml",
    *,
    dry_run: bool = False,
    receipts_dir: Path | None = None,
) -> MaterializationResult:
    """Validate proposal and append shadow strategy definition.

    Args:
        proposal: The strategy tuning proposal.
        config_path: Path to the TOML config file.
        dry_run: If True, validate and compute but do not write.
        receipts_dir: Override for audit receipt directory.

    Returns:
        MaterializationResult with status and details.
    """
    config = load_config(config_path)

    # Determine validation inputs
    live_def = _find_live_definition(config, proposal.strategy_key)
    live_definitions = (
        {proposal.strategy_key: live_def} if live_def else {}
    )
    active_shadow = _has_active_shadow(config, proposal.strategy_key)

    if receipts_dir is None:
        receipts_dir = RECEIPTS_DIR
    existing_fps = _existing_fingerprints(receipts_dir)

    # Validate
    result: ProposalValidationResult = validate_proposal(
        proposal,
        live_definitions=live_definitions,
        existing_fingerprints=existing_fps,
        has_active_shadow=active_shadow,
    )

    if not result.is_valid:
        if result.status is ProposalValidationStatus.DUPLICATE:
            return MaterializationResult(
                status=MaterializationStatus.DUPLICATE,
                proposal_id=proposal.proposal_id,
                fingerprint=result.fingerprint,
                message=result.message,
            )
        if result.status is ProposalValidationStatus.ACTIVE_EXPERIMENT_EXISTS:
            return MaterializationResult(
                status=MaterializationStatus.BLOCKED,
                proposal_id=proposal.proposal_id,
                fingerprint=result.fingerprint,
                message=result.message,
            )
        return MaterializationResult(
            status=MaterializationStatus.INVALID,
            proposal_id=proposal.proposal_id,
            fingerprint=result.fingerprint,
            message=result.message,
        )

    assert live_def is not None  # validated above

    # Compute next minor version
    try:
        shadow_version = next_minor_version(
            proposal.strategy_key, config.strategies
        )
    except ValueError as exc:
        return MaterializationResult(
            status=MaterializationStatus.INVALID,
            proposal_id=proposal.proposal_id,
            fingerprint=result.fingerprint,
            message=str(exc),
        )

    # Build shadow definition
    resolved_params = _resolved_parameters(live_def, proposal.changes)
    shadow_def = StrategyDefinitionConfig(
        key=proposal.strategy_key,
        version=shadow_version,
        lifecycle=StrategyLifecycle.SHADOW,
        payload_schema_version=live_def.payload_schema_version,
        parameters=resolved_params,
    )

    # Build the new config text
    config_text = Path(config_path).read_text()
    new_config_text = _insert_shadow_into_toml(config_text, shadow_def)

    # Validate the resulting config before writing
    from trader.config import load_config_from_text

    try:
        new_config = load_config_from_text(new_config_text)
    except Exception as exc:
        return MaterializationResult(
            status=MaterializationStatus.INVALID,
            proposal_id=proposal.proposal_id,
            fingerprint=result.fingerprint,
            message=f"resulting config is invalid: {exc}",
        )

    # Verify the shadow was added correctly
    assert any(
        d.key == shadow_def.key
        and d.version == shadow_def.version
        and d.lifecycle is StrategyLifecycle.SHADOW
        for d in new_config.strategies
    ), "shadow definition not found in resulting config"

    # Verify live definition is unchanged
    new_live = _find_live_definition(new_config, proposal.strategy_key)
    assert new_live is not None, "live definition missing after materialization"
    assert new_live.version == live_def.version, "live version changed"
    assert new_live.parameters == live_def.parameters, "live parameters changed"

    if dry_run:
        return MaterializationResult(
            status=MaterializationStatus.CREATED,
            proposal_id=proposal.proposal_id,
            fingerprint=result.fingerprint,
            message=f"dry-run: shadow v{shadow_version} would be created",
            shadow_version=shadow_version,
        )

    # Atomic write
    config_path_obj = Path(config_path)
    tmp_path = config_path_obj.with_suffix(".toml.tmp")
    tmp_path.write_text(new_config_text)
    tmp_path.replace(config_path_obj)

    # Write audit receipt
    code_revision = strategy_code_revision(
        proposal.strategy_key, shadow_version
    )
    timestamp = datetime.now(timezone.utc).isoformat()
    receipt_path = _write_audit_receipt(
        receipts_dir,
        proposal=proposal,
        fingerprint=result.fingerprint,
        shadow_def=shadow_def,
        live_def=live_def,
        code_revision=code_revision,
        timestamp=timestamp,
    )

    return MaterializationResult(
        status=MaterializationStatus.CREATED,
        proposal_id=proposal.proposal_id,
        fingerprint=result.fingerprint,
        message=f"shadow v{shadow_version} created successfully",
        shadow_version=shadow_version,
        receipt_path=str(receipt_path),
    )
