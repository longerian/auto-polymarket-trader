"""Issue #318 regressions: dual-judge plan terminal-case filtering +
evidence-id spelling-drift pinning/journaling.

Defect 1: discovery must suppress cases terminally resolved in
adjudication-state.json — both exact-key human entries (``resolution`` /
``human_adjudication``, often lacking case_hash) and sibling phase variants
(t0 resolved → t2/t24 variants suppressed).

Defect 2: the fail-closed rejection of drifted ``material_evidence_ids``
stays byte-for-byte in force; the prompt now pins verbatim copying and
finalize journals near-match drift for post-hoc statistics.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.discover_judge_cases import discover_pending_judge_cases  # noqa: E402
from scripts.finalize_dual_judge import (  # noqa: E402
    _edit_distance_bounded,
    _journal_evidence_drift,
    finalize_from_plan,
)
from trader.dual_judge import (  # noqa: E402
    format_blind_packet_for_prompt,
    run_dual_judge_offline,
)

# ---------------------------------------------------------------------------
# Hermetic fixture helpers
# ---------------------------------------------------------------------------

_ASSESSMENT = json.dumps(
    {
        "confidence": "medium",
        "ranking": ["home", "draw", "away"],
        "cutoff_at": "2026-09-04T12:16:37Z",
        "researched_at": "2026-09-04T12:16:37Z",
        "evidence": [
            {
                "claim": "Claim one",
                "source_url": "https://e1.example.com",
                "source_name": "E1",
                "published_at": "2026-09-03T00:00:00Z",
                "supports": "home",
            },
            {
                "claim": "Claim two",
                "source_url": "https://e2.example.com",
                "source_name": "E2",
                "published_at": "2026-09-03T00:00:00Z",
                "supports": "away",
            },
            {
                "claim": "Claim three",
                "source_url": "https://sports.yahoo.com/x",
                "source_name": "Yahoo Sports / Playmakerstats preview",
                "published_at": "2026-09-03T00:00:00Z",
                "supports": "home",
            },
        ],
    }
)

# Deterministic ids assigned by make_blind_packet: evidence-{index}-{slug}
_GOOD_ID = "evidence-2-yahoo-sports-playmakerstats-preview"
_DRIFTED_ID = "evidence-2-yahoo-sports-playakerstats-preview"


def _make_db(tmp_path: Path, case_ids: list[str]) -> Path:
    db_path = tmp_path / "test.db"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE research_runs (
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL,
            phase TEXT NOT NULL,
            created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL
        );
        """
    )
    for i, case_id in enumerate(case_ids):
        conn.execute(
            "INSERT INTO research_runs "
            "(id, market_id, phase, created_at, assessment_json) "
            "VALUES (?, ?, 'T24', '2026-09-04T12:00:00Z', ?)",
            (case_id, f"mkt-{i}", _ASSESSMENT),
        )
    conn.commit()
    conn.close()
    return db_path


def _discover(db_path: Path, tmp_path: Path, state: dict) -> list[dict]:
    state_path = tmp_path / "adjudication-state.json"
    state_path.write_text(json.dumps(state), encoding="utf-8")
    return discover_pending_judge_cases(
        db_path,
        tmp_path / "judges",
        template_version="1",
        completion_state_path=state_path,
    )


# ---------------------------------------------------------------------------
# Defect 1: terminal-resolution suppression
# ---------------------------------------------------------------------------

def test_terminal_exact_key_entry_with_resolution_is_suppressed(tmp_path: Path) -> None:
    """completed=true + resolution (no case_hash) must suppress the case.

    This is the legacy human-adjudication state shape: strict hash-match
    idempotency could never fire, so the case was re-listed nightly (#318).
    """
    db = _make_db(tmp_path, ["daily-20260904T120149Z-m021"])
    state = {
        "daily-20260904T120149Z-m021_v1": {
            "completed": True,
            "all_succeeded": True,
            "review_count": 1,
            "error_count": 0,
            "resolution": "human CLEAR 2026-09-18 (low_confidence resolved)",
            "completed_at": "2026-09-18T14:55:10+00:00",
        }
    }
    pending = _discover(db, tmp_path, state)
    assert [c["case_id"] for c in pending if c["status"] == "PENDING"] == []


