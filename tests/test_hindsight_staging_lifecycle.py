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
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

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


@pytest.fixture()
def repo_data_dir() -> Path:
    """Repo-anchored hermetic data dir.

    The lifecycle CLI fail-closed guard (review #341 P1-2) requires
    ``--data-dir`` to resolve inside the repo root, so hermetic CLI
    tests must stage under ``PROJECT_ROOT/.test-tmp`` (gitignored)
    instead of pytest's /tmp-based ``tmp_path``.
    """
    base = PROJECT_ROOT / ".test-tmp" / "hindsight-lifecycle"
    data_dir = base / uuid.uuid4().hex
    data_dir.mkdir(parents=True, exist_ok=True)
    yield data_dir
    shutil.rmtree(data_dir, ignore_errors=True)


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
    # P3-3: upper bound pinned to 3x the budget — a timeout must never
    # silently become an unbounded hang.
    assert elapsed < 3 * 0.3


def test_await_staging_hit_after_wait_reports_real_elapsed(
    tmp_path: Path,
) -> None:
    from trader.delegation import await_hindsight_staging

    target = tmp_path / "late.json"
    threading.Timer(0.15, lambda: target.write_text("{}", encoding="utf-8")).start()
    result = await_hindsight_staging(
        target, timeout_seconds=5.0, poll_interval_seconds=0.05
    )
    assert result["staging_exists"] is True
    # P3-1: the hit branch used to hard-code waited_seconds=0.0 even when
    # the caller waited for the file; it must report real elapsed time.
    assert result["waited_seconds"] >= 0.1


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


def test_cli_resolve_pins_absolute_repo_path(repo_data_dir: Path) -> None:
    code, payload = _run_cli(
        "resolve",
        "--market-id",
        "4046404",
        "--data-dir",
        str(repo_data_dir),
    )
    assert code == 0
    staging = Path(payload["staging_path"])
    assert staging.is_absolute()
    assert staging.match("hindsight-gaps/.staging/4046404.json")


def test_cli_resolve_refuses_sandbox_home(repo_data_dir: Path) -> None:
    sandbox = repo_data_dir / "workspace-polymarket-specialist"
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


def test_cli_resolve_traversal_market_id_exits_2(repo_data_dir: Path) -> None:
    # P1-2: a market_id carrying ../ must never compose an escaping path
    code, payload = _run_cli(
        "resolve",
        "--market-id",
        "../../evil",
        "--data-dir",
        str(repo_data_dir),
    )
    assert code == 2
    assert "market-id" in payload["error"]


def test_cli_refuses_data_dir_outside_repo(repo_data_dir: Path) -> None:
    # P1-2: --data-dir outside the repo root is the staging-escape
    # channel itself (fail closed, promise in resolve docstring)
    for command in ("resolve", "check", "promote"):
        code, payload = _run_cli(
            command,
            "--market-id",
            "m1",
            "--data-dir",
            "/tmp",
        )
        assert code == 2, (command, payload)
        assert "repo root" in payload["error"]


def test_cli_check_relative_data_dir_anchors_at_repo(
    repo_data_dir: Path,
) -> None:
    # P2-3: a relative --data-dir must anchor at the repo root, never
    # the caller's CWD (CWD resolution IS the sandbox-drift failure mode)
    rel = str(repo_data_dir.relative_to(PROJECT_ROOT))
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "check",
            "--market-id",
            "m1",
            "--data-dir",
            rel,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        cwd="/tmp",
    )
    payload = json.loads(proc.stdout)
    assert proc.returncode == 0
    assert payload["staging_path"].startswith(str(repo_data_dir))


