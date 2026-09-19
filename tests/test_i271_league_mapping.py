"""Issue #271: competition → canonical league mapping for lesson injection.

Polymarket competition strings ("Premier League", "Championship", ...)
must resolve to warehouse canonical codes (eng.1/eng.2/ger.1/esp.1/
ita.1/fra.1) on the INJECTION READ SIDE only, so lessons frozen
against warehouse populations can still hit markets named in
human-readable form. Registration-side frozen ``population.league``
is untouched; unmappable competitions keep the pre-#271 clean-skip
behavior (excluded count, fail-open, never an error, never a
match-everything widening).
"""

from __future__ import annotations

from pathlib import Path

from trader.lessons.injection import retrieve_lesson_context
from trader.lessons.league_mapping import (
    LEAGUE_ALIASES,
    UNMAPPABLE_COMPETITION_EXAMPLES,
    canonical_league,
    resolve_league_query,
)
from trader.lessons.registry import LessonRegistry
from trader.lessons.spec import (
    WAREHOUSE_LEAGUES,
    Comparator,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
)

NOW = "2026-09-18T00:00:00+00:00"


def _lesson(
    lesson_id: str,
    *,
    league: str | None = None,
    statement: str = "draw rate above peers",
) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement=statement,
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(league=league),
            metric="draw_rate",
            comparator=Comparator(type="constant", value=0.25),
            direction="greater",
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def _registry(tmp_path: Path, *lessons: Lesson) -> Path:
    root = tmp_path / "lesson-registry"
    registry = LessonRegistry(root)
    for lesson in lessons:
        registry.create_lesson(lesson)
    return root


# ── pure mapping unit ────────────────────────────────────────────────────


def test_alias_table_maps_into_warehouse_set_only() -> None:
    for code in LEAGUE_ALIASES.values():
        assert code in WAREHOUSE_LEAGUES


def test_canonical_league_maps_common_polymarket_names() -> None:
    assert canonical_league("Premier League") == "eng.1"
    assert canonical_league("Championship") == "eng.2"
    assert canonical_league("Bundesliga") == "ger.1"
    assert canonical_league("La Liga") == "esp.1"
    assert canonical_league("Serie A") == "ita.1"
    assert canonical_league("Ligue 1") == "fra.1"


def test_canonical_league_is_case_and_whitespace_insensitive() -> None:
    assert canonical_league("  PREMIER   LEAGUE ") == "eng.1"
    assert canonical_league("premier league") == "eng.1"
    assert canonical_league("ePl".lower()) == "eng.1"


def test_canonical_league_is_idempotent_over_canonical_codes() -> None:
    for code in WAREHOUSE_LEAGUES:
        assert canonical_league(code) == code


def test_unmappable_competitions_resolve_to_none() -> None:
    for competition in UNMAPPABLE_COMPETITION_EXAMPLES:
        assert canonical_league(competition) is None
        # resolve NEVER widens to a match-everything query: it keeps
        # a normalized non-canonical string that cannot equal any
        # warehouse code.
        resolved = resolve_league_query(competition)
        assert resolved is not None
        assert resolved not in WAREHOUSE_LEAGUES


def test_resolve_none_stays_none() -> None:
    assert resolve_league_query(None) is None
    assert canonical_league(None) is None


# ── injection-side integration ───────────────────────────────────────────


def test_alias_competition_hits_warehouse_league_lesson(
    tmp_path: Path,
) -> None:
    root = _registry(tmp_path, _lesson("L-eng1", league="eng.1"))
    wiring = retrieve_lesson_context(root, league="Premier League", now=NOW)
    assert wiring["status"] == "ok"
    assert [item["lesson_id"] for item in wiring["lessons"]] == ["L-eng1"]
    assert wiring["league_query"] == "Premier League"
    assert wiring["league_canonical"] == "eng.1"


def test_all_six_warehouse_leagues_alias_hit(tmp_path: Path) -> None:
    lessons = [_lesson(f"L-{code}", league=code) for code in sorted(WAREHOUSE_LEAGUES)]
    root = _registry(tmp_path, *lessons)
    pairs = {
        "eng.1": "Premier League",
        "eng.2": "EFL Championship",
        "ger.1": "German Bundesliga",
        "esp.1": "LaLiga",
        "ita.1": "Italian Serie A",
        "fra.1": "Ligue 1 Uber Eats",
    }
    for code, competition in pairs.items():
        wiring = retrieve_lesson_context(root, league=competition, now=NOW)
        assert wiring["status"] == "ok", competition
        assert [item["league"] for item in wiring["lessons"]] == [code]


def test_case_normalized_alias_hits(tmp_path: Path) -> None:
    root = _registry(tmp_path, _lesson("L-case", league="eng.1"))
    wiring = retrieve_lesson_context(root, league="  PREMIER LEAGUE ", now=NOW)
    assert wiring["status"] == "ok"
    assert wiring["lessons"][0]["lesson_id"] == "L-case"


