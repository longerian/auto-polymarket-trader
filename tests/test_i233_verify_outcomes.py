"""Issue #233: fail-closed verification of ingest per-source outcomes.

The 09-15 09:44 verify cron reported GREEN off exit-0 + a raw row
count while 4/5 leagues were fetch_failed. These tests pin the
verification methodology fix in ``scripts/verify_ingest_outcomes.py``:

(a) all-fresh ⇒ GREEN with full evidence;
(b) any fetch_failed ⇒ NOT GREEN;
(c) season mismatch vs expected ⇒ NOT GREEN;
(d) per-source volume shrink vs baseline beyond threshold ⇒ NOT GREEN;
(e) unparsable input / zero outcomes ⇒ NOT GREEN (fail-closed);
(f) a verification report missing its evidence sections is rejected.

All data is hermetic mock text/JSON — zero network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verify_ingest_outcomes as vio  # noqa: E402
from datetime import datetime  # noqa: E402


GOOD_SUMMARY = """\
free-provider ingest @ 2026-09-15T01:44:00+00:00: 5 source outcomes
  - football-data/E0/2026-27: fresh (fixtures=380, teams=20, observations=760)
  - football-data/D1/2026-27: fresh (fixtures=306, teams=18, observations=612)
  - football-data/SP1/2026-27: fresh (fixtures=380, teams=20, observations=760)
  - computed-elo/ratings/current: fresh (teams=98, observations=98)
  - understat/EPL/2026-27: fresh (fixtures=380, teams=20, observations=380)
"""

ONE_FAILED_SUMMARY = """\
free-provider ingest @ 2026-09-15T01:44:00+00:00: 3 source outcomes
  - football-data/E0/2026-27: fetch_failed (fixtures=0, teams=0, observations=0) error='ProviderFetchError: HTTP 502'
  - football-data/D1/2026-27: fresh (fixtures=306, teams=18, observations=612)
  - computed-elo/ratings/current: fresh (teams=98, observations=98)
"""

SEASON_DRIFT_SUMMARY = """\
free-provider ingest @ 2026-09-15T01:44:00+00:00: 2 source outcomes
  - football-data/E0/2025-26: fresh (fixtures=380, teams=20, observations=760)
  - computed-elo/ratings/current: fresh (teams=98, observations=98)
