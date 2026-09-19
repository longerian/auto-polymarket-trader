"""#271: Polymarket competition string → warehouse canonical league.

Polymarket market metadata carries human-readable competition names
("Premier League", "Championship", ...) while lesson populations are
frozen against the football-data warehouse canonical codes
(``WAREHOUSE_LEAGUES``: eng.1/eng.2/ger.1/esp.1/ita.1/fra.1). Before
#271 the injection-side retrieval compared the raw candidate
``competition`` against the frozen code — so every lesson for a real
league silently missed whenever the market came in under its
human-readable name.

This module is a READ-SIDE normalizer ONLY:

- it is used by :func:`trader.lessons.injection.retrieve_lesson_context`
  to canonicalize the query (and, symmetrically, the frozen league
  code is idempotent under the same map);
- it NEVER rewrites a lesson's frozen ``population.league`` — the
  #215 freeze semantics and :func:`hypothesis_fingerprint` are
  untouched (codes map to themselves, so existing fingerprints and
  registry entries are byte-identical);
- unmappable competitions (cup ties, other leagues, typos) resolve to
  their own normalized string, which cannot equal any canonical code
  — preserving the pre-#271 clean-skip behavior (counted under
  ``excluded["league"]``, fail-open, never an error).
"""

from __future__ import annotations

import re

from trader.lessons.spec import WAREHOUSE_LEAGUES

#: Polymarket/common aliases → warehouse canonical codes. Keys are
#: lowercase; matched after whitespace collapsing. Every canonical
#: code maps to itself (idempotence for already-canonical values).
LEAGUE_ALIASES: dict[str, str] = {
    # — England —
    "eng.1": "eng.1",
    "premier league": "eng.1",
    "english premier league": "eng.1",
    "epl": "eng.1",
    "barclays premier league": "eng.1",
    "eng.2": "eng.2",
    "championship": "eng.2",
    "efl championship": "eng.2",
    "english championship": "eng.2",
    "english league championship": "eng.2",
    "sky bet championship": "eng.2",
    # — Germany —
    "ger.1": "ger.1",
    "bundesliga": "ger.1",
    "german bundesliga": "ger.1",
    "bundesliga (germany)": "ger.1",
    # — Spain —
    "esp.1": "esp.1",
    "la liga": "esp.1",
    "laliga": "esp.1",
    "spanish la liga": "esp.1",
    "laliga santander": "esp.1",
    "primera división": "esp.1",
    "primera division": "esp.1",
    # — Italy —
    "ita.1": "ita.1",
    "serie a": "ita.1",
    "italian serie a": "ita.1",
    "serie a (italy)": "ita.1",
    # — France —
    "fra.1": "fra.1",
    "ligue 1": "fra.1",
    "french ligue 1": "fra.1",
    "ligue 1 (france)": "fra.1",
    "ligue 1 uber eats": "fra.1",
}

#: Explicitly UNMAPPABLE competition families (documented, not
#: exhaustive): cup ties and non-warehouse leagues have no canonical
#: warehouse code, so their lessons cannot exist in the registry —
#: they resolve to a sentinel that matches nothing. Kept as a
#: classification constant for audits/tests, never used to raise.
UNMAPPABLE_COMPETITION_EXAMPLES: frozenset[str] = frozenset(
    {
        "uefa champions league",
        "uefa europa league",
        "fa cup",
        "efl cup",
        "carabao cup",
        "copa del rey",
        "coppa italia",
        "dfb pokal",
        "mls",
        "eredivisie",
        "primeira liga",
        "serie a (brazil)",
    }
)

_WHITESPACE = re.compile(r"\s+")

#: Parenthetical qualifier terms that may safely be stripped during
#: normalization (P3-1). DESIGN TRADE-OFF: the alternative —
#: stripping ANY parenthesized segment generically — would wrongly
#: map e.g. "Serie A (Brazil)" → "serie a" → ita.1 (a Brazilian
#: competition becoming Italian). So stripping is restricted to a
#: whitelist of England/Germany/Spain/Italy/France country &
#: nationality qualifiers, which can only ever confirm the base
#: name's own league family. Canonical codes contain no
#: parentheses at all, so the identity mapping is untouched by
#: construction (regression-tested below).
_PAREN_QUALIFIERS: frozenset[str] = frozenset(
    {
        "england",
        "english",
        "germany",
        "german",
        "spain",
        "spanish",
        "italy",
        "italian",
        "france",
        "french",
    }
)

_PAREN_SEGMENT = re.compile(r"\s*\(([^)]*)\)\s*")


def _key(competition: str) -> str:
    """Lowercase + collapsed-whitespace lookup key."""
    return _WHITESPACE.sub(" ", competition.strip().lower())


def _strip_qualified_parens(key: str) -> str:
    """Remove whitelisted country-qualifier paren segments from a key.

    Only segments whose content is in :data:`_PAREN_QUALIFIERS` are
    removed; any other parenthetical content keeps the key intact
    (see the design note on :data:`_PAREN_QUALIFIERS`).
    """

    def _drop(match: re.Match[str]) -> str:
        content = match.group(1).strip().lower()
        return "" if content in _PAREN_QUALIFIERS else match.group(0)

    return _WHITESPACE.sub(" ", _PAREN_SEGMENT.sub(_drop, key)).strip()


def canonical_league(competition: str | None) -> str | None:
    """Canonical warehouse code for a competition string, or None.

    - ``None`` in → ``None`` out (league-agnostic query, unchanged);
    - a known alias (case/whitespace-insensitive) → the canonical
      code; canonical codes themselves are included so the map is
      idempotent over frozen lesson populations;
    - anything else → ``None`` meaning "not mappable to a warehouse
      league" (callers keep the clean-skip behavior).
    """
    if competition is None:
        return None
    key = _key(competition)
    hit = LEAGUE_ALIASES.get(key)
    if hit is None:
        # P3-1: qualified variants like "Premier League (England)"
        # fall through to the paren-stripped lookup.
        hit = LEAGUE_ALIASES.get(_strip_qualified_parens(key))
    return hit


def resolve_league_query(competition: str | None) -> str | None:
    """The string the injection-side league match should compare on.

    A mappable competition resolves to its canonical code; an
    unmappable one resolves to its own normalized (lowercase,
    whitespace-collapsed) form — a string that can never equal a
    canonical warehouse code, so league-scoped lessons are cleanly
    excluded (counted under ``excluded["league"]``) exactly like
    pre-#271, while strategy-level lessons (``league is None``) keep
    matching. Never widens: an unmappable cup competition does NOT
    become a match-everything ``None`` query.
    """
    if competition is None:
        return None
    key = _key(competition)
    hit = LEAGUE_ALIASES.get(key)
    if hit is None:
        stripped = _strip_qualified_parens(key)
        if stripped != key:
            hit = LEAGUE_ALIASES.get(stripped)
    if hit is not None:
        return hit
    # Unmappable: keep the ORIGINAL key (parens intact) so the
    # fallback string stays distinct per competition and can never
    # equal a canonical code.
    return key


__all__ = [
    "LEAGUE_ALIASES",
    "UNMAPPABLE_COMPETITION_EXAMPLES",
    "canonical_league",
    "resolve_league_query",
]


def _self_check() -> None:
    """Import-time invariant: every alias maps into the warehouse set."""
    for code in LEAGUE_ALIASES.values():
        assert code in WAREHOUSE_LEAGUES, code


_self_check()
