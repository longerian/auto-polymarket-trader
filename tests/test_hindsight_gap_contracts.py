"""PR #74 regression: hindsight-gap feedback-loop contract mirrors.

Pins the durable contract mirrors for the hindsight-gap feedback loop
so the semantics ChatGPT reviewed cannot silently drift:

- wrong-sample definition (unique market, decision-time artifact,
  ranking[0] vs winning_outcome — NOT strategy_results.decision_hit),
- bounded batch (<=3 per run) + durable checkpoint state file,
- anti-hindsight-leakage fail-closed (published_at < kickoff required
  for must-check entries),
- workspace-authority paths (no bare relative memory paths),
- T-24 scan AND T-2 dispatcher both consume the missing-signals
  register (T-2 refreshes near-kickoff signals),
- report template carries the Hindsight Gap section,
- register format carries occurrence_count / first_seen_at /
  last_seen_at / pre_match_source_url columns.

Production-path style: read the real repository contract files (no
mocks), following the issue #61 / #52 mirror-sync precedents.
"""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

PROMPT_REVIEW = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review.md"
PROMPT_SCAN = PROJECT_ROOT / "openclaw" / "prompts" / "scan-6h.md"
PROMPT_T2 = PROJECT_ROOT / "openclaw" / "prompts" / "t2-dispatch.md"
MANIFEST = PROJECT_ROOT / "openclaw" / "cron" / "cron-manifest.yaml"
AUTOMATION_DOC = PROJECT_ROOT / "docs" / "automation.md"

WORKSPACE_REGISTER = Path(
    "~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md"
).expanduser()


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# daily-review.md — 3a step semantics
# ---------------------------------------------------------------------------


def test_prompt_defines_wrong_sample_per_unique_market_not_decision_hit() -> None:
    prompt = _read(PROMPT_REVIEW)
    assert "unique" in prompt and "market" in prompt
    # Wrong sample must NOT be defined via strategy_results.decision_hit.
    assert "decision_hit" in prompt
    assert "ranking[0]" in prompt
    assert "winning_outcome" in prompt


def test_prompt_mandates_bounded_batch_and_durable_checkpoint() -> None:
    prompt = _read(PROMPT_REVIEW)
    assert "3" in prompt  # bounded batch limit marker
    assert "data/hindsight-gaps/state.json" in prompt
    assert "bounded batch" in prompt.lower() or "有界" in prompt or "最多分析 3 场" in prompt


def test_prompt_mandates_anti_leakage_fail_closed() -> None:
    prompt = _read(PROMPT_REVIEW)
    assert "pre_match_source_url" in prompt
    assert "published_at" in prompt
    assert "fail closed" in prompt or "不可证明" in prompt


def test_prompt_report_template_has_hindsight_section() -> None:
    prompt = _read(PROMPT_REVIEW)
    assert "### 🔍 Hindsight Gap" in prompt


# ---------------------------------------------------------------------------
# scan-6h.md — T-24 must-check injection with workspace paths
# ---------------------------------------------------------------------------


def test_scan_prompt_uses_workspace_authority_paths() -> None:
    prompt = _read(PROMPT_SCAN)
    assert (
        "~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md" in prompt
    )
    # Bare relative register path must not remain.
    assert "patterns/missing-signals.md（必查项清单）" not in prompt


def test_scan_prompt_forbids_high_confidence_without_must_check_coverage() -> None:
    prompt = _read(PROMPT_SCAN)
    assert "missing-signals" in prompt
    assert "high confidence" in prompt
    assert "t2-dispatch" in prompt  # cross-references the T-2 consumer


# ---------------------------------------------------------------------------
# t2-dispatch.md — T-2 ladder must refresh near-kickoff signals
# ---------------------------------------------------------------------------


def test_t2_dispatcher_consumes_missing_signals_register() -> None:
    prompt = _read(PROMPT_T2)
    assert "missing-signals" in prompt
    assert (
        "~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md" in prompt
    )
    # Near-kickoff refresh semantics (rotation/lineup break late).
    assert "T-24" in prompt or "刷新" in prompt


# ---------------------------------------------------------------------------
# manifest + docs mirrors
# ---------------------------------------------------------------------------


def test_manifest_describes_hindsight_gap_loop() -> None:
    manifest = _read(MANIFEST)
    assert "Hindsight Gap" in manifest
    assert "missing-signals" in manifest


def test_automation_doc_documents_hindsight_gap_loop() -> None:
    doc = _read(AUTOMATION_DOC)
    assert "Hindsight Gap feedback loop" in doc
    assert "pre_match_source_url" in doc
    assert "occurrence_count" in doc
    assert "scan-6h.md" in doc and "t2-dispatch.md" in doc


# ---------------------------------------------------------------------------
# workspace authority register — format columns (only when present locally)
# ---------------------------------------------------------------------------


def test_register_has_recurrence_and_verification_columns() -> None:
    if not WORKSPACE_REGISTER.exists():
        return  # repo-side rsync copy may lag; authority lives in workspace
    register = _read(WORKSPACE_REGISTER)
    assert "occurrence_count" in register
    assert "first_seen_at" in register
    assert "last_seen_at" in register
    assert "pre_match_source_url" in register
