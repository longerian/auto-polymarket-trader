"""Issue #432 regression: judge mid-ID ellipsis truncation of long evidence IDs.

daily-20260915 m009/m010: judges (judge-a and judge-b independently)
truncated long slug evidence IDs mid-string and inserted a literal ``…``
(e.g. ``evidence-2-wikipedia-2026-27-sk-sturm-graz-season`` →
``evidence-2-wikipedia-2026-27-sk-stu…ason``).  Bounded retries reproduced
the truncation → structural LLM behavior, unfixable by retry.

Fix (plan B, minimal): short evidence IDs in generated packets + explicit
anti-truncation prompt constraints + explicit ellipsis rejection in
validate_judge_output, with legacy long-form IDs still accepted for
historical transcript compatibility.
"""
from __future__ import annotations

import pytest

from trader.dual_judge import (
    JudgeValidationError,
    collect_valid_evidence_ids,
    format_blind_packet_for_prompt,
    prepare_blind_packet,
    run_dual_judge_offline,
    validate_judge_output,
)
from trader.research_bench import make_blind_packet


# The adversarial real-world IDs from the m010 incident (Sturm Graz vs
# Rennes, daily-20260915T000150Z): long slugs that induced mid-ID ``…``
# truncation in both judges independently.  Re-indexed to this module's
# two-item fixture (indices 0/1 instead of the incident's 2/6) — the slug
# bodies are byte-identical to the incident.
_M010_LONG_ID = "evidence-0-wikipedia-2026-27-sk-sturm-graz-season"
_M010_TRUNCATED_ID = "evidence-0-wikipedia-2026-27-sk-stu…ason"
_M010_LONG_ID_6 = "evidence-1-transfermarkt-sk-sturm-graz-schedule-26-27"
_M010_TRUNCATED_ID_6 = "evidence-1-transfermarkt-sk-stu…6-27"