"""


def _baseline_from(summary: str) -> dict:
    _, outcomes, err = vio.parse_input(summary)
    assert err is None
    return vio.baseline_snapshot(outcomes, saved_at="2026-09-01T00:00:00+00:00")


# ---------------------------------------------------------------- (a)
def test_all_fresh_is_green_with_full_evidence():
    result = vio.verify(GOOD_SUMMARY, expected_season="2026-27")
    assert result.green, result.report()
    report = result.report()
    # GREEN must still carry complete evidence, not just a verdict.
    assert "RUN TIMESTAMP: 2026-09-15T01:44:00+00:00" in report
    assert report.count("  - ") == 5  # every source outcome listed
    assert all(c.passed for c in result.checks)
    assert vio.report_has_evidence(report)


# ---------------------------------------------------------------- (b)
def test_single_fetch_failed_is_not_green():
    result = vio.verify(ONE_FAILED_SUMMARY, expected_season="2026-27")
    assert not result.green
    failed = [c for c in result.checks if c.name == "fetch_failed"]
    assert len(failed) == 1 and not failed[0].passed
    assert "football-data/E0/2026-27" in failed[0].basis
    # evidence for the failing source is still fully listed
    assert (
        "  - football-data/E0/2026-27: fetch_failed" in result.report()
    )


# ---------------------------------------------------------------- (c)
def test_season_mismatch_is_not_green():
    result = vio.verify(SEASON_DRIFT_SUMMARY, expected_season="2026-27")
    assert not result.green
    season = [c for c in result.checks if c.name == "season"][0]
    assert not season.passed
    assert "2025-26" in season.basis


def test_season_derived_from_date_when_not_pinned():
    # 2026-09-15 → in-progress season 2026-27 (Aug-1 rollover, ref #223)
    from datetime import datetime, timezone

    sept = datetime(2026, 9, 15, tzinfo=timezone.utc)
    assert vio.current_season_label(sept) == "2026-27"
    july = datetime(2026, 7, 31, tzinfo=timezone.utc)
    assert vio.current_season_label(july) == "2025-26"
    # derived default catches the drift too
    result = vio.verify(
        SEASON_DRIFT_SUMMARY,
        now=datetime(2026, 9, 15, tzinfo=timezone.utc),
    )
    assert not result.green


# ---------------------------------------------------------------- (d)
def test_volume_shrink_vs_baseline_is_not_green():
    baseline = _baseline_from(GOOD_SUMMARY)
    shrunk = GOOD_SUMMARY.replace(
        "  - football-data/E0/2026-27: fresh (fixtures=380, teams=20, observations=760)",
        "  - football-data/E0/2026-27: fresh (fixtures=100, teams=20, observations=200)",
    )
    result = vio.verify(shrunk, expected_season="2026-27", baseline=baseline)
    assert not result.green
    base_check = [c for c in result.checks if c.name == "baseline"][0]
    assert not base_check.passed and "E0" in base_check.basis


def test_zeroed_and_absent_sources_vs_baseline_are_not_green():
    baseline = _baseline_from(GOOD_SUMMARY)
    zeroed = GOOD_SUMMARY.replace(
        "  - football-data/E0/2026-27: fresh (fixtures=380, teams=20, observations=760)",
        "  - football-data/E0/2026-27: fresh (fixtures=0, teams=0, observations=0)",
    )
    assert not vio.verify(
        zeroed, expected_season="2026-27", baseline=baseline
    ).green
    # source missing entirely from the run
    absent = "\n".join(
        ln
        for ln in GOOD_SUMMARY.splitlines()
        if "football-data/E0/" not in ln
    ).replace("5 source outcomes", "4 source outcomes")
    result = vio.verify(absent, expected_season="2026-27", baseline=baseline)
    assert not result.green
    base_check = [c for c in result.checks if c.name == "baseline"][0]
    assert "ABSENT" in base_check.basis


def test_reasonable_growth_and_small_shrink_stay_green():
    baseline = _baseline_from(GOOD_SUMMARY)
    # growth and a 10% shrink are within tolerance (default 20%)
    ok = GOOD_SUMMARY.replace(
        "fixtures=380, teams=20, observations=760",
        "fixtures=342, teams=20, observations=900",
        1,
    )
    result = vio.verify(ok, expected_season="2026-27", baseline=baseline)
    assert result.green, result.report()


# ---------------------------------------------------------------- (e)
@pytest.mark.parametrize(
    "bad_input",
    [
        "",
        "random log noise without any ingest structure",
        "free-provider ingest @ 2026-09-15T01:44:00+00:00: 5 source outcomes",
        # declares 3 but lists only 1 — inconsistent evidence
        (
            "free-provider ingest @ 2026-09-15T01:44:00+00:00: 3 source outcomes\n"
            "  - football-data/E0/2026-27: fresh (fixtures=380, teams=20, observations=760)"
        ),
        # outcome line without a status
        (
            "free-provider ingest @ 2026-09-15T01:44:00+00:00: 1 source outcomes\n"
            "  - football-data/E0/2026-27: ??? (fixtures=1)"
        ),
        # JSON without outcomes
        '{"fetched_at": "2026-09-15T01:44:00+00:00"}',
        # JSON with zero outcomes
        '{"fetched_at": "2026-09-15T01:44:00+00:00", "outcomes": []}',
    ],
)
def test_unparsable_or_empty_input_fails_closed(bad_input):
    result = vio.verify(bad_input, expected_season="2026-27")
    assert not result.green
    parse = [c for c in result.checks if c.name == "parse"]
    assert parse and not parse[0].passed


def test_report_json_form_is_accepted():
    data = {
        "fetched_at": "2026-09-15T01:44:00+00:00",
        "outcomes": [
            {
                "provider": "football-data",
                "source": "E0/2026-27",
                "status": "fresh",
                "fixtures_written": 380,
                "teams_written": 20,
                "observations_recorded": 760,
            }
        ],
    }
    result = vio.verify(json.dumps(data), expected_season="2026-27")
    assert result.green, result.report()


# ---------------------------------------------------------------- (f)
def test_report_missing_evidence_fields_is_rejected():
    assert not vio.report_has_evidence("VERDICT: GREEN")  # no timestamp/outcomes
    assert not vio.report_has_evidence(
        "RUN TIMESTAMP: <MISSING>\nSOURCE OUTCOMES:\n  <NONE PARSED>\nCHECK: a: PASS"
    )
    # sanity: the real report passes
    good = vio.verify(GOOD_SUMMARY, expected_season="2026-27")
    assert vio.report_has_evidence(good.report())


# ------------------------------------------------------- CLI behaviour
def test_cli_exit_codes(tmp_path, capsys):
    src = tmp_path / "summary.txt"
    src.write_text(GOOD_SUMMARY, encoding="utf-8")
    bad = tmp_path / "bad.txt"
    bad.write_text("garbage", encoding="utf-8")

    assert vio.main([str(src), "--expected-season", "2026-27"]) == 0
    assert (
        vio.main([str(bad), "--expected-season", "2026-27"]) == 1
    )  # fail-closed, not a crash
    assert vio.main([str(tmp_path / "missing.txt")]) == 2

    # baseline round-trip: save from the good run, verify against it
    snap = tmp_path / "baseline.json"
    assert (
        vio.main(
            [str(src), "--expected-season", "2026-27", "--save-baseline", str(snap)]
        )
        == 0
    )
    assert snap.is_file()
    saved = json.loads(snap.read_text(encoding="utf-8"))
    assert "football-data/E0/2026-27" in saved["sources"]
    assert (
        vio.main(
            [str(src), "--expected-season", "2026-27", "--baseline", str(snap)]
        )
        == 0
    )


def test_cli_refuses_baseline_from_unparsable_run(tmp_path):
    bad = tmp_path / "bad.txt"
    bad.write_text("garbage", encoding="utf-8")
    snap = tmp_path / "baseline.json"
    assert (
        vio.main(
            [str(bad), "--save-baseline", str(snap), "--expected-season", "2026-27"]
        )
        == 2
    )
    assert not snap.exists()


# --- review R1 regressions (P1/P2/P3) ---

def _json_payload(outcomes, fetched_at="2026-09-15T01:36:00+00:00"):
    return json.dumps({"fetched_at": fetched_at, "outcomes": outcomes})


def test_review_p1_json_unknown_status_fails_closed():
    # review R2 P3-c: cover an obviously bogus status alongside 'partial'
    for bogus in ("partial", "BOGUS"):
        _, _, err = vio.parse_input(_json_payload([
            {"provider": "football-data", "source": "E0/2026-27",
             "status": bogus, "fixtures_written": 1},
        ]))
        assert err and "non-whitelisted status" in err, bogus


def test_review_p2_json_malformed_element_fails_closed():
    _, _, err = vio.parse_input(_json_payload(["not-an-object"]))
    assert err and "malformed" in err
    _, _, err2 = vio.parse_input(_json_payload([
        {"provider": "p", "source": "E0/2026-27", "status": "fresh",
         "fixtures_written": "abc"},
    ]))
    assert err2 and "malformed" in err2


def test_review_p3_json_missing_provider_source_fails_closed():
    _, _, err = vio.parse_input(_json_payload([
        {"status": "fresh", "fixtures_written": 1},
    ]))
    assert err and "missing provider/source" in err


def test_review_p2_baseline_non_integer_metric_fails():
    outcome = vio.OutcomeRecord(key="football-data/E0/2026-27", status="fresh",
                               fixtures_written=10, teams_written=20,
                               observations_recorded=10)
    bad = {"sources": {"football-data/E0/2026-27": {"fixtures_written": "x"}}}
    r = vio.check_baseline([outcome], bad, 0.20)
    assert not r.passed and "non-integer metric" in r.basis


def test_review_p3_season_label_cross_locked_with_football_ingest():
    import importlib.util
    from pathlib import Path
    here = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "football_ingest", str(here / "scripts" / "football_ingest.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for day in ("2026-07-31", "2026-08-01", "2026-01-01", "2026-12-31",
                "2025-07-31", "2025-08-01"):
        d = datetime.fromisoformat(day)
        assert vio.current_season_label(d) == mod.current_season_label(d), day