def test_unmappable_competition_clean_skip_no_widening(
    tmp_path: Path,
) -> None:
    """Cup competition: league lessons excluded (counted), no error.

    Also the #271 no-widening guard: an unmappable competition must
    NOT behave like a league-agnostic (None) query — league-scoped
    lessons stay excluded, only strategy-level lessons inject.
    """
    root = _registry(
        tmp_path,
        _lesson("L-eng1", league="eng.1"),
        _lesson("L-strategy", league=None),
    )
    wiring = retrieve_lesson_context(root, league="UEFA Champions League", now=NOW)
    assert wiring["status"] == "ok"
    ids = [item["lesson_id"] for item in wiring["lessons"]]
    assert ids == ["L-strategy"]
    assert wiring["excluded"]["league"] == 1
    assert wiring["league_canonical"] is None


def test_unmappable_only_league_lessons_fails_open(
    tmp_path: Path,
) -> None:
    root = _registry(tmp_path, _lesson("L-eng1", league="eng.1"))
    wiring = retrieve_lesson_context(root, league="FA Cup", now=NOW)
    assert wiring["status"] == "unavailable"
    assert wiring["reason"] == "no_injectable_lessons"
    assert wiring["excluded"]["league"] == 1


def test_mapping_does_not_mutate_frozen_population(
    tmp_path: Path,
) -> None:
    """Frozen fields untouched: registry entry + projection stay eng.1."""
    root = _registry(tmp_path, _lesson("L-frozen", league="eng.1"))
    wiring = retrieve_lesson_context(root, league="Premier League", now=NOW)
    assert wiring["status"] == "ok"
    # projection carries the FROZEN code, not the query alias
    assert wiring["lessons"][0]["league"] == "eng.1"
    # registry event log still holds the frozen population
    registry = LessonRegistry(root)
    entries = registry.lesson_entries(now=NOW)
    assert len(entries) == 1
    assert entries[0]["hypothesis"]["population"]["league"] == "eng.1"


def test_frozen_code_query_still_matches_no_alias_regression(
    tmp_path: Path,
) -> None:
    """Pre-#271 behavior preserved: raw canonical code queries still hit."""
    root = _registry(tmp_path, _lesson("L-code", league="eng.1"))
    wiring = retrieve_lesson_context(root, league="eng.1", now=NOW)
    assert wiring["status"] == "ok"
    assert wiring["lessons"][0]["lesson_id"] == "L-code"


def test_missing_registry_fails_open_with_alias_query(
    tmp_path: Path,
) -> None:
    wiring = retrieve_lesson_context(
        tmp_path / "nowhere", league="Premier League", now=NOW
    )
    assert wiring["status"] == "unavailable"
    assert wiring["reason"] == "registry_missing"


# ── P3-1 (#271 review): parenthesized country-qualifier variants ─────────


def test_paren_variants_resolve_to_canonical() -> None:
    assert canonical_league("Premier League (England)") == "eng.1"
    assert canonical_league("Championship (England)") == "eng.2"
    assert canonical_league("Serie A (Italy)") == "ita.1"
    assert canonical_league("La Liga (Spain)") == "esp.1"
    assert canonical_league("Ligue 1  (France)") == "fra.1"  # extra space


def test_paren_variants_match_injection_side(tmp_path: Path) -> None:
    root = _registry(tmp_path, _lesson("L-paren", league="eng.1"))
    wiring = retrieve_lesson_context(
        root, league="Premier League (England)", now=NOW
    )
    assert wiring["status"] == "ok"
    assert wiring["league_canonical"] == "eng.1"
    assert wiring["lessons"][0]["lesson_id"] == "L-paren"


def test_canonical_codes_unaffected_by_paren_stripping() -> None:
    """Idempotence/identity: canonical codes never contain parens and
    must pass through the paren logic byte-identical."""
    for code in WAREHOUSE_LEAGUES:
        assert canonical_league(code) == code
        assert resolve_league_query(code) == code


def test_non_qualifier_parens_not_stripped() -> None:
    """"Serie A (Brazil)" must NOT collapse to ita.1 — only the six
    warehouse countries' qualifiers are strippable."""
    assert canonical_league("Serie A (Brazil)") is None
    assert resolve_league_query("Serie A (Brazil)") != "ita.1"
    assert canonical_league("Premier League (2025/26)") is None


# ── P3-2 (#271 review): registration-side canonical audit ────────────────


def _candidate_payload(league: str | None) -> dict:
    return {
        "statement": "draw rate above peers",
        "lesson_type": "rate_comparison",
        "hypothesis": {
            "population": {"league": league},
            "metric": "draw_rate",
            "comparator": {"type": "constant", "value": 0.25},
            "direction": "greater",
            "min_effect": 0.03,
        },
        "discovery": {"source": "test", "cutoff": NOW},
    }


def test_register_warns_but_proceeds_on_non_canonical_league(
    tmp_path: Path, caplog
) -> None:
    from trader.lessons.candidates import register_candidate

    with caplog.at_level("WARNING", logger="trader.lessons.candidates"):
        result = register_candidate(tmp_path, _candidate_payload("kor.1"))
    assert result["registered"] is True
    assert any("non-canonical league" in r.message for r in caplog.records)


def test_register_canonical_and_none_leagues_no_warning(
    tmp_path: Path, caplog
) -> None:
    from trader.lessons.candidates import register_candidate

    with caplog.at_level("WARNING", logger="trader.lessons.candidates"):
        assert register_candidate(tmp_path, _candidate_payload("eng.1"))[
            "registered"
        ]
        assert register_candidate(tmp_path, _candidate_payload(None))[
            "registered"
        ]
    assert not [r for r in caplog.records if "non-canonical" in r.message]
