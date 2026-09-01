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


def canonical_competition_id(
    country: str | None = None,
    tier: int | None = None,
    *,
    key: str | None = None,
) -> str:
    """Canonical, provider-neutral competition key.

    Two stable namespaces (PR #140 final review 5492028248, P0-7):

    - league namespace: ``<country>.<tier>`` (e.g. ``eng.1``) —
      ``country`` is an ISO-3166 alpha-3-ish mnemonic and ``tier``
      the 1-based division level;
    - non-league namespace: ``<key>`` for cup / international
      competitions that have no country+tier decomposition —
      ``ucl``, ``uel``, ``fifa`` (the production config scope).
      The key is a stable provider-neutral slug, NOT a provider id.

    The two forms are mutually exclusive; giving neither (identity
    cannot be represented) or both (ambiguous) fails closed.
    """
    if key is not None:
        if country is not None or tier is not None:
            raise ValueError(
                "specify exactly one form: league (country, tier) or "
                "non-league key, not both"
            )
        return normalize_name(key)
    if country is None or tier is None:
        raise ValueError(
            "competition identity requires either a league "
            "(country, tier) pair or a non-league key (e.g. ucl/uel/fifa)"
        )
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
    *,
    season: str,
    occurrence_key: str,
) -> str:
    """Deterministic fixture id for ONE match occurrence.

    Shape: ``fx-<comp>-<season>-<home>-vs-<away>[-<occurrence_key>]``.

    P0-5 (PR #140 R3 review): the pairing alone is NOT an occurrence
    identity — Premier League 2026/27 and 2027/28 both contain
    Arsenal vs Chelsea, and a pairing-only id would permanently merge
    them. The id therefore also carries:

    - ``season`` (required): the competition edition discriminator,
      stable across reschedules within the edition;
    - ``occurrence_key`` (REQUIRED, fail-closed — PR #140 final
      review 5492028248 P0-7): a stable fixture-instance key (round /
      stage / leg / fixture ordinal, e.g. ``md-7``, ``group-a-md-6``,
      ``r16-leg2``) distinguishing a repeated pairing WITHIN one
      edition (league double headers, UCL/UEL/FIFA group vs knockout
      rematches). Never derive it from kickoff. An adapter that
      cannot reliably resolve it must leave the identity unresolved —
      omitting it is a hard error, never a silent merge of two real
      matches onto one id.

    P0-3: the mutable kickoff instant is deliberately NOT part of the
    id — a reschedule never mints a new canonical occurrence. Kickoff
    lives in the point-in-time ``fixture_kickoff_revisions`` table,
    and provider fixture aliases bind different providers' ids for
    the same occurrence onto this one canonical id.
    """
    parts = [
        normalize_name(competition_id),
        normalize_name(season),
        normalize_name(home_team_id),
        "vs",
        normalize_name(away_team_id),
    ]
    if occurrence_key is None:
        raise ValueError(
            "occurrence_key is required (fail-closed): every canonical "
            "fixture must carry a stable provider-neutral occurrence "
            "discriminator; leave identity unresolved rather than merge"
        )
    parts.append(normalize_name(occurrence_key))
    return f"fx-{'-'.join(parts)}"


__all__ = [
    "canonical_competition_id",
    "canonical_fixture_id",
    "canonical_team_id",
    "normalize_name",
]
