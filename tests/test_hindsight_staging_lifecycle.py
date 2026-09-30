"""Issue #341 regression: hindsight staging lifecycle escape hatches.

Pins the repo-side fixes for the third daily-review cron lesion
(2026-09-29 21:00 run):

- **bounded wait** (``await_hindsight_staging``): waiting for a
  specialist staging file must always terminate within its sub-budget —
  absence is an honest reportable state, never an unbounded hang that
  burns the whole 1200s cron run;
- **sandbox-vs-repo divergence diagnosis**
  (``hindsight_staging_divergence_report``): stranded sandbox staging
  (specialist succeeded, artifact unreachable) and repo staging left
  unpromoted are detected deterministically;
- **deterministic lifecycle CLI** (``scripts/hindsight_staging_lifecycle.py``):
  resolve (absolute envelope path, refuses sandbox homes), check
  (bounded state probe), promote (missing/invalid staging exits nonzero,
  market stays pending), diagnose (divergence report) — the LLM
  orchestration layer only runs these and reads the JSON;
- **prompt contract mirrors**: daily-review.md 3a carries the bail-out
  contract and the script entries; specialist-delegation.md §7 pins the
  absolute staging path rule.

Hermetic: tmp_path fixtures only, no cron/gateway/network.
"""

import json
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT_ROOT / "scripts" / "hindsight_staging_lifecycle.py"
PROMPT_REVIEW = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review.md"
PROMPT_DELEGATION = (
    PROJECT_ROOT / "openclaw" / "prompts" / "specialist-delegation.md"
)


def _valid_hindsight_payload(market_id: str) -> dict:
    return {
        "market_id": market_id,
        "attribution_class": "research_gap",
        "post_match_evidence": [
            {
                "post_match_claim": "首回合大比分领先，本场主动轮换并控节奏",
                "post_match_source_url": "https://example.com/official",
                "post_match_source_name": "Club Official",
                "post_match_source_type": "coach_presser",
                "post_match_published_at": "2026-08-22T20:00:00Z",
                "reliability_note": "一手来源",
            }
        ],
        "missing_signal_candidates": [
            {
                "post_match_claim": "首回合大比分领先，本场主动轮换并控节奏",
                "pre_match_source_url": "https://example.com/pre",
                "pre_match_published_at": "2026-08-20T10:00:00Z",
                "decision_cutoff_at": "2026-08-21T18:00:00Z",
                "evidence_diff_class": "未查",
                "original_evidence_ref": "absent",
            }
        ],
    }


def _stage(data_dir: Path, market_id: str, payload: dict | None = None) -> Path:
    from trader.delegation import hindsight_staging_path

    staging = hindsight_staging_path(data_dir, market_id)
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(
        json.dumps(payload or _valid_hindsight_payload(market_id)),
        encoding="utf-8",
    )
    return staging


def _promote_repo(data_dir: Path, market_id: str) -> None:
    from trader.delegation import hindsight_authoritative_path

    final = hindsight_authoritative_path(data_dir, market_id)
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_text("{}", encoding="utf-8")
    # staging may or may not exist for this helper; caller controls it


