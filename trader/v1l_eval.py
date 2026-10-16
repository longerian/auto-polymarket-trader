"""#420 V1L: settlement-side backfill of the pre-registered eval rows.

The #421 skeleton froze the per-pair judgement fields at decision
time (``trader.v1l_records.new_eval_row``); this module is the
settlement half — for every settled market it fills G1/G2/G3 from:

- ``v1l-pairs.jsonl`` (write-once paired decision records)
- the arm research artifacts (``live``/``shadow`` ``research_path``,
  v2 schema with ``forecast_probabilities``)
- ``market_resolutions`` (realized 1x2 outcome)
- ``market_snapshots`` (decision-time quotes for G1 market-implied
  + G2 entry; the last pre-kickoff snapshot as the closing line)

Pre-registered judgement calibers (#420 decision rule §4):

- **G1** — research Brier/LogLoss vs market-implied probabilities
  (#231 Gate1 口径). Market-implied = normalized per-outcome quote
  midpoints of the decision-time snapshot.
- **G2** — CLV > 0: decision entry (best ask of the arm's chosen
  outcome, decision-time snapshot) vs the closing line (midpoint of
  the SAME outcome on the last pre-kickoff snapshot);
  ``clv = (close - entry) / entry`` in probability terms — same
  caliber as GEPA ``clv_capture.py`` (entry vs pre-kickoff last
  price, probability 口径), adapted to persisted snapshots instead
  of a live CLOB history fetch.
- **G3** — 扣费 ROI per arm's own paper caliber: the arm's chosen
  outcome (argmax of its probability distribution, deterministic
  home>draw>away tie-break) bought at the decision-time ask,
  settled to 1/0, minus per-share platform fees.

Contract: **idempotent** (a settled eval row is never refilled),
**fail-soft** (a pair missing data keeps ``settled=False`` and gets
an explicit ``skip_reason``; the rest of the log still fills), and
AI 只出对照数据 — ``summarize_v1l_eval`` aggregation and adjudication
semantics stay in ``trader.v1l_records`` (user 终审).
"""

from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

#: Reuse the repo's fee authority for the G3 扣费 caliber (#420 §4).
from trader.fees import PlatformFeeDescriptor, platform_fee_per_share
from trader.models import FootballMarket
from trader.v1l_records import (
    V1L_PAIR_SCHEMA,
    brier_score,
    logloss_score,
    summarize_v1l_eval,
)

#: Polymarket CLOB has no platform fee on football 1X2 as of #420;
#: explicit default so G3 stays deterministic offline. A snapshot
#: payload may override it via its fee descriptor when present.
DEFAULT_FEE_DESCRIPTOR = PlatformFeeDescriptor(
    rate=__import__("decimal").Decimal("0"), exponent=1, taker_only=True
)

_OUTCOMES = ("home", "draw", "away")


#: Retry budget when the log is atomically replaced (os.replace)
#: while a backfill waits on the log-level flock (#430 review P1-1).
_LOCK_RETRIES = 5


class SnapshotPayloadError(Exception):
    """A persisted ``market_snapshots`` payload failed schema validation.

    Data condition, not a programming error: a single corrupted
    snapshot must skip that pair (fail-soft), never abort the log.
    """


