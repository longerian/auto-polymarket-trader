"""Issue #253: experience-loop wiring for the v2 (edge_sized_v2) chain.

The #215 lesson registry (`lessons.json` / `lesson-events.jsonl`)
previously fed only the V1 loop (evolution evidence → proposals).
This module closes the loop for V2 in both directions:

1. ``research_lesson_context`` — retrieve validated lessons relevant
   to a T-24 candidate's league (same retrieval mechanism as the V1
   consumer in ``trader.evolution_evidence._collect_validated_lessons``:
   ``LessonRegistry.usable_lessons()``, i.e. only
   ``usable_as_evolution_evidence`` projections rebuilt from the
   hash-chain-verified event log) and project them onto a strict
   whitelist so the injected prompt block is market-blind by
   construction. Attached to the v2 T-24 envelope as
   ``experience_context`` (``trader.market_blind.build_t24_envelope_v2``),
   which re-runs ``assert_market_blind`` over the whole envelope
   before writing it — defense in depth.

2. ``emit_v2_shadow_lesson_event`` — after a v2 market settles, emit
   a structured ``lesson_created`` event into the registry (same
   schema / event conventions as every other lesson: hash-chained
   ``lesson-events.jsonl`` append + projection rebuild) capturing the
   shadow forecast-vs-outcome calibration observation. The payload
   carries ONLY model-authored probabilities and the realized
   outcome — never decision-time market fields (``q_mid`` /
   ``best_bid`` / ``best_ask`` / ``spread`` / market Brier…).
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from trader.market_blind import (
    FORBIDDEN_MARKET_CONTEXT_KEYS,
    assert_market_blind,
)

logger = logging.getLogger(__name__)

#: Default registry root — same default as the `lessons` CLI (#215).
DEFAULT_V2_LESSON_REGISTRY_DIR = Path("data/lesson-registry")

#: Polymarket competition slug → football warehouse league id (the
#: ``population.league`` namespace used by lesson hypotheses).
COMPETITION_LEAGUE_MAP: dict[str, str] = {
    "epl": "eng.1",
    "lal": "esp.1",
    "bun": "ger.1",
    "sea": "ita.1",
    "fl1": "fra.1",
    "kor": "kor.1",
    "bra": "bra.1",
}

#: Whitelist of projection fields allowed into the market-blind
#: research prompt. Anything outside this projection (validation
#: artifacts, effect numerics, lineage…) never reaches the producer.
INJECTABLE_LESSON_FIELDS = (
    "lesson_id",
    "lesson_type",
    "statement",
    "support_status",
    "valid_until",
)

#: Cap per delegation — the prompt block stays small and reviewable.
MAX_INJECTED_LESSONS = 5

#: Origin marker for v2 shadow-review lessons (dedup key).
V2_SHADOW_REVIEW_ORIGIN_PREFIX = "v2-shadow-review"


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def _text_mentions_market_price(serialized: str) -> str | None:
    """Return the forbidden key name if *serialized* text mentions one.

    ``assert_market_blind`` denies by KEY NAME only (values are
    arbitrary research text). Injected statements are free text, so
    this lexical backstop scans the serialized projection for any
    forbidden market-price token before it reaches the prompt.
    """
    lowered = serialized.lower()
    for key in FORBIDDEN_MARKET_CONTEXT_KEYS:
        # single-letter keys ("q") are key-name denies only — as
        # substrings they would match almost any prose.
        if len(key) >= 2 and key in lowered:
            return key
    return None


def research_lesson_context(
    registry_dir: str | Path,
    competition: str,
    *,
    now: str | None = None,
    max_lessons: int = MAX_INJECTED_LESSONS,
) -> dict[str, Any] | None:
    """Retrieve league-relevant validated lessons for a T-24 prompt.

    Reuses the V1 consumption mechanism (``LessonRegistry.usable_lessons``
    — hash-chain-verified projection, only
    ``usable_as_evolution_evidence`` lessons) and filters to the
    candidate's league. Returns ``None`` (never raises) when the
    registry is missing/unreadable or nothing matches — a lesson
    problem must never block the research delegation itself.
    """
    league = COMPETITION_LEAGUE_MAP.get(str(competition).strip().lower())
    if league is None:
        return None
    try:
        from trader.lessons.registry import LessonRegistry

        entries = LessonRegistry(registry_dir).usable_lessons(now=now)
    except Exception:  # noqa: BLE001 — fail-open, delegation never blocks
        logger.debug(
            "v2 lesson retrieval failed for league %s (registry %s)",
            league,
            registry_dir,
            exc_info=True,
        )
        return None
    selected: list[dict[str, Any]] = []
    for entry in entries:
        population = (entry.get("hypothesis") or {}).get("population") or {}
        if population.get("league") != league:
            continue
        item = {
            key: entry[key]
            for key in INJECTABLE_LESSON_FIELDS
            if entry.get(key) is not None
        }
        # Market-blind guards: (a) key-name scan of the projected
        # mapping, (b) lexical scan of the serialized text — a
        # statement that mentions a market-price token is dropped.
        assert_market_blind(item)
        if _text_mentions_market_price(repr(item)) is not None:
            logger.warning(
                "lesson %s statement mentions a market-price token — "
                "excluded from market-blind injection (issue #253)",
                entry.get("lesson_id"),
            )
            continue
        selected.append(item)
        if len(selected) >= max_lessons:
            break
    if not selected:
        return None
    context = {
        "source": "lesson-registry",
        "selection": f"league:{league}",
        "note": (
            "validated observational lessons relevant to this league; "
            "contains no decision-time market data"
        ),
        "lessons": selected,
    }
    assert_market_blind(context)
    return context


def _brier_from_praw(p_raw: dict[str, Any], winning: str) -> Decimal:
    total = Decimal("0")
    for outcome in ("home", "draw", "away"):
        actual = Decimal("1") if outcome == winning else Decimal("0")
        total += (Decimal(str(p_raw[outcome])) - actual) ** 2
    return total


def emit_v2_shadow_lesson_event(
    registry_dir: str | Path,
    *,
    market_id: str,
    settled_forecast_rows: list[dict[str, Any]],
    now: str | None = None,
) -> dict[str, Any] | None:
    """Emit a structured v2 shadow-review lesson into the registry.

    One ``lesson_created`` event per settled market (idempotent: the
    origin marker ``v2-shadow-review:<market_id>`` dedupes re-settled
    markets — the registry is append-only, so a duplicate is skipped
    rather than re-appended). The frozen hypothesis follows the #215
    ``model_calibration`` spec contract (metric ``calibration_error``,
    constant comparator); the payload carries only model-authored
    ``p_raw`` and the realized outcome — no market fields.
    """
    rows = [
        row
        for row in settled_forecast_rows
        if row.get("outcome") and row.get("settled_at")
    ]
    if not rows:
        return None

    from trader.lessons.registry import LessonRegistry
    from trader.lessons.spec import (
        Comparator,
        Discovery,
        HypothesisSpec,
        Lesson,
        LessonType,
        Population,
    )

    registry = LessonRegistry(registry_dir)
    origin = f"{V2_SHADOW_REVIEW_ORIGIN_PREFIX}:{market_id}"
    for entry in registry.lesson_entries(now=now):
        if entry.get("origin") == origin:
            return None  # already emitted — idempotent

    first = rows[0]
    p_raw = first["p_raw"]
    winning = str(first["outcome"])
    brier = _brier_from_praw(p_raw, winning)
    settled_at = str(first["settled_at"])
    lesson_id = (
        "LV2-" + hashlib.sha256(origin.encode("utf-8")).hexdigest()[:12]
    )
    statement = (
        f"V2 影子复盘（market {market_id}）：{len(rows)} 条 market-blind "
        f"forecast 已结算，p_raw(home/draw/away)="
        f"({p_raw['home']}/{p_raw['draw']}/{p_raw['away']})，"
        f"实际结果 {winning}，Brier={brier:.4f}（原始观察，未经检验）"
    )
    lesson = Lesson(
        lesson_id=lesson_id,
        statement=statement,
        lesson_type=LessonType.MODEL_CALIBRATION,
        hypothesis=HypothesisSpec(
            population=Population(league=None),
            metric="calibration_error",
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.02,
            n_min=30,
            revalidate_every_days=365,
            # N-3-style discriminator: one frozen hypothesis per
            # market, so distinct markets never collide on the
            # structural fingerprint dedup.
            params={"v2_market_id": market_id},
        ),
        discovery=Discovery(
            source=origin,
            cutoff=settled_at[:10],
        ),
        origin=origin,
        created_at=now or _now_iso(),
    )
    # Market-blind guard: the lesson payload (event → registry → any
    # future injection) must never carry decision-time market fields.
    payload = {"lesson": json_safe_lesson(lesson), "market_id": market_id}
    assert_market_blind(payload)
    event = registry.create_lesson(lesson)
    registry.rebuild_projection(now=now)
    logger.info(
        "v2 shadow review lesson %s emitted for market %s (issue #253)",
        lesson_id,
        market_id,
    )
    return event


def json_safe_lesson(lesson: Any) -> dict[str, Any]:
    return json.loads(lesson.model_dump_json())
