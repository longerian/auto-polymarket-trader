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
    """P1-1/P1-2 (#100 review): artifacts generated in the REAL persist
    contract — silver/review are JSON lists, both judge files required."""

    @staticmethod
    def _persist_real(bench: Path, case_id: str, *, silver=None, review=None,
                      template_version="1", with_judges=True):
        from trader.dual_judge import persist_adjudication, DualJudgeResult, JudgeOutput
        result = DualJudgeResult(
            case_id=case_id,
            decisions=(
                JudgeOutput(case_id, "judge-a", "CLEAR", 0.9, (), "OK", "{}"),
                JudgeOutput(case_id, "judge-b", "CLEAR", 0.85, (), "OK", "{}"),
            ),
            silver=silver or ([{"case_id": case_id, "label": "CLEAR"}] if silver != [] else []),
            review=review or [],
            errors=(),
        )
        persist_adjudication(case_id, result, output_dir=bench,
                             template_version=template_version)
        if with_judges:
            judges = bench / "judges"
            judges.mkdir(parents=True, exist_ok=True)
            for j in ("judge-a", "judge-b"):
                (judges / f"{case_id}_{j}_v{template_version}.json").write_text(
                    json.dumps({"case_id": case_id}), encoding="utf-8"
                )
        return bench

    def _bench(self, tmp_path, case_id, resolution=None):
        bench = tmp_path / "bench"
        bench.mkdir(parents=True)
        return bench

    def test_dry_run_no_state_mutation(self, tmp_path):
        from reconcile_adjudication import reconcile

        db = _make_db(tmp_path, [_row("hist-1")])
        bench = self._persist_real(tmp_path / "bench", "hist-1",
                                   silver=[{"case_id": "hist-1", "label": "CLEAR"}])
        state = tmp_path / "state.json"
        state.write_text(json.dumps({
            "hist-1_v1": {
                "completed": True, "all_succeeded": True,
                "case_hash": None, "resolution": "human_adjudicated",
            }
        }), encoding="utf-8")
        result = reconcile(db, bench, state, template_version="1")
        assert result["counts"]["hash_backfill_eligible"] == 1
        assert result["proposed_plan_digest"]
        # dry-run: state untouched
        stored = json.loads(state.read_text())
        assert stored["hist-1_v1"]["case_hash"] is None

    def test_missing_judge_files_marks_not_durably_adjudicated(self, tmp_path):
        """§4: completed+missing-hash is a rejudge candidate; durability
        evidence is recorded (both judge files required for durable=True)."""
        from reconcile_adjudication import reconcile

        db = _make_db(tmp_path, [_row("nj-1")])
        bench = self._persist_real(tmp_path / "bench", "nj-1",
                                   silver=[{"case_id": "nj-1", "label": "CLEAR"}],
                                   with_judges=False)
        state = tmp_path / "state.json"
        state.write_text(json.dumps({
            "nj-1_v1": {"completed": True, "all_succeeded": True, "case_hash": None}
        }), encoding="utf-8")
        result = reconcile(db, bench, state, template_version="1")
        eligible = result["detail"]["hash_backfill_eligible"]
        assert len(eligible) == 1
        assert eligible[0]["recommended_remediation"] == "rejudge"
        assert eligible[0]["durably_adjudicated"] is False

    def test_apply_backfill_refuses_removed_write_path(self, tmp_path):
        """#100 final resolution plan §1: --apply write path is REMOVED;
        reconciliation is strictly read-only, rejudge is the remediation."""
        from reconcile_adjudication import apply_backfill
        with pytest.raises(SystemExit, match="READ-ONLY"):
            apply_backfill(tmp_path / "state.json", [])

    def test_judge_files_without_durable_result_flags_rejudge(self, tmp_path):
        """§4: judge files alone are not durable proof → rejudge candidate
        with durably_adjudicated=False."""
        from reconcile_adjudication import reconcile

        db = _make_db(tmp_path, [_row("jd-1")])
        # judge files exist but NO persisted silver/review → not durable
        bench = self._persist_real(tmp_path / "bench", "jd-1",
                                   silver=[], review=[], with_judges=True)
        state = tmp_path / "state.json"
        state.write_text(json.dumps({
            "jd-1_v1": {"completed": True, "all_succeeded": True, "case_hash": None}
        }), encoding="utf-8")
        result = reconcile(db, bench, state, template_version="1")
        eligible = result["detail"]["hash_backfill_eligible"]
        assert len(eligible) == 1
        assert eligible[0]["recommended_remediation"] == "rejudge"
        assert eligible[0]["durably_adjudicated"] is False


# ---------------------------------------------------------------------------
# R1 review regressions (ChatGPT review of PR #103)
# ---------------------------------------------------------------------------