def _parse_ts(value: str | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


# ── snapshot / resolution reads (evaluation-side, read-only) ────────────


def _market_resolution(
    conn: sqlite3.Connection, market_id: str
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT winning_outcome, resolved_at FROM market_resolutions "
        "WHERE market_id = ?",
        (market_id,),
    ).fetchone()
    return dict(row) if row is not None else None


def _kickoff(
    conn: sqlite3.Connection, market_id: str
) -> datetime | None:
    row = conn.execute(
        "SELECT starts_at FROM markets WHERE market_id = ?", (market_id,)
    ).fetchone()
    return _parse_ts(row["starts_at"]) if row is not None else None


def _ts_key(ts: datetime) -> str:
    """Canonical storage-side timestamp key (``...Z`` format)."""
    return ts.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _snapshot_at_or_before(
    conn: sqlite3.Connection,
    market_id: str,
    ts: datetime,
    *,
    strict_before: bool = False,
) -> tuple[datetime, FootballMarket] | None:
    """Last persisted snapshot with ``captured_at <= ts``.

    ``strict_before=True`` uses ``captured_at < ts`` (closing-line
    lookup: the pre-kickoff snapshot must precede kickoff, GEPA
    口径 — a snapshot captured exactly at kickoff is NOT a close).
    A payload that fails ``FootballMarket`` validation raises
    :class:`SnapshotPayloadError` (caller maps it to a skip reason).
    """
    op = "<" if strict_before else "<="
    row = conn.execute(
        f"SELECT captured_at, payload_json FROM market_snapshots "
        f"WHERE market_id = ? AND captured_at {op} ? "
        f"ORDER BY captured_at DESC, id DESC LIMIT 1",
        (market_id, _ts_key(ts)),
    ).fetchone()
    if row is None:
        return None
    try:
        market = FootballMarket.model_validate_json(row["payload_json"])
    except ValidationError as exc:
        raise SnapshotPayloadError(
            f"market {market_id}: invalid snapshot payload at "
            f"captured_at={row['captured_at']}: {exc.errors()[:1]}"
        ) from exc
    return _parse_ts(row["captured_at"]), market


# ── per-snapshot projections ────────────────────────────────────────────


def _quote_map(market: FootballMarket) -> dict[str, Any]:
    return {q.outcome.value: q for q in market.quotes}


def _mid(quote: Any) -> float | None:
    bid = quote.best_bid
    ask = quote.best_ask
    if bid is not None and ask is not None:
        return (float(bid) + float(ask)) / 2.0
    if bid is not None:
        return float(bid)
    if ask is not None:
        return float(ask)
    return None


def market_implied_probs(market: FootballMarket) -> dict[str, float] | None:
    """Normalized midpoint vector of a snapshot (#231 Gate1 口径)."""
    quotes = _quote_map(market)
    mids = {o: _mid(quotes[o]) for o in _OUTCOMES if o in quotes}
    if any(mids.get(o) is None for o in _OUTCOMES):
        return None
    total = sum(mids.values())
    if total <= 0:
        return None
    return {o: mids[o] / total for o in _OUTCOMES}


def _entry_ask(market: FootballMarket, outcome: str) -> float | None:
    quotes = _quote_map(market)
    quote = quotes.get(outcome)
    if quote is None or quote.best_ask is None:
        return None
    price = float(quote.best_ask)
    return price if 0 < price < 1 else None


def _chosen_outcome(probs: dict[str, float]) -> str:
    """Deterministic argmax with the v2 stable tie-break (home>draw>away)."""
    return max(_OUTCOMES, key=lambda o: (probs[o], -_OUTCOMES.index(o)))


# ── research loading ────────────────────────────────────────────────────


def _load_probs(research_path: Path) -> dict[str, float] | None:
    """Load a research artifact's forecast probabilities (v2 schema).

    Validation reuses ``load_research_v2_payload`` — a drifted or
    schema-invalid artifact is a data condition (skip), never a crash.
    """
    from trader.research_v2 import ResearchV2Error, load_research_v2_payload

    try:
        payload = json.loads(research_path.read_text(encoding="utf-8"))
        assessment = load_research_v2_payload(payload)
    except (OSError, json.JSONDecodeError, ResearchV2Error, ValueError):
        return None
    fp = assessment.forecast_probabilities
    return {
        "home": float(fp.home),
        "draw": float(fp.draw),
        "away": float(fp.away),
    }


def _resolve_research_path(
    raw: str | None, bases: tuple[Path, ...]
) -> Path | None:
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    for base in bases:
        resolved = base / candidate
        if resolved.is_file():
            return resolved
    return None


# ── backfill ────────────────────────────────────────────────────────────


@dataclass
class BackfillReport:
    logs: int = 0
    pairs_seen: int = 0
    filled: int = 0
    already_settled: int = 0
    skipped: int = 0
    skip_reasons: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "logs": self.logs,
            "pairs_seen": self.pairs_seen,
            "filled": self.filled,
            "already_settled": self.already_settled,
            "skipped": self.skipped,
            "skip_reasons": dict(self.skip_reasons),
            "errors": list(self.errors),
        }


