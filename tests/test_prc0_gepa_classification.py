"""R1.2 targeted tests: GEPA ledger classification must be fail-safe.

Regression guards for the PR-C0 audit miscount (abstain rows with pnl=0
miscoded as settled bets, and the whitelist auto-extension hole).
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prc0_evidence.py"
spec = importlib.util.spec_from_file_location("prc0_evidence", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
classify = mod._classify


def test_known_abstain_labels() -> None:
    for b in (None, "abstain", "ABSTAIN", "弃权", "PASS", "none", ""):
        assert classify({"bet": b, "outcome": None}) == "abstain", b


def test_window_scan_rows_are_abstain() -> None:
    assert classify({"bet": "skip", "outcome": "窗口扫描记录：国际比赛日期间无适用比赛"}) == "abstain"


def test_fixed_whitelisted_bet() -> None:
    assert classify({"bet": "Wales(主胜)", "outcome": "Wales 2-1 Norway (home win)"}) == "bet"


def test_novel_label_with_positive_stake_is_unknown_never_bet() -> None:
    # SKIP_NEW: never audited. Even with stake>0 and settled pnl it must be
    # UNKNOWN, not silently promoted to a bet by auto-derivation.
    row = {"bet": "SKIP_NEW", "stake": 5, "pnl": -5, "outcome": "X 0-1 Y (away win)"}
    assert classify(row) == "unknown"


def test_arbitrary_side_name_is_unknown() -> None:
    assert classify({"bet": "Arsenal(主胜)", "stake": 2, "pnl": -2}) == "unknown"


def test_fixed_whitelist_cannot_grow_from_data(monkeypatch=None) -> None:
    # the whitelist is a literal constant; assert its exact frozen content
    assert mod.FIXED_BET_LABELS == {"Wales(主胜)"}


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"PASS {name}")
            except AssertionError as e:
                failures += 1
                print(f"FAIL {name}: {e}")
    sys.exit(1 if failures else 0)
