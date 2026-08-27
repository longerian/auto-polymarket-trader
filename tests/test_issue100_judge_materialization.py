"""Issue #100 regressions: judge-case materialization / eligibility, discovery
idempotency (hash normalization, state fail-closed), bounded backlog, empty-
evidence fail-closed, persistence invariant, reconciliation dry-run.

Covers the 13 required regressions from the issue #100 review plan.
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

from discover_judge_cases import (  # noqa: E402
    AdjudicationStateError,
    _compute_case_hash,
    _normalize_case_hash,
    discover_pending_judge_cases,
)
from trader.dual_judge import run_dual_judge_offline  # noqa: E402
from trader.judge_materialization import (  # noqa: E402
    REASON_MISSING_CUTOFF,
    REASON_NO_EVIDENCE,
    REASON_NO_PRE_CUTOFF_EVIDENCE,
    classify_case,
    materialize_case,
)


def _make_db(tmp_path: Path, rows: list[tuple]) -> Path:
    db = tmp_path / "trader.db"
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
    conn.executemany(
        "INSERT INTO research_runs VALUES (?,?,?,?,?)", rows
    )
    conn.commit()
    conn.close()
    return db


def _row(
    case_id="case-1",
    market="mkt-1",
    phase="T24",
    created="2026-08-21T00:00:00Z",
    assessment=None,
):
    if assessment is None:
        assessment = {
            "researched_at": "2026-08-21T00:25:00Z",
            "ranking": ["home", "draw", "away"],
            "evidence": [
                {
                    "claim": "Home strong",
                    "source_url": "https://example.com",
                    "source_name": "Example",
                    "published_at": "2026-08-20T00:00:00Z",
                    "supports": "home",
                }
            ],
        }
    return (case_id, market, phase, created, json.dumps(assessment))


# ---------------------------------------------------------------------------
# A. Materialization / eligibility classification
# ---------------------------------------------------------------------------


class TestMaterialization:
    def test_m024_style_entry_keeps_evidence(self):
        """Regression 7: valid evidence survives entry → materialized case."""
        entry = _row()[0:4]
        assessment = json.loads(_row()[4])
        entry_obj = {
            "case_id": entry[0],
            "market_id": entry[1],
            "phase": entry[2],
            "cutoff_at": assessment["researched_at"],
            "research": assessment,  # evidence nested under research
        }
        result = classify_case(entry_obj)
        assert result["status"] == "READY"
        assert len(result["case"]["evidence"]) == 1

    def test_materialize_case_flattens_research(self):
        entry = {
            "case_id": "c1",
            "market_id": "m1",
            "cutoff_at": "2026-08-21T00:25:00Z",
            "research": {"evidence": [{"claim": "x"}], "ranking": ["home"]},
        }
        case = materialize_case(entry)
        assert case["evidence"] == [{"claim": "x"}]
        assert case["id"] == "c1"

    def test_raw_evidence_empty_unjudgeable(self):
        """Regression 5: raw evidence empty → UNJUDGEABLE, no judge path."""
        entry = {
            "case_id": "c-empty",
            "cutoff_at": "2026-08-21T00:25:00Z",
            "research": {"evidence": [], "researched_at": "2026-08-21T00:25:00Z"},
        }
        result = classify_case(entry)
        assert result["status"] == "UNJUDGEABLE"
        assert result["reason"] == REASON_NO_EVIDENCE

    def test_all_post_cutoff_evidence_unjudgeable(self):
        """Regression 6: non-empty raw but zero pre-cutoff → UNJUDGEABLE."""
        entry = {
            "case_id": "c-post",
            "cutoff_at": "2026-08-21T00:25:00Z",
            "research": {
                "researched_at": "2026-08-21T00:25:00Z",
                "evidence": [
                    {"claim": "future", "published_at": "2026-08-22T00:00:00Z"},
                    {"claim": "no-ts"},
                ],
            },
        }
        result = classify_case(entry)
        assert result["reason"] == REASON_NO_PRE_CUTOFF_EVIDENCE

    def test_missing_cutoff_unjudgeable(self):
        entry = {"case_id": "c-nocut", "research": {"evidence": [{"claim": "x"}]}}
        result = classify_case(entry)
        assert result["reason"] == REASON_MISSING_CUTOFF


# ---------------------------------------------------------------------------
# C. Completion hash semantics (idempotency)
# ---------------------------------------------------------------------------


class TestIdempotency:
    def _state(self, tmp_path, entries):
        p = tmp_path / "state.json"
        p.write_text(json.dumps(entries), encoding="utf-8")
        return p

    def test_completed_matching_hash_not_rediscovered(self, tmp_path):
        """Regression 1: completed + matching hash → suppressed."""
        db = _make_db(tmp_path, [_row()])
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=tmp_path / "state.json",
            fail_closed_on_state_error=False,
        )
        h = pending[0]["case_hash"]
        state = self._state(tmp_path, {
            "case-1_v1": {
                "completed": True, "all_succeeded": True,
                "case_hash": h,  # prefixed form
            }
        })
        pending2 = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=state,
        )
        assert pending2 == []

    def test_legacy_bare_hex_hash_also_suppresses(self, tmp_path):
        """Issue #100 root cause: bare-hex legacy hash must match."""
        db = _make_db(tmp_path, [_row()])
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=tmp_path / "state.json",
            fail_closed_on_state_error=False,
        )
        bare = _normalize_case_hash(pending[0]["case_hash"])
        assert pending[0]["case_hash"] != bare  # prefixed vs bare
        state = self._state(tmp_path, {
            "case-1_v1": {
                "completed": True, "all_succeeded": True,
                "case_hash": bare,
            }
        })
        pending2 = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=state,
        )
        assert pending2 == []

    def test_completed_hash_mismatch_rediscovered(self, tmp_path):
        """Regression 2: completed + hash mismatch → rediscovered."""
        db = _make_db(tmp_path, [_row()])
        state = self._state(tmp_path, {
            "case-1_v1": {
                "completed": True, "all_succeeded": True,
                "case_hash": "sha256:deadbeefdeadbeef",
            }
        })
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=state,
        )
        assert [p["case_id"] for p in pending if p["status"] == "PENDING"] == ["case-1"]

    def test_completed_missing_hash_not_silently_skipped(self, tmp_path):
        """Regression 3: completed + missing hash → rediscovered (recon)."""
        db = _make_db(tmp_path, [_row()])
        state = self._state(tmp_path, {
            "case-1_v1": {
                "completed": True, "all_succeeded": True,
                "case_hash": None,
            }
        })
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=state,
        )
        assert [p["case_id"] for p in pending if p["status"] == "PENDING"] == ["case-1"]

    def test_stable_ready_count_on_repeat(self, tmp_path):
        """Regression 8: unchanged state/data → stable READY count."""
        db = _make_db(tmp_path, [_row(), _row("case-2")])
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        r1 = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        r2 = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        ready1 = [c for c in r1 if c["status"] == "PENDING"]
        ready2 = [c for c in r2 if c["status"] == "PENDING"]
        assert len(ready1) == len(ready2) == 2

    def test_human_review_completed_never_rediscovered(self, tmp_path):
        """Regression 11: resolved human-review case not rediscovered."""
        db = _make_db(tmp_path, [_row("hr-1")])
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=tmp_path / "s0.json",
            fail_closed_on_state_error=False,
        )
        h = pending[0]["case_hash"]
        state = self._state(tmp_path, {
            "hr-1_v1": {
                "completed": True, "all_succeeded": True, "case_hash": h,
                "resolution": "human_adjudicated",
            }
        })
        pending2 = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        assert pending2 == []


