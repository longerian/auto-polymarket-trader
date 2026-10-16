#!/usr/bin/env python3
"""#272: regime C (lesson_context_in_research) promotion readiness check.

READ-ONLY pre-flight for flipping the #253 flag
(``strategy_v2.lesson_context_in_research``). This script NEVER
writes any file, NEVER flips any switch — it renders the promotion
checklist (issue #272) as structured JSON + a human summary, item by
item PASS/FAIL/PENDING. ``PROMOTION_READY=true`` only when EVERY
check is PASS.

Checks (each maps to docs/regime-c-promotion-checklist.md):

1. ``flag_lesson_context_off`` — the flag must be OFF right now. A
   flag that is already ON means the promotion already happened (or
   someone bypassed this checklist): HARD FAIL, refuse.
2. ``registry_loadable`` — the #215 lesson registry entry
   (``data/lesson-registry``) exists and the projection builds. A
   missing registry is a FAIL (the wiring would degrade every
   delegation to "unavailable"), never a crash.
3. ``registry_chain_healthy`` — the append-only hash chain verifies
   (``LessonRegistry._load_events`` re-hashes the whole chain) AND
   every ``superseded_by`` target exists (#269: no orphan chains).
   A tampered/broken log is a FAIL, never a crash.
4. ``injectable_lesson_buckets`` — how many lessons survive the
   #253 market-blind injection filters, bucketed by canonical league
   (#271) and support status. Zero injectable → PENDING (the wiring
   would be a no-op treatment — accumulate more registry evidence
   first), ≥1 → PASS.
5. ``delegation_provenance_stamped`` — recent (last
   :data:`RECENCY_WINDOW_DAYS` = 14 days) delegation ledger rows
   carry the #270 treatment provenance
   (``lesson_context_status != None``), i.e. the lesson_off control
   group is automatically accumulating under the current OFF flag.
   Empty ledger / no rows inside the window → PENDING (data not
   accumulated), never PASS.
6. ``hash_preview_changed`` — pure in-memory rehearsal of the
   identity change: current ``ab_decision_config_revision`` vs the
   shadow (flag ON) revision. MUST differ (PASS); an unchanged hash
   means the flag does not participate in the decision identity —
   a contract violation of #272. The preview also lists the frozen
   consumers that the change will trigger re-freeze on.
7. ``domain_injectable_lessons`` — #302 PR-D3: 至少 1 条 SUPPORTED
   且过 market-blind 投影的 domain_insight lesson（用户 2026-09-22
   裁定：domain 注入与统计类同 flag 同批激活，故 domain 证据也是
   开旗前置条件）。0 条 → PENDING（积累域内证据）；scene/direction
   词表覆盖只作观察项输出，不作硬门槛。
8. ``regime_b_conclusion_done`` — #379: 用户 2026-09-19 裁定
   regime C 开启时序必须排在 Regime B（V1/V2 同卡四 Gate 对照）
   终审之后；2026-09-21 的全绿简报因检查单缺此门而误导性邀请
   提前开旗。#415（2026-10-16）语义收口：#110 终裁
   （issuecomment-6204400049，V2 REJECTED @ n=24）已落盘，检测
   V2 lifecycle 为 RETIRED 即 PASS（终裁已出即 done，不再依赖
   n≥30 计数）；lifecycle 未退休时保留原两段式 fail-closed 门槛
   （样本 ≥30 + 人工终审标记）作为历史路径。

Usage:
    python scripts/check_regime_c_readiness.py            # repo defaults
    python scripts/check_regime_c_readiness.py --json     # JSON only
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.config import (  # noqa: E402
    ab_decision_config_revision,
    load_config,
)
from trader.models import StrategyLifecycle  # noqa: E402

#: Checklist schema id (additive versioning; /3 adds the #379
#: sequencing check "regime_b_conclusion_done"; /4 adds the #420
#: hypothesis-carrier exception on "domain_injectable_lessons").
REGIME_C_READINESS_SCHEMA = "regime_c_readiness/4"

#: #379: minimum settled edge-sized-v2 paper samples before the
#: Regime B (V1/V2 same-card four-gate) ruling can even happen.
REGIME_B_MIN_SAMPLES = 30

#: #379: human-ruling marker — created BY HAND (never by this
#: script or any cron) after the user issues the Regime B unified
#: ruling. Absent/false ⇒ regime C promotion stays PENDING.
REGIME_B_MARKER_RELATIVE = Path("data") / "regime-b-conclusion.json"

#: Exit codes: 0 = promotion ready; 1 = not ready (FAIL/PENDING);
#: 2 = hard refusal (flag already ON).
EXIT_READY = 0
EXIT_NOT_READY = 1
EXIT_FLAG_ALREADY_ON = 2

PASS = "PASS"
FAIL = "FAIL"
PENDING = "PENDING"


def _result(status: str, summary: str, **details: Any) -> dict[str, Any]:
    return {"status": status, "summary": summary, "details": details}


# -- checks ----------------------------------------------------------------


def check_flag_off(config_path: Path) -> dict[str, Any]:
    config = load_config(config_path)
    v2 = getattr(config, "strategy_v2", None)
    flag = bool(getattr(v2, "lesson_context_in_research", False))
    if flag:
        return _result(
            FAIL,
            (
                "lesson_context_in_research 已经是 ON——promotion 手续被"
                "绕过或已执行；本检查单仅适用于开启前（issue #272："
                "拒绝并停止后续检查项）"
            ),
            config_path=str(config_path),
            flag_value=True,
        )
    return _result(
        PASS,
        "lesson_context_in_research 当前为 OFF（默认值未动）",
        config_path=str(config_path),
        flag_value=False,
    )


def check_registry(
    registry_root: Path,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]] | None]:
    """Loadability + chain health + entries (None when unloadable).

    Returns ``(loadable_result, chain_result, entries)`` — the two
    check results plus the projection entries for downstream
    bucketing (never re-read).
    """
    from trader.lessons.registry import (
        EventChainTamperedError,
        LessonRegistry,
        RegistryError,
    )

    if not (registry_root / "lesson-events.jsonl").is_file():
        return (
            _result(
                FAIL,
                f"lesson registry 缺失（{registry_root} 无 lesson-events.jsonl）",
                registry_root=str(registry_root),
                reason="registry_missing",
            ),
            _result(
                PENDING,
                "注册入口不可用——链健康检查跳过（先修复 registry）",
                registry_root=str(registry_root),
                reason="skipped_registry_missing",
            ),
            None,
        )
    try:
        registry = LessonRegistry(registry_root)
        entries = registry.lesson_entries()
    except (EventChainTamperedError, RegistryError) as exc:
        # P1 (#272 review): a registry that EXISTS but fails hash-chain
        # verification / projection is TAMPERED, not missing. The two
        # FAIL causes must stay machine-distinguishable
        # (``registry_tampered`` vs ``registry_missing``) so the
        # checklist semantics match docs/regime-c-promotion-checklist.md
        # item 2/3 (缺失 vs 篡改/断链).
        return (
            _result(
                FAIL,
                (f"lesson registry 损坏（存在但校验失败，{type(exc).__name__}）"),
                registry_root=str(registry_root),
                error=str(exc),
                reason="registry_tampered",
            ),
            _result(
                FAIL,
                f"事件链不可读：{exc}",
                registry_root=str(registry_root),
                error=str(exc),
                reason="registry_tampered",
            ),
            None,
        )
    loadable = _result(
        PASS,
        f"注册入口可用（{len(entries)} 条 lesson 投影）",
        registry_root=str(registry_root),
        entry_count=len(entries),
    )

    # Chain health: _load_events already re-hashed the full chain to
    # get here (a tampered/broken log raises above). What remains is
    # #269 structural integrity: every superseded_by target exists.
    known_ids = {str(e.get("lesson_id")) for e in entries}
    orphans = [
        str(e.get("lesson_id"))
        for e in entries
        if e.get("superseded_by") and str(e.get("superseded_by")) not in known_ids
    ]
    if orphans:
        chain = _result(
            FAIL,
            f"supersede 链有孤儿目标（superseded_by 指向不存在的 lesson）：{orphans}",
            registry_root=str(registry_root),
            orphan_supersede_targets=orphans,
            reason="supersede_orphan_targets",
        )
    else:
        superseded = sum(1 for e in entries if e.get("superseded_by"))
        chain = _result(
            PASS,
            f"哈希链校验通过，supersede 链无孤儿（{superseded} 条已被取代，链尾正常）",
            registry_root=str(registry_root),
            superseded_count=superseded,
        )
    return loadable, chain, entries


def check_injectable_buckets(
    entries: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Bucket the injectable (market-blind-filtered) lessons by
    canonical league (#271) × support status — the #253 retrieval
    semantics, league-agnostic view.

    P2-1 (#272 review): the docs/regime-c-promotion-checklist.md item
    4 promises league buckets **+ support status**; each bucket now
    carries a ``by_support`` breakdown so the declared dimension and
    the emitted evidence cannot drift apart. Verdict semantics stay
    as documented: 0 injectable → PENDING (empty treatment), ≥1 →
    PASS.
    """
    from trader.lessons.injection import project_lesson_market_blind
    from trader.lessons.league_mapping import resolve_league_query

    if entries is None:
        return _result(
            PENDING,
            "registry 不可读——注入桶统计跳过（先修复 registry）",
            reason="skipped_registry_unloadable",
        )
    buckets: dict[str, dict[str, Any]] = {}
    total_injectable = 0
    domain_entries = 0
    for entry in entries:
        if entry.get("lesson_type") == "domain_insight":
            # #302 PR-D3: domain lessons live under their OWN check
            # (check_domain_injectable) — their scenario league is not
            # a statistical population, keep the buckets statistical.
            domain_entries += 1
            continue
        league = (entry.get("hypothesis") or {}).get("population", {}).get("league")
        bucket_key = resolve_league_query(league) or "league_agnostic"
        bucket = buckets.setdefault(
            bucket_key, {"entries": 0, "injectable": 0, "by_support": {}}
        )
        bucket["entries"] += 1
        support = str(entry.get("support_status") or "unknown")
        bucket["by_support"][support] = bucket["by_support"].get(support, 0) + 1
        if entry.get("superseded_by") or entry.get("support_status") == "refuted":
            continue
        if project_lesson_market_blind(entry) is not None:
            bucket["injectable"] += 1
            total_injectable += 1
    if total_injectable == 0:
        return _result(
            PENDING,
            "当前无可注入 lesson（开启 flag 将是空处理——先积累注册证据）",
            buckets=buckets,
            total_injectable=0,
        )
    return _result(
        PASS,
        f"可注入 lesson 共 {total_injectable} 条（按 canonical league 分桶）",
        buckets=buckets,
        total_injectable=total_injectable,
        domain_entries_excluded=domain_entries,
    )


