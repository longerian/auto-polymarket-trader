"""Reusable curated football team-alias table (issue #126).

Shared name-normalization + curated equivalence groups powering BOTH:

- ``scripts/api_football_alias_coldstart.py`` (issue #126 Phase C —
  provider-name → canonical-team matching for alias cold-start);
- ``trader.football.research_wiring.resolve_fixture_for_candidate``
  (issue #126 Phase D — Polymarket display-name → warehouse canonical
  team id resolution for the T-24 feature snapshot).

Matching contract (unchanged from the Phase C cold-start tooling):
deterministic ONLY — 100 iff two names normalize equal or share a
curated alias group; anything else scores 0. NO fuzzy/substring
matching, ever. Resolution stays fail-closed: unmatched ⇒
``LookupError``, ambiguous (two canonical teams in one group) ⇒
``ValueError``; the caller never receives a silent guess.

ALIAS_GROUPS is add-only: NEVER remove a variant once a cold-start
run has written aliases derived from it (or a T-24 snapshot has
resolved a fixture through it).
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

#: Non-decomposable Latin letters (no NFKD combining form) folded to
#: ASCII so real ESPN display names (``F.C. København``, ``Bodø/Glimt``)
#: normalize into the same key space as the curated ASCII variants
#: (issue #443 review P2). Deterministic + applied to BOTH sides of
#: every comparison, so existing equal-name matches are unaffected.
_ASCII_FOLD: dict[int, str] = str.maketrans(
    {
        "ø": "o",
        "Ø": "o",
        "æ": "ae",
        "Æ": "ae",
        "đ": "d",
        "Đ": "d",
        "ł": "l",
        "Ł": "l",
        "þ": "th",
        "Þ": "th",
        "ß": "ss",
        "œ": "oe",
        "Œ": "oe",
    }
)


def normalize_name(name: str) -> str:
    """lowercase, strip accents/diacritics/punctuation, collapse ws."""
    text = unicodedata.normalize("NFKD", name or "").translate(_ASCII_FOLD)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    # keep alphanumerics + spaces; drop punctuation (F.C., C.F., dots)
    text = "".join(ch if ch.isalnum() or ch == " " else " " for ch in text)
    return " ".join(text.split())


#: Curated equivalence groups: every normalized variant in a group
#: aliases to the same team. Add-only; NEVER remove a variant once a
#: cold-start run has written aliases derived from it.
ALIAS_GROUPS: tuple[frozenset[str], ...] = (
    # -- England ------------------------------------------------------------
    frozenset({"manchester united", "man utd", "man united",
               "manchester utd", "manchester united fc"}),
    frozenset({"manchester city", "man city", "manchester city fc"}),
    frozenset({"newcastle united", "newcastle", "newcastle utd",
               "newcastle united fc"}),
    frozenset({"tottenham hotspur", "tottenham", "spurs",
               "tottenham hotspur fc"}),
    frozenset({"wolverhampton wanderers", "wolves",
               "wolverhampton"}),
    frozenset({"brighton and hove albion", "brighton",
               "brighton hove albion", "brighton and hove albion fc",
               "brighton hove albion fc"}),
    frozenset({"west ham united", "west ham"}),
    frozenset({"leicester city", "leicester"}),
    frozenset({"arsenal fc", "arsenal"}),
    frozenset({"chelsea fc", "chelsea"}),
    frozenset({"liverpool fc", "liverpool"}),
    frozenset({"fulham fc", "fulham"}),
    frozenset({"crystal palace fc", "crystal palace"}),
    frozenset({"ipswich town fc", "ipswich town", "ipswich"}),
    frozenset({"aston villa fc", "aston villa"}),
    # issue #281 PR-A (G3, add-only): variants observed in production
    # T-24 candidates that resolve to EXISTING warehouse teams but
    # previously fell through to team_unresolved.
    frozenset({"everton", "everton fc"}),
    frozenset({"bournemouth", "afc bournemouth"}),
    frozenset({"brentford", "brentford fc"}),
    frozenset({"leeds", "leeds united", "leeds united fc"}),
    frozenset({"sunderland afc", "sunderland"}),
    frozenset({"hull city afc", "hull city", "hull"}),
    frozenset({"coventry city fc", "coventry city", "coventry"}),
    frozenset({"nottingham forest", "nottingham",
               "nott m forest", "nottm forest",
               "nottingham forest fc"}),
    # -- Italy ----------------------------------------------------------------
    frozenset({"internazionale", "inter", "inter milan",
               "fc internazionale milano"}),
    frozenset({"ac milan", "milan"}),
    frozenset({"as roma", "roma"}),
    frozenset({"ss lazio", "lazio"}),
    frozenset({"atalanta bc", "atalanta"}),
    frozenset({"hellas verona", "verona"}),
    frozenset({"juventus", "juve", "juventus fc"}),
    frozenset({"ssc napoli", "napoli"}),
    frozenset({"bologna fc 1909", "bologna fc", "bologna"}),
    frozenset({"ac monza", "monza"}),
    # issue #281 PR-A (G3, add-only): Italy variants observed in
    # production candidates (warehouse teams that lacked a group).
    frozenset({"fiorentina", "acf fiorentina"}),
    frozenset({"como", "como 1907"}),
    frozenset({"genoa", "genoa cfc"}),
    frozenset({"torino", "torino fc"}),
    frozenset({"udinese", "udinese calcio"}),
    frozenset({"venezia", "venezia fc"}),
    frozenset({"frosinone", "frosinone calcio"}),
    frozenset({"parma", "parma calcio 1913"}),
    frozenset({"us lecce", "lecce"}),
    frozenset({"us sassuolo calcio", "sassuolo calcio", "sassuolo"}),
    # -- France ---------------------------------------------------------------
    frozenset({"paris saint germain", "psg", "paris sg",
               "paris saint germain fc"}),
    frozenset({"olympique lyonnais", "lyon"}),
    frozenset({"olympique de marseille", "olympique marseille",
               "marseille"}),
    frozenset({"as monaco", "monaco", "as monaco fc"}),
    frozenset({"lille osc", "lille"}),
    frozenset({"rc lens", "lens", "racing club de lens"}),
    frozenset({"stade rennais fc", "rennes", "stade rennais fc 1901"}),
    # issue #281 PR-A (G3, add-only): France variants observed in
    # production candidates (warehouse teams that lacked a group).
    frozenset({"auxerre", "aj auxerre"}),
    frozenset({"lorient", "fc lorient"}),
    frozenset({"le havre", "le havre ac"}),
    frozenset({"angers", "angers sco"}),
    frozenset({"nice", "ogc nice"}),
    frozenset({"toulouse", "toulouse fc"}),
    frozenset({"stade brestois 29", "stade brestois", "brest"}),
    frozenset({"saint etienne", "st etienne",
               "as saint etienne"}),
    frozenset({"fc nantes", "nantes"}),
    frozenset({"stade de reims", "reims"}),
    frozenset({"rc strasbourg alsace", "rc strasbourg", "strasbourg"}),
    frozenset({"es troyes ac", "troyes"}),
    frozenset({"le mans fc", "le mans"}),
    # -- Germany ----------------------------------------------------------------
    frozenset({"borussia dortmund", "dortmund",
               "bv borussia dortmund", "bv borussia 09 dortmund"}),
    frozenset({"sc freiburg", "freiburg"}),
    frozenset({"vfl wolfsburg", "wolfsburg"}),
    frozenset({"fsv mainz 05", "mainz 05", "mainz",
               "1 fsv mainz 05"}),
    frozenset({"1899 hoffenheim", "tsg hoffenheim", "hoffenheim",
               "tsg 1899 hoffenheim"}),
    frozenset({"fc augsburg", "augsburg"}),
    frozenset({"vfl bochum", "bochum"}),
    frozenset({"1 fc heidenheim", "fc heidenheim", "heidenheim"}),
    frozenset({"fc st pauli", "st pauli"}),
    frozenset({"sv elversberg", "elversberg", "sv 07 elversberg"}),
    frozenset({"hamburger sv", "hamburg", "hamburger"}),
    frozenset({"sc paderborn 07", "sc paderborn", "paderborn"}),
    frozenset({"borussia monchengladbach", "monchengladbach",
               "gladbach", "m gladbach", "mgladbach"}),
    frozenset({"bayer 04 leverkusen", "bayer leverkusen",
               "leverkusen"}),
    frozenset({"eintracht frankfurt", "frankfurt",
               "ein frankfurt", "e frankfurt"}),
    frozenset({"fc bayern munchen", "bayern munchen", "bayern",
               "bayern munich"}),
    frozenset({"rb leipzig", "leipzig"}),
    frozenset({"vfb stuttgart", "stuttgart"}),
    frozenset({"sv werder bremen", "werder bremen", "bremen"}),
    frozenset({"fc schalke 04", "schalke 04", "schalke"}),
    frozenset({"hertha bsc", "hertha berlin", "hertha"}),
    frozenset({"1 fc koln", "koln", "fc koln"}),
    # issue #281 PR-A (G3, add-only): Germany variant observed in a
    # production candidate (warehouse team lacked a group).
    frozenset({"union berlin", "1 fc union berlin"}),
    # -- Spain ----------------------------------------------------------------
    frozenset({"real madrid", "madrid", "real madrid cf"}),
    frozenset({"atletico de madrid", "atletico madrid",
               "atletico", "ath madrid", "club atletico de madrid"}),
    frozenset({"athletic club", "athletic bilbao", "athletic",
               "ath bilbao"}),
    frozenset({"real betis balompie", "real betis", "betis"}),
    frozenset({"rcd espanyol", "espanyol", "espanol",
               "rcd espanyol de barcelona"}),
    frozenset({"celta de vigo", "celta vigo", "celta",
               "rc celta de vigo"}),
    frozenset({"rayo vallecano", "rayo", "vallecano",
               "rayo vallecano de madrid"}),
    frozenset({"ud las palmas", "las palmas"}),
    frozenset({"real sociedad", "sociedad",
               "real sociedad de futbol"}),
    frozenset({"valencia cf", "valencia"}),
    frozenset({"villarreal cf", "villarreal", "villareal"}),
    frozenset({"sevilla fc", "sevilla"}),
    frozenset({"girona fc", "girona"}),
    frozenset({"getafe cf", "getafe"}),
    frozenset({"ca osasuna", "osasuna"}),
    frozenset({"rd mallorca", "mallorca"}),
    frozenset({"deportivo alaves", "alaves"}),
    frozenset({"deportivo la coruna", "deportivo", "la coruna",
               "deportivo de la coruna", "rc deportivo a coruna"}),
    frozenset({"cagliari calcio", "cagliari"}),
    frozenset({"malaga cf", "malaga"}),
    frozenset({"levante ud", "levante"}),
    frozenset({"elche cf", "elche"}),
    frozenset({"fc barcelona", "barcelona"}),
    frozenset({"sporting gijon", "sporting de gijon", "sp gijon"}),
    # -- Euro cups UCL/UEL (issue #443: warehouse 补源, add-only). ----
    # Variants for non-five-league euro participants: market display
    # names / official club names / common English variants. Every
    # group is disjoint with all variants above (import-time guard).
    frozenset({"slavia prague", "slavia praha", "sk slavia praha"}),
    frozenset({"sabah fk", "sabah"}),
    frozenset({"psv eindhoven", "psv", "psv philips"}),
    frozenset({"fc porto", "porto", "futebol clube do porto"}),
    # NOTE (issue #443 review P1): deliberately NO bare {"aek"},
    # {"dinamo"}, {"maccabi"}, {"sporting"} variants — each name is
    # ambiguous inside the ESPN euro scope itself (AEK Athens vs
    # AEK Larnaca; GNK Dinamo Zagreb vs Dinamo Kyiv/Bucharest/Minsk;
    # Maccabi Tel Aviv vs Haifa; Sporting CP vs Sporting Gijon etc.).
    # A bare-name market string must stay team_unresolved (fail-
    # closed), never a persisted silent wrong-club binding.
    frozenset({"aek athens", "aek fc", "aek athens fc"}),
    frozenset({"bodo glimt", "fk bodo glimt", "bodoe glimt",
               "bodo/glimt"}),
    frozenset({"fenerbahce", "fenerbahce sk", "fenerbahce as"}),
    frozenset({"slovan bratislava", "sk slovan bratislava"}),
    frozenset({"galatasaray", "galatasaray sk"}),
    frozenset({"celtic", "celtic fc", "the celts"}),
    frozenset({"shakhtar donetsk", "fc shakhtar donetsk"}),
    frozenset({"gnk dinamo zagreb", "dinamo zagreb", "gnk dinamo",
               "dinamo zagreb fc"}),
    frozenset({"fc red bull salzburg", "red bull salzburg", "salzburg",
               "rb salzburg"}),
    frozenset({"sl benfica", "benfica"}),
    frozenset({"sporting cp", "sporting clube de portugal",
               "sporting lisbon", "sporting clube portugal"}),
    frozenset({"club brugge", "brugge", "club brugge kv"}),
    frozenset({"feyenoord", "feyenoord rotterdam"}),
    frozenset({"afc ajax", "ajax", "ajax amsterdam"}),
    frozenset({"olympiacos", "olympiacos fc", "olympiakos"}),
    frozenset({"ferencvaros", "ferencvarosi tc", "fradi"}),
    frozenset({"bsc young boys", "young boys", "bsc young boys bern"}),
    frozenset({"fc basel", "basel"}),
    frozenset({"fc kobenhavn", "f c kobenhavn", "fc copenhagen",
               "copenhagen", "kobenhavn"}),
    frozenset({"maccabi tel aviv", "maccabi tel aviv fc"}),
    frozenset({"fk qarabag", "qarabag", "qarabag fk"}),
    frozenset({"fc astana", "astana"}),
    frozenset({"fk zalgiris", "zalgiris"}),
)

_ALIAS_INDEX: dict[str, frozenset[str]] = {}
for _group in ALIAS_GROUPS:
    for _variant in _group:
        _ALIAS_INDEX.setdefault(_variant, _group)

# P2-1 fail-fast: groups must be pairwise disjoint. Two groups
# sharing a variant would silently split one club's equivalence set
# (setdefault keeps only the first group), degrading matches into
# review for no visible reason. Static table -- validate at import so
# any future overlap edit crashes loudly (tests and CLI alike)
# instead of misbehaving.
_seen_variants: dict[str, int] = {}
for _i, _group in enumerate(ALIAS_GROUPS):
    for _variant in _group:
        if _variant in _seen_variants:
            raise RuntimeError(
                f"ALIAS_GROUPS overlap on {_variant!r} "
                f"(groups #{_seen_variants[_variant]} and #{_i}); "
                "merge them into one group"
            )
        _seen_variants[_variant] = _i


def alias_key(name: str) -> str | None:
    """Canonical equivalence-group key for a normalized name, if any."""
    group = _ALIAS_INDEX.get(normalize_name(name))
    return min(group) if group else None


@dataclass
class TeamCandidate:
    canonical_team_id: str
    name: str
    score: int  # 100 == at/above the auto bar


def _score_match(provider_name: str, canonical_name: str) -> int:
    """Deterministic score: 100 iff names normalize equal OR share a
    curated alias group; anything else is 0 (below the auto bar — we
    deliberately do NOT auto-write fuzzy/substring matches)."""
    pn, cn = normalize_name(provider_name), normalize_name(canonical_name)
    if not pn or not cn:
        return 0
    if pn == cn:
        return 100
    pa, ca = alias_key(pn), alias_key(cn)
    if pa is not None and pa == ca:
        return 100
    return 0


def match_team(
    provider_name: str, canonical_teams: list[tuple[str, str]]
) -> tuple[str | None, list[TeamCandidate]]:
    """Return (auto-writable canonical id or None, top candidates).

    Auto bar: exactly ONE canonical team scores 100. Ties at 100 are
    ambiguity; zero 100s ⇒ unmatched. Both return ``None`` — never a
    silent guess; the caller routes both to the review report.
    """
    scored = [
        TeamCandidate(cid, cname, _score_match(provider_name, cname))
        for cid, cname in canonical_teams
        if _score_match(provider_name, cname) > 0
    ]
    top = [c for c in scored if c.score == 100]
    if len(top) == 1:
        return top[0].canonical_team_id, scored
    return None, scored


def resolve_display_team(
    display_name: str,
    canonical_teams: list[tuple[str, str]],
) -> str:
    """Resolve ONE display name to a warehouse canonical team id.

    Fail-closed mirror of :func:`match_team` for runtime resolution
    (raises instead of returning ``None``):

    - exactly one canonical team scores 100 → its id;
    - zero matches → ``LookupError`` (unresolved);
    - multiple distinct matches → ``ValueError`` (ambiguous — never
      silently pick one).

    ``canonical_teams`` is a list of ``(canonical_team_id, name)``
    pairs as read from the warehouse ``teams`` table via the
    :class:`~trader.football.warehouse.FootballWarehouse` connection.
    """
    matched = {
        cid
        for cid, cname in canonical_teams
        if _score_match(display_name, cname) == 100
    }
    if len(matched) == 1:
        return next(iter(matched))
    if matched:
        raise ValueError(
            f"team_ambiguous: display name {display_name!r} matches "
            f"{len(matched)} canonical teams: {sorted(matched)}"
        )
    raise LookupError(
        f"team_unresolved: no canonical team matches {display_name!r}"
    )


__all__ = [
    "ALIAS_GROUPS",
    "TeamCandidate",
    "_score_match",
    "alias_key",
    "match_team",
    "normalize_name",
    "resolve_display_team",
]