# ---------------------------------------------------------------------------
# E. Missing / corrupt state fail-closed
# ---------------------------------------------------------------------------


class TestStateFailClosed:
    def test_missing_state_fails_closed(self, tmp_path):
        """Regression 4: missing state → diagnostic, no mass rediscovery."""
        db = _make_db(tmp_path, [_row()])
        with pytest.raises(AdjudicationStateError, match="not found"):
            discover_pending_judge_cases(
                db, tmp_path / "j", template_version="1",
                completion_state_path=tmp_path / "missing.json",
            )

    def test_corrupt_state_fails_closed(self, tmp_path):
        db = _make_db(tmp_path, [_row()])
        p = tmp_path / "state.json"
        p.write_text("{not json", encoding="utf-8")
        with pytest.raises(AdjudicationStateError, match="corrupt"):
            discover_pending_judge_cases(
                db, tmp_path / "j", template_version="1", completion_state_path=p
            )

    def test_bootstrap_mode_allows_missing_state(self, tmp_path):
        db = _make_db(tmp_path, [_row()])
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=tmp_path / "missing.json",
            fail_closed_on_state_error=False,
        )
        assert len(pending) == 1


# ---------------------------------------------------------------------------
# G. Bounded backlog
# ---------------------------------------------------------------------------


class TestBatchLimit:
    def test_hard_batch_limit_caps_ready_cases(self, tmp_path):
        """Regression 9: >20 judge-ready cases → capped at 20."""
        rows = [_row(f"case-{i:02d}") for i in range(30)]
        db = _make_db(tmp_path, rows)
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=state, max_batch=20,
        )
        ready = [c for c in pending if c["status"] == "PENDING"]
        assert len(ready) == 20
        # stable ordering: earliest created_at first
        assert ready[0]["case_id"] == "case-00"
        assert ready[19]["case_id"] == "case-19"

    def test_unjudgeable_not_consumed_by_batch_limit(self, tmp_path):
        rows = [
            _row("ok-1"),
            _row("bad-1", assessment={"evidence": []}),
        ]
        db = _make_db(tmp_path, rows)
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=state, max_batch=1,
        )
        statuses = {c["case_id"]: c["status"] for c in pending}
        assert statuses["ok-1"] == "PENDING"
        assert statuses["bad-1"] == "UNJUDGEABLE"  # reported, not dropped


