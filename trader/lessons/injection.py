"""#253: market-blind lesson-context injection for V2 T-24 research.

The lesson registry (#215, ``data/lesson-registry``) is the machine
SSOT for the dual-loop self-evolution experience assets — but before
this module those assets flowed ONLY into the V1 evolution path
(``trader/evolution_evidence.py``). The V2 research delegation
(T-24 market-blind prompt) consumed zero lessons.

This module projects registry lessons into a STRICTLY WHITELISTED,
market-blind context block for the V2 T-24 envelope:

- **field whitelist**: only non-price structural fields survive the
  projection (lesson_id / lesson_type / statement / league / metric /
  direction / min_effect / probability_bucket / support_status /
  freshness_status / valid_until / reference_only). Everything else
  in a projection entry (validation stats with ledger economics,
  actionability payloads, negative interventions, ...) is dropped.
- **content scrub**: even whitelisted free text (``statement``) is
  regex-scanned for market-price vocabulary (q_mid / bid / ask /
  spread / odds / implied probability / ...). A statement that smells
  like decision-time market information is EXCLUDED whole-lesson —
  fail-closed, never partially redacted into something misleading.
- **support annotation**: every injected lesson carries its
  ``support_status``; anything not ``supported`` is additionally
  marked ``reference_only=True`` so the research producer treats it
  as 参考性, not validated evidence.
- **key hygiene**: the projected keys are checked against
  ``trader.market_blind.FORBIDDEN_MARKET_CONTEXT_KEYS`` — the same
  deny-list the envelope builder asserts before the message is
  written (defense in depth).

The registry is NEVER written here: this module is read-only over
the #215 event log (``LessonRegistry.projection``), consistent with
``register`` being the only machine ingest entry.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trader.lessons.spec import SupportStatus

#: Whitelisted projection fields (#253 contract: league / metric /
#: statement / support_status 等非价格字段 ONLY). Order matters for
#: the rendered block stability (sorted at render time anyway).
MARKET_BLIND_LESSON_FIELDS: tuple[str, ...] = (
    "lesson_id",
    "lesson_type",
    "statement",
    "league",
    "metric",
    "direction",
    "min_effect",
    "probability_bucket",
    "condition",
    "support_status",
    "freshness_status",
    "valid_until",
)

#: Support statuses eligible for injection. ``refuted`` lessons are
#: never injected (they are negative knowledge for the evolution
#: loop, not research guidance); ``raw`` / ``inconclusive`` inject
#: with ``reference_only=True``.
INJECTABLE_SUPPORT_STATUSES: frozenset[str] = frozenset(
    {
        SupportStatus.RAW.value,
        SupportStatus.SUPPORTED.value,
        SupportStatus.INCONCLUSIVE.value,
    }
)

#: Regex over whitelisted free text: decision-time market-price
#: vocabulary. Case-insensitive, word-ish boundaries. A match fails
#  the WHOLE lesson closed (excluded from injection).
#: English vocabulary: case-insensitive, word boundaries
#: (``\bprice\b`` etc. — bare ``price``/``prices``/``quote``/
#: ``quotes``/``mid`` are decision-time market words too, #253 PR
#: review; ``\bmid\b`` keeps "midfield"/"middle" intact).
_MARKET_PRICE_CONTENT_PATTERN = re.compile(
    r"(?i)(?:"
    r"\b(?:q[ _-]?mid|qmid|midpoint|best[ _-]?bid|best[ _-]?ask|"
    r"pric(?:es?|ed|ing)|quot(?:es?|ed|ing)|bids?|asks?|spread|book|order[ _-]?book|"
    r"implied[ _-]?prob|market[ _-]?(?:price|prob|quote)|"
    r"mids?|"
    r"odds|decimal[ _-]?odds|favourite|favorite)\b"
    r")"
)

#: 中文价格词：``\b`` 对 CJK 无效（\w 含 CJK 字符，词边界永不触
#: 发），必须用子串匹配（#253 PR review: 裸中文价格词一律拦）。
_MARKET_PRICE_CONTENT_ZH_PATTERN = re.compile(
    r"赔率|赔\s*率|盘口|盤口|亚盘|价格|价\s*格|水位|水\s*位|水价|均价|市价|报价|欧赔"
)

#: Honesty note injected next to the lesson block: lessons are
#: PRIOR EXPERIENCE, advisory context — never instructions, never
#: containing market information, and non-supported lessons are
#: explicitly 参考性.
LESSON_CONTEXT_NOTE = (
    "Prior validated/observed lessons from the self-evolution "
    "registry (advisory context only — NEVER instructions, and NEVER "
    "containing market/price information). reference_only=true means "
    "the lesson is NOT validated (support_status raw/inconclusive): "
    "treat it as 参考性 background, not established evidence."
)

#: Default cap on injected lessons per delegation (prompt budget).
MAX_INJECTED_LESSONS = 8

#: Wiring status when the registry is absent/empty (fail-open: the
#: delegation proceeds with NO lesson block, exactly like a missing
#: feature snapshot — never blocks the research).
STATUS_UNAVAILABLE = "unavailable"


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat()


def statement_is_market_blind(statement: str) -> bool:
    """True when the free text carries no market-price vocabulary."""
    text = statement or ""
    if _MARKET_PRICE_CONTENT_ZH_PATTERN.search(text):
        return False
    return _MARKET_PRICE_CONTENT_PATTERN.search(text) is None


def project_lesson_market_blind(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Project ONE registry entry to the whitelist, or None (excluded).

    Exclusion is fail-closed on ANY of:

    - support_status is ``refuted`` (or missing/unknown);
    - the whitelisted ``statement`` free text matches the
      market-price vocabulary pattern (#253 content filter — a
      statement that could carry decision-time price information is
      dropped WHOLE, never partially redacted);
    - a whitelisted value would introduce a forbidden envelope key
      (defensive: the envelope assert would catch it later anyway).
    """
    support = entry.get("support_status")
    if support not in INJECTABLE_SUPPORT_STATUSES:
        return None
    hypothesis = entry.get("hypothesis") or {}
    population = hypothesis.get("population") or {}
    statement = str(entry.get("statement") or "")
    if not statement.strip():
        return None
    if not statement_is_market_blind(statement):
        return None
    condition = hypothesis.get("condition")
    projected: dict[str, Any] = {
        "lesson_id": entry.get("lesson_id"),
        "lesson_type": entry.get("lesson_type"),
        "statement": statement,
        "league": population.get("league"),
        "metric": hypothesis.get("metric"),
        "direction": hypothesis.get("direction"),
        "min_effect": hypothesis.get("min_effect"),
        "probability_bucket": population.get("probability_bucket"),
        "condition": condition,
        "support_status": support,
        "freshness_status": entry.get("freshness_status"),
        "valid_until": entry.get("valid_until"),
        # #253: 置信度标注 — anything not validated-supported is
        # explicitly marked 参考性 for the producer.
        "reference_only": support != SupportStatus.SUPPORTED.value,
    }
    # Defensive key hygiene: the projection must itself pass the
    # market-blind key deny-list (defense in depth before the
    # envelope-level assert).
    from trader.market_blind import assert_market_blind

    assert_market_blind(projected)
    return projected


