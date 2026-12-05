"""Test-owned stored settlement records and their independent readback."""

import sqlite3
import stat
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from trader.models import MarketResolution, Outcome
from trader.performance_query import canonical_final_strategy_ids
from trader.storage import Storage

DB_NAME = "settlement-evidence.db"
SQLITE_COMPANIONS = (f"{DB_NAME}-journal", f"{DB_NAME}-wal", f"{DB_NAME}-shm")
RESOLVED_AT = datetime(2026, 8, 20, 18, tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class RecordedSettlement:
    market_id: str
    strategy_id: str
    resolved_at: str
    winning_outcome: str
    execution_status: str


class SettlementFixtureReadError(Exception):
    """Fixed refusal for an unavailable or unsafe fixture database."""


def write_settlement_fixture(root: Path) -> None:
    """Commit fixed synthetic records using the actual storage schema."""
    root.mkdir()
    with Storage.open(root / DB_NAME) as db:
        db.conn.execute("PRAGMA journal_mode = DELETE")
        db.initialize()
        with db.transaction() as conn:
            for market_id in ("resolved", "resolved-no-result", "unresolved"):
                conn.execute(
                    """
                    INSERT INTO markets(
                        market_id, event_id, league, title, starts_at, rules,
                        rules_verified, neg_risk, payload_json
                    ) VALUES (?, ?, 'epl', 'Fixture home vs away',
                              '2026-08-20T16:00:00Z', 'Regulation time', 1, 0, '{}')
                    """,
                    (market_id, f"event-{market_id}"),
                )
            # As in the issue #82 tests, seed same-phase lineage siblings with
            # controlled creation times. No strategy calculation is needed.
            for market_id, strategy_id, created_at, status in (
                ("resolved", "previous", "2026-08-19T06:00:00Z", "superseded"),
                ("resolved", "selected", "2026-08-19T08:00:00Z", "candidate"),
                ("resolved-no-result", "missing", "2026-08-19T08:00:00Z", "candidate"),
                ("unresolved", "pending", "2026-08-19T08:00:00Z", "candidate"),
            ):
                research_id = f"research-{strategy_id}"
                conn.execute(
                    """
                    INSERT INTO research_runs(
                        id, market_id, phase, created_at, assessment_json
                    ) VALUES (?, ?, 'T24', ?, '{}')
                    """,
                    (research_id, market_id, created_at),
                )
                conn.execute(
                    """
                    INSERT INTO strategies(
                        id, research_id, market_id, mode, status, valid_until,
                        payload_json, decision_phase, definition_lifecycle, created_at
                    ) VALUES (?, ?, ?, 'conservative', ?, '2026-08-20T16:00:00Z',
                              '{}', 'T24', 'live', ?)
                    """,
                    (strategy_id, research_id, market_id, status, created_at),
                )
        for market_id in ("resolved", "resolved-no-result"):
            db.save_market_resolution(
                MarketResolution(
                    market_id=market_id,
                    resolved_at=RESOLVED_AT,
                    winning_outcome=Outcome.AWAY,
                    source_payload={"id": f"event-{market_id}", "closed": True},
                ),
                source="synthetic_fixture",
            )
        for strategy_id in ("selected", "previous"):
            db.save_strategy_result(
                {
                    "strategy_id": strategy_id,
                    "market_id": "resolved",
                    "resolved_at": RESOLVED_AT,
                    "winning_outcome": "away",
                    "decision_hit": True,
                    "decision_return_per_share": "0.30",
                    "execution_status": "not_executed",
                    "payload": {
                        "not_cash_pnl": True,
                        "research_phase": "T24",
                        "covered_outcomes": ["home", "away"],
                        "target_limit_price": "0.70",
                    },
                }
            )


def read_settlement_fixture(
    root: Path, *, market_id: str, strategy_id: str
) -> RecordedSettlement | None:
    """Observe only this fixture's exact canonical, recorded non-cash pair."""
    try:
        # Require a canonical absolute path so a symlinked ancestor cannot
        # redirect a root whose final component is itself a real directory.
        if (
            not root.is_absolute()
            or not stat.S_ISDIR(root.lstat().st_mode)
            or root.resolve(strict=True) != root
        ):
            raise OSError
        path = root / DB_NAME
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise OSError
        if path.resolve(strict=True) != path or any(
            entry.name in SQLITE_COMPANIONS for entry in root.iterdir()
        ):
            raise OSError
        # WAL databases can create companions even under mode=ro. This fixture
        # only accepts its closed rollback-journal database with no companions.
        with path.open("rb") as handle:
            header = handle.read(20)
        if (
            not header.startswith(b"SQLite format 3\x00")
            or header[18:20] != b"\x01\x01"
        ):
            raise OSError
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
            if canonical_final_strategy_ids(reader, market_id) != (strategy_id,):
                return None
            row = reader.execute(
                """
                SELECT s.market_id, s.id, mr.resolved_at, mr.winning_outcome,
                       sr.execution_status
                FROM strategies AS s
                JOIN research_runs AS r ON r.id = s.research_id
                                       AND r.market_id = s.market_id
                JOIN market_resolutions AS mr ON mr.market_id = s.market_id
                JOIN strategy_results AS sr ON sr.strategy_id = s.id
                                           AND sr.market_id = s.market_id
                                           AND sr.resolved_at = mr.resolved_at
                                           AND sr.winning_outcome = mr.winning_outcome
                WHERE s.market_id = ? AND s.id = ?
                  AND sr.execution_status = 'not_executed'
                """,
                (market_id, strategy_id),
            ).fetchone()
            return None if row is None else RecordedSettlement(*row)
    except (OSError, sqlite3.Error):
        pass
    raise SettlementFixtureReadError("settlement_fixture_unavailable")
