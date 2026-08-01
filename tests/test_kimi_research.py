import json
import os
import sys
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from trader.daily import DailyCandidate, DailyManifest, DailyQuote
from trader.models import Outcome

posix_only = pytest.mark.skipif(
    os.name == "nt", reason="stub agent wrapper uses a POSIX shell"
)

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "scripts")
)

import kimi_research  # noqa: E402

BEIJING = timezone(timedelta(hours=8))
KICKOFF = datetime(2026, 7, 25, 19, 0, tzinfo=UTC)

VALID_ASSESSMENT = {
    "market_id": "market-1",
    "researched_at": "2026-07-22T08:00:00Z",
    "ranking": ["home", "draw", "away"],
    "confidence": "high",
    "market_consistency": "aligned",
    "evidence": [
        {
            "claim": "Home side unbeaten in five.",
            "source_url": "https://example.com/preview",
            "source_name": "Example Preview",
            "published_at": "2026-07-22T06:00:00Z",
            "supports": "home",
            "reliability_note": "Independent match preview.",
        }
    ],
    "veto_reasons": [],
    "contrary_case": "Away counterattack is dangerous.",
    "summary": "Home favourite, aligned with market.",
}

STUB_AGENT = """\
import json
import os
import sys

path = os.environ.get("STUB_WRITE_PATH", "")
if not path:
    sys.exit(3)
with open(path, "w", encoding="utf-8") as handle:
    json.dump(json.loads(os.environ["STUB_PAYLOAD"]), handle)
print("stub agent done")
"""

STUB_WRAPPER = """\
#!/bin/sh
exec "{python}" "{stub}" "$@"
"""


def _candidate(candidate_key="m001", market_id="market-1", competition="epl"):
    return DailyCandidate(
        candidate_key=candidate_key,
        market_id=market_id,
        event_id="event-1",
        question="Will Home win vs Away?",
        competition=competition,
        home_team="Home",
        away_team="Away",
        kickoff_utc=KICKOFF,
        kickoff_beijing=KICKOFF.astimezone(BEIJING),
        rules="90 minutes only.",
        rules_verified=True,
        quotes=tuple(
            DailyQuote(
                outcome=outcome,
                yes_token_id=f"yes-{outcome.value}",
                no_token_id=f"no-{outcome.value}",
                best_bid=Decimal("0.40"),
                best_ask=Decimal("0.42"),
                no_bid=Decimal("0.56"),
                no_ask=Decimal("0.58"),
                yes_spread=Decimal("0.02"),
                no_spread=Decimal("0.02"),
                min_order_size=Decimal("5"),
                tick_size=Decimal("0.01"),
            )
            for outcome in Outcome
        ),
    )


def _write_run(tmp_path: Path, candidates) -> Path:
    run_dir = tmp_path / "20260722T080000Z"
    run_dir.mkdir(parents=True)
    manifest = DailyManifest(
        run_id="20260722T080000Z",
        created_at=datetime(2026, 7, 22, 8, 0, tzinfo=UTC),
        horizon_hours=48,
        candidates=tuple(candidates),
    )
    (run_dir / "candidates.json").write_text(
        manifest.model_dump_json(), encoding="utf-8"
    )
    return run_dir


def _stub_agent(tmp_path: Path) -> Path:
    stub = tmp_path / "stub_agent.py"
    stub.write_text(STUB_AGENT, encoding="utf-8")
    wrapper = tmp_path / "kimi-stub"
    wrapper.write_text(
        STUB_WRAPPER.format(python=sys.executable, stub=stub),
        encoding="utf-8",
    )
    wrapper.chmod(0o755)
    return wrapper


def _template(tmp_path: Path) -> Path:
    template = tmp_path / "prompt.md"
    template.write_text(
        "run={RUN_ID} dir={RESEARCH_DIR}\n{CANDIDATES}", encoding="utf-8"
    )
    return template


