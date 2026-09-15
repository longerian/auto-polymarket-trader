"""#223 regression tests — dynamic season derivation.

The 2025-26 hardcoded default failed to roll over after the 2026-27
season started, so the daily ingest cron kept pulling the finished
2025-26 season for a month (and tripped KickoffRevisionDriftError on
DST-boundary historical fixtures). These tests pin the calendar
derivation and the argparse wiring.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "football_ingest.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("football_ingest", _SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("football_ingest", module)
    spec.loader.exec_module(module)
    return module


def test_season_rolls_over_on_aug_1st():
    fi = _load_script()
    # mid new season → 2026-27
    assert fi.current_season_label(datetime(2026, 9, 15, tzinfo=timezone.utc)) == "2026-27"
    # boundary: Aug 1st starts the new season
    assert fi.current_season_label(datetime(2026, 8, 1, tzinfo=timezone.utc)) == "2026-27"
    # day before: previous season still in progress
    assert fi.current_season_label(datetime(2026, 7, 31, tzinfo=timezone.utc)) == "2025-26"
    # winter/spring months belong to the season that started the prior August
    assert fi.current_season_label(datetime(2026, 1, 1, tzinfo=timezone.utc)) == "2025-26"
    assert fi.current_season_label(datetime(2025, 10, 26, tzinfo=timezone.utc)) == "2025-26"


def test_season_century_rollover():
    fi = _load_script()
    assert fi.current_season_label(datetime(2099, 9, 1, tzinfo=timezone.utc)) == "2099-00"
    assert fi.current_season_label(datetime(2100, 9, 1, tzinfo=timezone.utc)) == "2100-01"


def test_argparse_default_is_dynamic_not_hardcoded():
    fi = _load_script()
    parser = None
    # main() builds its parser internally; assert via --help parsing is
    # fragile, so pin the contract the fix relies on: default None +
    # resolution through current_season_label.
    import re

    source = _SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r'--season"?,\s*default="2025', source)
    assert re.search(
        r"season_label\s*=\s*args\.season\s+or\s+current_season_label\(\)",
        source,
    )
    # helper returns a parseable label for _season_year_from_label
    from trader.football.providers.orchestrator import _season_year_from_label

    assert _season_year_from_label(fi.current_season_label()) >= 2026
