#!/usr/bin/env python3
"""Normalize OpenClaw runtime traces (single trace or batch).

Single-trace mode (unchanged, positional argument)::

    python scripts/normalize_openclaw_trace.py <trace.jsonl> \
        --output <normalized.json> --skip-if-active

Batch mode (Issue #136: deterministic batch adapter — Python decides
discovery/control flow so the daily-review Agent never hand-rolls a
``for raw/*.jsonl`` shell loop)::

    python scripts/normalize_openclaw_trace.py \
        --raw-dir data/eval-traces/raw \
        --normalized-dir data/eval-traces/normalized \
        --skip-if-active

Batch contract (all outcomes exit 0 unless an unexpected exception):

- raw dir missing or containing no ``.jsonl`` files → deterministic NOOP
- active trace (no ``run_ended``) with ``--skip-if-active`` → SKIP
- no normalized counterpart → normalize
- already normalized and raw unchanged since → SKIP (no reprocessing)
- already normalized but raw grew a ``run_ended`` / was otherwise updated
  (raw mtime newer than normalized mtime) → re-normalize, overwrite
- a single malformed trace → ERROR status line, best-effort continue
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trader.openclaw_trace import load_jsonl, normalize_openclaw_events  # noqa: E402
from trader.provenance import annotate_eval_trace  # noqa: E402


def _normalize_to_text(
    trace_path: Path, *, case_id: str | None, skip_if_active: bool
) -> str | None:
    result = normalize_openclaw_events(
        load_jsonl(trace_path), case_id=case_id, skip_if_active=skip_if_active
    )
    if result is None:
        return None
    # Issue #104 R1 (Kimi review): every NEWLY normalized trace gets an
    # evaluator provenance block (evaluator_revision / rubric_version /
    # judge_prompt_hash) at the production write path, so acceptance 2
    # (incremental eval-trace provenance coverage) is wired, not a
    # library-only feature. Fail-closed: capture failures persist as
    # explicit ``unavailable:*`` markers and the run is later excluded
    # from the bench pool instead of silently passing.
    result = annotate_eval_trace(result)
    return json.dumps(result, ensure_ascii=False, indent=2) + "\n"


def run_batch(raw_dir: Path, normalized_dir: Path, *, skip_if_active: bool) -> int:
    if not raw_dir.is_dir():
        print(f"NOOP: raw dir not found: {raw_dir} (nothing to normalize)")
        print(f"SUMMARY: total=0 normalized=0 skipped=0 errors=0 (raw dir missing)")
        return 0
    raw_traces = sorted(raw_dir.glob("*.jsonl"))
    if not raw_traces:
        print(f"NOOP: no .jsonl traces in {raw_dir} (nothing to normalize)")
        print("SUMMARY: total=0 normalized=0 skipped=0 errors=0 (empty raw dir)")
        return 0

    normalized = 0
    skipped = 0
    errors = 0
    for raw_path in raw_traces:
        out_path = normalized_dir / f"{raw_path.stem}.json"
        # Per-file error boundary (Issue #136 R1 blocker 2): the ENTIRE
        # per-file operation — normalize, freshness check, output write —
        # is best-effort. Any single-file failure (malformed trace, I/O
        # error on stat/mkdir/write) counts as ERROR and the batch moves
        # on; one bad file never kills the remaining traces.
        try:
            rendered = _normalize_to_text(
                raw_path, case_id=None, skip_if_active=skip_if_active
            )
            if rendered is None:
                print(f"SKIP: {raw_path.name} is still active (no run_ended event)")
                skipped += 1
                continue
            if out_path.exists():
                # Re-normalize only when the raw trace carries new information
                # (run_ended appended / source updated): raw mtime newer than
                # the normalized artifact. Otherwise skip — never reprocess.
                raw_mtime = raw_path.stat().st_mtime
                out_mtime = out_path.stat().st_mtime
                if raw_mtime <= out_mtime:
                    print(f"SKIP: {raw_path.name} already normalized and unchanged")
                    skipped += 1
                    continue
                print(f"RE-NORMALIZE: {raw_path.name} raw updated since normalization")
            else:
                print(f"NORMALIZE: {raw_path.name} -> {out_path.name}")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(rendered, encoding="utf-8")
            normalized += 1
        except Exception as exc:  # best-effort: one bad trace/file never kills the batch
            print(
                f"ERROR: {raw_path.name}: {type(exc).__name__}: {exc}",
                file=sys.stderr,
            )
            errors += 1
            continue
    print(
        f"SUMMARY: total={len(raw_traces)} normalized={normalized} "
        f"skipped={skipped} errors={errors}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Normalize a Polymarket OpenClaw runtime trace."
    )
    parser.add_argument(
        "trace",
        type=Path,
        nargs="?",
        help="Single trace .jsonl file. Omit (with --raw-dir) for batch mode.",
    )
    parser.add_argument("--case-id")
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--raw-dir",
        type=Path,
        help="Batch mode: directory of raw *.jsonl traces to normalize.",
    )
    parser.add_argument(
        "--normalized-dir",
        type=Path,
        help="Batch mode: destination directory for normalized trace JSON files.",
    )
    parser.add_argument(
        "--skip-if-active",
        action="store_true",
        help="Skip normalization if trace has no run_ended event (still active).",
    )
    args = parser.parse_args()

    if args.raw_dir is not None or args.normalized_dir is not None:
        if args.trace is not None:
            parser.error(
                "batch mode (--raw-dir/--normalized-dir) does not accept a "
                "positional trace argument"
            )
        if args.raw_dir is None or args.normalized_dir is None:
            parser.error(
                "batch mode requires both --raw-dir and --normalized-dir"
            )
        return run_batch(
            args.raw_dir,
            args.normalized_dir,
            skip_if_active=args.skip_if_active,
        )

    if args.trace is None:
        parser.error(
            "either a positional trace file or batch mode "
            "(--raw-dir + --normalized-dir) is required"
        )
    result = normalize_openclaw_events(
        load_jsonl(args.trace), case_id=args.case_id, skip_if_active=args.skip_if_active
    )
    if result is None:
        print(f"SKIP: {args.trace} is still active (no run_ended event)", file=sys.stderr)
        return 0
    result = annotate_eval_trace(result)
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
