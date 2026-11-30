"""Issue #595 regression tests — hindsight attribution production stall.

Root causes covered (see the issue forensics):

1. **Dual-zone clobber (#595 A)**: the #436 checkpoint sync wrote
   registration/migration state only into the mirror zone
   (``memory/data-assets/hindsight-gaps``). The runtime zone
   (``data/hindsight-gaps``, where the delegations ledger and promoted
   attributions live) was never updated, so the next
   ``backup_memory.sh`` run (``rsync -a --delete`` from ``data/`` to
   ``memory/data-assets/``) clobbered the freshly-registered pending
   entries back to the stale runtime copy. Evidence: the 2026-11-08
   daily report registered 5 error markets into pending, but the runtime
   ``state.json`` mtime stayed 2026-11-07 21:13 and the mirror copy
   (committed at 21:08 backup) still showed only the pre-run pending.
   Fix: after a successful written sync the pipeline mirrors the
   state.json into the runtime zone as well.

2. **Single-day registration window (#595 B)**: #436 registration only
   saw the run's own Beijing day window. Misses settled on a day whose
   21:00 run did not execute (2026-11-26) or settled after the 21:00 run
   (2026-11-28 23:15 Beijing) were never registered — hence attribution
   production "stopped" from the public-data perspective while the
   internal reports kept saying "空窗日，无样本".
   Fix: bounded 14-day lookback registration scan
   (``query_backlog_settlements``), deduplicated by the sync layer's
   known_ids (pending ∪ analyzed), so overlap with the day window is
   idempotent.

Tests drive the real pipeline/sync entrypoints against throwaway DBs
and hindsight zones exactly the way the cron does (subprocess).
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PIPELINE = REPO_ROOT / "scripts" / "daily_review_pipeline.py"
SYNC = REPO_ROOT / "scripts" / "hindsight_checkpoint_sync.py"

REVIEW_DATE = "2026-11-28"
# Beijing 2026-11-28 == UTC [11-27T16:00Z, 11-28T16:00Z).
IN_WINDOW_AT = "2026-11-28T08:30:00Z"
# Miss resolved three days before the review date but AFTER that day's
# 21:00 run — the #595 B blind spot.
STALE_DAY_AT = "2026-11-26T06:09:25Z"


def _seed_db(db_path: Path) -> None:
    """Full schema via trader.storage.Storage (the pipeline needs the
    canonical-stat / baseline tables too), then minimal settlement rows."""
    from trader.storage import Storage

    storage = Storage.open(db_path)
    storage.initialize()
    storage.close()

    conn = sqlite3.connect(db_path)
    conn.executemany(
        "INSERT OR IGNORE INTO markets(market_id, title) VALUES (?, ?)",
        [
            ("m-stale", "Lille OSC vs. FC Bayern München"),
            ("m-in", "Real Betis vs. Rayo"),
            ("m-hit", "A vs B"),
        ],
    )
    conn.executemany(
        "INSERT INTO strategy_results(strategy_id, market_id, resolved_at,"
        " winning_outcome, decision_hit, decision_return_per_share,"
        " execution_status, realized_pnl, payload_json)"
        " VALUES (?, ?, ?, ?, ?, '0', ?, ?, '{}')",
        [
            # miss settled on 11-26 (runless day) — outside the 11-28 window
            ("s-1", "m-stale", STALE_DAY_AT, "home", 0, "paper_settled", "-1"),
            # miss inside the 11-28 day window
            ("s-2", "m-in", IN_WINDOW_AT, "away", 0, "paper_settled", "-1"),
            # hit inside the window (must NOT be registered)
            ("s-3", "m-hit", IN_WINDOW_AT, "home", 1, "paper_settled", "1"),
        ],
    )
    conn.commit()
    conn.close()


def _write_state(data_dir: Path, pending: list, analyzed: list | None = None) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "state.json").write_text(
        json.dumps(
            {
                "updated_at": "2026-11-07T13:13:30.076Z",
                "note": "test fixture",
                "analyzed": analyzed or [],
                "pending": pending,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _run_pipeline(
    tmp_path: Path, hindsight_dir: Path, date: str = REVIEW_DATE,
    extra: tuple[str, ...] = (),
) -> tuple[int, dict]:
    db = tmp_path / "trader.db"
    out = tmp_path / "result.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(PIPELINE),
            "--date",
            date,
            "--db",
            str(db),
            "--reviews-dir",
            str(tmp_path / "reviews"),
            "--hindsight-dir",
            str(hindsight_dir),
            "--out",
            str(out),
            *extra,
        ],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=REPO_ROOT,
    )
    return proc.returncode, json.loads(proc.stdout)


def test_lookback_registers_miss_from_runless_day(tmp_path: Path) -> None:
    """#595 B: a miss settled 2 days before the review date (no 21:00 run
    that day) must be registered by the pipeline's lookback scan."""
    db = tmp_path / "trader.db"
    _seed_db(db)
    mirror = tmp_path / "hindsight-gaps"
    _write_state(mirror, pending=[])

    code, payload = _run_pipeline(tmp_path, mirror)

    assert code == 0, payload
    registered = {r["market_id"] for r in payload["hindsight_sync"]["registered"]}
    # both the in-window miss AND the stale runless-day miss are registered
    assert registered == {"m-stale", "m-in"}
    state = json.loads((mirror / "state.json").read_text(encoding="utf-8"))
    pending_ids = {p["market_id"] for p in state["pending"]}
    assert pending_ids == {"m-stale", "m-in"}
    # the hit is never registered
    assert "m-hit" not in pending_ids


