"""#662 (i658 PR-2): bind the T-40~T-30 live gate to the main arm's
T-24 / T-2 decision artifacts.

The live micro-decision is only meaningful for a fixture the main arm
actually has a position chain on: the T-24 strategy plan produced the
contingent decision (candidate direction + optional
``confirmation_conditions``), the T-2 revision refreshed it, and the
live gate re-checks the contingent conditions against the
point-in-time warehouse lanes. This module locates those artifacts
under ``runs/`` for one canonical fixture and returns them in the
shapes :func:`trader.football.live_gate.assemble_delta` /
:func:`trader.football.live_gate.run_micro_decision` consume.

Honesty contract (#662):

- No T-24 recommending candidate for the fixture (within the lookback
  window) → ``None``. The caller (``scripts/live_gate_window.py``)
  writes a ``no-candidate`` observation row and does NOT fabricate a
  decision — if the main arm did not bet the match, the shadow gate
  has nothing to confirm or downgrade.
- A T-24 candidate without a bound T-2 recommendation (no attempt, or
  the latest attempt decided ``no_trade``) is returned with the
  ``t2.status`` flag set; the live gate's object is the T-2-REVISED
  conclusion, so the runner treats that as no-candidate as well.
- Matching keys reuse the ``research_wiring`` fixture-resolution
  convention (display team names + kickoff proximity → canonical
  fixture id, fail-closed on ambiguity) — never a fuzzy guess.

Read-only: this module only reads ``runs/`` JSON artifacts and the
football warehouse. It never touches trader.db and never writes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from trader.football.research_wiring import (
    FIXTURE_MATCH_WINDOW,
    resolve_fixture_for_candidate,
)
from trader.football.timeutil import canonical_utc, to_utc

#: Daily run id shape (``YYYYMMDDTHHMMSSZ``) — lexicographic order IS
#: chronological order, so a name sort is a time sort.
_RUN_ID_RE = re.compile(r"^\d{8}T\d{6}Z$")

#: Main-arm decisions that constitute a position chain worth gating.
_T24_POSITION_DECISIONS = frozenset({"recommend", "trade"})

#: Default lookback: two T-24 scans per day × 7 days. The T-24 horizon
#: is 48h, so any live-gate fixture's owning run is within this range.
DEFAULT_LOOKBACK_RUNS = 14

#: Reason codes the window runner logs on no-candidate observation rows.
NO_T24_CANDIDATE = "no_t24_candidate"
T2_NO_ATTEMPTS = "t2_no_attempts"
T2_NO_RECOMMENDATION = "t2_no_recommendation"

#: Any JSON-object artifact mapping (plans / manifest candidates).
MappingLike = dict[str, Any]


@dataclass(frozen=True)
class T24Binding:
    """The located T-24 contingent decision for one fixture."""

    run_id: str
    candidate_key: str
    market_id: str
    decision: str
    #: plan ``created_at`` — the T-24 decision instant (PIT baseline).
    decision_at: str
    #: ``strategies[0].covered_outcomes[0]`` when a strategy row exists.
    selected_outcome: str | None
    #: researcher-declared live confirmation conditions (may be empty).
    confirmation_conditions: tuple[dict[str, Any], ...]
    plan_path: str


@dataclass(frozen=True)
class T2RevisionBinding:
    """The located T-2 revision for the bound T-24 candidate.

    ``status`` is ``bound`` (the latest pre-decision attempt recommends
    a strategy — ``selected_outcome`` / ``selected_best_ask`` carry the
    revised conclusion the live gate confirms or downgrades),
    ``no_attempts`` (no T-2 attempt directory exists), or
    ``no_recommendation`` (the latest attempt decided ``no_trade``).
    """

    status: str
    decision_at: str | None = None
    market_id: str | None = None
    candidate_key: str | None = None
    selected_outcome: str | None = None
    selected_best_ask: str | None = None
    limit_price: str | None = None
    strategy_id: str | None = None
    decision: str | None = None
    plan_path: str | None = None


@dataclass(frozen=True)
class BoundDecisionChain:
    """Everything the live gate needs from the main-arm decision chain."""

    fixture_id: str
    kickoff_at: str
    t24: T24Binding
    t2: T2RevisionBinding

    def no_candidate_reason(self) -> str | None:
        """Why the shadow gate has nothing to decide, if it does not."""
        if self.t24.decision not in _T24_POSITION_DECISIONS:
            return NO_T24_CANDIDATE
        if self.t2.status == "no_attempts":
            return T2_NO_ATTEMPTS
        if self.t2.status == "no_recommendation":
            return T2_NO_RECOMMENDATION
        return None


def _run_dirs(runs_dir: Path, *, lookback_runs: int) -> list[Path]:
    if not runs_dir.is_dir():
        return []
    ids = sorted(
        (
            entry.name
            for entry in runs_dir.iterdir()
            if entry.is_dir() and _RUN_ID_RE.fullmatch(entry.name)
        ),
        reverse=True,
    )
    return [runs_dir / run_id for run_id in ids[: max(1, lookback_runs)]]


def _load_plan(path: Path) -> dict[str, Any] | None:
    """Tolerant plan reader — a malformed/unreadable artifact is
    skipped (binding continues with older runs), never fatal."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _plan_created_at(plan: MappingLike) -> datetime | None:
    raw = plan.get("created_at")
    if raw is None:
        return None
    try:
        stamp = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else None


