"""Issue #498: lane registration vs T2_WORKER_CONCURRENCY guard.

The operator-side gateway cron lanes (A/B/C, mirrored in
openclaw/cron/cron-manifest.yaml as `t2-dispatcher-fixed-lane-*` ids)
and the code constant T2_WORKER_CONCURRENCY must stay aligned: the
capacity ledger multiplies per-worker dispatch slots by the constant,
so a stale constant overbooks capacity (issue #489: Lane C registered
2026-10-30, constant stuck at 2 -> t2_capacity_overload false
positives + two candidates missed), while a stale manifest entry
overstates capacity to operators. This test fails on either drift,
forcing the next lane change to update both sides in one PR.
Zero-dependency: lane entries are counted by regex on the manifest id
pattern, not YAML parsing.
"""

from __future__ import annotations

import re
from pathlib import Path

from trader.automation import T2_WORKER_CONCURRENCY

MANIFEST_PATH = (
    Path(__file__).resolve().parent.parent
    / "openclaw"
    / "cron"
    / "cron-manifest.yaml"
)
LANE_ID_RE = re.compile(r'id:\s*"t2-dispatcher-fixed-lane-[-a-z0-9]+"')


def test_manifest_lane_count_matches_t2_worker_concurrency():
    text = MANIFEST_PATH.read_text(encoding="utf-8")
    active_lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith("#")]
    manifest_lanes = len(LANE_ID_RE.findall("\n".join(active_lines)))
    assert manifest_lanes == T2_WORKER_CONCURRENCY, (
        f"cron-manifest.yaml declares {manifest_lanes} T-2 dispatcher "
        f"lane(s) but T2_WORKER_CONCURRENCY={T2_WORKER_CONCURRENCY}. "
        "Lane topology and the capacity constant must change together "
        "(register/remove the gateway lane job AND update both the "
        "manifest entry and the constant in the same PR)."
    )

