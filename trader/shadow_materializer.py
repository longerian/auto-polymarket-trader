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
- crash-safe transaction with prepared receipts
- inter-process locking prevents concurrent materialization
"""

from __future__ import annotations

import fcntl
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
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
from trader.strategy_versions import (
    ImplementationGeneration,
    resolve_implementation_generation,
    strategy_code_revision,
)

SHADOW_DIR = Path("data/evolution")
PROPOSALS_DIR = SHADOW_DIR / "proposals"
RECEIPTS_DIR = SHADOW_DIR / "receipts"
LOCK_FILE = SHADOW_DIR / "materializer.lock"

_PROPOSAL_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")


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


# ── Parameter validation ─────────────────────────────────────────────────


def _decimal_param(parameters: Mapping[str, str], name: str) -> Decimal:
    raw = parameters.get(name)
    if raw is None:
        raise ValueError(f"{name} parameter is required")
    try:
        return Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{name} must be a decimal, got '{raw}'") from exc


def _positive_int_param(parameters: Mapping[str, str], name: str) -> int:
    raw = parameters.get(name)
    if raw is None:
        raise ValueError(f"{name} parameter is required")
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got '{raw}'") from exc
    if value <= 0:
        raise ValueError(f"{name} must be positive, got {value}")
    return value


def validate_resolved_parameters(
    implementation_generation: str,
    parameters: Mapping[str, str],
) -> None:
    """Validate resolved parameter values for a generation before any write.

    Raises:
        ValueError: If any parameter is malformed or violates invariants.
    """
    gen = ImplementationGeneration(implementation_generation)

    if gen is ImplementationGeneration.LEGACY_COVERAGE:
        threshold = _decimal_param(parameters, "balanced_single_threshold")
        if not Decimal("0") <= threshold <= Decimal("1"):
            raise ValueError(
                "balanced_single_threshold must be between zero and one"
            )
        return

    if gen is ImplementationGeneration.BOUNDED_LOSS_V1_0:
        fraction = _decimal_param(parameters, "max_loss_fraction")
        if not Decimal("0") < fraction < Decimal("1"):
            raise ValueError("max_loss_fraction must be strictly between zero and one")
        return

    # MARKET_CONSENSUS_V1_1
    max_loss = _decimal_param(parameters, "max_loss_fraction")
    if not Decimal("0") < max_loss < Decimal("1"):
        raise ValueError("max_loss_fraction must be strictly between zero and one")

    min_top_prob = _decimal_param(parameters, "minimum_top_probability")
    if not Decimal("0") <= min_top_prob <= Decimal("1"):
        raise ValueError("minimum_top_probability must be between zero and one")

    min_top_gap = _decimal_param(parameters, "minimum_top_gap")
    if not Decimal("0") <= min_top_gap <= Decimal("1"):
        raise ValueError("minimum_top_gap must be between zero and one")

    strong_top_prob = _decimal_param(parameters, "strong_top_probability")
    if not Decimal("0") <= strong_top_prob <= Decimal("1"):
        raise ValueError("strong_top_probability must be between zero and one")

    strong_top_gap = _decimal_param(parameters, "strong_top_gap")
    if not Decimal("0") <= strong_top_gap <= Decimal("1"):
        raise ValueError("strong_top_gap must be between zero and one")

    std_mult = _decimal_param(parameters, "standard_risk_multiplier")
    if not std_mult > 0:
        raise ValueError("standard_risk_multiplier must be positive")

    strong_mult = _decimal_param(parameters, "strong_risk_multiplier")
    if not strong_mult > 0:
        raise ValueError("strong_risk_multiplier must be positive")

    _positive_int_param(parameters, "minimum_evidence_sources")

    # Cross-parameter invariants
    if strong_top_prob < min_top_prob:
        raise ValueError(
            "strong_top_probability must be >= minimum_top_probability"
        )
    if strong_top_gap < min_top_gap:
        raise ValueError(
            "strong_top_gap must be >= minimum_top_gap"
        )
    if strong_mult < std_mult:
        raise ValueError(
            "strong_risk_multiplier must be >= standard_risk_multiplier"
        )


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
    if definition.implementation_generation is not None:
        lines.append(
            f'{indent}implementation_generation = '
            f'"{definition.implementation_generation}"'
        )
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


def _receipt_filename(
    fingerprint: str,
    timestamp: str,
) -> str:
    """Build a safe, deterministic receipt filename.

    Uses fingerprint prefix + sanitized timestamp so that:
    - Path traversal is impossible (no user input in path).
    - Same fingerprint with different timestamps creates distinct files.
    - Immutable completed receipts never get overwritten.
    """
    safe_ts = re.sub(r"[^0-9T:.+-]", "", timestamp)
    return f"{fingerprint[:16]}_{safe_ts}.json"


def _write_audit_receipt(
    receipt_dir: Path,
    *,
    proposal: StrategyProposal,
    fingerprint: str,
    shadow_def: StrategyDefinitionConfig,
    live_def: StrategyDefinitionConfig,
    code_revision: str,
    timestamp: str,
    status: str = "active_shadow",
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

    gen = resolve_implementation_generation(shadow_def)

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
        "implementation_generation": gen.value,
        "code_revision": code_revision,
        "created_at": timestamp,
        "status": status,
    }

    filename = _receipt_filename(fingerprint, timestamp)
    path = receipt_dir / filename
    path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return path


def _write_terminal_receipt(
    receipt_dir: Path,
    *,
    proposal: StrategyProposal,
    fingerprint: str,
    live_def: StrategyDefinitionConfig | None,
    timestamp: str,
    status: str,
    message: str,
) -> Path:
    """Persist a blocked or invalid audit receipt."""
    receipt_dir.mkdir(parents=True, exist_ok=True)

    receipt = {
        "proposal_id": proposal.proposal_id,
        "fingerprint": fingerprint,
        "base_strategy": {
            "key": live_def.key if live_def else proposal.strategy_key,
            "version": live_def.version if live_def else proposal.base_version,
            "lifecycle": live_def.lifecycle.value if live_def else "unknown",
        },
        "created_at": timestamp,
        "status": status,
        "message": message,
    }

    filename = _receipt_filename(fingerprint, timestamp)
    path = receipt_dir / filename
    path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return path


def _recover_prepared_receipts(
    receipts_dir: Path,
    config: AppConfig,
    strategy_key: str,
) -> None:
    """Reconcile any interrupted ``prepared`` receipts.

    If a ``prepared`` receipt exists and the config already contains the
    corresponding shadow, promote the receipt to ``active_shadow``.
    If the shadow is absent (config write did not happen), delete the
    orphaned ``prepared`` receipt so the materializer can retry cleanly.
    """
    if not receipts_dir.exists():
        return
    for path in receipts_dir.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except (json.JSONDecodeError, OSError):
            continue
        if data.get("status") != "prepared":
            continue
        shadow_info = data.get("shadow_strategy", {})
        if shadow_info.get("key") != strategy_key:
            continue
        shadow_version = shadow_info.get("version")
        has_shadow = any(
            d.key == strategy_key
            and d.version == shadow_version
            and d.lifecycle is StrategyLifecycle.SHADOW
            for d in config.strategies
        )
        if has_shadow:
            data["status"] = "active_shadow"
            path.write_text(
                json.dumps(data, indent=2, sort_keys=True) + "\n"
            )
        else:
            path.unlink(missing_ok=True)


def materialize_shadow(
    proposal: StrategyProposal,
    config_path: str | Path = "config.toml",
    *,
    dry_run: bool = False,
    receipts_dir: Path | None = None,
    lock_dir: Path | None = None,
) -> MaterializationResult:
    """Validate proposal and append shadow strategy definition.

    Uses an inter-process lock to prevent concurrent materialization.
    Implements a crash-safe transaction:
    1. Acquire lock
    2. Write ``prepared`` receipt
    3. Atomically replace config
    4. Finalize receipt to ``active_shadow``
    5. Release lock

    Args:
        proposal: The strategy tuning proposal.
        config_path: Path to the TOML config file.
        dry_run: If True, validate and compute but do not write.
        receipts_dir: Override for audit receipt directory.
        lock_dir: Override for lock file directory.

    Returns:
        MaterializationResult with status and details.
    """
    # Validate proposal_id format (Gap 5: safe identifiers)
    if not _PROPOSAL_ID_PATTERN.match(proposal.proposal_id):
        return MaterializationResult(
            status=MaterializationStatus.INVALID,
            proposal_id=proposal.proposal_id,
            fingerprint="",
            message=(
                f"proposal_id '{proposal.proposal_id}' must match "
                f"{_PROPOSAL_ID_PATTERN.pattern}"
            ),
        )

    if receipts_dir is None:
        receipts_dir = RECEIPTS_DIR
    if lock_dir is None:
        lock_dir = SHADOW_DIR

    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / "materializer.lock"

    # Dry-run path: no lock needed (no writes)
    if dry_run:
        return _materialize_shadow_inner(
            proposal,
            Path(config_path),
            dry_run=True,
            receipts_dir=receipts_dir,
        )

    # Acquire inter-process lock for the full transaction
    lock_fd = _acquire_lock(lock_path)
    try:
        return _materialize_shadow_inner(
            proposal,
            Path(config_path),
            dry_run=False,
            receipts_dir=receipts_dir,
        )
    finally:
        _release_lock(lock_fd)


def _acquire_lock(lock_path: Path) -> int:
    """Acquire an exclusive inter-process file lock."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = _open_lock_file(lock_path)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _release_lock(fd: int) -> None:
    """Release the inter-process file lock."""
    import os

    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)