def _fill_eval_row(
    record: dict[str, Any], conn: sqlite3.Connection, bases: tuple[Path, ...]
) -> tuple[dict[str, Any] | None, str | None]:
    """Fill one pair record's eval row. Returns (filled_eval, skip_reason).

    ``None`` eval + a reason = fail-soft skip; ``None``/``None`` never
    happens (every failure path yields a reason).
    """
    market_id = record.get("market_id")
    if not market_id:
        return None, "missing_market_id"

    resolution = _market_resolution(conn, market_id)
    if resolution is None:
        return None, "unresolved_market"
    outcome = str(resolution["winning_outcome"])
    if outcome not in _OUTCOMES:
        return None, f"bad_winning_outcome:{outcome}"

    live_path = _resolve_research_path(
        (record.get("live") or {}).get("research_path"), bases
    )
    shadow_path = _resolve_research_path(
        (record.get("shadow") or {}).get("research_path"), bases
    )
    if live_path is None or shadow_path is None:
        return None, "research_artifact_missing"
    probs_live = _load_probs(live_path)
    probs_v1l = _load_probs(shadow_path)
    if probs_live is None or probs_v1l is None:
        return None, "research_probs_unavailable"

    decided_at = _parse_ts(record.get("decided_at"))
    decision_snap = (
        _snapshot_at_or_before(conn, market_id, decided_at)
        if decided_at is not None
        else None
    )
    if decision_snap is None:
        return None, "decision_snapshot_missing"

    kickoff = _kickoff(conn, market_id)
    close_snap = (
        _snapshot_at_or_before(
            conn, market_id, kickoff, strict_before=True  # GEPA: < kickoff
        )
        if kickoff is not None
        else None
    )

    probs_market = market_implied_probs(decision_snap[1])

    eval_row = record.get("eval") or {}
    eval_row["market_id"] = market_id
    eval_row["pair_key"] = record.get("pair_key")
    eval_row["settled"] = True
    eval_row["outcome"] = outcome
    eval_row["settled_at"] = resolution.get("resolved_at")
    eval_row.pop("skip_reason", None)

    # G1 — Brier/LogLoss vs market implied (#231 Gate1 口径)
    g1 = eval_row.setdefault("g1", {})
    g1["probs_live"] = probs_live
    g1["probs_v1l"] = probs_v1l
    g1["probs_market_implied"] = probs_market
    g1["brier_live"] = brier_score(probs_live, outcome)
    g1["brier_v1l"] = brier_score(probs_v1l, outcome)
    g1["logloss_live"] = logloss_score(probs_live, outcome)
    g1["logloss_v1l"] = logloss_score(probs_v1l, outcome)
    if probs_market is not None:
        g1["brier_market"] = brier_score(probs_market, outcome)
        g1["logloss_market"] = logloss_score(probs_market, outcome)

    # G2 — CLV: decision ask vs pre-kickoff closing mid (GEPA 口径)
    g2 = eval_row.setdefault("g2", {})
    chosen_live = _chosen_outcome(probs_live)
    chosen_v1l = _chosen_outcome(probs_v1l)
    entry_live = _entry_ask(decision_snap[1], chosen_live)
    entry_v1l = _entry_ask(decision_snap[1], chosen_v1l)
    g2["decision_price_live"] = entry_live
    g2["decision_price_v1l"] = entry_v1l
    g2["decision_side_live"] = chosen_live
    g2["decision_side_v1l"] = chosen_v1l
    close_mid_live = close_mid_v1l = None
    if close_snap is not None:
        quotes = _quote_map(close_snap[1])
        if chosen_live in quotes:
            close_mid_live = _mid(quotes[chosen_live])
        if chosen_v1l in quotes:
            close_mid_v1l = _mid(quotes[chosen_v1l])
    g2["pre_kickoff_close_price_live"] = close_mid_live
    g2["pre_kickoff_close_price_v1l"] = close_mid_v1l
    g2["clv_live"] = (
        (close_mid_live - entry_live) / entry_live
        if close_mid_live is not None and entry_live
        else None
    )
    g2["clv_v1l"] = (
        (close_mid_v1l - entry_v1l) / entry_v1l
        if close_mid_v1l is not None and entry_v1l
        else None
    )

    # G3 — 扣费 ROI, each arm's own paper caliber (1 share at ask)
    g3 = eval_row.setdefault("g3", {})
    descriptor = DEFAULT_FEE_DESCRIPTOR
    for arm, chosen, entry in (
        ("live", chosen_live, entry_live),
        ("v1l", chosen_v1l, entry_v1l),
    ):
        if entry is None:
            g3[f"gross_roi_{arm}"] = None
            g3[f"fees_{arm}"] = None
            g3[f"net_roi_{arm}"] = None
            continue
        payout = 1.0 if chosen == outcome else 0.0
        gross = (payout - entry) / entry
        fee = float(
            platform_fee_per_share(
                descriptor,
                price=__import__("decimal").Decimal(str(entry)),
                liquidity_role="taker",
            )
        )
        net = gross - fee
        g3[f"gross_roi_{arm}"] = gross
        g3[f"fees_{arm}"] = fee
        g3[f"net_roi_{arm}"] = net
    net_live = g3.get("net_roi_live")
    net_v1l = g3.get("net_roi_v1l")
    g3["net_roi_excess"] = (
        net_v1l - net_live
        if net_v1l is not None and net_live is not None
        else None
    )

    return eval_row, None