def check_domain_injectable(
    entries: list[dict[str, Any]] | None,
    *,
    hypothesis_carriers: tuple[str, ...] | None = None,
    carrier_citation: str | None = None,
) -> dict[str, Any]:
    """#302 PR-D3: domain-side Regime C condition.

    ≥1 domain_insight lesson that is SUPPORTED, not superseded, and
    survives the market-blind projection → PASS; 0 → PENDING (域内
    证据未积累——与统计类同 flag 同批激活，故域内证据是开旗前置
    条件)。scene/direction 词表覆盖只作观察项（details），不作硬
    门槛——词表外的 lesson 在 registry ingest 已被 fail-closed 拒绝。
    词表覆盖口径（#308 review P3-3）：分母/分子只在「可注入候选
    池」上统计——非 superseded 且 SUPPORTED 的 domain entries。
    superseded 链祖先是审计痕迹（信息活在链尾），非 SUPPORTED
    条目按 #302 裁定不注入；把它们计入只会让覆盖率观测值失真
    （偏低）。
    """
    from trader.lessons.injection import project_lesson_market_blind
    from trader.lessons.market_words import statement_is_market_blind
    from trader.lessons.spec import DIRECTION_WORDLIST, SCENE_WORDLIST

    if entries is None:
        return _result(
            PENDING,
            "registry 不可读——domain 侧检查跳过（先修复 registry）",
            reason="skipped_registry_unloadable",
        )
    domain_total = 0
    eligible_total = 0
    supported_injectable = 0
    scene_wordlist_hits = 0
    direction_wordlist_hits = 0
    for entry in entries:
        if entry.get("lesson_type") != "domain_insight":
            continue
        domain_total += 1
        if entry.get("superseded_by"):
            continue
        if entry.get("support_status") != "supported":
            continue
        eligible_total += 1
        hypothesis = entry.get("hypothesis") or {}
        scenario = hypothesis.get("scenario") or {}
        judgement = hypothesis.get("judgement") or {}
        if scenario.get("scene") in SCENE_WORDLIST:
            scene_wordlist_hits += 1
        if judgement.get("direction") in DIRECTION_WORDLIST:
            direction_wordlist_hits += 1
        if project_lesson_market_blind(entry) is not None:
            supported_injectable += 1
    details = {
        "domain_entries": domain_total,
        "supported_injectable": supported_injectable,
        # 观察项：词表覆盖审计（registry ingest 已 fail-closed，
        # 这里只做漂移观测，不作门槛）。#308 review P3-3：口径
        # 只统计可注入候选池（非 superseded 且 SUPPORTED），
        # 不含 superseded / 非 SUPPORTED 条目。
        "scene_wordlist_coverage": {
            "hits": scene_wordlist_hits,
            "total": eligible_total,
        },
        "direction_wordlist_coverage": {
            "hits": direction_wordlist_hits,
            "total": eligible_total,
        },
    }
    if supported_injectable == 0:
        # #420 Regime C 门修订：hypothesis-carrier 例外路径。预注册
        # 实验假设载体（用户显式批准的 lesson 白名单）允许在
        # SUPPORTED 证据积累前开启 —— cohort 本身即验证集。例外
        # 仅在载体白名单显式声明且全部载体可验证时生效：每条载体
        # 必须存在、未被取代、非 refuted，且其陈述过 market-blind
        # 内容检查（support 门槛被豁免——这正是 hypothesis-carrier
        # 的定义）。任何载体不可用 → 维持原 PENDING 语义。
        if entries is not None and hypothesis_carriers:
            carrier_states: dict[str, str] = {}
            carriers_ok = True
            for carrier_id in hypothesis_carriers:
                entry = next(
                    (
                        e
                        for e in entries
                        if e.get("lesson_id") == carrier_id
                    ),
                    None,
                )
                if (
                    entry is None
                    or entry.get("superseded_by")
                    or entry.get("support_status") == "refuted"
                ):
                    carrier_states[carrier_id] = "missing_or_ineligible"
                    carriers_ok = False
                    continue
                hypothesis = entry.get("hypothesis") or {}
                if entry.get("lesson_type") == "domain_insight":
                    statement = str(
                        (hypothesis.get("judgement") or {}).get(
                            "statement"
                        )
                        or ""
                    )
                else:
                    statement = str(entry.get("statement") or "")
                if not statement.strip() or not statement_is_market_blind(
                    statement
                ):
                    carrier_states[carrier_id] = "market_content"
                    carriers_ok = False
                else:
                    carrier_states[carrier_id] = "market_blind"
            if carriers_ok:
                return _result(
                    PASS,
                    (
                        f"SUPPORTED 可注入 domain lesson 为 0，但存在显式"
                        f"声明的 hypothesis-carrier 载体 "
                        f"({len(hypothesis_carriers)} 条)——全部通过"
                        " market-blind 验证，按 #420 章程例外通过"
                    ),
                    via="hypothesis_carrier",
                    hypothesis_carriers=list(hypothesis_carriers),
                    carrier_states=carrier_states,
                    carrier_citation=carrier_citation,
                    **details,
                )
        return _result(
            PENDING,
            (
                "无可注入 SUPPORTED domain lesson——domain 注入与统计类"
                "同批激活（#302 裁定），先积累域内 scenario_cohort 证据"
            ),
            **details,
        )
    return _result(
        PASS,
        (
            f"SUPPORTED 可注入 domain lesson 共 {supported_injectable} 条"
            "（词表覆盖为观察项，不作门槛）"
        ),
        **details,
    )