def _case() -> dict:
    """Case whose evidence source names generate the adversarial long IDs."""
    return {
        "id": "daily-20260915T000150Z-m010-t91",
        "cutoff_at": "2026-09-15T00:00:00Z",
        "question": "Sturm Graz vs Rennes?",
        "evidence": [
            {
                "claim": "Long slug source",
                "source_url": "https://en.wikipedia.org/wiki/2026%E2%80%9327_SK_Sturm_Graz_season",
                "source_name": "Wikipedia 2026-27 SK Sturm Graz season",
                "published_at": "2026-09-14T08:00:00Z",
            },
            {
                "claim": "Second long slug source",
                "source_url": "https://www.transfermarkt.example",
                "source_name": "Transfermarkt SK Sturm Graz schedule 26/27",
                "published_at": "2026-09-14T09:00:00Z",
            },
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "",
        "summary": "Long slug evidence test case.",
    }


class TestShortEvidenceIds:
    def test_generated_ids_are_short_with_full_slug_audit_mapping(self):
        packet = make_blind_packet(_case())
        ids = [e["evidence_id"] for e in packet["evidence"]]
        assert ids == ["evidence-0", "evidence-1"]
        full_ids = [e["evidence_full_id"] for e in packet["evidence"]]
        assert full_ids == [_M010_LONG_ID, _M010_LONG_ID_6]

    def test_collect_valid_evidence_ids_accepts_short_and_legacy_forms(self):
        blind = prepare_blind_packet(_case(), cutoff_at="2026-09-15T00:00:00Z")
        valid = collect_valid_evidence_ids(blind)
        assert "evidence-0" in valid
        assert "evidence-1" in valid
        # Legacy long-form IDs (pre-#432 packets / historical transcripts)
        assert _M010_LONG_ID in valid
        assert _M010_LONG_ID_6 in valid

    def test_collect_recomputes_legacy_form_when_full_id_absent(self):
        # Pre-#432 packets carry only the long-form evidence_id.
        legacy_blind = {
            "evidence": [
                {
                    "evidence_id": _M010_LONG_ID,
                    "source_name": "Wikipedia 2026-27 SK Sturm Graz season",
                }
            ]
        }
        valid = collect_valid_evidence_ids(legacy_blind)
        assert _M010_LONG_ID in valid


class TestEllipsisRejection:
    def test_unicode_ellipsis_id_rejected_with_explicit_error(self):
        valid = frozenset({_M010_LONG_ID})
        with pytest.raises(JudgeValidationError, match="truncated IDs.*#432"):
            validate_judge_output(
                {
                    "case_id": "c",
                    "judge_id": "judge-a",
                    "label": "CLEAR",
                    "confidence": 0.9,
                    "material_evidence_ids": [_M010_TRUNCATED_ID],
                    "rationale": "ok",
                },
                "c",
                "judge-a",
                valid_evidence_ids=valid,
            )

    def test_ascii_ellipsis_id_rejected(self):
        valid = frozenset({_M010_LONG_ID})
        with pytest.raises(JudgeValidationError, match="truncated IDs"):
            validate_judge_output(
                {
                    "case_id": "c",
                    "judge_id": "judge-a",
                    "label": "CLEAR",
                    "confidence": 0.9,
                    "material_evidence_ids": [
                        "evidence-2-wikipedia-2026-27-sk-stu...ason"
                    ],
                    "rationale": "ok",
                },
                "c",
                "judge-a",
                valid_evidence_ids=valid,
            )

    def test_ellipsis_rejected_even_without_valid_id_set(self):
        # Fail-closed even when the caller supplies no grounding set.
        with pytest.raises(JudgeValidationError, match="truncated IDs"):
            validate_judge_output(
                {
                    "case_id": "c",
                    "judge_id": "judge-a",
                    "label": "CLEAR",
                    "confidence": 0.9,
                    "material_evidence_ids": [_M010_TRUNCATED_ID_6],
                    "rationale": "ok",
                },
                "c",
                "judge-a",
            )

    def test_plain_mistruncation_still_rejected_as_unknown(self):
        valid = frozenset({_M010_LONG_ID})
        with pytest.raises(JudgeValidationError, match="unknown IDs"):
            validate_judge_output(
                {
                    "case_id": "c",
                    "judge_id": "judge-a",
                    "label": "CLEAR",
                    "confidence": 0.9,
                    "material_evidence_ids": [
                        "evidence-2-wikipedia-2026-27-sk-sturm"
                    ],
                    "rationale": "ok",
                },
                "c",
                "judge-a",
                valid_evidence_ids=valid,
            )


class TestShortIdPipelineConsistency:
    def _judge_output(self, evidence_ids, judge_id="judge-a"):
        return {
            "case_id": "daily-20260915T000150Z-m010-t91",
            "judge_id": judge_id,
            "label": "CLEAR",
            "confidence": 0.85,
            "material_evidence_ids": evidence_ids,
            "rationale": "Adequate evidence.",
        }

    def test_short_ids_validate_end_to_end(self):
        result = run_dual_judge_offline(
            _case(),
            self._judge_output(["evidence-0"], judge_id="judge-a"),
            self._judge_output(["evidence-1"], judge_id="judge-b"),
        )
        assert result.all_succeeded
        # Fixture lacks full structural-check fields (ranking/contrary_case),
        # so the case lands in review rather than silver — what matters here
        # is that both judges' short IDs validated and were preserved verbatim.
        record = (result.silver or result.review)[0]
        material = sorted(
            {
                value
                for judge in record["judges"]
                for value in judge["material_evidence_ids"]
            }
            if "judges" in record
            else record["material_evidence_ids"]
        )
        assert material == ["evidence-0", "evidence-1"]

    def test_legacy_long_ids_still_validate_end_to_end(self):
        # Historical transcripts (pre-#432 packets) must keep validating
        # after the packet generator switches to short IDs.
        result = run_dual_judge_offline(
            _case(),
            self._judge_output([_M010_LONG_ID], judge_id="judge-a"),
            self._judge_output([_M010_LONG_ID_6], judge_id="judge-b"),
        )
        assert result.all_succeeded

    def test_incident_truncated_ids_rejected_end_to_end(self):
        result = run_dual_judge_offline(
            _case(),
            self._judge_output([_M010_TRUNCATED_ID], judge_id="judge-a"),
            self._judge_output([_M010_TRUNCATED_ID], judge_id="judge-b"),
        )
        assert not result.all_succeeded
        assert any("truncated IDs" in e for e in result.errors)


class TestPromptHardening:
    def test_prompt_contains_anti_truncation_constraints(self):
        md = format_blind_packet_for_prompt(
            _case(), "2026-09-15T00:00:00Z", "judge-a"
        )
        assert "NEVER truncate" in md
        assert "…" in md  # the ellipsis is named explicitly
        assert "short codes" in md
        assert "evidence-0" in md  # short IDs present in the packet body

    def test_spawn_preamble_contains_anti_truncation_constraints(self):
        from scripts.prepare_dual_judge import SPAWN_TASK_ROLE_PREAMBLE

        assert "NEVER truncate" in SPAWN_TASK_ROLE_PREAMBLE
        assert "…" in SPAWN_TASK_ROLE_PREAMBLE
        assert "short codes" in SPAWN_TASK_ROLE_PREAMBLE


class TestReviewFixes:
    """R1 review (PR #433) regression: P1 full_id leak, P2 fallback fabrication."""

    def test_p1_evidence_full_id_not_leaked_into_judge_prompt(self):
        md = format_blind_packet_for_prompt(_case(), "2026-09-15T00:00:00Z", "judge-a")
        assert _M010_LONG_ID not in md
        assert _M010_LONG_ID_6 not in md
        assert "evidence_full_id" not in md
        # short IDs still present for the judge to reference
        assert "evidence-0" in md and "evidence-1" in md

    def test_p2_no_fabricated_fallback_ids(self):
        # Legacy blind packet carrying only its long-form evidence_id:
        # collect_valid must NOT recompute/fabricate an extra "evidence-0-…"
        # ID from the post-filter enumerate index (review P2).
        legacy_blind = {
            "evidence": [
                {"evidence_id": "evidence-1-bbc-sport", "source_name": "BBC Sport"}
            ]
        }
        valid = collect_valid_evidence_ids(legacy_blind)
        assert valid == frozenset({"evidence-1-bbc-sport"})
