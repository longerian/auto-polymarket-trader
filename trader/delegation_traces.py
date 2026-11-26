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
    return tuple(path for path in candidates if path.is_file())


def parse_delegations_file(path: Path) -> tuple[dict[str, Any], ...]:
    """Parse one JSONL delegation file into bounded record dicts.

    Unparseable lines are skipped with a warning log (never raised): the
    trace is operational evidence, and a single corrupt line must not take
    the whole system-operations view down.
    """
    path = Path(path)
    try:
        if path.stat().st_size > _MAX_FILE_BYTES:
            _LOGGER.warning(
                "delegations file too large, truncating read: %s", path
            )
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        _LOGGER.warning("delegations file unreadable: %s (%s)", path, error)
        return ()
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
    return tuple(records)