#: P2-2 (#272 review): provenance evidence must be CURRENT — a ledger
#: whose newest stamped rows predate this window reads as "data not
#: accumulating" (PENDING), never as PASS.
RECENCY_WINDOW_DAYS = 14


def _record_time(record: dict[str, Any]) -> datetime | None:
    """Best-effort ledger-row timestamp (finished_at, else started_at).

    Unparseable/missing timestamps return None — such rows count as
    NOT recent (fail-closed: no timestamp, no evidence of recency).
    """
    for key in ("finished_at", "started_at"):
        raw = record.get(key)
        if not raw:
            continue
        try:
            parsed = datetime.fromisoformat(str(raw))
        except ValueError:
            continue
        if parsed.tzinfo is not None:
            return parsed
    return None


def check_delegation_provenance(
    runs_dir: Path, *, now: str | None = None
) -> dict[str, Any]:
    """#270 provenance stamping: recent ledger rows must carry
    ``lesson_context_status`` (the lesson_off control group accrues
    automatically under the OFF flag).

    P2-2 (#272 review): an empty ledger — or one with no rows inside
    the :data:`RECENCY_WINDOW_DAYS` window — is data that has not
    (yet) accumulated: PENDING, never PASS.
    """
    from scripts.run_lesson_retro_segments import load_ledger_records
    from trader.lessons.retro_segments import (
        TREATMENT_LESSON_OFF,
        TREATMENT_LESSON_ON,
        TREATMENT_PRE_WIRING,
        treatment_of,
    )

    records, skipped = load_ledger_records(runs_dir)
    if not records:
        return _result(
            PENDING,
            f"无 delegation ledger 记录（{runs_dir}）——provenance 检查跳过",
            runs_dir=str(runs_dir),
            record_count=0,
            recent_window_days=RECENCY_WINDOW_DAYS,
            reason="no_ledger_records",
        )
    as_of = datetime.fromisoformat(now) if now else datetime.now(tz=UTC)
    cutoff = as_of - timedelta(days=RECENCY_WINDOW_DAYS)
    recent: list[dict[str, Any]] = []
    stale = 0
    for record in records:
        when = _record_time(record)
        if when is not None and when >= cutoff:
            recent.append(record)
        else:
            stale += 1
    if not recent:
        return _result(
            PENDING,
            (
                f"ledger 有 {len(records)} 条记录但近 "
                f"{RECENCY_WINDOW_DAYS} 天无任何带时间戳的新记录——"
                "对照组未在积累，provenance 证据不足"
            ),
            runs_dir=str(runs_dir),
            record_count=len(records),
            recent_record_count=0,
            stale_or_untimestamped=stale,
            recent_window_days=RECENCY_WINDOW_DAYS,
            reason="no_recent_records",
        )
    counts = {
        TREATMENT_LESSON_ON: 0,
        TREATMENT_LESSON_OFF: 0,
        TREATMENT_PRE_WIRING: 0,
    }
    for record in recent:
        counts[treatment_of(record)] += 1
    stamped = counts[TREATMENT_LESSON_ON] + counts[TREATMENT_LESSON_OFF]
    details = {
        "runs_dir": str(runs_dir),
        "treatment_counts": counts,
        "ledger_files_skipped": skipped,
        "recent_record_count": len(recent),
        "stale_or_untimestamped": stale,
        "recent_window_days": RECENCY_WINDOW_DAYS,
        "lesson_off_control_accumulating": counts[TREATMENT_LESSON_OFF] > 0,
    }
    if stamped == 0:
        return _result(
            PENDING,
            (
                f"近 {RECENCY_WINDOW_DAYS} 天 {len(recent)} 条记录均为 "
                f"pre_wiring（早于 #270 stamping）"
            ),
            reason="no_stamped_recent_records",
            **details,
        )
    if counts[TREATMENT_LESSON_OFF] > 0:
        return _result(
            PASS,
            (
                f"近 {RECENCY_WINDOW_DAYS} 天 {stamped} 条记录带 #270 "
                f"treatment provenance，其中 {counts[TREATMENT_LESSON_OFF]} "
                "条 lesson_off 对照组在自动积累"
            ),
            **details,
        )
    return _result(
        PENDING,
        (
            "provenance 已 stamp 但近期尚无 lesson_off 对照样本——"
            "对照组需在 OFF flag 下积累"
        ),
        **details,
    )


