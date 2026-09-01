"""Football knowledge warehouse (issue #126 Phase A / #138 Stage 2).

``data/football/football.db`` is a **separate SQLite database** with a
strictly separate authority from ``trader.db`` (workflow / market /
research / execution SSOT). This warehouse only stores:

- canonical competition / team / fixture identity;
- provider alias mapping (provider ids -> canonical ids);
- point-in-time ``feature_observations`` (every dynamic fact carries
  provenance + ``observed_at`` + raw payload hash);
- snapshot audit rows (fixture + cutoff -> snapshot hash, idempotent).

It must never be used for trading operational state, and no code path
in production research reads it (Phase D gate, #138 Stage 2/3).

Path handling mirrors the issue #119 pattern used for ``trader.db``:

1. env override ``AUTO_POLYMARKET_FOOTBALL_DB_PATH`` wins;
2. explicit argument beats env;
3. fail-closed guard refuses the live repo ``data/football/football.db``
   while running under pytest.

Backup policy (issue #126): ``football.db`` NEVER enters Git
(``*.db`` is already gitignored repo-wide); local timestamped backups
use the SQLite backup API with a 14-day rolling retention window,
mirroring the trader.db local-backup-only mode.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trader.dbpaths import is_test_mode, repo_root

#: Env override for the football warehouse path (issue #119 pattern).
FOOTBALL_DB_ENV = "AUTO_POLYMARKET_FOOTBALL_DB_PATH"

#: Warehouse schema version (PRAGMA user_version). Bump ONLY with an
#: explicit migration; never edit v1 semantics in place.
FOOTBALL_WAREHOUSE_SCHEMA_VERSION = 1

#: Local rolling backup retention (issue #126: trader.db-style local
#: backups, 14-day window, nothing in Git, nothing off-box).
FOOTBALL_BACKUP_KEEP_DAYS = 14


class LiveFootballDatabaseAccessError(RuntimeError):
    """Raised when test mode attempts to open the live football DB."""


def default_football_db_path() -> Path:
    return repo_root() / "data" / "football" / "football.db"


def resolve_football_db_path(
    explicit: str | Path | None = None,
) -> Path:
    """Explicit argument wins, then env override, then repo default."""
    if explicit:
        return Path(explicit)
    import os

    env_raw = os.environ.get(FOOTBALL_DB_ENV)
    if env_raw:
        return Path(env_raw)
    return Path("data") / "football" / "football.db"


def guard_live_football_db(path: str | Path) -> Path:
    """Fail-closed check before opening a football DB (issue #119 pattern)."""
    canonical = Path(path).resolve()
    if is_test_mode() and canonical == default_football_db_path().resolve():
        raise LiveFootballDatabaseAccessError(
            "test mode refused to open the live football warehouse "
            f"{canonical}; point AUTO_POLYMARKET_FOOTBALL_DB_PATH at a "
            "tmp_path location or pass an explicit db path"
        )
    return canonical


_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS competitions (
    canonical_competition_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    tier INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS competition_aliases (
    provider TEXT NOT NULL,
    provider_competition_id TEXT NOT NULL,
    canonical_competition_id TEXT NOT NULL,
    PRIMARY KEY (provider, provider_competition_id)
);

CREATE TABLE IF NOT EXISTS teams (
    canonical_team_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS team_aliases (
    provider TEXT NOT NULL,
    provider_team_id TEXT NOT NULL,
    canonical_team_id TEXT NOT NULL,
    PRIMARY KEY (provider, provider_team_id)
);

CREATE TABLE IF NOT EXISTS fixtures (
    canonical_fixture_id TEXT PRIMARY KEY,
    competition_id TEXT NOT NULL,
    kickoff_at TEXT NOT NULL,
    home_team_id TEXT NOT NULL,
    away_team_id TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_fixture_id TEXT,
    provider_observed_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feature_observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,          -- 'team' | 'fixture'
    entity_id TEXT NOT NULL,
    feature_key TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_entity_id TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    provider_updated_at TEXT,
    source_status TEXT NOT NULL CHECK (
        source_status IN
        ('fresh', 'stale', 'unavailable', 'fetch_failed')
    ),
    raw_payload_hash TEXT NOT NULL,
    value_json TEXT,
    UNIQUE (
        entity_type, entity_id, feature_key, provider, observed_at
    )
);

CREATE INDEX IF NOT EXISTS idx_feature_observation_as_of
    ON feature_observations (
        entity_type, entity_id, feature_key, observed_at DESC
    );

CREATE TABLE IF NOT EXISTS snapshots (
    canonical_fixture_id TEXT NOT NULL,
    decision_cutoff_at TEXT NOT NULL,
    snapshot_hash TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (canonical_fixture_id, decision_cutoff_at)
);
"""


class FootballWarehouse:
    """Thin, explicit accessor for the football knowledge warehouse.

    No ORM, no magic: callers persist identity/aliases/observations and
    query point-in-time observations with an explicit cutoff. All
    timestamps are ISO-8601 UTC strings; ``observed_at`` is the instant
    the fact became knowable, ``fetched_at`` when WE fetched it
    (``observed_at <= fetched_at`` for honest point-in-time replay).
    """

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    @classmethod
    def open(
        cls,
        path: str | Path | None = None,
        *,
        _for_tests_bypass_guard: bool = False,
    ) -> "FootballWarehouse":
        if _for_tests_bypass_guard:  # pragma: no cover - safety valve
            canonical = Path(path).resolve()
        else:
            canonical = guard_live_football_db(resolve_football_db_path(path))
        canonical.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(canonical))
        conn.execute("PRAGMA foreign_keys = ON")
        wh = cls(conn)
        wh.migrate()
        return wh

    def migrate(self) -> None:
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > FOOTBALL_WAREHOUSE_SCHEMA_VERSION:
            raise RuntimeError(
                "football warehouse schema version "
                f"{version} is newer than supported "
                f"{FOOTBALL_WAREHOUSE_SCHEMA_VERSION}"
            )
        if version < 1:
            self.conn.executescript(_SCHEMA_V1)
            self.conn.execute(
                f"PRAGMA user_version = {FOOTBALL_WAREHOUSE_SCHEMA_VERSION}"
            )
            self.conn.commit()

    # -- identity ------------------------------------------------------

    def upsert_competition(
        self,
        canonical_competition_id: str,
        name: str,
        country: str,
        tier: int,
        *,
        now: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO competitions (
                canonical_competition_id, name, country, tier, created_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(canonical_competition_id) DO UPDATE SET
                name = excluded.name,
                country = excluded.country,
                tier = excluded.tier
            """,
            (canonical_competition_id, name, country, tier, now),
        )
        self.conn.commit()

    def upsert_team(
        self, canonical_team_id: str, name: str, country: str, *, now: str
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO teams (
                canonical_team_id, name, country, created_at
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(canonical_team_id) DO UPDATE SET
                name = excluded.name,
                country = excluded.country
            """,
            (canonical_team_id, name, country, now),
        )
        self.conn.commit()

    def alias_team(
        self, provider: str, provider_team_id: str, canonical_team_id: str
    ) -> None:
        """Map one provider team id onto ONE canonical team id.

        Re-aliasing the same provider id to a different canonical id is
        rejected (aliases are immutable identity decisions; changing
        one requires an explicit migration, not a silent overwrite).
        """
        existing = self.resolve_team(provider, provider_team_id)
        if existing is not None and existing != canonical_team_id:
            raise ValueError(
                f"provider {provider}:{provider_team_id} already aliased "
                f"to {existing}; refusing re-alias to {canonical_team_id}"
            )
        self.conn.execute(
            """
            INSERT INTO team_aliases (
                provider, provider_team_id, canonical_team_id
            ) VALUES (?, ?, ?)
            ON CONFLICT(provider, provider_team_id) DO NOTHING
            """,
            (provider, provider_team_id, canonical_team_id),
        )
        self.conn.commit()

    def resolve_team(
        self, provider: str, provider_team_id: str
    ) -> str | None:
        row = self.conn.execute(
            """
            SELECT canonical_team_id FROM team_aliases
            WHERE provider = ? AND provider_team_id = ?
            """,
            (provider, provider_team_id),
        ).fetchone()
        return None if row is None else row[0]

    def upsert_fixture(
        self,
        canonical_fixture_id: str,
        competition_id: str,
        kickoff_at: str,
        home_team_id: str,
        away_team_id: str,
        *,
        provider: str,
        provider_fixture_id: str | None,
        provider_observed_at: str,
        now: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO fixtures (
                canonical_fixture_id, competition_id, kickoff_at,
                home_team_id, away_team_id, provider, provider_fixture_id,
                provider_observed_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(canonical_fixture_id) DO UPDATE SET
                kickoff_at = excluded.kickoff_at,
                home_team_id = excluded.home_team_id,
                away_team_id = excluded.away_team_id,
                provider_observed_at =
                    MAX(fixtures.provider_observed_at,
                        excluded.provider_observed_at)
            """,
            (
                canonical_fixture_id,
                competition_id,
                kickoff_at,
                home_team_id,
                away_team_id,
                provider,
                provider_fixture_id,
                provider_observed_at,
                now,
            ),
        )
        self.conn.commit()

    def get_fixture(self, canonical_fixture_id: str) -> dict | None:
        row = self.conn.execute(
            """
            SELECT canonical_fixture_id, competition_id, kickoff_at,
                   home_team_id, away_team_id
            FROM fixtures WHERE canonical_fixture_id = ?
            """,
            (canonical_fixture_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "canonical_fixture_id": row[0],
            "competition_id": row[1],
            "kickoff_at": row[2],
            "home_team_id": row[3],
            "away_team_id": row[4],
        }

    # -- point-in-time observations -------------------------------------

    def record_observation(
        self,
        *,
        entity_type: str,
        entity_id: str,
        feature_key: str,
        observed_at: str,
        provider: str,
        provider_entity_id: str,
        fetched_at: str,
        provider_updated_at: str | None,
        source_status: str,
        raw_payload_hash: str,
        value_json: str | None,
    ) -> None:
        if entity_type not in ("team", "fixture"):
            raise ValueError(f"unknown entity_type {entity_type!r}")
        if source_status not in (
            "fresh",
            "stale",
            "unavailable",
            "fetch_failed",
        ):
            raise ValueError(f"unknown source_status {source_status!r}")
        self.conn.execute(
            """
            INSERT INTO feature_observations (
                entity_type, entity_id, feature_key, observed_at,
                provider, provider_entity_id, fetched_at,
                provider_updated_at, source_status, raw_payload_hash,
                value_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(
                entity_type, entity_id, feature_key, provider, observed_at
            ) DO UPDATE SET
                fetched_at = excluded.fetched_at,
                provider_updated_at = excluded.provider_updated_at,
                source_status = excluded.source_status,
                raw_payload_hash = excluded.raw_payload_hash,
                value_json = excluded.value_json
            """,
            (
                entity_type,
                entity_id,
                feature_key,
                observed_at,
                provider,
                provider_entity_id,
                fetched_at,
                provider_updated_at,
                source_status,
                raw_payload_hash,
                value_json,
            ),
        )
        self.conn.commit()

    def observation_as_of(
        self,
        *,
        entity_type: str,
        entity_id: str,
        feature_key: str,
        cutoff_at: str,
    ) -> dict | None:
        """Latest observation with ``observed_at <= cutoff_at``.

        Point-in-time P0 (issue #126 §六): anything first observed after
        the cutoff is INVISIBLE here — no hindsight backfill can leak
        into a historical replay. Tie-break on ``observed_at`` is
        deterministic (fetched_at, then insertion id).
        """
        row = self.conn.execute(
            """
            SELECT observed_at, provider, provider_entity_id, fetched_at,
                   provider_updated_at, source_status, raw_payload_hash,
                   value_json
            FROM feature_observations
            WHERE entity_type = ? AND entity_id = ? AND feature_key = ?
              AND observed_at <= ?
            ORDER BY observed_at DESC, fetched_at DESC, id DESC
            LIMIT 1
            """,
            (entity_type, entity_id, feature_key, cutoff_at),
        ).fetchone()
        if row is None:
            return None
        return {
            "observed_at": row[0],
            "provider": row[1],
            "provider_entity_id": row[2],
            "fetched_at": row[3],
            "provider_updated_at": row[4],
            "source_status": row[5],
            "raw_payload_hash": row[6],
            "value_json": row[7],
        }

    # -- snapshot audit --------------------------------------------------

    def record_snapshot(
        self,
        *,
        canonical_fixture_id: str,
        decision_cutoff_at: str,
        snapshot_hash: str,
        artifact_path: str,
        now: str,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO snapshots (
                canonical_fixture_id, decision_cutoff_at, snapshot_hash,
                artifact_path, created_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(canonical_fixture_id, decision_cutoff_at)
            DO UPDATE SET
                snapshot_hash = excluded.snapshot_hash,
                artifact_path = excluded.artifact_path,
                created_at = excluded.created_at
            """,
            (
                canonical_fixture_id,
                decision_cutoff_at,
                snapshot_hash,
                artifact_path,
                now,
            ),
        )
        self.conn.commit()

    def snapshot_hash_for(
        self, canonical_fixture_id: str, decision_cutoff_at: str
    ) -> str | None:
        row = self.conn.execute(
            """
            SELECT snapshot_hash FROM snapshots
            WHERE canonical_fixture_id = ? AND decision_cutoff_at = ?
            """,
            (canonical_fixture_id, decision_cutoff_at),
        ).fetchone()
        return None if row is None else row[0]

    def close(self) -> None:
        self.conn.close()


@dataclass(frozen=True)
class FootballBackupSummary:
    destination: Path
    bytes_copied: int
    pruned: int


name_re = re.compile(r"^football-\d{8}T\d{6}Z\.db$")


def backup_football_database(
    source: Path,
    backup_dir: Path,
    *,
    keep_days: int = FOOTBALL_BACKUP_KEEP_DAYS,
    now: datetime | None = None,
) -> FootballBackupSummary:
    """Timestamped local backup of ``football.db`` + rolling prune.

    Mirrors ``trader.health.backup_database`` (SQLite backup API,
    consistent snapshot even mid-write) with a 14-day retention window
    instead of a fixed copy count. Backups are local-only; nothing is
    pushed to Git or off-box (issue #126 backup policy).
    """
    if not source.exists():
        raise FileNotFoundError(f"database not found: {source}")
    if keep_days < 1:
        raise ValueError("keep_days must be at least 1")
    moment = now or datetime.now(timezone.utc)
    timestamp = moment.strftime("%Y%m%dT%H%M%SZ")
    backup_dir.mkdir(parents=True, exist_ok=True)
    destination = backup_dir / f"football-{timestamp}.db"

    src = sqlite3.connect(str(source))
    try:
        dst = sqlite3.connect(str(destination))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()

    bytes_copied = destination.stat().st_size
    horizon = moment - timedelta(days=keep_days)
    pruned = 0
    for p in sorted(backup_dir.glob("football-*.db")):
        if not name_re.match(p.name):
            continue
        stamp = datetime.strptime(
            p.name, "football-%Y%m%dT%H%M%SZ.db"
        ).replace(tzinfo=timezone.utc)
        if stamp < horizon:
            p.unlink()
            pruned += 1
    return FootballBackupSummary(
        destination=destination,
        bytes_copied=bytes_copied,
        pruned=pruned,
    )


__all__ = [
    "FOOTBALL_BACKUP_KEEP_DAYS",
    "FOOTBALL_DB_ENV",
    "FOOTBALL_WAREHOUSE_SCHEMA_VERSION",
    "FootballBackupSummary",
    "FootballWarehouse",
    "LiveFootballDatabaseAccessError",
    "backup_football_database",
    "default_football_db_path",
    "guard_live_football_db",
    "resolve_football_db_path",
]
