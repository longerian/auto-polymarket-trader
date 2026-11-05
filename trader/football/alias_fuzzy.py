"""#427: token-fuzzy team-name resolution fallback (satdata-lab port).

Production port of the wt-satdata-lab entity-resolution module
(branch ``agent/satdata-lab``, commits 399073a/df59698, #422 backtest
input) that lifted warehouse team-name matching from 34% to 100% on
the settled T-24 golden set (96/96 distinct names, 10/10 spot-checked).

Contract change vs. the pre-#427 resolver
(``trader.football.research_wiring._resolve_canonical_team_id``):

- tiers 1-2 (naive slug, curated alias groups) are UNCHANGED and stay
  the first attempt — every name that resolved before still resolves
  the same way, byte-for-byte;
- NEW tier 3: the auditable ``MANUAL_OVERRIDES`` errata table (market
  display name → warehouse ``teams.name``), the 16 lab-verified
  corrections;
- NEW tier 4: deterministic token-fuzzy matching (stopword-stripped
  token overlap ≥ 0.5 with a clear full-string separation margin).

This tiered fuzzy fallback is the explicit #427 user ruling that
closes the ``feature_snapshot build_failed:fixture_unresolved`` root
cause (entity resolution). It is still fail-closed: no candidate
above threshold ⇒ ``LookupError``; two warehouse teams tying inside
the ambiguity margin ⇒ ``ValueError`` — the caller never receives a
silent guess.

Deterministic: pure functions of (display_name, teams) — no RNG, no
network, no clock. Same inputs ⇒ same output.
"""

from __future__ import annotations

import difflib
import re
import unicodedata

#: Market league code (trader.db ``markets.league`` /
#: DailyCandidate.competition) → warehouse ``competition_id``.
#: Case-insensitive lookup (normalize with :func:`market_competition_id`).
LEAGUE_TO_COMP: dict[str, str] = {
    "epl": "eng.1",
    "eng.1": "eng.1",
    "lal": "esp.1",
    "la_liga": "esp.1",
    "esp.1": "esp.1",
    "bun": "ger.1",
    "bundesliga": "ger.1",
    "ger.1": "ger.1",
    "sea": "ita.1",
    "serie_a": "ita.1",
    "ita.1": "ita.1",
    "fl1": "fra.1",
    "ligue_1": "fra.1",
    "fra.1": "fra.1",
    # -- euro cups (issue #443: UCL/UEL warehouse 补源) ---------------
    "ucl": "ucl",
    "champions_league": "ucl",
    "champions league": "ucl",
    "uefa champions league": "ucl",
    "uefa.champions": "ucl",
    "uel": "uel",
    "europa_league": "uel",
    "europa league": "uel",
    "uefa europa league": "uel",
    "uefa.europa": "uel",
}

#: Whitespace-tolerant lookup: market competition strings arrive in
#: many shapes ("UCL", "Uefa Champions League", "champions_league");
#: underscores and repeated spaces collapse before the table lookup
#: so every key above matches its spaced/underscored siblings too.
_LEAGUE_KEY_RE = re.compile(r"[\s_]+")


#: Precomputed whitespace/underscore-collapsed lookup table (issue
#: #443 review P3: module-level constant, not first-call function
#: attribute state).
_LEAGUE_LOOKUP_INDEX: dict[str, str] = {
    _LEAGUE_KEY_RE.sub(" ", key).strip(): value
    for key, value in LEAGUE_TO_COMP.items()
}


def _league_lookup(competition: str) -> str | None:
    """Whitespace/underscore-tolerant LEAGUE_TO_COMP lookup (both
    the query AND every key collapse through the same normalizer,
    so ``la_liga`` ≡ ``la liga`` ≡ ``la  liga`` all resolve)."""
    normalized = _LEAGUE_KEY_RE.sub(" ", competition.strip().lower()).strip()
    if not normalized:
        return None
    return _LEAGUE_LOOKUP_INDEX.get(normalized)

#: Tokens that carry no team identity (club-legal suffixes etc.).
STOPWORDS: frozenset[str] = frozenset(
    {
        "fc", "cf", "sc", "afc", "ac", "as", "ss", "cd", "club", "de",
        "the", "fbc", "if", "sk", "sv", "nk", "vfl", "vfb", "tsv",
        "calcio", "cp", "ud", "sad", "sa", "bc", "rcd", "us", "aj",
        "sco", "ssd", "real", "city", "united", "town", "albion",
    }
)

#: Minimum token-overlap ratio for a fuzzy candidate (lab-calibrated:
#: 100% golden-set match with 0 false positives at 0.5).
FUZZY_MIN_TOKEN_RATIO = 0.5

#: Full-string similarity separation required when two warehouse
#: teams both clear the token threshold (lab ambiguity rule).
FUZZY_AMBIGUITY_MARGIN = 0.05

#: Auditable errata table (#422 lab curation, 2026-10-16, spot-checked
#: against the warehouse ``teams`` table): market display name →
#: warehouse ``teams.name`` (same competition). Add-only; never remove
#: an entry that a production snapshot has resolved through.
MANUAL_OVERRIDES: dict[str, str] = {
    "BV Borussia 09 Dortmund": "Dortmund",
    "Sport Lisboa e Benfica": "Benfica",
    "Stade Rennais FC 1901": "Rennes",
    "Real Racing Club": "Santander",
    "RC Strasbourg Alsace": "Strasbourg",
    "Paris Saint-Germain FC": "Paris SG",
    "Borussia Mönchengladbach": "M'gladbach",
    "Brighton & Hove Albion FC": "Brighton",
    "Rayo Vallecano de Madrid": "Vallecano",
    "RC Celta de Vigo": "Celta",
    "RC Deportivo A Coruña": "La Coruna",
    "RCD Espanyol de Barcelona": "Espanol",
    "Athletic Club": "Ath Bilbao",
    "Manchester City FC": "Man City",
    "Manchester United FC": "Man United",
    "FC Internazionale Milano": "Inter",
    "AC Milan": "Milan",
}


