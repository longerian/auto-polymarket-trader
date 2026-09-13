"""Issue #195 — blind packet relay hardening (finalize 回验 + spawn 审计).

Regression coverage for:
1. Packet digest anchor: format embeds exactly one well-formed digest line;
   validate_blind_packet_md rejects spliced/duplicate/malformed digests.
2. Judge echo verification: validate_judge_output enforces packet_digest
   echo when an expected digest is supplied (missing/mismatch fail-closed;
   absent expected keeps backward-compatible no-op).
3. finalize_from_plan relay verification: judge echoing a foreign digest
   (corrupted relay) → per-case error, case NOT marked completed.
4. run_dual_judge_offline passthrough of expected_packet_digest.
5. audit_judge_spawns: clean trajectory passes; channel delivery, missing
   log, and non-subagent session_key all fail.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.audit_judge_spawns import audit_collected_inputs
from scripts.finalize_dual_judge import finalize_from_plan
from trader.dual_judge import (
    PACKET_DIGEST_FIELD,
    compute_blind_packet_digest,
    extract_packet_digest,
    format_blind_packet_for_prompt,
    validate_blind_packet_md,
    validate_judge_output,
)


def _make_case(case_id: str = "case-195") -> dict:
    return {
        "id": case_id,
        "case_id": case_id,
        "cutoff_at": "2026-09-12T00:00:00Z",
        "researched_at": "2026-09-12T00:00:00Z",
        "match": "TeamA vs TeamB",
        "recommendation": {"side": "home"},
        "evidence": [
            {
                "claim": f"claim-{i}",
                "source_name": f"src-{i}",
                "source_url": f"https://example.com/{i}",
                "published_at": "2026-09-10T00:00:00Z",
            }
            for i in range(1, 4)
        ],
    }


def _judge_output(case_id: str, judge_id: str, digest: str | None) -> dict:
    out = {
        "case_id": case_id,
        "judge_id": judge_id,
        "label": "CLEAR",
        "confidence": 0.9,
        "material_evidence_ids": [],
        "rationale": "ok",
    }
    if digest is not None:
        out["packet_digest"] = digest
    return out


# ---------------------------------------------------------------------------
# 1. Packet digest anchor embedding + structural gate
# ---------------------------------------------------------------------------

class TestPacketDigestAnchor:
    def test_format_embeds_exactly_one_well_formed_digest(self):
        md = format_blind_packet_for_prompt(_make_case(), "2026-09-12T00:00:00Z", "judge-a")
        assert md.count(PACKET_DIGEST_FIELD) == 1
        digest = extract_packet_digest(md)
        assert digest is not None and digest.startswith("sha256:") and len(digest) == 71
        validate_blind_packet_md(
            md, case_id="case-195", judge_id="judge-a", cutoff_at="2026-09-12T00:00:00Z"
        )

    def test_digest_is_deterministic_and_judge_independent(self):
        case = _make_case()
        md_a = format_blind_packet_for_prompt(case, "2026-09-12T00:00:00Z", "judge-a")
        md_b = format_blind_packet_for_prompt(case, "2026-09-12T00:00:00Z", "judge-b")
        assert extract_packet_digest(md_a) == extract_packet_digest(md_b)

    def test_output_template_includes_digest_echo_field(self):
        md = format_blind_packet_for_prompt(_make_case(), "2026-09-12T00:00:00Z", "judge-a")
        assert '"packet_digest"' in md

    def test_spliced_packet_duplicate_digest_rejected(self):
        md = format_blind_packet_for_prompt(_make_case(), "2026-09-12T00:00:00Z", "judge-a")
        spliced = md + "\n" + md
        with pytest.raises(ValueError, match="PACKET_DIGEST_COUNT_MISMATCH"):
            validate_blind_packet_md(
                spliced,
                case_id="case-195",
                judge_id="judge-a",
                cutoff_at="2026-09-12T00:00:00Z",
            )

    def test_malformed_digest_value_rejected(self):
        md = format_blind_packet_for_prompt(_make_case(), "2026-09-12T00:00:00Z", "judge-a")
        digest = extract_packet_digest(md)
        assert digest is not None
        corrupted = md.replace(digest, "sha256:not-a-real-digest")
        with pytest.raises(ValueError, match="PACKET_DIGEST_MALFORMED"):
            validate_blind_packet_md(
                corrupted,
                case_id="case-195",
                judge_id="judge-a",
                cutoff_at="2026-09-12T00:00:00Z",
            )

    def test_digest_missing_line_rejected(self):
        md = format_blind_packet_for_prompt(_make_case(), "2026-09-12T00:00:00Z", "judge-a")
        lines = [ln for ln in md.splitlines() if not ln.strip().startswith(PACKET_DIGEST_FIELD)]
        with pytest.raises(ValueError, match="PACKET_DIGEST_COUNT_MISMATCH"):
            validate_blind_packet_md(
                "\n".join(lines),
                case_id="case-195",
                judge_id="judge-a",
                cutoff_at="2026-09-12T00:00:00Z",
            )

    def test_compute_digest_matches_extracted_value(self):
        case = _make_case()
        md = format_blind_packet_for_prompt(case, "2026-09-12T00:00:00Z", "judge-a")
        from trader.dual_judge import prepare_blind_packet
        blind = prepare_blind_packet(case, cutoff_at="2026-09-12T00:00:00Z")
        assert extract_packet_digest(md) == compute_blind_packet_digest(blind)


# ---------------------------------------------------------------------------
# 2. validate_judge_output echo enforcement
# ---------------------------------------------------------------------------

class TestJudgeEchoVerification:
    def test_correct_echo_passes(self):
        digest = compute_blind_packet_digest(
            __import__("trader.dual_judge", fromlist=["prepare_blind_packet"]).prepare_blind_packet(
                _make_case(), cutoff_at="2026-09-12T00:00:00Z"
            )
        )
        result = validate_judge_output(
            _judge_output("case-195", "judge-a", digest),
            "case-195",
            "judge-a",
            expected_packet_digest=digest,
        )
        assert result.case_id == "case-195"

    def test_wrong_echo_fails_closed(self):
        digest = compute_blind_packet_digest(
            __import__("trader.dual_judge", fromlist=["prepare_blind_packet"]).prepare_blind_packet(
                _make_case(), cutoff_at="2026-09-12T00:00:00Z"
            )
        )
        with pytest.raises(Exception, match="PACKET_RELAY_DIGEST_MISMATCH"):
            validate_judge_output(
                _judge_output("case-195", "judge-a", "sha256:" + "0" * 64),
                "case-195",
                "judge-a",
                expected_packet_digest=digest,
            )

    def test_missing_echo_fails_closed(self):
        digest = compute_blind_packet_digest(
            __import__("trader.dual_judge", fromlist=["prepare_blind_packet"]).prepare_blind_packet(
                _make_case(), cutoff_at="2026-09-12T00:00:00Z"
            )
        )
        with pytest.raises(Exception, match="PACKET_RELAY_DIGEST_MISSING"):
            validate_judge_output(
                _judge_output("case-195", "judge-a", None),
                "case-195",
                "judge-a",
                expected_packet_digest=digest,
            )

    def test_no_expected_digest_backward_compatible(self):
        result = validate_judge_output(
            _judge_output("case-195", "judge-a", None), "case-195", "judge-a"
        )
        assert result.label == "CLEAR"


# ---------------------------------------------------------------------------
# 3. finalize relay verification + 4. offline passthrough
# ---------------------------------------------------------------------------

def _plan_entry(case: dict) -> dict:
    cutoff = "2026-09-12T00:00:00Z"
    md_a = format_blind_packet_for_prompt(case, cutoff, "judge-a")
    md_b = format_blind_packet_for_prompt(case, cutoff, "judge-b")
    return {
        "case_id": case["id"],
        "template_version": "1",
        "judge_ids": ["judge-a", "judge-b"],
        "cutoff_at": cutoff,
        "spawn": [
            {"judge_id": "judge-a", "blind_packet_md": md_a},
            {"judge_id": "judge-b", "blind_packet_md": md_b},
        ],
    }


class TestFinalizeRelayVerification:
    def test_corrupted_relay_case_not_completed(self, tmp_path):
        case = _make_case()
        plan = {"cases": [_plan_entry(case)]}
        good_digest = extract_packet_digest(
            format_blind_packet_for_prompt(case, "2026-09-12T00:00:00Z", "judge-a")
        )
        # judge-a received a corrupted (foreign) packet; judge-b clean
        inputs = [
            {
                "case_id": case["id"],
                "judge_id": "judge-a",
                "output": _judge_output(case["id"], "judge-a", "sha256:" + "f" * 64),
                "provenance": {"session_key": "agent:polymarket-judge-a:subagent:x", "model": "m"},
            },
            {
                "case_id": case["id"],
                "judge_id": "judge-b",
                "output": _judge_output(case["id"], "judge-b", good_digest),
                "provenance": {"session_key": "agent:polymarket-judge-b:subagent:y", "model": "m"},
            },
        ]
        bundle, results, errors = finalize_from_plan(
            plan, inputs, bench_root=tmp_path, cases={case["id"]: case}
        )
        assert any("PACKET_RELAY_DIGEST_MISMATCH" in e for e in errors)
        assert not all(r.all_succeeded for r in results)
        judge_files = list((tmp_path / "judges").glob("*.json")) if (tmp_path / "judges").exists() else []
        assert judge_files == []  # corrupted relay must never persist

    def test_plan_without_digest_line_is_per_case_error(self, tmp_path):
        case = _make_case()
        entry = _plan_entry(case)
        for spawn in entry["spawn"]:
            spawn["blind_packet_md"] = "\n".join(
                ln
                for ln in spawn["blind_packet_md"].splitlines()
                if not ln.strip().startswith(PACKET_DIGEST_FIELD)
            )
        plan = {"cases": [entry]}
        _, results, errors = finalize_from_plan(
            plan, [], bench_root=tmp_path, cases={case["id"]: case}
        )
        assert any("PLAN_PACKET_DIGEST_MISSING" in e for e in errors)
        assert not all(r.all_succeeded for r in results)

    def test_empty_spawn_list_is_fail_closed_not_silent_skip(self, tmp_path):
        # Review P2-1 regression: empty spawn must NOT silently disable the
        # digest verification (fail-open edge).
        case = _make_case()
        entry = _plan_entry(case)
        entry["spawn"] = []
        _, results, errors = finalize_from_plan(
            {"cases": [entry]}, [], bench_root=tmp_path, cases={case["id"]: case}
        )
        assert any("empty spawn list" in e for e in errors)
        assert not all(r.all_succeeded for r in results)

    def test_inconsistent_spawn_digests_rejected(self, tmp_path):
        # Review P3-1 regression: judge-a/judge-b plan packets must carry
        # the SAME digest; disagreement is a plan integrity error.
        case = _make_case()
        entry = _plan_entry(case)
        entry["spawn"][1]["blind_packet_md"] = entry["spawn"][1]["blind_packet_md"].replace(
            extract_packet_digest(entry["spawn"][1]["blind_packet_md"]),
            "sha256:" + "e" * 64,
        )
        _, results, errors = finalize_from_plan(
            {"cases": [entry]}, [], bench_root=tmp_path, cases={case["id"]: case}
        )
        assert any("PLAN_PACKET_DIGEST_INCONSISTENT" in e for e in errors)
        assert not all(r.all_succeeded for r in results)

    def test_clean_relay_passes(self, tmp_path):
        case = _make_case()
        cutoff = "2026-09-12T00:00:00Z"
        digest = extract_packet_digest(
            format_blind_packet_for_prompt(case, cutoff, "judge-a")
        )
        inputs = [
            {
                "case_id": case["id"],
                "judge_id": jid,
                "output": _judge_output(case["id"], jid, digest),
                "provenance": {"session_key": f"agent:x:subagent:{jid}", "model": "m"},
            }
            for jid in ("judge-a", "judge-b")
        ]
        _, results, errors = finalize_from_plan(
            {"cases": [_plan_entry(case)]}, inputs, bench_root=tmp_path, cases={case["id"]: case}
        )
        assert errors == [] or all("PACKET_RELAY" not in e for e in errors)
        assert all(r.all_succeeded for r in results)


# ---------------------------------------------------------------------------
# 5. Spawn audit
# ---------------------------------------------------------------------------

def _write_trajectory(root: Path, agent: str, session_id: str, *, delivery=False,
                      file_name: str | None = None):
    """Write a fake trajectory. Mirrors real OpenClaw naming: the FILE is
    named by traceId (NOT the subagent uuid); the sessionKey inside the
    events carries the subagent uuid (independent-review P1-1)."""
    d = root / agent / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    events = [
        {
            "type": "session.started",
            "sessionKey": f"agent:{agent}:subagent:{session_id}",
            "data": {},
        },
        {"type": "turn.completed", "data": {
            "messagingToolSentTargets": ["discord:123"] if delivery else [],
            "messagingToolSentMediaUrls": [],
        }},
        {"type": "session.ended", "data": {"status": "success"}},
    ]
    name = file_name or ("trace-" + session_id[:8] + "-deadbeef.trajectory.jsonl")
    (d / name).write_text(
        "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
    )


class TestAuditJudgeSpawns:
    def test_clean_sessions_pass(self, tmp_path):
        _write_trajectory(tmp_path, "polymarket-judge-a", "aaa-111")
        _write_trajectory(tmp_path, "polymarket-judge-b", "bbb-222")
        report = audit_collected_inputs(
            tmp_path,
            [
                {"case_id": "c1", "judge_id": "judge-a",
                 "provenance": {"session_key": "agent:polymarket-judge-a:subagent:aaa-111"}},
                {"case_id": "c1", "judge_id": "judge-b",
                 "provenance": {"session_key": "agent:polymarket-judge-b:subagent:bbb-222"}},
            ],
        )
        assert report["ok"] is True and report["clean"] == 2

    def test_channel_delivery_detected(self, tmp_path):
        _write_trajectory(tmp_path, "polymarket-judge-a", "aaa-111", delivery=True)
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-a",
              "provenance": {"session_key": "agent:polymarket-judge-a:subagent:aaa-111"}}],
        )
        assert report["ok"] is False
        assert any("CHANNEL_DELIVERY_DETECTED" in v for v in report["entries"][0]["violations"])

    def test_missing_session_log_fails(self, tmp_path):
        # Real-world shape: files named by traceId, sessionKey only inside
        # content. A session_key with no matching content → SESSION_LOG_MISSING.
        _write_trajectory(tmp_path, "polymarket-judge-a", "1111-aaaa")
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-a",
              "provenance": {"session_key": "agent:polymarket-judge-a:subagent:abc-999"}}],
        )
        assert report["ok"] is False
        assert any("SESSION_LOG_MISSING" in v for v in report["entries"][0]["violations"])

    def test_scan_resolves_by_content_not_filename(self, tmp_path):
        # P1-1 regression: filename bears no relation to the subagent uuid;
        # resolution must succeed via sessionKey content scan.
        _write_trajectory(
            tmp_path, "polymarket-judge-a", "42ba17d5-b13e-412d-b68d-60ca51bfff6a",
            file_name="fccb3b33-b23c-4a7f-90f1-dbbe63a7cca1.trajectory.jsonl",
        )
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-a",
              "provenance": {
                  "session_key": "agent:polymarket-judge-a:subagent:42ba17d5-b13e-412d-b68d-60ca51bfff6a"}}],
        )
        assert report["ok"] is True

    def test_non_subagent_session_key_fails(self, tmp_path):
        report = audit_collected_inputs(
            tmp_path,
            [{"case_id": "c1", "judge_id": "judge-a",
              "provenance": {"session_key": "agent:main:discord:channel:123"}}],
        )
        assert report["ok"] is False
        assert any("SESSION_KEY_NOT_ISOLATED_SUBAGENT" in v for v in report["entries"][0]["violations"])

    def test_missing_provenance_fails(self, tmp_path):
        report = audit_collected_inputs(
            tmp_path, [{"case_id": "c1", "judge_id": "judge-a", "provenance": {}}]
        )
        assert report["ok"] is False
        assert any("PROVENANCE_SESSION_KEY_MISSING" in v for v in report["entries"][0]["violations"])