def test_render_prompt_substitutes_placeholders():
    prompt = kimi_research.render_prompt(
        "run={RUN_ID} dir={RESEARCH_DIR} reports={REPORT_DIR}\n{CANDIDATES}",
        run_id="R1",
        research_dir="research",
        report_dir="reports",
        candidates=[("m001", "Home vs Away")],
    )
    assert "run=R1" in prompt
    assert "dir=research" in prompt
    assert "reports=reports" in prompt
    assert "- m001: Home vs Away" in prompt


def test_check_research_reports_missing_invalid_valid(tmp_path: Path):
    run_dir = _write_run(
        tmp_path,
        [
            _candidate("m001", "market-1"),
            _candidate("m002", "market-2"),
            _candidate("m003", "market-3"),
        ],
    )
    research_dir = run_dir / "research"
    research_dir.mkdir()
    valid = dict(VALID_ASSESSMENT, market_id="market-2")
    (research_dir / "m002.json").write_text(json.dumps(valid), encoding="utf-8")
    (research_dir / "m003.json").write_text("not json", encoding="utf-8")

    manifest = DailyManifest.model_validate_json(
        (run_dir / "candidates.json").read_text(encoding="utf-8")
    )
    checks = {
        check.candidate_key: check.status
        for check in kimi_research.check_research(run_dir, "research", manifest)
    }
    assert checks == {"m001": "missing", "m002": "valid", "m003": "invalid"}


def test_main_dry_run_prints_prompt(tmp_path: Path, capsys):
    run_dir = _write_run(tmp_path, [_candidate()])
    template = _template(tmp_path)
    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--prompt-template",
            str(template),
            "--dry-run",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "run=20260722T080000Z" in out
    assert "- m001: Home vs Away" in out


@posix_only
def test_main_success_when_agent_writes_valid_research(
    tmp_path: Path, monkeypatch, capsys
):
    run_dir = _write_run(tmp_path, [_candidate()])
    agent = _stub_agent(tmp_path)
    template = _template(tmp_path)
    target = run_dir / "research" / "m001.json"
    monkeypatch.setenv("STUB_WRITE_PATH", str(target))
    monkeypatch.setenv("STUB_PAYLOAD", json.dumps(VALID_ASSESSMENT))

    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--prompt-template",
            str(template),
            "--agent",
            str(agent),
        ]
    )
    assert code == 0
    assert target.exists()
    assert "valid" in capsys.readouterr().out


@posix_only
def test_main_fails_closed_when_agent_writes_nothing(tmp_path: Path, monkeypatch):
    run_dir = _write_run(tmp_path, [_candidate()])
    agent = _stub_agent(tmp_path)
    template = _template(tmp_path)
    monkeypatch.delenv("STUB_WRITE_PATH", raising=False)

    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--prompt-template",
            str(template),
            "--agent",
            str(agent),
        ]
    )
    assert code == 1
    assert not (run_dir / "research" / "m001.json").exists()


def test_main_missing_agent_returns_usage_error(tmp_path: Path):
    run_dir = _write_run(tmp_path, [_candidate()])
    template = _template(tmp_path)
    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--prompt-template",
            str(template),
            "--agent",
            "definitely-not-a-real-agent-binary",
        ]
    )
    assert code == 2


def test_main_no_pending_work_exits_zero(tmp_path: Path, capsys):
    run_dir = _write_run(tmp_path, [_candidate()])
    research_dir = run_dir / "research"
    research_dir.mkdir()
    (research_dir / "m001.json").write_text(
        json.dumps(VALID_ASSESSMENT), encoding="utf-8"
    )
    code = kimi_research.main(
        ["--run", run_dir.name, "--runs-dir", str(tmp_path)]
    )
    assert code == 0
    assert "nothing to do" in capsys.readouterr().out


def test_dr_engine_dry_run_prints_queries(tmp_path: Path, capsys):
    run_dir = _write_run(tmp_path, [_candidate()])
    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--engine",
            "gpt-researcher",
            "--dry-run",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "Home vs Away" in out
    assert "90-minute" in out


def test_deep_research_query_contains_competition_local_language_plan():
    korean = kimi_research.build_dr_query(
        _candidate(competition="kor")
    )
    mexican = kimi_research.build_dr_query(
        _candidate(competition="mex")
    )

    assert "Korean" in korean
    assert "부상" in korean
    assert "Spanish" in mexican
    assert "alineacion probable" in mexican
    assert "official local-language names" in korean


