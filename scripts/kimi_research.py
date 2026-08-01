#!/usr/bin/env python3
"""Produce daily research via an agentic CLI, optionally backed by a deep
research engine.

Two engines, same fail-closed contract:

- ``agent`` (default): invoke an agentic CLI (Kimi CLI by default) headless
  with ``scripts/research-agent-prompt.md``. The agent does the web research
  itself. Free beyond the agent's own subscription.

- ``gpt-researcher``: two stages. First the GPT Researcher package
  (https://github.com/assafelovic/gpt-researcher) runs a real deep-research
  pipeline per candidate and writes a markdown report to
  ``runs/<RUN_ID>/reports/<candidate-key>.md``; then the agentic CLI converts
  each report into a schema-valid ``research/<candidate-key>.json`` using
  ``scripts/research-convert-prompt.md``. LLM and search access are configured
  through GPT Researcher's environment variables (see ``.env.example``).

The wrapper itself never does research and never touches trading credentials,
orders, or the live gateway. Every produced file is validated with
``trader.research.load_research``; missing or invalid output leaves the
candidate in ``awaiting_research`` and therefore NO TRADE.

Usage (between daily-prepare and daily-finalize):

    python scripts/kimi_research.py --run <RUN_ID>
    python scripts/kimi_research.py --run <RUN_ID> --engine gpt-researcher
    python scripts/kimi_research.py --run <RUN_ID> --t2

Unattended file writes require the agent's auto-approval mode (Kimi CLI
YOLO mode); pass it through explicitly, e.g.:

    python scripts/kimi_research.py --run <RUN_ID> --agent-arg=--yolo
"""

import argparse
import asyncio
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.daily import DailyCandidate, DailyManifest  # noqa: E402
from trader.research import ResearchError, load_research  # noqa: E402
from trader.research_guidance import competition_research_guidance  # noqa: E402

DEFAULT_TEMPLATE = PROJECT_ROOT / "scripts" / "research-agent-prompt.md"
DEFAULT_CONVERT_TEMPLATE = PROJECT_ROOT / "scripts" / "research-convert-prompt.md"
DEFAULT_TIMEOUT_SECONDS = 1800
DR_REPORT_DIR_NAME = "reports"


class DrEngineError(RuntimeError):
    """Fail-closed error raised by the deep-research engine stage."""


@dataclass(frozen=True)
class ResearchCheck:
    candidate_key: str
    market_id: str
    status: str
    detail: str


def render_prompt(
    template: str,
    *,
    run_id: str,
    research_dir: str,
    candidates: list[tuple[str, str]],
    report_dir: str = "",
) -> str:
    listing = "\n".join(f"- {key}: {match}" for key, match in candidates)
    return (
        template.replace("{RUN_ID}", run_id)
        .replace("{RESEARCH_DIR}", research_dir)
        .replace("{REPORT_DIR}", report_dir)
        .replace("{CANDIDATES}", listing or "- (none)")
    )


def check_research(
    run_dir: Path,
    research_dir_name: str,
    manifest: DailyManifest,
) -> list[ResearchCheck]:
    checks = []
    for candidate in manifest.candidates:
        path = run_dir / research_dir_name / f"{candidate.candidate_key}.json"
        if not path.exists():
            checks.append(
                ResearchCheck(
                    candidate.candidate_key, candidate.market_id, "missing", ""
                )
            )
            continue
        try:
            load_research(path, candidate.market_id)
        except ResearchError as exc:
            checks.append(
                ResearchCheck(
                    candidate.candidate_key,
                    candidate.market_id,
                    "invalid",
                    str(exc).splitlines()[0][:120],
                )
            )
            continue
        checks.append(
            ResearchCheck(candidate.candidate_key, candidate.market_id, "valid", "")
        )
    return checks


def run_agent(
    agent: str,
    prompt: str,
    agent_args: list[str],
    timeout: int,
    cwd: Path = PROJECT_ROOT,
) -> int:
    executable = agent if Path(agent).exists() else shutil.which(agent)
    if executable is None:
        raise FileNotFoundError(f"agent executable not found: {agent}")
    command = [executable, "-p", prompt, *agent_args]
    process = subprocess.run(
        command,
        cwd=cwd,
        timeout=timeout,
        check=False,
    )
    return process.returncode