def test_terminal_exact_key_human_adjudication_is_suppressed(tmp_path: Path) -> None:
    """The ``human_adjudication`` form (also missing case_hash) suppresses too."""
    db = _make_db(tmp_path, ["daily-20260830T000603Z-m001"])
    state = {
        "daily-20260830T000603Z-m001_v1": {
            "completed": True,
            "all_succeeded": True,
            "review_count": 1,
            "error_count": 0,
            "human_adjudication": "CLEAR",
            "completed_at": "2026-09-12T01:35:00+00:00",
        }
    }
    pending = _discover(db, tmp_path, state)
    assert [c["case_id"] for c in pending if c["status"] == "PENDING"] == []


def test_terminal_on_base_case_suppresses_variant_siblings(tmp_path: Path) -> None:
    """The m021 production shape: t0 case resolved → t24 variant suppressed."""
    db = _make_db(
        tmp_path,
        [
            "daily-20260904T120149Z-m021-t24-5e7b95136b14",
            "daily-20260904T120149Z-m021-t2-c0ffee123456",
        ],
    )
    state = {
        "daily-20260904T120149Z-m021_v1": {
            "completed": True,
            "all_succeeded": True,
            "review_count": 1,
            "error_count": 0,
            "case_hash": "sha256:deadbeefdeadbeef",
            "resolution": "human CLEAR 2026-09-18 (low_confidence resolved)",
            "completed_at": "2026-09-18T14:55:10+00:00",
        }
    }
    pending = _discover(db, tmp_path, state)
    assert [c["case_id"] for c in pending if c["status"] == "PENDING"] == []


def test_unresolved_cases_are_still_discovered(tmp_path: Path) -> None:
    """No terminal state → cases stay READY (no over-filtering)."""
    db = _make_db(
        tmp_path,
        [
            "daily-20260904T120149Z-m005-t2-c1a1bde10386",
            "daily-20260904T120149Z-m003-t2-f1953fc71cd9",
        ],
    )
    pending = _discover(db, tmp_path, {})
    ready = sorted(c["case_id"] for c in pending if c["status"] == "PENDING")
    assert ready == [
        "daily-20260904T120149Z-m003-t2-f1953fc71cd9",
        "daily-20260904T120149Z-m005-t2-c1a1bde10386",
    ]


def test_machine_completed_entry_does_not_suppress_siblings(tmp_path: Path) -> None:
    """Ordinary machine completion (no resolution) stays per-case: a t0
    completion must NOT close t2/t24 sibling variants — only terminal HUMAN
    resolutions are family-wide (#318 scope guard)."""
    db = _make_db(
        tmp_path,
        [
            "daily-20260904T120149Z-m005",
            "daily-20260904T120149Z-m005-t2-c1a1bde10386",
        ],
    )
    from scripts.discover_judge_cases import _compute_case_hash

    t0_hash = _compute_case_hash(
        "daily-20260904T120149Z-m005", "mkt-0", "T24",
        "2026-09-04T12:16:37+00:00", _ASSESSMENT,
    )
    state = {
        "daily-20260904T120149Z-m005_v1": {
            "completed": True,
            "all_succeeded": True,
            "silver_count": 1,
            "review_count": 0,
            "error_count": 0,
            "case_hash": t0_hash,
            "template_version": "1",
            "completed_at": "2026-09-05T00:00:00+00:00",
        }
    }
    pending = _discover(db, tmp_path, state)
    ready = [c["case_id"] for c in pending if c["status"] == "PENDING"]
    assert ready == ["daily-20260904T120149Z-m005-t2-c1a1bde10386"]


# ---------------------------------------------------------------------------
# Defect 2: prompt pin + fail-closed rejection + drift journal
# ---------------------------------------------------------------------------

