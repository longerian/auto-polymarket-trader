"""#658 first slice: the T-40~T-30 live micro-decision gate (SHADOW).

The four-stage pre-kickoff decision chain (#658): T-24 produces a
contingent decision (candidate direction + optional confirmation
conditions, ``trader.daily.ConfirmationCondition``), T-2 revises it,
and THIS module is the new final stage — a lightweight micro decision
fired when a fixture is 40→30 minutes from kickoff, when official
lineups are published and the #603 rt-supply observations (lineups /
injuries / short-range weather) are actually in the warehouse.

Phase-1 scope (frozen interfaces, rule engine + placeholder LLM hook):

- ``select_targets`` — fixtures kicking off inside the
  [kickoff−40min, kickoff−30min] window, scope big-five ∪ {ucl}
  (UEL stays out: the bigballs lineups mapping has no uel, so a uel
  fixture would permanently ride the data-gap downgrade path — left
  documented in the issue rather than half-collected).
- ``assemble_delta`` — PIT reads of the lineups / injuries / weather
  lanes at the decision instant plus the same lanes at the T-24
  baseline, and the increment between them (injuries added/removed,
  lineups published/not-published, weather short-range change).
- ``run_micro_decision`` — the LLM call point. Phase 1 runs structured
  rules; ``llm_decide`` is an injectable hook whose output contract is
  frozen here (three-state + reason + data_gaps + confidence_delta +
  executed_price_hint + abstain_ground). Wiring the hook to the real
  research channel is a later PR — this module only freezes the
  interface and the output contract.
- ``record_live_gate_decision`` — shadow ledger write (bookkeeping
  only; there is NO execution path anywhere in this module).

PIT red line (#658): every observation consumed was
``observed_at < decision instant`` AND ``fetched_at < decision
instant`` — STRICTLY before. The SQL prefilter admits ``<=`` and every
visible row is then re-asserted in Python on parsed instants, so a
boundary-equal timestamp raises :class:`PITViolationError` instead of
silently leaking into the decision. A PIT violation is a
decision-system integrity failure: the window runner records an
``abstain`` bundle for it (the only legitimate abstain ground besides
malformed inputs / LLM-hook failure).

Downgrade-not-abstain iron rule (#658): data gaps — lineups not yet
published, missing injuries/weather observations, fixture outside the
collection scope, an unobservable confirmation condition — may only
DOWNGRADE (keep the T-2-revised conclusion at a reduced stake); the
rule engine and the LLM-output coercion both enforce it structurally.
``abstain`` is reserved for the decision system's own failures.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from trader.football.timeutil import canonical_utc, to_utc

#: Decision + collection scope: big five + ucl (#658 first-phase ruling).
#: Keep in sync with scripts/bigballs_lineups_window.py and
#: scripts/rt_weather_window.py (the collecting windows); UEL is
#: deliberately absent (see module docstring).
LIVE_GATE_COMPETITIONS = frozenset(
    {"eng.1", "ger.1", "esp.1", "ita.1", "fra.1", "ucl"}
)

#: The live decision window, minutes before kickoff: [T-40, T-30].
WINDOW_MINUTES_BEFORE = 40.0
WINDOW_MINUTES_AFTER = 30.0

#: Decision bundle contract version (frozen output shape, #658 phase 1).
LIVE_GATE_SCHEMA_VERSION = 1

#: Phase-1 rule-engine source tag (vs the future llm hook source).
RULE_ENGINE_SOURCE = "rule-engine-v1"
LLM_HOOK_SOURCE = "llm-hook"

#: Coarse rule-engine confidence deltas. Confirm never fabricates a
#: positive boost — "no new adverse evidence" is not new confidence.
_CONFIDENCE_DELTA_CONFIRM = Decimal("0")
_CONFIDENCE_DELTA_DOWNGRADE = Decimal("-0.25")
_CONFIDENCE_DELTA_ABSTAIN = Decimal("-1")

#: Phase-1 weather-worsening heuristic (structured rule, conservative):
#: precipitation at kickoff hour up by >= 1.0 mm/h or wind up by
#: >= 5 m/s vs the T-24 baseline read. The LLM wiring replaces the
#: weighing later; the numbers only feed the rule engine's downgrade.
_WEATHER_PRECIPITATION_WORSE_MM = Decimal("1.0")
_WEATHER_WIND_WORSE_MS = Decimal("5")

#: The three legal actions.
ACTIONS = ("confirm", "downgrade", "abstain")

#: Data-gap reason codes the iron rule recognizes (any of these alone
#: can never produce an abstain).
GAP_LINEUPS_NO_OBSERVATION = "lineups_no_observation"
GAP_LINEUPS_NOT_PUBLISHED = "lineups_not_published"
GAP_LINEUPS_FETCH_FAILED = "lineups_fetch_failed"
GAP_INJURIES_NO_OBSERVATION = "injuries_no_observation"
GAP_INJURIES_NOT_FRESH = "injuries_not_fresh"
GAP_INJURIES_BASELINE_MISSING = "injuries_baseline_missing"
GAP_WEATHER_NO_OBSERVATION = "weather_no_observation"
GAP_WEATHER_NOT_FRESH = "weather_not_fresh"
GAP_OUT_OF_SCOPE = "fixture_out_of_collection_scope"


class PITViolationError(RuntimeError):
    """A warehouse observation violates the #658 PIT red line.

    ``observed_at`` / ``fetched_at`` must be STRICTLY before the
    decision instant (a boundary-equal timestamp included, a naive
    timestamp unparseable as an instant included). Integrity failure of
    the decision inputs → the caller records an ``abstain`` bundle,
    never a fabricated read.
    """


class MalformedDeltaError(RuntimeError):
    """assemble_delta output does not match the frozen delta contract."""


@dataclass(frozen=True)
class LiveGateTarget:
    """One fixture selected into the live window."""

    fixture_id: str
    competition_id: str
    kickoff_at: str
    home_team_id: str
    away_team_id: str
    home_name: str
    away_name: str


@dataclass(frozen=True)
class LiveGateDecision:
    """The frozen three-state decision bundle contract (#658 phase 1)."""

    fixture_id: str
    decided_at: str
    action: str
    reason: str
    data_gaps: tuple[str, ...]
    confidence_delta: str
    executed_price_hint: str | None
    triggered_conditions: tuple[dict[str, str], ...]
    source: str
    kickoff_at: str = ""
    competition_id: str = ""
    baseline_at: str = ""
    schema_version: int = LIVE_GATE_SCHEMA_VERSION

    def to_payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "fixture_id": self.fixture_id,
            "competition_id": self.competition_id,
            "kickoff_at": self.kickoff_at,
            "decided_at": self.decided_at,
            "baseline_at": self.baseline_at,
            "action": self.action,
            "reason": self.reason,
            "data_gaps": list(self.data_gaps),
            "confidence_delta": self.confidence_delta,
            "executed_price_hint": self.executed_price_hint,
            "triggered_conditions": [dict(c) for c in self.triggered_conditions],
            "source": self.source,
        }


