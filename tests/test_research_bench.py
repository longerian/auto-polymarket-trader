from trader.research_bench import (
    adjudicate_silver,
    aggregate_veto_metrics,
    grade_research_case,
    make_blind_packet,
    parse_judges,
)


def test_blind_packet_filters_post_cutoff_evidence():
    """Evidence published after cutoff_at must be excluded from blind packet."""
    case = {
        "id": "cutoff-test-1",
        "cutoff_at": "2026-08-09T12:00:00Z",
        "evidence": [
            {
                "claim": "pre-cutoff item",
                "source_url": "https://example.com/a",
                "source_name": "Pre",
                "published_at": "2026-08-09T08:00:00Z",
            },
            {
                "claim": "post-cutoff item",
                "source_url": "https://example.com/b",
                "source_name": "Post",
                "published_at": "2026-08-09T13:00:00Z",  # after cutoff
            },
        ],
    }
    packet = make_blind_packet(case)
    claims = [e["claim"] for e in packet["evidence"]]
    assert "pre-cutoff item" in claims
    assert "post-cutoff item" not in claims


def test_blind_packet_excludes_missing_published_at():
    """Evidence with missing published_at must be excluded (fail-closed)."""
    case = {
        "id": "cutoff-test-2",
        "cutoff_at": "2026-08-09T12:00:00Z",
        "evidence": [
            {
                "claim": "valid item",
                "source_url": "https://example.com/a",
                "source_name": "Valid",
                "published_at": "2026-08-09T08:00:00Z",
            },
            {
                "claim": "no timestamp",
                "source_url": "https://example.com/b",
                "source_name": "NoTS",
                # no published_at
            },
        ],
    }
    packet = make_blind_packet(case)
    claims = [e["claim"] for e in packet["evidence"]]
    assert "valid item" in claims
    assert "no timestamp" not in claims


def test_blind_packet_assigns_deterministic_evidence_ids():
    """Evidence IDs must follow short evidence-{index} format (Issue #432).

    Legacy long slug form is preserved per-item as evidence_full_id for
    audit traceability and legacy-transcript validation compatibility.
    """
    case = {
        "id": "eid-test",
        "cutoff_at": "2026-08-09T12:00:00Z",
        "evidence": [
            {
                "claim": "first",
                "source_url": "https://example.com",
                "source_name": "Sports Mole",
                "published_at": "2026-08-09T08:00:00Z",
            },
            {
                "claim": "second",
                "source_url": "https://example.com",
                "source_name": "BBC Sport",
                "published_at": "2026-08-09T09:00:00Z",
            },
        ],
    }
    packet = make_blind_packet(case)
    ids = [e["evidence_id"] for e in packet["evidence"]]
    assert ids == ["evidence-0", "evidence-1"]
    full_ids = [e["evidence_full_id"] for e in packet["evidence"]]
    assert full_ids == [
        "evidence-0-sports-mole",
        "evidence-1-bbc-sport",
    ]


def test_blind_packet_strips_extended_hindsight():
    """Blind packet must strip actual_result, settlement, resolution, outcome."""
    case = {
        "id": "ext-test",
        "cutoff_at": "2026-08-09T12:00:00Z",
        "actual_result": "home_win",
        "settlement": "settled",
        "resolution": "resolved",
        "outcome": "win",
        "evidence": [],
    }
    packet = make_blind_packet(case)
    assert "actual_result" not in packet
    assert "settlement" not in packet
    assert "resolution" not in packet
    assert "outcome" not in packet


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
            {"case_id": "c1", "judge_id": "a", "label": "VETO", "confidence": 0.9},
            {"case_id": "c1", "judge_id": "b", "label": "VETO", "confidence": 0.8},
        ]
    )
    silver, review = adjudicate_silver(judges)
    assert silver[0]["label"] == "VETO"
    assert review == []


def test_judge_disagreement_requires_human_review():
    judges = parse_judges(
        [
            {"case_id": "c1", "judge_id": "a", "label": "VETO", "confidence": 0.9},
            {"case_id": "c1", "judge_id": "b", "label": "WATCH", "confidence": 0.9},
        ]
    )
    silver, review = adjudicate_silver(judges)
    assert silver == []
    assert review[0]["reason"] == "judge_disagreement"


def test_blind_packet_removes_hindsight_fields_recursively():
    """Blind packet strips hindsight fields recursively and applies whitelist."""
    # Include hindsight fields at top level and nested in whitelisted fields
    packet = make_blind_packet(
        {
            "id": "c1",
            "cutoff_at": "2026-08-09T12:00:00Z",
            "final_score": "2-1",
            "actual_result": "home_win",
            "settlement": "settled",
            "resolution": "resolved",
            "outcome": "win",
            "evidence": [
                {
                    "claim": "test",
                    "source_url": "https://example.com",
                    "source_name": "Ex",
                    "published_at": "2026-08-09T08:00:00Z",
                    "outcome": "win",  # nested hindsight - must be stripped
                }
            ],
            # Non-whitelisted field - must be excluded entirely
            "context": {"closing_price": 0.7, "team": "A"},
        }
    )
    # Hindsight fields stripped
    assert "final_score" not in packet
    assert "actual_result" not in packet
    assert "settlement" not in packet
    assert "resolution" not in packet
    assert "outcome" not in packet
    # Non-whitelisted fields excluded
    assert "context" not in packet
    # Nested hindsight in evidence also stripped
    for item in packet.get("evidence", []):
        assert "outcome" not in item


def test_veto_metrics():
    grades = [
        grade_research_case(_case(), _artifact(veto=True), {"label": "VETO"}),
        grade_research_case({**_case(), "id": "c2"}, _artifact(), {"label": "CLEAR"}),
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
