"""FootballFeatureSnapshotV1 — contract-first SSOT (issue #126 §五).

This module is the single source of truth for the market-blind
football feature snapshot (issue #126 Phase A, #138 Stage 2). It
follows the #108 mechanism exactly:

- the Pydantic model IS the contract (runtime validator);
- ``current_football_snapshot_json_schema`` is the machine-readable
  JSON Schema projection;
- ``schemas/football-feature-snapshot/v1.json`` is the committed
  immutable derivative snapshot whose canonical hash is registered in
  ``FOOTBALL_SNAPSHOT_HASHES`` (add-only). A CI test locks them
  together so schema and validator can never drift silently.

Hard contract rules (issue #126 / #138 Stage 2 Done Gate):

1. Point-in-time: every dynamic fact carries provenance with
   ``observed_at <= decision_cutoff_at`` (validator-enforced). Facts
   first observed after the cutoff simply do not exist in the
   snapshot — no hindsight backfill.
2. Explicit availability: ``unavailable`` / ``stale`` /
   ``fetch_failed`` are FIRST-CLASS legal states. A valueless fact is
   represented as such, never silently 0 / guessed / dropped.
3. Fundamental Lane purity: NO current market / odds data may appear
   anywhere (Lane B lives elsewhere, evaluator-only). Enforced by
   ``validate_no_market_leakage`` + the forbidden-key registry below
   + ``extra="forbid"`` on every model.
4. Determinism: the snapshot is a pure function of
   (fixture identity, decision cutoff, warehouse contents). Building
   it twice from the same inputs yields byte-identical canonical JSON
   and therefore the same ``snapshot_hash`` (``as_of`` is pinned to
   the cutoff, not the wall clock).
5. No production wiring: nothing in research/execution imports this
   module yet (Phase D, behind the #138 Stage 4 gate).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from trader.provenance import REPO_ROOT

#: Snapshot contract version (immutable once merged; add v2 alongside).
FOOTBALL_SNAPSHOT_CONTRACT_VERSION = 1

#: Schema id used in the envelope-facing descriptor.
FOOTBALL_SNAPSHOT_SCHEMA_ID = "football-feature-snapshot"

#: Snapshot schema snapshot directory (derivative, never hand-edited).
FOOTBALL_SNAPSHOT_DIR = "schemas/football-feature-snapshot"

SourceStatus = Literal["fresh", "stale", "unavailable", "fetch_failed"]

#: Canonical JSON encoding for hashing (byte-stable across runs).
Iso = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}T")]


class Provenance(BaseModel):
    """Per-fact provenance (issue #126 §五: no naked ``injured=true``).

    ``observed_at``: instant the fact became knowable to us.
    ``fetched_at``: instant we actually fetched it
    (``observed_at <= fetched_at``).
    ``provider_updated_at``: provider-side update stamp, if offered.
    ``raw_payload_hash``: canonical hash of the raw provider payload
    the fact was extracted from (audit trail to the frozen raw file).
    """

    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1)
    provider_entity_id: str = Field(min_length=1)
    observed_at: Iso
    fetched_at: Iso
    provider_updated_at: Iso | None = None
    source_status: SourceStatus
    raw_payload_hash: str = Field(
        min_length=8,
        description="sha256:<hex> of the raw provider payload",
    )

    def stale_seconds(self, *, now: str) -> int | None:
        """Age of the observation in seconds (freshness bookkeeping)."""
        from datetime import datetime

        observed = datetime.fromisoformat(self.observed_at)
        current = datetime.fromisoformat(now)
        return int((current - observed).total_seconds())


class FeatureValue(BaseModel):
    """A single feature: value + explicit availability status.

    If ``status`` is ``unavailable`` or ``fetch_failed``, ``value``
    MUST be null — the honest representation of "we do not know".
    """

    model_config = ConfigDict(extra="forbid")

    value: Any = None
    status: SourceStatus
    provenance: Provenance
    stale_seconds: int | None = None

    @model_validator(mode="after")
    def _null_value_when_unknown(self) -> "FeatureValue":
        if self.status in ("unavailable", "fetch_failed") and (
            self.value is not None
        ):
            raise ValueError(
                f"status={self.status!r} must carry value=null, not "
                f"{self.value!r} (issue #126: never fake knowledge)"
            )
        return self


class TeamFeatures(BaseModel):
    """Fundamental-lane team block (P0/P1 feature scope, #126 §七)."""

    model_config = ConfigDict(extra="forbid")

    team_id: str = Field(min_length=1)
    elo: FeatureValue | None = None
    recent_form: FeatureValue | None = None
    schedule: FeatureValue | None = None
    availability: FeatureValue | None = None


class FootballFeatureSnapshotV1(BaseModel):
    """Frozen pre-decision fundamental context for ONE fixture."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = FOOTBALL_SNAPSHOT_CONTRACT_VERSION
    fixture_id: str = Field(min_length=1)
    competition: str = Field(min_length=1)
    kickoff_at: Iso
    #: Pinned to ``decision_cutoff_at`` on deterministic rebuild so the
    #: same inputs always hash identically (issue #126 §六).
    as_of: Iso
    decision_cutoff_at: Iso
    home: TeamFeatures
    away: TeamFeatures
    weather: FeatureValue | None = None
    sources: list[Provenance] = Field(default_factory=list)
    snapshot_hash: str | None = Field(
        default=None,
        description="sha256 over canonical JSON of this payload with "
        "snapshot_hash nulled; set by the builder, verified on load",
    )

    # -- contract validators -------------------------------------------

    @model_validator(mode="after")
    def _point_in_time_and_provenance(self) -> "FootballFeatureSnapshotV1":
        cutoff = self.decision_cutoff_at
        for prov in self._all_provenance():
            if prov.observed_at > cutoff:
                raise ValueError(
                    "point-in-time violation: provenance observed_at "
                    f"{prov.observed_at} > decision_cutoff_at {cutoff} "
                    "(issue #126 §六: hindsight facts are forbidden)"
                )
            if prov.observed_at > prov.fetched_at:
                raise ValueError(
                    f"provenance observed_at {prov.observed_at} > "
                    f"fetched_at {prov.fetched_at} (we cannot have "
                    "observed a fact before fetching it)"
                )
        return self

    def _all_provenance(self) -> list[Provenance]:
        out: list[Provenance] = list(self.sources)
        for team in (self.home, self.away):
            for fv in (
                team.elo,
                team.recent_form,
                team.schedule,
                team.availability,
            ):
                if fv is not None:
                    out.append(fv.provenance)
        if self.weather is not None:
            out.append(self.weather.provenance)
        return out

    # -- hashing ---------------------------------------------------------

    def canonical_payload(self) -> str:
        """Canonical JSON with ``snapshot_hash`` nulled (hash basis)."""
        data = self.model_dump(mode="json")
        data["snapshot_hash"] = None
        return canonical_json(data)


def canonical_json(data: Any) -> str:
    """Byte-stable JSON encoding used for all football hashes."""
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def football_snapshot_hash(snapshot: FootballFeatureSnapshotV1) -> str:
    return "sha256:" + hashlib.sha256(
        snapshot.canonical_payload().encode("utf-8")
    ).hexdigest()


def finalize_snapshot(
    snapshot: FootballFeatureSnapshotV1,
) -> FootballFeatureSnapshotV1:
    """Return an equivalent snapshot with ``snapshot_hash`` stamped."""
    digest = football_snapshot_hash(snapshot)
    return snapshot.model_copy(update={"snapshot_hash": digest})


# --- market-data leakage validator (#126 Lane A/B separation) -------------

#: Keys that must NEVER appear anywhere in a Fundamental-Lane snapshot.
#: Substring match on object keys, recursively. Add-only registry.
FORBIDDEN_MARKET_KEYS: frozenset[str] = frozenset(
    {
        "best_bid",
        "best_ask",
        "bid",
        "ask",
        "spread",
        "odds",
        "implied_probability",
        "market_consistency",
        "market_price",
        "market_leader",
        "polymarket_q",
        "polymarket_price",
        "bookmaker",
        "bookmaker_odds",
        "consensus_probability",
        "closing_line",
        "opening_odds",
        "de_vig",
        "edge",
        "p_market",
    }
)

#: Value-token scan is intentionally NOT done: a team nicknamed
#: "Spurs" etc. could false-positive; key-level scanning plus the
#: frozen feature-key allowlist below is the enforcement surface.

#: The complete allowlist of warehouse feature keys that may enter a
#: Fundamental-Lane snapshot. Provider ingestion (Phase B) must map
#: everything through these keys; anything market-shaped is rejected
#: before it can be stored as a fundamental observation.
FUNDAMENTAL_FEATURE_KEYS: frozenset[str] = frozenset(
    {
        "elo",
        "recent_form",
        "schedule",
        "availability",
        "weather",
    }
)


def validate_no_market_leakage(
    payload: dict[str, Any] | FootballFeatureSnapshotV1,
) -> list[str]:
    """Return leakage findings (empty list = clean Fundamental Lane).

    Recursively scans every object key of the serialized payload
    against ``FORBIDDEN_MARKET_KEYS`` (substring match on the key).
    Both the snapshot builder and any future loader call this before a
    snapshot is allowed to exist / be consumed.
    """
    if isinstance(payload, FootballFeatureSnapshotV1):
        data = payload.model_dump(mode="json")
    else:
        data = payload
    findings: list[str] = []

    def _walk(node: Any, path: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                here = f"{path}.{key}" if path else str(key)
                lowered = str(key).lower()
                for banned in FORBIDDEN_MARKET_KEYS:
                    if banned in lowered:
                        findings.append(
                            f"market leakage at {here}: key {key!r} "
                            f"matches forbidden token {banned!r} "
                            "(issue #126 Lane A/B separation)"
                        )
                        break
                _walk(value, here)
        elif isinstance(node, list):
            for i, item in enumerate(node):
                _walk(item, f"{path}[{i}]")

    _walk(data, "")
    return findings


# --- JSON Schema projection (#108 mechanism) ------------------------------

#: Runtime-only constraints that plain JSON Schema cannot express.
#: Declared here (single source), emitted into the projection as
#: ``x-runtime-constraints`` AND enforced by the model validators
#: above, so schema document and validator cannot drift.
RUNTIME_ONLY_CONSTRAINTS: dict[str, dict[str, str]] = {
    "point_in_time": {
        "constraint": "provenance.observed_at <= decision_cutoff_at",
        "enforced_by": "FootballFeatureSnapshotV1._point_in_time_and_provenance",
        "message": "hindsight facts are forbidden (#126 §六)",
    },
    "no_fake_values": {
        "constraint": "status in (unavailable, fetch_failed) => value == null",
        "enforced_by": "FeatureValue._null_value_when_unknown",
        "message": "unknown is a first-class state, never 0/guess (#126 §五)",
    },
    "market_blind": {
        "constraint": "no key from FORBIDDEN_MARKET_KEYS anywhere",
        "enforced_by": "validate_no_market_leakage",
        "message": "Fundamental Lane excludes market/odds data (#126 §四)",
    },
    "deterministic_hash": {
        "constraint": "snapshot_hash = sha256(canonical(payload|hash=null))",
        "enforced_by": "football_snapshot_hash",
        "message": "snapshot is rebuildable from fixture + cutoff (#138)",
    },
}


def current_football_snapshot_json_schema() -> dict[str, Any]:
    """JSON Schema projection of ``FootballFeatureSnapshotV1``."""
    schema = FootballFeatureSnapshotV1.model_json_schema()
    schema["x-runtime-constraints"] = RUNTIME_ONLY_CONSTRAINTS
    return schema


def football_schema_hash() -> str:
    return "sha256:" + hashlib.sha256(
        canonical_json(current_football_snapshot_json_schema()).encode(
            "utf-8"
        )
    ).hexdigest()


def football_snapshot_path(
    schema_version: int = FOOTBALL_SNAPSHOT_CONTRACT_VERSION,
) -> Path:
    return REPO_ROOT / FOOTBALL_SNAPSHOT_DIR / f"v{schema_version}.json"


#: Immutable version -> canonical hash registry (add-only, #108 R1).
#: v1 registered at first generation (Phase A); immutable from merge.
FOOTBALL_SNAPSHOT_HASHES: dict[int, str] = {
    1: "sha256:6a2a992dec38a9f6e17972e5d46d9a9c6e4ed7b6262fbdfdbf95d35c59b3a42b",
}


# --- deterministic builder + artifact writer ------------------------------

#: Fixed emission order for feature keys — part of determinism.
_TEAM_FEATURE_ORDER = ("elo", "recent_form", "schedule", "availability")


def _fv_from_observation(obs: dict) -> FeatureValue:
    value = (
        json.loads(obs["value_json"])
        if obs.get("value_json") is not None
        else None
    )
    return FeatureValue(
        value=value,
        status=obs["source_status"],
        provenance=Provenance(
            provider=obs["provider"],
            provider_entity_id=obs["provider_entity_id"],
            observed_at=obs["observed_at"],
            fetched_at=obs["fetched_at"],
            provider_updated_at=obs.get("provider_updated_at"),
            source_status=obs["source_status"],
            raw_payload_hash=obs["raw_payload_hash"],
        ),
    )


def build_snapshot_from_warehouse(
    warehouse: Any,
    fixture_id: str,
    decision_cutoff_at: str,
) -> FootballFeatureSnapshotV1:
    """Deterministically rebuild the snapshot from (fixture, cutoff).

    Pure function of the warehouse contents visible at the cutoff:
    for each feature the LATEST observation with
    ``observed_at <= cutoff`` is selected (deterministic ordering in
    ``FootballWarehouse.observation_as_of``); absent features stay
    ``None``. ``as_of`` is pinned to the cutoff so two rebuilds at
    different wall-clock times are byte-identical (#138 Done Gate #1).
    """
    fixture = warehouse.get_fixture(fixture_id)
    if fixture is None:
        raise KeyError(f"unknown fixture {fixture_id!r} in warehouse")

    def _team_block(team_id: str) -> TeamFeatures:
        kwargs: dict[str, Any] = {"team_id": team_id}
        for key in _TEAM_FEATURE_ORDER:
            obs = warehouse.observation_as_of(
                entity_type="team",
                entity_id=team_id,
                feature_key=key,
                cutoff_at=decision_cutoff_at,
            )
            if obs is not None:
                kwargs[key] = _fv_from_observation(obs)
        return TeamFeatures(**kwargs)

    weather_obs = warehouse.observation_as_of(
        entity_type="fixture",
        entity_id=fixture_id,
        feature_key="weather",
        cutoff_at=decision_cutoff_at,
    )
    snapshot = FootballFeatureSnapshotV1(
        fixture_id=fixture_id,
        competition=fixture["competition_id"],
        kickoff_at=fixture["kickoff_at"],
        as_of=decision_cutoff_at,
        decision_cutoff_at=decision_cutoff_at,
        home=_team_block(fixture["home_team_id"]),
        away=_team_block(fixture["away_team_id"]),
        weather=(
            _fv_from_observation(weather_obs)
            if weather_obs is not None
            else None
        ),
        sources=[],
    )
    leakage = validate_no_market_leakage(snapshot)
    if leakage:
        raise ValueError("; ".join(leakage))
    return finalize_snapshot(snapshot)


def write_snapshot_artifact(
    snapshot: FootballFeatureSnapshotV1,
    *,
    runs_dir: str | Path,
    run_id: str,
    candidate_key: str,
) -> Path:
    """Write the frozen snapshot artifact (canonical JSON).

    Target layout (issue #126 §三):
    ``<runs_dir>/<run_id>/context/<candidate_key>-football-v1.json``.
    Phase A only — nothing wires this into production research
    ``input_refs`` (that is Phase D behind the #138 Stage 4 gate).
    """
    destination = (
        Path(runs_dir)
        / run_id
        / "context"
        / f"{candidate_key}-football-v{FOOTBALL_SNAPSHOT_CONTRACT_VERSION}.json"
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = snapshot.model_dump(mode="json")
    destination.write_text(canonical_json(payload) + "\n", encoding="utf-8")
    return destination


__all__ = [
    "FUNDAMENTAL_FEATURE_KEYS",
    "FORBIDDEN_MARKET_KEYS",
    "FOOTBALL_SNAPSHOT_CONTRACT_VERSION",
    "FOOTBALL_SNAPSHOT_DIR",
    "FOOTBALL_SNAPSHOT_HASHES",
    "FOOTBALL_SNAPSHOT_SCHEMA_ID",
    "FeatureValue",
    "FootballFeatureSnapshotV1",
    "Provenance",
    "RUNTIME_ONLY_CONSTRAINTS",
    "SourceStatus",
    "build_snapshot_from_warehouse",
    "canonical_json",
    "current_football_snapshot_json_schema",
    "finalize_snapshot",
    "football_schema_hash",
    "football_snapshot_hash",
    "football_snapshot_path",
    "validate_no_market_leakage",
    "write_snapshot_artifact",
]