def check_hash_preview(config_path: Path) -> dict[str, Any]:
    """Identity-change rehearsal (pure in-memory; NOTHING is written).

    Computes the current decision identity vs the shadow (flag ON)
    identity. The shadow config is an in-memory ``model_copy`` —
    ``trader/config.py`` is never modified and no file is written.
    """
    config = load_config(config_path)
    current = ab_decision_config_revision(config)
    shadow_v2 = config.strategy_v2.model_copy(
        update={"lesson_context_in_research": True}
    )
    shadow = ab_decision_config_revision(
        config.model_copy(update={"strategy_v2": shadow_v2})
    )
    if current == shadow:
        return _result(
            FAIL,
            "flag 不参与决策身份哈希——违反 #272 契约（哈希未变化）",
            current_revision=current,
            shadow_revision=shadow,
            changed=False,
        )
    return _result(
        PASS,
        (
            "哈希预演完成：开启 flag 将改变 V2 决策身份指纹，"
            "触发 frozen-snapshot 重冻结（frozen-snapshots.json 的"
            " config_revision 漂移 → 下一次 finalize 以新身份重新冻结；"
            "运行中 run 的 retry 将 fail-closed 拒绝，需新 run）"
        ),
        current_revision=current,
        shadow_revision=shadow,
        changed=True,
        refreeze_consumers=[
            "runs/<RUN_ID>/frozen-snapshots.json (config_revision)",
            "trader.daily._verify_frozen_config_revision (fail-closed drift)",
        ],
        note="纯内存 model_copy 预演——未改任何配置文件、未写任何文件",
    )


