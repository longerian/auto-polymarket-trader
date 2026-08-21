from conftest import PROJECT_ROOT

SKILL_ROOT = PROJECT_ROOT / ".agents" / "skills" / "run-polymarket-daily"

DESCRIPTION = (
    "Use when operating or maintaining this repository's Polymarket 90-minute football "
    "Agent workflow: scanning or researching matches, comparing strategies, checking "
    "holdings or performance, resuming a daily run, handling diagnostics, running "
    "preflight or synchronization, operating the bounded automatic T-2 pilot, "
    "opening the local read-only dashboard, explicitly approving the exact "
    "displayed strategy, or changing this project's OpenClaw prompts, skills, "
    "cron/orchestration, or eval behavior."
)

CANONICAL_BASE_PROMPT = (
    "Use $run-polymarket-daily to resume or create today's workflow in automation "
    "read-only mode. Scan the next 48 hours, complete due T-24/T-2 research and "
    "read-only preflight, update local SQLite/reports/diagnostics, and report "
    "only actionable changes. Never submit, cancel, replace, close, or reprice a "
    "real order. Every future T-2 directive is already persisted as durable "
    "scheduled work in project SQLite; the fixed recurring T-2 dispatcher job "
    "claims and runs due work via `python trader.py t2-dispatch --now --json`. Do "
    "not create, modify, or delete any platform cron or one-shot task for T-2 "
    "directives. For T-24 research, consume the machine-readable scan_batch block "
    "of the daily-run JSON output: complete exactly the candidates listed in "
    "scan_batch.batch_keys (the bounded unfinished occurrence batch, at most 8, "
    "deterministic priority order), writing each research/<candidate>.json file "
    "before moving on — every written file is a durable checkpoint, so never redo "
    "a candidate listed in scan_batch.completed_keys. Immediately before "
    "researching one candidate and right after its research JSON lands, record "
    "a durable local progress marker: `python trader.py scan-note --workflow "
    "<workflow-id> --candidate <key> --stage started|completed` (append-only "
    "audit row, never a scheduler; scan-progress uses it to report the "
    "candidate/stage in flight at a hard kill). After the batch, rerun the "
    "same daily-run command so finalize covers the finished candidates, then "
    "report the returned scan_batch progress (completed / remaining / blocker) "
    "and stop researching for this occurrence — the next scheduled occurrence "
    "resumes from the durable remaining set. If approval is required, display the "
    "exact snapshot and tell the user to reply in that match-specific task."
)

EXACT_T2_PROMPT = (
    "Invoke $run-polymarket-daily for workflow {workflow_id} and market "
    "{market_id} in background-read-only mode. Remote reads and local project "
    "writes are permitted. Never perform any remote write: do not submit, cancel, "
    "replace, close, or reprice an order."
)


def _read(relative_path: str) -> str:
    return (SKILL_ROOT / relative_path).read_text(encoding="utf-8")


def test_skill_has_exact_frontmatter_and_routes_all_references() -> None:
    skill = _read("SKILL.md")

    assert skill.splitlines()[2].startswith("description: Use when")
    assert skill.startswith(
        "---\n"
        "name: run-polymarket-daily\n"
        f"description: {DESCRIPTION}\n"
        "---\n"
    )
    assert "daily-run" in skill
    assert "--json" in skill
    assert "Python/SQLite" in skill
    assert "evidence-backed" in skill
    for reference in (
        "workflow.md",
        "research-schema.md",
        "safety-rules.md",
        "automation.md",
    ):
        assert f"references/{reference}" in skill

    assert len(skill.splitlines()) < 65
    for detailed_section in (
        "## Research matches",
        "## Approve exactly one snapshot",
        "## Run automation read-only",
    ):
        assert detailed_section not in skill


def test_skill_contains_remote_write_and_approval_guards() -> None:
    skill = _read("SKILL.md")
    safety = _read("references/safety-rules.md")

    assert "批准当前策略" in safety
    assert "approve the current strategy" in safety
    assert "never submit" in safety.lower()
    assert "automation" in skill.lower()
    for action in ("cancel", "replace", "close", "reprice"):
        assert action in safety.lower()
    assert "private key" in safety.lower()
    assert '--phrase "approve the current strategy"' in safety


