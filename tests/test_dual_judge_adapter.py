"""Issue #142 P1-D regressions: deterministic Dual-Judge prepare/finalize
adapter (``scripts/prepare_dual_judge.py`` / ``scripts/finalize_dual_judge.py``).

Covers:
- prepare: discovery reuse, spawn-plan shape, deterministic packet paths,
  idempotent overwrite, UNJUDGEABLE gating (no spawn), and the
  **fail-closed empty-blind-packet guard** (the 2026-09-04 21:00 incident
  root cause: a heredoc-written 0-byte prompt file must never spawn judges);
- finalize: schema validation, adjudication, provenance-required
  persistence, completion marking (only all_succeeded), delivery bundle
  composition via ``trader.dual_judge_delivery``;
- completion-state idempotency across the prepare → finalize cycle.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import finalize_dual_judge as fdj  # noqa: E402
import prepare_dual_judge as pdj  # noqa: E402

from trader.dual_judge import load_adjudication_state  # noqa: E402


def _make_db(tmp_path: Path, rows: list[tuple]) -> Path:
    db = tmp_path / "trader.db"
    if db.exists():
        db.unlink()
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY, market_id TEXT NOT NULL,
            phase TEXT NOT NULL, created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL
        );
        """
    )
    conn.executemany("INSERT INTO research_runs VALUES (?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    return db


def _assessment():
    return {
        "researched_at": "2026-08-21T00:25:00Z",
        "ranking": ["home", "draw", "away"],
        "evidence": [
            {
                "claim": "Home strong",
                "source_url": "https://a.example",
                "source_name": "Alpha",
                "published_at": "2026-08-20T00:00:00Z",
                "supports": "home",
            },
            {
                "claim": "Away weak",
                "source_url": "https://b.example",
                "source_name": "Beta",
                "published_at": "2026-08-20T01:00:00Z",
                "supports": "home",
            },
            {
                "claim": "Form good",
                "source_url": "https://c.example",
                "source_name": "Gamma",
                "published_at": "2026-08-19T00:00:00Z",
                "supports": "home",
            },
        ],
    }


def _row(case_id="c1", market="m1", assessment=None):
    return (
        case_id,
        market,
        "T24",
        "2026-08-21T00:00:00Z",
        json.dumps(assessment if assessment is not None else _assessment()),
    )


def _paths(tmp_path: Path):
    return {
        "judges_dir": tmp_path / "judges",
        "blind_dir": tmp_path / "blind-tmp",
        "plan_path": tmp_path / "dual-judge-plan.json",
        "state_path": tmp_path / "adjudication-state.json",
    }


def _prepare(tmp_path: Path, rows=None):
    p = _paths(tmp_path)
    p["state_path"].write_text("{}\n", encoding="utf-8")
    db = _make_db(tmp_path, rows if rows is not None else [_row()])
    plan, code = pdj.run_prepare(
        db,
        judges_dir=p["judges_dir"],
        blind_dir=p["blind_dir"],
        plan_path=p["plan_path"],
        completion_state=p["state_path"],
    )
    assert code == 0
    return plan, p


def _write_judge_outputs(p: dict, case_id="c1", version="1"):
    p["judges_dir"].mkdir(parents=True, exist_ok=True)
    for judge_id, conf in (("judge-a", 0.9), ("judge-b", 0.88)):
        (p["judges_dir"] / f"{case_id}_{judge_id}_v{version}.json").write_text(
            json.dumps({
                "case_id": case_id,
                "judge_id": judge_id,
                "label": "CLEAR",
                "confidence": conf,
                "material_evidence_ids": [
                    "evidence-0-alpha",
                    "evidence-1-beta",
                    "evidence-2-gamma",
                ],
                "rationale": "ok",
            }),
            encoding="utf-8",
        )


def _provenance_path(tmp_path: Path):
    path = tmp_path / "prov.json"
    path.write_text(
        json.dumps({
            j: {"session_key": f"s-{j}", "run_id": f"r-{j}", "model": "glm"}
            for j in ("judge-a", "judge-b")
        }),
        encoding="utf-8",
    )
    return path


# ---------------------------------------------------------------------------
# Prepare
# ---------------------------------------------------------------------------

class TestPrepare:
    def test_plan_and_spawn_tasks(self, tmp_path):
        plan, p = _prepare(tmp_path)
        assert plan["summary"]["ready"] == 1
        assert plan["summary"]["spawn_tasks"] == 2
        entry = plan["ready"][0]
        assert entry["case_id"] == "c1"
        assert entry["evidence"], "plan READY entries carry top-level evidence"
        tasks = plan["spawn_tasks"]
        assert {t["judge_id"] for t in tasks} == {"judge-a", "judge-b"}
        assert {t["agent_id"] for t in tasks} == {
            "polymarket-judge-a", "polymarket-judge-b",
        }
        for task in tasks:
            packet = Path(task["packet_path"])
            assert packet.exists()
            assert packet.read_text(encoding="utf-8").strip()
            assert packet.parent == p["blind_dir"]
            assert packet.name == f"c1_{task['judge_id']}_v1.md"
            assert task["expected_output_path"].endswith(
                f"/judges/c1_{task['judge_id']}_v1.json"
            )
        # plan file itself is persisted and loadable by finalize
        assert json.loads(p["plan_path"].read_text(encoding="utf-8"))["schema"] == (
            "dual-judge-plan/1"
        )

    def test_idempotent_overwrite(self, tmp_path):
        _prepare(tmp_path)
        packet = tmp_path / "blind-tmp" / "c1_judge-a_v1.md"
        first_mtime = packet.stat().st_mtime_ns
        first_content = packet.read_text(encoding="utf-8")
        plan2, _ = _prepare(tmp_path)
        assert plan2["summary"]["ready"] == 1
        assert packet.read_text(encoding="utf-8") == first_content
        assert packet.stat().st_mtime_ns >= first_mtime
        assert len(list((tmp_path / "blind-tmp").glob("*.md"))) == 2

    def test_unjudgeable_no_spawn(self, tmp_path):
        empty_evidence = {"researched_at": "2026-08-21T00:25:00Z", "evidence": []}
        no_cutoff = {"evidence": _assessment()["evidence"]}
        plan, p = _prepare(
            tmp_path,
            rows=[_row("c-ok"), _row("c-empty", assessment=empty_evidence),
                  _row("c-nocut", assessment=no_cutoff)],
        )
        reasons = {u["case_id"]: u["reason"] for u in plan["unjudgeable"]}
        assert "c-empty" in reasons
        assert "c-nocut" in reasons
        spawned = {t["case_id"] for t in plan["spawn_tasks"]}
        assert spawned == {"c-ok"}
        for case_id in ("c-empty", "c-nocut"):
            assert not list((tmp_path / "blind-tmp").glob(f"{case_id}_*.md"))

    def test_zero_retained_pre_cutoff_evidence_gate(self, tmp_path):
        # Raw evidence non-empty but ALL post-cutoff → retained evidence is
        # empty after blind filtering → execution-side gate must refuse spawn.
        post_cutoff = {
            "researched_at": "2026-08-21T00:25:00Z",
            "evidence": [
                {
                    "claim": "Late item",
                    "source_url": "https://a.example",
                    "source_name": "Alpha",
                    "published_at": "2026-08-22T00:00:00Z",
                }
            ],
        }
        plan, p = _prepare(tmp_path, rows=[_row("c-post", assessment=post_cutoff)])
        assert [u["case_id"] for u in plan["unjudgeable"]] == ["c-post"]
        assert plan["spawn_tasks"] == []
        assert not list((tmp_path / "blind-tmp").glob("*.md"))

    def test_empty_blind_packet_file_fails_closed(self, tmp_path, monkeypatch):
        """2026-09-04 incident regression: a 0-byte packet never spawns.

        The orchestration layer once wrote a 0-byte heredoc blind packet
        (tmp-blind0.md) and the judge failed on it, escalating to a whole
        daily-review run error. The adapter must catch an empty
        materialization, remove the artifact, and keep the case out of the
        spawn plan as an explicit ERROR.
        """
        monkeypatch.setattr(
            pdj, "format_blind_packet_for_prompt", lambda *a, **k: ""
        )
        plan, p = _prepare(tmp_path)
        assert plan["summary"]["ready"] == 0
        assert plan["summary"]["spawn_tasks"] == 0
        assert plan["summary"]["errors"] == 1
        err = plan["errors"][0]
        assert err["case_id"] == "c1"
        assert "empty" in err["reason"]
        # fail-closed cleanup: no 0-byte artifact survives on disk
        assert not list((tmp_path / "blind-tmp").glob("*.md"))

    def test_whitespace_packet_fails_closed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            pdj, "format_blind_packet_for_prompt", lambda *a, **k: "  \n\t"
        )
        plan, p = _prepare(tmp_path)
        assert plan["summary"]["errors"] == 1
        assert plan["spawn_tasks"] == []

    def test_missing_state_fails_closed(self, tmp_path):
        p = _paths(tmp_path)
        # No state file created; production prepare must refuse (exit path is
        # the discovery AdjudicationStateError, re-raised through main()).
        db = _make_db(tmp_path, [_row()])
        from discover_judge_cases import AdjudicationStateError

        with pytest.raises(AdjudicationStateError):
            pdj.run_prepare(
                db,
                judges_dir=p["judges_dir"],
                blind_dir=p["blind_dir"],
                plan_path=p["plan_path"],
                completion_state=p["state_path"],
            )


