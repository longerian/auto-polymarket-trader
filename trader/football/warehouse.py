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
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from trader.dbpaths import is_test_mode, repo_root
from trader.football.timeutil import canonical_utc

#: Env override for the football warehouse path (issue #119 pattern).
FOOTBALL_DB_ENV = "AUTO_POLYMARKET_FOOTBALL_DB_PATH"

#: Warehouse schema version (PRAGMA user_version). Bump ONLY with an
#: explicit migration; never edit v1 semantics in place.
#: v3 (PR #140 review 5492152952): competitions gain a stable
#: ``competition_kind`` (league | cup | international); country/tier
#: become NULLable and are REQUIRED for league kind only — non-league
#: competitions never carry pseudo country/tier placeholders.
#: PR #141 re-review 5494972393 P0-1b: v4 is the REAL schema
#: SSOT — it carries the revision-level kickoff precision contract
#: (fixture_kickoff_revisions.kickoff_precision). Earlier attempts
#: shipped the v4 ALTERs while the constant stayed at 3, leaving
#: migrated DBs re-entering the <4 branch forever and rejecting true
#: v4 files; the constant and the migration now move together.
FOOTBALL_WAREHOUSE_SCHEMA_VERSION = 6
#: v5 (#126 Phase D): additive ``football_feature_snapshots`` table —
#: append-only audit home for the Phase D feature-snapshot builder
#: output (payload-hash idempotent insert-or-verify; never rewritten).

#: Local rolling backup retention (issue #126: trader.db-style local
#: backups, 14-day window, nothing in Git, nothing off-box).
FOOTBALL_BACKUP_KEEP_DAYS = 14


class LiveFootballDatabaseAccessError(RuntimeError):
    """Raised when test mode attempts to open the live football DB."""


class SnapshotAuditDriftError(RuntimeError):
    """Raised when a snapshot audit row would be silently rewritten.

    P0-2 (PR #140 review): the snapshot audit trail is evidence — the
    same (fixture, cutoff) must always map to the same hash/path.
    """


class FeatureSnapshotDriftError(RuntimeError):
    """Raised when a feature snapshot row would be silently rewritten.

    #126 Phase D: ``football_feature_snapshots`` rows are evidence —
    the same (fixture, decision_at) must always hash to the same
    payload; a different hash for the same audit key is drift and
    fails closed instead of overwriting.
    """


class KickoffRevisionDriftError(RuntimeError):
    """Raised when one acquisition instant reports two kickoffs.

    P0-3: kickoff revisions are versioned by the instant we learned
    them; the same observed instant claiming a different kickoff is a
    contradiction, not an update.
    """


class FixtureIdentityDriftError(RuntimeError):
    """Raised when a canonical fixture id gets new static identity.

    P1-2 (PR #140 R3 review): competition / home / away are the static
    identity attributes a canonical fixture id was minted from. Once
    persisted, receiving different values for the same id is identity
    drift and fails closed — it is never silently rewritten.
    """


class CompetitionIdentityDriftError(RuntimeError):
    """Raised when a canonical competition id gets new identity metadata.

    PR #140 review 5492152952: ``competition_kind`` + league
    country/tier are the static metadata a canonical competition id
    was minted under. Once persisted, a different kind (league vs cup
    vs international) or different country/tier is identity drift and
    fails closed — never silently rewritten. Display ``name`` is not
    identity and may be refreshed.
    """