def test_blind_packet_prompt_pins_verbatim_evidence_id_copying() -> None:
    """Hermetic pin (style of test_daily_review_pins_missing_signal_candidates
    _field_schema): the judge-visible packet must carry the verbatim-copy
    clause so LLM evidence-id drift (#318) is contractually forbidden."""
    case = json.loads(_ASSESSMENT)
    case["id"] = "case-pin"
    md = format_blind_packet_for_prompt(case, "2026-09-04T12:16:37Z", "judge-a")
    marker = "material_evidence_ids` must be copied CHARACTER-FOR-CHARACTER"
    assert marker in md, "packet Rules must pin verbatim evidence-id copying"
    assert "no retyping, abbreviating," in md  # wrapped across lines


def test_spawn_task_preamble_pins_verbatim_evidence_id_copying() -> None:
    """The spawn task wrapper (what the orchestrator relays verbatim) must
    also pin the constraint (#318 defect 2)."""
    from scripts.prepare_dual_judge import SPAWN_TASK_ROLE_PREAMBLE

    assert (
        "copied\n  CHARACTER-FOR-CHARACTER from the `evidence_id` fields"
        in SPAWN_TASK_ROLE_PREAMBLE
    )
    assert "Do NOT retype, abbreviate, spell-correct" in SPAWN_TASK_ROLE_PREAMBLE


def test_finalize_rejects_drifted_evidence_id_fail_closed() -> None:
    """Status-quo regression: playmakerstats → playakerstats must still be
    rejected (unknown ID), case NOT all_succeeded — the防线 stays."""
    case = json.loads(_ASSESSMENT)
    case["id"] = "case-drift"
    case["case_id"] = "case-drift"

    def _output(judge_id: str) -> dict:
        return {
            "case_id": "case-drift",
            "judge_id": judge_id,
            "label": "CLEAR",
            "confidence": 0.78,
            "material_evidence_ids": [_DRIFTED_ID],  # typo
            "rationale": "ok",
        }

    result = run_dual_judge_offline(
        case,
        _output("judge-a"),
        _output("judge-b"),
        judge_a_id="judge-a",
        judge_b_id="judge-b",
        cutoff_at="2026-09-04T12:16:37Z",
        require_structural_pass=False,
    )
    assert not result.all_succeeded
    assert any("unknown IDs" in err for err in result.errors)


def test_edit_distance_bounded_matches_typo_shape() -> None:
    assert _edit_distance_bounded(
        "evidence-4-yahoo-sports-playakerstats-preview",
        "evidence-4-yahoo-sports-playmakerstats-preview",
    ) == 1
    assert _edit_distance_bounded("abc", "abc") == 0
    assert _edit_distance_bounded("abc", "xyzxyz") == 3  # above cap


def test_journal_evidence_drift_records_near_match(tmp_path: Path) -> None:
    case = json.loads(_ASSESSMENT)
    case["id"] = "case-j"
    case["case_id"] = "case-j"
    raw = {
        "case_id": "case-j",
        "judge_id": "judge-a",
        "label": "CLEAR",
        "confidence": 0.78,
        "material_evidence_ids": [_DRIFTED_ID],
        "rationale": "ok",
    }
    records = _journal_evidence_drift(
        tmp_path, "case-j", "2026-09-04T12:16:37Z", case, [raw], ["judge-a"]
    )
    assert len(records) == 1
    payload = json.loads(records[0])
    assert payload["kind"] == "evidence_id_spelling_drift"
    assert payload["reported_id"] == _DRIFTED_ID
    assert payload["closest_valid_id"] == _GOOD_ID
    assert payload["edit_distance"] == 1
    journal = tmp_path / "evidence-drift-journal.jsonl"
    assert journal.exists()
    assert len(journal.read_text(encoding="utf-8").strip().splitlines()) == 1


