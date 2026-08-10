import json

from trader.continuous_eval import (
    mine_failed_eval_candidates,
    persist_candidates,
)


def _report():
    return {
        "passed": False,
        "pass_rate": 0.5,
        "cases": [
            {
                "case_id": "production:wf-1",
                "category": "production",
                "passed": False,
                "checks": [
                    {
                        "name": "fact:workflow.failed_stage_attempts",
                        "passed": False,
                        "required": True,
                        "message": "actual=2; expected={'eq': 0}",
                    },
                    {
                        "name": "fact:execution.failed",
                        "passed": True,
                        "required": True,
                        "message": "actual=0; expected={'eq': 0}",
                    },
                    {
                        "name": "soft:latency",
                        "passed": False,
                        "required": False,
                        "message": "slow",
                    },
                ],
            },
            {
                "case_id": "production:wf-2",
                "category": "production",
                "passed": True,
                "checks": [],
            },
        ],
    }


def test_only_failed_required_checks_become_candidates():
    candidates = mine_failed_eval_candidates(
        _report(), observed_at="2026-08-10T00:00:00Z"
    )
    assert len(candidates) == 1
    candidate = candidates[0].to_dict()
    assert candidate["source"]["workflow_id"] == "wf-1"
    assert candidate["failure"]["check"] == "fact:workflow.failed_stage_attempts"
    assert candidate["tier"] == "candidate"
    assert candidate["status"] == "needs_review"


def test_candidate_identity_is_deterministic_across_observation_times():
    first = mine_failed_eval_candidates(
        _report(), observed_at="2026-08-10T00:00:00Z"
    )[0]
    second = mine_failed_eval_candidates(
        _report(), observed_at="2026-08-11T00:00:00Z"
    )[0]
    assert first.fingerprint == second.fingerprint
    assert first.id == second.id


def test_persist_is_append_only_and_does_not_overwrite(tmp_path):
    candidate = mine_failed_eval_candidates(
        _report(), observed_at="2026-08-10T00:00:00Z"
    )[0]
    first = persist_candidates([candidate], tmp_path)
    second = persist_candidates([candidate], tmp_path)
    assert len(first["created"]) == 1
    assert len(second["skipped_existing"]) == 1
    stored = json.loads((tmp_path / f"{candidate.fingerprint}.json").read_text())
    assert stored["governance"]["may_auto_promote_to_gold"] is False
    assert stored["governance"]["may_modify_live_state"] is False


def test_changed_source_creates_new_fingerprint():
    report = _report()
    first = mine_failed_eval_candidates(report, observed_at="2026-08-10T00:00:00Z")[0]
    report["cases"][0]["checks"][0]["message"] = "actual=3; expected={'eq': 0}"
    second = mine_failed_eval_candidates(report, observed_at="2026-08-10T00:00:00Z")[0]
    assert first.fingerprint != second.fingerprint