#: Sentinel bound as a parameter for NULL-safe value_json equality
#: (NUL bytes cannot appear in SQL text, only in bound parameters).
_NULL_SENTINEL = "\x00"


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
-- v3 shape (review 5492152952): competition_kind discriminates the
-- canonical identity namespaces from trader.football.identity —
-- league (<country>.<tier>) REQUIRES country+tier; cup /
-- international (ucl/uel/fifa/...) REQUIRE both to be NULL so no
-- pseudo "Europe/1" placeholder can masquerade as identity.
CREATE TABLE IF NOT EXISTS competitions (
    canonical_competition_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    competition_kind TEXT NOT NULL CHECK (
        competition_kind IN ('league', 'cup', 'international')
    ),
    country TEXT,
    tier INTEGER CHECK (tier IS NULL OR tier >= 1),
    created_at TEXT NOT NULL,
    CHECK (
        (competition_kind = 'league'
         AND country IS NOT NULL AND tier IS NOT NULL)
        OR (competition_kind IN ('cup', 'international')
            AND country IS NULL AND tier IS NULL)
    )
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
    -- P0-7 (PR #140 final review 5492028248): the full static
    -- identity the canonical id was minted from is persisted for
    -- audit; once written, ANY drift on these fields is rejected.
    season TEXT NOT NULL,
    occurrence_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    provider_fixture_id TEXT,
    provider_observed_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- P0-3 (PR #140 review): kickoff is a point-in-time, versionable
-- fact. Reschedules append revisions instead of destroying history;
-- a historical cutoff rebuild reads the kickoff known AT that cutoff.
CREATE TABLE IF NOT EXISTS fixture_kickoff_revisions (
    canonical_fixture_id TEXT NOT NULL,
    kickoff_at TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    provider TEXT NOT NULL,
    -- v4 (PR #141 re-review 5494972393 P0-1): precision is a
    -- property of the REVISION, not of the fixture's latest
    -- projection. A provider upgrading a date-only row to an exact
    -- time later must never retroactively make the date-only world
    -- look precise at historical cutoffs.
    kickoff_precision TEXT NOT NULL DEFAULT 'exact' CHECK (
        kickoff_precision IN ('exact', 'date_only')
    ),
    PRIMARY KEY (canonical_fixture_id, observed_at)
);

CREATE TABLE IF NOT EXISTS fixture_aliases (
    provider TEXT NOT NULL,
    provider_fixture_id TEXT NOT NULL,
    canonical_fixture_id TEXT NOT NULL,
    PRIMARY KEY (provider, provider_fixture_id)
);

-- P0-6 (PR #140 R3 review): feature_observations are append-only
-- acquisition events, NOT mutable facts. There is deliberately NO
-- UNIQUE key over (entity, provider, observed_at): a re-fetch of the
-- same provider fact with a different payload is a NEW acquisition
-- row (evidence history), and exact duplicates are idempotent NOOPs
-- detected in record_observation(). Deterministic as-of selection
-- lives in observation_as_of().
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
    value_json TEXT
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

-- v5 (#126 Phase D): append-only audit home for the Phase D
-- feature-snapshot builder output; payload-hash idempotent
-- insert-or-verify, never rewritten (see record_feature_snapshot).
CREATE TABLE IF NOT EXISTS football_feature_snapshots (
    fixture_id TEXT NOT NULL,
    decision_at TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (fixture_id, decision_at)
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
        self._batch_depth = 0

    def _commit(self) -> None:
        """Commit unless an enclosing :meth:`batch` defers it."""
        if self._batch_depth:
            return  # the batch's RELEASE commits the whole unit atomically
        self.conn.commit()

    @contextmanager
    def batch(self):
        """Atomic multi-write batch (PR #189 review P1-1).

        Per-method ``conn.commit()`` calls are deferred (via
        :meth:`_commit`) until the batch exits, and the whole unit is
        wrapped in a SAVEPOINT: a mid-batch error (e.g. a kickoff
        drift raised by row N) ROLLs BACK rows 1..N-1 too — a batch
        either lands whole or leaves zero partial writes. Nested
        ``batch()`` joins the outer unit (one atomic unit per batch).
        """
        if self._batch_depth:
            self._batch_depth += 1
            try:
                yield
            finally:
                self._batch_depth -= 1
            return
        self.conn.commit()  # settle any pending implicit txn first
        self.conn.execute("SAVEPOINT football_batch")
        self._batch_depth = 1
        try:
            yield
        except BaseException:
            self._batch_depth = 0
            self.conn.execute("ROLLBACK TO football_batch")
            self.conn.execute("RELEASE football_batch")
            raise
        self._batch_depth = 0
        self.conn.execute("RELEASE football_batch")

    @classmethod
    def open(
        cls,
        path: str | Path | None = None,
    ) -> "FootballWarehouse":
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
            version = 1
        if version < 2:
            # P0-7: v1 football.db had no audited season /
            # occurrence_key static-identity columns. Additive ALTERs
            # keep pre-existing rows readable (backfilled as the
            # empty edition marker); fresh writes always set both.
            cols = {
                r[1] for r in self.conn.execute(
                    "PRAGMA table_info(fixtures)"
                )
            }
            if "season" not in cols:
                self.conn.execute(
                    "ALTER TABLE fixtures ADD COLUMN season TEXT "
                    "NOT NULL DEFAULT ''"
                )
            if "occurrence_key" not in cols:
                self.conn.execute(
                    "ALTER TABLE fixtures ADD COLUMN occurrence_key TEXT "
                    "NOT NULL DEFAULT ''"
                )
        if version < 3:
            # review 5492152952: rebuild the legacy league-shaped
            # competitions contract into the kind-aware v3 shape.
            # SQLite cannot relax column NOT NULL in place, so this is
            # an additive table rebuild (create + copy + rename); all
            # other tables are untouched. Kind backfill follows the
            # canonical id namespaces from trader.football.identity:
            # '<country>.<tier>' ids are leagues; ucl/uel are club
            # cups; any other legacy single-slug id defaults
            # conservatively to 'international'. Legacy non-league
            # rows carrying pseudo placeholders (e.g. Europe/1) have
            # the placeholder values NULLED — they were never identity.
            cols = {
                r[1] for r in self.conn.execute(
                    "PRAGMA table_info(competitions)"
                )
            }
            if "competition_kind" not in cols:
                self.conn.executescript(
                    """
                    CREATE TABLE competitions_v3 (
                        canonical_competition_id TEXT PRIMARY KEY,
                        name TEXT NOT NULL,
                        competition_kind TEXT NOT NULL CHECK (
                            competition_kind IN (
                                'league', 'cup', 'international'
                            )
                        ),
                        country TEXT,
                        tier INTEGER CHECK (tier IS NULL OR tier >= 1),
                        created_at TEXT NOT NULL,
                        CHECK (
                            (competition_kind = 'league'
                             AND country IS NOT NULL
                             AND tier IS NOT NULL)
                            OR (competition_kind IN (
                                    'cup', 'international')
                                AND country IS NULL AND tier IS NULL)
                        )
                    );
                    INSERT INTO competitions_v3 (
                        canonical_competition_id, name,
                        competition_kind, country, tier, created_at
                    )
                    SELECT
                        canonical_competition_id,
                        name,
                        CASE
                            WHEN canonical_competition_id GLOB '*.[0-9]*'
                                THEN 'league'
                            WHEN canonical_competition_id IN ('ucl', 'uel')
                                THEN 'cup'
                            ELSE 'international'
                        END,
                        CASE WHEN canonical_competition_id
                                     GLOB '*.[0-9]*'
                             THEN country ELSE NULL END,
                        CASE WHEN canonical_competition_id
                                     GLOB '*.[0-9]*'
                             THEN tier ELSE NULL END,
                        created_at
                    FROM competitions;
                    DROP TABLE competitions;
                    ALTER TABLE competitions_v3 RENAME TO competitions;
                    """
                )
        if version < 4:
            # v4 (PR #141 re-review 5494972393 P0-1/P0-1b): precision
            # moves onto the kickoff REVISIONS — the real v4 migration.
            # Additive ALTERs; pre-existing rows read as 'exact'
            # (identical to the previous fixtures-column default).
            fix_cols = {
                r[1] for r in self.conn.execute(
                    "PRAGMA table_info(fixtures)"
                )
            }
            if fix_cols and "kickoff_precision" not in fix_cols:
                self.conn.execute(
                    "ALTER TABLE fixtures ADD COLUMN kickoff_precision "
                    "TEXT NOT NULL DEFAULT 'exact' CHECK ("
                    "kickoff_precision IN ('exact', 'date_only'))"
                )
            rev_cols = {
                r[1] for r in self.conn.execute(
                    "PRAGMA table_info(fixture_kickoff_revisions)"
                )
            }
            if rev_cols and "kickoff_precision" not in rev_cols:
                self.conn.execute(
                    "ALTER TABLE fixture_kickoff_revisions "
                    "ADD COLUMN kickoff_precision TEXT NOT NULL "
                    "DEFAULT 'exact'"
                )
        if version < 5:
            # v5 (#126 Phase D): append-only feature snapshot audit
            # table. Additive CREATE only — no existing table touched.
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS football_feature_snapshots (
                    fixture_id TEXT NOT NULL,
                    decision_at TEXT NOT NULL,
                    payload_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (fixture_id, decision_at)
                );
                """
            )
        if version < 6:
            # v6 (#126 future-fixtures feed): parking lot for provider
            # team names that failed EXACT resolution — the feed never
            # force-creates canonical identity from a guess. Additive
            # CREATE only; nothing existing is touched.
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS provider_team_pending (
                    provider TEXT NOT NULL,
                    provider_team_id TEXT NOT NULL,
                    suggested_slug TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    occurrences INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY (provider, provider_team_id)
                );
                """
            )
        if version < FOOTBALL_WAREHOUSE_SCHEMA_VERSION:
            self.conn.execute(
                f"PRAGMA user_version = {FOOTBALL_WAREHOUSE_SCHEMA_VERSION}"
            )
            self._commit()

    # -- identity ------------------------------------------------------

    def upsert_competition(
        self,
        canonical_competition_id: str,
        name: str,
        *,
        kind: str,
        country: str | None = None,
        tier: int | None = None,
        now: str,
    ) -> None:
        """Insert or refresh a competition under the v3 kind contract.

        PR #140 review 5492152952: ``kind`` is a stable identity field
        (league | cup | international) matching the canonical id
        namespaces in ``trader.football.identity`` —

        - league: ``country`` and ``tier`` are REQUIRED (tier >= 1);
        - cup / international: both MUST be None — pseudo values
          ("Europe", 1) are rejected fail-closed instead of persisting
          fake semantics into the long-lived warehouse;
        - on conflict, kind/country/tier drift raises
          :class:`CompetitionIdentityDriftError` (a canonical id can
          never silently change from league to cup, or rewrite its
          country/tier); only the display ``name`` may be refreshed.
        """
        if kind not in ("league", "cup", "international"):
            raise ValueError(
                f"unknown competition_kind {kind!r}; expected one of "
                "league / cup / international"
            )
        if kind == "league":
            if country is None or tier is None:
                raise ValueError(
                    "league competitions require both country and tier"
                )
            if tier < 1:
                raise ValueError("tier must be >= 1")
        elif country is not None or tier is not None:
            raise ValueError(
                f"{kind} competitions carry no pseudo country/tier "
                f"(got country={country!r}, tier={tier!r}); leave "
                "both unset instead of persisting placeholder identity"
            )
        existing = self.conn.execute(
            """
            SELECT competition_kind, country, tier
            FROM competitions WHERE canonical_competition_id = ?
            """,
            (canonical_competition_id,),
        ).fetchone()
        if existing is not None and tuple(existing) != (kind, country, tier):
            raise CompetitionIdentityDriftError(
                f"competition {canonical_competition_id!r}: identity "
                f"metadata recorded as (kind={existing[0]!r}, "
                f"country={existing[1]!r}, tier={existing[2]!r}); "
                f"refusing rewrite to (kind={kind!r}, "
                f"country={country!r}, tier={tier!r})"
            )
        self.conn.execute(
            """
            INSERT INTO competitions (
                canonical_competition_id, name, competition_kind,
                country, tier, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(canonical_competition_id) DO UPDATE SET
                name = excluded.name
            """,
            (
                canonical_competition_id, name, kind,
                country, tier, now,
            ),
        )
        self._commit()

    def get_competition(
        self, canonical_competition_id: str
    ) -> dict | None:
        """Read one competition row under the v3 kind contract."""
        row = self.conn.execute(
            """
            SELECT canonical_competition_id, name, competition_kind,
                   country, tier
            FROM competitions WHERE canonical_competition_id = ?
            """,
            (canonical_competition_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "canonical_competition_id": row[0],
            "name": row[1],
            "competition_kind": row[2],
            "country": row[3],
            "tier": row[4],
        }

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
        self._commit()

    def alias_competition(
        self, provider: str, provider_competition_id: str,
        canonical_competition_id: str,
    ) -> None:
        """Immutable provider competition alias (same rules as teams)."""
        existing = self.resolve_competition(provider, provider_competition_id)
        if existing is not None and existing != canonical_competition_id:
            raise ValueError(
                f"provider {provider}:{provider_competition_id} already "
                f"aliased to {existing}; refusing re-alias to "
                f"{canonical_competition_id}"
            )
        self.conn.execute(
            """
            INSERT INTO competition_aliases (
                provider, provider_competition_id, canonical_competition_id
            ) VALUES (?, ?, ?)
            ON CONFLICT(provider, provider_competition_id) DO NOTHING
            """,
            (provider, provider_competition_id, canonical_competition_id),
        )
        self._commit()

    def resolve_competition(
        self, provider: str, provider_competition_id: str
    ) -> str | None:
        row = self.conn.execute(
            """
            SELECT canonical_competition_id FROM competition_aliases
            WHERE provider = ? AND provider_competition_id = ?
            """,
            (provider, provider_competition_id),
        ).fetchone()
        return None if row is None else row[0]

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
        self._commit()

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

    def team_exists(self, canonical_team_id: str) -> bool:
        """Exact canonical-slug membership test (no fuzzy matching)."""
        row = self.conn.execute(
            "SELECT 1 FROM teams WHERE canonical_team_id = ?",
            (canonical_team_id,),
        ).fetchone()
        return row is not None

    def record_pending_team(
        self,
        provider: str,
        provider_team_id: str,
        *,
        suggested_slug: str,
        reason: str,
        now: str,
    ) -> None:
        """Park an unresolved provider team name (v6, #126 feed).

        Exact-match resolution failure is a WAIT state, not an error:
        the row is recorded (first/last seen, occurrence count) for a
        human/script alias decision. The provider never force-creates
        canonical identity from a guessed match.
        """
        from trader.football.timeutil import canonical_utc

        seen_utc = canonical_utc(now)
        self.conn.execute(
            """
            INSERT INTO provider_team_pending (
                provider, provider_team_id, suggested_slug, reason,
                first_seen_at, last_seen_at, occurrences
            ) VALUES (?, ?, ?, ?, ?, ?, 1)
            ON CONFLICT(provider, provider_team_id) DO UPDATE SET
                last_seen_at = excluded.last_seen_at,
                occurrences = occurrences + 1
            """,
            (
                provider, provider_team_id, suggested_slug, reason,
                seen_utc, seen_utc,
            ),
        )
        self._commit()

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
        season: str,
        occurrence_key: str,
        kickoff_precision: str = "exact",
    ) -> None:
        """Insert or reschedule a fixture.

        P0-3: a reschedule keeps the canonical identity (it is derived
        from competition + pairing, never from kickoff) and appends a
        kickoff revision stamped with ``provider_observed_at`` — the
        acquisition instant at which WE learned that kickoff. The
        ``fixtures.kickoff_at`` column carries the latest value for
        operational convenience; historical rebuilds use
        :meth:`kickoff_as_of`.

        P1-1 (PR #140 R3 review): the latest-projection column only
        accepts monotonic-newer acquisitions — an out-of-order fetch
        with an older ``provider_observed_at`` never rolls the latest
        kickoff back (a newer timestamp with an older kickoff would be
        a self-contradictory projection).

        P0-7 (final review 5492028248): the audited static identity is
        the FULL field set the canonical id was minted from —
        competition_key, season/edition, occurrence_key, home, away.
        ``occurrence_key`` is required (fail-closed): an adapter that
        cannot resolve a stable occurrence discriminator must not
        write the fixture at all.
        """
        if not occurrence_key or not occurrence_key.strip():
            raise ValueError(
                "occurrence_key is required (fail-closed): a fixture "
                "without a stable provider-neutral occurrence "
                "discriminator stays unresolved rather than merged"
            )
        if kickoff_precision not in ("exact", "date_only"):
            raise ValueError(
                f"kickoff_precision must be 'exact' or 'date_only', "
                f"got {kickoff_precision!r}"
            )
        kickoff_utc = canonical_utc(kickoff_at)
        observed_utc = canonical_utc(provider_observed_at)
        # P1-2 + P0-7: static identity never moves once persisted.
        static = self.conn.execute(
            """
            SELECT competition_id, season, occurrence_key,
                   home_team_id, away_team_id
            FROM fixtures WHERE canonical_fixture_id = ?
            """,
            (canonical_fixture_id,),
        ).fetchone()
        if static is not None and (
            static[0] != competition_id
            or static[1] != season
            or static[2] != occurrence_key
            or static[3] != home_team_id
            or static[4] != away_team_id
        ):
            raise FixtureIdentityDriftError(
                f"fixture {canonical_fixture_id!r}: static identity "
                f"recorded as (comp={static[0]!r}, season={static[1]!r}, "
                f"occurrence={static[2]!r}, home={static[3]!r}, "
                f"away={static[4]!r}); refusing rewrite to "
                f"(comp={competition_id!r}, season={season!r}, "
                f"occurrence={occurrence_key!r}, home={home_team_id!r}, "
                f"away={away_team_id!r})"
            )
        drift = self.conn.execute(
            """
            SELECT kickoff_at, kickoff_precision
            FROM fixture_kickoff_revisions
            WHERE canonical_fixture_id = ? AND observed_at = ?
            """,
            (canonical_fixture_id, observed_utc),
        ).fetchone()
        if drift is not None and (
            drift[0] != kickoff_utc or drift[1] != kickoff_precision
        ):
            raise KickoffRevisionDriftError(
                f"fixture {canonical_fixture_id!r}: acquisition instant "
                f"{observed_utc} already recorded kickoff {drift[0]!r} "
                f"(precision {drift[1]!r}); refusing contradictory "
                f"kickoff {kickoff_utc!r} (precision "
                f"{kickoff_precision!r})"
            )
        self.conn.execute(
            """
            INSERT OR IGNORE INTO fixture_kickoff_revisions (
                canonical_fixture_id, kickoff_at, observed_at, provider,
                kickoff_precision
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                canonical_fixture_id, kickoff_utc, observed_utc, provider,
                kickoff_precision,
            ),
        )
        self.conn.execute(
            """
            INSERT INTO fixtures (
                canonical_fixture_id, competition_id, kickoff_at,
                home_team_id, away_team_id, season, occurrence_key,
                provider, provider_fixture_id,
                provider_observed_at, created_at, kickoff_precision
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(canonical_fixture_id) DO UPDATE SET
                kickoff_at = CASE
                    WHEN excluded.provider_observed_at >=
                         fixtures.provider_observed_at
                    THEN excluded.kickoff_at
                    ELSE fixtures.kickoff_at
                END,
                kickoff_precision = CASE
                    WHEN excluded.kickoff_precision = 'exact'
                    THEN 'exact'
                    ELSE fixtures.kickoff_precision
                END,
                provider_observed_at =
                    MAX(fixtures.provider_observed_at,
                        excluded.provider_observed_at)
            """,
            (
                canonical_fixture_id,
                competition_id,
                kickoff_utc,
                home_team_id,
                away_team_id,
                season,
                occurrence_key,
                provider,
                provider_fixture_id,
                observed_utc,
                now,
                kickoff_precision,
            ),
        )
        self._commit()

    def alias_fixture(
        self, provider: str, provider_fixture_id: str,
        canonical_fixture_id: str,
    ) -> None:
        """Immutable provider fixture alias (same rules as teams).

        P0-3: the provider's own fixture row id (which may survive a
        cross-day reschedule unchanged) binds to ONE canonical fixture
        id; re-aliasing to a different canonical id is rejected.
        """
        existing = self.resolve_fixture(provider, provider_fixture_id)
        if existing is not None and existing != canonical_fixture_id:
            raise ValueError(
                f"provider {provider}:{provider_fixture_id} already "
                f"aliased to {existing}; refusing re-alias to "
                f"{canonical_fixture_id}"
            )
        self.conn.execute(
            """
            INSERT INTO fixture_aliases (
                provider, provider_fixture_id, canonical_fixture_id
            ) VALUES (?, ?, ?)
            ON CONFLICT(provider, provider_fixture_id) DO NOTHING
            """,
            (provider, provider_fixture_id, canonical_fixture_id),
        )
        self._commit()

    def resolve_fixture(
        self, provider: str, provider_fixture_id: str
    ) -> str | None:
        row = self.conn.execute(
            """
            SELECT canonical_fixture_id FROM fixture_aliases
            WHERE provider = ? AND provider_fixture_id = ?
            """,
            (provider, provider_fixture_id),
        ).fetchone()
        return None if row is None else row[0]

    def kickoff_as_of(
        self, canonical_fixture_id: str, cutoff_at: str
    ) -> str | None:
        """Kickoff as KNOWN at the cutoff (P0-3 point-in-time fact).

        Returns the latest kickoff revision whose acquisition instant
        (``observed_at``) is at or before the cutoff — a historical
        rebuild sees the pre-reschedule world, not today's value.
        """
        cutoff = canonical_utc(cutoff_at)
        row = self.conn.execute(
            """
            SELECT kickoff_at FROM fixture_kickoff_revisions
            WHERE canonical_fixture_id = ? AND observed_at <= ?
            ORDER BY observed_at DESC
            LIMIT 1
            """,
            (canonical_fixture_id, cutoff),
        ).fetchone()
        return None if row is None else row[0]

    def kickoff_precision_as_of(
        self, canonical_fixture_id: str, cutoff_at: str
    ) -> str | None:
        """Precision of the kickoff revision visible AT the cutoff.

        v4 (PR #141 re-review 5494972393 P0-1): precision is read from
        the SAME revision :meth:`kickoff_as_of` selects — the latest
        acquisition at or before the cutoff — never from today's
        latest projection. A provider upgrading a date-only kickoff
        to an exact time at T2 cannot make the world between T1 and
        T2 retroactively precise.
        """
        cutoff = canonical_utc(cutoff_at)
        row = self.conn.execute(
            """
            SELECT kickoff_precision FROM fixture_kickoff_revisions
            WHERE canonical_fixture_id = ? AND observed_at <= ?
            ORDER BY observed_at DESC
            LIMIT 1
            """,
            (canonical_fixture_id, cutoff),
        ).fetchone()
        return None if row is None else row[0]

    def kickoff_precision(self, canonical_fixture_id: str) -> str | None:
        """Precision flag of the fixture's CURRENT (latest) kickoff row.

        Latest-state convenience projection only (v4). Historical
        cutoffs MUST use :meth:`kickoff_precision_as_of` — this method
        reads today's world and can fabricate precision for a past
        date-only-only world (re-review 5494972393 P0-1).
        """
        row = self.conn.execute(
            "SELECT kickoff_precision FROM fixtures "
            "WHERE canonical_fixture_id = ?",
            (canonical_fixture_id,),
        ).fetchone()
        return None if row is None else row[0]

    def get_fixture(self, canonical_fixture_id: str) -> dict | None:
        row = self.conn.execute(
            """
            SELECT canonical_fixture_id, competition_id, kickoff_at,
                   home_team_id, away_team_id, season, occurrence_key,
                   kickoff_precision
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
            "season": row[5],
            "occurrence_key": row[6],
            "kickoff_precision": row[7],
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
        # P0-1: store timestamps in canonical UTC so SQL string
        # comparisons carry true chronological semantics — mixed-offset
        # ISO strings must never reach the PIT boundary comparisons.
        observed_utc = canonical_utc(observed_at)
        fetched_utc = canonical_utc(fetched_at)
        provider_updated_utc = (
            canonical_utc(provider_updated_at)
            if provider_updated_at is not None
            else None
        )
        # P0-6 (PR #140 R3 review): acquisition events are append-only.
        # An EXACT duplicate (every column identical) is an idempotent
        # NOOP; anything else inserts a NEW row — persisted acquisition
        # evidence is never updated in place, so a re-fetch with a
        # later fetched_at / different payload preserves both versions
        # and every historical (fixture, cutoff) rebuild stays
        # deterministic (see observation_as_of).
        duplicate = self.conn.execute(
            """
            SELECT id FROM feature_observations
            WHERE entity_type = ? AND entity_id = ? AND feature_key = ?
              AND observed_at = ? AND provider = ?
              AND provider_entity_id = ? AND fetched_at = ?
              AND provider_updated_at IS ? AND source_status = ?
              AND raw_payload_hash = ?
              AND COALESCE(value_json, ?) = COALESCE(?, ?)
            LIMIT 1
            """,
            (
                entity_type,
                entity_id,
                feature_key,
                observed_utc,
                provider,
                provider_entity_id,
                fetched_utc,
                provider_updated_utc,
                source_status,
                raw_payload_hash,
                _NULL_SENTINEL,
                value_json,
                _NULL_SENTINEL,
            ),
        ).fetchone()
        if duplicate is not None:
            return  # exact same acquisition — idempotent NOOP
        self.conn.execute(
            """
            INSERT INTO feature_observations (
                entity_type, entity_id, feature_key, observed_at,
                provider, provider_entity_id, fetched_at,
                provider_updated_at, source_status, raw_payload_hash,
                value_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entity_type,
                entity_id,
                feature_key,
                observed_utc,
                provider,
                provider_entity_id,
                fetched_utc,
                provider_updated_utc,
                source_status,
                raw_payload_hash,
                value_json,
            ),
        )
        self._commit()

    def observation_as_of(
        self,
        *,
        entity_type: str,
        entity_id: str,
        feature_key: str,
        cutoff_at: str,
    ) -> dict | None:
        """Latest observation visible to the system at the cutoff.

        Point-in-time P0-1 (PR #140 review): the system-knowledge hard
        boundary requires BOTH ``observed_at <= cutoff`` AND
        ``fetched_at <= cutoff`` — a fact stamped before the cutoff but
        actually fetched after it did not exist for us at decision
        time and is INVISIBLE here (no hindsight backfill). All
        comparisons run on canonical-UTC strings stored by
        ``record_observation`` (string order == chronological order).
        Tie-break on ``observed_at`` is deterministic (fetched_at, then
        insertion id).
        """
        cutoff = canonical_utc(cutoff_at)
        row = self.conn.execute(
            """
            SELECT observed_at, provider, provider_entity_id, fetched_at,
                   provider_updated_at, source_status, raw_payload_hash,
                   value_json
            FROM feature_observations
            WHERE entity_type = ? AND entity_id = ? AND feature_key = ?
              AND observed_at <= ?
              AND fetched_at <= ?
            ORDER BY observed_at DESC, fetched_at DESC, id DESC
            LIMIT 1
            """,
            (entity_type, entity_id, feature_key, cutoff, cutoff),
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
        """Idempotent snapshot audit append (P0-2, fail-closed).

        The same (fixture, cutoff) with the same hash/path is a legal
        NOOP (deterministic rebuild). ANY drift — different hash or
        different artifact path for the same audit key — raises
        :class:`SnapshotAuditDriftError`; audit rows are never silently
        rewritten.
        """
        cutoff = canonical_utc(decision_cutoff_at)
        existing = self.conn.execute(
            """
            SELECT snapshot_hash, artifact_path FROM snapshots
            WHERE canonical_fixture_id = ? AND decision_cutoff_at = ?
            """,
            (canonical_fixture_id, cutoff),
        ).fetchone()
        if existing is not None:
            if existing[0] == snapshot_hash and existing[1] == artifact_path:
                return  # idempotent rebuild of identical evidence
            raise SnapshotAuditDriftError(
                f"snapshot audit drift for {canonical_fixture_id!r} @ "
                f"{cutoff}: recorded (hash={existing[0]!r}, "
                f"path={existing[1]!r}) vs incoming "
                f"(hash={snapshot_hash!r}, path={artifact_path!r}); "
                "refusing silent rewrite of snapshot evidence"
            )
        self.conn.execute(
            """
            INSERT INTO snapshots (
                canonical_fixture_id, decision_cutoff_at, snapshot_hash,
                artifact_path, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                canonical_fixture_id,
                cutoff,
                snapshot_hash,
                artifact_path,
                now,
            ),
        )
        self._commit()

    def snapshot_evidence(
        self, canonical_fixture_id: str, decision_cutoff_at: str
    ) -> tuple[str, str] | None:
        """Recorded (snapshot_hash, artifact_path) for an audit key.

        PR #141 review 5493798191 P0-4: lets the archive layer reuse
        the CANONICAL evidence for an already-audited (fixture,
        cutoff) across different run_ids instead of writing a second
        artifact under a new path (which would trip
        :class:`SnapshotAuditDriftError`).
        """
        row = self.conn.execute(
            """
            SELECT snapshot_hash, artifact_path FROM snapshots
            WHERE canonical_fixture_id = ? AND decision_cutoff_at = ?
            """,
            (canonical_fixture_id, canonical_utc(decision_cutoff_at)),
        ).fetchone()
        return None if row is None else (row[0], row[1])

    def snapshot_hash_for(
        self, canonical_fixture_id: str, decision_cutoff_at: str
    ) -> str | None:
        row = self.conn.execute(
            """
            SELECT snapshot_hash FROM snapshots
            WHERE canonical_fixture_id = ? AND decision_cutoff_at = ?
            """,
            (canonical_fixture_id, canonical_utc(decision_cutoff_at)),
        ).fetchone()
        return None if row is None else row[0]

    # -- feature snapshots (v5, #126 Phase D) --------------------------

    def record_feature_snapshot(
        self,
        *,
        fixture_id: str,
        decision_at: str,
        payload_hash: str,
        payload_json: str,
        now: str,
    ) -> None:
        """Append-only insert-or-verify for a feature snapshot row.

        The same (fixture_id, decision_at) with the same payload hash
        is an idempotent NOOP (deterministic rebuild). A different
        hash for the same audit key raises
        :class:`FeatureSnapshotDriftError` — snapshot evidence is
        never silently rewritten (append-only, #126 Phase D).
        """
        cutoff = canonical_utc(decision_at)
        existing = self.conn.execute(
            """
            SELECT payload_hash FROM football_feature_snapshots
            WHERE fixture_id = ? AND decision_at = ?
            """,
            (fixture_id, cutoff),
        ).fetchone()
        if existing is not None:
            if existing[0] == payload_hash:
                return  # idempotent rebuild of identical evidence
            raise FeatureSnapshotDriftError(
                f"feature snapshot drift for {fixture_id!r} @ {cutoff}: "
                f"recorded hash {existing[0]!r} vs incoming "
                f"{payload_hash!r}; refusing silent rewrite of "
                "snapshot evidence"
            )
        self.conn.execute(
            """
            INSERT INTO football_feature_snapshots (
                fixture_id, decision_at, payload_hash, payload_json,
                created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (fixture_id, cutoff, payload_hash, payload_json, now),
        )
        self._commit()

    def feature_snapshot_evidence(
        self, fixture_id: str, decision_at: str
    ) -> tuple[str, str] | None:
        """Recorded ``(payload_hash, payload_json)`` for an audit key."""
        row = self.conn.execute(
            """
            SELECT payload_hash, payload_json
            FROM football_feature_snapshots
            WHERE fixture_id = ? AND decision_at = ?
            """,
            (fixture_id, canonical_utc(decision_at)),
        ).fetchone()
        return None if row is None else (row[0], row[1])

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
    "CompetitionIdentityDriftError",
    "FeatureSnapshotDriftError",
    "FixtureIdentityDriftError",
    "KickoffRevisionDriftError",
    "LiveFootballDatabaseAccessError",
    "SnapshotAuditDriftError",
    "backup_football_database",
    "default_football_db_path",
    "guard_live_football_db",
    "resolve_football_db_path",
]
