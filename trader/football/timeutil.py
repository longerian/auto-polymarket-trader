"""Canonical time handling for the football warehouse (PR #140 P0-1).

All PIT comparisons must happen on timezone-aware instants normalized
to a single canonical UTC rendering — never on arbitrary ISO strings
(lexicographic order of mixed-offset ISO strings does not match real
chronological order, which would let post-cutoff facts slip through a
string-compare boundary).
"""

from __future__ import annotations

from datetime import datetime, timezone


def canonical_utc(timestamp: str) -> str:
    """Normalize an ISO-8601 timestamp to canonical UTC.

    Rules (P0-1 hard requirements):

    - input must be timezone-aware — naive timestamps are rejected
      (an unknown-offset instant has no point-in-time meaning);
    - the instant is converted to UTC and rendered as
      ``YYYY-MM-DDTHH:MM:SS[.ffffff]+00:00`` so that BOTH string
      ordering and datetime ordering agree on the stored form.

    The warehouse stores only canonical forms; the Pydantic contract
    applies the same normalizer to every timestamp field, so SQL and
    validator share one time semantics.
    """
    dt = datetime.fromisoformat(timestamp)
    if dt.tzinfo is None or dt.tzinfo.utcoffset(dt) is None:
        raise ValueError(
            f"timestamp {timestamp!r} must be timezone-aware "
            "(point-in-time boundaries need an absolute instant)"
        )
    dt = dt.astimezone(timezone.utc)
    base = dt.strftime("%Y-%m-%dT%H:%M:%S")
    if dt.microsecond:
        base += f".{dt.microsecond:06d}"
    return base + "+00:00"


def to_utc(timestamp: str) -> datetime:
    """Parse a (canonical) timestamp into an aware UTC datetime."""
    return datetime.fromisoformat(timestamp).astimezone(timezone.utc)


__all__ = ["canonical_utc", "to_utc"]
