"""Issue #333 follow-up: tests for scripts/hindsight_envelope_facts.py.

Contract under test:
- found market  -> exit 0, stdout JSON carries the DB settlement verbatim
- missing row   -> exit 3 (fail closed, no hand-written fallback)
- missing db    -> exit 2
- corrupt payload_json never fails the block (score is best-effort)
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PROJECT_ROOT / "scripts" / "hindsight_envelope_facts.py"

spec = importlib.util.spec_from_file_location("hindsight_envelope_facts", SCRIPT)
mod = importlib.util.module_from_spec(spec)
sys.modules.setdefault("hindsight_envelope_facts", mod)
spec.loader.exec_module(mod)


@pytest.fixture()
def db(tmp_path: Path) -> Path:
    path = tmp_path / "trader.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE markets (market_id TEXT PRIMARY KEY);
        CREATE TABLE market_resolutions (
            market_id TEXT PRIMARY KEY REFERENCES markets(market_id),
            resolved_at TEXT NOT NULL,
            winning_outcome TEXT NOT NULL,
            source TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    conn.execute("INSERT INTO markets VALUES ('4016640')")
    conn.execute(
        "INSERT INTO market_resolutions VALUES "
        "('4016640', '2026-09-13T17:26:54Z', 'draw', 'gamma', ?)",
        (json.dumps({"score": "2-2", "winners": ["draw"]}),),
    )
    conn.commit()
    conn.close()
    return path


class TestFoundMarket:
    def test_exit_zero_and_verbatim_facts(self, db, capsys):
        rc = mod.main(["--market-id", "4016640", "--db", str(db)])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["market_id"] == "4016640"
        assert payload["winning_outcome"] == "draw"
        assert payload["resolved_at"] == "2026-09-13T17:26:54Z"
        assert payload["source"] == "gamma"
        assert payload["score"] == "2-2"

    def test_score_absent_payload_omits_score(self, db, capsys):
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE market_resolutions SET payload_json = ? WHERE market_id = ?",
            (json.dumps({"winners": ["home"]}), "4016640"),
        )
        conn.commit()
        conn.close()
        rc = mod.main(["--market-id", "4016640", "--db", str(db)])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert "score" not in payload
        assert payload["winning_outcome"] == "draw"


class TestFailClosed:
    def test_missing_resolution_exits_3(self, db, capsys):
        rc = mod.main(["--market-id", "9999999", "--db", str(db)])
        assert rc == 3
        assert "no_resolution" in capsys.readouterr().err

    def test_corrupt_payload_does_not_fail_block(self, db, capsys):
        conn = sqlite3.connect(db)
        conn.execute(
            "UPDATE market_resolutions SET payload_json = 'not-json' "
            "WHERE market_id = '4016640'"
        )
        conn.commit()
        conn.close()
        rc = mod.main(["--market-id", "4016640", "--db", str(db)])
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["winning_outcome"] == "draw"
        assert "score" not in payload

    def test_missing_db_exits_2(self, tmp_path):
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(tmp_path / "nope.db")]
        )
        assert rc == 2

    def test_corrupt_db_sqlite_error_routes_to_exit_2(self, tmp_path, capsys):
        # P2-1 (#333 review): a corrupt/unreadable DB must not crash with
        # an undefined exit 1 — every non-zero exit must be 2 or 3 so the
        # orchestrating LLM has a deterministic "non-zero => no spawn"
        # branch rule.
        bad = tmp_path / "corrupt.db"
        bad.write_bytes(b"not a sqlite file at all")
        rc = mod.main(["--market-id", "4016640", "--db", str(bad)])
        assert rc == 2
        assert "db_error" in capsys.readouterr().err

    def test_market_id_required(self, capsys):
        with pytest.raises(SystemExit) as exc:
            mod.main([])
        assert exc.value.code == 2
