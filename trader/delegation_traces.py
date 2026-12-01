"""Read-only parsing of delegation JSONL traces (Issue #556 module 6 P2).

The files are append-only operational traces written by the model
delegation path (``data/evolution/delegations.jsonl`` and
``data/hindsight-gaps/delegations-*.jsonl``). This module never writes:
it opens files in read-text mode, tolerates blank lines and JSON lines
that fail to parse (counted as malformed, never surfaced as raw payload),
and bounds in-memory materialization so a huge file cannot blow up the
dashboard process.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

# Parse at most this many records per file: guards the read-only dashboard
# process against unbounded memory when a trace file grows unexpectedly.
_MAX_RECORDS_PER_FILE = 50_000
_MAX_FILE_BYTES = 64 * 1024 * 1024

# Fields surfaced to the dashboard API; anything else in the JSONL line is
# intentionally dropped (bounded payload, no free-form passthrough).
_FIELDS = (
    "task_id",
    "phase",
    "subject_id",
    "requested_model",
    "effective_model",
    "status",
    "fallback_used",
    "fallback_layer",
    "fallback_reason",
    "validation_result",
    "started_at",
    "elapsed_seconds",
    # i556-sysdetail: run linkage + artifact/error fields (per-run traces)
    "run_id",
    "workflow_id",
    "output_artifact",
    "error_class",
    "experiment_arm",
    "research_regime",
    "finished_at",
)


def discover_delegation_files(data_root: Path) -> tuple[Path, ...]:
    """Return the canonical delegation JSONL paths under ``data_root``.

    Sorted deterministically (single evolution file first, then the
    hindsight-gaps dated files in lexical order).
    """
    root = Path(data_root)
    candidates = [
        root / "evolution" / "delegations.jsonl",
        *sorted((root / "hindsight-gaps").glob("delegations-*.jsonl")),
    ]
    # i556-sysdetail: ALSO aggregate the newest per-run delegation traces
    # (runs/<run_id>/delegations.jsonl) — these carry the run linkage and
    # output_artifact fields the drawer drill-down needs. Newest 30 runs
    # keeps the parse budget bounded; older runs stay on disk untouched.
    runs_root = root.parent / "runs" if root.name == "data" else None
    if runs_root is not None and runs_root.is_dir():
        run_files = sorted(
            runs_root.glob("*/delegations.jsonl"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:30]
        candidates.extend(reversed(run_files))  # oldest-first like the rest
    return tuple(path for path in candidates if path.is_file())


@dataclass(frozen=True)
class DelegationFileParse:
    """Bounded parse result for one delegation JSONL file.

    ``truncated`` is True when the file exceeded ``_MAX_FILE_BYTES`` and
    only the tail (most recent lines) was read.
    """

    records: tuple[dict[str, Any], ...] = ()
    malformed: int = 0
    truncated: bool = False


def parse_delegations_file(path: Path) -> DelegationFileParse:
    """Parse one JSONL delegation file into bounded record dicts.

    Unparseable lines are skipped with a warning log (never raised): the
    trace is operational evidence, and a single corrupt line must not take
    the whole system-operations view down.
    """
    path = Path(path)
    text = ""
    truncated = False
    try:
        size = path.stat().st_size
        if size > _MAX_FILE_BYTES:
            # P2-1: enforce the byte cap: read only the tail so the
            # dashboard process never materializes an oversized file.
            truncated = True
            _LOGGER.warning(
                "delegations file too large (%d bytes), reading only the"
                " last %d bytes: %s",
                size,
                _MAX_FILE_BYTES,
                path,
            )
            with path.open("rb") as handle:
                handle.seek(size - _MAX_FILE_BYTES)
                raw = handle.read(_MAX_FILE_BYTES)
        else:
            raw = path.read_bytes()
        text = raw.decode("utf-8", errors="replace")
    except OSError as error:
        _LOGGER.warning("delegations file unreadable: %s (%s)", path, error)
        return DelegationFileParse()
    if truncated:
        # The first line of a tail read is almost certainly a partial
        # record; drop everything before the first newline instead of
        # counting a torn line as malformed.
        newline = text.find("\n")
        text = text[newline + 1 :] if newline >= 0 else ""
    records: list[dict[str, Any]] = []
    malformed = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        if len(records) >= _MAX_RECORDS_PER_FILE:
            _LOGGER.warning(
                "delegations file record cap reached: %s", path
            )
            break
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            malformed += 1
            continue
        if not isinstance(value, dict):
            malformed += 1
            continue
        record = {
            field: value.get(field)
            for field in _FIELDS
        }
        # Sanitize to safe scalar types only.
        for field in _FIELDS:
            item = record[field]
            if item is not None and not isinstance(item, (str, int, float, bool)):
                record[field] = str(item)
        record["_source"] = path.name
        records.append(record)
    if malformed:
        _LOGGER.warning(
            "delegations file %s skipped %d malformed lines", path, malformed
        )
    return DelegationFileParse(
        records=tuple(records), malformed=malformed, truncated=truncated
    )