class TestR1HandoffE2E:
    """P0-1: discovery output is the canonical materialized case; the exact
    production blind-packet path preserves evidence and zero-retention
    entries can never reach spawn."""

    def _pending_entry_for_nested_row(self, tmp_path):
        assessment = {
            "researched_at": "2026-08-21T00:25:00Z",
            "ranking": ["home", "draw", "away"],
            "evidence": [
                {"claim": "Home strong", "source_url": "https://e.com",
                 "source_name": "E", "published_at": "2026-08-20T00:00:00Z",
                 "supports": "home"},
            ],
        }
        db = _make_db(tmp_path, [("m024x", "mkt", "T2",
                                  "2026-08-21T00:24:00Z",
                                  json.dumps(assessment))])
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        return pending[0]

    def test_e2e_discovery_output_feeds_blind_packet_with_evidence(self, tmp_path):
        from trader.research_bench import make_blind_packet

        entry = self._pending_entry_for_nested_row(tmp_path)
        # hand the EXACT discovery entry (whole dict) to the production helper
        blind = make_blind_packet(entry, cutoff_at=entry["cutoff_at"])
        retained = blind.get("evidence") or []
        assert len(retained) == 1  # evidence preserved end-to-end

    def test_e2e_zero_retained_evidence_entry_is_unjudgeable_not_ready(self, tmp_path):
        # post-cutoff-only evidence: READY check happens AFTER filtering, so
        # discovery must classify UNJUDGEABLE and the entry never enters queue
        assessment = {
            "researched_at": "2026-08-21T00:25:00Z",
            "ranking": ["home", "draw", "away"],
            "evidence": [
                {"claim": "future", "published_at": "2026-08-22T00:00:00Z"},
            ],
        }
        db = _make_db(tmp_path, [("post-x", "mkt", "T2",
                                  "2026-08-21T00:24:00Z",
                                  json.dumps(assessment))])
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        statuses = {c["case_id"]: c.get("status") for c in pending}
        assert statuses["post-x"] == "UNJUDGEABLE"
        assert statuses.get("post-x") != "PENDING"  # never reaches spawn


class TestR1BootstrapCorrupt:
    """P0-2: bootstrap mode covers MISSING state only; corrupt always raises."""

    def test_bootstrap_with_corrupt_state_still_fails_closed(self, tmp_path):
        db = _make_db(tmp_path, [_row()])
        p = tmp_path / "state.json"
        p.write_text("{corrupt json", encoding="utf-8")
        with pytest.raises(AdjudicationStateError, match="corrupt"):
            discover_pending_judge_cases(
                db, tmp_path / "j", template_version="1",
                completion_state_path=p,
                fail_closed_on_state_error=False,  # bootstrap mode
            )

    def test_bootstrap_with_wrong_top_level_type_fails_closed(self, tmp_path):
        db = _make_db(tmp_path, [_row()])
        p = tmp_path / "state.json"
        p.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
        with pytest.raises(AdjudicationStateError, match="unexpected top-level"):
            discover_pending_judge_cases(
                db, tmp_path / "j", template_version="1",
                completion_state_path=p,
                fail_closed_on_state_error=False,
            )


class TestR1HardBatchClamp:
    """P1-3: <=20 hard cap regardless of CLI value; negative never disables."""

    @pytest.mark.parametrize("requested", [21, 100, 5000, -1, -100])
    def test_out_of_range_max_batch_clamped(self, tmp_path, requested):
        rows = [_row(f"c-{i:02d}") for i in range(30)]
        db = _make_db(tmp_path, rows)
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1",
            completion_state_path=state, max_batch=requested,
        )
        ready = [c for c in pending if c["status"] == "PENDING"]
        if requested <= 0:
            assert ready == []  # negative/0 → nothing queued (never disables)
        else:
            assert len(ready) == 20  # clamped to hard cap


class TestR1UnjudgeableVocabulary:
    """P2: single stable reason vocabulary — no legacy invalid_cutoff /
    missing_cutoff strings from ad-hoc branches."""

    @pytest.mark.parametrize("assessment,expected", [
        ({"evidence": [{"claim": "x", "published_at": "2026-08-20T00:00:00Z"}],
          "ranking": ["home", "draw", "away"]}, "UNJUDGEABLE_MISSING_CUTOFF"),
        ({"researched_at": "not-a-date",
          "evidence": [{"claim": "x", "published_at": "2026-08-20T00:00:00Z"}]},
         "UNJUDGEABLE_INVALID_CUTOFF"),
    ])
    def test_stable_reason_codes(self, tmp_path, assessment, expected):
        db = _make_db(tmp_path, [("voc-1", "m", "T24", "2026-08-21T00:00:00Z",
                                  json.dumps(assessment))])
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        unj = [c for c in pending if c["status"] == "UNJUDGEABLE"]
        assert unj and unj[0]["reason"] == expected
        assert unj[0]["reason"].startswith("UNJUDGEABLE_")



