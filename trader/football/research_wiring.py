"""Issue #126 Phase D (second slice): wire FootballFeatureSnapshotV1
into the T-24 research delegation inputs — behind a default-OFF flag.

Scope guard (unchanged from the first slice): nothing here touches the
T-2 execution chain, the risk ledger, or the V1/V2 decision logic
itself. The feature snapshot ONLY enters the RESEARCH INPUT (envelope
``input_refs`` + a structured feature block in the prompt). V1 derived
stats inherit the new caliber automatically only after the production
switch is flipped by an explicit user ruling (#126 regime B gate).

Regime contract (declared in #126/#110):

- **regime A (legacy)** — every T-24 delegation produced while the
  ``feature_snapshot_in_research`` flag is OFF. Old data is never
  deleted or rewritten; head-to-head reporting merely SEGMENTS by
  regime.
- **regime B (new caliber)** — starts at the FIRST T-24 scan after
  (wiring PR merged + flag flipped). Cohort counts restart from zero
  under regime B and regime A stays archived.

fail-closed: a snapshot build failure (unknown fixture, rebuild drift,
missing kickoff revision, ambiguous resolution, provider error) NEVER
blocks the delegation and NEVER fabricates an empty snapshot — the
research proceeds without the feature block and the failure is
recorded as ``feature_snapshot_status="build_failed:<reason>"``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from trader.football.alias_fuzzy import MANUAL_OVERRIDES, resolve_team_fuzzy
from trader.football.features import (
    UnknownFixtureError,
    build_feature_snapshot_v1,
    persist_feature_snapshot_v1,
)
from trader.football.identity import canonical_team_id
from trader.football.team_aliases import resolve_display_team
from trader.football.warehouse import FeatureSnapshotDriftError

#: input_refs entry type for a FootballFeatureSnapshotV1 reference.
FEATURE_SNAPSHOT_INPUT_REF_TYPE = "football_feature_snapshot_v1"

#: research regime marker while the flag is OFF (legacy caliber).
RESEARCH_REGIME_A = "A"
#: research regime marker once the flag is ON (new caliber start;
#: cohort counting restarts from zero and accumulates anew).
RESEARCH_REGIME_B = "B"

#: Honesty note injected next to the feature block. The snapshot is
#: PIT-honest: a feature that was not knowable/collected at
#: decision_at is ``null`` with a machine-readable ``reason`` — never
#: zero-filled, never fabricated. The producer must relay nulls
#: verbatim.
FEATURE_SNAPSHOT_HONESTY_NOTE = (
    "FootballFeatureSnapshotV1 (point-in-time, decision_at cutoff). "
    "Fields may be null with a machine-readable 'reason' — data was "
    "missing/not collected at decision time. Report missing data "
    "honestly as null; NEVER invent, infer, or zero-fill a value."
)

#: Kickoff proximity window for candidate→fixture resolution: the
#: canonical fixture's kickoff revision (as visible now) must match
#: the candidate's market kickoff within this window. Wide enough to
#: absorb reschedules between market listing and T-24, narrow enough
#: to keep the pairing unique.
FIXTURE_MATCH_WINDOW = timedelta(hours=36)

#: Status prefix for fail-closed snapshot build outcomes.
BUILD_FAILED_PREFIX = "build_failed:"


def _resolve_canonical_team_id(
    warehouse,
    display_name: str,
    *,
    competition_id: str | None = None,
) -> str:
    """Display name (e.g. Polymarket's "RC Celta de Vigo") →
    warehouse canonical team id (e.g. ``celta``).

    Four-step, fail-closed (#427 widened the pre-fuzzy contract by
    explicit user ruling — the lab-verified tiers 3-4 close the
    ``build_failed:fixture_unresolved`` root cause where only ~34% of
    market display names resolved):

    0. #427 auditable ``MANUAL_OVERRIDES`` errata table (exact
       display-name → warehouse name) — checked FIRST (#429 review
       P3-2: a curated, human-verified correction must outrank every
       heuristic tier, never be shadowed by a lucky slug/alias hit);
    1. naive slug — if the identity slug of the display name IS a
       warehouse canonical team id (``Celta`` → ``celta``), use it;
    2. curated alias-group resolution against the warehouse ``teams``
       table names (shared table with the api-football cold-start,
       ``trader.football.team_aliases``) — exactly one 100-score match
       wins; zero ⇒ fall through, several ⇒ ``ValueError``;
    3. #427 auditable ``MANUAL_OVERRIDES`` errata table (exact
       display-name → warehouse name);
    4. #427 deterministic token-fuzzy fallback (stopword-stripped
       token overlap, competition-scoped when the market league is
       mappable) — fail-closed on both miss and ambiguity.

    Read through the warehouse connection (existing API surface) —
    no hardcoded DB path in the resolver.
    """
    # tier 0 (#429 review P3-2): auditable manual overrides win over
    # every heuristic tier — exact display-name match only. A target
    # name absent from the warehouse team set falls through to the
    # normal tiers below (fail-closed, never a hard stop here).
    override_target = MANUAL_OVERRIDES.get(display_name)
    if override_target is not None:
        override_rows = warehouse.conn.execute(
            "SELECT canonical_team_id FROM teams WHERE name = ?",
            (override_target,),
        ).fetchall()
        if len(override_rows) == 1:
            return str(override_rows[0][0])
        if len(override_rows) > 1:
            raise ValueError(
                f"team_ambiguous: manual override target "
                f"{override_target!r} matches "
                f"{len(override_rows)} warehouse teams"
            )
    slug = canonical_team_id(display_name)
    row = warehouse.conn.execute(
        "SELECT canonical_team_id FROM teams WHERE canonical_team_id = ?",
        (slug,),
    ).fetchone()
    if row is not None:
        return str(row[0])
    if competition_id is not None:
        team_rows = warehouse.conn.execute(
            """
            SELECT DISTINCT t.canonical_team_id, t.name
            FROM teams t JOIN fixtures f
              ON f.home_team_id = t.canonical_team_id
             OR f.away_team_id = t.canonical_team_id
            WHERE f.competition_id = ?
            """,
            (competition_id,),
        ).fetchall()
    else:
        team_rows = warehouse.conn.execute(
            "SELECT canonical_team_id, name FROM teams"
        ).fetchall()
    teams = [(str(r[0]), str(r[1])) for r in team_rows]
    try:
        return resolve_display_team(display_name, teams)
    except LookupError:
        # #427 tiers 3-4: the deterministic curated table missed —
        # fall through to the auditable errata + token-fuzzy tiers
        # (still fail-closed: miss ⇒ LookupError, tie ⇒ ValueError).
        team_id, _name, _method = resolve_team_fuzzy(
            display_name, teams, competition_id=competition_id
        )
        return team_id


def resolve_fixture_for_candidate(
    warehouse,
    candidate,
    *,
    match_window: timedelta = FIXTURE_MATCH_WINDOW,
) -> str:
    """Resolve the canonical fixture id for one T-24 market candidate.

    The market candidate carries display team names + a kickoff, never
    a canonical fixture id, so resolution is by (canonical home team,
    canonical away team, kickoff proximity). Display names that do not
    slug-match a warehouse team id ("RC Celta de Vigo", "Manchester
    United FC", ...) are resolved through the curated alias groups
    (issue #126 — 2026-09-12 run went 8/8 ``fixture_unresolved`` on
    exactly this gap). Fail-closed ambiguity:

    - no fixture row for the pairing → ``LookupError`` (unresolved)
    - team name unresolvable → ``LookupError`` (fail-closed: the
      #427 fuzzy tier also refuses silent guesses)
    - no kickoff revision visible → ``LookupError``
    - multiple fixtures in the window (e.g. a double header) →
      ``ValueError`` (ambiguous — never silently pick one)
    """
    from trader.football.alias_fuzzy import market_competition_id

    competition_id = market_competition_id(
        getattr(candidate, "competition", None)
    )
    home_id = _resolve_canonical_team_id(
        warehouse, candidate.home_team, competition_id=competition_id
    )
    away_id = _resolve_canonical_team_id(
        warehouse, candidate.away_team, competition_id=competition_id
    )
    rows = warehouse.conn.execute(
        """
        SELECT canonical_fixture_id FROM fixtures
        WHERE home_team_id = ? AND away_team_id = ?
        """,
        (home_id, away_id),
    ).fetchall()
    if not rows:
        raise LookupError(
            "fixture_unresolved: no warehouse fixture for "
            f"{home_id} vs {away_id} "
            f"(raw: {candidate.home_team!r} vs {candidate.away_team!r})"
        )
    kickoff = candidate.kickoff_utc
    if not isinstance(kickoff, datetime):
        kickoff = datetime.fromisoformat(str(kickoff))
    matches: list[str] = []
    for (fixture_id,) in rows:
        observed = warehouse.kickoff_as_of(fixture_id, "9999-12-31T00:00:00+00:00")
        if observed is None:
            continue
        try:
            kickoff_at = datetime.fromisoformat(observed)
        except ValueError:
            continue
        if kickoff_at.tzinfo is None:
            continue
        if abs(kickoff_at - kickoff) <= match_window:
            matches.append(fixture_id)
    if not matches:
        raise LookupError(
            "fixture_unresolved: no kickoff revision within the match "
            f"window for {home_id} vs {away_id} "
            f"(raw: {candidate.home_team!r} vs {candidate.away_team!r})"
        )
    if len(matches) > 1:
        raise ValueError(
            f"fixture_ambiguous: {len(matches)} fixtures match "
            f"{home_id} vs {away_id} near {kickoff.isoformat()} "
            f"(raw: {candidate.home_team!r} vs {candidate.away_team!r})"
        )
    return matches[0]


def build_candidate_feature_snapshot(
    warehouse,
    candidate,
    *,
    now: datetime,
) -> dict[str, Any]:
    """Build + persist the feature snapshot for ONE T-24 candidate.

    Returns the wiring envelope consumed by the T-24 delegation:

    - success: ``{"status": "ok", "regime": "B", "input_ref": {...},
      "feature_snapshot": <payload>}``
    - fail-closed: ``{"status": "build_failed:<reason>", "regime":
      "B", "input_ref": None, "feature_snapshot": None}`` — the caller
      proceeds WITHOUT the feature block.

    Never raises: every failure mode is converted into a
    ``build_failed`` status so a snapshot problem can never block the
    research delegation itself.
    """
    from trader.football.timeutil import canonical_utc

    decision_at = canonical_utc(now.isoformat())
    try:
        fixture_id = resolve_fixture_for_candidate(warehouse, candidate)
    except LookupError as exc:
        return _failed(
            str(exc).split(":", 1)[0] or "fixture_unresolved",
            exc=exc,
            candidate=candidate,
        )
    except ValueError as exc:
        return _failed(
            str(exc).split(":", 1)[0] or "fixture_ambiguous",
            exc=exc,
            candidate=candidate,
        )
    try:
        payload = build_feature_snapshot_v1(
            warehouse, fixture_id=fixture_id, decision_at=decision_at
        )
        persist_feature_snapshot_v1(warehouse, payload, now=decision_at)
    except UnknownFixtureError as exc:
        return _failed("unknown_fixture", exc=exc, candidate=candidate)
    except FeatureSnapshotDriftError as exc:
        return _failed("snapshot_drift", exc=exc, candidate=candidate)
    except Exception as exc:  # noqa: BLE001 — fail-closed, never block
        return _failed(
            f"build_error:{type(exc).__name__}", exc=exc, candidate=candidate
        )
    return {
        "status": "ok",
        "regime": RESEARCH_REGIME_B,
        "input_ref": {
            "type": FEATURE_SNAPSHOT_INPUT_REF_TYPE,
            "fixture_id": payload["fixture_id"],
            "decision_at": payload["decision_at"],
            "payload_hash": payload["payload_hash"],
        },
        "feature_snapshot": payload,
    }


def _failed(
    reason: str,
    *,
    exc: BaseException | None = None,
    candidate: Any = None,
) -> dict[str, Any]:
    """Fail-closed wiring result (issue #281 PR-A diagnostics).

    Existing keys (status/regime/input_ref/feature_snapshot) keep their
    exact pre-#281 shape; the ``detail`` block is ADDITIVE so callers
    and tests that only read the old fields are unaffected. It carries
    the raw market display-name pair (previously only canonical ids
    reached the error string, and nothing at all reached the wiring
    envelope) plus the underlying exception message — enough to triage
    a ``fixture_unresolved`` without re-deriving the candidate.
    """
    detail: dict[str, Any] = {
        # stable shape (issue #281 review P3-3): keys always present,
        # ``None`` when the candidate/exception is unavailable — an
        # early failure (candidate=None) still yields a triageable
        # detail block instead of an empty dict.
        "raw_home": None,
        "raw_away": None,
        "kickoff_utc": None,
        "message": None,
    }
    if candidate is not None:
        detail["raw_home"] = getattr(candidate, "home_team", None)
        detail["raw_away"] = getattr(candidate, "away_team", None)
        detail["kickoff_utc"] = getattr(candidate, "kickoff_utc", None)
    if exc is not None:
        detail["message"] = str(exc)
    return {
        "status": f"{BUILD_FAILED_PREFIX}{reason}",
        "regime": RESEARCH_REGIME_B,
        "input_ref": None,
        "feature_snapshot": None,
        "detail": detail,
    }


def attach_feature_snapshot(
    envelope: dict[str, Any],
    wiring: dict[str, Any] | None,
) -> None:
    """Attach the feature-snapshot wiring to a T-24 envelope (in place).

    ``wiring=None`` (flag OFF) leaves the envelope byte-identical to
    the pre-wiring shape — zero prompt change while the flag is OFF.
    With wiring present (flag ON, regime B):

    - ``research_regime`` is always stamped ("B");
    - on ``status == "ok"``: ``input_refs`` gains the snapshot
      reference (fixture_id + decision_at + payload_hash) and
      ``feature_snapshot`` carries the full payload next to the
      honesty note;
    - on ``build_failed:*``: NO feature block and NO input_ref are
      injected — the failure status alone is stamped
      (``feature_snapshot_status``) so audits can segment honest
      regime-B-without-snapshot delegations.
    """
    if wiring is None:
        return
    envelope["research_regime"] = wiring.get("regime", RESEARCH_REGIME_B)
    envelope["feature_snapshot_status"] = wiring.get("status", "unknown")
    if wiring.get("input_ref") is not None:
        refs = list(envelope.get("input_refs") or [])
        refs.append(dict(wiring["input_ref"]))
        envelope["input_refs"] = refs
        envelope["feature_snapshot"] = wiring["feature_snapshot"]
        # #427: an arm may carry its own honesty note (V1S saturated
        # block); default stays the #126 FootballFeatureSnapshotV1 note.
        envelope["feature_snapshot_note"] = (
            wiring.get("note") or FEATURE_SNAPSHOT_HONESTY_NOTE
        )


__all__ = [
    "BUILD_FAILED_PREFIX",
    "FEATURE_SNAPSHOT_HONESTY_NOTE",
    "FEATURE_SNAPSHOT_INPUT_REF_TYPE",
    "FIXTURE_MATCH_WINDOW",
    "RESEARCH_REGIME_A",
    "RESEARCH_REGIME_B",
    "attach_feature_snapshot",
    "build_candidate_feature_snapshot",
    "resolve_fixture_for_candidate",
]