# ---------------------------------------------------------------------------
# PIT reads (strict red line)
# ---------------------------------------------------------------------------


def _pit_latest(
    warehouse,
    *,
    fixture_id: str,
    feature_key: str,
    decision_at: str,
) -> dict | None:
    """PIT-latest observation for one fixture lane, STRICTLY pre-decision.

    Mirrors the ``trader/football/features.py`` consumer semantics
    (observed_at + fetched_at cutoffs, deterministic oldest-first
    order) with the #658 strict boundary: the SQL prefilter admits
    ``<=`` and every visible row is then re-asserted ``<`` in Python on
    PARSED instants — so a boundary-equal or offset-confused timestamp
    raises :class:`PITViolationError` rather than silently entering the
    decision (lexicographic SQL comparison alone cannot guarantee that).
    """
    cutoff = canonical_utc(decision_at)
    rows = warehouse.conn.execute(
        """
        SELECT observed_at, provider, provider_entity_id, fetched_at,
               provider_updated_at, source_status, raw_payload_hash,
               value_json
        FROM feature_observations
        WHERE entity_type = 'fixture' AND entity_id = ? AND feature_key = ?
          AND observed_at <= ? AND fetched_at <= ?
        ORDER BY observed_at ASC, fetched_at ASC, id ASC
        """,
        (fixture_id, feature_key, cutoff, cutoff),
    ).fetchall()
    history = [
        {
            "observed_at": r[0],
            "provider": r[1],
            "provider_entity_id": r[2],
            "fetched_at": r[3],
            "provider_updated_at": r[4],
            "source_status": r[5],
            "raw_payload_hash": r[6],
            "value_json": r[7],
        }
        for r in rows
    ]
    for obs in history:
        assert_pit(obs, decision_at=decision_at, fixture_id=fixture_id,
                   feature_key=feature_key)
    return history[-1] if history else None


def assert_pit(
    obs: Mapping[str, Any],
    *,
    decision_at: str,
    fixture_id: str,
    feature_key: str,
) -> None:
    """Assert the #658 red line for one observation (strict ``<``)."""
    decision = to_utc(canonical_utc(decision_at))
    for stamp in ("observed_at", "fetched_at"):
        raw = obs.get(stamp)
        try:
            instant = to_utc(canonical_utc(str(raw)))
        except (TypeError, ValueError) as exc:
            raise PITViolationError(
                f"fixture {fixture_id!r} lane {feature_key!r}: unparsable "
                f"{stamp}={raw!r} — cannot prove it precedes the decision "
                f"instant {decision_at!r}"
            ) from exc
        if not instant < decision:
            raise PITViolationError(
                f"fixture {fixture_id!r} lane {feature_key!r}: {stamp}="
                f"{raw!r} is not STRICTLY before the decision instant "
                f"{decision_at!r} (#658 PIT red line)"
            )


# ---------------------------------------------------------------------------
# target selection
# ---------------------------------------------------------------------------