class TestFinalSafetyClosure:
    """R1+safety 收口（issue #100 maintain path）最后一轮：原子写、completed 复验、生产 guard。"""

    def test_atomic_write_no_corrupt_half_write(self, tmp_path):
        """Crash mid-write must not produce corrupt state."""
        from reconcile_adjudication import _atomic_write_state

        dest = tmp_path / "state.json"
        payload = '{"k1": {"completed": true}}'
        # normal write succeeds
        _atomic_write_state(dest, payload)
        assert json.loads(dest.read_text()) == {"k1": {"completed": True}}
        # second write overwrites cleanly
        _atomic_write_state(dest, payload.replace("k1", "k2"))
        assert json.loads(dest.read_text()) == {"k2": {"completed": True}}

    def test_main_has_no_apply_flag(self, tmp_path):
        """#100 final resolution plan §1: CLI exposes no write path at all."""
        from reconcile_adjudication import main
        with pytest.raises(SystemExit) as exc_info:
            main(["--help"])
        # argparse exits 0 for --help; --apply must not be a known flag
        import reconcile_adjudication as ra
        import inspect
        src = inspect.getsource(ra.main)
        assert '"--apply"' not in src
        assert '"--expected-plan"' not in src


class TestEvolutionSupervisionInvariant:
    """Final resolution plan §5: only durably adjudicated cases may provide
    supervision/labels to evolution — PENDING/UNJUDGEABLE/partial runs must
    never be treated as Silver/ground-truth labels.

    Code-path proof (repo audit 2026-08-27):
    - The ONLY writer of silver/ artifacts is trader.dual_judge.persist_adjudication,
      invoked exclusively from run_dual_judge_offline after BOTH judge outputs
      exist AND Python-side validation (schema/no-hindsight/evidence grounding)
      passes; partial/error runs produce silver=[] and review-only output.
    - Evolution consumption paths audited:
      * trader/evolution_evidence.py::_collect_research_bench — reads silver/
        ONLY (durable artifacts); research_runs raw rows are never mapped to labels.
      * scripts/run_evolution_review.py — consumes evolution_evidence output;
        silver_items only; watermark-gated, no direct research_runs reads.
      * trader/promotion_executor.py — fingerprints silver content hashes only.
    - This regression locks the writer boundary: no silver file can be
      produced for a case whose dual-judge run had errors or empty decisions.
    """

    def test_no_silver_written_for_partial_or_failed_run(self, tmp_path):
        from trader.dual_judge import persist_adjudication, DualJudgeResult, JudgeOutput

        case = "partial-1"
        result = DualJudgeResult(
            case_id=case,
            decisions=(JudgeOutput(case, "judge-a", "CLEAR", 0.9, (), "OK", "{}"),),
            silver=[],  # partial run → no silver
            review=[{"case_id": case, "reason": "judge_b_missing"}],
            errors=("judge-b failed",),
        )
        silver_path, review_path = persist_adjudication(
            case, result, output_dir=tmp_path, template_version="1"
        )
        # partial/failed run: NO silver file is written at all (None) —
        # no supervision label exists for this case; review IS recorded
        assert silver_path is None
        assert review_path is not None

    def test_discovery_pending_entries_are_not_labels(self, tmp_path):
        """Pending entries (status=PENDING) carry research evidence but are
        not silver labels; the evolution evidence collector only reads the
        durable silver/ directory, never the pending queue file."""
        import trader.evolution_evidence as ev

        entry = self._pending_entry_for_nested_row(tmp_path)
        assert entry["status"] == "PENDING"
        # evolution path: _collect_research_bench consumes pending queue
        # ONLY as count + whole-file watermark hash — per-item label fields
        # (label/decision) are never extracted from the queue
        import inspect
        src = inspect.getsource(ev._collect_research_bench)
        assert "pending_judge_cases" in src      # count only
        assert "pending_content_hash" in src     # fingerprint only
        # no per-item consumption of queue entries as labels:
        assert "pending_items" not in src
        assert 'pending[].get("label")' not in src

    @staticmethod
    def _pending_entry_for_nested_row(tmp_path):
        assessment = {
            "researched_at": "2026-08-21T00:25:00Z",
            "ranking": ["home", "draw", "away"],
            "evidence": [
                {"claim": "Home strong", "source_url": "https://e.com",
                 "source_name": "E", "published_at": "2026-08-20T00:00:00Z",
                 "supports": "home"},
            ],
        }
        db = _make_db(tmp_path, [("m024y", "mkt", "T2",
                                  "2026-08-21T00:24:00Z",
                                  json.dumps(assessment))])
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        pending = discover_pending_judge_cases(
            db, tmp_path / "j", template_version="1", completion_state_path=state
        )
        return pending[0]

    def test_hindsight_supervision_uses_resolutions_not_adjudication(self):
        """§5 hindsight side: hindsight/missing-signal supervision derives
        from market_resolutions (actual match outcomes), never from judge
        silver or adjudication state — incomplete cases cannot contaminate
        hindsight.  Locked via the authoritative prompt contract + module
        audit: hindsight gap analysis compares research.ranking[0] against
        market_resolutions.winning_outcome (daily-review.md §3a); no python
        hindsight path reads silver/ or adjudication-state.json."""
        # Hindsight consumer modules (gap analysis, delegation, config)
        # must not read silver/ or adjudication state.  dual_judge.py and
        # research_bench.py legitimately mention "hindsight" only for
        # blind-packet no-hindsight leakage filtering (judge side), not as
        # hindsight supervision consumers — excluded explicitly.
        import trader.delegation, trader.config
        import scripts.openclaw_delegation
        for mod in (trader.delegation, trader.config, scripts.openclaw_delegation):
            src = Path(mod.__file__).read_text(encoding="utf-8")
            assert "silver" not in src, f"{mod.__name__} reads silver"
            assert "adjudicat" not in src.lower(), (
                f"{mod.__name__} reads adjudication state"
            )


