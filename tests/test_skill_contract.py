from conftest import PROJECT_ROOT

SKILL_ROOT = PROJECT_ROOT / ".agents" / "skills" / "run-polymarket-daily"


def _read(relative_path: str) -> str:
    return (SKILL_ROOT / relative_path).read_text(encoding="utf-8")


def test_skill_has_exact_frontmatter_and_routes_all_references() -> None:
    skill = _read("SKILL.md")

    assert skill.startswith(
        "---\n"
        "name: run-polymarket-daily\n"
        "description: Run, resume, diagnose, report, or explicitly approve this "
        "repository's Polymarket 90-minute football workflow. Use when the user "
        "asks to scan matches, research a match, compare conservative/balanced/"
        "aggressive strategies, check holdings or performance, continue an "
        "interrupted daily run, open the dashboard, handle a diagnostic, or "
        "approve the exact displayed strategy.\n"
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


def test_automation_reference_pins_cadence_and_exact_t2_behavior() -> None:
    text = _read("references/automation.md")

    assert "00:00, 06:00, 12:00, 18:00" in text
    assert "Asia/Shanghai" in text
    assert "kickoff minus two hours" in text
    assert (
        "RRULE:FREQ=DAILY;BYHOUR=0,6,12,18;BYMINUTE=0;BYSECOND=0" in text
    )
    assert (
        "Invoke $run-polymarket-daily for workflow {workflow_id} and market "
        "{market_id} in background-read-only mode. Remote reads and local "
        "project writes are permitted. Never perform any remote write: do not "
        "submit, cancel, replace, close, or reprice an order."
    ) in text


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
        "contrary_case",
        "summary",
    ):
        assert field in text
    assert "do not invent" in text.lower()
    assert "source_url" in text
    assert "T-24" in text
    assert "T-2" in text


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
        "references/research-schema.md",
        "references/safety-rules.md",
        "references/workflow.md",
    }
