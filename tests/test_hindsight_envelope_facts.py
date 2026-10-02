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
        rc = mod.main(["--market-id", "4016640", "--db", str(tmp_path / "nope.db")])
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
            json.dumps({"market_id": "4016640", "researched_at": "not-a-timestamp"}),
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


def _insert_strategy(db: Path, research_id: str, market_id: str, created_at: str):
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT OR REPLACE INTO strategies VALUES (?, ?, ?, 'paper', 0, "
        "'open', '2026-09-14T00:00:00Z', '{}', ?)",
        (f"{research_id}:home", research_id, market_id, created_at),
    )
    conn.commit()
    conn.close()


@pytest.fixture()
def lineage_db(db: Path) -> Path:
    """db + a strategies table carrying one decision row for 4016640
    whose research_id points at the T-24 run (20260912T120522Z) —
    i.e. the decision consumed the T-24 artifact and the T-2 run
    (20260913T100000Z, later researched_at) was a post-decision
    re-research that the decision did NOT use (#349 scenario).

    Schema note (review P3-3, #357): the production strategies table
    carries 16 columns; this fixture declares only the 10 the named
    SELECT in ``fetch_decision_lineage`` needs plus the fixture's own
    INSERT (id, research_id, market_id, mode, is_baseline, status,
    valid_until, payload_json, created_at — strategy_definition_id et
    al. are irrelevant to lineage and deliberately omitted).
    """
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY, market_id TEXT, phase TEXT,
            created_at TEXT, assessment_json TEXT
        );
        CREATE TABLE strategies (
            id TEXT PRIMARY KEY, research_id TEXT NOT NULL,
            market_id TEXT NOT NULL, mode TEXT NOT NULL,
            is_baseline INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
            valid_until TEXT NOT NULL, payload_json TEXT NOT NULL,
            created_at TEXT
        );
        """
    )
    conn.commit()
    conn.close()
    _insert_strategy(
        db,
        "edge-sized-v2:20260912T120522Z:4016640",
        "4016640",
        "2026-09-12T21:00:00Z",
    )
    return db


class TestExactLineage:
    """Issue #349: DB research_id pins the decision's artifact."""

    def test_exact_beats_latest_on_post_decision_reresearch(
        self, lineage_db, runs, capsys
    ):
        # The decision used the T-24 artifact; the T-2 run re-researched
        # later. Exact lineage must select the T-24 one even though the
        # T-2 artifact has the latest researched_at (the #349 bug).
        rc = mod.main(
            [
                "--market-id",
                "4016640",
                "--db",
                str(lineage_db),
                "--runs-dir",
                str(runs),
            ]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["resolution"] == "exact"
        assert refs["run_id"] == "20260912T120522Z"
        assert refs["candidate_key"] == "m007"
        assert refs["researched_at"] == "2026-09-12T20:12:00+00:00"
        assert "fallback_reason" not in refs

    def test_missing_research_id_falls_back_annotated(self, db, runs, capsys):
        # No strategies table at all -> no lineage -> heuristic fallback
        # with an explicit reason (existing #347 selection preserved).
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["resolution"] == "fallback"
        assert refs["fallback_reason"] == "no_decision_lineage"
        assert refs["run_id"] == "20260913T100000Z"  # latest heuristic intact

    def test_exact_artifact_file_missing_falls_back(self, lineage_db, runs, capsys):
        # research_id points at a run with no artifact for the market.
        _insert_strategy(
            lineage_db,
            "edge-sized-v2:20990101T000000Z:4016640",
            "4016640",
            "2026-09-12T21:00:00Z",
        )
        rc = mod.main(
            [
                "--market-id",
                "4016640",
                "--db",
                str(lineage_db),
                "--runs-dir",
                str(runs),
            ]
        )
        assert rc == 0
        captured = capsys.readouterr()
        refs = json.loads(captured.out)["input_refs"]
        assert refs["resolution"] == "fallback"
        assert refs["fallback_reason"] == "exact_artifact_missing"
        assert "exact artifact missing" in captured.err

    def test_upper_bound_violation_fails_closed_no_artifact(
        self, lineage_db, runs, capsys
    ):
        # Review P1-1 (#357): artifact researched_at (2026-09-13T10:00Z)
        # postdates the decision (2026-09-12T21:00Z) — the evidence
        # trail is corrupted. The fallback heuristic would return the
        # SAME post-decision artifact, re-introducing the #349
        # mis-attribution, so input_refs must be null with only the
        # machine-readable reason surviving (no path to diff against).
        _insert_strategy(
            lineage_db,
            "edge-sized-v2:20260913T100000Z:4016640",
            "4016640",
            "2026-09-12T21:00:00Z",
        )
        rc = mod.main(
            [
                "--market-id",
                "4016640",
                "--db",
                str(lineage_db),
                "--runs-dir",
                str(runs),
            ]
        )
        assert rc == 0
        captured = capsys.readouterr()
        payload = json.loads(captured.out)
        assert payload["input_refs"] is None
        assert payload["input_refs_reason"] == "researched_after_decision"
        # Statistics visibility preserved: resolution stays observable.
        assert payload["input_refs_resolution"] == "fallback"
        assert "research_artifact" not in json.dumps(payload["input_refs"])
        assert "WARNING upper-bound violation" in captured.err

    def test_unparseable_research_id_falls_back(self, lineage_db, runs, capsys):
        conn = sqlite3.connect(lineage_db)
        conn.execute(
            "UPDATE strategies SET research_id = 'garbage-no-prefix' "
            "WHERE market_id = '4016640'"
        )
        conn.commit()
        conn.close()
        rc = mod.main(
            [
                "--market-id",
                "4016640",
                "--db",
                str(lineage_db),
                "--runs-dir",
                str(runs),
            ]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["resolution"] == "fallback"
        assert refs["fallback_reason"] == "research_id_parse_failed"

    def test_research_id_path_traversal_rejected(self, lineage_db, runs, capsys):
        # Review P2-1 (#357): run_id / candidate_key segments must be
        # pure alphanumerics — ``..`` and ``/`` never reach the
        # filesystem join; the id degrades to parse_failed fallback.
        conn = sqlite3.connect(lineage_db)
        conn.execute(
            "UPDATE strategies SET research_id = "
            "'edge-sized-v2:../evil:4016640' WHERE market_id = '4016640'"
        )
        conn.commit()
        conn.close()
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(lineage_db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["fallback_reason"] == "research_id_parse_failed"
        assert mod._parse_research_id("edge-sized-v2:../../etc:4016640") is None
        assert mod._parse_research_id("edge-sized-v2:a/b:4016640") is None
        assert mod._parse_research_id("daily-2026/09/12-m007") is None
        assert mod._parse_research_id("daily-20260912T120522Z-m0..7") is None
        # Production shapes still pass: compact timestamp and 64-hex.
        assert mod._parse_research_id("edge-sized-v2:20260912T120522Z:4016640") == (
            "20260912T120522Z",
            None,
            "4016640",
        )
        assert mod._parse_research_id("edge-sized-v2:" + "a" * 64 + ":4016640") == (
            "a" * 64,
            None,
            "4016640",
        )
        assert mod._parse_research_id("daily-20260912T120522Z-d1f34db6b66e-t2") == (
            "20260912T120522Z",
            "d1f34db6b66e",
            None,
        )

    def test_blank_research_id_is_parse_failed_not_missing_lineage(
        self, lineage_db, runs, capsys
    ):
        # Review P3-2 (#357): a present-but-blank research_id is a
        # lineage-format failure (parse_failed), not an absent lineage.
        conn = sqlite3.connect(lineage_db)
        conn.execute(
            "UPDATE strategies SET research_id = '   ' WHERE market_id = '4016640'"
        )
        conn.commit()
        conn.close()
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(lineage_db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["resolution"] == "fallback"
        assert refs["fallback_reason"] == "research_id_parse_failed"

    def test_v2_same_market_multiple_candidates_degrades(
        self, lineage_db, runs, capsys
    ):
        # Review P2-2/P3-3 (#357): a v2 run carrying TWO candidate
        # artifacts for the same market cannot be disambiguated by the
        # id — degrade to fallback instead of silently picking latest.
        (runs / "20260912T120522Z" / "research" / "m009.json").write_text(
            json.dumps(
                {"market_id": "4016640", "researched_at": "2026-09-12T20:15:00+00:00"}
            ),
            encoding="utf-8",
        )
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(lineage_db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        captured = capsys.readouterr()
        refs = json.loads(captured.out)["input_refs"]
        assert refs["resolution"] == "fallback"
        assert refs["fallback_reason"] == "exact_ambiguous"
        assert "ambiguous exact lineage" in captured.err

    def test_superseded_strategy_row_not_used_for_lineage(
        self, lineage_db, runs, capsys
    ):
        # Review P2-3 (#357): a newer superseded row must not pin stale
        # lineage over the live candidate decision.
        conn = sqlite3.connect(lineage_db)
        conn.execute(
            "INSERT OR REPLACE INTO strategies VALUES (?, ?, ?, 'paper', 0, "
            "'superseded', '2026-09-14T00:00:00Z', '{}', ?)",
            (
                "stale:4016640:home",
                "edge-sized-v2:20990101T000000Z:4016640",
                "4016640",
                "2026-09-14T23:00:00Z",
            ),
        )
        conn.commit()
        conn.close()
        rc = mod.main(
            ["--market-id", "4016640", "--db", str(lineage_db), "--runs-dir", str(runs)]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["resolution"] == "exact"
        assert refs["run_id"] == "20260912T120522Z"

    def test_legacy_v1_research_id_exact_hit(self, lineage_db, runs, capsys):
        # v1 legacy lineage (``daily-<run>-<candidate>[-t24|-t2][-fp]``)
        # is the dominant historical format — it must resolve exactly
        # too, pinning the decision's own candidate artifact.
        _insert_strategy(
            lineage_db,
            "daily-20260912T120522Z-m007-t2-d1f34db6b66e",
            "4016640",
            "2026-09-13T10:30:00Z",
        )
        rc = mod.main(
            [
                "--market-id",
                "4016640",
                "--db",
                str(lineage_db),
                "--runs-dir",
                str(runs),
            ]
        )
        assert rc == 0
        refs = json.loads(capsys.readouterr().out)["input_refs"]
        assert refs["resolution"] == "exact"
        assert refs["run_id"] == "20260912T120522Z"
        assert refs["candidate_key"] == "m007"
        assert refs["researched_at"] == "2026-09-12T20:12:00+00:00"