def test_cli_check_states(repo_data_dir: Path) -> None:
    # pending
    code, payload = _run_cli(
        "check", "--market-id", "m1", "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert payload["state"] == "pending"
    assert payload["staging_exists"] is False

    # staged
    _stage(repo_data_dir, "m1")
    code, payload = _run_cli(
        "check", "--market-id", "m1", "--data-dir", str(repo_data_dir)
    )
    assert payload["state"] == "staged"

    # promoted (authoritative wins even if staging still around)
    _promote_repo(repo_data_dir, "m1")
    code, payload = _run_cli(
        "check", "--market-id", "m1", "--data-dir", str(repo_data_dir)
    )
    assert payload["state"] == "promoted"


def test_cli_check_traversal_market_id_exits_2(repo_data_dir: Path) -> None:
    code, payload = _run_cli(
        "check", "--market-id", "../../evil", "--data-dir", str(repo_data_dir)
    )
    assert code == 2
    assert "market-id" in payload["error"]


def test_cli_check_bounded_timeout_returns_pending(repo_data_dir: Path) -> None:
    code, payload = _run_cli(
        "check",
        "--market-id",
        "never",
        "--data-dir",
        str(repo_data_dir),
        "--timeout",
        "0.2",
        "--interval",
        "0.05",
    )
    assert code == 0
    assert payload["state"] == "pending"
    assert payload["waited_seconds"] >= 0.1
    # P3-3: hard upper bound at 3x the requested budget — bounded means
    # bounded, not "bounded plus slack"
    assert payload["waited_seconds"] <= 3 * 0.2


def test_cli_promote_happy_path(repo_data_dir: Path) -> None:
    _stage(repo_data_dir, "4046404")
    code, payload = _run_cli(
        "promote", "--market-id", "4046404", "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert payload["state"] == "promoted"
    assert Path(payload["authoritative_path"]).is_file()
    assert not Path(payload["staging_path"]).exists()


def test_cli_promote_missing_staging_exits_3_market_stays_pending(
    repo_data_dir: Path,
) -> None:
    code, payload = _run_cli(
        "promote", "--market-id", "stranded", "--data-dir", str(repo_data_dir)
    )
    assert code == 3
    assert payload["state"] == "staging_missing"
    assert "#341" in payload["note"]


def test_cli_promote_invalid_artifact_exits_4(repo_data_dir: Path) -> None:
    _stage(repo_data_dir, "bad", payload={"market_id": "bad", "junk": True})
    code, payload = _run_cli(
        "promote", "--market-id", "bad", "--data-dir", str(repo_data_dir)
    )
    assert code == 4
    assert payload["state"] == "validation_failed"
    # fail-closed: staging left in place, nothing promoted
    assert Path(payload["staging_path"]).is_file()


def test_cli_promote_repeat_is_idempotent_already_promoted(
    repo_data_dir: Path,
) -> None:
    # P2-2: re-running promote after a successful promote must report
    # already_promoted (exit 0), not a false staging_missing / sandbox
    # escape diagnosis
    _stage(repo_data_dir, "m1")
    code, payload = _run_cli(
        "promote", "--market-id", "m1", "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert payload["state"] == "promoted"
    # second run: staging is gone, authoritative is present
    code, payload = _run_cli(
        "promote", "--market-id", "m1", "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert payload["state"] == "already_promoted"
    assert Path(payload["authoritative_path"]).is_file()
    # also with the staging file still in place (retry overlap)
    _stage(repo_data_dir, "m1")
    code, payload = _run_cli(
        "promote", "--market-id", "m1", "--data-dir", str(repo_data_dir)
    )
    assert code == 0
    assert payload["state"] == "already_promoted"


def test_cli_promote_traversal_market_id_exits_2(repo_data_dir: Path) -> None:
    code, payload = _run_cli(
        "promote",
        "--market-id",
        "../../evil",
        "--data-dir",
        str(repo_data_dir),
    )
    assert code == 2
    assert "market-id" in payload["error"]


def test_cli_promote_symlink_toctou_guard_exits_2(
    repo_data_dir: Path, tmp_path: Path
) -> None:
    # P2-1: a symlinked staging directory component redirects the real
    # landing spot outside --data-dir; the lexical pre-check passes but
    # the resolved re-check before os.replace must fail closed
    from trader.delegation import hindsight_gaps_root

    evil = tmp_path / "evil-staging-landing"
    evil.mkdir()
    (evil / "m1.json").write_text(
        json.dumps(_valid_hindsight_payload("m1")), encoding="utf-8"
    )
    gaps = hindsight_gaps_root(repo_data_dir)
    gaps.mkdir(parents=True, exist_ok=True)
    (gaps / ".staging").symlink_to(evil)
    code, payload = _run_cli(
        "promote", "--market-id", "m1", "--data-dir", str(repo_data_dir)
    )
    assert code == 2
    assert payload["state"] == "path_guard_violated"
    assert "TOCTOU" in payload["note"]
    # nothing was written through the symlink
    assert list(evil.glob("*.json")) == [evil / "m1.json"]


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


def test_cli_bare_diagnose_includes_default_sandbox_root(
    repo_data_dir: Path,
) -> None:
    # P1-1: bare ``diagnose`` (no --sandbox-root) must inspect the
    # default specialist sandbox home — an empty default produced an
    # empty report that hid the 9/29 stranded artifacts
    code, payload = _run_cli("diagnose", "--data-dir", str(repo_data_dir))
    assert code == 0
    roots = [entry["sandbox_root"] for entry in payload["sandbox_roots"]]
    default_root = str(
        Path.home() / ".openclaw" / "workspace-polymarket-specialist"
    )
    assert roots == [default_root]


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
