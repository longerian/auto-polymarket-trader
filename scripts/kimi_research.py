#!/usr/bin/env python3
"""Drive an agentic CLI (Kimi CLI by default) to produce daily research.

This wrapper deliberately does NOT do any research itself. Research quality
comes from the agent's own deep-research ability (web search, source
cross-checking, iterative reasoning). The wrapper only:

1. renders the task prompt from ``scripts/research-agent-prompt.md``;
2. invokes the agent headless (``kimi -p "<prompt>"``) in the project root;
3. validates whatever research files appeared against the strict
   ``ResearchAssessment`` schema via ``trader.research.load_research``.

Everything fails closed: a missing agent, a non-zero agent exit, or an
invalid research file leaves the candidate unresearched, which keeps it
NO TRADE in ``daily-finalize``. The wrapper never touches trading
credentials, orders, or the live gateway.

Usage (between daily-prepare and daily-finalize):

    python scripts/kimi_research.py --run <RUN_ID>
    python scripts/kimi_research.py --run <RUN_ID> --t2

Unattended file writes require the agent's auto-approval mode (Kimi CLI
YOLO mode); pass it through explicitly, e.g.:

    python scripts/kimi_research.py --run <RUN_ID> --agent-arg --yolo
"""

import argparse
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.daily import DailyManifest  # noqa: E402
from trader.research import ResearchError, load_research  # noqa: E402

DEFAULT_TEMPLATE = PROJECT_ROOT / "scripts" / "research-agent-prompt.md"
DEFAULT_TIMEOUT_SECONDS = 1800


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
) -> str:
    listing = "\n".join(f"- {key}: {match}" for key, match in candidates)
    return (
        template.replace("{RUN_ID}", run_id)
        .replace("{RESEARCH_DIR}", research_dir)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kimi_research",
        description=(
            "Invoke an agentic CLI headless to write daily-run research "
            "JSON, then validate the result fail-closed."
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
        "--agent",
        default="kimi",
        help="agent CLI executable (default: kimi)",
    )
    parser.add_argument(
        "--agent-arg",
        action="append",
        default=[],
        help="extra argument passed to the agent (repeatable), e.g. --yolo",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEFAULT_TIMEOUT_SECONDS,
        help="agent timeout in seconds",
    )
    parser.add_argument(
        "--prompt-template",
        default=str(DEFAULT_TEMPLATE),
        help="prompt template file",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the rendered prompt without invoking the agent",
    )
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

    template_path = Path(args.prompt_template)
    try:
        template = template_path.read_text(encoding="utf-8")
    except OSError as exc:
        print(f"prompt template unreadable: {exc}", file=sys.stderr)
        return 2

    pending_keys = {check.candidate_key for check in pending}
    prompt = render_prompt(
        template,
        run_id=args.run,
        research_dir=research_dir_name,
        candidates=[
            (
                candidate.candidate_key,
                f"{candidate.home_team} vs {candidate.away_team}",
            )
            for candidate in manifest.candidates
            if candidate.candidate_key in pending_keys
        ],
    )
    if args.dry_run:
        print(prompt)
        return 0

    print(f"invoking {args.agent} for {len(pending)} candidate(s)...")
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
