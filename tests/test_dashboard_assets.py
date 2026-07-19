from importlib import resources


def asset(name: str) -> str:
    return (
        resources.files("trader")
        .joinpath("dashboard_static", name)
        .read_text(encoding="utf-8")
    )


def test_dashboard_shell_has_three_pages_and_accessible_landmarks():
    html = asset("index.html")

    assert '<nav aria-label="主导航">' in html
    assert 'data-route="overview"' in html
    assert 'data-route="performance"' in html
    assert 'data-route="diagnostics"' in html
    assert '<main id="app"' in html
    assert 'aria-label="Polymarket 运营台首页"' in html


def test_dashboard_assets_have_no_external_dependencies_or_unsafe_html():
    combined = asset("index.html") + asset("styles.css") + asset("app.js")

    assert "https://" not in combined
    assert "http://" not in combined
    assert "cdn" not in combined.lower()
    assert "gradient" not in combined.lower()
    assert "innerHTML" not in combined
    assert "outerHTML" not in combined


def test_shell_has_match_clock_and_accessible_live_regions():
    html = asset("index.html")

    assert 'class="operations-strip"' in html
    assert 'id="beijing-clock"' in html
    assert 'id="data-freshness"' in html
    assert 'id="next-automation"' in html
    assert 'aria-live="polite"' in html
    assert 'class="skip-link"' in html


def test_app_defines_safe_primitives_and_all_route_endpoints():
    script = asset("app.js")

    for token in (
        'overview: renderOverview',
        'performance: renderPerformance',
        'diagnostics: renderDiagnostics',
        '"/api/overview"',
        '"/api/performance"',
        '"/api/diagnostics"',
        "replaceChildren",
        "textContent",
        "Asia/Shanghai",
    ):
        assert token in script


def test_styles_define_semantic_tokens_mobile_nav_and_reduced_motion():
    styles = asset("styles.css")

    for token in (
        "#071014",
        "#0d171c",
        "#e8e2d6",
        "#58b58a",
        "#d2a75b",
        "#d96565",
        "@media (max-width: 819px)",
        "@media (prefers-reduced-motion: reduce)",
        ":focus-visible",
        "overflow-x: auto",
    ):
        assert token in styles.lower()
