"""Issue #383 — tz-aware timestamp contract for hindsight delegation.

Two production incidents shipped non-tz-aware timestamps from the
delegation generation side and were only caught at promote (exit 4):

- 10/05 (#333 audit line): post_match_claim schema defect
- 10/11 (market 4319490): ``post_match_evidence[].post_match_published_at``
  = ``"2026-09-20"`` (date-only), rejected by the fail-closed validation
  at ``trader/delegation.py`` (validate_hindsight_attribution)

The fix has two sides:

1. the spawn envelope prompt template now states the tz-aware ISO-8601
   contract explicitly (with positive/negative examples);
2. the staging ``check`` command runs a deterministic timestamp precheck
   at spawn-completion time, naming the offending field — so a date-only
   artifact is intercepted *before* the await budget is spent waiting
   for a promote that can never succeed.

Promote-side validation is unchanged and remains the single fail-closed
authority (this suite asserts the precheck does NOT relax it).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT_ROOT / "scripts" / "hindsight_staging_lifecycle.py"


def _valid_hindsight_payload(market_id: str) -> dict:
    return {
        "market_id": market_id,
        "attribution_class": "research_gap",
        "post_match_evidence": [
            {
                "post_match_claim": "赛后主帅发布会确认主力伤缺",
                "post_match_source_url": "https://example.com/post",
                "post_match_source_name": "Example",
                "post_match_source_type": "coach_presser",
                "post_match_published_at": "2026-09-20T23:00:00Z",
                "reliability_note": "official club channel",
            }
        ],
        "missing_signal_candidates": [
            {
                "post_match_claim": "赛后主帅发布会确认主力伤缺",
                "pre_match_source_url": "https://example.com/pre",
                "pre_match_published_at": "2026-08-20T10:00:00Z",
                "decision_cutoff_at": "2026-08-21T18:00:00Z",
                "evidence_diff_class": "未查",
                "original_evidence_ref": "absent",
            }
        ],
    }


def _stage(data_dir: Path, market_id: str, payload: dict) -> Path:
    from trader.delegation import hindsight_staging_path

    staging = hindsight_staging_path(data_dir, market_id)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(json.dumps(payload), encoding="utf-8")
    return staging


def _run_cli(*args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    payload = json.loads(proc.stdout)
    return proc.returncode, payload


@pytest.fixture()
def repo_data_dir() -> Path:
    # CLI path guard requires --data-dir inside the repo root (#341).
    data_dir = (
        PROJECT_ROOT / ".test-tmp" / "issue383" / uuid.uuid4().hex
    )
    data_dir.mkdir(parents=True, exist_ok=True)
    yield data_dir
    shutil.rmtree(data_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# precheck primitive (trader.delegation)
# ---------------------------------------------------------------------------

def test_precheck_accepts_tz_aware_timestamps(tmp_path: Path) -> None:
    from trader.delegation import hindsight_staging_timestamp_precheck

    staging = _stage(tmp_path, "4319490", _valid_hindsight_payload("4319490"))
    result = hindsight_staging_timestamp_precheck(staging)
    assert result == {"ok": True, "readable": True, "errors": []}


def test_precheck_rejects_date_only_post_match_published_at(
    tmp_path: Path,
) -> None:
    from trader.delegation import hindsight_staging_timestamp_precheck

    payload = _valid_hindsight_payload("4319490")
    # exact 10/11 incident shape: date-only post_match_published_at
    payload["post_match_evidence"][0]["post_match_published_at"] = (
        "2026-09-20"
    )
    staging = _stage(tmp_path, "4319490", payload)
    result = hindsight_staging_timestamp_precheck(staging)
    assert result["ok"] is False
    assert len(result["errors"]) == 1
    assert (
        "post_match_evidence[0].post_match_published_at" in result["errors"][0]
    )
    assert "timezone-aware" in result["errors"][0]
    assert "2026-09-20" in result["errors"][0]


def test_precheck_rejects_naive_timestamp_and_names_every_field(
    tmp_path: Path,
) -> None:
    from trader.delegation import hindsight_staging_timestamp_precheck

    payload = _valid_hindsight_payload("4319490")
    payload["post_match_evidence"][0]["post_match_published_at"] = (
        "2026-09-20T17:30:00"  # naive, no offset
    )
    payload["missing_signal_candidates"][0]["pre_match_published_at"] = (
        "2026-08-20"  # date-only
    )
    staging = _stage(tmp_path, "4319490", payload)
    result = hindsight_staging_timestamp_precheck(staging)
    assert result["ok"] is False
    named = " ".join(result["errors"])
    assert "post_match_evidence[0].post_match_published_at" in named
    assert "missing_signal_candidates[0].pre_match_published_at" in named
    # decision_cutoff_at was still tz-aware → not flagged
    assert "decision_cutoff_at" not in named


def test_precheck_never_raises_on_unreadable_staging(
    tmp_path: Path,
) -> None:
    from trader.delegation import hindsight_staging_timestamp_precheck

    missing = tmp_path / "absent.json"
    result = hindsight_staging_timestamp_precheck(missing)
    assert result["ok"] is False
    assert result["readable"] is False

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    result = hindsight_staging_timestamp_precheck(broken)
    assert result["ok"] is False
    assert result["readable"] is False


def test_precheck_tolerates_missing_candidates_list(tmp_path: Path) -> None:
    from trader.delegation import hindsight_staging_timestamp_precheck

    payload = _valid_hindsight_payload("4319490")
    # match_variance attributions carry no candidates — precheck must
    # not invent errors for the absent list (promote owns full checks)
    payload["attribution_class"] = "match_variance"
    payload["missing_signal_candidates"] = []
    staging = _stage(tmp_path, "4319490", payload)
    result = hindsight_staging_timestamp_precheck(staging)
    assert result["ok"] is True


# ---------------------------------------------------------------------------
# CLI wiring — check reports the precheck at spawn-completion time
# ---------------------------------------------------------------------------

def test_cli_check_flags_date_only_staging_with_field_name(
    repo_data_dir: Path,
) -> None:
    market_id = "4319490"
    payload = _valid_hindsight_payload(market_id)
    payload["post_match_evidence"][0]["post_match_published_at"] = (
        "2026-09-20"
    )
    _stage(repo_data_dir, market_id, payload)

    code, out = _run_cli(
        "check", "--market-id", market_id, "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert out["state"] == "staged"  # state machine unchanged
    assert out["timestamp_precheck"]["ok"] is False
    flagged = " ".join(out["timestamp_precheck"]["errors"])
    assert "post_match_evidence[0].post_match_published_at" in flagged
    assert "issue #383" in out["timestamp_precheck_note"]


def test_cli_check_valid_staging_precheck_ok_and_silent_note(
    repo_data_dir: Path,
) -> None:
    market_id = "m383"
    _stage(repo_data_dir, market_id, _valid_hindsight_payload(market_id))

    code, out = _run_cli(
        "check", "--market-id", market_id, "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert out["state"] == "staged"
    assert out["timestamp_precheck"] == {
        "ok": True,
        "readable": True,
        "errors": [],
    }
    assert "timestamp_precheck_note" not in out


def test_cli_check_pending_has_no_precheck_block(
    repo_data_dir: Path,
) -> None:
    code, out = _run_cli(
        "check", "--market-id", "m383b", "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert out["state"] == "pending"
    assert "timestamp_precheck" not in out


def test_promote_still_fails_closed_on_date_only(repo_data_dir: Path) -> None:
    # precheck is reporting-only; promote-side validation is untouched
    market_id = "4319490"
    payload = _valid_hindsight_payload(market_id)
    payload["post_match_evidence"][0]["post_match_published_at"] = (
        "2026-09-20"
    )
    _stage(repo_data_dir, market_id, payload)

    code, out = _run_cli(
        "promote", "--market-id", market_id, "--data-dir", str(repo_data_dir)
    )
    assert code == 4
    assert "timezone-aware" in out["error"]


# ---------------------------------------------------------------------------
# spawn envelope prompt contract
# ---------------------------------------------------------------------------

PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "specialist-delegation.md"


def test_spawn_prompt_states_tz_contract_for_post_match_published_at() -> None:
    text = PROMPT.read_text(encoding="utf-8")
    # §7 output_contract must pin the tz-aware ISO-8601 contract with
    # positive/negative examples covering post_match_published_at
    section = text.split("## 7.")[1].split("## 8.")[0]
    assert "post_match_published_at" in section
    assert "tz-aware ISO-8601" in section
    assert "2026-09-20T17:30:00Z" in section
    # negative examples: date-only and naive both named
    assert '"2026-09-20"' in section
    assert '"2026-09-20T17:30:00"' in section


def test_spawn_prompt_keeps_backsearch_tz_contract_with_examples() -> None:
    text = PROMPT.read_text(encoding="utf-8")
    section = text.split("## 7.")[1].split("## 8.")[0]
    assert "pre_match_published_at" in section
    assert "decision_cutoff_at" in section
    assert "正例" in section and "反例" in section