def select_targets(
    warehouse,
    *,
    now_utc: str,
    scope: frozenset[str] = LIVE_GATE_COMPETITIONS,
    window_minutes: tuple[float, float] = (
        WINDOW_MINUTES_BEFORE,
        WINDOW_MINUTES_AFTER,
    ),
) -> list[LiveGateTarget]:
    """Fixtures kicking off inside [now+window_end, now+window_start].

    Default window (T-40, T-30): a fixture whose kickoff is 30–40
    minutes away. Deterministic order (kickoff, fixture id). The gate
    never selects a fixture already inside T-30 — after the window the
    final call belongs to whatever fired inside it (each firing is its
    own ledger attempt; a cron gap is visible as a missing attempt, not
    papered over by a late decision).
    """
    now = to_utc(canonical_utc(now_utc))
    start = canonical_utc(
        (now + timedelta(minutes=window_minutes[1])).isoformat()
    )
    end = canonical_utc(
        (now + timedelta(minutes=window_minutes[0])).isoformat()
    )
    placeholders = ",".join("?" for _ in scope)
    rows = warehouse.conn.execute(
        f"""
        SELECT f.canonical_fixture_id, f.competition_id, f.kickoff_at,
               f.home_team_id, f.away_team_id,
               (SELECT t.name FROM teams t
                 WHERE t.canonical_team_id = f.home_team_id),
               (SELECT t.name FROM teams t
                 WHERE t.canonical_team_id = f.away_team_id)
        FROM fixtures f
        WHERE f.kickoff_at >= ? AND f.kickoff_at <= ?
          AND f.competition_id IN ({placeholders})
        ORDER BY f.kickoff_at ASC, f.canonical_fixture_id ASC
        """,
        (start, end, *sorted(scope)),
    ).fetchall()
    return [
        LiveGateTarget(
            fixture_id=str(r[0]),
            competition_id=str(r[1]),
            kickoff_at=canonical_utc(str(r[2])),
            home_team_id=str(r[3]),
            away_team_id=str(r[4]),
            home_name=str(r[5] or r[3]),
            away_name=str(r[6] or r[4]),
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# lane states (consumer-side shapes aligned with features.py)
# ---------------------------------------------------------------------------


def _lineups_state(
    warehouse, target: LiveGateTarget, cutoff_at: str
) -> dict[str, Any]:
    """Consumer shape mirrors ``features._lineups_feature`` (per-side
    published booleans by team-name match) plus the starter identity
    the contingent lineups conditions are weighed against."""
    obs = _pit_latest(
        warehouse,
        fixture_id=target.fixture_id,
        feature_key="lineups",
        decision_at=cutoff_at,
    )
    if obs is None:
        return {
            "home_published": None,
            "away_published": None,
            "starters": None,
            "formation": None,
            "observed_at": None,
            "reason": "no_lineups_observation_visible_at_decision_at",
        }
    if obs["source_status"] == "fetch_failed":
        return {
            "home_published": None,
            "away_published": None,
            "starters": None,
            "formation": None,
            "observed_at": obs["observed_at"],
            "reason": "lineups_fetch_failed_at_decision_at",
        }
    published = (
        obs["source_status"] == "fresh" and obs["value_json"] is not None
    )
    state: dict[str, Any] = {
        "home_published": False,
        "away_published": False,
        "starters": None,
        "formation": None,
        "observed_at": obs["observed_at"],
        "reason": None,
    }
    if published:
        try:
            value = json.loads(obs["value_json"])
        except (TypeError, ValueError) as exc:
            raise MalformedDeltaError(
                f"malformed lineups payload for {target.fixture_id}: {exc}"
            ) from exc
        names = {
            str((side or {}).get("team") or "").lower(): key
            for key, side in (value or {}).items()
            if isinstance(side, dict)
        }
        state["starters"] = {}
        state["formation"] = {}
        for side_key, side in (value or {}).items():
            if not isinstance(side, dict):
                continue
            team_name = str(side.get("team") or "")
            canonical_side = names.get(team_name.lower())
            if canonical_side is None:
                continue  # never guess side attribution
            state[f"{canonical_side}_published"] = True
            state["starters"][canonical_side] = [
                str(p.get("player") or p.get("player_id") or "")
                for p in (side.get("starters") or [])
                if isinstance(p, dict)
            ]
            formation = side.get("formation")
            if formation is not None:
                state["formation"][canonical_side] = str(formation)
    return state


def _injuries_state(
    warehouse, target: LiveGateTarget, cutoff_at: str
) -> dict[str, Any]:
    """Consumer shape mirrors ``features._injuries_feature`` (per-side
    counts by team-name attribution, unmatched names counted
    separately) plus the record identity the add/remove diff needs."""
    obs = _pit_latest(
        warehouse,
        fixture_id=target.fixture_id,
        feature_key="injuries",
        decision_at=cutoff_at,
    )
    if obs is None:
        return {
            "home_count": None,
            "away_count": None,
            "unattributed_count": None,
            "records": None,
            "observed_at": None,
            "reason": "no_injuries_observation_visible_at_decision_at",
        }
    if obs["source_status"] != "fresh" or obs["value_json"] is None:
        return {
            "home_count": None,
            "away_count": None,
            "unattributed_count": None,
            "records": None,
            "observed_at": obs["observed_at"],
            "reason": (
                "injuries_observation_not_fresh_at_decision_at:"
                f"{obs['source_status']}"
            ),
        }
    records: list[dict[str, Any]] = []
    try:
        parsed = json.loads(obs["value_json"])
    except (TypeError, ValueError) as exc:
        raise MalformedDeltaError(
            f"malformed injuries payload for {target.fixture_id}: {exc}"
        ) from exc
    if isinstance(parsed, list):
        records = [r for r in parsed if isinstance(r, dict)]
    names = {
        target.home_name.lower(): "home",
        target.away_name.lower(): "away",
    }
    counts = {"home": 0, "away": 0, "unattributed": 0}
    attributed: list[dict[str, Any]] = []
    for record in records:
        side = names.get(str(record.get("team") or "").lower())
        if side is None:
            counts["unattributed"] += 1
            continue  # counted, never guessed into a side
        counts[side] += 1
        attributed.append(
            {
                "side": side,
                "player_id": record.get("player_id"),
                "player": record.get("player"),
                "type": record.get("type"),
                "reason": record.get("reason"),
            }
        )
    return {
        "home_count": counts["home"],
        "away_count": counts["away"],
        "unattributed_count": counts["unattributed"],
        "records": sorted(
            attributed,
            key=lambda r: (
                r["side"], str(r.get("player") or ""), str(r.get("player_id") or "")
            ),
        ),
        "observed_at": obs["observed_at"],
        "reason": None,
    }


def _weather_state(
    warehouse, target: LiveGateTarget, cutoff_at: str
) -> dict[str, Any]:
    """Kickoff-hour forecast values (open-meteo consumer shape)."""
    obs = _pit_latest(
        warehouse,
        fixture_id=target.fixture_id,
        feature_key="weather",
        decision_at=cutoff_at,
    )
    if obs is None:
        return {
            "values": None,
            "observed_at": None,
            "reason": "no_weather_observation_visible_at_decision_at",
        }
    if obs["source_status"] != "fresh" or obs["value_json"] is None:
        return {
            "values": None,
            "observed_at": obs["observed_at"],
            "reason": (
                "weather_observation_not_fresh_at_decision_at:"
                f"{obs['source_status']}"
            ),
        }
    try:
        values = json.loads(obs["value_json"])
    except (TypeError, ValueError) as exc:
        raise MalformedDeltaError(
            f"malformed weather payload for {target.fixture_id}: {exc}"
        ) from exc
    if not isinstance(values, dict):
        values = None
    return {
        "values": values,
        "observed_at": obs["observed_at"],
        "reason": None,
    }


def _injuries_diff(
    baseline: Mapping[str, Any], current: Mapping[str, Any]
) -> dict[str, Any]:
    """Added/removed injury records vs the T-24 baseline read.

    Honest shortage: without a computable baseline (no fresh T-24
    injuries observation) the diff is null + a flag — never an
    invented "no change"."""
    if baseline.get("records") is None or current.get("records") is None:
        return {"added": [], "removed": [], "computable": False}

    def key(record: Mapping[str, Any]) -> tuple[str, str]:
        return (
            str(record.get("side") or ""),
            str(record.get("player_id") or record.get("player") or ""),
        )

    base_keys = {key(r) for r in baseline["records"]}
    now_keys = {key(r) for r in current["records"]}
    added = [
        dict(r)
        for r in current["records"]
        if key(r) in now_keys - base_keys
    ]
    removed = [
        dict(r)
        for r in baseline["records"]
        if key(r) in base_keys - now_keys
    ]
    return {
        "added": sorted(added, key=lambda r: key(r)),
        "removed": sorted(removed, key=lambda r: key(r)),
        "computable": True,
    }


def _weather_change(
    baseline: Mapping[str, Any], current: Mapping[str, Any]
) -> dict[str, Any]:
    """Short-range weather change vs the T-24 baseline (phase-1
    heuristic inputs; ``materially_worse`` feeds the rule engine)."""
    base_values = baseline.get("values")
    now_values = current.get("values")
    if not isinstance(base_values, dict) or not isinstance(now_values, dict):
        return {"computable": False, "materially_worse": False}

    def _num(mapping: Mapping[str, Any], key: str) -> Decimal | None:
        try:
            value = mapping.get(key)
            return None if value is None else Decimal(str(value))
        except Exception:  # noqa: BLE001 — honest missing, never a crash
            return None

    precip_base = _num(base_values, "precipitation")
    precip_now = _num(now_values, "precipitation")
    wind_base = _num(base_values, "wind_speed_10m")
    wind_now = _num(now_values, "wind_speed_10m")
    precip_delta = (
        precip_now - precip_base
        if precip_now is not None and precip_base is not None
        else None
    )
    wind_delta = (
        wind_now - wind_base
        if wind_now is not None and wind_base is not None
        else None
    )
    materially_worse = (
        precip_delta is not None
        and precip_delta >= _WEATHER_PRECIPITATION_WORSE_MM
    ) or (
        wind_delta is not None and wind_delta >= _WEATHER_WIND_WORSE_MS
    )
    return {
        "computable": True,
        "precipitation_delta": None
        if precip_delta is None
        else str(precip_delta),
        "wind_delta": None if wind_delta is None else str(wind_delta),
        "materially_worse": materially_worse,
    }


# ---------------------------------------------------------------------------
# delta assembly
# ---------------------------------------------------------------------------


def assemble_delta(
    warehouse,
    target: LiveGateTarget,
    *,
    now_utc: str,
    t24_decision: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble the live-vs-T24 increment for one fixture.

    ``t24_decision`` carries the T-24 baseline instant as
    ``decision_at`` (plus, in later wiring, the contingent conditions
    and revision context). Phase-1 callers without the bound finalize
    timestamp may omit it: the documented fallback baseline is
    kickoff−24h — a pure PIT window boundary, never presented as the
    actual T-24 decision.
    """
    decision_at = canonical_utc(now_utc)
    kickoff = canonical_utc(target.kickoff_at)
    if t24_decision and t24_decision.get("decision_at"):
        baseline_at = canonical_utc(str(t24_decision["decision_at"]))
    else:
        baseline_at = canonical_utc(
            (to_utc(kickoff) - timedelta(hours=24)).isoformat()
        )

    data_gaps: list[str] = []
    if target.competition_id not in LIVE_GATE_COMPETITIONS:
        data_gaps.append(GAP_OUT_OF_SCOPE)

    lineups = _lineups_state(warehouse, target, decision_at)
    lineups_baseline = _lineups_state(warehouse, target, baseline_at)
    injuries = _injuries_state(warehouse, target, decision_at)
    injuries_baseline = _injuries_state(warehouse, target, baseline_at)
    weather = _weather_state(warehouse, target, decision_at)
    weather_baseline = _weather_state(warehouse, target, baseline_at)

    # decision-time lane availability (the iron-rule gap domain)
    if lineups["reason"] == "no_lineups_observation_visible_at_decision_at":
        data_gaps.append(GAP_LINEUPS_NO_OBSERVATION)
    elif lineups["reason"] == "lineups_fetch_failed_at_decision_at":
        data_gaps.append(GAP_LINEUPS_FETCH_FAILED)
    elif lineups["reason"] is None and not (
        lineups["home_published"] and lineups["away_published"]
    ):
        data_gaps.append(GAP_LINEUPS_NOT_PUBLISHED)
    if injuries["reason"] == "no_injuries_observation_visible_at_decision_at":
        data_gaps.append(GAP_INJURIES_NO_OBSERVATION)
    elif injuries["reason"] is not None:
        data_gaps.append(GAP_INJURIES_NOT_FRESH)
    if weather["reason"] == "no_weather_observation_visible_at_decision_at":
        data_gaps.append(GAP_WEATHER_NO_OBSERVATION)
    elif weather["reason"] is not None:
        data_gaps.append(GAP_WEATHER_NOT_FRESH)

    injuries_diff = _injuries_diff(injuries_baseline, injuries)
    if not injuries_diff["computable"] and (
        GAP_INJURIES_NO_OBSERVATION not in data_gaps
        and GAP_INJURIES_NOT_FRESH not in data_gaps
    ):
        # current read is fine but the baseline is not computable: the
        # add/remove increment is honestly unknown
        data_gaps.append(GAP_INJURIES_BASELINE_MISSING)

    weather_change = _weather_change(weather_baseline, weather)

    return {
        "schema_version": LIVE_GATE_SCHEMA_VERSION,
        "fixture_id": target.fixture_id,
        "competition_id": target.competition_id,
        "kickoff_at": kickoff,
        "home": target.home_name,
        "away": target.away_name,
        "decision_at": decision_at,
        "baseline_at": baseline_at,
        "baseline_source": (
            "t24_decision"
            if t24_decision and t24_decision.get("decision_at")
            else "kickoff_minus_24h_fallback"
        ),
        "lineups": lineups,
        "lineups_baseline": lineups_baseline,
        "injuries": injuries,
        "injuries_baseline": injuries_baseline,
        "injuries_diff": injuries_diff,
        "weather": weather,
        "weather_baseline": weather_baseline,
        "weather_change": weather_change,
        "data_gaps": data_gaps,
    }


def _decision_time_gaps(delta: Mapping[str, Any]) -> list[str]:
    """Gap codes in the delta that are decision-time lane gaps (vs
    baseline-only shortages which the caller already separated)."""
    return [
        gap
        for gap in delta.get("data_gaps", [])
        if gap != GAP_INJURIES_BASELINE_MISSING
    ]


# ---------------------------------------------------------------------------
# the micro decision (LLM call point, phase-1 rules + frozen hook)
# ---------------------------------------------------------------------------

#: Frozen phase-1 ``llm_decide`` hook contract (#658):
#:   llm_decide(payload: dict) -> dict with EXACTLY the three-state
#:   output fields — action ("confirm"|"downgrade"|"abstain"), reason
#:   (str), data_gaps (list[str]), confidence_delta (number in
#:   [-1, 1]), executed_price_hint (decimal string or null), and, when
#:   action == "abstain", abstain_ground == "system_failure" (an
#:   abstain without that explicit ground is structurally coerced to a
#:   downgrade — the iron rule is enforced in code, not prompted).
#: The payload argument carries this module's assembled delta, the
#: T-24 contingent conditions, and the T-2 revision context.
LLMDecideHook = Callable[[dict], dict]


def _abstain(
    delta: Mapping[str, Any], reason: str, source: str
) -> LiveGateDecision:
    """System-failure abstain — the ONLY abstain construction."""
    return LiveGateDecision(
        fixture_id=str(delta.get("fixture_id") or ""),
        decided_at=str(delta.get("decision_at") or ""),
        kickoff_at=str(delta.get("kickoff_at") or ""),
        competition_id=str(delta.get("competition_id") or ""),
        baseline_at=str(delta.get("baseline_at") or ""),
        action="abstain",
        reason=reason,
        data_gaps=tuple(delta.get("data_gaps") or ()),
        confidence_delta=str(_CONFIDENCE_DELTA_ABSTAIN),
        executed_price_hint=None,
        triggered_conditions=(),
        source=source,
    )


def _downgrade(
    delta: Mapping[str, Any],
    reason: str,
    gaps: Sequence[str],
    triggered: Sequence[Mapping[str, Any]],
) -> LiveGateDecision:
    return LiveGateDecision(
        fixture_id=str(delta.get("fixture_id") or ""),
        decided_at=str(delta.get("decision_at") or ""),
        kickoff_at=str(delta.get("kickoff_at") or ""),
        competition_id=str(delta.get("competition_id") or ""),
        baseline_at=str(delta.get("baseline_at") or ""),
        action="downgrade",
        reason=reason,
        data_gaps=tuple(dict.fromkeys(gaps)),
        confidence_delta=str(_CONFIDENCE_DELTA_DOWNGRADE),
        executed_price_hint=_price_hint(delta),
        triggered_conditions=tuple(dict(c) for c in triggered),
        source=RULE_ENGINE_SOURCE,
    )


def _confirm(delta: Mapping[str, Any]) -> LiveGateDecision:
    return LiveGateDecision(
        fixture_id=str(delta.get("fixture_id") or ""),
        decided_at=str(delta.get("decision_at") or ""),
        kickoff_at=str(delta.get("kickoff_at") or ""),
        competition_id=str(delta.get("competition_id") or ""),
        baseline_at=str(delta.get("baseline_at") or ""),
        action="confirm",
        reason=(
            "all lanes observable and clean: lineups published, no "
            "injuries increment vs the T-24 baseline, weather not "
            "materially worse; no contingent condition violated"
        ),
        data_gaps=(),
        confidence_delta=str(_CONFIDENCE_DELTA_CONFIRM),
        executed_price_hint=_price_hint(delta),
        triggered_conditions=(),
        source=RULE_ENGINE_SOURCE,
    )


def system_failure_decision(
    target: LiveGateTarget,
    *,
    now_utc: str,
    reason: str,
) -> LiveGateDecision:
    """The honest abstain for a decision-system failure (#658).

    Used when ``assemble_delta`` itself failed (PIT violation /
    malformed payloads): there is no assembled delta to decide on, so
    the bundle carries the target identity, the failure reason, and
    the abstain action — the only legitimate abstain ground. The
    ledger row exists so the shadow comparison sees the missed final
    call instead of a silently absent one.
    """
    decided_at = canonical_utc(now_utc)
    return LiveGateDecision(
        fixture_id=target.fixture_id,
        decided_at=decided_at,
        kickoff_at=canonical_utc(target.kickoff_at),
        competition_id=target.competition_id,
        baseline_at="",
        action="abstain",
        reason=f"decision-system failure: {reason}",
        data_gaps=(),
        confidence_delta=str(_CONFIDENCE_DELTA_ABSTAIN),
        executed_price_hint=None,
        triggered_conditions=(),
        source=RULE_ENGINE_SOURCE,
    )


def _price_hint(delta: Mapping[str, Any]) -> str | None:
    """Phase-1 price hint: carry the T-2 revision's selected-outcome
    ask verbatim when the caller bound one — never fabricated, never
    refreshed (the live reprice belongs to the execution-slippage
    design, not this module)."""
    revision = delta.get("t2_revision")
    if not isinstance(revision, Mapping):
        return None
    ask = revision.get("selected_best_ask")
    if ask is None:
        return None
    try:
        return str(Decimal(str(ask)))
    except Exception:  # noqa: BLE001 — malformed hint is dropped
        return None


def _validate_delta_shape(delta: Mapping[str, Any]) -> None:
    required = (
        "fixture_id",
        "decision_at",
        "data_gaps",
        "lineups",
        "injuries_diff",
        "weather_change",
    )
    missing = [key for key in required if key not in delta]
    if missing:
        raise MalformedDeltaError(
            f"delta missing required keys {missing!r} — refusing to "
            "decide on a malformed bundle"
        )


def _structural_signals(
    delta: Mapping[str, Any],
) -> tuple[list[dict[str, str]], bool]:
    """Phase-1 structured adverse signals (condition-independent):
    returns (triggered entries, any_adverse)."""
    triggered: list[dict[str, str]] = []
    adverse = False
    diff = delta.get("injuries_diff") or {}
    if diff.get("computable") and diff.get("added"):
        triggered.append(
            {
                "condition_id": "structural:injuries-added",
                "severity": "downgrade",
                "evidence_key": "injuries",
                "detail": (
                    f"{len(diff['added'])} injury record(s) added vs the "
                    "T-24 baseline (phase-1 rules cannot weigh importance; "
                    "any addition downgrades)"
                ),
            }
        )
        adverse = True
    change = delta.get("weather_change") or {}
    if change.get("materially_worse"):
        triggered.append(
            {
                "condition_id": "structural:weather-worse",
                "severity": "downgrade",
                "evidence_key": "weather",
                "detail": (
                    "short-range weather materially worse vs the T-24 "
                    "baseline read "
                    f"(precipitation_delta={change.get('precipitation_delta')}, "
                    f"wind_delta={change.get('wind_delta')})"
                ),
            }
        )
        adverse = True
    return triggered, adverse


def _lane_has_gap(gaps: Sequence[str], evidence_key: str) -> str | None:
    prefix = {
        "lineups": ("lineups_",),
        "injuries": ("injuries_",),
        "weather": ("weather_",),
    }.get(evidence_key)
    if prefix is None:
        return None
    for gap in gaps:
        if gap.startswith(prefix):
            return gap
    return None


def run_micro_decision(
    delta: Mapping[str, Any],
    t24_contingent: Sequence[Mapping[str, Any]] | None = None,
    t2_revision: Mapping[str, Any] | None = None,
    *,
    llm_decide: LLMDecideHook | None = None,
) -> LiveGateDecision:
    """The T-40~T-30 micro decision (#658 phase 1).

    Three-state output: ``confirm`` (keep the T-2-revised conclusion),
    ``downgrade`` (keep it at a reduced stake — the ONLY legal outcome
    for data gaps), ``abstain`` (decision-system failure only: malformed
    delta, LLM-hook crash, or contract-violating LLM output).

    Phase-1 rule engine (``llm_decide`` not given):

    - any decision-time lane gap (lineups not published / missing or
      non-fresh injuries or weather / out-of-scope fixture) →
      downgrade, gaps recorded verbatim in the bundle;
    - an injuries addition vs the T-24 baseline, or materially worse
      short-range weather → downgrade (structural signals);
    - a T-24 confirmation condition whose evidence lane is MISSING →
      downgrade regardless of its declared severity (iron rule);
    - a T-24 confirmation condition with declared severity ``abstain``
      on a lane where a structural adverse signal fired → abstain is
      permitted (observable evidence, not a gap);
    - otherwise → confirm. Observable-but-semantically-unweighable
      conditions (natural language the phase-1 rules cannot parse)
      count as not violated — their semantic weighing is the later
      LLM wiring's job, never guessed here.
    """
    try:
        _validate_delta_shape(delta)
    except MalformedDeltaError as exc:
        # a malformed bundle cannot even honestly carry fixture fields;
        # degrade to the emptiest honest abstain
        if isinstance(delta, Mapping) and delta.get("fixture_id"):
            return _abstain(delta, f"malformed delta: {exc}", RULE_ENGINE_SOURCE)
        raise
    enriched = dict(delta)
    if t2_revision is not None:
        enriched["t2_revision"] = dict(t2_revision)

    if llm_decide is not None:
        return _run_llm_decision(
            enriched, llm_decide, t24_contingent, t2_revision
        )

    gaps = list(_decision_time_gaps(enriched))
    triggered, adverse = _structural_signals(enriched)
    conditions = list(t24_contingent or ())
    abstain_ground: str | None = None

    for condition in conditions:
        evidence_key = str(condition.get("evidence_key") or "")
        gap = _lane_has_gap(gaps, evidence_key)
        if gap is not None:
            # iron rule: an unobservable condition downgrades even when
            # its declared severity is abstain
            gaps.append(
                f"condition_evidence_missing:{condition.get('condition_id')}"
            )
            triggered.append(
                {
                    "condition_id": str(condition.get("condition_id") or ""),
                    "severity": "downgrade",
                    "evidence_key": evidence_key,
                    "detail": (
                        f"condition evidence lane unavailable ({gap}); "
                        "iron rule downgrade overrides declared severity "
                        f"{condition.get('severity')!r}"
                    ),
                }
            )
            continue
        if condition.get("severity") != "abstain":
            # a downgrade-severity condition on an observable lane adds
            # nothing beyond the structural signals below; a natural-
            # language condition the phase-1 rules cannot semantically
            # weigh counts as not violated (never guessed).
            continue
        lane_adverse = any(
            entry.get("evidence_key") == evidence_key for entry in triggered
        )
        if lane_adverse:
            triggered.append(
                {
                    "condition_id": str(condition.get("condition_id") or ""),
                    "severity": "abstain",
                    "evidence_key": evidence_key,
                    "detail": (
                        "condition violated on observable evidence: "
                        f"{condition.get('description') or ''}"
                    ),
                }
            )
            abstain_ground = str(condition.get("condition_id") or "")

    if abstain_ground is not None:
        return LiveGateDecision(
            fixture_id=str(enriched.get("fixture_id") or ""),
            decided_at=str(enriched.get("decision_at") or ""),
            kickoff_at=str(enriched.get("kickoff_at") or ""),
            competition_id=str(enriched.get("competition_id") or ""),
            baseline_at=str(enriched.get("baseline_at") or ""),
            action="abstain",
            reason=(
                "contingent condition "
                f"{abstain_ground!r} violated on observable evidence "
                "(declared severity abstain)"
            ),
            data_gaps=tuple(dict.fromkeys(gaps)),
            confidence_delta=str(_CONFIDENCE_DELTA_ABSTAIN),
            executed_price_hint=_price_hint(enriched),
            triggered_conditions=tuple(dict(c) for c in triggered),
            source=RULE_ENGINE_SOURCE,
        )

    if gaps:
        return _downgrade(
            enriched,
            (
                "data gaps (lineups/injuries/weather/scope): iron rule "
                "keeps the T-2-revised conclusion at a reduced stake — "
                "gap-grounded abstain is structurally impossible"
            ),
            gaps,
            triggered,
        )
    if adverse:
        return _downgrade(
            enriched,
            "structural adverse live signal(s) vs the T-24 baseline",
            gaps,
            triggered,
        )
    return _confirm(enriched)


def _run_llm_decision(
    enriched: Mapping[str, Any],
    llm_decide: LLMDecideHook,
    t24_contingent: Sequence[Mapping[str, Any]] | None,
    t2_revision: Mapping[str, Any] | None,
) -> LiveGateDecision:
    """LLM path with the frozen output contract + iron-rule coercion."""
    payload = {
        "contract": {
            "action_domain": list(ACTIONS),
            "iron_rule": (
                "data gaps may only downgrade; abstain requires "
                "abstain_ground='system_failure'"
            ),
            "confidence_delta_range": [-1, 1],
        },
        "delta": dict(enriched),
        "t24_contingent": [dict(c) for c in (t24_contingent or ())],
        "t2_revision": dict(t2_revision) if t2_revision else None,
    }
    try:
        raw = llm_decide(payload)
    except Exception as exc:  # noqa: BLE001 — hook failure is system failure
        return _abstain(
            enriched,
            f"llm hook system failure: {type(exc).__name__}",
            LLM_HOOK_SOURCE,
        )
    if not isinstance(raw, Mapping):
        return _abstain(
            enriched, "llm output contract violation: not an object",
            LLM_HOOK_SOURCE,
        )
    action = raw.get("action")
    if action not in ACTIONS:
        return _abstain(
            enriched,
            f"llm output contract violation: action {action!r}",
            LLM_HOOK_SOURCE,
        )
    reason = raw.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return _abstain(
            enriched, "llm output contract violation: missing reason",
            LLM_HOOK_SOURCE,
        )
    llm_gaps = raw.get("data_gaps") or []
    if not isinstance(llm_gaps, list) or not all(
        isinstance(g, str) for g in llm_gaps
    ):
        return _abstain(
            enriched,
            "llm output contract violation: data_gaps not a string list",
            LLM_HOOK_SOURCE,
        )
    try:
        confidence_delta = Decimal(str(raw.get("confidence_delta", 0)))
    except Exception:  # noqa: BLE001
        return _abstain(
            enriched,
            "llm output contract violation: confidence_delta not numeric",
            LLM_HOOK_SOURCE,
        )
    if not (Decimal(-1) <= confidence_delta <= Decimal(1)):
        return _abstain(
            enriched,
            "llm output contract violation: confidence_delta out of [-1,1]",
            LLM_HOOK_SOURCE,
        )
    raw_hint = raw.get("executed_price_hint")
    price_hint: str | None = None
    if raw_hint is not None:
        try:
            price_hint = str(Decimal(str(raw_hint)))
        except Exception:  # noqa: BLE001
            return _abstain(
                enriched,
                "llm output contract violation: executed_price_hint not "
                "a decimal string",
                LLM_HOOK_SOURCE,
            )

    coerced = False
    final_action = action
    if action == "abstain":
        if raw.get("abstain_ground") != "system_failure":
            # iron rule, enforced structurally: an abstain without the
            # explicit system-failure ground is a data-gap-flavored
            # abstain → downgrade
            final_action = "downgrade"
            coerced = True

    triggered = [
        {
            "condition_id": "llm",
            "severity": final_action,
            "evidence_key": "llm",
            "detail": reason,
        }
    ]
    if coerced:
        triggered[0]["detail"] += (
            " [iron-rule coercion: abstain without abstain_ground="
            "system_failure downgraded]"
        )
    return LiveGateDecision(
        fixture_id=str(enriched.get("fixture_id") or ""),
        decided_at=str(enriched.get("decision_at") or ""),
        kickoff_at=str(enriched.get("kickoff_at") or ""),
        competition_id=str(enriched.get("competition_id") or ""),
        baseline_at=str(enriched.get("baseline_at") or ""),
        action=final_action,
        reason=reason if not coerced else (
            f"{reason} (iron-rule coerced abstain→downgrade: no "
            "system_failure ground)"
        ),
        data_gaps=tuple(dict.fromkeys(llm_gaps)),
        confidence_delta=str(
            confidence_delta
            if not coerced
            else min(confidence_delta, _CONFIDENCE_DELTA_DOWNGRADE)
        ),
        executed_price_hint=price_hint,
        triggered_conditions=tuple(triggered),
        source=LLM_HOOK_SOURCE,
    )


# ---------------------------------------------------------------------------
# shadow ledger write
# ---------------------------------------------------------------------------


def record_live_gate_decision(
    store,
    *,
    delta: Mapping[str, Any],
    decision: LiveGateDecision,
    market_id: str | None = None,
) -> int:
    """Write one shadow decision bundle to the live-gate ledger.

    Lineage follows the T-2 bundle convention: ``live:<fixture>:
    <attempt>`` with an attempt ordinal per window firing; an
    idempotent retry of the same occurrence (same ``decided_at``)
    reuses its attempt and republishes identical bytes via the
    ledger's insert-or-verify contract.
    """
    attempt = store.next_live_gate_attempt(
        fixture_id=decision.fixture_id, decided_at=decision.decided_at
    )
    return store.record_live_gate(
        lineage_key=f"live:{decision.fixture_id}:{attempt}",
        attempt=attempt,
        fixture_id=decision.fixture_id,
        market_id=market_id,
        competition_id=decision.competition_id or None,
        kickoff_at=decision.kickoff_at
        or str(delta.get("kickoff_at") or ""),
        decided_at=decision.decided_at,
        baseline_at=decision.baseline_at
        or str(delta.get("baseline_at") or ""),
        action=decision.action,
        reason=decision.reason,
        data_gaps=list(decision.data_gaps),
        triggered_conditions=[
            dict(c) for c in decision.triggered_conditions
        ],
        confidence_delta=decision.confidence_delta,
        executed_price_hint=decision.executed_price_hint,
        delta=dict(delta),
        decision_source=decision.source,
        schema_version=decision.schema_version,
    )


__all__ = [
    "ACTIONS",
    "GAP_INJURIES_BASELINE_MISSING",
    "GAP_INJURIES_NO_OBSERVATION",
    "GAP_INJURIES_NOT_FRESH",
    "GAP_LINEUPS_FETCH_FAILED",
    "GAP_LINEUPS_NO_OBSERVATION",
    "GAP_LINEUPS_NOT_PUBLISHED",
    "GAP_OUT_OF_SCOPE",
    "GAP_WEATHER_NO_OBSERVATION",
    "GAP_WEATHER_NOT_FRESH",
    "LIVE_GATE_COMPETITIONS",
    "LIVE_GATE_SCHEMA_VERSION",
    "LLM_HOOK_SOURCE",
    "LLMDecideHook",
    "RULE_ENGINE_SOURCE",
    "LiveGateDecision",
    "LiveGateTarget",
    "MalformedDeltaError",
    "PITViolationError",
    "WINDOW_MINUTES_AFTER",
    "WINDOW_MINUTES_BEFORE",
    "assemble_delta",
    "assert_pit",
    "record_live_gate_decision",
    "run_micro_decision",
    "select_targets",
    "system_failure_decision",
]
