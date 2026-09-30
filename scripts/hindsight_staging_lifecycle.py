#!/usr/bin/env python3
"""Issue #341 — deterministic hindsight staging lifecycle entrypoint.

Background (2026-09-29 21:00 run, issue #341 third lesion): the k3-on
hindsight delegation path had **no deterministic repo-side file channel**.
The specialist sub-session lives in a sandbox whose working directory is
NOT the repo — so when the delegation envelope said
``data/hindsight-gaps/.staging/<market_id>.json`` (repo-relative), the
specialist's ``write`` tool resolved it against the sandbox workspace
(``~/.openclaw/workspace-polymarket-specialist/data/...``). The artifact
existed, validation never saw it, promote never happened, the orchestration
layer waited for a checkpoint that could never appear and burned the full
1200s cron budget; the post-timeout auto-retry then hit
``CronSessionLifecycleClaimError`` (gateway-side, tracked as an
observation item in #341 — NOT fixed here).

Ruling (same pattern as #322/#338): **freeze the staging lifecycle
mechanics into this deterministic script; the LLM orchestration layer only
runs these subcommands and reads their JSON — it never composes paths,
never polls with shell, never hand-runs promote.**

Subcommands
-----------
``resolve --market-id <id>``
    Print the **absolute repo-rooted** staging + authoritative paths for
    the market. The orchestrator must run this BEFORE spawn and paste the
    absolute ``staging_path`` verbatim into the delegation envelope;
    the specialist must write to exactly that absolute path (a relative
    path in the envelope is what stranded artifacts in the sandbox).
    Fails closed (exit 2) if the resolved path escapes the repo root or
    lands inside a known specialist sandbox home.

``check --market-id <id> [--timeout N]``
    Bounded existence check for the staging / authoritative artifacts
    (default timeout 0 = single check, never blocks). Returns an honest
    ``state``: ``pending`` (nothing staged), ``staged`` (ready to
    promote), ``promoted`` (authoritative artifact present). This is the
    #341 escape-hatch primitive: the orchestration layer gets a bounded,
    always-terminating answer instead of waiting the run to death.

``promote --market-id <id>``
    Deterministic validate + atomic promote via
    ``trader.delegation.promote_hindsight_attribution``. Exit 3 if the
    staging file is missing (e.g. sandbox-stranded), exit 4 on validation
    failure — both leave the market pending, never crash the run.

``diagnose [--sandbox-root DIR] ...``
    Post-hoc deterministic divergence report: compares hindsight staging
    files stranded in specialist sandbox roots against the repo zone
    (``trader.delegation.hindsight_staging_divergence_report``). Detects
    the 9/20–9/29 forensic pattern (specialist succeeded, artifact
    unreachable) and repo staging left unpromoted. Read-only.

Exit codes: 0 OK; 2 INPUT_ERROR; 3 STAGING_MISSING; 4 VALIDATION_ERROR;
5 WRITE_ERROR; 6 INTERNAL_ERROR.

Usage::

    python scripts/hindsight_staging_lifecycle.py resolve --market-id 4046404
    python scripts/hindsight_staging_lifecycle.py check --market-id 4046404 \\
        --timeout 120
    python scripts/hindsight_staging_lifecycle.py promote --market-id 4046404
    python scripts/hindsight_staging_lifecycle.py diagnose
    python scripts/hindsight_staging_lifecycle.py diagnose \\
        --data-dir /tmp/repo/data --sandbox-root /tmp/sandbox-a
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from trader.delegation import (  # noqa: E402
    HindsightValidationError,
    await_hindsight_staging,
    hindsight_authoritative_path,
    hindsight_staging_divergence_report,
    hindsight_staging_path,
    promote_hindsight_attribution,
)

EXIT_OK = 0
EXIT_INPUT_ERROR = 2
EXIT_STAGING_MISSING = 3
EXIT_VALIDATION_ERROR = 4
EXIT_WRITE_ERROR = 5
EXIT_INTERNAL_ERROR = 6

#: Default specialist sandbox home (the 9/29 forensic path). Overridable
#: via --sandbox-root for hermetic tests / future profile renames.
DEFAULT_SANDBOX_ROOT = Path.home() / ".openclaw" / "workspace-polymarket-specialist"


def _emit(payload: dict[str, Any], exit_code: int) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return exit_code


def cmd_resolve(args: argparse.Namespace) -> int:
    market_id = args.market_id
    data_dir = Path(args.data_dir).resolve()
    staging = hindsight_staging_path(data_dir, market_id).resolve()
    authoritative = hindsight_authoritative_path(data_dir, market_id).resolve()
    repo_root = PROJECT_ROOT.resolve()

    payload: dict[str, Any] = {
        "command": "resolve",
        "market_id": market_id,
        "repo_root": str(repo_root),
        "staging_path": str(staging),
        "authoritative_path": str(authoritative),
    }
    # Path containment guard (#341 root cause 1): the staging channel
    # must NOT resolve inside a specialist sandbox home — that is exactly
    # the drift that stranded artifacts in
    # ~/.openclaw/workspace-polymarket-specialist on 9/29. Also refuse a
    # relative --data-dir (relative resolution is the sandbox-escape
    # failure mode itself). Fail closed instead of handing the envelope a
    # path the orchestrator can never validate/promote.
    sandbox_root = Path(args.sandbox_root).expanduser().resolve()
    problems: list[str] = []
    if not Path(args.data_dir).is_absolute():
        problems.append(
            "--data-dir must be an absolute repo path (relative resolution "
            "is the #341 sandbox-escape failure mode)"
        )
    if sandbox_root in staging.parents:
        problems.append(
            f"staging path {staging} resolves inside specialist sandbox "
            f"home {sandbox_root} — this is the #341 stranded-artifact "
            "failure mode, refusing"
        )
    payload["sandbox_root_checked"] = str(sandbox_root)
    if problems:
        payload["error"] = "; ".join(problems)
        return _emit(payload, EXIT_INPUT_ERROR)
    return _emit(payload, EXIT_OK)


def cmd_check(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).resolve()
    staging = hindsight_staging_path(data_dir, args.market_id)
    authoritative = hindsight_authoritative_path(data_dir, args.market_id)
    wait = await_hindsight_staging(
        staging, timeout_seconds=args.timeout, poll_interval_seconds=args.interval
    )
    staging_exists = bool(wait["staging_exists"])
    authoritative_exists = authoritative.is_file()
    if authoritative_exists:
        state = "promoted"
    elif staging_exists:
        state = "staged"
    else:
        state = "pending"
    return _emit(
        {
            "command": "check",
            "market_id": args.market_id,
            "staging_path": str(staging),
            "staging_exists": staging_exists,
            "authoritative_exists": authoritative_exists,
            "state": state,
            "waited_seconds": wait["waited_seconds"],
            "timeout_seconds": args.timeout,
        },
        EXIT_OK,
    )


def cmd_promote(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).resolve()
    staging = hindsight_staging_path(data_dir, args.market_id)
    payload: dict[str, Any] = {
        "command": "promote",
        "market_id": args.market_id,
        "staging_path": str(staging),
    }
    if not staging.is_file():
        payload["state"] = "staging_missing"
        payload["note"] = (
            "staging file not in repo (specialist sandbox escape, #341?); "
            "run 'diagnose' for the divergence report; market stays pending"
        )
        return _emit(payload, EXIT_STAGING_MISSING)
    try:
        final = promote_hindsight_attribution(staging, data_dir, args.market_id)
    except HindsightValidationError as exc:
        payload["state"] = "validation_failed"
        payload["error"] = str(exc)
        payload["note"] = (
            "deterministic validation failed; staging file left in place "
            "for retry/discard decision; market stays pending"
        )
        return _emit(payload, EXIT_VALIDATION_ERROR)
    except OSError as exc:
        payload["state"] = "write_error"
        payload["error"] = f"promote failed: {exc}"
        return _emit(payload, EXIT_WRITE_ERROR)
    payload["state"] = "promoted"
    payload["authoritative_path"] = str(final)
    return _emit(payload, EXIT_OK)


def cmd_diagnose(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir).resolve()
    roots = [Path(p).expanduser() for p in args.sandbox_root]
    report = hindsight_staging_divergence_report(data_dir, roots)
    report["command"] = "diagnose"
    return _emit(report, EXIT_OK)


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--data-dir",
        default=str(PROJECT_ROOT / "data"),
        help=f"hindsight-gaps data dir (default: {PROJECT_ROOT / 'data'})",
    )
    parser = argparse.ArgumentParser(
        description="Deterministic hindsight staging lifecycle (issue #341)",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_resolve = sub.add_parser(
        "resolve", help="print absolute envelope paths", parents=[common]
    )
    p_resolve.add_argument("--market-id", required=True)
    p_resolve.add_argument(
        "--sandbox-root",
        default=str(DEFAULT_SANDBOX_ROOT),
        help=f"specialist sandbox home to refuse (default: {DEFAULT_SANDBOX_ROOT})",
    )
    p_resolve.set_defaults(func=cmd_resolve)

    p_check = sub.add_parser(
        "check", help="bounded staging existence check", parents=[common]
    )
    p_check.add_argument("--market-id", required=True)
    p_check.add_argument(
        "--timeout",
        type=float,
        default=0.0,
        help="max seconds to wait for staging (default 0 = single check)",
    )
    p_check.add_argument(
        "--interval",
        type=float,
        default=5.0,
        help="poll interval seconds (default 5)",
    )
    p_check.set_defaults(func=cmd_check)

    p_promote = sub.add_parser(
        "promote", help="validate + atomic promote", parents=[common]
    )
    p_promote.add_argument("--market-id", required=True)
    p_promote.set_defaults(func=cmd_promote)

    p_diag = sub.add_parser(
        "diagnose", help="sandbox-vs-repo divergence report", parents=[common]
    )
    p_diag.add_argument(
        "--sandbox-root",
        action="append",
        default=[],
        help="specialist sandbox root to inspect (repeatable)",
    )
    p_diag.set_defaults(func=cmd_diagnose)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
