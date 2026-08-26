#!/usr/bin/env python3
"""OpenClaw research adapter for the Polymarket trader.

This script is a bridge between the Polymarket trader's research pipeline and
OpenClaw's built-in web search / web fetch capabilities. It serves the same
role as ``scripts/kimi_research.py`` does for Kimi CLI — producing
schema-valid ``research/<candidate-key>.json`` files — but uses OpenClaw's
native tools (Brave Search, Tavily, web_fetch) instead of an external CLI.

Two modes:

1. **Standalone** (called between daily-prepare and daily-finalize)::

    python scripts/openclaw_research.py --run <RUN_ID>

    The script renders the research prompt, saves it for inspection, then
    prints instructions for OpenClaw to follow using its own web_search /
    web_fetch / Tavily tools. After research files are written, it validates
    every file fail-closed.

2. **Validation-only** (after OpenClaw has already written the JSON files)::

    python scripts/openclaw_research.py --run <RUN_ID> --validate-only

The wrapper itself never does research, never touches trading credentials,
orders, or the live gateway. Every produced file is validated with
``trader.research.load_research``; missing or invalid output leaves the
candidate in ``awaiting_research`` and therefore NO TRADE.

Usage:

    python scripts/openclaw_research.py --run <RUN_ID>
    python scripts/openclaw_research.py --run <RUN_ID> --t2
    python scripts/openclaw_research.py --run <RUN_ID> --validate-only
"""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.daily import DailyManifest  # noqa: E402
from trader.research import ResearchError, load_research  # noqa: E402

DEFAULT_TEMPLATE = PROJECT_ROOT / "scripts" / "research-agent-prompt.md"


def load_manifest(run_id: str, *, t2: bool = False) -> DailyManifest:
    """Load the daily manifest for a run."""
    run_dir = PROJECT_ROOT / "runs" / run_id
    manifest_path = run_dir / "candidates.json"
    if not manifest_path.exists():
        print(f"error: {manifest_path} not found", file=sys.stderr)
        sys.exit(1)
    return DailyManifest.model_validate(json.loads(manifest_path.read_text()))


def check_research_files(
    run_id: str,
    *,
    t2: bool = False,
) -> list[tuple[str, str, str]]:
    """Validate every research file for the run.

    Returns a list of (candidate_key, status, detail).
    """
    run_dir = PROJECT_ROOT / "runs" / run_id
    research_dir_name = "research-t2" if t2 else "research"
    research_dir = run_dir / research_dir_name

    manifest = load_manifest(run_id, t2=t2)
    results: list[tuple[str, str, str]] = []

    for candidate in manifest.candidates:
        key = candidate.candidate_key
        research_path = research_dir / f"{key}.json"

        if not research_path.exists():
            results.append((key, "missing", f"{research_path} not found"))
            continue

        try:
            assessment = load_research(research_path, candidate.market_id)
            results.append((
                key,
                "valid",
                f"ranking={assessment.ranking} confidence={assessment.confidence.value}"
                f" consistency={assessment.market_consistency.value}"
                f" evidence={len(assessment.evidence)}"
                f" vetoes={len(assessment.veto_reasons)}",
            ))
        except ResearchError as exc:
            results.append((key, "invalid", str(exc)))

    return results


def render_instructions(
    run_id: str,
    *,
    t2: bool = False,
    candidates: list[tuple[str, str, str]] | None = None,
) -> str:
    """Render research instructions for OpenClaw to follow.

    The instructions tell OpenClaw to use web_search + web_fetch + Tavily
    instead of an external CLI.
    """
    template = DEFAULT_TEMPLATE.read_text(encoding="utf-8")

    research_dir = "research-t2" if t2 else "research"

    if candidates is None:
        manifest = load_manifest(run_id, t2=t2)
        candidates = [
            (c.candidate_key, f"{c.home_team} vs {c.away_team} ({c.competition})")
            for c in manifest.candidates
        ]

    listing = "\n".join(f"- {key}: {match}" for key, match in candidates)

    prompt = (
        template
        .replace("{RUN_ID}", run_id)
        .replace("{RESEARCH_DIR}", research_dir)
        .replace("{CANDIDATES}", listing)
    )

    # Append OpenClaw-specific instructions.
    prompt += "\n\n## OpenClaw research instructions\n\n"
    prompt += (
        "Use the following OpenClaw tools to conduct research:\n\n"
        "1. **web_search** — Brave Search (built-in): search in the match's "
        "local language for form, injuries, lineups, news.\n"
        "2. **Tavily** — `node ~/.openclaw/workspace/skills/tavily-search/"
        "scripts/search.mjs \"query\" --deep` for deeper AI-optimized results.\n"
        "3. **web_fetch** — extract full article content from relevant URLs.\n\n"
        "Save each research result as "
        f"`runs/{run_id}/{research_dir}/<candidate-key>.json` following "
        "the schema exactly — UNLESS your task arrived as a "
        "polymarket-specialist delegation envelope (a JSON envelope "
        "with an `output_path` field): in that case write your ONLY "
        "artifact to the envelope's exact `output_path` (a staging "
        "path) and ignore this generic save-location rule. Validate "
        "with:\n"
        f"  python scripts/openclaw_research.py --run {run_id}"
        + (" --t2" if t2 else "")
        + " --validate-only\n"
    )

    return prompt


def main() -> int:
    parser = argparse.ArgumentParser(
        description="OpenClaw research adapter for Polymarket trader"
    )
    parser.add_argument("--run", required=True, help="Run ID (e.g. 20260807T120000Z)")
    parser.add_argument("--t2", action="store_true", help="T-2 recheck pass")
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Only validate existing research files, do not render instructions",
    )
    args = parser.parse_args()

    if args.validate_only:
        results = check_research_files(args.run, t2=args.t2)
        all_valid = True
        for key, status, detail in results:
            icon = {"valid": "✅", "missing": "⬜", "invalid": "❌"}.get(status, "?")
            print(f"  {icon} {key}: {status} — {detail}")
            if status != "valid":
                all_valid = False
        if not all_valid:
            print("\nSome candidates are missing or invalid (NO TRADE for those).")
            return 1
        print("\nAll research files valid.")
        return 0

    # Render and save instructions.
    instructions = render_instructions(args.run, t2=args.t2)
    run_dir = PROJECT_ROOT / "runs" / args.run
    instr_path = run_dir / (
        "openclaw-research-prompt-t2.md" if args.t2 else "openclaw-research-prompt.md"
    )
    instr_path.write_text(instructions, encoding="utf-8")
    print(f"Research instructions written to: {instr_path}")
    print(f"Candidates to research: see file above")
    print(f"\nTo validate after research is complete:")
    print(f"  python scripts/openclaw_research.py --run {args.run}"
          + (" --t2" if args.t2 else "")
          + " --validate-only")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
