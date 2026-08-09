from trader.research_bench import (
    adjudicate_silver,
    aggregate_veto_metrics,
    grade_research_case,
    make_blind_packet,
    parse_judges,
)


def _case():
    return {
        "id": "match-1-t2",
        "cutoff_at": "2026-08-09T12:00:00Z",
        "min_evidence": 2,
        "min_publishers": 2,
        "max_evidence_age_hours": 48,
        "min_freshness_ratio": 0.5,
    }


def _artifact(veto=False):
    return {
        "ranking": ["home", "draw", "away"],
        "confidence": "high",
        "contrary_case": "Away side has a transition threat.",
        "limitations": [],
        "veto_reasons": ["material late absence"] if veto else [],
        "evidence": [
            {
                "claim": "Home starter available",
                "source_url": "https://club.example/a",
                "source_name": "Club",
                "published_at": "2026-08-09T08:00:00Z",
            },
            {
                "claim": "Away suspension confirmed",
                "source_url": "https://league.example/b",
                "source_name": "League",
                "published_at": "2026-08-08T12:00:00Z",
            },
        ],
    }


def test_research_grade_passes_grounded_fresh_artifact():
    grade = grade_research_case(_case(), _artifact(), {"label": "CLEAR"})
    assert grade.passed
    assert grade.metrics["publisher_count"] == 2.0


def test_dual_judge_agreement_becomes_silver():
    judges = parse_judges(
        [
            {
                "case_id": "c1",
                "judge_id": "a",
                "label": "VETO",
                "confidence": 0.9,
            },
            {
                "case_id": "c1",
                "judge_id": "b",
                "label": "VETO",
                "confidence": 0.8,
            },
        ]
    )
    silver, review = adjudicate_silver(judges)
    assert silver[0]["label"] == "VETO"
    assert review == []


def test_judge_disagreement_requires_human_review():
    judges = parse_judges(
        [
            {
                "case_id": "c1",
                "judge_id": "a",
                "label": "VETO",
                "confidence": 0.9,
            },
            {
                "case_id": "c1",
                "judge_id": "b",
                "label": "WATCH",
                "confidence": 0.9,
            },
        ]
    )
    silver, review = adjudicate_silver(judges)
    assert silver == []
    assert review[0]["reason"] == "judge_disagreement"


def test_blind_packet_removes_hindsight_fields_recursively():
    packet = make_blind_packet(
        {
            "id": "c1",
            "final_score": "2-1",
            "context": {"closing_price": 0.7, "team": "A"},
        }
    )
    assert "final_score" not in packet
    assert "closing_price" not in packet["context"]
    assert packet["context"]["team"] == "A"


def test_veto_metrics():
    grades = [
        grade_research_case(_case(), _artifact(veto=True), {"label": "VETO"}),
        grade_research_case(
            {**_case(), "id": "c2"}, _artifact(), {"label": "CLEAR"}
        ),
    ]
    metrics = aggregate_veto_metrics(grades)
    assert metrics["veto_precision"] == 1.0
    assert metrics["veto_recall"] == 1.0
    assert metrics["false_veto_rate"] == 0.0


def test_post_cutoff_evidence_fails_to_prevent_hindsight_leakage():
    artifact = _artifact()
    artifact["evidence"][0]["published_at"] = "2026-08-09T13:00:00Z"
    grade = grade_research_case(_case(), artifact, {"label": "CLEAR"})
    assert grade.checks["no_post_cutoff_evidence"] is False
    assert grade.metrics["post_cutoff_evidence_count"] == 1.0
    assert grade.passed is False
