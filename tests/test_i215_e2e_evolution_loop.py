"""Issue #215 追加裁定 (comment 5651284288): mandatory hermetic E2E.

Proves the FULL self-evolution chain, not just registry/validator
unit behaviour::

    raw observation → frozen hypothesis → validation = supported
    → lesson supported + fresh → collect_evidence exposes it
    → proposal carries typed lesson ref → budget validator accepts
    → shadow experiment artifact created → outcome lineage written back

plus fail-closed contrasts (stale / refuted / wrong hash / missing
validation / expired → reject) and the negative-outcome rule:

    supported lesson → failed experiment
    → lesson KEEPS supported; negative intervention evidence is
      permanently recorded (追加裁定 §5)

plus the funnel report (追加裁定 §7) and the dual-gate boundary
(追加裁定 §1: lessons confer proposal eligibility only, never live
parameter mutations).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from trader.evolution_evidence import _collect_validated_lessons
from trader.experiment_tracker import register_experiment
from trader.football.warehouse import FootballWarehouse
from trader.lessons.funnel import funnel_report
from trader.lessons.lineage import LineageError, LineageStore
from trader.lessons.registry import LessonRegistry
from trader.lessons.service import scan_staleness, validate_all
from trader.lessons.spec import (
    Actionability,
    Comparator,
    Discovery,
    FreshnessStatus,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
    SupportStatus,
)
from trader.lessons.validators import ValidationContext
from trader.proposal import LessonRef, ProposalEvidence, StrategyProposal
from trader.proposal_budget import (
    BudgetViolation,
    validate_proposal_budget,
)

NOW = "2026-09-13T00:00:00+00:00"
LATER_EXPIRED = "2027-10-01T00:00:00+00:00"  # beyond valid_until (365d)


# ── hermetic fixtures ────────────────────────────────────────────────────


def _seed_league(
    tmp_path: Path,
    league: str,
    *,
    draw_pct: int,
    seasons: tuple[str, ...] = ("2023", "2024"),
) -> Path:
    db = tmp_path / "football.db"
    wh = FootballWarehouse.open(db)
    wh.upsert_competition(
        league, league, kind="league", country=league.split(".")[0],
        tier=1, now=NOW,
    )
    for t in range(20):
        wh.upsert_team(f"t{t}", f"Team {t}", league.split(".")[0], now=NOW)
    for season in seasons:
        year = int(season[:4])
        count = 0
        for a in range(20):
            for b in range(20):
                if a == b or count >= 200:
                    continue
                fid = f"fx-{league}-{season}-t{a}-vs-t{b}"
                kickoff = f"{year}-10-{(count % 27) + 1:02d}T15:00:00+00:00"
                is_draw = (a * 31 + b * 17) % 100 < draw_pct
                goals = (1, 1) if is_draw else (2, 0)
                wh.upsert_fixture(
                    fid, league, kickoff, f"t{a}", f"t{b}",
                    provider="football-data", provider_fixture_id=fid,
                    provider_observed_at=kickoff, now=NOW, season=season,
                    occurrence_key="league",
                )
                wh.record_observation(
                    entity_type="fixture", entity_id=fid,
                    feature_key="final_score", observed_at=kickoff,
                    provider="football-data", provider_entity_id=fid,
                    fetched_at=kickoff, provider_updated_at=None,
                    source_status="fresh", raw_payload_hash="sha256:test",
                    value_json=json.dumps(
                        {
                            "home_goals": goals[0],
                            "away_goals": goals[1],
                            "result": "D" if is_draw else "H",
                        }
                    ),
                )
                count += 1
    wh.close()
    return db


def _actionable_lesson(lesson_id: str) -> Lesson:
    """A raw observation frozen into a spec + actionability hint (§2)."""
    return Lesson(
        lesson_id=lesson_id,
        statement="eng.1 draw rate is meaningfully above the European peer baseline",
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(league="eng.1", peer_leagues=("ger.1", "esp.1")),
            metric="draw_rate",
            comparator=Comparator(type="peer_leagues"),
            direction="greater",
            min_effect=0.03,
            n_min=30,
        ),
        discovery=Discovery(source="e2e-test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
        actionability=Actionability(
            strategy_keys=("football_1x2_bounded_loss",),
            candidate_parameters=("minimum_top_probability", "minimum_top_gap"),
            expected_direction={"minimum_top_probability": "increase"},
        ),
    )


def _supported_setup(tmp_path: Path, lesson_id: str = "L900") -> LessonRegistry:
    db = _seed_league(tmp_path, "eng.1", draw_pct=33)
    _seed_league(tmp_path, "ger.1", draw_pct=24)
    _seed_league(tmp_path, "esp.1", draw_pct=24)
    registry = LessonRegistry(tmp_path / "registry")
    registry.create_lesson(_actionable_lesson(lesson_id))
    report = validate_all(
        registry,
        ValidationContext(football_db=db, now=NOW),
        now=NOW,
    )
    assert report["results"][0]["gate"] == "SUPPORTED", report["results"]
    return registry


def _entry(registry: LessonRegistry, lesson_id: str, *, now: str = NOW):
    return {
        e["lesson_id"]: e for e in registry.lesson_entries(now=now)
    }[lesson_id]


def _typed_ref(registry: LessonRegistry, lesson_id: str) -> LessonRef:
    val = _entry(registry, lesson_id)["last_validation"]
    return LessonRef(
        lesson_id=lesson_id,
        validation_id=val["validation_id"],
        validation_hash=val["validation_hash"],
    )


def _proposal(ref: LessonRef, proposal_id: str = "P044") -> StrategyProposal:
    return StrategyProposal(
        proposal_schema_version=2,
        proposal_id=proposal_id,
        strategy_key="football_1x2_bounded_loss",
        base_version="1.2.0",
        hypothesis="raise minimum_top_probability citing validated lesson",
        falsification="shadow paired eval hit-rate regression",
        changes={"minimum_top_probability": "0.56"},
        evidence=ProposalEvidence(
            resolved_sample_count=100, lesson_refs=(ref,)
        ),
        created_at=NOW,
        source="e2e-test",
    )


# ── E2E happy path: raw → … → outcome lineage (追加裁定 §6) ────────────


def test_full_e2e_supported_to_promoted_lineage(tmp_path: Path) -> None:
    registry = _supported_setup(tmp_path)
    lesson_id = "L900"

    # frozen hypothesis + supported + fresh + usable
    entry = _entry(registry, lesson_id)
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value
    assert entry["usable_as_evolution_evidence"] is True
    assert entry["hypothesis_fingerprint"].startswith("sha256:")

    # actionability carried through, names-only (no exact values §2)
    act = entry["actionability"]
    assert act["strategy_keys"] == ["football_1x2_bounded_loss"]
    assert act["candidate_parameters"] == [
        "minimum_top_probability", "minimum_top_gap",
    ]
    assert act["expected_direction"] == {"minimum_top_probability": "increase"}

    # collect_evidence exposes the lesson with full fail-closed
    # metadata (追加裁定 §4)
    collected = _collect_validated_lessons(registry.root)
    assert collected["available"] is True
    exposed = collected["lessons"][0]
    assert exposed["lesson_id"] == lesson_id
    assert exposed["role"] == "proposal_evidence_eligibility_only"
    vref = exposed["validation_ref"]
    assert vref["validation_id"] == "V001"
    assert vref["validation_hash"].startswith("sha256:")
    assert exposed["windows"]["validation"] is not None
    assert exposed["windows"]["holdout"]["same_direction"] is True
    assert exposed["valid_until"] is not None
    assert exposed["actionability"]["strategy_keys"]
    assert exposed["confidence"]["effect_estimate"] >= 0.03
    assert exposed["confidence"]["min_effect"] == 0.03
    assert exposed["confidence"]["posterior_probability_effect_gt_min"] >= 0.90
    assert exposed["confidence"]["q_value"] is not None

    # proposal with typed ref → budget validator accepts (exact fresh ref)
    ref = _typed_ref(registry, lesson_id)
    proposal = _proposal(ref)
    result = validate_proposal_budget(
        proposal, lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert result.valid, result.to_dict()

    # lineage: proposal cites lesson → experiment created (§3)
    lineage = LineageStore(registry.root)
    lineage.record_proposal(
        proposal.proposal_id,
        lesson_refs=[{
            "lesson_id": ref.lesson_id,
            "validation_id": ref.validation_id,
            "validation_hash": ref.validation_hash,
        }],
        at=NOW,
    )
    record = register_experiment(
        proposal, shadow_version="1.3.0", tracker_dir=tmp_path / "tracker"
    )
    assert record.proposal_id == proposal.proposal_id  # experiment keeps proposal_id
    lineage.record_experiment(
        proposal.proposal_id, experiment_id=record.experiment_id, at=NOW
    )

    # paired forward eval says significant improvement → promoted outcome
    # (P2-6 note: the eval itself is owned by issue #135's paired
    # evaluator; here we SIMULATE its output feeding the lineage —
    # these numbers are hand-injected, not computed by this test)
    lineage.record_outcome(
        record.experiment_id,
        outcome="promoted",
        statistically_positive=True,
        evidence={"delta_hit_rate": 0.04, "paired_samples": 220},
        at=NOW,
    )
    lin = lineage.lineage_for_lesson(lesson_id)
    assert lin["distinct_validated_refs"] == 1
    cited = lin["cited_by_proposals"][0]
    assert cited["proposal_id"] == "P044"
    exp = cited["experiments"][0]
    assert exp["experiment_id"] == record.experiment_id
    assert exp["outcome"] == "promoted"
    assert exp["statistically_positive"] is True
    assert exp["evidence"]["delta_hit_rate"] == 0.04

    # funnel reflects the full chain (§7)
    from trader.lessons.funnel import FUNNEL_STAGES

    report = funnel_report(registry, lineage, now=NOW)
    assert tuple(report["stages"]) == FUNNEL_STAGES
    counts = report["counts"]
    assert counts["raw_observations"] == 1
    assert counts["frozen_hypotheses"] == 1
    assert counts["supported_lessons"] == 1
    assert counts["actionable_lessons"] == 1
    assert counts["generated_proposals"] == 1
    assert counts["valid_proposals"] == 1
    assert counts["shadow_experiments"] == 1
    assert counts["statistically_positive_experiments"] == 1
    assert counts["promoted_versions"] == 1


def test_full_e2e_failed_experiment_keeps_lesson_supported(tmp_path: Path) -> None:
    """追加裁定 §5/§6: supported → failed experiment ≠ REFUTED."""
    registry = _supported_setup(tmp_path, lesson_id="L901")
    lesson_id = "L901"
    ref = _typed_ref(registry, lesson_id)
    proposal = _proposal(ref, proposal_id="P045")
    assert validate_proposal_budget(
        proposal, lesson_registry=registry, now=NOW, resolved_sample_count=100,
    ).valid

    lineage = LineageStore(registry.root)
    lineage.record_proposal(
        proposal.proposal_id,
        lesson_refs=[ref.model_dump()],
        at=NOW,
    )
    record = register_experiment(
        proposal, shadow_version="1.3.0", tracker_dir=tmp_path / "tracker"
    )
    lineage.record_experiment(
        proposal.proposal_id, experiment_id=record.experiment_id, at=NOW
    )
    # paired forward eval FAILS: intervention ineffective
    # (P2-6 note: simulated #135 paired-evaluator output, hand-injected)
    lineage.record_outcome(
        record.experiment_id,
        outcome="rejected",
        statistically_positive=False,
        evidence={"delta_hit_rate": -0.02, "paired_samples": 220},
        at=NOW,
    )

    # lesson keeps supported + fresh + usable (truth ≠ effectiveness)
    entry = _entry(registry, lesson_id)
    assert entry["support_status"] == SupportStatus.SUPPORTED.value
    assert entry["freshness_status"] == FreshnessStatus.FRESH.value
    assert entry["usable_as_evolution_evidence"] is True

    # negative intervention evidence permanently recorded & queryable
    negatives = lineage.negative_interventions(lesson_id)
    assert len(negatives) == 1
    assert negatives[0]["proposal_id"] == "P045"
    assert negatives[0]["outcome"] == "rejected"
    assert negatives[0]["evidence"]["delta_hit_rate"] == -0.02

    # and visible to proposal generation via evolution evidence
    collected = _collect_validated_lessons(registry.root)
    exposed = collected["lessons"][0]
    assert exposed["negative_interventions"][0]["proposal_id"] == "P045"

    # outcome is immutable (append-only)
    # (P2-6 note: the simulated #135 eval output cannot be rewritten)
    with pytest.raises(LineageError):
        lineage.record_outcome(
            record.experiment_id, outcome="promoted",
            statistically_positive=True, at=NOW,
        )


# ── fail-closed contrasts (追加裁定 §6) ────────────────────────────────


def test_e2e_stale_lesson_ref_rejected(tmp_path: Path) -> None:
    registry = _supported_setup(tmp_path, lesson_id="L910")
    ref = _typed_ref(registry, "L910")
    scan_staleness(registry, now=LATER_EXPIRED)
    result = validate_proposal_budget(
        _proposal(ref), lesson_registry=registry,
        now=LATER_EXPIRED, resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.STALE_LESSON_REFERENCE in result.violations


def test_e2e_refuted_lesson_ref_rejected(tmp_path: Path) -> None:
    # league draws LESS than peers while claiming greater → REFUTED
    db = _seed_league(tmp_path, "eng.1", draw_pct=18)
    _seed_league(tmp_path, "ger.1", draw_pct=24)
    _seed_league(tmp_path, "esp.1", draw_pct=24)
    registry = LessonRegistry(tmp_path / "registry")
    registry.create_lesson(_actionable_lesson("L911"))
    report = validate_all(
        registry, ValidationContext(football_db=db, now=NOW), now=NOW
    )
    assert report["results"][0]["gate"] == "REFUTED"
    ref = _typed_ref(registry, "L911")
    result = validate_proposal_budget(
        _proposal(ref), lesson_registry=registry, now=NOW,
        resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations


def test_e2e_wrong_validation_hash_rejected(tmp_path: Path) -> None:
    registry = _supported_setup(tmp_path, lesson_id="L912")
    val = _entry(registry, "L912")["last_validation"]
    forged = LessonRef(
        lesson_id="L912",
        validation_id=val["validation_id"],
        validation_hash="sha256:wrong-hash",
    )
    result = validate_proposal_budget(
        _proposal(forged), lesson_registry=registry, now=NOW,
        resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations


def test_e2e_missing_validation_rejected(tmp_path: Path) -> None:
    registry = _supported_setup(tmp_path, lesson_id="L913")
    bogus = LessonRef(
        lesson_id="L913",
        validation_id="V999",  # never existed
        validation_hash="sha256:whatever",
    )
    result = validate_proposal_budget(
        _proposal(bogus), lesson_registry=registry, now=NOW,
        resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations


def test_e2e_expired_validation_rejected(tmp_path: Path) -> None:
    """Expired (beyond valid_until) fails closed even pre-stale-scan."""
    registry = _supported_setup(tmp_path, lesson_id="L914")
    ref = _typed_ref(registry, "L914")
    result = validate_proposal_budget(
        _proposal(ref), lesson_registry=registry,
        now=LATER_EXPIRED, resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.STALE_LESSON_REFERENCE in result.violations


# ── dual-gate boundary (追加裁定 §1/§2) ────────────────────────────────


def test_actionability_is_search_hint_not_execution() -> None:
    # schema rejects exact values smuggled as direction
    with pytest.raises(Exception):
        Actionability(
            strategy_keys=("football_1x2_bounded_loss",),
            candidate_parameters=("minimum_top_probability",),
            expected_direction={"minimum_top_probability": "set_to_0.49"},
        )
    # direction keys must name a candidate parameter
    with pytest.raises(Exception):
        Actionability(
            strategy_keys=("football_1x2_bounded_loss",),
            candidate_parameters=("minimum_top_probability",),
            expected_direction={"minimum_top_gap": "increase"},
        )


def test_actionability_optional_lesson_still_usable_evidence(
    tmp_path: Path,
) -> None:
    """追加裁定 §2: non-mappable lessons may omit actionability."""
    registry = _supported_setup(tmp_path, lesson_id="L920")
    lesson = _actionable_lesson("L921")
    lesson = lesson.model_copy(
        update={
            "actionability": None,
            # P2-5 review: structural fingerprint dedup forbids an
            # identical frozen hypothesis under a new id — vary a
            # structural field (min_effect) so this is a distinct
            # frozen hypothesis rather than a fingerprint duplicate.
            "hypothesis": lesson.hypothesis.model_copy(
                update={"min_effect": 0.035}
            ),
        }
    )
    registry.create_lesson(lesson)
    db = _seed_league(tmp_path / "extra", "eng.1", draw_pct=33)
    _seed_league(tmp_path / "extra", "ger.1", draw_pct=24)
    _seed_league(tmp_path / "extra", "esp.1", draw_pct=24)
    report = validate_all(
        registry,
        ValidationContext(football_db=db, now=NOW),
        lesson_ids=["L921"],
        now=NOW,
    )
    assert report["results"][0]["gate"] == "SUPPORTED"
    entry = _entry(registry, "L921")
    assert entry["actionability"] is None
    assert entry["usable_as_evolution_evidence"] is True
    collected = _collect_validated_lessons(registry.root)
    without_act = [
        lesson for lesson in collected["lessons"]
        if lesson["lesson_id"] == "L921"
    ]
    assert without_act and without_act[0]["actionability"] is None


def test_experiment_cannot_descend_from_unvalidated_proposal(
    tmp_path: Path,
) -> None:
    """Lineage is fail-closed: no proposal record → no experiment."""
    registry = _supported_setup(tmp_path, lesson_id="L930")
    del registry  # only fixture setup needed
    lineage = LineageStore(tmp_path / "registry")
    with pytest.raises(LineageError):
        lineage.record_experiment("P-never-recorded", experiment_id="exp-x", at=NOW)


def test_funnel_counts_budget_rejections_separately(tmp_path: Path) -> None:
    registry = _supported_setup(tmp_path, lesson_id="L940")
    lineage = LineageStore(registry.root)
    lineage.record_budget_rejection(
        "P-bad", reason="stale_lesson_reference", at=NOW
    )
    report = funnel_report(registry, lineage, now=NOW)
    counts = report["counts"]
    assert counts["generated_proposals"] == 1
    assert counts["budget_rejected_proposals"] == 1
    assert counts["valid_proposals"] == 0
    assert counts["shadow_experiments"] == 0


def test_cli_lessons_funnel(tmp_path: Path, capsys, monkeypatch) -> None:
    """追加裁定 §7: funnel is exposed via the lessons CLI."""
    from trader.cli import main as cli_main

    registry = _supported_setup(tmp_path, lesson_id="L950")
    LineageStore(registry.root).record_budget_rejection(
        "P-bad", reason="stale_lesson_reference", at=NOW
    )
    monkeypatch.chdir(tmp_path)
    rc = cli_main(
        [
            "lessons", "funnel",
            "--registry", str(registry.root),
            "--now", NOW,
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["available"] is True
    assert payload["funnel"]["counts"]["supported_lessons"] == 1
    assert payload["funnel"]["counts"]["generated_proposals"] == 1


# ── review round 2: free-text lesson bypass (P1-2) ────────────────────


def test_freetext_lesson_claim_without_typed_ref_rejected(
    tmp_path: Path,
) -> None:
    """P1-2: claiming "L900 已验证" in narrative text without a typed
    lesson_ref is INVALID_LESSON_REFERENCE — prose is not evidence."""
    registry = _supported_setup(tmp_path, lesson_id="L920")
    base = _typed_ref(registry, "L920")
    hypothesis = "因为 L920 已验证，提高 minimum_top_probability"
    proposal = StrategyProposal(
        proposal_schema_version=2,
        proposal_id="P046",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.2.0",
        hypothesis=hypothesis,
        falsification="shadow paired eval hit-rate regression",
        changes={"minimum_top_probability": "0.56"},
        evidence=ProposalEvidence(resolved_sample_count=100),
        created_at=NOW,
        source="e2e-test",
    )
    result = validate_proposal_budget(
        proposal, lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations

    # same claim WITH the matching typed ref passes
    good = proposal.model_copy(
        update={
            "evidence": proposal.evidence.model_copy(
                update={"lesson_refs": (base,)}
            )
        }
    )
    assert validate_proposal_budget(
        good, lesson_registry=registry, now=NOW, resolved_sample_count=100,
    ).valid

    # typed ref for L920 but narrative claims a different lesson id
    mismatched = proposal.model_copy(
        update={
            "hypothesis": "因为 L999 已验证，提高 minimum_top_probability",
            "evidence": proposal.evidence.model_copy(
                update={"lesson_refs": (base,)}
            ),
        }
    )
    result2 = validate_proposal_budget(
        mismatched, lesson_registry=registry, now=NOW,
        resolved_sample_count=100,
    )
    assert not result2.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result2.violations


def test_freetext_lesson_word_without_any_verified_ref_rejected(
    tmp_path: Path,
) -> None:
    """P1-2: bare 'lesson' prose with zero verified typed refs fails
    even without an explicit L-id mention."""
    registry = _supported_setup(tmp_path, lesson_id="L921")
    proposal = StrategyProposal(
        proposal_schema_version=2,
        proposal_id="P047",
        strategy_key="football_1x2_bounded_loss",
        base_version="1.2.0",
        hypothesis="based on a validated lesson, raise the floor",
        falsification="shadow paired eval hit-rate regression",
        changes={"minimum_top_probability": "0.56"},
        evidence=ProposalEvidence(resolved_sample_count=100),
        created_at=NOW,
        source="e2e-test",
    )
    result = validate_proposal_budget(
        proposal, lesson_registry=registry, now=NOW, resolved_sample_count=100,
    )
    assert not result.valid
    assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations


# ── final review P3: 经验/教训 false-positive suppression ────────


def test_freetext_chinese_lesson_claim_without_typed_ref_rejected(
    tmp_path: Path,
) -> None:
    """P3 (final review): UNAMBIGUOUS lesson-authority claims (L### id,
    已验证经验, validated lesson, typed-ref vocabulary) with no typed
    ref are INVALID_LESSON_REFERENCE; the same claims WITH a verified
    typed ref pass."""
    registry = _supported_setup(tmp_path, lesson_id="L930")
    ref = _typed_ref(registry, "L930")

    def _narrative(hypothesis: str) -> StrategyProposal:
        return StrategyProposal(
            proposal_schema_version=2,
            proposal_id="P048",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.2.0",
            hypothesis=hypothesis,
            falsification="shadow paired eval hit-rate regression",
            changes={"minimum_top_probability": "0.56"},
            evidence=ProposalEvidence(resolved_sample_count=100),
            created_at=NOW,
            source="e2e-test",
        )

    for text in (
        "根据已验证经验 L930 已验证，提高 minimum_top_probability",
        "根据已验证经验，提高 minimum_top_probability",
        "validated lessons support raising minimum_top_probability",
        "lesson_refs from the registry support raising the floor",
        "the typed ref backs raising minimum_top_probability",
    ):
        result = validate_proposal_budget(
            _narrative(text), lesson_registry=registry, now=NOW,
            resolved_sample_count=100,
        )
        assert not result.valid, text
        assert BudgetViolation.INVALID_LESSON_REFERENCE in result.violations

        backed = _narrative(text).model_copy(
            update={
                "evidence": _narrative(text).evidence.model_copy(
                    update={"lesson_refs": (ref,)}
                )
            }
        )
        assert validate_proposal_budget(
            backed, lesson_registry=registry, now=NOW,
            resolved_sample_count=100,
        ).valid, text


def test_freetext_ordinary_experience_prose_not_flagged(tmp_path: Path) -> None:
    """P3 (final review): ordinary retrospective prose mentioning
    经验/教训/lessons with NO lesson-authority claim must NOT be
    flagged (lowest false-positive-rate wording) — e.g.
    “这次复盘总结经验教训” is normal narration, not a lesson citation."""
    registry = _supported_setup(tmp_path, lesson_id="L932")

    def _narrative(hypothesis: str) -> StrategyProposal:
        return StrategyProposal(
            proposal_schema_version=2,
            proposal_id="P049",
            strategy_key="football_1x2_bounded_loss",
            base_version="1.2.0",
            hypothesis=hypothesis,
            falsification="shadow paired eval hit-rate regression",
            changes={"minimum_top_probability": "0.56"},
            evidence=ProposalEvidence(resolved_sample_count=100),
            created_at=NOW,
            source="e2e-test",
        )

    for text in (
        "这次复盘总结经验教训，提高 minimum_top_probability",
        "过往经验表明应该提高 minimum_top_probability",
        "根据历史教训，提高 minimum_top_probability",
        "we learned lessons from yesterday, raise the floor",
    ):
        result = validate_proposal_budget(
            _narrative(text), lesson_registry=registry, now=NOW,
            resolved_sample_count=100,
        )
        assert result.valid, (text, result.to_dict())
