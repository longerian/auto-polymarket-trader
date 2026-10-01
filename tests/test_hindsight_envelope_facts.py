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


@pytest.fixture()
def runs(tmp_path: Path) -> Path:
    runs_dir = tmp_path / "runs"
    t24 = runs_dir / "20260912T120522Z" / "research"
    t24.mkdir(parents=True)
    (t24 / "m007.json").write_text(
        json.dumps(
            {"market_id": "4016640", "researched_at": "2026-09-12T20:12:00+00:00"}
        ),
        encoding="utf-8",
    )
    # Unrelated market in the same run must not match.
    (t24 / "m008.json").write_text(
        json.dumps(
            {"market_id": "4182973", "researched_at": "2026-09-12T20:13:00+00:00"}
        ),
        encoding="utf-8",
    )
    t2 = runs_dir / "20260913T100000Z" / "research"
    t2.mkdir(parents=True)
    (t2 / "m007.json").write_text(
        json.dumps(
            {"market_id": "4016640", "researched_at": "2026-09-13T10:00:00+00:00"}
        ),
        encoding="utf-8",
    )
    # Staging files must NEVER be selected as decision artifacts.
    staging = runs_dir / "20260913T100000Z" / "research" / ".staging"
    staging.mkdir()
    (staging / "m007.v2.attempt-1.json").write_text(
        json.dumps(
            {"market_id": "4016640", "researched_at": "2026-09-14T12:00:00+00:00"}
        ),
        encoding="utf-8",
    )
    return runs_dir


class TestInputRefs:
    """Issue #347: envelope carries the decision research artifact path."""

    def test_input_refs_present_and_absolute(self, db, runs, capsys):
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        refs = payload["input_refs"]
        assert refs is not None
        assert Path(refs["research_artifact"]).is_absolute()
        assert Path(refs["research_artifact"]).is_file()
        assert "input_refs_reason" not in payload

    def test_t2_overrides_t24_selection(self, db, runs, capsys):
        # The 2026-09-13 T-2 artifact supersedes the 2026-09-12 T-24 one.
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["run_id"] == "20260913T100000Z"
        assert refs["candidate_key"] == "m007"
        assert refs["researched_at"] == "2026-09-13T10:00:00+00:00"
        assert "T-2" in refs["selection_rule"]

    def test_no_artifact_fail_closed_null(self, db, tmp_path, capsys):
        empty_runs = tmp_path / "runs"
        empty_runs.mkdir()
        rc = mod.main(
            [
                "--market-id",
                "4016640",
                "--db",
                str(db),
                "--runs-dir",
                str(empty_runs),
            ]
        )
        assert rc == 0  # settlement facts still gate the spawn
        payload = json.loads(capsys.readouterr().out)
        assert payload["input_refs"] is None
        assert payload["input_refs_reason"] == "no_research_artifact"
        # No fabricated path anywhere in the payload.
        assert "research_artifact" not in json.dumps(payload["input_refs"])

    def test_missing_runs_dir_fail_closed_null(self, db, tmp_path, capsys):
        rc = mod.main(
            [
                "--market-id",
                "4016640",
                "--db",
                str(db),
                "--runs-dir",
                str(tmp_path / "no-such-runs"),
            ]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["input_refs"] is None
        assert payload["input_refs_reason"] == "no_research_artifact"

    def test_corrupt_artifact_skipped_not_fatal(self, db, runs, capsys):
        bad = runs / "20260913T100000Z" / "research" / "m999.json"
        bad.write_text("not-json", encoding="utf-8")
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["run_id"] == "20260913T100000Z"

    def test_legacy_fields_unchanged(self, db, runs, capsys):
        # Old consumers (validators, cron branches) key on these fields;
        # #347 only ADDS keys to the payload.
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        for key in ("market_id", "winning_outcome", "resolved_at", "source"):
            assert payload[key]

    def test_naive_aware_timestamp_mix_no_crash(self, db, runs, capsys):
        # Review P2-1: naive (no offset) and aware (with offset) timestamps
        # in different runs must compare without TypeError, ordering by
        # real instant (naive treated as UTC).
        naive_dir = runs / "20260913T120000Z" / "research"
        naive_dir.mkdir(parents=True)
        (naive_dir / "m007.json").write_text(
            json.dumps(
                {"market_id": "4016640", "researched_at": "2026-09-13T12:00:00"}
            ),
            encoding="utf-8",
        )
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        # Naive 12:00 UTC is later than aware 10:00+00:00 -> naive wins.
        assert refs["run_id"] == "20260913T120000Z"
        assert refs["researched_at"] == "2026-09-13T12:00:00"

    def test_unparseable_only_artifact_marks_parse_false(self, db, tmp_path, capsys):
        # Review P3-1: when the only artifact carries an unparseable
        # researched_at, the payload must flag it instead of silently
        # passing the raw string through as an ordering guarantee.
        runs_dir = tmp_path / "runs"
        art_dir = runs_dir / "20260913T100000Z" / "research"
        art_dir.mkdir(parents=True)
        (art_dir / "m007.json").write_text(
            json.dumps(
                {"market_id": "4016640", "researched_at": "not-a-timestamp"}
            ),
            encoding="utf-8",
        )
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(db), "--runs-dir", str(runs_dir)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs is not None
        assert refs["researched_at"] == "not-a-timestamp"
        assert refs["researched_at_parse"] is False