def _candidate_kickoff(candidate: MappingLike) -> datetime | None:
    raw = candidate.get("kickoff_utc")
    if raw is None:
        return None
    try:
        stamp = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else None


def _plan_candidates(plan: MappingLike) -> list[dict[str, Any]]:
    candidates = plan.get("candidates")
    if not isinstance(candidates, list):
        return []
    return [c for c in candidates if isinstance(c, dict)]


def _plan_decision_entry(
    plan: MappingLike, candidate_key: str
) -> dict[str, Any] | None:
    for entry in _plan_candidates(plan):
        if entry.get("candidate_key") == candidate_key:
            return entry
    return None


def _manifest_candidate(
    run_dir: Path, candidate_key: str
) -> tuple[dict[str, Any], Any] | None:
    """(raw candidate mapping, DailyCandidate model) for one key.

    ``candidates.json`` is the raw manifest (home/away display names +
    kickoff — everything ``resolve_fixture_for_candidate`` needs); the
    pydantic model is used for name normalization via attribute access.
    """
    raw = _load_plan(run_dir / "candidates.json")
    if raw is None:
        return None
    candidates = raw.get("candidates")
    if not isinstance(candidates, list):
        return None
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        if candidate.get("candidate_key") != candidate_key:
            continue
        try:
            from trader.daily import DailyCandidate

            model = DailyCandidate.model_validate(candidate)
        except Exception:  # noqa: BLE001 — malformed row: skip, not fatal
            return None
        return candidate, model
    return None