# ---------------------------------------------------------------------------
# Finalize
# ---------------------------------------------------------------------------

class TestFinalize:
    def test_happy_path_completes_and_persists(self, tmp_path):
        plan, p = _prepare(tmp_path)
        _write_judge_outputs(p)
        report, code = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=_provenance_path(tmp_path),
        )
        assert code == 0
        assert report["summary"]["cases"] == 1
        assert report["summary"]["completed"] == 1
        outcome = report["outcomes"][0]
        assert outcome["status"] == "OK"
        # completion state written with hash binding
        state = load_adjudication_state(p["state_path"])
        entry = state["c1_v1"]
        assert entry["completed"] is True
        assert entry["all_succeeded"] is True
        assert entry["case_hash"] == plan["ready"][0]["case_hash"]
        # persisted judge outputs carry externally-bound provenance
        stored = json.loads(
            (p["judges_dir"] / "c1_judge-a_v1.json").read_text(encoding="utf-8")
        )
        assert stored["provenance"]["session_key"] == "s-judge-a"
        assert stored["provenance"]["run_id"] == "r-judge-a"
        # delivery bundle is composed from normalized fields only
        delivery = report["delivery"]
        assert delivery["polymarket_aggregate"].startswith("Dual-Judge：")
        assert delivery["send_evolve"] is True

    def test_completed_case_suppressed_on_next_prepare(self, tmp_path):
        plan, p = _prepare(tmp_path)
        _write_judge_outputs(p)
        fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=_provenance_path(tmp_path),
        )
        plan2, _ = pdj.run_prepare(
            _make_db(tmp_path, [_row()]),  # DB rebuilt with same content
            judges_dir=p["judges_dir"],
            blind_dir=p["blind_dir"],
            plan_path=p["plan_path"],
            completion_state=p["state_path"],
        )
        assert plan2["summary"]["ready"] == 0
        assert plan2["spawn_tasks"] == []

    def test_missing_judge_output_is_retryable_error(self, tmp_path):
        plan, p = _prepare(tmp_path)
        # Only judge-a writes output; judge-b file missing.
        p["judges_dir"].mkdir(parents=True, exist_ok=True)
        (p["judges_dir"] / "c1_judge-a_v1.json").write_text(
            json.dumps({
                "case_id": "c1", "judge_id": "judge-a", "label": "CLEAR",
                "confidence": 0.9, "material_evidence_ids": ["evidence-0-alpha"],
                "rationale": "ok",
            }),
            encoding="utf-8",
        )
        report, _ = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=_provenance_path(tmp_path),
        )
        outcome = report["outcomes"][0]
        assert outcome["status"] == "ERROR"
        assert outcome["completed"] is False
        assert any("judge-b" in e for e in outcome["errors"])
        # not marked completed → retryable
        assert load_adjudication_state(p["state_path"]) == {}

    def test_empty_judge_output_file_is_error(self, tmp_path):
        plan, p = _prepare(tmp_path)
        p["judges_dir"].mkdir(parents=True, exist_ok=True)
        (p["judges_dir"] / "c1_judge-a_v1.json").write_text("", encoding="utf-8")
        (p["judges_dir"] / "c1_judge-b_v1.json").write_text("{}", encoding="utf-8")
        report, _ = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=_provenance_path(tmp_path),
        )
        outcome = report["outcomes"][0]
        assert outcome["status"] == "ERROR"
        assert outcome["completed"] is False
        assert any("empty" in e for e in outcome["errors"])

    def test_invalid_schema_not_completed(self, tmp_path):
        plan, p = _prepare(tmp_path)
        p["judges_dir"].mkdir(parents=True, exist_ok=True)
        for judge_id in ("judge-a", "judge-b"):
            (p["judges_dir"] / f"c1_{judge_id}_v1.json").write_text(
                json.dumps({
                    "case_id": "WRONG-CASE",  # mismatch
                    "judge_id": judge_id,
                    "label": "CLEAR",
                    "confidence": 0.9,
                    "material_evidence_ids": [],
                    "rationale": "x",
                }),
                encoding="utf-8",
            )
        report, _ = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=_provenance_path(tmp_path),
        )
        outcome = report["outcomes"][0]
        assert outcome["status"] == "ERROR"
        assert outcome["completed"] is False
        assert load_adjudication_state(p["state_path"]) == {}

    def test_missing_provenance_blocks_completion(self, tmp_path):
        plan, p = _prepare(tmp_path)
        _write_judge_outputs(p)
        report, _ = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=None,
        )
        outcome = report["outcomes"][0]
        assert outcome["status"] == "ERROR"
        assert outcome["completed"] is False
        assert any("provenance" in e for e in outcome["errors"])
        assert load_adjudication_state(p["state_path"]) == {}
        # diagnostics escape hatch still allows completion
        report2, _ = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=None,
            require_provenance=False,
        )
        assert report2["summary"]["completed"] == 1

    def test_partial_validation_records_error_and_delivery(self, tmp_path):
        plan, p = _prepare(tmp_path)
        _write_judge_outputs(p)
        # corrupt judge-b output after prepare
        (p["judges_dir"] / "c1_judge-b_v1.json").write_text(
            json.dumps({
                "case_id": "c1", "judge_id": "judge-b",
                "label": "NOT-A-LABEL", "confidence": 0.5,
                "material_evidence_ids": [], "rationale": "x",
            }),
            encoding="utf-8",
        )
        report, _ = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=_provenance_path(tmp_path),
        )
        outcome = report["outcomes"][0]
        assert outcome["status"] == "ERROR"
        assert outcome["completed"] is False
        # delivery bundle still carries the short pipeline error summary
        assert report["delivery"]["evolve_error_lines"]
        assert report["delivery"]["send_evolve"] is True

    def test_plan_missing_or_corrupt_fails_closed(self, tmp_path):
        with pytest.raises(fdj.PlanError):
            fdj.run_finalize(tmp_path / "nope.json")
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with pytest.raises(fdj.PlanError):
            fdj.run_finalize(bad)
        wrong = tmp_path / "wrong.json"
        wrong.write_text(json.dumps({"schema": "other/1"}), encoding="utf-8")
        with pytest.raises(fdj.PlanError):
            fdj.run_finalize(wrong)

    def test_case_id_filter(self, tmp_path):
        plan, p = _prepare(tmp_path, rows=[_row("c1"), _row("c2", market="m2")])
        _write_judge_outputs(p, case_id="c1")
        _write_judge_outputs(p, case_id="c2")
        report, _ = fdj.run_finalize(
            p["plan_path"],
            judges_dir=p["judges_dir"],
            state_path=p["state_path"],
            provenance_path=_provenance_path(tmp_path),
            case_ids=["c1"],
        )
        assert [o["case_id"] for o in report["outcomes"]] == ["c1"]
        assert report["summary"]["completed"] == 1