def test_automation_reference_pins_cadence_and_exact_t2_behavior() -> None:
    text = _read("references/automation.md")

    # Issue #75: the pinned cadence is the 12-hour Beijing 08:00/20:00
    # grid; the retired 6-hour 00/06/12/18 grid must stay out of the
    # active reference.
    assert "08:00" in text
    assert "20:00" in text
    assert "00:00, 06:00, 12:00, 18:00" not in text
    assert "Asia/Shanghai" in text
    assert "kickoff minus two hours" in text
    assert (
        "RRULE:FREQ=DAILY;BYHOUR=8,20;BYMINUTE=0;BYSECOND=0" in text
    )
    assert CANONICAL_BASE_PROMPT in text
    assert EXACT_T2_PROMPT in text
    assert "next 24 hours" in text
    assert "workflow id plus market id" in text
    assert "same task" in text
    # Issue #55: durable SQLite scheduling authority, never platform tasks.
    assert "t2-dispatch --now --json" in text
    assert "t2-dispatch --inspect --json" in text
    assert (
        "not create, modify, or delete any platform cron or one-shot task" in text
    )
    assert "Do not stop merely because preparation created a\ntemplate" in text
    assert (
        "python trader.py daily-run --workflow <workflow-id> --market <market-id> "
        "--source automation --read-only --hours 48 --json"
    ) in text
    assert "Never\nuse an unnamed workflow or omit the market scope" in text
    assert "daily-auto-execute --workflow <workflow-id> --market <market-id>" in text
    assert "of 1% of equity or 8 USDC" in text
    assert "lower of 3% or 24 USDC" in text
    assert "auto_execution_halted" in text


def test_automation_reference_retires_one_shot_materialization() -> None:
    """Issue #55: nothing may instruct Agents to create platform one-shots."""

    text = _read("references/automation.md")

    assert "Materialize" not in text
    assert "Scheduled task" not in text
    assert "Pass this\nfield verbatim" not in text
    for retired in ("FREQ=YEARLY", "FREQ=DAILY;COUNT=1"):
        assert retired not in text


def test_research_contract_requires_local_language_source_ladder() -> None:
    text = (
        SKILL_ROOT / "references" / "research-schema.md"
    ).read_text(encoding="utf-8")

    assert "primary local language" in text
    assert "official competition" in text
    assert "single prediction" in text
    assert "leave the candidate artifact missing" in text
    assert "confirmed lineup" in text


def test_research_reference_preserves_strict_non_probability_contract() -> None:
    text = _read("references/research-schema.md")

    for field in (
        "market_id",
        "researched_at",
        "ranking",
        "confidence",
        "market_consistency",
        "evidence",
        "veto_reasons",
        "limitations",
        "contrary_case",
        "summary",
    ):
        assert field in text
    assert "do not invent" in text.lower()
    assert "source_url" in text
    assert "T-24" in text
    assert "T-2" in text
    assert "```json" not in text
    assert ".example" not in text
    assert "2026-" not in text
    assert '"confidence": "high"' not in text
    assert '"market_consistency": "aligned"' not in text
    assert '"veto_reasons": []' not in text
    assert "<market id copied from the candidate manifest>" in text
    assert "<current UTC timestamp generated at research time>" in text


def test_windows_guidance_reads_artifacts_as_utf8() -> None:
    workflow = _read("references/workflow.md")

    assert "Get-Content -Raw -Encoding UTF8" in workflow
    assert "$env:PYTHONUTF8='1'" in workflow


def test_skill_opens_dashboard_without_asking_user_to_type_a_command() -> None:
    skill = _read("SKILL.md")
    workflow = _read("references/workflow.md")
    combined = skill + workflow

    assert "打开运营面板" in skill
    assert "http://127.0.0.1:8765/api/meta" in workflow
    assert "http://127.0.0.1:8765/" in workflow
    assert "-WindowStyle Hidden" in workflow
    assert "in-app browser" in workflow
    assert "generated_at" in workflow
    assert "Never ask the user to type the dashboard command" in workflow
    assert "submit, cancel, replace, close, or reprice" in combined


def test_dashboard_startup_policy_is_exactly_bounded() -> None:
    workflow = _read("references/workflow.md")

    assert "2-second timeout" in workflow
    assert "every 500 milliseconds" in workflow
    assert "at most 20 attempts" in workflow
    assert "10 seconds overall" in workflow
    assert "child process exits" in workflow
    assert "do not retry indefinitely" in workflow


def test_openai_metadata_is_minimal_and_quotes_skill_invocation() -> None:
    text = _read("agents/openai.yaml")

    assert 'display_name: "Polymarket Daily Operator"' in text
    assert (
        'short_description: "Run the audited football research and trading '
        'workflow"' in text
    )
    assert (
        'default_prompt: "Use $run-polymarket-daily to run or resume today\'s '
        'read-only football workflow."' in text
    )
    for forbidden in ("icon", "brand_color", "dependencies"):
        assert forbidden not in text


def test_skill_folder_contains_only_declared_files() -> None:
    relative_files = {
        path.relative_to(SKILL_ROOT).as_posix()
        for path in SKILL_ROOT.rglob("*")
        if path.is_file()
    }
    assert relative_files == {
        "SKILL.md",
        "agents/openai.yaml",
        "references/automation.md",
        "references/evals.md",
        "references/research-schema.md",
        "references/safety-rules.md",
        "references/workflow.md",
    }