def _conditions_of(entry: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    raw = entry.get("confirmation_conditions")
    if not isinstance(raw, list):
        return ()
    conditions: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        if item.get("severity") not in ("downgrade", "abstain"):
            continue
        if item.get("evidence_key") not in ("lineups", "injuries", "weather"):
            continue
        conditions.append(
            {
                "condition_id": str(item.get("condition_id") or ""),
                "description": str(item.get("description") or ""),
                "severity": str(item.get("severity")),
                "evidence_key": str(item.get("evidence_key")),
            }
        )
    return tuple(conditions)


def _selected_outcome(entry: dict[str, Any]) -> str | None:
    strategies = entry.get("strategies")
    if not isinstance(strategies, list) or not strategies:
        return None
    first = strategies[0]
    if not isinstance(first, dict):
        return None
    covered = first.get("covered_outcomes")
    if isinstance(covered, list) and covered:
        return str(covered[0])
    return None


def bind_t24_for_fixture(
    warehouse,
    *,
    runs_dir: str | Path,
    fixture_id: str,
    kickoff_at: str,
    now_utc: str,
    lookback_runs: int = DEFAULT_LOOKBACK_RUNS,
) -> T24Binding | None:
    """Locate the newest pre-``now`` T-24 plan that recommends the fixture.

    Newest-first scan over the run directories: the newest plan whose
    candidate resolves to the canonical fixture wins — that is the main
    arm's current position chain. A newer run that lists the same
    fixture as ``no_trade`` does not cancel an older recommendation by
    itself, so the scan falls through to older recommending runs (the
    T-2 leg of the SAME run then carries the arm's latest revision).
    """
    now = to_utc(canonical_utc(now_utc))
    kickoff = to_utc(canonical_utc(kickoff_at))
    for run_dir in _run_dirs(Path(runs_dir), lookback_runs=lookback_runs):
        plan = _load_plan(run_dir / "strategy-plan.json")
        if plan is None or plan.get("phase", "T24") != "T24":
            continue
        created = _plan_created_at(plan)
        if created is None or not created < now:
            continue  # PIT: only plans that existed before the decision
        for entry in _plan_candidates(plan):
            if entry.get("decision") not in _T24_POSITION_DECISIONS:
                continue
            key = entry.get("candidate_key")
            if not isinstance(key, str) or not key:
                continue
            found = _manifest_candidate(run_dir, key)
            if found is None:
                continue
            _raw, model = found
            candidate_kickoff = _candidate_kickoff(_raw)
            if candidate_kickoff is None:
                continue
            if abs(candidate_kickoff - kickoff) > FIXTURE_MATCH_WINDOW:
                continue  # cheap prefilter before warehouse resolution
            try:
                resolved = resolve_fixture_for_candidate(warehouse, model)
            except (LookupError, ValueError):
                continue  # unresolved/ambiguous display names: not this run
            if resolved != fixture_id:
                continue
            return T24Binding(
                run_id=run_dir.name,
                candidate_key=key,
                market_id=str(entry.get("market_id") or model.market_id),
                decision=str(entry.get("decision")),
                decision_at=canonical_utc(created.isoformat()),
                selected_outcome=_selected_outcome(entry),
                confirmation_conditions=_conditions_of(entry),
                plan_path=str(run_dir / "strategy-plan.json"),
            )
    return None


def bind_t2_revision(
    *,
    runs_dir: str | Path,
    run_id: str,
    candidate_key: str,
    market_id: str,
    now_utc: str,
) -> T2RevisionBinding:
    """Locate the newest pre-``now`` T-2 attempt for the bound candidate.

    Layout conventions (``trader.daily``): per-candidate scoped runs
    live under ``runs/<RUN>/t2/<key>/lineages/<sha>/attempts/<fp>/
    strategy-plan.json`` (the fixed T-2 dispatcher's output); the
    legacy whole-run fallback is ``runs/<RUN>/t2-strategy-plan.json``.
    The newest attempt (by plan ``created_at``) decides the status.
    """
    now = to_utc(canonical_utc(now_utc))
    run_dir = Path(runs_dir) / run_id
    best: tuple[datetime, Path, dict[str, Any], dict[str, Any]] | None = None
    scoped = sorted(
        run_dir.glob(f"t2/{candidate_key}/lineages/*/attempts/*/strategy-plan.json")
    )
    for plan_path in scoped:
        plan = _load_plan(plan_path)
        if plan is None or plan.get("phase", "T2") != "T2":
            continue
        created = _plan_created_at(plan)
        if created is None or not created < now:
            continue
        entry = _plan_decision_entry(plan, candidate_key)
        if entry is None:
            continue
        if best is None or created > best[0]:
            best = (created, plan_path, plan, entry)
    if best is None:
        legacy = _load_plan(run_dir / "t2-strategy-plan.json")
        if legacy is not None and legacy.get("phase", "T2") == "T2":
            created = _plan_created_at(legacy)
            entry = (
                _plan_decision_entry(legacy, candidate_key)
                if created is not None and created < now
                else None
            )
            if entry is not None:
                best = (created, run_dir / "t2-strategy-plan.json", legacy, entry)
    if best is None:
        return T2RevisionBinding(
            status="no_attempts",
            market_id=market_id,
            candidate_key=candidate_key,
        )
    created, plan_path, _plan, entry = best
    decision = str(entry.get("decision") or "")
    if decision not in _T24_POSITION_DECISIONS:
        return T2RevisionBinding(
            status="no_recommendation",
            market_id=market_id,
            candidate_key=candidate_key,
            decision=decision or None,
            decision_at=canonical_utc(created.isoformat()),
            plan_path=str(plan_path),
        )
    ask = None
    limit_price = None
    strategy_id = None
    strategies = entry.get("strategies")
    if isinstance(strategies, list) and strategies:
        first = strategies[0]
        if isinstance(first, dict):
            ask = first.get("current_ask")
            limit_price = first.get("limit_price")
            strategy_id = first.get("strategy_id")
    return T2RevisionBinding(
        status="bound",
        decision_at=canonical_utc(created.isoformat()),
        market_id=str(entry.get("market_id") or market_id),
        candidate_key=candidate_key,
        selected_outcome=_selected_outcome(entry),
        selected_best_ask=None if ask is None else str(ask),
        limit_price=None if limit_price is None else str(limit_price),
        strategy_id=None if strategy_id is None else str(strategy_id),
        decision=decision,
        plan_path=str(plan_path),
    )


def bind_decision_chain(
    warehouse,
    *,
    runs_dir: str | Path,
    fixture_id: str,
    kickoff_at: str,
    now_utc: str,
    lookback_runs: int = DEFAULT_LOOKBACK_RUNS,
) -> BoundDecisionChain | None:
    """Bind the full T-24 → T-2 chain for one live-gate target.

    Returns ``None`` when no T-24 recommending candidate exists for the
    fixture (the caller writes a no-candidate observation row instead
    of a decision). A chain whose T-2 leg is not ``bound`` is still
    returned — the caller checks :meth:`no_candidate_reason`.
    """
    t24 = bind_t24_for_fixture(
        warehouse,
        runs_dir=runs_dir,
        fixture_id=fixture_id,
        kickoff_at=kickoff_at,
        now_utc=now_utc,
        lookback_runs=lookback_runs,
    )
    if t24 is None:
        return None
    t2 = bind_t2_revision(
        runs_dir=runs_dir,
        run_id=t24.run_id,
        candidate_key=t24.candidate_key,
        market_id=t24.market_id,
        now_utc=now_utc,
    )
    return BoundDecisionChain(
        fixture_id=fixture_id,
        kickoff_at=canonical_utc(kickoff_at),
        t24=t24,
        t2=t2,
    )


__all__ = [
    "DEFAULT_LOOKBACK_RUNS",
    "NO_T24_CANDIDATE",
    "T2_NO_ATTEMPTS",
    "T2_NO_RECOMMENDATION",
    "BoundDecisionChain",
    "T24Binding",
    "T2RevisionBinding",
    "bind_decision_chain",
    "bind_t24_for_fixture",
    "bind_t2_revision",
]