def market_competition_id(competition: str | None) -> str | None:
    """Market competition/league code → warehouse competition id.

    ``None``/unknown ⇒ ``None`` (fuzzy resolution then runs unscoped —
    still fail-closed on ambiguity). Case/underscore tolerant.
    """
    if not competition:
        return None
    return _league_lookup(competition)


def normalize_tokens(name: str) -> list[str]:
    """Stopword-stripped ASCII identity tokens (lab :func:`norm`)."""
    text = unicodedata.normalize("NFKD", name or "").encode(
        "ascii", "ignore"
    ).decode()
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]", " ", text)
    tokens = [
        t for t in text.split() if t not in STOPWORDS and not t.isdigit()
    ]
    return tokens or text.split()


def _token_match(a: str, b: str) -> bool:
    if a == b:
        return True
    if (
        len(a) >= 3
        and len(b) >= 3
        and (a.startswith(b) or b.startswith(a))
    ):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def score_pair(market_name: str, warehouse_name: str) -> tuple[float, float]:
    """(token_overlap_ratio, full_string_similarity) — higher is better."""
    market_tokens = normalize_tokens(market_name)
    warehouse_tokens = normalize_tokens(warehouse_name)
    if not market_tokens or not warehouse_tokens:
        return (0.0, 0.0)
    used: set[int] = set()
    pairs = 0
    for token in market_tokens:
        for i, other in enumerate(warehouse_tokens):
            if i not in used and _token_match(token, other):
                used.add(i)
                pairs += 1
                break
    ratio = pairs / max(len(market_tokens), len(warehouse_tokens))
    full = difflib.SequenceMatcher(
        None,
        " ".join(sorted(market_tokens)),
        " ".join(sorted(warehouse_tokens)),
    ).ratio()
    return (ratio, full)


def resolve_team_fuzzy(
    display_name: str,
    teams: list[tuple[str, str]],
    *,
    competition_id: str | None = None,
) -> tuple[str, str, str]:
    """Resolve one market display name → warehouse canonical team id.

    Fallback tiers 3-4 of the #427 resolver (curated overrides first,
    then token-fuzzy). ``teams`` is ``(canonical_team_id, name)``;
    pass only the candidate's competition's teams when the market
    league is mappable (production callers scope via
    :func:`market_competition_id`).

    Returns ``(canonical_team_id, warehouse_name, method)`` where
    method ∈ {"manual", "exact", "token_fuzzy"} — the method is
    persisted on resolution paths so audits can segment override vs
    fuzzy cohorts.

    Fail-closed:

    - ``LookupError`` — no candidate clears the token threshold
      (unresolved, never a silent guess);
    - ``ValueError`` — two warehouse teams tie inside the ambiguity
      margin (never silently pick one).
    """
    # tier 3: auditable manual overrides (exact display-name match)
    if display_name in MANUAL_OVERRIDES:
        target = MANUAL_OVERRIDES[display_name]
        matches = [(tid, tname) for tid, tname in teams if tname == target]
        if len(matches) == 1:
            return matches[0][0], matches[0][1], "manual"
        if len(matches) > 1:
            raise ValueError(
                f"team_ambiguous: manual override target {target!r} "
                f"matches {len(matches)} warehouse teams"
            )
        raise LookupError(
            f"team_unresolved: manual override target {target!r} "
            f"not present in the warehouse team set"
        )
    # tier 4: token-fuzzy (deterministic ranking)
    if not teams:
        raise LookupError(
            f"team_unresolved: empty warehouse team set for {display_name!r}"
        )
    ranked = sorted(
        (
            (score_pair(display_name, tname), tid, tname)
            for tid, tname in teams
        ),
        key=lambda item: (item[0][0], item[0][1], item[1]),
        reverse=True,
    )
    best = ranked[0]
    if best[0][0] < FUZZY_MIN_TOKEN_RATIO:
        raise LookupError(
            f"team_unresolved: no warehouse team clears the "
            f"{FUZZY_MIN_TOKEN_RATIO} token threshold for {display_name!r}"
        )
    method = "exact" if best[0][0] == 1.0 else "token_fuzzy"
    if len(ranked) > 1:
        second = ranked[1]
        if (
            second[0][0] >= FUZZY_MIN_TOKEN_RATIO
            and best[0][1] - second[0][1] < FUZZY_AMBIGUITY_MARGIN
        ):
            # #429 review P3-1: the ambiguity rule is separation-based
            # — best minus second full-string ratio < margin — with NO
            # token-ratio equality precondition (the old `== best`
            # guard only fired on exact token ties, letting a 0.75-vs-
            # 0.75-style near-tie through whenever the token counts
            # happened to differ by one pair).
            raise ValueError(
                f"team_ambiguous: {display_name!r} ties "
                f"{best[2]!r} and {second[2]!r} "
                f"(competition={competition_id!r})"
            )
    return best[1], best[2], method


__all__ = [
    "FUZZY_AMBIGUITY_MARGIN",
    "FUZZY_MIN_TOKEN_RATIO",
    "LEAGUE_TO_COMP",
    "MANUAL_OVERRIDES",
    "STOPWORDS",
    "market_competition_id",
    "normalize_tokens",
    "resolve_team_fuzzy",
    "score_pair",
]
