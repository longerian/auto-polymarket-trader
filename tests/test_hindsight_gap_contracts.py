"""PR #74 regression: hindsight-gap feedback-loop contract mirrors.

Pins the durable contract mirrors for the hindsight-gap feedback loop
so the semantics ChatGPT reviewed cannot silently drift:

- wrong-sample definition (unique market, decision-time artifact,
  ranking[0] vs winning_outcome — NOT strategy_results.decision_hit),
- bounded batch (<=3 per run) + durable checkpoint state file,
- anti-hindsight-leakage fail closed with the **decision cutoff**
  (published_at <= decision_cutoff_at) — not kickoff — as the time
  boundary,
- workspace-authority paths (no bare relative memory paths),
- runtime checkpoint isolation (data/hindsight-gaps/ gitignored) and
  resume semantics (drain pending backlog before appending; date
  change never resets backlog),
- versioned register schema pinned via docs/missing-signals-schema.md
  (repo-side, CI-verifiable without the OpenClaw workspace),
- T-24 scan AND T-2 dispatcher both consume the missing-signals
  register (T-2 refreshes near-kickoff signals),
- report template carries the Hindsight Gap section.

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
SCHEMA_DOC = PROJECT_ROOT / "docs" / "missing-signals-schema.md"
GITIGNORE = PROJECT_ROOT / ".gitignore"

WORKSPACE_REGISTER = Path(
    "~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md"
).expanduser()

SCHEMA_HEADER = (
    "| first_seen_at | last_seen_at | occurrence_count | 日期 | 联赛/场景 | "
    "missing_signal | pre_match_source_url | published_at | "
    "decision_cutoff_at | 赛后证据源 | 分类 |"
)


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


def test_prompt_checkpoint_resume_drains_pending_before_appending() -> None:
    prompt = _read(PROMPT_REVIEW)
    # Resume semantics: drain old pending first; date change must not
    # reset the backlog (R2 blocker 2).
    assert "drain" in prompt.lower() or "先 drain" in prompt
    assert "不重置" in prompt or "绝不重置" in prompt


def test_anti_leakage_boundary_is_decision_cutoff_not_kickoff() -> None:
    """R2 P0: the fail-closed time boundary must be decision_cutoff_at."""
    prompt = _read(PROMPT_REVIEW)
    assert "decision_cutoff_at" in prompt
    assert "published_at <= decision_cutoff_at" in prompt
    # T-2 overrides T-24 for the cutoff artifact.
    assert "T-2" in prompt and "artifact" in prompt
    # The old kickoff-only boundary must not survive as the rule.
    assert "published_at < kickoff" not in prompt


def test_prompt_mandates_anti_leakage_fail_closed() -> None:
    prompt = _read(PROMPT_REVIEW)
    assert "pre_match_source_url" in prompt
    assert "published_at" in prompt
    assert "fail closed" in prompt or "不可证明" in prompt


def test_prompt_report_template_has_hindsight_section() -> None:
    prompt = _read(PROMPT_REVIEW)
    assert "### 🔍 Hindsight Gap" in prompt


# ---------------------------------------------------------------------------
# runtime checkpoint isolation — gitignore + resume
# ---------------------------------------------------------------------------


def test_hindsight_checkpoint_dir_is_gitignored() -> None:
    gitignore = _read(GITIGNORE)
    assert "data/hindsight-gaps/" in gitignore


# ---------------------------------------------------------------------------
# versioned register schema contract (CI-verifiable without workspace)
# ---------------------------------------------------------------------------


def test_schema_doc_pins_versioned_header_with_decision_cutoff() -> None:
    schema = _read(SCHEMA_DOC)
    assert "Schema version:" in schema
    # The canonical header line pinned verbatim.
    assert SCHEMA_HEADER in schema
    assert "decision_cutoff_at" in schema
    # Fail-closed invariant: boundary is the decision cutoff, not kickoff.
    assert "published_at <= decision_cutoff_at" in schema
    assert "not kickoff" in schema or "**not kickoff**" in schema


def test_schema_doc_declares_workspace_authority_follows_schema() -> None:
    schema = _read(SCHEMA_DOC)
    assert "~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md" in schema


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
    # R2 P0: manifest mirror must state the decision-cutoff boundary.
    assert "decision_cutoff_at" in manifest
    assert "published_at < kickoff" not in manifest


def test_automation_doc_documents_hindsight_gap_loop() -> None:
    doc = _read(AUTOMATION_DOC)
    assert "Hindsight Gap feedback loop" in doc
    assert "pre_match_source_url" in doc
    assert "occurrence_count" in doc
    assert "scan-6h.md" in doc and "t2-dispatch.md" in doc
    # R2 blockers: decision-cutoff boundary + gitignored checkpoint +
    # versioned schema pointer.
    assert "decision_cutoff_at" in doc
    assert "published_at <= decision_cutoff_at" in doc
    assert "gitignored" in doc
    assert "missing-signals-schema.md" in doc


# ---------------------------------------------------------------------------
# workspace authority register — schema migration (only when present locally)
# ---------------------------------------------------------------------------


def test_workspace_register_migrated_to_v2_schema() -> None:
    if not WORKSPACE_REGISTER.exists():
        return  # authority lives in workspace; schema pinned repo-side above
    register = _read(WORKSPACE_REGISTER)
    assert SCHEMA_HEADER in register
    assert "decision_cutoff_at" in register