def test_finalize_from_plan_journals_drift_on_rejection(tmp_path: Path) -> None:
    """End-to-end through finalize_from_plan: rejection unchanged AND a
    structured journal line lands on disk (observability only)."""
    case = json.loads(_ASSESSMENT)
    case["id"] = "case-e2e"
    case["case_id"] = "case-e2e"
    from trader.dual_judge import compute_blind_packet_digest, prepare_blind_packet

    blind = prepare_blind_packet(case, cutoff_at="2026-09-04T12:16:37Z")
    digest = compute_blind_packet_digest(blind)

    plan = {
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "cases": [
            {
                "case_id": "case-e2e",
                "case_hash": "sha256:abcdabcdabcdabcd",
                "template_version": "1",
                "cutoff_at": "2026-09-04T12:16:37Z",
                "judge_ids": ["judge-a", "judge-b"],
                "spawn": [
                    {
                        "judge_id": jid,
                        "agent_id": f"polymarket-{jid}",
                        "blind_packet_md": f"**Packet Digest:** {digest}\n",
                    }
                    for jid in ("judge-a", "judge-b")
                ],
            }
        ],
        "counts": {"ready": 1, "unjudgeable": 0},
    }

    def _collected(judge_id: str) -> dict:
        return {
            "case_id": "case-e2e",
            "judge_id": judge_id,
            "output": {
                "case_id": "case-e2e",
                "judge_id": judge_id,
                "packet_digest": digest,
                "label": "CLEAR",
                "confidence": 0.78,
                "material_evidence_ids": [
                    _DRIFTED_ID  # drifted typo
                ],
                "rationale": "ok",
            },
            "provenance": {"session_key": "s", "run_id": "r", "model": "m"},
        }

    bundle, results, per_case_errors = finalize_from_plan(
        plan,
        [_collected("judge-a"), _collected("judge-b")],
        bench_root=tmp_path,
        cases={"case-e2e": case},
    )
    assert per_case_errors, "drifted evidence id must still be rejected"
    assert any("unknown IDs" in e for e in per_case_errors)
    journal = tmp_path / "evidence-drift-journal.jsonl"
    assert journal.exists()
    lines = journal.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2  # one per judge
    payload = json.loads(lines[0])
    assert payload["case_id"] == "case-e2e"
    assert payload["edit_distance"] == 1
    # No transcripts/silver persisted for the rejected case.
    judges_dir = tmp_path / "judges"
    assert not judges_dir.exists() or not list(judges_dir.iterdir())
    assert not results[0].silver


# ---------------------------------------------------------------------------
# Review P1: variant state key WITHOUT `_v1` must still close the family
# ---------------------------------------------------------------------------

def test_terminal_variant_key_without_v1_suppresses_whole_family(
    tmp_path: Path,
) -> None:
    """P1 regression: a state key like ``daily-...-m001-t2-<hex>`` (no
    ``_v1`` suffix) carrying human_adjudication must suppress the variant
    itself, its t0 base, AND the other sibling variant."""
    db = _make_db(
        tmp_path,
        [
            "daily-20260829T000519Z-m001",
            "daily-20260829T000519Z-m001-t2-7e966fcb8985",
            "daily-20260829T000519Z-m001-t24-1a2b3c4d5e6f",
        ],
    )
    state = {
        # production shape: variant key WITHOUT `_v1`, human adjudicated
        "daily-20260829T000519Z-m001-t2-7e966fcb8985": {
            "completed": False,
            "all_succeeded": False,
            "review_count": 1,
            "error_count": 0,
            "human_adjudication": "CLEAR",
        }
    }
    pending = _discover(db, tmp_path, state)
    assert [c["case_id"] for c in pending if c["status"] == "PENDING"] == []


def test_completed_without_resolution_does_not_suppress(
    tmp_path: Path,
) -> None:
    """Control: an ordinary completed entry (no resolution/human_adjudication)
    must NOT suppress — terminality requires a human terminal decision."""
    db = _make_db(tmp_path, ["daily-20260910T000000Z-m009"])
    state = {
        "daily-20260910T000000Z-m009_v1": {
            "completed": True,
            "all_succeeded": True,
            "case_hash": "sha256:deadbeef",  # mismatched → rediscovered
            "template_version": "1",
        }
    }
    pending = _discover(db, tmp_path, state)
    ready = [c["case_id"] for c in pending if c["status"] == "PENDING"]
    assert ready == ["daily-20260910T000000Z-m009"]


