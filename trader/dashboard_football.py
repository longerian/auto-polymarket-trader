"""Read-only football warehouse views for the sports-data-assets page.

Issue #597: the production ``data/football/football.db`` has been
silently accumulating provider outages (understat stale since
2026-11-01, computed-elo since 2026-09-13) with no operator-visible
surface. This module adds the read-only API payloads:

- ``football_summary``: per-provider observation counts, latest
  fetched_at, 7/30-day deltas and staleness days; fixtures totals;
  provider_team_pending size.
- ``football_fixtures``: a sample list (league, pairing, kickoff,
  xG coverage) for eyeballing warehouse content.

Read-only red line: connections open with ``file:...?mode=ro`` and
``PRAGMA query_only = ON``; no method here writes anything.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trader.dashboard_read import _parse_time, _timestamp


class FootballDashboardStore:
    """Read-only accessor for football.db dashboard queries."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.conn.row_factory = sqlite3.Row

    @classmethod
    def open(cls, path: Path) -> "FootballDashboardStore":
        absolute = path.resolve()
        if not absolute.is_file():
            raise FileNotFoundError(absolute)
        conn = sqlite3.connect(
            f"{absolute.as_uri()}?mode=ro",
            uri=True,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return cls(conn)

    def __enter__(self) -> "FootballDashboardStore":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    # -- summary ---------------------------------------------------------

    def football_summary(self, now: datetime) -> dict[str, Any]:
        """Provider health + fixtures/pending aggregates.

        Staleness (断供天数) = whole days between ``now`` and the
        provider's latest fetched_at. A provider whose latest
        observation is today reports 0.
        """
        now_utc = now.astimezone(UTC)
        providers: list[dict[str, Any]] = []
        rows = self.conn.execute(
            """
            SELECT provider,
                   COUNT(*) AS observations,
                   MAX(fetched_at) AS latest_fetched_at
            FROM feature_observations
            GROUP BY provider
            ORDER BY provider
            """
        ).fetchall()
        for row in rows:
            latest = _parse_time(row["latest_fetched_at"])
            age_days = (now_utc - latest).total_seconds() / 86400.0
            delta_7 = self.conn.execute(
                """
                SELECT COUNT(*) FROM feature_observations
                WHERE provider = ? AND fetched_at >= ?
                """,
                (row["provider"], _timestamp(now_utc - _days(7))),
            ).fetchone()[0]
            delta_30 = self.conn.execute(
                """
                SELECT COUNT(*) FROM feature_observations
                WHERE provider = ? AND fetched_at >= ?
                """,
                (row["provider"], _timestamp(now_utc - _days(30))),
            ).fetchone()[0]
            # 停供分级：>=14 天即红（一眼可见），>=2 天黄，其余绿
            if age_days >= 14:
                health = "stop"
            elif age_days >= 2:
                health = "review"
            else:
                health = "ready"
            providers.append(
                {
                    "provider": row["provider"],
                    "observations": row["observations"],
                    "latest_fetched_at": _timestamp(latest),
                    "staleness_days": int(age_days),
                    "delta_7d": delta_7,
                    "delta_30d": delta_30,
                    "health": health,
                }
            )

        fixtures_total = self.conn.execute(
            "SELECT COUNT(*) FROM fixtures"
        ).fetchone()[0]
        fixtures_30d = self.conn.execute(
            """
            SELECT COUNT(*) FROM fixtures
            WHERE created_at >= ?
            """,
            (_timestamp(now_utc - _days(30)),),
        ).fetchone()[0]
        pending_total = self.conn.execute(
            "SELECT COUNT(*) FROM provider_team_pending"
        ).fetchone()[0]
        return {
            "generated_at": _timestamp(now_utc),
            "providers": providers,
            "fixtures": {
                "total": fixtures_total,
                "delta_30d": fixtures_30d,
            },
            "provider_team_pending": pending_total,
        }

    # -- fixtures sample ---------------------------------------------------

    def football_fixtures(
        self,
        *,
        league: str | None = None,
        limit: int = 20,
        offset: int = 0,
        played: bool = False,
    ) -> dict[str, Any]:
        """Sample fixtures (most recent kickoffs first) with xG flag.

        i597-c: played=True 只看已完赛（kickoff_at <= 当前时间），避免远期
        未开赛比赛占满首页（按 kickoff DESC 时 2027 年 5 月的赛程排最前）。
        """
        # i597-b: offset/limit 分页 + 总数"""
        now_iso = datetime.now(UTC).isoformat(timespec="seconds")
        conds: list[str] = []
        cparams: list[Any] = []
        if league:
            conds.append("c.name LIKE ?")
            cparams.append(f"%{league}%")
        if played:
            conds.append("f.kickoff_at <= ?")
            cparams.append(now_iso)
        cond_sql = ("WHERE " + " AND ".join(conds)) if conds else ""
        total = self.conn.execute(
            f"""
            SELECT COUNT(*)
            FROM fixtures f
            JOIN competitions c ON c.canonical_competition_id = f.competition_id
            {cond_sql}
            """,
            cparams,
        ).fetchone()[0]
        # (total query intentionally has no LIMIT/OFFSET bindings)
        params: list[Any] = list(cparams)
        where = cond_sql
        params.extend([limit, max(0, offset)])
        rows = self.conn.execute(
            f"""
            SELECT f.canonical_fixture_id,
                   c.name AS league,
                   th.name AS home_team,
                   ta.name AS away_team,
                   f.kickoff_at,
                   f.created_at,
                   (
                       SELECT COUNT(*) FROM feature_observations o
                       WHERE o.entity_type = 'fixture'
                         AND o.entity_id = f.canonical_fixture_id
                         AND o.provider = 'understat'
                   ) AS understat_observations
            FROM fixtures f
            JOIN competitions c ON c.canonical_competition_id = f.competition_id
            JOIN teams th ON th.canonical_team_id = f.home_team_id
            JOIN teams ta ON ta.canonical_team_id = f.away_team_id
            {where}
            ORDER BY f.kickoff_at DESC
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()
        fixtures = [
            {
                "fixture_id": row["canonical_fixture_id"],
                "league": row["league"],
                "home_team": row["home_team"],
                "away_team": row["away_team"],
                "kickoff_at": row["kickoff_at"],
                "created_at": row["created_at"],
                "has_xg": row["understat_observations"] > 0,
            }
            for row in rows
        ]
        return {"fixtures": fixtures, "count": len(fixtures), "total": total, "offset": max(0, offset), "limit": limit}



    def football_observations(
        self,
        *,
        provider: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """i597-b: provider observation records detail, paginated, read-only."""
        where = "WHERE provider = ?" if provider else ""
        p: list[Any] = [provider] if provider else []
        total = self.conn.execute(
            f"SELECT COUNT(*) FROM feature_observations {where}", p
        ).fetchone()[0]
        params = p + [max(1, min(limit, 200)), max(0, offset)]
        rows = self.conn.execute(
            f"""
            SELECT id, provider, entity_type, entity_id,
                   observed_at, fetched_at, feature_key
            FROM feature_observations
            {where}
            ORDER BY fetched_at DESC
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()
        items = [
            {
                "id": row["id"],
                "provider": row["provider"],
                "entity_type": row["entity_type"],
                "entity_id": row["entity_id"],
                "observed_at": row["observed_at"],
                "fetched_at": row["fetched_at"],
                "feature_key": row["feature_key"],
            }
            for row in rows
        ]
        return {
            "observations": items,
            "count": len(items),
            "total": total,
            "offset": max(0, offset),
            "limit": limit,
        }

    def football_observation_detail(self, observation_id: int) -> dict[str, Any]:
        """i597-c: single observation record with its raw collected value."""
        row = self.conn.execute(
            """SELECT id, entity_type, entity_id, feature_key, observed_at,
                      provider, provider_entity_id, fetched_at, provider_updated_at,
                      source_status, raw_payload_hash, value_json
               FROM feature_observations WHERE id = ?""",
            (int(observation_id),),
        ).fetchone()
        if row is None:
            return {"found": False, "id": observation_id}
        return {
            "found": True,
            "id": row["id"],
            "entity_type": row["entity_type"],
            "entity_id": row["entity_id"],
            "feature_key": row["feature_key"],
            "observed_at": row["observed_at"],
            "provider": row["provider"],
            "provider_entity_id": row["provider_entity_id"],
            "fetched_at": row["fetched_at"],
            "provider_updated_at": row["provider_updated_at"],
            "source_status": row["source_status"],
            "raw_payload_hash": row["raw_payload_hash"],
            "value_json": row["value_json"],
        }


    def football_fixture_detail(self, fixture_id: str) -> dict[str, Any]:
        """i597-d: all collected observations linked to one fixture (V1S saturation view)."""
        fx = self.conn.execute(
            """SELECT canonical_fixture_id, kickoff_at, season, home_team_id, away_team_id
               FROM fixtures WHERE canonical_fixture_id = ?""",
            (fixture_id,),
        ).fetchone()
        if fx is None:
            return {"found": False, "fixture_id": fixture_id}
        team_ids = [fx["home_team_id"], fx["away_team_id"]]
        rows = self.conn.execute(
            """SELECT id, entity_type, entity_id, feature_key, observed_at, provider,
                      fetched_at, source_status, value_json
               FROM feature_observations
               WHERE entity_id = ? OR (entity_type = 'team' AND entity_id IN (?, ?))
               ORDER BY fetched_at DESC LIMIT 200""",
            (fixture_id, team_ids[0], team_ids[1]),
        ).fetchall()
        observations = [
            {
                "id": r["id"],
                "entity_type": r["entity_type"],
                "entity_id": r["entity_id"],
                "feature_key": r["feature_key"],
                "observed_at": r["observed_at"],
                "provider": r["provider"],
                "fetched_at": r["fetched_at"],
                "source_status": r["source_status"],
                "value_json": r["value_json"],
            }
            for r in rows
        ]
        # latest snapshot for the fixture, if any
        snap = self.conn.execute(
            """SELECT payload_json, created_at FROM football_feature_snapshots
               WHERE fixture_id = ? ORDER BY created_at DESC, decision_at DESC LIMIT 1""",
            (fixture_id,),
        ).fetchone()
        snap_count = self.conn.execute(
            "SELECT COUNT(*) FROM football_feature_snapshots WHERE fixture_id = ?",
            (fixture_id,),
        ).fetchone()[0]
        # i597-e: observation role classification (pre-match evidence vs post-match answer)
        for o in observations:
            o["role"] = _observation_role(o)
        # i597-f: dedup repeated fetches (same provider/entity/feature/value) and
        # keep the newest fetch, surfacing fetch_count. Also tag team side label.
        dedup: dict[tuple, dict[str, Any]] = {}
        for o in observations:
            o["side"] = _team_side(o, fx["home_team_id"], fx["away_team_id"])
            key = (o["provider"], o["entity_type"], o["entity_id"], o["feature_key"], o["value_json"])
            prev = dedup.get(key)
            if prev is None:
                o["fetch_count"] = 1
                dedup[key] = o
            else:
                prev["fetch_count"] += 1
                if (o["fetched_at"] or "") > (prev["fetched_at"] or ""):
                    # keep newest fetched_at on the surviving record
                    prev["fetched_at"] = o["fetched_at"]
        observations = list(dedup.values())
        return {
            "found": True,
            "fixture_id": fixture_id,
            "kickoff_at": fx["kickoff_at"],
            "season": fx["season"],
            "home_team_id": fx["home_team_id"],
            "away_team_id": fx["away_team_id"],
            "observations": observations,
            "snapshot": ({"payload_json": snap["payload_json"], "created_at": snap["created_at"]} if snap else None),
            "snapshot_count": snap_count,
        }




def _team_side(o: dict[str, Any], home_team_id: str, away_team_id: str) -> str | None:
    """i597-f: label a team observation as home/away (None for fixture rows)."""
    if o.get("entity_type") != "team":
        return None
    if o.get("entity_id") == home_team_id:
        return "home"
    if o.get("entity_id") == away_team_id:
        return "away"
    return None

def _observation_role(o: dict[str, Any]) -> str:
    """i597-e: classify an observation as pre-match evidence or post-match answer.

    - fixture final_score / xg: only exists after the match -> "answer"
    - fixture forecast (understat pre-match probabilities) -> "prematch"
    - team elo (feeds pre-match snapshots) -> "prematch"
    - anything else -> "other"
    """
    if o.get("entity_type") == "fixture":
        key = o.get("feature_key") or ""
        if key in ("final_score", "xg"):
            return "answer"
        if key == "forecast":
            return "prematch"
    if o.get("entity_type") == "team":
        return "prematch"
    return "other"

def _days(n: int) -> object:
    from datetime import timedelta

    return timedelta(days=n)
