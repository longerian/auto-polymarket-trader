"""PR #141 review comment 5495549623 (last P0): cross-UTC-date run selection.

``latest_available_model_run_instant`` must compute the adjusted cutoff
``decision_cutoff - availability_lag`` FIRST, then floor that adjusted
instant to the nearest 00/06/12/18Z init. Flooring candidates on the
cutoff's own UTC calendar date (the pre-fix behaviour) wrongly drops the
previous-day 18Z run for cutoffs in 00:00–05:59Z, failing closed even
though ``18Z + lag <= cutoff`` holds on the pinned gfs_seamless lag.
"""

from trader.football.providers.open_meteo import (
    MODEL_RUN_AVAILABILITY_LAG_HOURS,
    WEATHER_MODEL,
    latest_available_model_run_instant,
)


class TestReview5495549623CrossUtcDateBoundary:
    """Boundary regressions at the 00Z/06Z seam, review-provided cases.

    All four use the pinned model's documented availability lag, so each
    expected run satisfies ``init + lag <= cutoff`` (the availability
    invariant the selector must preserve).
    """

    def test_cutoff_03z_selects_previous_day_18z(self):
        # 18:00 + 6h = 00:00 <= 03:00 -> previous-day 18Z is available;
        # same-day 00Z (00:00 + 6h = 06:00 > 03:00) is not.
        assert (
            latest_available_model_run_instant("2026-03-15T03:00:00+00:00")
            == "2026-03-14T18:00"
        )

    def test_cutoff_00z_selects_previous_day_18z(self):
        # Exactly the boundary: previous-day 18Z + 6h == 00:00Z cutoff.
        assert (
            latest_available_model_run_instant("2026-03-15T00:00:00+00:00")
            == "2026-03-14T18:00"
        )

    def test_cutoff_0559z_selects_previous_day_18z(self):
        # One minute before same-day 00Z becomes available.
        assert (
            latest_available_model_run_instant("2026-03-15T05:59:00+00:00")
            == "2026-03-14T18:00"
        )

    def test_cutoff_06z_selects_same_day_00z(self):
        # 00Z + 6h == 06:00Z cutoff -> the seam flips to same-day 00Z.
        assert (
            latest_available_model_run_instant("2026-03-15T06:00:00+00:00")
            == "2026-03-15T00:00"
        )

    def test_pinned_model_lag_unchanged(self):
        # Guard the arithmetic above against silent lag/model changes.
        assert WEATHER_MODEL == "gfs_seamless"
        assert MODEL_RUN_AVAILABILITY_LAG_HOURS == 6.0
