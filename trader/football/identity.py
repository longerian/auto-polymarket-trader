"""Canonical football identity (issue #126 Phase A / #138 Stage 2).

Identity is **derived deterministically from stable public attributes**
(canonical competition key, kickoff UTC date, canonical team slugs),
never from provider-internal row ids — those live in the provider
alias mapping (see ``trader.football.warehouse``).

A canonical fixture id therefore answers "which match" without any
provider, and the same match fetched from Football-Data.co.uk and
API-Football maps onto ONE ``canonical_fixture_id``.
"""

from __future__ import annotations

import re
import unicodedata

_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_DASHES = re.compile(r"-{2,}")


def normalize_name(name: str) -> str:
    """Lowercase, de-accented, dash-collapsed slug of a display name."""
    if not name or not name.strip():
        raise ValueError("name must be a non-empty string")
    decomposed = unicodedata.normalize("NFKD", name.strip().lower())
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    slug = _DASHES.sub("-", _NON_ALNUM.sub("-", ascii_only)).strip("-")
    if not slug:
        raise ValueError(f"name {name!r} has no alphanumeric content")
    return slug


def canonical_competition_id(country: str, tier: int) -> str:
    """Canonical competition key, e.g. ``eng.1`` (issue #126 §identity).

    ``country`` is an ISO-3166 alpha-3-ish mnemonic (``eng``, ``esp``,
    ...); ``tier`` is the 1-based division level (1 = top flight).
    """
    if tier < 1:
        raise ValueError("tier must be >= 1")
    return f"{normalize_name(country)}.{tier}"


def canonical_team_id(name: str) -> str:
    """Canonical team id, e.g. ``arsenal`` / ``manchester-united``."""
    return normalize_name(name)


def canonical_fixture_id(
    competition_id: str,
    kickoff_utc_date: str,
    home_team_id: str,
    away_team_id: str,
) -> str:
    """Deterministic fixture id: ``fx-<comp>-<YYYYMMDD>-<home>-vs-<away>``.

    ``kickoff_utc_date`` must be the kickoff instant's UTC calendar date
    (``YYYY-MM-DD``), so late-evening local kickoffs never split
    identity across timezones.
    """
    import re as _re

    if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", kickoff_utc_date):
        raise ValueError(
            f"kickoff_utc_date must be YYYY-MM-DD, got {kickoff_utc_date!r}"
        )
    date = kickoff_utc_date.replace("-", "")
    return (
        f"fx-{normalize_name(competition_id)}-{date}"
        f"-{normalize_name(home_team_id)}-vs-{normalize_name(away_team_id)}"
    )


__all__ = [
    "canonical_competition_id",
    "canonical_fixture_id",
    "canonical_team_id",
    "normalize_name",
]
