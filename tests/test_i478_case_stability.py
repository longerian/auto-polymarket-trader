"""Issue #478 regression: dual-judge case-identity stability.

Production failure (2026-10): the T-24 re-research path re-ran prepare for
the daily-20260918 batch every night. Each pass minted a fresh
``-t24-<fingerprint>`` research_runs row id (the fingerprint hashes the
run's research artifact BYTES, which drift on every re-edit), so the same
semantic case (batch + subject + market + cutoff) got a NEW case_id and a
re-computed blind-packet digest each night. The previous night's legally
collected judge transcripts became orphans, audit_spawn_vs_transcripts
(#260) reported expected 12 / found 0 forever, and the respawn planner
re-spawned every night — an infinite loop.

Pinned here:

1. **P1 identity pinning**: repeated prepare passes over drifting sibling
   rows reuse the FIRST-seen case_id + frozen packet (digest byte-stable);
   already-judged families (both transcripts on disk) suppress drifting
   siblings instead of re-spawning them.
2. **Reconciliation**: a pending drifting sibling whose variant base +
   market + cutoff matches a fully-judged transcript family on disk is
   matched and suppressed (revives the old transcripts — no re-judge);
   a non-matching family (different cutoff) does NOT match and stays a
   normal pending case for respawn.
3. **P2 confirm-emitted artifact verification**: ``--confirm-emitted``
   records ``artifact_verified`` from the judges/ dir; a still-missing
   transcript past the grace window escalates to ``respawn-failed`` with
   an ALERT instead of being silently accepted as emitted.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.prepare_dual_judge import (  # noqa: E402
    build_judge_task_plan,
    semantic_case_key,
)
from scripts.respawn_missing_judges import confirm_emitted  # noqa: E402
from trader.dual_judge import extract_packet_digest  # noqa: E402

UTC = timezone.utc
CUTOFF = "2026-09-18T12:06:15.781020+00:00"


# ---------------------------------------------------------------------------
# fixtures (mirror tests/test_issue218_blind_packet_inline.py)
# ---------------------------------------------------------------------------

def _assessment(cutoff: str = CUTOFF, claim: str = "Home starter available"):
    return {
        "cutoff_at": cutoff,
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away has a transition threat.",
        "evidence": [
            {
                "claim": claim,
                "source_url": "https://club.example/a",
                "source_name": "Club",
                "published_at": "2026-09-18T08:00:00Z",
            },
        ],
        "veto_reasons": [],
        "limitations": [],
        "final_score": "2-1",  # hindsight — must never reach the packet
    }


def _make_db(db_path: Path, rows: list[tuple[str, str, dict]]) -> None:
    """rows: (case_id, market_id, assessment) — created_at ordered by list."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE research_runs (
          id TEXT PRIMARY KEY,
          market_id TEXT NOT NULL,
          phase TEXT NOT NULL,
          created_at TEXT NOT NULL,
          assessment_json TEXT NOT NULL
        )
        """
    )
    for i, (case_id, market_id, assessment) in enumerate(rows):
        conn.execute(
            "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                case_id,
                market_id,
                "t24",
                f"2026-09-18T1{i % 10}:00:00Z",
                json.dumps(assessment, ensure_ascii=False),
            ),
        )
    conn.commit()
    conn.close()


def _bench(tmp_path: Path) -> Path:
    bench = tmp_path / "bench"
    bench.mkdir()
    return bench


def _write_transcripts(judges_dir: Path, case_id: str) -> None:
    judges_dir.mkdir(parents=True, exist_ok=True)
    for judge in ("judge-a", "judge-b"):
        (judges_dir / f"{case_id}_{judge}_v1.json").write_text(
            json.dumps({"case_id": case_id, "judge_id": judge}) + "\n",
            encoding="utf-8",
        )


def _plan_digests(plan: dict) -> dict[str, str]:
    return {
        spawn["judge_id"]: extract_packet_digest(spawn["blind_packet_md"])
        for spawn in plan["cases"][0]["spawn"]
    }


OLD_ID = "daily-20260918T000408Z-m007-t24-c729e91898a5"
NEW_ID = "daily-20260918T000408Z-m007-t24-399737eecd68"
DRIFTED_ID = "daily-20260918T000408Z-m007-t24-a11223344556"


# ---------------------------------------------------------------------------
# 1. P1: repeated prepare never changes an existing case_id / digest
# ---------------------------------------------------------------------------

class TestPrepareIdentityStability:
    @pytest.mark.parametrize("drift_claim", ["Home starter available", "Edited claim"])
    def test_repeat_prepare_pins_case_id_and_digest(self, tmp_path, drift_claim):
        db = tmp_path / "trader.db"
        _make_db(db, [(OLD_ID, "4273050", _assessment())])
        bench = _bench(tmp_path)

        plan1, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        assert plan1["counts"]["ready"] == 1
        assert plan1["cases"][0]["case_id"] == OLD_ID
        digests1 = _plan_digests(plan1)

        # Next night: the same case re-researched → NEW sibling row id with
        # drifted content (different evidence claim ⇒ different hash).
        conn = sqlite3.connect(db)
        conn.execute(
            "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                DRIFTED_ID, "4273050", "t24", "2026-10-25T01:00:00Z",
                json.dumps(_assessment(claim=drift_claim), ensure_ascii=False),
            ),
        )
        conn.commit()
        conn.close()

        plan2, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        # Identity pinned: same case_id, byte-stable digest, ONE spawn case.
        assert plan2["counts"]["ready"] == 1
        assert plan2["cases"][0]["case_id"] == OLD_ID
        assert _plan_digests(plan2) == digests1
        # The drifting sibling was superseded by the pinned identity —
        # recorded as a semantic duplicate (never re-spawned).
        superseded = {
            (p["case_id"], p["superseded_case_id"])
            for rec in (plan2["identity_pinned"], plan2["identity_suppressed"])
            for p in rec
        }
        assert (OLD_ID, DRIFTED_ID) in superseded

    def test_judged_family_suppresses_drifting_sibling(self, tmp_path):
        db = tmp_path / "trader.db"
        _make_db(db, [(OLD_ID, "4273050", _assessment())])
        bench = _bench(tmp_path)
        _write_transcripts(bench / "judges", OLD_ID)

        plan, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        assert plan["counts"]["ready"] == 0
        # NOTE: with no completion state, discovery itself suppresses the
        # judged OLD_ID row via transcript file existence — nothing reaches
        # the identity layer on night 1 (ready==0 is the contract).

        # Night 2: fresh drifting sibling row for the same semantic case.
        conn = sqlite3.connect(db)
        conn.execute(
            "INSERT INTO research_runs (id, market_id, phase, created_at, assessment_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                DRIFTED_ID, "4273050", "t24", "2026-10-25T01:00:00Z",
                json.dumps(_assessment(claim="drifted"), ensure_ascii=False),
            ),
        )
        conn.commit()
        conn.close()

        plan2, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        assert plan2["counts"]["ready"] == 0
        assert {
            s["case_id"] for s in plan2["identity_suppressed"]
        } == {OLD_ID}
        assert {
            s["superseded_case_id"] for s in plan2["identity_suppressed"]
        } == {DRIFTED_ID}

    def test_semantic_key_ignores_variant_suffix(self):
        a = semantic_case_key(OLD_ID, "4273050", CUTOFF)
        b = semantic_case_key(NEW_ID, "4273050", CUTOFF)
        assert a == b
        assert semantic_case_key(NEW_ID, "4273051", CUTOFF) != b
        assert semantic_case_key(NEW_ID, "4273050", "2026-09-19T00:00:00Z") != b


# ---------------------------------------------------------------------------
# 2. Reconciliation: match / no-match branches
# ---------------------------------------------------------------------------

class TestReconciliation:
    def test_match_suppresses_new_sibling_without_rejudge(self, tmp_path):
        """Old sibling fully judged (transcripts on disk, same market +
        cutoff) → the new drifting sibling is matched and suppressed; the
        old transcripts are revived, no respawn needed."""
        db = tmp_path / "trader.db"
        _make_db(db, [
            (OLD_ID, "4273050", _assessment()),
            (NEW_ID, "4273050", _assessment(claim="nightly drift")),
        ])
        bench = _bench(tmp_path)
        # Discovery (no completion state) suppresses OLD_ID itself via file
        # existence; the transcripts on disk are the reconciliation anchor.
        _write_transcripts(bench / "judges", OLD_ID)

        plan, _ = build_judge_task_plan(
            db, bench, bootstrap_state=True, reconcile=True
        )
        assert plan["counts"]["ready"] == 0
        assert {
            s["case_id"] for s in plan["identity_suppressed"]
        } == {OLD_ID}
        assert {
            s["superseded_case_id"] for s in plan["identity_suppressed"]
        } == {NEW_ID}
        # Journal trail recorded (idempotent on re-run).
        journal = bench / "respawn-journal.jsonl"
        events = [json.loads(l) for l in journal.read_text().splitlines()]
        assert any(e["event"] == "reconciled-suppressed" for e in events)

    def test_no_match_on_different_cutoff_stays_pending(self, tmp_path):
        """Sibling transcripts with a DIFFERENT cutoff are a different
        case (t0 vs t24 phases) — no fuzzy match, the pending case stays
        ready for normal judging/respawn."""
        db = tmp_path / "trader.db"
        _make_db(db, [
            (OLD_ID, "4273050", _assessment(cutoff="2026-09-17T00:00:00Z")),
            (NEW_ID, "4273050", _assessment()),
        ])
        bench = _bench(tmp_path)
        _write_transcripts(bench / "judges", OLD_ID)

        plan, _ = build_judge_task_plan(
            db, bench, bootstrap_state=True, reconcile=True
        )
        assert plan["counts"]["ready"] == 1
        assert plan["cases"][0]["case_id"] == NEW_ID
        assert plan["identity_suppressed"] == []

    def test_orphan_transcripts_without_db_row_do_not_match(self, tmp_path):
        """Fail-closed: a transcript family whose research row is gone from
        the DB cannot be verified (market/cutoff unknown) → never pins."""
        db = tmp_path / "trader.db"
        _make_db(db, [(NEW_ID, "4273050", _assessment())])
        bench = _bench(tmp_path)
        _write_transcripts(bench / "judges", "daily-20260918T000408Z-m007-t24-dead00000000")

        plan, _ = build_judge_task_plan(
            db, bench, bootstrap_state=True, reconcile=True
        )
        assert plan["counts"]["ready"] == 1
        assert plan["cases"][0]["case_id"] == NEW_ID

    def test_dry_run_writes_nothing(self, tmp_path, capsys):
        db = tmp_path / "trader.db"
        _make_db(db, [
            (OLD_ID, "4273050", _assessment()),
            (NEW_ID, "4273050", _assessment(claim="drift")),
        ])
        bench = _bench(tmp_path)
        _write_transcripts(bench / "judges", OLD_ID)

        plan, _ = build_judge_task_plan(
            db, bench, bootstrap_state=True, reconcile=True, dry_run=True
        )
        assert plan["counts"]["ready"] == 0
        assert not (bench / "case-identity-registry.json").exists()
        assert not (bench / "respawn-journal.jsonl").exists()
        assert not (bench / "judge-plan.json").exists()
        assert "RECONCILE: reconciled-suppressed" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# 3. P2: confirm-emitted artifact verification
# ---------------------------------------------------------------------------

def _confirm_env(tmp_path: Path):
    plan = {"cases": [], "judge_ids": ["judge-a", "judge-b"], "counts": {"ready": 0}}
    plan_path = tmp_path / "judge-plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    tasks = [
        {"case_id": OLD_ID, "judge_id": "judge-a", "attempt": 1},
        {"case_id": OLD_ID, "judge_id": "judge-b", "attempt": 1},
    ]
    tasks_path = tmp_path / "respawn-tasks.json"
    tasks_path.write_text(json.dumps(tasks), encoding="utf-8")
    journal = tmp_path / "respawn-journal.jsonl"
    judges_dir = tmp_path / "judges"
    judges_dir.mkdir()  # exists in production; empty = no artifacts yet
    return plan_path, tasks_path, journal, judges_dir, tasks


def _journal_events(journal: Path) -> list[dict]:
    return [json.loads(l) for l in journal.read_text().splitlines()]


class TestConfirmEmittedArtifactVerification:
    def test_artifact_present_records_verified_emission(self, tmp_path, capsys):
        plan_path, tasks_path, journal, judges_dir, _ = _confirm_env(tmp_path)
        _write_transcripts(judges_dir, OLD_ID)

        rc = confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, now=datetime(2026, 10, 25, 15, 0, tzinfo=UTC),
        )
        assert rc == 0
        events = _journal_events(journal)
        emitted = [e for e in events if e["event"] == "respawn-emitted"]
        assert len(emitted) == 2
        assert all(e["artifact_verified"] is True for e in emitted)
        assert not [e for e in events if e["event"] == "respawn-failed"]
        out = capsys.readouterr().out
        assert "WARN: emitted" not in out

    def test_artifact_missing_within_grace_warns_but_no_fail(self, tmp_path, capsys):
        plan_path, tasks_path, journal, judges_dir, _ = _confirm_env(tmp_path)
        t0 = datetime(2026, 10, 25, 14, 32, tzinfo=UTC)

        rc = confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, grace_minutes=60, now=t0,
        )
        assert rc == 0
        out = capsys.readouterr().out
        assert "WARN: emitted" in out  # unverified emission surfaced
        assert "ALERT" not in out
        events = _journal_events(journal)
        assert all(
            e["artifact_verified"] is False
            for e in events if e["event"] == "respawn-emitted"
        )

        # Still missing but INSIDE the grace window → no respawn-failed yet.
        rc = confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, grace_minutes=60,
            now=t0 + timedelta(minutes=30),
        )
        assert rc == 0
        assert "ALERT" not in capsys.readouterr().out
        assert not [e for e in _journal_events(journal)
                    if e["event"] == "respawn-failed"]

    def test_artifact_missing_past_grace_escalates_respawn_failed(self, tmp_path, capsys):
        plan_path, tasks_path, journal, judges_dir, tasks = _confirm_env(tmp_path)
        t0 = datetime(2026, 10, 24, 14, 32, tzinfo=UTC)
        confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, grace_minutes=60, now=t0,
        )

        # 2026-10-24 22:32 incident shape: hours later, still zero
        # transcripts on disk → escalate once per pair (idempotent).
        rc = confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, grace_minutes=60,
            now=t0 + timedelta(hours=8),
        )
        assert rc == 0
        out = capsys.readouterr().out
        assert out.count("ALERT: respawn-failed") == len(tasks)
        failed = [e for e in _journal_events(journal)
                  if e["event"] == "respawn-failed"]
        assert len(failed) == 2
        assert all(e["reason"] == "no-transcript-artifact-after-grace"
                   for e in failed)

        # Idempotent: re-running never duplicates the failure events.
        confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, grace_minutes=60,
            now=t0 + timedelta(hours=9),
        )
        failed = [e for e in _journal_events(journal)
                  if e["event"] == "respawn-failed"]
        assert len(failed) == 2

    def test_artifact_lands_before_second_confirm_no_fail(self, tmp_path, capsys):
        plan_path, tasks_path, journal, judges_dir, _ = _confirm_env(tmp_path)
        t0 = datetime(2026, 10, 25, 14, 32, tzinfo=UTC)
        confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, grace_minutes=60, now=t0,
        )
        _write_transcripts(judges_dir, OLD_ID)
        rc = confirm_emitted(
            journal, tasks_path, plan_path,
            judges_dir=judges_dir, grace_minutes=60,
            now=t0 + timedelta(hours=2),
        )
        assert rc == 0
        assert "ALERT" not in capsys.readouterr().out
        assert not [e for e in _journal_events(journal)
                    if e["event"] == "respawn-failed"]