# ---------------------------------------------------------------------------
# Review P3-1: journal dedup across nightly retries
# ---------------------------------------------------------------------------

def test_journal_evidence_drift_dedupes_across_retries(tmp_path: Path) -> None:
    """P3-1 regression: calling journal twice (simulating nightly retries of
    the same retryable case) must not append duplicate records."""
    case = json.loads(_ASSESSMENT)
    case["id"] = "case-dup"
    case["case_id"] = "case-dup"
    raw = {
        "case_id": "case-dup",
        "judge_id": "judge-a",
        "label": "CLEAR",
        "confidence": 0.78,
        "material_evidence_ids": [_DRIFTED_ID],
        "rationale": "ok",
    }
    for _ in range(2):  # two nightly attempts
        _journal_evidence_drift(
            tmp_path, "case-dup", "2026-09-04T12:16:37Z", case,
            [raw], ["judge-a"],
        )
    journal = tmp_path / "evidence-drift-journal.jsonl"
    lines = journal.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1  # deduped by (case_id, judge_id, reported_id)


# ---------------------------------------------------------------------------
# Review P3-2: journaling triggered only by evidence-id-related errors
# ---------------------------------------------------------------------------

def test_mentions_evidence_ids_narrows_journal_trigger() -> None:
    from scripts.finalize_dual_judge import _mentions_evidence_ids

    assert _mentions_evidence_ids(
        ("judge a: material_evidence_ids contain unknown IDs: ['x']",)
    )
    assert not _mentions_evidence_ids(
        ("judge a: missing packet_digest echo; cannot verify relay",)
    )
    assert not _mentions_evidence_ids(
        ("UNJUDGEABLE: zero retained pre-cutoff evidence",)
    )
    assert not _mentions_evidence_ids(())


def test_digest_mismatch_rejection_does_not_journal(tmp_path: Path) -> None:
    """Non-evidence-id validation failures (digest echo mismatch) must NOT
    trigger the blind-packet recompute / drift journal (fail-open kept)."""
    case = json.loads(_ASSESSMENT)
    case["id"] = "case-dig"
    case["case_id"] = "case-dig"
    from trader.dual_judge import compute_blind_packet_digest, prepare_blind_packet

    blind = prepare_blind_packet(case, cutoff_at="2026-09-04T12:16:37Z")
    good_digest = compute_blind_packet_digest(blind)

    plan = {
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "cases": [
            {
                "case_id": "case-dig",
                "case_hash": "sha256:abcdabcdabcdabcd",
                "template_version": "1",
                "cutoff_at": "2026-09-04T12:16:37Z",
                "judge_ids": ["judge-a", "judge-b"],
                "spawn": [
                    {
                        "judge_id": jid,
                        "agent_id": f"polymarket-{jid}",
                        "blind_packet_md": f"**Packet Digest:** {good_digest}\n",
                    }
                    for jid in ("judge-a", "judge-b")
                ],
            }
        ],
        "counts": {"ready": 1, "unjudgeable": 0},
    }

    def _collected(judge_id: str) -> dict:
        return {
            "case_id": "case-dig",
            "judge_id": judge_id,
            "output": {
                "case_id": "case-dig",
                "judge_id": judge_id,
                "packet_digest": "sha256:" + "0" * 64,  # wrong digest
                "label": "CLEAR",
                "confidence": 0.78,
                "material_evidence_ids": [_GOOD_ID],
                "rationale": "ok",
            },
            "provenance": {"session_key": "s", "run_id": "r", "model": "m"},
        }

    _, _, per_case_errors = finalize_from_plan(
        plan,
        [_collected("judge-a"), _collected("judge-b")],
        bench_root=tmp_path,
        cases={"case-dig": case},
    )
    assert per_case_errors, "digest mismatch must still reject the case"
    assert not any("unknown IDs" in e for e in per_case_errors)
    journal = tmp_path / "evidence-drift-journal.jsonl"
    assert not journal.exists()  # P3-2: unrelated error → no journal
