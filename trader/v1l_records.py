"""#420 V1L: decision-time paired records + pre-registered eval data.

Two halves of the V1L shadow experiment's durable evidence:

1. **Paired decision records** (write-once JSONL, one per dispatched
   pair): the decision-time pairing of the live v1.1.1 delegation and
   the ``v1l-shadow`` delegation for the SAME market / phase / run.
   Each record carries the injection audit — per-lesson
   ``statement_sha256`` fingerprints plus a canonical ``block_sha256``
   over the injected set — so ANY drift of the injected lesson text
   between pairs is detectable (防漂移, #420 边界与安全).

2. **Pre-registered eval data structures** (G1/G2/G3): the per-pair
   evaluation row skeleton filled at settlement time and the
   deterministic :func:`summarize_v1l_eval` aggregation honoring the
   charter's pre-registered adjudication windows (n≥40 起裁, n=80
   强制终局, top2 concentration <50%). AI 只出对照数据 — user is the
   final adjudicator; nothing here auto-promotes or auto-rejects.

Hermetic and dependency-free (stdlib only) — evaluation runs offline
over settled data.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
from typing import Any

#: Additive schema ids (versioned, never rewritten in place).
V1L_PAIR_SCHEMA = "v1l_pair/1"
V1L_EVAL_SCHEMA = "v1l_eval/1"

#: Pre-registered adjudication windows (#420 decision rule §1):
#: paired n≥40 起裁, n=80 强制出终局（不允许无限攒）。
V1L_N_START = 40
V1L_N_FORCE = 80

#: Pre-registered concentration threshold (#420 decision rule §3):
#: candidate 毛利的 top2 占比须 <50%（V2 教训：72% 判不合格）。
V1L_TOP2_CONCENTRATION_MAX = 0.5

#: Retry budget when the log is atomically replaced (os.replace) while
#: an append waits on the log-level flock (#430 review P1-1).
_APPEND_LOCK_RETRIES = 5

#: Canonical arm identities (mirror trader.lessons.v1l; duplicated as
#: plain strings so this module stays dependency-free for eval runs).
ARM_LIVE = "v1.1.1-live"
ARM_V1L = "v1l-shadow"


def _sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_json(payload: Any) -> str:
    canonical = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return _sha256_text(canonical)


# ── injection audit (防漂移) ─────────────────────────────────────────────


def injection_audit(
    lesson_refs: list[dict[str, Any]] | None,
    lesson_id_whitelist: "frozenset[str] | tuple[str, ...] | list[str] | None" = None,
) -> dict[str, Any]:
    """Fingerprint the injected lesson set from ledger ``lesson_refs``.

    ``lesson_refs`` is the metadata-only projection stamped on the
    delegation row (``lesson_ledger_provenance``). Each ref carries
    ``statement_sha256`` (#420); the whole injected set additionally
    gets a canonical ``block_sha256`` over the sorted refs — identical
    injected text ⇒ identical block hash, any drift ⇒ visible diff.

    #420 review P3: ``lesson_id_whitelist`` (the active carrier
    whitelist) is folded into the audited payload, so two runs with
    DIFFERENT whitelists can never collide on the same block hash —
    the fingerprint certifies the injected text AND the restraint
    that produced it.
    """
    refs = sorted(
        (dict(r) for r in (lesson_refs or [])),
        key=lambda r: str(r.get("lesson_id")),
    )
    audit: dict[str, Any] = {
        "lesson_count": len(refs),
        "lessons": refs,
        "block_sha256": _sha256_json(
            {
                "lessons": refs,
                "lesson_id_whitelist": (
                    sorted(str(i) for i in lesson_id_whitelist)
                    if lesson_id_whitelist is not None
                    else None
                ),
            }
        ),
    }
    if lesson_id_whitelist is not None:
        audit["lesson_id_whitelist"] = sorted(str(i) for i in lesson_id_whitelist)
    return audit


# ── paired decision records (write-once) ────────────────────────────────


def paired_decision_record(
    *,
    run_id: str,
    candidate_key: str,
    market_id: str,
    phase: str,
    live: dict[str, Any],
    shadow: dict[str, Any],
    lesson_refs: list[dict[str, Any]] | None = None,
    decided_at: str | None = None,
    lesson_id_whitelist: "frozenset[str] | tuple[str, ...] | list[str] | None" = None,
) -> dict[str, Any]:
    """Build one decision-time pair record (NOT yet persisted).

    ``pair_key`` is (market_id, phase, arm): reruns of the same run
    (or a later run re-researching the same market+phase) hit the
    write-once guard instead of double-counting the pair. A missing
    ``market_id`` falls back to ``candidate:<key>`` (#420 review P3)
    so distinct candidates can never silently share a
    ``"None:T24:v1l-shadow"`` pair.
    """
    subject = market_id if market_id else f"candidate:{candidate_key}"
    return {
        "schema": V1L_PAIR_SCHEMA,
        "issue": 420,
        "pair_key": f"{subject}:{phase}:{ARM_V1L}",
        "run_id": run_id,
        "candidate_key": candidate_key,
        "market_id": market_id,
        "phase": phase,
        "decided_at": decided_at,
        "live": {"arm": ARM_LIVE, **live},
        "shadow": {"arm": ARM_V1L, **shadow},
        "injection_audit": injection_audit(lesson_refs, lesson_id_whitelist),
        # Pre-registered eval row — settlement-side fields stay null
        # until the market resolves; shape is frozen HERE so the
        # evaluation can never redefine its own judgement fields.
        "eval": new_eval_row(),
    }


def append_paired_decision(path: str | Path, record: dict[str, Any]) -> str:
    """Write-once append of a pair record. Returns ``"appended"`` or
    ``"duplicate"`` (a pair_key already on disk is NEVER rewritten —
    immutable semantics; the caller logs, never mutates).

    Fail-closed on record shape: missing ``pair_key``/``schema`` is a
    programming error, not a data condition.
    """
    pair_key = record.get("pair_key")
    if not pair_key or record.get("schema") != V1L_PAIR_SCHEMA:
        raise ValueError("v1l pair record must carry schema + pair_key")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record, ensure_ascii=False, sort_keys=True)
    # #420 review P2-2: the duplicate-check + append run under an
    # exclusive flock on the log itself, making the whole
    # read-scan-then-append sequence atomic across concurrent
    # writers (the previous tmp-file dance was dead code — a temp
    # file was written and unlinked around an unrelated append).
    # #430 review P1-1: the evaluation-side backfill rewrites the
    # log via tmp + os.replace WHILE holding this same lock. A
    # writer that opened the pre-replace inode could append into a
    # file the rename just orphaned — so after acquiring the lock we
    # verify the open handle still IS the live inode and retry on
    # the fresh file otherwise (bounded retries, fail loud at the
    # absurd limit).
    for _attempt in range(_APPEND_LOCK_RETRIES):
        with path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                if os.stat(path).st_ino != os.fstat(handle.fileno()).st_ino:
                    # rewritten (os.replace) while we waited — retry
                    # against the new inode; the lock is per-inode.
                    continue
                handle.seek(0)
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        existing = json.loads(line)
                    except json.JSONDecodeError:
                        # A corrupted line is never silently rewritten —
                        # surface it rather than append past it.
                        raise ValueError(
                            f"v1l pair log corrupted at {path} (unparseable line)"
                        ) from None
                    if existing.get("pair_key") == pair_key:
                        return "duplicate"
                handle.seek(0, os.SEEK_END)
                handle.write(payload + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        return "appended"
    raise RuntimeError(
        f"v1l pair log {path} kept being replaced under the append lock "
        f"({_APPEND_LOCK_RETRIES} retries) — refusing to risk a lost append"
    )


def load_paired_records(path: str | Path) -> list[dict[str, Any]]:
    """Read all pair records (evaluation-side helper)."""
    path = Path(path)
    if not path.exists():
        return []
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


# ── pre-registered eval data structures (G1/G2/G3) ─────────────────────


def new_eval_row(
    *,
    market_id: str | None = None,
    pair_key: str | None = None,
) -> dict[str, Any]:
    """Frozen per-pair evaluation skeleton (#420 decision rule §4).

    Settlement fills: ``outcome`` (realized 1x2 result), per-arm
    probability vectors + decision prices, the market-implied vector
    at decision time, and the pre-kickoff closing line for CLV. All
    judgement fields are named HERE, before any result is observed
    (pre-registration discipline).
    """
    return {
        "schema": V1L_EVAL_SCHEMA,
        "market_id": market_id,
        "pair_key": pair_key,
        "settled": False,
        "outcome": None,  # "home" | "draw" | "away"
        # G1 — research Brier/LogLoss vs market implied (#231 Gate1 口径)
        "g1": {
            "probs_live": None,  # {"home":p,"draw":p,"away":p}
            "probs_v1l": None,
            "probs_market_implied": None,
            "brier_live": None,
            "brier_v1l": None,
            "brier_market": None,
            "logloss_live": None,
            "logloss_v1l": None,
            "logloss_market": None,
        },
        # G2 — CLV > 0 (决策价 vs 开球前收盘线)
        "g2": {
            "decision_price_live": None,
            "decision_price_v1l": None,
            "pre_kickoff_close_price": None,
            "clv_live": None,
            "clv_v1l": None,
        },
        # G3 — 扣费 ROI 超额 vs v1.1.1-live
        "g3": {
            "gross_roi_live": None,
            "gross_roi_v1l": None,
            "fees_live": None,
            "fees_v1l": None,
            "net_roi_live": None,
            "net_roi_v1l": None,
            "net_roi_excess": None,
        },
    }


_OUTCOMES = ("home", "draw", "away")


def brier_score(
    probs: dict[str, float], outcome: str
) -> float:
    """Multi-class Brier score for one settled 1x2 market."""
    missing = [o for o in _OUTCOMES if probs.get(o) is None]
    if missing:
        raise ValueError(f"brier_score missing outcomes: {missing}")
    if outcome not in _OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}")
    return sum(
        (float(probs[o]) - (1.0 if o == outcome else 0.0)) ** 2
        for o in _OUTCOMES
    )


def logloss_score(
    probs: dict[str, float], outcome: str, *, eps: float = 1e-12
) -> float:
    """Multi-class LogLoss for one settled 1x2 market (natural log)."""
    if outcome not in _OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}")
    p = max(float(probs[outcome]), eps)
    return -__import__("math").log(p)


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def summarize_v1l_eval(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate settled eval rows under the pre-registered rule.

    Output is 对照数据 ONLY — every gate field reports the estimate;
    none of them adjudicates (user 终审 per the #420 charter). The
    adjudication stage names the window semantics: ``collecting``
    (n<40), ``first_adjudication_ready`` (40≤n<80), ``forced_final``
    (n≥80 — no further accumulation is allowed).
    """
    settled = [r for r in rows if r.get("settled")]
    n = len(settled)
    stage = (
        "collecting"
        if n < V1L_N_START
        else "first_adjudication_ready"
        if n < V1L_N_FORCE
        else "forced_final"
    )
    # #420 review P3-3: PAIR-ALIGNED Brier lists — filter on the
    # per-pair tuple so a one-sided None can never silently zip two
    # different pair subsets into misaligned diffs.
    _pairs = [
        (r["g1"]["brier_v1l"], r["g1"]["brier_live"])
        for r in settled
        if r["g1"]["brier_v1l"] is not None
        and r["g1"]["brier_live"] is not None
    ]
    brier_v1l = [a for a, _ in _pairs]
    brier_live = [b for _, b in _pairs]
    brier_mkt = [
        r["g1"]["brier_market"] for r in settled if r["g1"]["brier_market"] is not None
    ]
    clv_v1l = [r["g2"]["clv_v1l"] for r in settled if r["g2"]["clv_v1l"] is not None]
    clv_live = [r["g2"]["clv_live"] for r in settled if r["g2"]["clv_live"] is not None]
    roi_v1l = [r["g3"]["net_roi_v1l"] for r in settled if r["g3"]["net_roi_v1l"] is not None]
    roi_live = [
        r["g3"]["net_roi_live"] for r in settled if r["g3"]["net_roi_live"] is not None
    ]
    excess = [
        r["g3"]["net_roi_excess"]
        for r in settled
        if r["g3"]["net_roi_excess"] is not None
    ]
    # Concentration (#420 §3, #430 review P2-1): top2 winning
    # pairs' share of the v1l arm's GROSS 毛利 (positive per-pair
    # ``gross_roi_v1l``, the charter's literal wording — NOT net,
    # which fees would shrink and could flip the gate when a
    # snapshot fee descriptor is in play).
    gross_v1l = [
        r["g3"]["gross_roi_v1l"]
        for r in settled
        if r["g3"].get("gross_roi_v1l") is not None
    ]
    winners = sorted((v for v in gross_v1l if v > 0), reverse=True)
    gross = sum(winners)
    top2_share = (
        (sum(winners[:2]) / gross) if gross > 0 else None
    )
    return {
        "schema": V1L_EVAL_SCHEMA,
        "issue": 420,
        "n_paired_total": len(rows),
        "n_settled": n,
        "adjudication": {
            "stage": stage,
            "n_start": V1L_N_START,
            "n_force": V1L_N_FORCE,
            "top2_concentration_max": V1L_TOP2_CONCENTRATION_MAX,
            # #420 review P3: forced_final is EXPLICIT — n≥80 means
            # no further accumulation is allowed; surface the warning
            # in the summary itself instead of burying it in stage.
            **({
                "warning": (
                    f"forced_final: n={n} >= {V1L_N_FORCE} — the "
                    "pre-registered window is CLOSED; stop accumulating "
                    "pairs and adjudicate on this cohort"
                )
            } if stage == "forced_final" else {}),
        },
        "g1_brier": {
            "mean_v1l": _mean(brier_v1l),
            "mean_live": _mean(brier_live),
            "mean_market_implied": _mean(brier_mkt),
            "paired_diff_mean": (
                _mean([a - b for a, b in _pairs]) if _pairs else None
            ),
        },
        "g2_clv": {
            "mean_v1l": _mean(clv_v1l),
            "share_positive_v1l": (
                sum(1 for v in clv_v1l if v > 0) / len(clv_v1l)
                if clv_v1l
                else None
            ),
            "mean_live": _mean(clv_live),
        },
        "g3_net_roi": {
            "mean_v1l": _mean(roi_v1l),
            "mean_live": _mean(roi_live),
            "mean_excess_v1l_vs_live": _mean(excess),
            "top2_gross_profit_share_v1l": top2_share,
            "concentration_passes": (
                None if top2_share is None else top2_share < V1L_TOP2_CONCENTRATION_MAX
            ),
        },
        "note": "对照数据 only — final adjudication is the user's (#420)",
    }


__all__ = [
    "ARM_LIVE",
    "ARM_V1L",
    "V1L_EVAL_SCHEMA",
    "V1L_N_FORCE",
    "V1L_N_START",
    "V1L_PAIR_SCHEMA",
    "V1L_TOP2_CONCENTRATION_MAX",
    "append_paired_decision",
    "brier_score",
    "injection_audit",
    "load_paired_records",
    "logloss_score",
    "new_eval_row",
    "paired_decision_record",
    "summarize_v1l_eval",
]
