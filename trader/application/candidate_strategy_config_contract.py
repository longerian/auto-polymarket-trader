"""V3-09A6 typed strategy configuration contract, in memory only.

A narrow additive synthetic module: one typed ``StrategyConfig``
that pins the config schema version, requires a non-empty strategy id,
carries a first-class lifecycle vocabulary (ACTIVE/SHADOW/RETIRED, with
RETIRED a legitimate terminal state per issue #650 semantics -- a retired
strategy is reported, never silently dropped), and seals exactly one
closed field set as a canonical JSON document. Bytes cross the trust
boundary through exactly one strict decode (duplicate JSON keys at any
nesting, non-UTF-8, and unpaired surrogate identities are all rejected),
and the compatibility verdict is derived from the config document alone
-- never from workflow state, candidate state, or any store. In memory
only: no store writes, no capture, no migration, no V2 imports.

FOUNDATION disposition: this module completes no milestone row and
builds no execution path. It does NOT execute, schedule, persist, or
migrate a strategy; it does not read workflow or candidate state; it
does not validate against any production capture or producer output;
and it never grades a producer.
"""

import json
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import NoReturn

#: The strategy config contract version: the closed field set, the
#: parameter vocabulary, and the lifecycle vocabulary move together
#: under this pinned version; advancing it is a deliberate reviewed act.
STRATEGY_CONFIG_CONTRACT_VERSION = 1


class StrategyLifecycle(StrEnum):
    """The pinned lifecycle vocabulary; RETIRED is first-class."""

    ACTIVE = "active"
    SHADOW = "shadow"
    RETIRED = "retired"


#: Lifecycle members that may still be selected for execution or
#: shadow evaluation. RETIRED is deliberately excluded: compatibility
#: reports it, execution never consumes it.
SELECTABLE_LIFECYCLES: frozenset[StrategyLifecycle] = frozenset(
    {StrategyLifecycle.ACTIVE, StrategyLifecycle.SHADOW}
)

#: The closed top-level field set of the config document.
_CONFIG_KEYS = frozenset({"contract_version", "strategy_id", "lifecycle", "parameters"})

#: The closed parameter field set; no future key can widen v1.
_PARAM_KEYS = frozenset({"max_stake_cents", "min_edge_basis_points"})

_IDENTIFIER = re.compile(r"[0-9A-Za-z._:-]{1,64}")
_SURROGATES = frozenset(range(0xD800, 0xE000))

#: Fixed-text compatibility reasons; none ever echoes bytes or inputs.
REASON_SCHEMA_VERSION = "config schema version is not the pinned contract version"
REASON_RETIRED = "strategy lifecycle is retired"


def _reject(message: str) -> NoReturn:
    """The one fixed safe rejection; no value is ever echoed."""

    raise ValueError(message) from None


class StrategyConfigCompatibility(StrEnum):
    """The compatibility verdict vocabulary, derived from config alone."""

    COMPATIBLE = "compatible"
    INCOMPATIBLE = "incompatible"


@dataclass(frozen=True, slots=True)
class StrategyConfig:
    """One decoded strategy configuration; validated at construction.

    ``parameters`` carries exactly the closed v1 set with validated
    typed values; contradictory shapes are rejected in
    ``__post_init__`` before any use.
    """

    contract_version: int
    strategy_id: str
    lifecycle: StrategyLifecycle
    parameters: dict[str, int]

    def __post_init__(self) -> None:
        if (
            type(self.contract_version) is not int
            or self.contract_version != STRATEGY_CONFIG_CONTRACT_VERSION
        ):
            _reject("contract_version must be exactly the pinned contract version")
        if type(self.strategy_id) is not str or not _valid_identifier(self.strategy_id):
            _reject("strategy_id must be a non-empty identifier string")
        if type(self.lifecycle) is not StrategyLifecycle:
            _reject("lifecycle must be a StrategyLifecycle member")
        if type(self.parameters) is not dict or set(self.parameters) != _PARAM_KEYS:
            _reject("parameters keys must be exactly the contract set")
        for value in self.parameters.values():
            if type(value) is not int or value < 0:
                _reject("parameter values must be non-negative integers")


