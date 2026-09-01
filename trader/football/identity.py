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
    home_team_id: str,
    away_team_id: str,
) -> str:
    """Deterministic fixture id: ``fx-<comp>-<home>-vs-<away>``.

    P0-3 (PR #140 review): the canonical identity is derived ONLY from
    stable pairing attributes (competition, home, away). The kickoff
    instant is deliberately NOT part of the id — football matches get
    postponed / moved across days as a normal dynamic fact, and a
    reschedule must never mint a new canonical identity. Kickoff lives
    in the point-in-time ``fixture_kickoff_revisions`` table instead.
    """
    return (
        f"fx-{normalize_name(competition_id)}"
        f"-{normalize_name(home_team_id)}-vs-{normalize_name(away_team_id)}"
    )


__all__ = [
    "canonical_competition_id",
    "canonical_fixture_id",
    "canonical_team_id",
    "normalize_name",
]