def _open_lock_file(lock_path: Path) -> int:
    """Open lock file, returning raw fd."""
    import os

    flags = os.O_RDWR | os.O_CREAT
    return os.open(str(lock_path), flags, 0o644)


def _materialize_shadow_inner(
    proposal: StrategyProposal,
    config_path: Path,
    *,
    dry_run: bool,
    receipts_dir: Path,
) -> MaterializationResult:
    """Inner materializer — assumes lock is already held (non-dry-run)."""
    config = load_config(config_path)

    # Recover any interrupted prepared receipts
    _recover_prepared_receipts(receipts_dir, config, proposal.strategy_key)

    # Determine validation inputs
    live_def = _find_live_definition(config, proposal.strategy_key)
    live_definitions = (
        {proposal.strategy_key: live_def} if live_def else {}
    )
    active_shadow = _has_active_shadow(config, proposal.strategy_key)

    existing_fps = _existing_fingerprints(receipts_dir)

    # Validate
    result: ProposalValidationResult = validate_proposal(
        proposal,
        live_definitions=live_definitions,
        existing_fingerprints=existing_fps,
        has_active_shadow=active_shadow,
    )

    timestamp = datetime.now(timezone.utc).isoformat()

    if not result.is_valid:
        if result.status is ProposalValidationStatus.DUPLICATE:
            return MaterializationResult(
                status=MaterializationStatus.DUPLICATE,
                proposal_id=proposal.proposal_id,
                fingerprint=result.fingerprint,
                message=result.message,
            )
        if result.status is ProposalValidationStatus.ACTIVE_EXPERIMENT_EXISTS:
            # Write blocked receipt
            _write_terminal_receipt(
                receipts_dir,
                proposal=proposal,
                fingerprint=result.fingerprint,
                live_def=live_def,
                timestamp=timestamp,
                status="blocked",
                message=result.message,
            )
            return MaterializationResult(
                status=MaterializationStatus.BLOCKED,
                proposal_id=proposal.proposal_id,
                fingerprint=result.fingerprint,
                message=result.message,
            )
        # Write invalid receipt
        _write_terminal_receipt(
            receipts_dir,
            proposal=proposal,
            fingerprint=result.fingerprint,
            live_def=live_def,
            timestamp=timestamp,
            status="invalid",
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
        _write_terminal_receipt(
            receipts_dir,
            proposal=proposal,
            fingerprint=result.fingerprint,
            live_def=live_def,
            timestamp=timestamp,
            status="invalid",
            message=str(exc),
        )
        return MaterializationResult(
            status=MaterializationStatus.INVALID,
            proposal_id=proposal.proposal_id,
            fingerprint=result.fingerprint,
            message=str(exc),
        )

    # Build shadow definition
    resolved_params = _resolved_parameters(live_def, proposal.changes)
    # Resolve implementation generation from live def, falling back to
    # the canonical definition in strategy_versions for explicit identity.
    live_gen = resolve_implementation_generation(live_def)
    shadow_def = StrategyDefinitionConfig(
        key=proposal.strategy_key,
        version=shadow_version,
        lifecycle=StrategyLifecycle.SHADOW,
        payload_schema_version=live_def.payload_schema_version,
        parameters=resolved_params,
        implementation_generation=live_gen.value,
    )

    # Gap 2: Validate resolved parameters before any write
    gen = resolve_implementation_generation(shadow_def)
    try:
        validate_resolved_parameters(gen.value, resolved_params)
    except ValueError as exc:
        _write_terminal_receipt(
            receipts_dir,
            proposal=proposal,
            fingerprint=result.fingerprint,
            live_def=live_def,
            timestamp=timestamp,
            status="invalid",
            message=str(exc),
        )
        return MaterializationResult(
            status=MaterializationStatus.INVALID,
            proposal_id=proposal.proposal_id,
            fingerprint=result.fingerprint,
            message=str(exc),
        )

    # Build the new config text
    config_text = config_path.read_text()
    new_config_text = _insert_shadow_into_toml(config_text, shadow_def)

    # Validate the resulting config before writing
    from trader.config import load_config_from_text

    try:
        new_config = load_config_from_text(new_config_text)
    except Exception as exc:
        _write_terminal_receipt(
            receipts_dir,
            proposal=proposal,
            fingerprint=result.fingerprint,
            live_def=live_def,
            timestamp=timestamp,
            status="invalid",
            message=f"resulting config is invalid: {exc}",
        )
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

    # Crash-safe transaction:
    # 1. Write prepared receipt
    code_revision = strategy_code_revision(
        proposal.strategy_key, shadow_version
    )
    receipt_path = _write_audit_receipt(
        receipts_dir,
        proposal=proposal,
        fingerprint=result.fingerprint,
        shadow_def=shadow_def,
        live_def=live_def,
        code_revision=code_revision,
        timestamp=timestamp,
        status="prepared",
    )

    # 2. Atomically replace config
    tmp_path = config_path.with_suffix(".toml.tmp")
    tmp_path.write_text(new_config_text)
    tmp_path.replace(config_path)

    # 3. Finalize receipt to active_shadow
    receipt_data = json.loads(receipt_path.read_text())
    receipt_data["status"] = "active_shadow"
    receipt_path.write_text(
        json.dumps(receipt_data, indent=2, sort_keys=True) + "\n"
    )

    return MaterializationResult(
        status=MaterializationStatus.CREATED,
        proposal_id=proposal.proposal_id,
        fingerprint=result.fingerprint,
        message=f"shadow v{shadow_version} created successfully",
        shadow_version=shadow_version,
        receipt_path=str(receipt_path),
    )