def test_lookback_registration_is_idempotent(tmp_path: Path) -> None:
    """Second run: the lookback scan overlaps already-registered markets —
    zero new registrations, zero rewrites (known_ids dedup)."""
    db = tmp_path / "trader.db"
    _seed_db(db)
    mirror = tmp_path / "hindsight-gaps"
    _write_state(mirror, pending=[])

    _run_pipeline(tmp_path, mirror)
    mtime_first = (mirror / "state.json").stat().st_mtime_ns
    state_first = (mirror / "state.json").read_text(encoding="utf-8")

    code, payload = _run_pipeline(tmp_path, mirror)
    assert code == 0
    assert payload["hindsight_sync"]["registered"] == []
    assert payload["hindsight_sync"]["migrated"] == []
    assert not payload["hindsight_sync"]["written"]
    assert (mirror / "state.json").read_text(encoding="utf-8") == state_first
    assert (mirror / "state.json").stat().st_mtime_ns == mtime_first


def test_runtime_zone_mirror_written(tmp_path: Path) -> None:
    """#595 A: when a sync writes the mirror zone, the runtime zone
    (``data/hindsight-gaps`` layout) receives the same state.json so the
    backup rsync can no longer clobber registrations away."""
    db = tmp_path / "trader.db"
    _seed_db(db)
    mirror = tmp_path / "hindsight-gaps"
    _write_state(mirror, pending=[])
    # simulate the runtime zone: exists, holds a stale state.json
    runtime = tmp_path / "data" / "hindsight-gaps"
    runtime.mkdir(parents=True, exist_ok=True)
    stale = json.dumps(
        {
            "updated_at": "2026-11-07T13:13:30.076Z",
            "analyzed": [],
            "pending": [{"market_id": "old-only", "match": "X vs Y"}],
        },
        indent=2,
    )
    (runtime / "state.json").write_text(stale + "\n", encoding="utf-8")

    code, payload = _run_pipeline(tmp_path, mirror)

    assert code == 0
    assert payload["hindsight_sync"].get("runtime_mirror_written")
    mirror_state = json.loads((mirror / "state.json").read_text(encoding="utf-8"))
    runtime_state = json.loads(
        (runtime / "state.json").read_text(encoding="utf-8")
    )
    assert runtime_state == mirror_state
    pending_ids = {p["market_id"] for p in runtime_state["pending"]}
    assert "m-stale" in pending_ids and "m-in" in pending_ids
    # the stale runtime-only entry is superseded by the authoritative
    # merged mirror state (in production both copies are rsync-identical,
    # so no runtime-only entries exist)


def test_sync_cli_lookback_days_flag(tmp_path: Path) -> None:
    """Standalone sync CLI: --lookback-days 14 finds the runless-day miss;
    default (1) keeps historical single-day behavior."""
    db = tmp_path / "trader.db"
    _seed_db(db)
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(data_dir, pending=[])

    base = [sys.executable, str(SYNC), "--data-dir", str(data_dir),
            "--db", str(db), "--date", REVIEW_DATE]

    # default: single-day window — only the in-window miss
    proc = subprocess.run(base, capture_output=True, text=True,
                          timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "m-stale" not in proc.stdout
    assert "m-in" in proc.stdout

    # lookback: both
    proc = subprocess.run(
        base + ["--lookback-days", "14"],
        capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "m-stale" in proc.stdout
    assert "m-in" in proc.stdout


def test_dry_run_does_not_mirror_runtime_zone(tmp_path: Path) -> None:
    """--dry-run: no write, no runtime mirror, runtime state untouched."""
    db = tmp_path / "trader.db"
    _seed_db(db)
    mirror = tmp_path / "hindsight-gaps"
    _write_state(mirror, pending=[])
    runtime = tmp_path / "data" / "hindsight-gaps"
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "state.json").write_text("stale\n", encoding="utf-8")

    code, payload = _run_pipeline(tmp_path, mirror, extra=("--dry-run",))
    assert code == 0, payload
    assert code == 0
    assert not payload["hindsight_sync"].get("runtime_mirror_written")
    assert (runtime / "state.json").read_text(encoding="utf-8") == "stale\n"
    # mirror state untouched too (dry-run never writes)
    assert json.loads((mirror / "state.json").read_text(encoding="utf-8"))["pending"] == []