def build_dr_query(candidate: DailyCandidate) -> str:
    guidance = competition_research_guidance(candidate.competition)
    return (
        f"Pre-match research for a 90-minute football prediction market: "
        f"{candidate.home_team} vs {candidate.away_team} "
        f"({candidate.competition}), kickoff "
        f"{candidate.kickoff_beijing:%Y-%m-%d %H:%M} Beijing time. "
        f"Investigate recent form, injuries, suspensions, expected or "
        f"confirmed lineups, schedule congestion, travel, weather, and "
        f"head-to-head. Assess the most likely 90-minute result "
        f"(home win / draw / away win) and the strongest case against it. "
        "First identify both clubs' official local-language names and search "
        "the competition's primary local language. Follow this competition "
        f"plan: {guidance.prompt_text()}. Prefer official and reliable local "
        "sources over translated aggregators or betting prediction sites. "
        f"Market question: {candidate.question}"
    )


def run_dr_research(query: str, report_path: Path) -> None:
    """Run GPT Researcher for one query and save the markdown report."""
    try:
        from gpt_researcher import GPTResearcher
    except ImportError as exc:
        raise DrEngineError(
            "gpt-researcher is not installed; run "
            "`pip install gpt-researcher` and configure the environment "
            "(see .env.example)"
        ) from exc

    async def _research() -> str:
        researcher = GPTResearcher(query=query, report_type="research_report")
        await researcher.conduct_research()
        return await researcher.write_report()

    try:
        report = asyncio.run(_research())
    except DrEngineError:
        raise
    except Exception as exc:
        raise DrEngineError(
            f"gpt-researcher failed: {type(exc).__name__}: {exc}"
        ) from exc
    if not report or not report.strip():
        raise DrEngineError("gpt-researcher returned an empty report")
    _atomic_write(report_path, report.rstrip() + "\n")


def _atomic_write(path: Path, content: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)