def _rewrite_log_locked(
    log_path: Path, records: list[dict[str, Any]]
) -> None:
    """Atomic whole-file rewrite. Caller holds the log-level flock.

    The tmp file is uniquely named (``mkstemp`` in the log's own
    directory — same filesystem, so ``os.replace`` is atomic) and is
    unlinked on any failure; the shared log path is never opened for
    writing (no truncate window a concurrent reader could observe).
    """
    fd, tmp_name = tempfile.mkstemp(
        dir=log_path.parent, prefix=f"{log_path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for record in records:
                handle.write(
                    json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
                )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, log_path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _backfill_one_log(
    *,
    log_path: Path,
    lock_handle: Any,
    conn: sqlite3.Connection,
    bases: tuple[Path, ...],
    report: BackfillReport,
    dry_run: bool,
) -> BackfillReport:
    """Fill one log's unsettled records; caller holds the log flock."""
    try:
        lock_handle.seek(0)
        records = [
            json.loads(line)
            for line in lock_handle.read().splitlines()
            if line.strip()
        ]
    except (OSError, json.JSONDecodeError) as exc:
        report.errors.append(f"{log_path}: unreadable log ({exc})")
        return report
    changed = False
    for record in records:
        report.pairs_seen += 1
        if record.get("schema") != V1L_PAIR_SCHEMA:
            report.skipped += 1
            report.skip_reasons["unknown_schema"] = (
                report.skip_reasons.get("unknown_schema", 0) + 1
            )
            continue
        eval_row = record.get("eval") or {}
        if eval_row.get("settled"):
            report.already_settled += 1
            continue
        try:
            filled, reason = _fill_eval_row(record, conn, bases)
        except SnapshotPayloadError:
            filled, reason = None, "snapshot_payload_invalid"
        except sqlite3.Error as exc:
            filled, reason = None, f"db_error:{exc}"
        if reason is not None:
            record["eval"] = {**eval_row, "skip_reason": reason}
            report.skipped += 1
            report.skip_reasons[reason] = (
                report.skip_reasons.get(reason, 0) + 1
            )
            changed = True
            continue
        record["eval"] = filled
        report.filled += 1
        changed = True
    if changed and not dry_run:
        _rewrite_log_locked(log_path, records)
    return report


def find_pair_logs(runs_dir: str | Path) -> list[Path]:
    """All ``v1l-pairs.jsonl`` logs under ``runs/<run_id>/``."""
    root = Path(runs_dir)
    if not root.is_dir():
        return []
    return sorted(
        p for p in root.glob("*/v1l-pairs.jsonl") if p.is_file()
    )


def backfill_v1l_eval(
    *,
    runs_dir: str | Path,
    conn: sqlite3.Connection,
    repo_root: str | Path | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> BackfillReport:
    """Backfill every unsettled pair record (idempotent, fail-soft).

    ``dry_run=True`` computes fills/skips but never rewrites a log.

    Concurrency contract (#430 review P1-1): each log's whole
    read→rewrite cycle runs under an **exclusive flock on the log
    file itself** — the SAME lock ``append_paired_decision`` takes —
        so a record appended while a backfill is in flight is always
    read before the rewrite and never clobbered. ``conn`` must use
    ``sqlite3.Row`` rows (name-based access) — asserted below.
    """
    if conn.row_factory is not sqlite3.Row:
        raise TypeError(
            "backfill_v1l_eval requires conn.row_factory = sqlite3.Row "
            "(name-based row access on markets/market_snapshots/"
            "market_resolutions)"
        )
    now = now or datetime.now(UTC)
    bases = [Path(repo_root)] if repo_root else []
    bases.append(Path(runs_dir).parent)
    report = BackfillReport()
    for log_path in find_pair_logs(runs_dir):
        report.logs += 1
        # Log-level exclusive lock covering read→rewrite — the same
        # lock append_paired_decision holds, so concurrent appends
        # serialize with the rewrite instead of being overwritten
        # (#430 review P1-1). "a+" never truncates; we only write to
        # a uniquely-named tmp + os.replace while holding the lock.
        # After acquiring the lock we re-check the handle still IS
        # the live inode (another backfill may have os.replace'd the
        # log while we waited on the now-orphaned inode) and retry
        # on the fresh file otherwise — a stale read can never be
        # the basis of a rewrite.
        for _attempt in range(_LOCK_RETRIES):
            with log_path.open("a+", encoding="utf-8") as lock_handle:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
                try:
                    if (
                        os.stat(log_path).st_ino
                        != os.fstat(lock_handle.fileno()).st_ino
                    ):
                        continue  # replaced under us — reopen new inode
                    report = _backfill_one_log(
                        log_path=log_path,
                        lock_handle=lock_handle,
                        conn=conn,
                        bases=tuple(bases),
                        report=report,
                        dry_run=dry_run,
                    )
                finally:
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
            break
    return report


def v1l_eval_summary(runs_dir: str | Path) -> dict[str, Any]:
    """Aggregate all pair logs' eval rows (pre-registered windows)."""
    rows: list[dict[str, Any]] = []
    for log_path in find_pair_logs(runs_dir):
        for record in load_records_quietly(log_path):
            if isinstance(record.get("eval"), dict):
                rows.append(record["eval"])
    return summarize_v1l_eval(rows)


def load_records_quietly(path: Path) -> list[dict[str, Any]]:
    import logging

    records: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    except (OSError, json.JSONDecodeError):
        logging.getLogger(__name__).warning("unreadable v1l pair log %s", path)
    return records


__all__ = [
    "DEFAULT_FEE_DESCRIPTOR",
    "BackfillReport",
    "SnapshotPayloadError",
    "backfill_v1l_eval",
    "find_pair_logs",
    "market_implied_probs",
    "v1l_eval_summary",
]
