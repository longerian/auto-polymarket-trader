"""Point-in-time snapshot archive from natural production samples.

#138 Stage 3 Done Gate requires that accumulated provider data already
forms a durable snapshot archive: for real fixtures in the warehouse
we build ``FootballFeatureSnapshotV1`` via the Phase A deterministic
builder (fixture + cutoff, market-blind, leakage-validated), persist
the immutable artifact and append the idempotent audit row — WITHOUT
any of it touching production research ``input_refs`` (Stage 3 ban;
Stage 4 baseline-freeze gate still closed).

Cutoffs follow the strategy cadence (T-24h / T-2h before kickoff as
known at decision time), which is exactly the kind of natural sample
Stage 5 will eventually compare regimes on.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta

from trader.football.snapshot import (
    build_snapshot_from_warehouse,
    write_snapshot_artifact,
)
from trader.football.timeutil import canonical_utc, to_utc

#: Strategy research cadence offsets (issue #126 §六): snapshots are
#: archived at the same T-24h / T-2h cutoffs the live research cycle
#: would use, so the archive is a natural production sample.
DEFAULT_CUTOFF_OFFSETS_HOURS = (24.0, 2.0)


@dataclass
class SnapshotArchiveResult:
    fixture_id: str
    decision_cutoff_at: str
    snapshot_hash: str
    artifact_path: str


@dataclass
class ArchiveReport:
    written: list[SnapshotArchiveResult] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _archive_candidate_key(fixture_id: str, decision_cutoff_at: str) -> str:
    """Artifact key disambiguating (fixture, cutoff) evidence files.

    Phase A's writer fixes the filename as
    ``<candidate_key>-football-v1.json``; since one fixture archives
    MULTIPLE cutoffs (T-24h / T-2h), the key must carry both the
    fixture id and a compact cutoff stamp so distinct evidence files
    never collide (immutability is per-(fixture, cutoff)).
    """
    compact = canonical_utc(decision_cutoff_at).replace(
        "+00:00", ""
    ).replace(":", "").replace("-", "").replace("T", "t")
    return f"{fixture_id}-{compact}"


def build_and_persist_snapshot(
    warehouse,
    fixture_id: str,
    decision_cutoff_at: str,
    *,
    runs_dir,
    run_id: str,
    candidate_key: str | None = None,
    now: str | None = None,
) -> SnapshotArchiveResult:
    """Deterministic rebuild + immutable artifact + audit append.

    PR #141 review 5493798191 P0-4 — cross-run idempotence: when the
    (fixture, cutoff) audit key already exists, the snapshot is
    deterministically REBUILT and its hash verified against the
    recorded hash; on match the ORIGINAL canonical artifact path is
    returned and NOTHING new is written (no second artifact under a
    new run_id, no path drift, no duplicate evidence). A hash
    mismatch is real drift and fails closed.
    """
    cutoff_utc = canonical_utc(decision_cutoff_at)
    existing = warehouse.snapshot_evidence(fixture_id, cutoff_utc)
    snapshot = build_snapshot_from_warehouse(
        warehouse, fixture_id, decision_cutoff_at
    )
    assert snapshot.snapshot_hash is not None  # finalized by builder
    if existing is not None:
        recorded_hash, recorded_path = existing
        if recorded_hash != snapshot.snapshot_hash:
            from trader.football.warehouse import SnapshotAuditDriftError

            raise SnapshotAuditDriftError(
                f"snapshot audit drift for {fixture_id!r} @ {cutoff_utc}: "
                f"recorded hash {recorded_hash!r} != rebuilt hash "
                f"{snapshot.snapshot_hash!r}; the warehouse contents "
                "visible at this cutoff changed under an immutable "
                "audit key"
            )
        return SnapshotArchiveResult(
            fixture_id=fixture_id,
            decision_cutoff_at=cutoff_utc,
            snapshot_hash=recorded_hash,
            artifact_path=recorded_path,
        )
    key = candidate_key or _archive_candidate_key(fixture_id, cutoff_utc)
    path = write_snapshot_artifact(
        snapshot,
        runs_dir=runs_dir,
        run_id=run_id,
        candidate_key=key,
    )
    warehouse.record_snapshot(
        canonical_fixture_id=fixture_id,
        decision_cutoff_at=decision_cutoff_at,
        snapshot_hash=snapshot.snapshot_hash,
        artifact_path=str(path),
        now=now or cutoff_utc,
    )
    return SnapshotArchiveResult(
        fixture_id=fixture_id,
        decision_cutoff_at=cutoff_utc,
        snapshot_hash=snapshot.snapshot_hash,
        artifact_path=str(path),
    )


def archive_upcoming_fixture_snapshots(
    warehouse,
    *,
    cutoff_at: str,
    horizon_hours: float = 48.0,
    cutoff_offsets_hours: tuple[float, ...] = DEFAULT_CUTOFF_OFFSETS_HOURS,
    runs_dir,
    run_id: str,
    now: str | None = None,
) -> ArchiveReport:
    """Archive snapshots for every fixture upcoming at ``cutoff_at``.

    For each warehouse fixture whose kickoff (as known at the cutoff)
    lies within ``(cutoff_at, cutoff_at + horizon]``:

    - a snapshot is built + persisted for each T-offset cutoff whose
      instant has both matured (``<= cutoff_at``) AND was plausibly
      knowable (the kickoff revision must be visible at that cutoff —
      fixtures first learned after a T-24 instant cannot have an
      honest T-24 snapshot; they are skipped explicitly, never
      fabricated);
    - an acquisition-instant capture snapshot at ``cutoff_at`` itself
      is always archived, so natural samples accumulate from day one
      even when historical T-offsets predate our fixture knowledge.

    Nothing feeds production research input_refs (Stage 3 ban).
    """
    cutoff_dt = to_utc(canonical_utc(cutoff_at))
    horizon = cutoff_dt + timedelta(hours=horizon_hours)
    now_iso = now or canonical_utc(cutoff_at)
    rows = warehouse.conn.execute(
        "SELECT DISTINCT canonical_fixture_id FROM fixtures"
    ).fetchall()
    report = ArchiveReport()
    for (fixture_id,) in rows:
        kickoff = warehouse.kickoff_as_of(fixture_id, canonical_utc(cutoff_at))
        if kickoff is None:
            report.skipped.append(
                f"{fixture_id}: no kickoff revision visible at cutoff"
            )
            continue
        if (
            warehouse.kickoff_precision_as_of(
                fixture_id, canonical_utc(cutoff_at)
            )
            != "exact"
        ):
            # PR #141 re-review 5494972393 P0-1: a date-only kickoff is
            # an identity/attribution anchor, never a precise instant —
            # and precision is judged from the revision VISIBLE AT THE
            # CUTOFF, not today's latest projection, so a later exact
            # upgrade cannot fabricate precise historical cutoffs.
            report.skipped.append(
                f"{fixture_id}: kickoff_precision != 'exact' "
                "(date-only source row); precise T-offset cutoffs are "
                "unresolved, skipping (no fabricated cutoff)"
            )
            continue
        kickoff_dt = to_utc(kickoff)
        if not (cutoff_dt < kickoff_dt <= horizon):
            continue
        cutoffs = {
            canonical_utc((kickoff_dt - timedelta(hours=offset)).isoformat())
            for offset in cutoff_offsets_hours
        }
        cutoffs.add(canonical_utc(cutoff_at))  # acquisition capture
        for decision_cutoff in sorted(cutoffs):
            decision_dt = to_utc(decision_cutoff)
            if decision_dt > cutoff_dt:
                continue  # that T-offset has not matured yet
            if warehouse.kickoff_as_of(fixture_id, decision_cutoff) is None:
                report.skipped.append(
                    f"{fixture_id}: kickoff not yet known at "
                    f"T-cutoff {decision_cutoff}; skipping (no honest "
                    "snapshot predates our own knowledge)"
                )
                continue
            if (
                warehouse.kickoff_precision_as_of(
                    fixture_id, decision_cutoff
                )
                != "exact"
            ):
                # P0-1 (re-review): the revision visible AT this
                # T-cutoff was date-only (the exact time was only
                # published later) — minting this T-offset from the
                # now-exact kickoff would be hindsight.
                report.skipped.append(
                    f"{fixture_id}: kickoff_precision != 'exact' at "
                    f"T-cutoff {decision_cutoff} (date-only as known "
                    "then); skipping (no fabricated T-offset)"
                )
                continue
            report.written.append(
                build_and_persist_snapshot(
                    warehouse,
                    fixture_id,
                    decision_cutoff,
                    runs_dir=runs_dir,
                    run_id=run_id,
                    now=now_iso,
                )
            )
    return report


__all__ = [
    "DEFAULT_CUTOFF_OFFSETS_HOURS",
    "ArchiveReport",
    "SnapshotArchiveResult",
    "archive_upcoming_fixture_snapshots",
    "build_and_persist_snapshot",
]