def _run_dr_stage(
    pending: list[ResearchCheck],
    manifest: DailyManifest,
    reports_dir: Path,
) -> tuple[list[DailyCandidate], list[tuple[str, str]]]:
    """Run deep research for each pending candidate.

    Returns the candidates that got a report, and (key, reason) failures.
    """
    reports_dir.mkdir(parents=True, exist_ok=True)
    pending_keys = {check.candidate_key for check in pending}
    succeeded: list[DailyCandidate] = []
    failed: list[tuple[str, str]] = []
    for candidate in manifest.candidates:
        if candidate.candidate_key not in pending_keys:
            continue
        report_path = reports_dir / f"{candidate.candidate_key}.md"
        print(f"deep research: {candidate.candidate_key}...")
        try:
            run_dr_research(build_dr_query(candidate), report_path)
        except DrEngineError as exc:
            print(
                f"deep research failed: {candidate.candidate_key}: {exc}",
                file=sys.stderr,
            )
            failed.append((candidate.candidate_key, str(exc)))
            continue
        succeeded.append(candidate)
    return succeeded, failed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kimi_research",
        description=(
            "Produce daily-run research JSON via an agentic CLI, optionally "
            "backed by the GPT Researcher deep-research engine. Validates "
            "every output fail-closed."
        ),
    )
    parser.add_argument("--run", required=True, help="daily run ID")
    parser.add_argument(
        "--t2",
        action="store_true",
        help="research the T-2 manifest instead of the T-24 manifest",
    )
    parser.add_argument("--runs-dir", default="runs", help="runs directory")
    parser.add_argument(
        "--engine",
        choices=("agent", "gpt-researcher"),
        default="agent",
        help=(
            "research engine: 'agent' = the agent CLI researches directly; "
            "'gpt-researcher' = deep-research reports + agent conversion"
        ),
    )
    parser.add_argument(
        "--agent",
        default="kimi",
        help="agent CLI executable (default: kimi)",
    )
    parser.add_argument(
        "--agent-arg",
        action="append",
        default=[],
        help=(
            "extra argument passed to the agent (repeatable); values that "
            "start with '-' must use the '=' form, e.g. --agent-arg=--yolo"
        ),
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="agent timeout in seconds",
    )
    parser.add_argument(
        "--prompt-template",
        default=None,
        help="prompt template file (default depends on --engine)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the rendered prompt without invoking anything",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    run_dir = Path(args.runs_dir) / args.run
    manifest_path = run_dir / ("t2-candidates.json" if args.t2 else "candidates.json")
    if not manifest_path.exists():
        print(f"candidate manifest not found: {manifest_path}", file=sys.stderr)
        return 2
    manifest = DailyManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    research_dir_name = "research-t2" if args.t2 else "research"
    (run_dir / research_dir_name).mkdir(parents=True, exist_ok=True)

    checks = check_research(run_dir, research_dir_name, manifest)
    pending = [check for check in checks if check.status != "valid"]
    if not pending:
        print("all candidates already have valid research; nothing to do")
        return 0
    pending_keys = {check.candidate_key for check in pending}
    pending_candidates = [
        (
            candidate.candidate_key,
            f"{candidate.home_team} vs {candidate.away_team}",
        )
        for candidate in manifest.candidates
        if candidate.candidate_key in pending_keys
    ]

    if args.prompt_template is not None:
        template_path = Path(args.prompt_template)
    elif args.engine == "gpt-researcher":
        template_path = DEFAULT_CONVERT_TEMPLATE
    else:
        template_path = DEFAULT_TEMPLATE
    try:
        template = template_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"prompt template unreadable: {exc}", file=sys.stderr)
        return 2

    if args.engine == "gpt-researcher":
        if args.dry_run:
            for candidate in manifest.candidates:
                if candidate.candidate_key in pending_keys:
                    print(build_dr_query(candidate))
                    print("---")
            return 0
        succeeded, dr_failed = _run_dr_stage(
            pending, manifest, run_dir / DR_REPORT_DIR_NAME
        )
        if not succeeded:
            print(
                "deep research produced no reports; nothing to convert",
                file=sys.stderr,
            )
            return 1
        prompt_candidates = [
            (
                candidate.candidate_key,
                f"{candidate.home_team} vs {candidate.away_team}",
            )
            for candidate in succeeded
        ]
        report_dir = f"runs/{args.run}/{DR_REPORT_DIR_NAME}"
    else:
        dr_failed = []
        prompt_candidates = pending_candidates
        report_dir = ""

    prompt = render_prompt(
        template,
        run_id=args.run,
        research_dir=research_dir_name,
        candidates=prompt_candidates,
        report_dir=report_dir,
    )
    if args.dry_run:
        print(prompt)
        return 0

    print(f"invoking {args.agent} for {len(prompt_candidates)} candidate(s)...")
    try:
        returncode = run_agent(args.agent, prompt, args.agent_arg, args.timeout)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except subprocess.TimeoutExpired:
        print(f"agent timed out after {args.timeout}s", file=sys.stderr)
        return 1
    if returncode != 0:
        print(
            f"agent exited with code {returncode}; validating anyway",
            file=sys.stderr,
        )

    final_checks = check_research(run_dir, research_dir_name, manifest)
    unresolved = 0
    for check in final_checks:
        line = f"{check.candidate_key}: {check.status}"
        if check.detail:
            line += f" ({check.detail})"
        print(line, file=sys.stderr if check.status != "valid" else sys.stdout)
        if check.status != "valid" and check.candidate_key in pending_keys:
            unresolved += 1
    for key, reason in dr_failed:
        print(f"deep research failed: {key}: {reason}", file=sys.stderr)
    if unresolved:
        print(
            f"{unresolved} candidate(s) still unresearched; they stay NO TRADE",
            file=sys.stderr,
        )
        return 1
    print("all pending candidates now have valid research")
    return 0


if __name__ == "__main__":
    sys.exit(main())