def _run_cli(*args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.stderr == "" or "Traceback" not in proc.stderr, proc.stderr
    payload = json.loads(proc.stdout)
    return proc.returncode, payload


# ---------------------------------------------------------------------------
# await_hindsight_staging — bounded wait primitive
# ---------------------------------------------------------------------------


def test_await_staging_present_is_immediate(tmp_path: Path) -> None:
    from trader.delegation import await_hindsight_staging

    target = tmp_path / "staged.json"
    target.write_text("{}", encoding="utf-8")
    result = await_hindsight_staging(target, timeout_seconds=5.0)
    assert result["staging_exists"] is True
    assert result["waited_seconds"] == 0.0


def test_await_staging_missing_times_out_within_budget(tmp_path: Path) -> None:
    from trader.delegation import await_hindsight_staging

    target = tmp_path / "never.json"
    started = time.monotonic()
    result = await_hindsight_staging(
        target, timeout_seconds=0.3, poll_interval_seconds=0.05
    )
    elapsed = time.monotonic() - started
    assert result["staging_exists"] is False
    # honest wait reporting + strictly bounded (never the 1200s cron death)
    assert result["waited_seconds"] >= 0.2
    assert elapsed < 5.0


def test_await_staging_zero_timeout_is_single_check(tmp_path: Path) -> None:
    from trader.delegation import await_hindsight_staging

    result = await_hindsight_staging(tmp_path / "absent.json", timeout_seconds=0.0)
    assert result["staging_exists"] is False
    assert result["waited_seconds"] == 0.0


# ---------------------------------------------------------------------------
# hindsight_staging_divergence_report — promote-miss detection
# ---------------------------------------------------------------------------


def test_divergence_report_detects_sandbox_stranded(tmp_path: Path) -> None:
    from trader.delegation import hindsight_staging_divergence_report

    repo = tmp_path / "repo"
    sandbox = tmp_path / "sandbox-home"
    # repo: m1 staged but never promoted; m2 promoted
    _stage(repo, "m1")
    _promote_repo(repo, "m2")
    # sandbox: m3 stranded (the 9/29 pattern); m2 duplicated in sandbox
    _stage(sandbox, "m3")
    _stage(sandbox, "m2")

    report = hindsight_staging_divergence_report(repo, [sandbox])
    assert report["sandbox_stranded_total"] == 1
    assert report["repo_staged_unpromoted"] == ["m1"]
    root_entry = report["sandbox_roots"][0]
    assert root_entry["sandbox_stranded"] == ["m3"]
    assert root_entry["already_promoted"] == ["m2"]


def test_divergence_report_clean_when_no_drift(tmp_path: Path) -> None:
    from trader.delegation import hindsight_staging_divergence_report

    report = hindsight_staging_divergence_report(
        tmp_path / "repo", [tmp_path / "no-such-sandbox"]
    )
    assert report["sandbox_stranded_total"] == 0
    assert report["repo_staged_unpromoted"] == []
    assert report["sandbox_roots"][0]["sandbox_staging_exists"] is False


# ---------------------------------------------------------------------------
# CLI lifecycle — resolve / check / promote / diagnose
# ---------------------------------------------------------------------------


def test_cli_resolve_pins_absolute_repo_path(tmp_path: Path) -> None:
    code, payload = _run_cli(
        "resolve",
        "--market-id",
        "4046404",
        "--data-dir",
        str(tmp_path / "data"),
    )
    assert code == 0
    staging = Path(payload["staging_path"])
    assert staging.is_absolute()
    assert staging.match("data/hindsight-gaps/.staging/4046404.json")


def test_cli_resolve_refuses_sandbox_home(tmp_path: Path) -> None:
    sandbox = tmp_path / "workspace-polymarket-specialist"
    code, payload = _run_cli(
        "resolve",
        "--market-id",
        "m9",
        "--data-dir",
        str(sandbox / "data"),
        "--sandbox-root",
        str(sandbox),
    )
    assert code == 2
    assert "sandbox" in payload["error"]


def test_cli_check_states(tmp_path: Path) -> None:
    # pending
    code, payload = _run_cli(
        "check", "--market-id", "m1", "--data-dir", str(tmp_path)
    )
    assert code == 0
    assert payload["state"] == "pending"
    assert payload["staging_exists"] is False

    # staged
    _stage(tmp_path, "m1")
    code, payload = _run_cli(
        "check", "--market-id", "m1", "--data-dir", str(tmp_path)
    )
    assert payload["state"] == "staged"

    # promoted (authoritative wins even if staging still around)
    _promote_repo(tmp_path, "m1")
    code, payload = _run_cli(
        "check", "--market-id", "m1", "--data-dir", str(tmp_path)
    )
    assert payload["state"] == "promoted"


def test_cli_check_bounded_timeout_returns_pending(tmp_path: Path) -> None:
    code, payload = _run_cli(
        "check",
        "--market-id",
        "never",
        "--data-dir",
        str(tmp_path),
        "--timeout",
        "0.2",
        "--interval",
        "0.05",
    )
    assert code == 0
    assert payload["state"] == "pending"
    assert payload["waited_seconds"] >= 0.1


def test_cli_promote_happy_path(tmp_path: Path) -> None:
    _stage(tmp_path, "4046404")
    code, payload = _run_cli(
        "promote", "--market-id", "4046404", "--data-dir", str(tmp_path)
    )
    assert code == 0
    assert payload["state"] == "promoted"
    assert Path(payload["authoritative_path"]).is_file()
    assert not Path(payload["staging_path"]).exists()


def test_cli_promote_missing_staging_exits_3_market_stays_pending(
    tmp_path: Path,
) -> None:
    code, payload = _run_cli(
        "promote", "--market-id", "stranded", "--data-dir", str(tmp_path)
    )
    assert code == 3
    assert payload["state"] == "staging_missing"
    assert "#341" in payload["note"]


def test_cli_promote_invalid_artifact_exits_4(tmp_path: Path) -> None:
    _stage(tmp_path, "bad", payload={"market_id": "bad", "junk": True})
    code, payload = _run_cli(
        "promote", "--market-id", "bad", "--data-dir", str(tmp_path)
    )
    assert code == 4
    assert payload["state"] == "validation_failed"
    # fail-closed: staging left in place, nothing promoted
    assert Path(payload["staging_path"]).is_file()


def test_cli_diagnose_reports_divergence(tmp_path: Path) -> None:
    sandbox = tmp_path / "sandbox"
    _stage(tmp_path, "repo-stuck")
    _stage(sandbox, "sandbox-stranded")
    code, payload = _run_cli(
        "diagnose",
        "--data-dir",
        str(tmp_path),
        "--sandbox-root",
        str(sandbox),
    )
    assert code == 0
    assert payload["sandbox_stranded_total"] == 1
    assert payload["repo_staged_unpromoted"] == ["repo-stuck"]


# ---------------------------------------------------------------------------
# Prompt contract mirrors (#341 hardening)
# ---------------------------------------------------------------------------


def test_review_prompt_pins_lifecycle_script_and_bailout() -> None:
    prompt = PROMPT_REVIEW.read_text(encoding="utf-8")
    # deterministic entries (LLM never composes paths/polls/promotes)
    assert "hindsight_staging_lifecycle.py resolve" in prompt
    assert "hindsight_staging_lifecycle.py check" in prompt
    assert "hindsight_staging_lifecycle.py promote" in prompt
    assert "hindsight_staging_lifecycle.py diagnose" in prompt
    # absolute-path envelope rule (sandbox escape root cause 1)
    assert "仓库绝对路径" in prompt
    # bounded wait + bail-out (root cause 2)
    assert "等待子预算" in prompt or "--timeout 120" in prompt
    assert "bail-out" in prompt
    assert "禁止任何形式的无界等待" in prompt
    assert "sandbox_escape_or_timeout" in prompt
    # ClaimError recorded as gateway-side observation only
    assert "CronSessionLifecycleClaimError" in prompt


def test_delegation_prompt_pins_absolute_staging_path() -> None:
    prompt = PROMPT_DELEGATION.read_text(encoding="utf-8")
    assert "hindsight_staging_lifecycle.py resolve" in prompt
    assert "仓库绝对路径" in prompt
    assert "路径断言" in prompt
    assert "workspace-polymarket-specialist" in prompt
