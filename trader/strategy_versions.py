import hashlib
import json
import subprocess
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path

from trader.bounded_loss_strategy import build_bounded_loss_candidate
from trader.config import StrategyDefinitionConfig
from trader.models import (
    FootballMarket,
    ResearchAssessment,
    StrategyCandidate,
    StrategyLifecycle,
    StrategyMode,
)
from trader.strategy import build_candidate

LEGACY_STRATEGY_KEY = "football_1x2_coverage"
STRATEGY_KEY = "football_1x2_bounded_loss"
LEGACY_CODE_REVISION = "git:1ac4c9d90f6d4c38d9590416f8d01ed336c305e6"
PAYLOAD_SCHEMA_VERSION = 1

DEFAULT_STRATEGY_DEFINITION = StrategyDefinitionConfig(
    key=STRATEGY_KEY,
    version="1.0.0",
    lifecycle=StrategyLifecycle.LIVE,
    payload_schema_version=PAYLOAD_SCHEMA_VERSION,
    parameters={"max_loss_fraction": "0.20"},
)
LEGACY_STRATEGY_DEFINITION = StrategyDefinitionConfig(
    key=LEGACY_STRATEGY_KEY,
    version="1.0.0",
    lifecycle=StrategyLifecycle.LIVE,
    payload_schema_version=PAYLOAD_SCHEMA_VERSION,
    parameters={"balanced_single_threshold": "0.60"},
)
# Bare Storage instances are primarily used by migrations and tests that predate
# application config loading. Keep their historical default stable; production
# startup always passes the explicit definitions from config.toml.
DEFAULT_STRATEGY_DEFINITIONS = (LEGACY_STRATEGY_DEFINITION,)


def canonical_parameters(values: Mapping[str, object]) -> str:
    normalized = {str(key): str(value) for key, value in sorted(values.items())}
    return json.dumps(normalized, separators=(",", ":"), sort_keys=True)


def build_versioned_candidate(
    definition: StrategyDefinitionConfig,
    market: FootballMarket,
    research: ResearchAssessment,
    mode: StrategyMode,
) -> StrategyCandidate:
    if definition.key == STRATEGY_KEY:
        raw_fraction = definition.parameters.get("max_loss_fraction")
        if raw_fraction is None:
            raise ValueError("max_loss_fraction parameter is required")
        try:
            fraction = Decimal(raw_fraction)
        except InvalidOperation as exc:
            raise ValueError("max_loss_fraction must be a decimal") from exc
        if not Decimal("0") < fraction < Decimal("1"):
            raise ValueError("max_loss_fraction must be between zero and one")
        return build_bounded_loss_candidate(market, research, fraction)
    if definition.key != LEGACY_STRATEGY_KEY:
        raise LookupError(f"unknown strategy key: {definition.key}")
    raw_threshold = definition.parameters.get("balanced_single_threshold")
    if raw_threshold is None:
        raise ValueError("balanced_single_threshold parameter is required")
    try:
        threshold = Decimal(raw_threshold)
    except InvalidOperation as exc:
        raise ValueError("balanced_single_threshold must be a decimal") from exc
    if not Decimal("0") <= threshold <= Decimal("1"):
        raise ValueError("balanced_single_threshold must be between zero and one")
    return build_candidate(market, research, mode, threshold)


def decode_strategy_candidate(
    payload_json: str, schema_version: int
) -> StrategyCandidate:
    if schema_version != PAYLOAD_SCHEMA_VERSION:
        raise ValueError(f"unsupported strategy payload schema: {schema_version}")
    return StrategyCandidate.model_validate_json(payload_json)


def strategy_code_revision(strategy_key: str = STRATEGY_KEY) -> str:
    if strategy_key == LEGACY_STRATEGY_KEY:
        # The legacy definition is inactive but remains registered so historic
        # candidates can be decoded and settled. Its persisted revision was
        # computed from these two files before strategy families were split.
        # Preserve that committed identity while the new family evolves.
        return LEGACY_CODE_REVISION
    else:
        paths = (
            Path(__file__).with_name("bounded_loss_strategy.py"),
            Path(__file__),
        )
    project_root = Path(__file__).resolve().parent.parent
    relative_paths = [str(path.relative_to(project_root)) for path in paths]
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain", "--", *relative_paths],
            cwd=project_root,
            check=True,
            capture_output=True,
            text=True,
            timeout=2,
        )
        if not status.stdout.strip():
            revision = subprocess.run(
                ["git", "log", "-1", "--format=%H", "--", *relative_paths],
                cwd=project_root,
                check=True,
                capture_output=True,
                text=True,
                timeout=2,
            ).stdout.strip()
            if revision:
                return f"git:{revision}"
    except (OSError, subprocess.SubprocessError):
        pass

    digest = hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return f"sha256:{digest.hexdigest()}"