# ---------------------------------------------------------------------------
# B. Fail closed before model execution
# ---------------------------------------------------------------------------


class TestJudgeFailClosed:
    def test_empty_blind_evidence_returns_unjudgeable(self):
        """Regression 5 (judge side): zero retained evidence → no judge path."""
        case = {
            "id": "empty-ev",
            "cutoff_at": "2026-08-21T00:25:00Z",
            "evidence": [
                {"claim": "post", "published_at": "2026-08-22T00:00:00Z"}
            ],
        }
        result = run_dual_judge_offline(
            case, judge_a_output="{}", judge_b_output="{}"
        )
        assert not result.all_succeeded
        assert any("UNJUDGEABLE" in e for e in result.errors)
        assert any("empty blind packet" in e for e in result.errors)

    def test_partial_judge_write_not_completed(self, tmp_path):
        """Regression 10: partial judge output ≠ completed."""
        from trader.dual_judge import mark_case_completed, DualJudgeResult

        result = DualJudgeResult(
            case_id="partial", decisions=(), silver=[], review=[],
            errors=("judge-b validation failed",),
        )
        with pytest.raises(ValueError, match="refusing to mark"):
            mark_case_completed("partial", "1", result, state_path=tmp_path / "s.json")


# ---------------------------------------------------------------------------
# F. Persistence invariant
# ---------------------------------------------------------------------------


class TestPersistenceInvariant:
    """F: empty-evidence research rows can exist in storage (legacy
    contract, e.g. paper fixtures), but they must never enter the judge
    queue — discovery classifies them UNJUDGEABLE deterministically.  The
    boundary invariant is enforced at discovery/ingest, pinned here.
    """

    def test_empty_evidence_db_row_reported_unjudgeable_not_judged(self, tmp_path):
        rows = [
            _row("empty-1", assessment={
                "researched_at": "2026-08-21T00:25:00Z",
                "evidence": [],
                "ranking": ["home", "draw", "away"],
            })
        ]
        db = _make_db(tmp_path, rows)
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        statuses = {c["case_id"]: c.get("status") for c in pending}
        assert statuses["empty-1"] == "UNJUDGEABLE"


# ---------------------------------------------------------------------------
# D. Historical reconciliation (dry-run default)
# ---------------------------------------------------------------------------


class TestReconciliation:
    def _bench(self, tmp_path, case_id, resolution=None):
        bench = tmp_path / "bench"
        review = bench / "review"
        review.mkdir(parents=True)
        if resolution:
            (review / f"{case_id}.json").write_text(
                json.dumps({"case_id": case_id, "resolution": resolution}),
                encoding="utf-8",
            )
        return bench

    def test_dry_run_no_state_mutation(self, tmp_path):
        from reconcile_adjudication import reconcile

        db = _make_db(tmp_path, [_row("hist-1")])
        bench = self._bench(tmp_path, "hist-1", resolution="human_adjudicated")
        state = tmp_path / "state.json"
        state.write_text(json.dumps({
            "hist-1_v1": {
                "completed": True, "all_succeeded": True,
                "case_hash": None, "resolution": "human_adjudicated",
            }
        }), encoding="utf-8")
        result = reconcile(db, bench, state, template_version="1")
        assert result["counts"]["hash_backfill_eligible"] == 1
        # dry-run: state untouched
        stored = json.loads(state.read_text())
        assert stored["hist-1_v1"]["case_hash"] is None

    def test_apply_backfill_idempotent(self, tmp_path):
        from reconcile_adjudication import apply_backfill

        state = tmp_path / "state.json"
        state.write_text(json.dumps({
            "a_v1": {"completed": True, "case_hash": None},
            "b_v1": {"completed": True, "case_hash": "sha256:existing"},
        }), encoding="utf-8")
        plan = [
            {"state_key": "a_v1", "current_hash": "sha256:aaa"},
            {"state_key": "b_v1", "current_hash": "sha256:bbb"},
        ]
        applied = apply_backfill(state, plan)
        assert applied == 1
        stored = json.loads(state.read_text())
        assert stored["a_v1"]["case_hash"] == "sha256:aaa"
        assert stored["a_v1"]["hash_backfilled"] is True
        assert stored["b_v1"]["case_hash"] == "sha256:existing"  # reviewed value wins

    def test_judge_files_without_durable_result_stay_pending(self, tmp_path):
        from reconcile_adjudication import reconcile

        db = _make_db(tmp_path, [_row("jd-1")])
        bench = self._bench(tmp_path, "jd-1", resolution=None)  # no durable result
        state = tmp_path / "state.json"
        state.write_text(json.dumps({
            "jd-1_v1": {"completed": True, "all_succeeded": True, "case_hash": None}
        }), encoding="utf-8")
        result = reconcile(db, bench, state, template_version="1")
        assert result["counts"]["hash_backfill_eligible"] == 0
        pending_ids = [p["case_id"] for p in result["detail"]["pending"]]
        assert "jd-1" in pending_ids