@posix_only
def test_dr_engine_success_writes_report_then_validates(
    tmp_path: Path, monkeypatch, capsys
):
    run_dir = _write_run(tmp_path, [_candidate()])
    agent = _stub_agent(tmp_path)
    template = _template(tmp_path)
    target = run_dir / "research" / "m001.json"
    monkeypatch.setenv("STUB_WRITE_PATH", str(target))
    monkeypatch.setenv("STUB_PAYLOAD", json.dumps(VALID_ASSESSMENT))

    def fake_dr(query, report_path):
        assert "Home vs Away" in query
        report_path.write_text("# fake report\n", encoding="utf-8")

    monkeypatch.setattr(kimi_research, "run_dr_research", fake_dr)
    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--engine",
            "gpt-researcher",
            "--prompt-template",
            str(template),
            "--agent",
            str(agent),
        ]
    )
    assert code == 0
    assert (run_dir / "reports" / "m001.md").exists()
    assert target.exists()


@posix_only
def test_dr_engine_failure_continues_and_stays_no_trade(
    tmp_path: Path, monkeypatch
):
    run_dir = _write_run(
        tmp_path,
        [_candidate("m001", "market-1"), _candidate("m002", "market-2")],
    )
    template = _template(tmp_path)

    calls = []

    def fake_dr(query, report_path):
        calls.append(report_path.name)
        if report_path.name == "m001.md":
            raise kimi_research.DrEngineError("engine boom")
        report_path.write_text("# report m002\n", encoding="utf-8")

    monkeypatch.setattr(kimi_research, "run_dr_research", fake_dr)
    agent = _stub_agent(tmp_path)
    payload = dict(VALID_ASSESSMENT, market_id="market-2")
    monkeypatch.setenv("STUB_WRITE_PATH", str(run_dir / "research" / "m002.json"))
    monkeypatch.setenv("STUB_PAYLOAD", json.dumps(payload))

    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--engine",
            "gpt-researcher",
            "--prompt-template",
            str(template),
            "--agent",
            str(agent),
        ]
    )
    assert code == 1
    assert calls == ["m001.md", "m002.md"]
    assert not (run_dir / "research" / "m001.json").exists()
    assert (run_dir / "research" / "m002.json").exists()


def test_dr_engine_all_failed_skips_agent(tmp_path: Path, monkeypatch, capsys):
    run_dir = _write_run(tmp_path, [_candidate()])

    def fake_dr(query, report_path):
        raise kimi_research.DrEngineError("not installed")

    monkeypatch.setattr(kimi_research, "run_dr_research", fake_dr)

    def forbidden_agent(*args, **kwargs):
        raise AssertionError("agent must not run when no reports exist")

    monkeypatch.setattr(kimi_research, "run_agent", forbidden_agent)
    code = kimi_research.main(
        [
            "--run",
            run_dir.name,
            "--runs-dir",
            str(tmp_path),
            "--engine",
            "gpt-researcher",
        ]
    )
    assert code == 1
    assert "nothing to convert" in capsys.readouterr().err


def test_agent_arg_equals_form_accepts_dash_value():
    # Regression: docs mandate `--agent-arg=--yolo` because argparse rejects the
    # space form for values that start with '-'.
    args = kimi_research.build_parser().parse_args(
        ["--run", "r1", "--agent-arg=--yolo"]
    )
    assert args.agent_arg == ["--yolo"]


def test_agent_arg_space_form_rejects_dash_value():
    with pytest.raises(SystemExit):
        kimi_research.build_parser().parse_args(
            ["--run", "r1", "--agent-arg", "--yolo"]
        )


def test_agent_arg_repeats_and_preserves_order():
    args = kimi_research.build_parser().parse_args(
        ["--run", "r1", "--agent-arg=--yolo", "--agent-arg=--full-auto"]
    )
    assert args.agent_arg == ["--yolo", "--full-auto"]


def test_agent_arg_defaults_to_empty():
    args = kimi_research.build_parser().parse_args(["--run", "r1"])
    assert args.agent_arg == []
