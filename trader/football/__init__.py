"""Issue #126 Phase A (per #138 Stage 2): football data contract / warehouse.

Phase A is **contract-only**: it builds the isolated football knowledge
warehouse (``data/football/football.db``), the canonical identity /
provider-alias layer, the ``FootballFeatureSnapshotV1`` Pydantic SSOT
(+ committed JSON Schema snapshot), the point-in-time cutoff validator,
the market-data leakage validator and the deterministic snapshot hash /
artifact writer.

It deliberately does NOT:

- ingest from any real provider (Phase B);
- wire snapshots into production research ``input_refs`` (Phase D,
  behind the #138 Stage 4 baseline-freeze gate);
- touch ``trader.db`` authority, scheduler, research, risk or
  execution in any way.
"""

from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
    normalize_name,
)
from trader.football.snapshot import (
    FORBIDDEN_MARKET_KEYS,
    FOOTBALL_SNAPSHOT_HASHES,
    FootballFeatureSnapshotV1,
    Provenance,
    FeatureValue,
    Sha256Hash,
    SnapshotArtifactConflictError,
    SourceStatus,
    build_snapshot_from_warehouse,
    current_football_snapshot_json_schema,
    football_snapshot_hash,
    football_snapshot_path,
    load_football_snapshot,
    validate_no_market_leakage,
    write_snapshot_artifact,
)
from trader.football.warehouse import (
    FOOTBALL_DB_ENV,
    KickoffRevisionDriftError,
    LiveFootballDatabaseAccessError,
    SnapshotAuditDriftError,
    backup_football_database,
    default_football_db_path,
    guard_live_football_db,
    resolve_football_db_path,
)

__all__ = [
    "FORBIDDEN_MARKET_KEYS",
    "FOOTBALL_DB_ENV",
    "FOOTBALL_SNAPSHOT_HASHES",
    "FeatureValue",
    "FootballFeatureSnapshotV1",
    "KickoffRevisionDriftError",
    "LiveFootballDatabaseAccessError",
    "Provenance",
    "Sha256Hash",
    "SnapshotArtifactConflictError",
    "SnapshotAuditDriftError",
    "SourceStatus",
    "backup_football_database",
    "build_snapshot_from_warehouse",
    "canonical_competition_id",
    "canonical_fixture_id",
    "canonical_team_id",
    "current_football_snapshot_json_schema",
    "default_football_db_path",
    "football_snapshot_hash",
    "football_snapshot_path",
    "guard_live_football_db",
    "load_football_snapshot",
    "normalize_name",
    "resolve_football_db_path",
    "validate_no_market_leakage",
    "write_snapshot_artifact",
]
