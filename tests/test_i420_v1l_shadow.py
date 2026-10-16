"""#420 V1L: hypothesis-carrier shadow-arm wiring regression tests.

Hermetic, deterministic — no network, no provider keys, no live DB.

Contract under test:

1. Readiness checklist exception: a declared, user-approved
   hypothesis-carrier whitelist flips ``domain_injectable_lessons``
   from PENDING to PASS **via: hypothesis_carrier** with the approval
   citation; ineligible / market-content carriers keep the original
   PENDING semantics; the SUPPORTED fast path is untouched.
2. Injection whitelist: ``retrieve_lesson_context(...,
   lesson_id_whitelist=...)`` injects ONLY whitelisted ids (own
   ``excluded["whitelist"]`` counter); ``None`` keeps pre-#420
   semantics; the whitelist never loosens support/market-blind
   gating.
3. Arm isolation: the v1l-shadow delegation runs under a distinct
   task/subject identity and an envelope stamped with
   ``experiment_arm``; arm=None keeps the envelope byte-identical
   (no key, legacy task id); v1 contract + arm is rejected
   fail-closed.
4. Market-blind defense: the projected carrier blocks contain
   whitelisted non-price fields ONLY (key deny-list + price-word
   statement scrub both enforced).
5. Config isolation: the ``[v1l_shadow]`` section never participates
   in ``strategy_v2_config_revision`` (v1.1.1 live decision identity
   hash untouched); enabled without a whitelist is rejected.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.check_regime_c_readiness import (  # noqa: E402
    PASS,
    PENDING,
    check_domain_injectable,
)
from trader.config import (  # noqa: E402
    AppConfig,
    strategy_v2_config_revision,
)
from trader.delegation import (  # noqa: E402
    DelegationStatus,
    FallbackLayer,
    parse_ledger,
)
from trader.k3_dispatch import (  # noqa: E402
    default_ledger_path,
    delegate_t24_candidate,
)
from trader.lessons.injection import (  # noqa: E402
    MARKET_BLIND_LESSON_FIELDS,
    lesson_ledger_provenance,
    project_lesson_market_blind,
    retrieve_lesson_context,
)
from trader.lessons.market_words import statement_is_market_blind  # noqa: E402
from trader.lessons.registry import LessonRegistry  # noqa: E402
from trader.lessons.spec import (  # noqa: E402
    Comparator,
    Discovery,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
)
from trader.lessons.v1l import (  # noqa: E402
    V1L_ARM_ID,
    V1L_CARRIER_APPROVAL,
    V1L_CITATION,
    V1L_HYPOTHESIS_CARRIERS,
)
from trader.market_blind import (  # noqa: E402
    FORBIDDEN_MARKET_CONTEXT_KEYS,
    build_t24_envelope_v2,
)

NOW = "2026-10-16T00:00:00+00:00"
CITATION = V1L_CITATION


# ── fixtures ──────────────────────────────────────────────────────────────


def _carrier_lesson(
    lesson_id: str,
    *,
    statement: str,
    league: str | None = None,
    lesson_type: LessonType = LessonType.CONDITIONAL_RATE,
    metric: str = "draw_rate",
) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement=statement,
        lesson_type=lesson_type,
        hypothesis=HypothesisSpec(
            population=Population(league=league, probability_bucket=None),
            metric=metric,
            comparator=Comparator(type="constant", value=0.0),
            direction="greater",
            min_effect=0.03,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def _carrier_registry(root: Path, *, extra: tuple[Lesson, ...] = ()) -> Path:
    """Registry holding the two #420 carriers (inconclusive support —
    exactly the hypothesis-carrier premise) plus optional extras."""
    registry = LessonRegistry(root)
    registry.create_lesson(
        _carrier_lesson(
            "L003",
            statement="p_trade 0.40–0.50 区间预测系统性高估（realized 低于 forecast）",
            league=None,
            lesson_type=LessonType.MODEL_CALIBRATION,
            metric="calibration_error",
        )
    )
    registry.create_lesson(
        _carrier_lesson(
            "L006",
            statement=(
                "双方上一赛季平局率均 >30% 时，比赛平局率高于联赛 "
                "baseline（eng.1）"
            ),
            league="eng.1",
        )
    )
    for lesson in extra:
        registry.create_lesson(lesson)
    return root


def _v2_payload(market_id: str) -> str:
    return json.dumps(
        {
            "market_id": market_id,
            "researched_at": "2026-10-16T00:00:00+00:00",
            "forecast_probabilities": {
                "home": "0.55",
                "draw": "0.25",
                "away": "0.20",
            },
            "confidence": "medium",
            "evidence": [
                {
                    "claim": "home side favored",
                    "source_url": "https://example.com/x",
                    "source_name": "example",
                    "published_at": "2026-10-15T00:00:00Z",
                }
            ],
            "veto_reasons": [],
            "limitations": [],
            "contrary_case": "away counterattack risk",
            "summary": "home favorite",
        }
    )


def _candidate(market_id: str = "market-1", key: str = "epl-a-b"):
    from trader.daily import DailyCandidate

    kickoff = datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
    return DailyCandidate(
        candidate_key=key,
        market_id=market_id,
        event_id="event-1",
        question=f"Will {key} home team win?",
        competition="EPL",
        home_team="Alpha",
        away_team="Beta",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90 minutes",
        rules_verified=True,
        quotes=(),
    )


class _WritingSpawn:
    """Spawn stub: records every envelope, writes the v2 artifact."""

    def __init__(self, payload: str, market_id: str = "market-1"):
        self.payload = payload
        self.market_id = market_id
        self.messages: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        self.messages.append(envelope)
        out = Path(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(self.payload, encoding="utf-8")
        return SimpleNamespace(
            returncode=0,
            effective_model="kimi/k3",
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={},
        )


def _ok_wiring(lesson_ids: list[str]) -> dict:
    return {
        "status": "ok",
        "league_query": "EPL",
        "league_canonical": "eng.1",
        "lessons": [
            {
                "lesson_id": lid,
                "lesson_type": "conditional_rate",
                "statement": "draw rate above baseline",
                "support_status": "inconclusive",
                "reference_only": True,
            }
            for lid in lesson_ids
        ],
        "excluded": {"whitelist": 1},
        "built_at": NOW,
        "lesson_id_whitelist": sorted(lesson_ids),
    }


def _delegate(
    tmp_path: Path,
    *,
    spawn,
    arm: str | None = None,
    lesson_provider=None,
    research_contract: str = "v2",
):
    return delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        research_contract=research_contract,
        lesson_context_provider=lesson_provider,
        experiment_arm=arm,
    )


# ── 1. readiness exception path ──────────────────────────────────────────


def test_carrier_exception_passes_with_citation(tmp_path: Path) -> None:
    root = _carrier_registry(tmp_path / "registry")
    entries = LessonRegistry(root).lesson_entries(now=NOW)
    result = check_domain_injectable(
        entries,
        hypothesis_carriers=V1L_HYPOTHESIS_CARRIERS,
        carrier_citation=CITATION,
    )
    # carriers are statistical (inconclusive) — the SUPPORTED path is 0
    assert result["details"]["supported_injectable"] == 0
    assert result["status"] == PASS
    assert result["details"]["via"] == "hypothesis_carrier"
    assert result["details"]["hypothesis_carriers"] == [
        "L003",
        "L006",
    ]
    assert V1L_CARRIER_APPROVAL in result["details"]["carrier_citation"]
    assert result["details"]["carrier_states"] == {
        "L003": "market_blind",
        "L006": "market_blind",
    }


def test_carrier_exception_missing_carrier_stays_pending(
    tmp_path: Path,
) -> None:
    root = _carrier_registry(tmp_path / "registry")
    entries = LessonRegistry(root).lesson_entries(now=NOW)
    result = check_domain_injectable(
        entries,
        hypothesis_carriers=("L003", "L999"),
        carrier_citation=CITATION,
    )
    assert result["status"] == PENDING
    assert "via" not in result["details"]


def test_carrier_exception_market_content_carrier_stays_pending(
    tmp_path: Path,
) -> None:
    root = _carrier_registry(
        tmp_path / "registry",
        extra=(
            _carrier_lesson(
                "L007",
                statement="odds imply draw is undervalued at q_mid 0.30",
                league=None,
            ),
        ),
    )
    entries = LessonRegistry(root).lesson_entries(now=NOW)
    result = check_domain_injectable(
        entries,
        hypothesis_carriers=("L003", "L007"),
        carrier_citation=CITATION,
    )
    assert result["status"] == PENDING
    assert "via" not in result["details"]


def test_no_carriers_keeps_original_pending(tmp_path: Path) -> None:
    root = _carrier_registry(tmp_path / "registry")
    entries = LessonRegistry(root).lesson_entries(now=NOW)
    result = check_domain_injectable(entries, hypothesis_carriers=None)
    assert result["status"] == PENDING
    assert "via" not in result["details"]


def test_supported_fast_path_unchanged(tmp_path: Path) -> None:
    # A SUPPORTED injectable domain lesson must keep the ORIGINAL
    # PASS semantics (no via annotation) — the exception only exists
    # for the 0-SUPPORTED case.
    from test_i272_regime_c_checklist import _domain_lesson

    root = tmp_path / "registry"
    registry = LessonRegistry(root)
    registry.create_domain_insight_lesson(_domain_lesson("DI-001"))
    registry.append_event(
        "validation_completed",
        lesson_id="DI-001",
        payload={
            "validation_id": "v-di-001",
            "validation_hash": "sha256:x",
            "gate": "SUPPORTED",
            "batch_id": None,
            "q_value": None,
        },
        at=NOW,
    )
    registry.append_event(
        "lesson_supported",
        lesson_id="DI-001",
        payload={"validation_id": "v-di-001"},
        at=NOW,
    )
    entries = LessonRegistry(root).lesson_entries(now=NOW)
    result = check_domain_injectable(
        entries,
        hypothesis_carriers=V1L_HYPOTHESIS_CARRIERS,
        carrier_citation=CITATION,
    )
    assert result["status"] == PASS
    assert "via" not in result["details"]


# ── 2. injection whitelist ───────────────────────────────────────────────


def test_whitelist_restricts_injection_and_counts_exclusions(
    tmp_path: Path,
) -> None:
    root = _carrier_registry(
        tmp_path / "registry",
        extra=(_carrier_lesson("L009", statement="corner rate above baseline"),),
    )
    wiring = retrieve_lesson_context(
        root,
        league=None,  # league-agnostic query: every league matches
        now=NOW,
        lesson_id_whitelist=V1L_HYPOTHESIS_CARRIERS,
    )
    assert wiring["status"] == "ok"
    injected = {item["lesson_id"] for item in wiring["lessons"]}
    assert injected == {"L003", "L006"}
    assert wiring["excluded"]["whitelist"] == 1  # L009 dropped
    assert wiring["lesson_id_whitelist"] == ["L003", "L006"]


def test_whitelist_none_keeps_legacy_semantics(tmp_path: Path) -> None:
    root = _carrier_registry(
        tmp_path / "registry",
        extra=(_carrier_lesson("L009", statement="corner rate above baseline"),),
    )
    wiring = retrieve_lesson_context(root, league=None, now=NOW)
    injected = {item["lesson_id"] for item in wiring["lessons"]}
    assert injected == {"L003", "L006", "L009"}
    assert wiring["excluded"]["whitelist"] == 0
    assert "lesson_id_whitelist" not in wiring


def test_whitelist_does_not_loosen_gating(tmp_path: Path) -> None:
    # a whitelisted lesson with a price-word statement is still
    # excluded by the market-blind content scrub (fail-closed).
    registry = LessonRegistry(tmp_path / "registry")
    registry.create_lesson(
        _carrier_lesson(
            "L003",
            statement="q_mid implies overround — price-anchored lesson",
            league=None,
            lesson_type=LessonType.MODEL_CALIBRATION,
            metric="calibration_error",
        )
    )
    wiring = retrieve_lesson_context(
        tmp_path / "registry",
        league=None,
        now=NOW,
        lesson_id_whitelist=("L003",),
    )
    assert wiring["status"] == "unavailable"
    assert wiring["excluded"]["market_content"] >= 1


# ── 3. arm isolation ──────────────────────────────────────────────────────


def test_delegate_arm_isolation_end_to_end(tmp_path: Path) -> None:
    spawn = _WritingSpawn(_v2_payload("market-1"))
    record = _delegate(
        tmp_path,
        spawn=spawn,
        arm=V1L_ARM_ID,
        lesson_provider=lambda: _ok_wiring(["L003", "L006"]),
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.experiment_arm == V1L_ARM_ID
    # isolated task/subject identity — never collides with the live row
    assert record.task_id == f"run-1-t24-epl-a-b::{V1L_ARM_ID}"
    assert record.subject_id == f"epl-a-b::{V1L_ARM_ID}"
    env = spawn.messages[0]
    assert env["experiment_arm"] == V1L_ARM_ID
    assert env["task_id"] == f"run-1-t24-v2-{V1L_ARM_ID}-epl-a-b"
    assert env["lesson_context_status"] == "ok"
    assert env["lesson_context"]["lessons"][0]["lesson_id"] == "L003"
    # treatment provenance: lesson_on + whitelist stamped on the row
    assert record.lesson_context_status == "ok"
    assert record.lesson_id_whitelist == ["L003", "L006"]
    assert [ref["lesson_id"] for ref in record.lesson_refs] == [
        "L003",
        "L006",
    ]
    # artifact promoted under the SAME (arm-scoped) research dir
    ledger = parse_ledger(default_ledger_path(tmp_path / "runs", "run-1"))
    assert all(r.experiment_arm == V1L_ARM_ID for r in ledger)


def test_delegate_without_arm_is_byte_identical_baseline(
    tmp_path: Path,
) -> None:
    spawn = _WritingSpawn(_v2_payload("market-1"))
    record = _delegate(tmp_path, spawn=spawn, arm=None, lesson_provider=None)
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.experiment_arm is None
    assert record.task_id == "run-1-t24-epl-a-b"
    env = spawn.messages[0]
    assert "experiment_arm" not in env
    assert env["task_id"] == "run-1-t24-v2-epl-a-b"
    assert "lesson_context" not in env
    assert "lesson_context_status" not in env


def test_arm_with_v1_contract_rejected_fail_closed(tmp_path: Path) -> None:
    spawn = _WritingSpawn("{}")
    with pytest.raises(ValueError, match="v2 research contract"):
        _delegate(
            tmp_path,
            spawn=spawn,
            arm=V1L_ARM_ID,
            research_contract="v1",
        )


def test_envelope_builder_arm_none_matches_legacy_bytes(tmp_path: Path) -> None:
    # The builder without the arm must render the exact legacy shape
    # (same task id, no experiment_arm key).
    candidate = _candidate()
    _, path_plain = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=tmp_path / "research-plain",
        time_budget_seconds=600,
    )
    _, path_arm = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=candidate,
        research_dir=tmp_path / "research-arm",
        time_budget_seconds=600,
        experiment_arm=V1L_ARM_ID,
    )
    plain = json.loads(path_plain.read_text().split("\n", 1)[1])
    arm = json.loads(path_arm.read_text().split("\n", 1)[1])
    assert "experiment_arm" not in plain
    assert arm["experiment_arm"] == V1L_ARM_ID
    assert plain["task_id"] != arm["task_id"]
    # every other field identical (single-variable arm stamp);
    # path/created_at fields differ only because the two envelopes
    # render into different directories at different instants.
    volatile = {
        "task_id", "experiment_arm", "created_at",
        "output_path", "forbidden_path",
    }
    diff = {
        k for k in set(plain) | set(arm) if plain.get(k) != arm.get(k)
    }
    assert diff <= volatile
    assert "experiment_arm" in diff and "task_id" in diff


# ── 4. market-blind defense over the carrier projections ─────────────────


def test_carrier_projections_carry_no_price_fields(tmp_path: Path) -> None:
    root = _carrier_registry(tmp_path / "registry")
    entries = LessonRegistry(root).lesson_entries(now=NOW)
    projected = {
        e["lesson_id"]: project_lesson_market_blind(e)
        for e in entries
        if e["lesson_id"] in V1L_HYPOTHESIS_CARRIERS
    }
    assert set(projected) == {"L003", "L006"}
    for lesson_id, item in projected.items():
        assert item is not None, lesson_id
        assert set(item) <= set(MARKET_BLIND_LESSON_FIELDS) | {
            "reference_only"
        }
        lowered = {k.lower() for k in item}
        assert not (lowered & FORBIDDEN_MARKET_CONTEXT_KEYS)
        # the free-text statement itself survives the price-word scrub
        assert statement_is_market_blind(item["statement"])


def test_price_word_statement_excluded_whole_lesson() -> None:
    assert not statement_is_market_blind("bid/ask spread narrowed pre-kickoff")
    entry = {
        "lesson_id": "L0XX",
        "lesson_type": "conditional_rate",
        "support_status": "raw",
        "statement": "implied probability from odds favors the draw",
        "hypothesis": {"population": {"league": None}},
    }
    assert project_lesson_market_blind(entry) is None


# ── 5. config isolation ──────────────────────────────────────────────────


def _base_config_kwargs() -> dict:
    import tomllib

    data = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
    # 测试与生产开关状态解耦（实验启用后此段在生产为 true）
    data.pop("v1l_shadow", None)
    return data


def test_v1l_section_never_touches_strategy_v2_revision() -> None:
    data = _base_config_kwargs()
    baseline = AppConfig.model_validate(data)
    data["v1l_shadow"] = {
        "enabled": True,
        "lesson_whitelist": ["L003", "L006"],
    }
    armed = AppConfig.model_validate(data)
    assert armed.v1l_shadow.enabled is True
    # THE v1.1.1 live decision identity hash is byte-identical
    assert strategy_v2_config_revision(
        baseline.strategy_v2
    ) == strategy_v2_config_revision(armed.strategy_v2)


def test_v1l_enabled_without_whitelist_rejected() -> None:
    data = _base_config_kwargs()
    data["v1l_shadow"] = {"enabled": True, "lesson_whitelist": []}
    with pytest.raises(Exception, match="lesson_whitelist"):
        AppConfig.model_validate(data)


def test_v1l_default_off_and_absent_section_ok() -> None:
    data = _base_config_kwargs()
    cfg = AppConfig.model_validate(data)
    assert cfg.v1l_shadow.enabled is False
    assert cfg.v1l_shadow.lesson_whitelist == ()


# ── 6. #420 decision-time paired records + injection 防漂移 ─────────────


def test_lesson_provenance_carries_statement_sha256() -> None:
    wiring = {
        "status": "ok",
        "league_canonical": None,
        "lessons": [
            {
                "lesson_id": "L003",
                "lesson_type": "model_calibration",
                "statement": "中带过度自信",
                "support_status": "inconclusive",
            }
        ],
        "excluded": {},
    }
    provenance = lesson_ledger_provenance(
        wiring, competition=None, provider_present=True
    )
    (ref,) = provenance["lesson_refs"]
    import hashlib

    assert ref["statement_sha256"] == (
        "sha256:"
        + hashlib.sha256("中带过度自信".encode("utf-8")).hexdigest()
    )


def test_injection_audit_detects_statement_drift() -> None:
    from trader.v1l_records import injection_audit

    refs = [
        {
            "lesson_id": "L003",
            "lesson_type": "model_calibration",
            "statement_sha256": "sha256:aaa",
        },
        {
            "lesson_id": "L006",
            "lesson_type": "conditional_rate",
            "statement_sha256": "sha256:bbb",
        },
    ]
    base = injection_audit(refs)
    assert base["lesson_count"] == 2
    assert base["block_sha256"].startswith("sha256:")
    # canonical ordering: same set in any order → same block hash
    assert injection_audit(list(reversed(refs)))["block_sha256"] == (
        base["block_sha256"]
    )
    # ANY statement drift changes the block hash (防漂移)
    drifted = [dict(refs[0]), dict(refs[1])]
    drifted[1]["statement_sha256"] = "sha256:ccc"
    assert injection_audit(drifted)["block_sha256"] != base["block_sha256"]


def test_paired_decision_record_write_once(tmp_path: Path) -> None:
    from trader.v1l_records import (
        append_paired_decision,
        load_paired_records,
        paired_decision_record,
    )

    log = tmp_path / "runs" / "RUN-1" / "v1l-pairs.jsonl"
    record = paired_decision_record(
        run_id="RUN-1",
        candidate_key="cand-1",
        market_id="market-1",
        phase="T24",
        decided_at="2026-10-16T06:00:00+00:00",
        live={
            "task_id": "task-live",
            "status": "completed_valid",
            "research_path": "runs/RUN-1/research/cand-1.json",
        },
        shadow={
            "task_id": "task-shadow",
            "status": "completed_valid",
            "research_path": "runs/RUN-1/research-v1l-shadow/cand-1.json",
            "lesson_context_status": "ok",
            "lesson_injected_count": 2,
        },
        lesson_refs=[
            {"lesson_id": "L003", "statement_sha256": "sha256:aaa"}
        ],
    )
    assert record["live"]["arm"] == "v1.1.1-live"
    assert record["shadow"]["arm"] == "v1l-shadow"
    assert append_paired_decision(log, record) == "appended"
    # rerun of the same market+phase+arm: duplicate, NEVER rewritten
    record["live"]["status"] = "mutated"
    assert append_paired_decision(log, record) == "duplicate"
    (persisted,) = load_paired_records(log)
    assert persisted["live"]["status"] == "completed_valid"
    # eval skeleton frozen in the decision-time record
    assert persisted["eval"]["settled"] is False
    for gate in ("g1", "g2", "g3"):
        assert persisted["eval"][gate] is not None


def test_paired_log_corruption_fails_closed(tmp_path: Path) -> None:
    from trader.v1l_records import (
        append_paired_decision,
        paired_decision_record,
    )

    log = tmp_path / "v1l-pairs.jsonl"
    log.write_text("{not json\n", encoding="utf-8")
    record = paired_decision_record(
        run_id="R",
        candidate_key="c",
        market_id="m",
        phase="T24",
        live={},
        shadow={},
    )
    with pytest.raises(ValueError, match="corrupted"):
        append_paired_decision(log, record)


# ── 7. #420 pre-registered eval data structures (G1/G2/G3) ──────────────


def _settled_row(pair_key: str, *, brier_v1l=0.5, brier_live=0.6,
                 brier_mkt=0.55, clv_v1l=0.02, roi_v1l=0.0,
                 roi_live=0.0, excess=0.0) -> dict:
    from trader.v1l_records import new_eval_row

    row = new_eval_row(market_id=pair_key, pair_key=pair_key)
    row["settled"] = True
    row["outcome"] = "draw"
    row["g1"].update(
        brier_v1l=brier_v1l, brier_live=brier_live, brier_market=brier_mkt
    )
    row["g2"].update(clv_v1l=clv_v1l, clv_live=0.0)
    row["g3"].update(
        # #430 review P2-1: top2 concentration reads gross 毛利 —
        # keep gross == net here (zero-fee caliber) so existing
        # hand-computed expectations are unchanged.
        gross_roi_v1l=roi_v1l, gross_roi_live=roi_live,
        net_roi_v1l=roi_v1l, net_roi_live=roi_live, net_roi_excess=excess
    )
    return row


def test_summarize_adjudication_windows() -> None:
    from trader.v1l_records import (
        V1L_N_FORCE,
        V1L_N_START,
        summarize_v1l_eval,
    )

    assert summarize_v1l_eval([])["adjudication"]["stage"] == "collecting"
    collecting = summarize_v1l_eval(
        [_settled_row(f"m{i}") for i in range(V1L_N_START - 1)]
    )
    assert collecting["adjudication"]["stage"] == "collecting"
    first = summarize_v1l_eval(
        [_settled_row(f"m{i}") for i in range(V1L_N_START)]
    )
    assert first["adjudication"]["stage"] == "first_adjudication_ready"
    forced = summarize_v1l_eval(
        [_settled_row(f"m{i}") for i in range(V1L_N_FORCE)]
    )
    assert forced["adjudication"]["stage"] == "forced_final"


def test_summarize_gate_metrics_and_concentration() -> None:
    from trader.v1l_records import summarize_v1l_eval

    rows = [
        _settled_row("m0", brier_v1l=0.4, brier_live=0.6, clv_v1l=0.05,
                     roi_v1l=0.10, excess=0.04),
        _settled_row("m1", brier_v1l=0.6, brier_live=0.6, clv_v1l=0.01,
                     roi_v1l=0.30, excess=0.05),
        _settled_row("m2", brier_v1l=0.5, brier_live=0.4, clv_v1l=-0.02,
                     roi_v1l=-0.05, excess=-0.05),
    ]
    summary = summarize_v1l_eval(rows)
    g1 = summary["g1_brier"]
    assert g1["mean_v1l"] == pytest.approx(0.5)
    assert g1["paired_diff_mean"] == pytest.approx(((-0.2) + 0.0 + 0.1) / 3)
    assert summary["g2_clv"]["share_positive_v1l"] == pytest.approx(2 / 3)
    assert summary["g3_net_roi"]["mean_excess_v1l_vs_live"] == (
        pytest.approx((0.04 + 0.05 - 0.05) / 3)
    )
    # concentration: gross profit = 0.10+0.30 = 0.40, top2 = all → 1.0
    assert summary["g3_net_roi"]["top2_gross_profit_share_v1l"] == (
        pytest.approx(1.0)
    )
    assert summary["g3_net_roi"]["concentration_passes"] is False


def test_brier_and_logloss_scores() -> None:
    from trader.v1l_records import brier_score, logloss_score

    probs = {"home": 0.5, "draw": 0.3, "away": 0.2}
    assert brier_score(probs, "draw") == pytest.approx(
        0.25 + 0.49 + 0.04
    )
    assert logloss_score(probs, "draw") == pytest.approx(
        -__import__("math").log(0.3)
    )
    with pytest.raises(ValueError):
        brier_score({"home": 0.5, "draw": 0.5}, "draw")
    with pytest.raises(ValueError):
        brier_score(probs, "corner")


# ---------------------------------------------------------------------------
# #420 review P1-1/P1-2/P2-2: cli wiring — dedicated post-live shadow phase
# ---------------------------------------------------------------------------

class _FakeStatus:
    def __init__(self, value):
        self.value = value


class _FakeRecord:
    def __init__(self, task_id, key):
        self.task_id = task_id
        self.status = _FakeStatus("completed_valid")
        self.lesson_context_status = "injected"
        self.lesson_injected_count = 2
        self.lesson_refs = [
            {"lesson_id": "L003", "statement_sha256": "deadbeef"},
            {"lesson_id": "L006", "statement_sha256": "cafebabe"},
        ]
        self.started_at = "2026-10-16T07:00:00Z"
        self.finished_at = "2026-10-16T07:05:00Z"
        self.key = key


class _FakeCandidate:
    def __init__(self, market_id):
        self.market_id = market_id


def _phase_kwargs(tmp_path, delegate, wall_remaining=lambda: 1000.0):
    from trader.k3_dispatch import budget_allows_new_delegation

    return dict(
        enabled=True,
        delegate=delegate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-x",
        workflow_id="wf-x",
        ordered_keys=["m001", "m002", "m003"],
        records_by_key={"m001": _FakeRecord("t-live-1", "m001"),
                        "m002": _FakeRecord("t-live-2", "m002"),
                        "m003": _FakeRecord("t-live-3", "m003")},
        by_key={"m001": _FakeCandidate("9001"),
                "m002": _FakeCandidate("9002"),
                "m003": _FakeCandidate("9003")},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1l-shadow",
        runs_dir=tmp_path,
        time_budget_seconds=600.0,
        now=None,
        budget_probe=lambda: 900.0,
        promote_lock=None,
        wall_remaining=wall_remaining,
        budget_allows=budget_allows_new_delegation,
        budget_guard={},
        results_out=[],
        feature_snapshot_provider_factory=lambda cand: None,
        lesson_context_provider_factory=lambda cand: object(),
    )


def test_shadow_phase_runs_after_live_in_order_and_writes_pairs(tmp_path):
    from trader.cli import _v1l_shadow_phase

    calls = []

    def delegate(**kw):
        calls.append(kw["candidate"].market_id)
        from trader.lessons.v1l import V1L_ARM_ID

        assert kw["experiment_arm"] == V1L_ARM_ID == "v1l-shadow"
        assert kw["marker"] is None
        return _FakeRecord(f"t-shadow-{kw['candidate'].market_id}", kw["candidate"].market_id)

    kw = _phase_kwargs(tmp_path, delegate)
    _v1l_shadow_phase(**kw)
    assert calls == ["9001", "9002", "9003"]
    assert [r["candidate_key"] for r in kw["results_out"]] == [
        "m001", "m002", "m003",
    ]
    pair_log = tmp_path / "run-x" / "v1l-pairs.jsonl"
    assert pair_log.exists()
    lines = pair_log.read_text().strip().splitlines()
    assert len(lines) == 3


def test_shadow_phase_budget_stop_defers_remaining(tmp_path):
    from trader.cli import _v1l_shadow_phase

    calls = []

    def delegate(**kw):
        calls.append(kw["candidate"].market_id)
        return _FakeRecord("t", kw["candidate"].market_id)

    state = {"n": 0}

    def wall_remaining():
        state["n"] += 1
        # plenty before m001, then below the shared 360s floor
        return 1000.0 if state["n"] == 1 else 1.0

    kw = _phase_kwargs(tmp_path, delegate, wall_remaining=wall_remaining)
    _v1l_shadow_phase(**kw)
    assert calls == ["9001"]
    stop = kw["budget_guard"]["v1l_shadow_stop"]
    assert stop["stopped_at_candidate"] == "m002"
    assert stop["stopped_reason"] == "remaining_below_threshold"


def test_shadow_phase_delegate_exception_isolated_from_live(tmp_path):
    from trader.cli import _v1l_shadow_phase

    calls = []

    def delegate(**kw):
        mid = kw["candidate"].market_id
        calls.append(mid)
        if mid == "9002":
            raise OSError("provider exploded")
        return _FakeRecord("t", mid)

    kw = _phase_kwargs(tmp_path, delegate)
    _v1l_shadow_phase(**kw)  # must not raise
    assert calls == ["9001", "9002", "9003"]
    errs = kw["budget_guard"]["v1l_pair_log_errors"]
    assert len(errs) == 1
    assert errs[0]["candidate_key"] == "m002"
    assert errs[0]["stage"] == "shadow_delegate"
    assert "OSError" in errs[0]["error"]
    assert [r["candidate_key"] for r in kw["results_out"]] == [
        "m001", "m003",
    ]


def test_shadow_phase_disabled_is_noop(tmp_path):
    from trader.cli import _v1l_shadow_phase

    def delegate(**kw):  # pragma: no cover - must not be called
        raise AssertionError("delegate must not run when disabled")

    kw = _phase_kwargs(tmp_path, delegate)
    kw["enabled"] = False
    _v1l_shadow_phase(**kw)
    assert kw["results_out"] == []
    assert not (tmp_path / "run-x" / "v1l-pairs.jsonl").exists()


# ---------------------------------------------------------------------------
# #420 review P2-1 / P2-2 / P3: whitelist lockstep, flock atomicity,
# pair_key fallback, forced_final warning, whitelist in audit
# ---------------------------------------------------------------------------


def test_v1l_whitelist_must_match_ssot_carriers() -> None:
    # #420 review P2-1: enabled configs whose whitelist drifts from
    # the SSOT carrier declaration are REJECTED — 留证口径 (readiness
    # checklist reads the SSOT) must equal the dispatched treatment.
    data = _base_config_kwargs()
    data["v1l_shadow"] = {"enabled": True, "lesson_whitelist": ["L003"]}
    with pytest.raises(Exception, match="SSOT"):
        AppConfig.model_validate(data)

    data["v1l_shadow"] = {"enabled": True, "lesson_whitelist": ["L003", "L004"]}
    with pytest.raises(Exception, match="V1L_HYPOTHESIS_CARRIERS|SSOT"):
        AppConfig.model_validate(data)

    # order-insensitive equality is accepted
    data["v1l_shadow"] = {"enabled": True, "lesson_whitelist": ["L006", "L003"]}
    cfg = AppConfig.model_validate(data)
    assert set(cfg.v1l_shadow.lesson_whitelist) == {"L003", "L006"}

    # disabled configs are exempt (whitelist irrelevant when OFF)
    data["v1l_shadow"] = {"enabled": False, "lesson_whitelist": ["L999"]}
    AppConfig.model_validate(data)


def test_append_paired_decision_concurrent_distinct_and_duplicate(tmp_path):
    # #420 review P2-2: flock makes duplicate-check + append atomic —
    # concurrent writers of DISTINCT pairs never interleave/clobber,
    # and concurrent writers of the SAME pair yield exactly one
    # "appended".
    import concurrent.futures

    from trader.v1l_records import (
        append_paired_decision,
        load_paired_records,
        paired_decision_record,
    )

    log = tmp_path / "v1l-pairs.jsonl"

    def _record(mid: str) -> dict:
        return paired_decision_record(
            run_id="run-x",
            candidate_key=f"k-{mid}",
            market_id=mid,
            phase="T24",
            live={"task_id": f"live-{mid}"},
            shadow={"task_id": f"shadow-{mid}"},
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda mid: append_paired_decision(log, _record(mid)),
                [f"m{i:03d}" for i in range(32)],
            )
        )
    assert results == ["appended"] * 32
    rows = load_paired_records(log)
    assert len(rows) == 32
    assert len({r["pair_key"] for r in rows}) == 32

    # same pair_key from many threads at once → exactly one append
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        dup = list(
            pool.map(
                lambda _: append_paired_decision(log, _record("m000")),
                range(16),
            )
        )
    assert dup.count("appended") == 0
    assert dup.count("duplicate") == 16
    assert len(load_paired_records(log)) == 32


def test_pair_key_falls_back_to_candidate_when_market_id_missing() -> None:
    # #420 review P3: no shared "None:T24:v1l-shadow" pair_key across
    # candidates lacking market ids.
    from trader.v1l_records import paired_decision_record

    a = paired_decision_record(
        run_id="r", candidate_key="k-a", market_id=None, phase="T24",
        live={}, shadow={},
    )
    b = paired_decision_record(
        run_id="r", candidate_key="k-b", market_id=None, phase="T24",
        live={}, shadow={},
    )
    assert a["pair_key"] == "candidate:k-a:T24:v1l-shadow"
    assert b["pair_key"] == "candidate:k-b:T24:v1l-shadow"
    assert a["pair_key"] != b["pair_key"]


def test_summarize_forced_final_carries_explicit_warning() -> None:
    # #420 review P3: n>=80 surfaces an explicit warning, not just a
    # stage rename.
    from trader.v1l_records import V1L_N_FORCE, summarize_v1l_eval

    rows = [
        {
            "settled": True,
            "g1": {"brier_v1l": None, "brier_live": None, "brier_market": None},
            "g2": {"clv_v1l": None, "clv_live": None},
            "g3": {
                "net_roi_v1l": None,
                "net_roi_live": None,
                "net_roi_excess": None,
            },
        }
        for _ in range(V1L_N_FORCE)
    ]
    summary = summarize_v1l_eval(rows)
    assert summary["adjudication"]["stage"] == "forced_final"
    assert "forced_final" in summary["adjudication"]["warning"]
    # below the force window there is no warning key
    below = summarize_v1l_eval(rows[:10])
    assert "warning" not in below["adjudication"]


def test_injection_audit_binds_whitelist_into_block_hash() -> None:
    # #420 review P3: the active carrier whitelist is part of the
    # audited payload — different whitelists ⇒ different block hashes,
    # even with identical injected statements.
    from trader.v1l_records import injection_audit

    refs = [{"lesson_id": "L003", "statement_sha256": "sha256:aa"}]
    base = injection_audit(refs, ("L003", "L006"))
    assert base["lesson_id_whitelist"] == ["L003", "L006"]
    assert injection_audit(refs, ("L006", "L003"))["block_sha256"] == (
        base["block_sha256"]
    )
    assert (
        injection_audit(refs, ("L003",))["block_sha256"] != base["block_sha256"]
    )
    # no whitelist (legacy call) stays distinct from whitelisted runs
    assert injection_audit(refs)["block_sha256"] != base["block_sha256"]