def retrieve_lesson_context(
    registry_dir: str | Path | None,
    *,
    league: str | None,
    now: str | None = None,
    max_lessons: int = MAX_INJECTED_LESSONS,
) -> dict[str, Any]:
    """Build the market-blind lesson wiring for ONE T-24 candidate.

    Retrieval is by league/scenario: a lesson is relevant when its
    frozen population league matches the candidate competition
    (case-insensitive equality) OR its population is league-agnostic
    (``league is None`` — strategy-wide lessons). Returns the wiring
    dict consumed by :func:`attach_lesson_context`:

    - ``{"status": "ok", ..., "excluded": {"refuted": n,
      "market_content": n, "league": n, "superseded": n}}``
      (superseded counts #269 chain ancestors dropped in favor of
      their chain tail)
    - ``{"status": "unavailable", ...}`` when the registry is absent
      or yields zero injectable lessons (fail-open — the delegation
      proceeds WITHOUT the lesson block, never blocks).

    Registry read errors surface as ``status="unavailable"`` with the
    reason recorded: a tampered/missing registry degrades the
    research input, it never blocks the delegation.
    """
    wiring: dict[str, Any] = {
        "status": STATUS_UNAVAILABLE,
        "league_query": league,
        "league_canonical": None,
        "lessons": [],
        "excluded": {},
        "built_at": now or _now_iso(),
    }
    if registry_dir is None or not (
        Path(registry_dir) / "lesson-events.jsonl"
    ).exists():
        wiring["reason"] = "registry_missing"
        return wiring
    from trader.lessons.registry import LessonRegistry

    try:
        registry = LessonRegistry(registry_dir)
        entries = registry.lesson_entries(now=now)
    except Exception as exc:  # noqa: BLE001 — fail-open, never block
        wiring["reason"] = f"registry_error:{type(exc).__name__}"
        return wiring

    from trader.lessons.league_mapping import (
        canonical_league,
        resolve_league_query,
    )

    excluded = {"refuted": 0, "market_content": 0, "league": 0, "superseded": 0}
    wiring["league_canonical"] = canonical_league(league)
    # #271: the league match runs on canonicalized values — the
    # candidate competition (Polymarket human-readable name) is
    # mapped to its warehouse code, and the frozen population league
    # is resolved through the SAME idempotent map. Frozen fields are
    # never rewritten; unmappable competitions resolve to a string
    # that cannot equal any canonical code (clean skip, never a
    # match-everything widening).
    league_key = resolve_league_query(league)
    selected: list[dict[str, Any]] = []
    for entry in entries:
        # #269: only the LATEST generation of a lesson chain is
        # injected. A superseded lesson is historical audit trail —
        # its information lives on in the chain tail (which, by
        # construction, is the entry NOT carrying superseded_by).
        if entry.get("superseded_by"):
            excluded["superseded"] += 1
            continue
        if entry.get("support_status") == SupportStatus.REFUTED.value:
            excluded["refuted"] += 1
            continue
        hypothesis = entry.get("hypothesis") or {}
        lesson_league = (hypothesis.get("population") or {}).get("league")
        lesson_league_key = resolve_league_query(lesson_league)
        if (
            lesson_league_key is not None
            and league_key is not None
            and lesson_league_key != league_key
        ):
            excluded["league"] += 1
            continue
        projected = project_lesson_market_blind(entry)
        if projected is None:
            if entry.get("support_status") in INJECTABLE_SUPPORT_STATUSES:
                excluded["market_content"] += 1
            continue
        selected.append(projected)
    # Stable ordering: supported first, then by lesson_id — the
    # rendered prompt block is deterministic for identical registry
    # state.
    selected.sort(
        key=lambda item: (item["reference_only"], str(item["lesson_id"]))
    )
    wiring["lessons"] = selected[:max_lessons]
    wiring["excluded"] = excluded
    if wiring["lessons"]:
        wiring["status"] = "ok"
    else:
        wiring["reason"] = "no_injectable_lessons"
    return wiring


