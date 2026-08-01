from trader.research_guidance import competition_research_guidance


def test_k_league_guidance_requires_korean_primary_search():
    guidance = competition_research_guidance("kor")

    assert "Korean" in guidance.languages
    assert "부상" in guidance.query_terms
    assert "K League" in guidance.source_focus


def test_liga_mx_guidance_requires_spanish_primary_search():
    guidance = competition_research_guidance("mex")

    assert guidance.languages[0] == "Spanish"
    assert "alineacion probable" in guidance.query_terms
    assert "Liga MX" in guidance.source_focus
    assert "official squad" in guidance.source_focus
    assert "disciplinary" in guidance.source_focus


def test_major_league_aliases_share_the_same_guidance():
    assert competition_research_guidance(
        "la_liga"
    ) == competition_research_guidance("lal")
    assert competition_research_guidance(
        "bundesliga"
    ) == competition_research_guidance("bun")


def test_unknown_competition_falls_back_to_local_languages_plus_english():
    guidance = competition_research_guidance("future-league")

    assert "primary local languages" in guidance.languages[0]
    assert guidance.languages[-1] == "English"