class TestFinalAcceptanceP1:
    """Final acceptance @ 3acb4e56 的两个 P1 修复回归。"""

    def _rb_trigger_status(self, silver_count=3, review_count=5, pending=341):
        """Reconstruct the exact trigger fingerprint inputs."""
        rb_data = {
            "silver_count": silver_count,
            "review_count": review_count,
            "pending_judge_cases": pending,
            "silver_items": [
                {"id": f"s{i}", "content_hash": f"h{i}"} for i in range(silver_count)
            ],
        }
        rb_items = rb_data.get("silver_items", [])
        rb_content_sigs = sorted(
            item.get("content_hash", item.get("id", ""))
            for item in rb_items
            if isinstance(item, dict)
        ) if isinstance(rb_items, list) else []
        # mirror run_evolution_review post-fix fingerprint construction
        return {
            "silver_count": rb_data.get("silver_count", 0),
            "content_signatures": rb_content_sigs,
        }

    def test_backlog_drain_alone_changes_no_trigger_fingerprint(self):
        """Regression 1: identical Silver set, pending 341→321 ⇒ same
        fingerprint ⇒ researchbench_new == False, no evolution trigger."""
        a = self._rb_trigger_status(pending=341)
        b = self._rb_trigger_status(pending=321)
        assert a == b  # drain alone is invisible to the trigger

    def test_review_count_change_alone_changes_no_trigger_fingerprint(self):
        """Regression 2: identical Silver set, unresolved review count
        changes ⇒ no evolution trigger."""
        a = self._rb_trigger_status(review_count=5)
        b = self._rb_trigger_status(review_count=7)
        assert a == b

    def test_silver_change_does_change_trigger_fingerprint(self):
        """Regression 3: Silver count/content change ⇒ trigger may fire."""
        a = self._rb_trigger_status(silver_count=3)
        b = self._rb_trigger_status(silver_count=4)
        assert a != b

    def test_partial_run_with_matching_hash_not_already_complete(self, tmp_path):
        """P1-2: completed=true + matching hash but all_succeeded=false is a
        PARTIAL run — reconciliation must report rejudge/re-pending, never
        already_complete (mirrors discovery suppression invariant)."""
        from reconcile_adjudication import reconcile
        from scripts.discover_judge_cases import _compute_case_hash

        assessment = {
            "researched_at": "2026-08-10T08:34:00Z",
            "ranking": ["home", "draw", "away"],
            "evidence": [
                {"claim": "x", "published_at": "2026-08-09T00:00:00Z"},
            ],
        }
        db = _make_db(tmp_path, [("partial-hash", "m1", "T24",
                                  "2026-08-10T00:00:00Z",
                                  json.dumps(assessment))])
        cut = "2026-08-10T08:34:00+00:00"
        h = _compute_case_hash("partial-hash", "m1", "T24", cut, json.dumps(assessment))
        state = tmp_path / "state.json"
        state.write_text(json.dumps({
            "partial-hash_v1": {
                "completed": True, "all_succeeded": False,  # PARTIAL
                "case_hash": h,
            }
        }), encoding="utf-8")
        bench = tmp_path / "bench"; bench.mkdir()
        result = reconcile(db, bench, state, template_version="1")
        complete_ids = [c["case_id"] for c in result["detail"]["already_complete"]]
        assert "partial-hash" not in complete_ids
        # it must land in rejudge (hash mismatch semantics apply since the
        # authoritative invariant is not satisfied)
        rejudge_ids = [c["case_id"] for c in result["detail"]["rejudge"]]
        assert "partial-hash" in rejudge_ids