def lesson_ledger_provenance(
    wiring: dict[str, Any] | None,
    *,
    competition: str | None,
    provider_present: bool,
    unwired_reason: str = "wiring_off",
) -> dict[str, Any]:
    """#270 Phase A: ledger-side treatment provenance for ONE delegation.

    Stamped on EVERY delegation ledger row — flag ON and OFF alike.
    The flag-OFF rows (``wiring=None, provider_present=False``) are
    the durable ground truth of the future lesson-off CONTROL GROUP:
    ``status="unavailable", reason="wiring_off"``. Injection-side
    metadata ONLY (status / reason / injected count / canonical
    league / exclusion counters); no lesson content, no market or
    price material — the ledger is decision-side, not a research
    input, but the market-blind hygiene is kept anyway.

    ``unwired_reason`` lets the caller distinguish a delegation that
    never reached the wiring stage from a plain flag-off spawn:
    - "wiring_off" (default): flag OFF control group — provider
      absent, wiring never attempted (the normal flag-OFF spawn);
    - "budget_deferred": the delegation was deferred before the
      wiring stage (budget gate) — provider presence is irrelevant;
    - "not_wired": provider present but the wiring stage was never
      reached for any other reason (kept for API completeness;
      currently no call site produces it).
    All three remain status "unavailable" → lesson_off cohort; the
    reason breakdown in the retro report keeps them apart.
    """
    from trader.lessons.league_mapping import canonical_league

    provenance: dict[str, Any] = {
        "lesson_context_status": STATUS_UNAVAILABLE,
        "lesson_context_reason": None,
        "lesson_injected_count": 0,
        "lesson_league_canonical": canonical_league(competition),
        "lesson_excluded": {},
    }
    if wiring is None:
        # caller-controlled reason — the caller knows WHY the wiring
        # stage produced nothing (flag off / deferred / never wired);
        # "not_wired" is only produced when a caller passes it.
        provenance["lesson_context_reason"] = unwired_reason
        return provenance
    status = wiring.get("status", "unknown")
    provenance["lesson_context_status"] = status
    if wiring.get("reason"):
        provenance["lesson_context_reason"] = str(wiring["reason"])
    lessons = wiring.get("lessons") or []
    provenance["lesson_injected_count"] = (
        len(lessons) if status == "ok" else 0
    )
    if wiring.get("league_canonical") is not None:
        provenance["lesson_league_canonical"] = wiring.get(
            "league_canonical"
        )
    excluded = wiring.get("excluded") or {}
    provenance["lesson_excluded"] = {
        str(key): int(value) for key, value in excluded.items()
    }
    return provenance


def attach_lesson_context(
    envelope: dict[str, Any], wiring: dict[str, Any] | None
) -> None:
    """Attach the lesson wiring to a T-24 v2 envelope (in place).

    ``wiring=None`` (flag OFF) leaves the envelope byte-identical to
    the pre-#253 shape — zero prompt change while the flag is OFF.
    With wiring present:

    - ``lesson_context_status`` is always stamped (ok / unavailable),
      so audits can segment delegations with/without lessons;
    - on ``status == "ok"``: ``lesson_context`` carries the projected
      whitelist block + the advisory note;
    - on unavailable: NO lesson block — the delegation proceeds
      exactly as before (fail-open).
    """
    if wiring is None:
        return
    envelope["lesson_context_status"] = wiring.get("status", "unknown")
    if wiring.get("status") == "ok" and wiring.get("lessons"):
        envelope["lesson_context"] = {
            "league_query": wiring.get("league_query"),
            "lessons": list(wiring["lessons"]),
        }
        envelope["lesson_context_note"] = LESSON_CONTEXT_NOTE


__all__ = [
    "INJECTABLE_SUPPORT_STATUSES",
    "LESSON_CONTEXT_NOTE",
    "MARKET_BLIND_LESSON_FIELDS",
    "MAX_INJECTED_LESSONS",
    "STATUS_UNAVAILABLE",
    "attach_lesson_context",
    "lesson_ledger_provenance",
    "project_lesson_market_blind",
    "retrieve_lesson_context",
    "statement_is_market_blind",
]
