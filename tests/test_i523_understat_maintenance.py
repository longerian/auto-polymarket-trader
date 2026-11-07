"""Issue #523 regression tests: Understat site-wide maintenance page.

2026-11-07: Understat answers EVERY league URL with a 26KB
"We will come back soon" SVG placeholder (HTTP 200, no datesData, no
data scripts) — confirmed site-wide since 2026-11-02 (Reddit
r/sportsanalytics "Has Understat died?", third-party projects'
outage-handling PRs). The adapter must detect the placeholder right
after ``open`` and fail immediately with an explicit source_down
diagnosis instead of burning the 15s datesData poll loop and
reporting a misleading "datesData is missing/undefined" (which reads
like a parser bug — it did, in issue #523's own forensics).
"""

from __future__ import annotations

import pytest

from trader.football.providers.base import ProviderFetchError
from trader.football.providers.understat import (
    fetch_understat_dates_data,
    MAINTENANCE_MARKER,
)


class _MaintenanceRunner:
    """Fake transport: ``open`` succeeds (HTTP 200), the body eval
    returns the placeholder text, datesData never exists."""

    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(list(argv))
        if argv[:2] == ["eval", "(document.body && document.body.innerText || \"\").slice(0, 2000)"]:
            return MAINTENANCE_MARKER  # body text contains the marker
        if argv and argv[0] == "eval":
            return "undefined"  # datesData never defined
        return "✓ Understat.com"


class _HealthyRunner(_MaintenanceRunner):
    """Body text WITHOUT the marker: the normal render-race path
    (issue #213) must be untouched — polling proceeds."""

    def __call__(self, argv: list[str]) -> str:
        self.calls.append(list(argv))
        if argv[:2] == ["eval", "(document.body && document.body.innerText || \"\").slice(0, 2000)"]:
            return "EPL xG Table and Scorers 2026/2027"
        if argv and argv[0] == "eval":
            return "[]"  # empty-but-defined payload ends the poll
        return "✓ Understat.com"


class TestMaintenancePage:
    def test_maintenance_page_fails_fast_with_source_down(self):
        runner = _MaintenanceRunner()
        with pytest.raises(ProviderFetchError) as excinfo:
            fetch_understat_dates_data("EPL", 2026, runner=runner)
        message = str(excinfo.value)
        assert "source is DOWN" in message
        assert "maintenance" in message
        # fail FAST: exactly one open + one body probe; NO datesData
        # polling loop (a poll would add many eval datesData calls).
        eval_dates = [c for c in runner.calls
                      if c[:2] == ["eval", "JSON.stringify(window.datesData)"]]
        assert eval_dates == []
        assert sum(1 for c in runner.calls if c[0] == "open") == 1

    def test_healthy_page_still_polls_dates_data(self, monkeypatch):
        # Short-circuit the poll interval for test speed.
        from trader.football.providers import understat as mod
        monkeypatch.setattr(mod, "DATES_DATA_POLL_INTERVAL_S", 0.0)
        runner = _HealthyRunner()
        payload = fetch_understat_dates_data("EPL", 2026, runner=runner)
        assert payload == "[]"
        # the body probe ran and did NOT trip the marker
        probes = [c for c in runner.calls if "document.body" in " ".join(c)]
        assert probes, "maintenance probe should run on healthy pages too"
