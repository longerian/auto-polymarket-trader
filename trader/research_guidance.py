from dataclasses import dataclass


@dataclass(frozen=True)
class CompetitionResearchGuidance:
    languages: tuple[str, ...]
    query_terms: tuple[str, ...]
    source_focus: str

    def prompt_text(self) -> str:
        languages = ", ".join(self.languages)
        terms = ", ".join(self.query_terms)
        return (
            f"languages: {languages}; useful local query terms: {terms}; "
            f"source focus: {self.source_focus}"
        )


_DEFAULT = CompetitionResearchGuidance(
    languages=("the league and both clubs' primary local languages", "English"),
    query_terms=(
        "injury/absence",
        "suspension",
        "expected lineup",
        "press conference",
        "match preview",
    ),
    source_focus=(
        "official competition and club pages first, then reliable local beat "
        "reporting"
    ),
)

_GUIDANCE = {
    "epl": CompetitionResearchGuidance(
        languages=("English",),
        query_terms=(
            "injury news",
            "suspension",
            "predicted lineup",
            "press conference",
            "team news",
        ),
        source_focus="Premier League and both clubs' official team-news pages",
    ),
    "lal": CompetitionResearchGuidance(
        languages=("Spanish", "English"),
        query_terms=(
            "lesionados",
            "bajas",
            "sancionados",
            "alineacion probable",
            "rueda de prensa",
        ),
        source_focus="LaLiga and both clubs' Spanish-language official pages",
    ),
    "bun": CompetitionResearchGuidance(
        languages=("German", "English"),
        query_terms=(
            "Verletzte",
            "Ausfaelle",
            "Sperre",
            "voraussichtliche Aufstellung",
            "Pressekonferenz",
        ),
        source_focus="Bundesliga and both clubs' German-language official pages",
    ),
    "sea": CompetitionResearchGuidance(
        languages=("Italian", "English"),
        query_terms=(
            "infortunati",
            "squalificati",
            "probabile formazione",
            "convocati",
            "conferenza stampa",
        ),
        source_focus="Lega Serie A and both clubs' Italian-language official pages",
    ),
    "fl1": CompetitionResearchGuidance(
        languages=("French", "English"),
        query_terms=(
            "blesses",
            "absents",
            "suspendus",
            "composition probable",
            "conference de presse",
        ),
        source_focus="Ligue 1 and both clubs' French-language official pages",
    ),
    "kor": CompetitionResearchGuidance(
        languages=("Korean", "English only as a supplement"),
        query_terms=(
            "부상",
            "결장",
            "출전 정지",
            "예상 선발",
            "선발 명단",
            "기자회견",
            "경기 프리뷰",
        ),
        source_focus=(
            "K League and both clubs' Korean pages, then Korean local sports media"
        ),
    ),
    "mex": CompetitionResearchGuidance(
        languages=("Spanish", "English only as a supplement"),
        query_terms=(
            "lesionados",
            "bajas",
            "suspendidos",
            "alineacion probable",
            "convocatoria",
            "conferencia de prensa",
            "previa",
        ),
        source_focus=(
            "official Liga MX fixture/disciplinary pages and both clubs' Spanish "
            "official squad, medical, press-conference, and match-news pages; "
            "then reliable Mexican sports media"
        ),
    ),
    "mls": CompetitionResearchGuidance(
        languages=("English", "Spanish where the club or local coverage uses it"),
        query_terms=(
            "MLS player status report",
            "injury report",
            "suspension",
            "predicted lineup",
            "press conference",
            "match preview",
        ),
        source_focus=(
            "MLS player-status reporting, both club sites, and established local beats"
        ),
    ),
    "bra": CompetitionResearchGuidance(
        languages=("Portuguese", "English only as a supplement"),
        query_terms=(
            "lesionados",
            "desfalques",
            "suspensos",
            "provavel escalacao",
            "relacionados",
            "coletiva",
        ),
        source_focus=(
            "CBF/competition and both clubs' Portuguese pages, then Brazilian media"
        ),
    ),
}

_ALIASES = {
    "la_liga": "lal",
    "laliga": "lal",
    "bundesliga": "bun",
    "serie_a": "sea",
    "ligue_1": "fl1",
    "ligue1": "fl1",
}


def competition_research_guidance(code: str) -> CompetitionResearchGuidance:
    normalized = code.strip().lower()
    normalized = _ALIASES.get(normalized, normalized)
    return _GUIDANCE.get(normalized, _DEFAULT)