@dataclass(frozen=True, slots=True)
class StrategyConfigCompatibilityVerdict:
    """The compatibility outcome derived from one config document alone.

    ``reasons`` are fixed texts only; a compatible verdict carries none.
    """

    verdict: StrategyConfigCompatibility
    reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if type(self.verdict) is not StrategyConfigCompatibility:
            _reject("verdict must be a StrategyConfigCompatibility member")
        if self.verdict is StrategyConfigCompatibility.COMPATIBLE and self.reasons:
            _reject("a compatible verdict carries no reasons")
        if (
            self.verdict is StrategyConfigCompatibility.INCOMPATIBLE
            and not self.reasons
        ):
            _reject("an incompatible verdict carries at least one reason")


def _valid_identifier(value: str) -> bool:
    return _IDENTIFIER.fullmatch(value) is not None and not any(
        ord(char) in _SURROGATES for char in value
    )


def _canonical_json(document: dict) -> bytes:
    """One canonical UTF-8 JSON rendering; never a second contract."""

    try:
        return json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
    except (UnicodeEncodeError, ValueError):
        _reject("document must be canonical UTF-8 JSON")


def _load_document(payload: bytes) -> object:
    """Strict UTF-8 JSON parse rejecting duplicate keys at any nesting."""

    def _pairs(pairs: list) -> dict:
        keys = [key for key, _ in pairs]
        if len(set(keys)) != len(keys):
            _reject("payload must not repeat a JSON key")
        return dict(pairs)

    if type(payload) is not bytes:
        _reject("payload must be exact bytes")
    try:
        return json.loads(payload.decode("utf-8"), object_pairs_hook=_pairs)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        _reject("payload must be strict UTF-8 JSON")


def render_strategy_config(config: StrategyConfig) -> bytes:
    """Canonical rendering of one validated config document."""

    if type(config) is not StrategyConfig:
        _reject("config must be a StrategyConfig")
    return _canonical_json(
        {
            "contract_version": config.contract_version,
            "strategy_id": config.strategy_id,
            "lifecycle": config.lifecycle.value,
            "parameters": dict(config.parameters),
        }
    )


def decode_strategy_config(payload: bytes) -> StrategyConfig:
    """Strictly decode config bytes into one validated ``StrategyConfig``.

    Trust-boundary decode: strict UTF-8, duplicate JSON keys rejected at
    every nesting level, the exact closed top-level and parameter key
    sets (injected future fields are rejected), exact pinned schema
    version, identifier-grammar strategy id, lifecycle restricted to the
    pinned vocabulary, and non-negative integer parameter values.
    """

    document = _load_document(payload)
    if type(document) is not dict or set(document) != _CONFIG_KEYS:
        _reject("config keys must be exactly the contract set")
    parameters = document["parameters"]
    if type(parameters) is not dict or set(parameters) != _PARAM_KEYS:
        _reject("parameters keys must be exactly the contract set")
    if type(document["strategy_id"]) is not str or not _valid_identifier(
        document["strategy_id"]
    ):
        _reject("strategy_id must be a non-empty identifier string")
    try:
        lifecycle = StrategyLifecycle(document["lifecycle"])
    except ValueError:
        _reject("lifecycle must be a StrategyLifecycle member")
    # The dataclass constructor performs the version and value checks;
    # any violation raises the fixed ValueError.
    return StrategyConfig(
        contract_version=document["contract_version"],
        strategy_id=document["strategy_id"],
        lifecycle=lifecycle,
        parameters=dict(parameters),
    )


def assess_strategy_config_compatibility(
    config: StrategyConfig,
) -> StrategyConfigCompatibilityVerdict:
    """Derive the compatibility verdict from the config document alone.

    Never reads workflow state, candidate state, or any store: a config
    whose schema version is not the pinned one, or whose lifecycle is
    RETIRED, is incompatible with fixed-text reasons. Compatibility is
    a property of the config document alone, so the verdict is stable
    under replay of the same bytes.
    """

    if type(config) is not StrategyConfig:
        _reject("config must be a StrategyConfig")
    reasons: list[str] = []
    if config.contract_version != STRATEGY_CONFIG_CONTRACT_VERSION:
        reasons.append(REASON_SCHEMA_VERSION)
    if config.lifecycle not in SELECTABLE_LIFECYCLES:
        reasons.append(REASON_RETIRED)
    if reasons:
        return StrategyConfigCompatibilityVerdict(
            verdict=StrategyConfigCompatibility.INCOMPATIBLE,
            reasons=tuple(reasons),
        )
    return StrategyConfigCompatibilityVerdict(
        verdict=StrategyConfigCompatibility.COMPATIBLE,
        reasons=(),
    )