def check_regime_b_conclusion(
    db_path: Path,
    marker_path: Path,
    *,
    v2_lifecycle: StrategyLifecycle | None = None,
) -> dict[str, Any]:
    """#379: B-first sequencing gate — regime C must never read as
    promotion-ready before the Regime B (V1/V2 same-card four-gate)
    unified ruling is DONE by the user.
    #415 (2026-10-16): the #110 final adjudication
    (issuecomment-6204400049, V2 REJECTED @ n=24) retired the
    challenger — when the V2 definition lifecycle is RETIRED the
    ruling is DONE by construction (PASS; no sample counting).
    The legacy two-sub-gate fail-closed path below is retained for
    non-retired lifecycles (historical semantics):

    (a) sample floor — read-only count of settled edge-sized-v2
        paper rows in ``trader.db``; < :data:`REGIME_B_MIN_SAMPLES`
        → PENDING with the current ``n`` (the ruling cannot even
        happen yet). A missing/unreadable DB is PENDING, never a
        crash and never PASS.
    (b) human-ruling marker — ``data/regime-b-conclusion.json``
        with ``{"concluded": true, ...}``. The file is created BY
        HAND after the user issues the ruling; this script (and
        every cron) must NEVER write it. Missing/malformed/false →
        PENDING.
    """
    from trader.strategy_versions import EDGE_SIZED_V2_DEFINITION

    if v2_lifecycle is None:
        v2_lifecycle = EDGE_SIZED_V2_DEFINITION.lifecycle
    details: dict[str, Any] = {
        "db_path": str(db_path),
        "marker_path": str(marker_path),
        "min_samples": REGIME_B_MIN_SAMPLES,
        "v2_lifecycle": str(v2_lifecycle.value),
    }

    if v2_lifecycle is StrategyLifecycle.RETIRED:
        return _result(
            PASS,
            (
                "Regime B 时序门通过：V2 已终裁退休（#110 final "
                "adjudication 2026-10-16，issuecomment-6204400049；"
                "终裁已出即 done，不再依赖 n≥30 计数；#415）"
            ),
            reason="regime_b_final_adjudication_retired",
            **details,
        )

    settled = None
    if db_path.is_file():
        import sqlite3

        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            (settled,) = conn.execute(
                "SELECT COUNT(*) FROM strategy_results "
                "WHERE strategy_id LIKE 'edge-sized-v2:%' "
                "AND execution_status = 'paper_settled'"
            ).fetchone()
        except sqlite3.Error as exc:  # unreadable ≠ missing ≠ PASS
            details["db_error"] = str(exc)
        finally:
            conn.close()
    else:
        details["db_error"] = "trader.db not found"

    if settled is None:
        return _result(
            PENDING,
            (
                "Regime B 样本库不可读——无法核实 edge-sized-v2 已结算样本数"
                "（fail-closed：按未达标处理，#379）"
            ),
            reason="regime_b_db_unreadable",
            **details,
        )
    details["settled_samples"] = settled
    if settled < REGIME_B_MIN_SAMPLES:
        return _result(
            PENDING,
            (
                f"Regime B 样本未攒满：edge-sized-v2 已结算 {settled}"
                f"/{REGIME_B_MIN_SAMPLES}——V1/V2 四 Gate 对照统一裁决"
                "尚未到期（#379：时序门，B 未完 C 不得 ready）"
            ),
            reason="regime_b_samples_below_floor",
            **details,
        )

    concluded = False
    if marker_path.is_file():
        try:
            payload = json.loads(marker_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            details["marker_error"] = str(exc)
        else:
            # R1-P1: 严格类型门——裸标量（非 dict）是手写 marker 的常见
            # 手误；宽松真值会把 "false"/"yes"/1 当 True，绕过人工终审。
            if not isinstance(payload, dict):
                details["marker_error"] = (
                    f"marker 不是 JSON object（得到 {type(payload).__name__}）"
                )
            else:
                concluded = payload.get("concluded") is True
    details["concluded"] = concluded
    if not concluded:
        return _result(
            PENDING,
            (
                f"Regime B 样本已攒满（{settled}≥{REGIME_B_MIN_SAMPLES}）但"
                f"用户统一终审标记缺失（{marker_path} 无 concluded=true）"
                "——人工落盘终裁后此项才 PASS（#379）"
            ),
            reason="regime_b_ruling_marker_missing",
            **details,
        )
    return _result(
        PASS,
        (
            f"Regime B 时序门通过：样本 {settled}≥{REGIME_B_MIN_SAMPLES}"
            " 且用户统一终审已落盘（#379）"
        ),
        **details,
    )


# -- runner ----------------------------------------------------------------


def build_checklist(
    config_path: Path,
    registry_root: Path,
    runs_dir: Path,
    *,
    now: str | None = None,
    db_path: Path | None = None,
    regime_b_marker_path: Path | None = None,
    regime_b_v2_lifecycle: Any = None,
    hypothesis_carriers: tuple[str, ...] | None = None,
    carrier_citation: str | None = None,
) -> dict[str, Any]:
    from datetime import UTC, datetime

    # #420 review P2-1: hypothesis_carriers=() is the EXPLICIT
    # disable contract — an empty tuple skips the carrier exception
    # entirely (falls back to the original PENDING semantics), letting
    # operators turn the #420 exception off after the experiment
    # concludes without code changes. Only None (unset) inherits the
    # SSOT default carrier whitelist.
    if hypothesis_carriers is None:
        # #420: default carrier declaration = the user-approved
        # hypothesis-carrier whitelist (SSOT: trader.lessons.v1l).
        from trader.lessons.v1l import (
            V1L_CITATION,
            V1L_HYPOTHESIS_CARRIERS,
        )

        hypothesis_carriers = V1L_HYPOTHESIS_CARRIERS
        carrier_citation = carrier_citation or V1L_CITATION

    checks: dict[str, dict[str, Any]] = {}

    flag = check_flag_off(config_path)
    checks["flag_lesson_context_off"] = flag
    if flag["status"] == FAIL:
        # Hard refusal: the promotion already happened / was bypassed.
        # Remaining checks are moot for THIS checklist's purpose.
        checks["registry_loadable"] = _result(
            PENDING, "flag 已开——后续检查跳过（硬拒绝）", reason="skipped_flag_on"
        )
        checks["registry_chain_healthy"] = _result(
            PENDING, "flag 已开——后续检查跳过（硬拒绝）", reason="skipped_flag_on"
        )
        checks["injectable_lesson_buckets"] = _result(
            PENDING, "flag 已开——后续检查跳过（硬拒绝）", reason="skipped_flag_on"
        )
        checks["domain_injectable_lessons"] = _result(
            PENDING, "flag 已开——后续检查跳过（硬拒绝）", reason="skipped_flag_on"
        )
        checks["delegation_provenance_stamped"] = _result(
            PENDING, "flag 已开——后续检查跳过（硬拒绝）", reason="skipped_flag_on"
        )
        checks["hash_preview_changed"] = _result(
            PENDING, "flag 已开——后续检查跳过（硬拒绝）", reason="skipped_flag_on"
        )
        checks["regime_b_conclusion_done"] = _result(
            PENDING, "flag 已开——后续检查跳过（硬拒绝）", reason="skipped_flag_on"
        )
        ready = False
        exit_code = EXIT_FLAG_ALREADY_ON
    else:
        loadable, chain, entries = check_registry(registry_root)
        checks["registry_loadable"] = loadable
        checks["registry_chain_healthy"] = chain
        checks["injectable_lesson_buckets"] = check_injectable_buckets(entries)
        checks["domain_injectable_lessons"] = check_domain_injectable(
            entries,
            hypothesis_carriers=hypothesis_carriers,
            carrier_citation=carrier_citation,
        )
        checks["delegation_provenance_stamped"] = check_delegation_provenance(
            runs_dir, now=now
        )
        checks["hash_preview_changed"] = check_hash_preview(config_path)
        checks["regime_b_conclusion_done"] = check_regime_b_conclusion(
            db_path if db_path is not None else ROOT / "data" / "trader.db",
            regime_b_marker_path
            if regime_b_marker_path is not None
            else ROOT / REGIME_B_MARKER_RELATIVE,
            v2_lifecycle=regime_b_v2_lifecycle,
        )
        statuses = [c["status"] for c in checks.values()]
        ready = all(s == PASS for s in statuses)
        exit_code = EXIT_READY if ready else EXIT_NOT_READY

    return {
        "schema": REGIME_C_READINESS_SCHEMA,
        "issue": 272,
        "generated_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "read_only": True,
        "flag_target": "strategy_v2.lesson_context_in_research",
        "checks": checks,
        "promotion_ready": ready,
        "exit_code": exit_code,
    }


def render_summary(checklist: dict[str, Any]) -> str:
    icons = {PASS: "✅", FAIL: "❌", PENDING: "⏳"}
    lines = [
        "# Regime C (lesson_context_in_research) Promotion Readiness",
        f"generated_at: {checklist['generated_at']}  (read-only, issue #272)",
        "",
    ]
    for name, result in checklist["checks"].items():
        lines.append(
            f"{icons.get(result['status'], '?')} [{result['status']}] {name}"
            f" — {result['summary']}"
        )
    lines.append("")
    lines.append(
        f"PROMOTION_READY={str(checklist['promotion_ready']).lower()}"
        "（全部 PASS 才 ready；PENDING 表示证据未积累，FAIL 表示阻断）"
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "#272 regime C promotion readiness check (READ-ONLY — "
            "never flips the flag, never writes files)"
        )
    )
    parser.add_argument("--config", type=Path, default=ROOT / "config.toml")
    parser.add_argument(
        "--registry-root",
        type=Path,
        default=ROOT / "data" / "lesson-registry",
    )
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=ROOT / "data" / "trader.db",
        help="read-only path to trader.db for the #379 Regime B sample gate",
    )
    parser.add_argument(
        "--regime-b-marker",
        type=Path,
        default=ROOT / REGIME_B_MARKER_RELATIVE,
        help=(
            "user-authored Regime B ruling marker "
            "(data/regime-b-conclusion.json); never written by this script"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print ONLY the structured checklist JSON",
    )
    args = parser.parse_args(argv)

    checklist = build_checklist(
        args.config,
        args.registry_root,
        args.runs_dir,
        db_path=args.db_path,
        regime_b_marker_path=args.regime_b_marker,
    )
    if args.json:
        print(json.dumps(checklist, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        print(render_summary(checklist))
        print()
        print(json.dumps(checklist, indent=2, sort_keys=True, ensure_ascii=False))
    return checklist["exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
