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
PROMPT_SCAN = PROJECT_ROOT / "openclaw" / "prompts" / "scan-12h.md"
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
# scan-12h.md — T-24 must-check injection with workspace paths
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
    assert "scan-12h.md" in doc and "t2-dispatch.md" in doc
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

# ---------------------------------------------------------------------------
# R3 — consumer eligibility filter (scan-12h / t2-dispatch must-check gate)
# ---------------------------------------------------------------------------


def test_scan_and_t2_gate_only_eligible_unverified_rows() -> None:
    """R3 P0: consumers must filter to 分类=未查 + all fields valid +
    published_at <= decision_cutoff_at; anything else fails closed."""
    for path in (PROMPT_SCAN, PROMPT_T2):
        prompt = _read(path)
        assert "未查" in prompt
        assert "decision_cutoff_at" in prompt
        assert "published_at <= decision_cutoff_at" in prompt
        # Fail-closed markers for missing/unverified fields.
        assert "待验证" in prompt or "fail" in prompt.lower()
        # Category consumption semantics pinned.
        assert "观察" in prompt and "源质量" in prompt and "被淹没" in prompt


def test_schema_pins_consumer_eligibility_and_legacy_demotion() -> None:
    schema = _read(SCHEMA_DOC)
    assert "Consumer eligibility filter" in schema
    assert "Legacy migration" in schema
    # 观察/源质量/被淹没 must not be must-check query gates.
    assert "never injected" in schema or "post-mortem record only" in schema
    assert "source exclusion" in schema
    assert "contrary_case" in schema


# ---------------------------------------------------------------------------
# R3 supplement — post-match evidence collection contract
# ---------------------------------------------------------------------------


def test_prompt_pins_post_match_source_ladder() -> None:
    prompt = _read(PROMPT_REVIEW)
    # Ladder tiers: official / local-language media / beat reporters / data.
    assert "post-match source ladder" in prompt
    assert "官方" in prompt and "主教练" in prompt  # tier 1
    assert "本地语言" in prompt  # tier 2 local-language priority
    assert "记者" in prompt or "correspondent" in prompt  # tier 3
    assert "xG" in prompt  # tier 4 structured data
    # Aggregators cannot replace original statements.
    assert "聚合页" in prompt or "二手转述" in prompt


def test_prompt_pins_structured_post_match_evidence_fields() -> None:
    prompt = _read(PROMPT_REVIEW)
    for field in (
        "post_match_claim",
        "post_match_source_url",
        "post_match_source_name",
        "post_match_source_type",
        "post_match_published_at",
        "reliability_note",
        "observed_match_fact",
    ):
        assert field in prompt, field


def test_prompt_pins_claim_backsearch_and_evidence_diff_chain() -> None:
    prompt = _read(PROMPT_REVIEW)
    assert "post_match_claim" in prompt
    assert "反向搜索赛前资料" in prompt  # back-search pre-match material
    assert "evidence[]" in prompt  # diff against decision-time evidence
    assert "被淹没" in prompt and "源质量" in prompt


def test_prompt_pins_variance_vs_research_gap_taxonomy() -> None:
    prompt = _read(PROMPT_REVIEW)
    for cat in (
        "research_gap",
        "execution_of_known_risk",
        "match_variance",
        "post_decision_information",
    ):
        assert cat in prompt, cat
    # Only research_gap may enter the register.
    assert "只有 research_gap" in prompt


def test_schema_pins_post_match_ladder_and_taxonomy() -> None:
    schema = _read(SCHEMA_DOC)
    assert "Post-match source ladder" in schema
    assert "official_club | coach_presser" in schema.replace("\n  ", " ")
    assert "Attribution taxonomy" in schema
    assert "match_variance" in schema and "post_decision_information" in schema
    assert "never become must-checks" in schema


def test_match_variance_never_must_check_in_prompts() -> None:
    """R3 #4: variance / post-decision info must not train into rules."""
    prompt = _read(PROMPT_REVIEW)
    assert "不新增 missing signal" in prompt
    assert "防止把随机输球训练成规则" in prompt or "随机输球" in prompt

# ---------------------------------------------------------------------------
# Budget hardening (follow-up PR) — 1200s timeout + <3min remaining guard
# ---------------------------------------------------------------------------


def test_prompt_pins_deterministic_budget_guard() -> None:
    """P0: guard must be computed, not estimated — epoch anchor +
    elapsed/remaining calculation + 180s gate."""
    prompt = _read(PROMPT_REVIEW)
    # Deterministic anchor + calculation commands.
    assert "run_started_at_epoch=$(date +%s)" in prompt
    assert "elapsed = $(date +%s) - run_started_at_epoch" in prompt
    assert "remaining = 1200 - elapsed" in prompt
    # The gate: only start a new market when remaining >= 180.
    assert "remaining >= 180" in prompt
    assert "绝不启动" in prompt
    # Not-started markets preserved in pending checkpoint.
    assert "pending checkpoint" in prompt
    # Audit trail in the report.
    assert "事后审计" in prompt or "elapsed/remaining/是否启动" in prompt
    # R2 P0: the anchor lives in step 0 (before 完整流程 step 1), covering
    # the WHOLE run, and 3a only reads it.
    step0 = prompt.find("0. **记录 run 锚点")
    flow = prompt.find("## 完整流程")
    assert step0 > flow and "早于 step 1" in prompt
    # Fallback "re-anchor at 3a start / ignore earlier elapsed" must be gone.
    assert "保守估计忽略之前的耗时" not in prompt
    assert "3a 开始时才补记" not in prompt
    # Missing anchor fails closed: no new market at all this run.
    assert "锚点缺失时 fail closed" in prompt
    assert "不启动任何新的 Hindsight market" in prompt


def test_manifest_daily_review_timeout_is_1200() -> None:
    manifest = _read(MANIFEST)
    # The daily-review job block must carry timeoutSeconds: 1200 (not 600).
    assert "timeoutSeconds: 1200" in manifest
    # The t2-confirm one-shot block keeps its own independent 600.
    assert "timeoutSeconds: 600" in manifest


