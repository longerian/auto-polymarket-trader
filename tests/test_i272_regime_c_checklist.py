"""#272: regime C (lesson_context_in_research) promotion checklist.

Hermetic, deterministic — no network, no provider keys, no live DB.

Contract under test (``scripts/check_regime_c_readiness.py``):

1. Hard refusal: flag already ON → check FAIL + exit code 2, the
   remaining checks are skipped as PENDING, never run.
2. Missing registry → FAIL with reason ``registry_missing`` (not a
   crash); tampered event chain → FAIL with reason
   ``registry_tampered`` (not a crash, NEVER misreported as
   missing); supersede orphan targets → FAIL with reason
   ``supersede_orphan_targets``.
3. All-green path → every check PASS, ``promotion_ready=true``,
   exit code 0.
4. READ-ONLY: running the checklist creates/writes/updates NOTHING
   (byte-identical filesystem snapshot before/after).
5. Hash preview: the in-memory shadow rehearsal changes the
   decision identity, and the on-disk config is untouched.
6. Injectable buckets carry the declared league × support-status
   dimension (per-bucket ``by_support`` breakdown).
7. Provenance recency: empty ledger → PENDING; ledger with no rows
   inside the 14-day window → PENDING (never PASS).
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.check_regime_c_readiness import (  # noqa: E402
    EXIT_FLAG_ALREADY_ON,
    EXIT_NOT_READY,
    EXIT_READY,
    REGIME_B_MIN_SAMPLES,
    build_checklist,
)
from scripts.check_regime_c_readiness import (  # noqa: E402
    main as readiness_main,
)
from trader.lessons.registry import LessonRegistry  # noqa: E402
from trader.lessons.spec import (  # noqa: E402
    Comparator,
    Discovery,
    DomainInsightHypothesis,
    DomainInsightLesson,
    DomainJudgement,
    DomainScenario,
    EvidenceChainItem,
    HypothesisSpec,
    Lesson,
    LessonType,
    Population,
)
from trader.models import StrategyLifecycle  # noqa: E402

NOW = "2026-09-19T00:00:00+00:00"


# ── fixtures ──────────────────────────────────────────────────────────────


def _config_off(tmp_path: Path) -> Path:
    """Repo config untouched — the flag is absent → default OFF."""
    path = tmp_path / "config-off.toml"
    path.write_text((ROOT / "config.toml").read_text(encoding="utf-8"))
    return path


def _config_on(tmp_path: Path) -> Path:
    text = (ROOT / "config.toml").read_text(encoding="utf-8")
    assert "[strategy_v2]" in text
    path = tmp_path / "config-on.toml"
    path.write_text(
        text.replace(
            "[strategy_v2]",
            "[strategy_v2]\nlesson_context_in_research = true",
            1,
        ),
        encoding="utf-8",
    )
    return path


def _lesson(lesson_id: str, *, league: str | None = None, seq: int = 1) -> Lesson:
    return Lesson(
        lesson_id=lesson_id,
        statement="eng.1 draw rate above peers",
        lesson_type=LessonType.RATE_COMPARISON,
        hypothesis=HypothesisSpec(
            population=Population(league=league),
            metric="draw_rate",
            comparator=Comparator(type="constant", value=0.25),
            direction="greater",
            min_effect=0.03 * seq,
        ),
        discovery=Discovery(source="test", cutoff="2026-01-01T00:00:00+00:00"),
        created_at=NOW,
    )


def _registry(root: Path) -> LessonRegistry:
    registry = LessonRegistry(root)
    registry.create_lesson(_lesson("L001", league="eng_1"))
    registry.create_lesson(_lesson("L002", league=None, seq=2))
    # #302 PR-D3: domain 侧开旗条件——registry 带一条 SUPPORTED
    # domain lesson，全绿路径才成立。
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
            "completed_at": NOW,
        },
        at=NOW,
    )
    registry.append_event(
        "lesson_supported",
        lesson_id="DI-001",
        payload={"validation_id": "v-di-001"},
        at=NOW,
    )
    return registry


def _domain_lesson(lesson_id: str) -> DomainInsightLesson:
    return DomainInsightLesson(
        lesson_id=lesson_id,
        hypothesis=DomainInsightHypothesis(
            scenario=DomainScenario(
                league="eng.1",
                scene="rotation_heavy_week",
            ),
            judgement=DomainJudgement(
                direction="draw_risk_underestimated",
                statement=(
                    "密集赛程轮换周：大轮换方平局出现频率系统性偏高"
                ),
                confidence_basis="fine_margins",
            ),
            evidence_chain=(
                EvidenceChainItem(
                    market_id="3989324",
                    pre_match_claim_ref="sha256:pre:abc",
                    post_match_claim_ref="sha256:post:def",
                    source_reliability="official_match_report",
                ),
            ),
        ),
        discovery={  # type: ignore[arg-type]
            "source": "test",
            "cutoff": "2026-01-01T00:00:00+00:00",
        },
        created_at=NOW,
    )


def _ledger(
    runs_dir: Path,
    *,
    status: str | None = "unavailable",
    started_at: str = NOW,
    finished_at: str = NOW,
) -> Path:
    records = [
        {
            "subject_id": f"s-{i:03d}",
            "status": "COMPLETED",
            "lesson_context_status": status,
            "lesson_context_reason": "wiring_off" if status else None,
            "lesson_injected_count": 0 if status else None,
            "lesson_league_canonical": "eng_1" if status else None,
            "started_at": started_at,
            "finished_at": finished_at,
        }
        for i in (1, 2)
    ]
    ledger = runs_dir / "run-2026-09-19" / "delegations.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8"
    )
    return ledger


def _regime_b_state(
    tmp_path: Path,
    *,
    settled: int = REGIME_B_MIN_SAMPLES,
    concluded: bool | None = True,
    db_exists: bool = True,
) -> tuple[Path, Path]:
    """#379 fixture: a hermetic sqlite DB with ``settled`` settled
    edge-sized-v2 rows + the user-authored ruling marker."""
    import sqlite3

    db_path = tmp_path / "trader-fixture.db"
    marker_path = tmp_path / "regime-b-conclusion.json"
    if db_exists:
        with sqlite3.connect(db_path) as conn:
            conn.execute(
                "CREATE TABLE strategy_results ("
                "strategy_id TEXT, market_id TEXT, resolved_at TEXT, "
                "winning_outcome TEXT, decision_hit INTEGER, "
                "decision_return_per_share REAL, execution_status TEXT, "
                "executed_shares REAL, executed_cost REAL, fee_amount REAL, "
                "payout REAL, realized_pnl REAL, payload_json TEXT)"
            )
            for i in range(settled):
                conn.execute(
                    "INSERT INTO strategy_results (strategy_id, "
                    "execution_status) VALUES (?, 'paper_settled')",
                    (f"edge-sized-v2:20260901T000000Z:{4000000 + i}:home",),
                )
    if concluded is not None:
        marker_path.write_text(
            json.dumps({"concluded": concluded, "decided_by": "user"}),
            encoding="utf-8",
        )
    return db_path, marker_path


def _fs_snapshot(root: Path) -> dict[Path, tuple[bytes | None, float]]:
    snap: dict[Path, tuple[bytes | None, float]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            snap[path] = (path.read_bytes(), path.stat().st_mtime)
        elif path.is_dir():
            snap[path] = (None, path.stat().st_mtime)
    return snap


# ── 1. hard refusal: flag already ON ─────────────────────────────────────


def test_flag_on_hard_refusal(tmp_path: Path) -> None:
    checklist = build_checklist(
        _config_on(tmp_path), tmp_path / "registry", tmp_path / "runs"
    )
    assert checklist["checks"]["flag_lesson_context_off"]["status"] == "FAIL"
    # every remaining check is skipped as PENDING — never run
    for name in (
        "registry_loadable",
        "registry_chain_healthy",
        "injectable_lesson_buckets",
        "domain_injectable_lessons",
        "delegation_provenance_stamped",
        "hash_preview_changed",
        "regime_b_conclusion_done",
    ):
        check = checklist["checks"][name]
        assert check["status"] == "PENDING"
        assert check["details"]["reason"] == "skipped_flag_on"
    assert checklist["promotion_ready"] is False
    assert checklist["exit_code"] == EXIT_FLAG_ALREADY_ON


# ── 2. missing / damaged registry → FAIL, never a crash ──────────────────


def test_registry_missing_fails_cleanly(tmp_path: Path) -> None:
    checklist = build_checklist(
        _config_off(tmp_path), tmp_path / "registry", tmp_path / "runs"
    )
    assert checklist["checks"]["registry_loadable"]["status"] == "FAIL"
    assert (
        checklist["checks"]["registry_loadable"]["details"]["reason"]
        == "registry_missing"
    )
    # downstream registry checks degrade to PENDING (skipped), not crash
    assert checklist["checks"]["registry_chain_healthy"]["status"] == "PENDING"
    assert checklist["checks"]["injectable_lesson_buckets"]["status"] == "PENDING"
    assert checklist["promotion_ready"] is False
    assert checklist["exit_code"] == EXIT_NOT_READY


def test_registry_tampered_chain_fails_cleanly(tmp_path: Path) -> None:
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    events = registry_root / "lesson-events.jsonl"
    first = json.loads(events.read_text(encoding="utf-8").splitlines()[0])
    first["payload"] = {"tampered": True}  # break the hash, keep JSON valid
    events.write_text(
        json.dumps(first, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    checklist = build_checklist(
        _config_off(tmp_path), registry_root, tmp_path / "runs", now=NOW
    )
    loadable = checklist["checks"]["registry_loadable"]
    chain = checklist["checks"]["registry_chain_healthy"]
    assert loadable["status"] == "FAIL"
    assert chain["status"] == "FAIL"
    # P1 regression: an EXISTING registry that fails verification is
    # tampered — it must never be reported as registry_missing.
    assert loadable["details"]["reason"] == "registry_tampered"
    assert chain["details"]["reason"] == "registry_tampered"
    assert loadable["details"]["reason"] != "registry_missing"
    assert checklist["promotion_ready"] is False
    assert checklist["exit_code"] == EXIT_NOT_READY


# ── 3. all-green path ────────────────────────────────────────────────────


def test_all_green_promotion_ready(tmp_path: Path) -> None:
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    _ledger(runs_dir)  # lesson_off control group accumulating (flag OFF)
    db_path, marker_path = _regime_b_state(tmp_path)  # #379: B gate green
    checklist = build_checklist(
        _config_off(tmp_path),
        registry_root,
        runs_dir,
        now=NOW,
        db_path=db_path,
        regime_b_marker_path=marker_path,
        regime_b_v2_lifecycle=StrategyLifecycle.PAPER,
    )

    assert checklist["checks"]["flag_lesson_context_off"]["status"] == "PASS"
    assert checklist["checks"]["registry_loadable"]["status"] == "PASS"
    assert checklist["checks"]["registry_chain_healthy"]["status"] == "PASS"
    buckets = checklist["checks"]["injectable_lesson_buckets"]["details"]
    assert buckets["total_injectable"] == 2
    assert set(buckets["buckets"]) == {"eng_1", "league_agnostic"}
    # P2-1: the declared league × support-status dimension is real —
    # every bucket carries a by_support breakdown.
    for bucket in buckets["buckets"].values():
        assert bucket["by_support"] == {"raw": 1}
        assert bucket["entries"] == 1
        assert bucket["injectable"] == 1
    provenance = checklist["checks"]["delegation_provenance_stamped"]
    assert provenance["status"] == "PASS"
    assert provenance["details"]["lesson_off_control_accumulating"] is True
    assert provenance["details"]["recent_record_count"] == 2
    assert provenance["details"]["stale_or_untimestamped"] == 0
    assert checklist["checks"]["hash_preview_changed"]["status"] == "PASS"
    domain = checklist["checks"]["domain_injectable_lessons"]
    assert domain["status"] == "PASS"
    assert domain["details"]["supported_injectable"] == 1
    # 统计桶不被 domain 条目污染（domain 走独立检查项）
    assert checklist["checks"]["injectable_lesson_buckets"]["details"][
        "domain_entries_excluded"
    ] == 1
    assert checklist["promotion_ready"] is True
    assert checklist["exit_code"] == EXIT_READY
    # #379: sequencing check participates in the all-green verdict
    regime_b = checklist["checks"]["regime_b_conclusion_done"]
    assert regime_b["status"] == "PASS"
    assert regime_b["details"]["settled_samples"] == REGIME_B_MIN_SAMPLES
    assert regime_b["details"]["concluded"] is True


# ── 3a. #379: regime B sequencing gate ───────────────────────────────────


def test_regime_b_below_sample_floor_is_pending(tmp_path: Path) -> None:
    """n<30 → PENDING even if EVERYTHING else is green (the exact
    9/21 failure mode: technical green inviting premature flip)."""
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    _ledger(runs_dir)
    db_path, marker_path = _regime_b_state(
        tmp_path, settled=REGIME_B_MIN_SAMPLES - 1, concluded=True
    )
    checklist = build_checklist(
        _config_off(tmp_path),
        registry_root,
        runs_dir,
        now=NOW,
        db_path=db_path,
        regime_b_marker_path=marker_path,
        regime_b_v2_lifecycle=StrategyLifecycle.PAPER,
    )
    regime_b = checklist["checks"]["regime_b_conclusion_done"]
    assert regime_b["status"] == "PENDING"
    assert regime_b["details"]["reason"] == "regime_b_samples_below_floor"
    assert regime_b["details"]["settled_samples"] == REGIME_B_MIN_SAMPLES - 1
    assert checklist["promotion_ready"] is False
    assert checklist["exit_code"] == EXIT_NOT_READY


def test_regime_b_ruling_marker_missing_is_pending(tmp_path: Path) -> None:
    """Samples ≥30 but no user ruling marker → PENDING: the unified
    ruling is a HUMAN act, never machine-inferred."""
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    _ledger(runs_dir)
    db_path, marker_path = _regime_b_state(tmp_path, concluded=None)
    checklist = build_checklist(
        _config_off(tmp_path),
        registry_root,
        runs_dir,
        now=NOW,
        db_path=db_path,
        regime_b_marker_path=marker_path,
        regime_b_v2_lifecycle=StrategyLifecycle.PAPER,
    )
    regime_b = checklist["checks"]["regime_b_conclusion_done"]
    assert regime_b["status"] == "PENDING"
    assert regime_b["details"]["reason"] == "regime_b_ruling_marker_missing"
    assert checklist["promotion_ready"] is False


def test_regime_b_db_missing_is_pending_not_crash(tmp_path: Path) -> None:
    """Missing/unreadable DB → fail-closed PENDING, never crash,
    never PASS."""
    checklist = build_checklist(
        _config_off(tmp_path),
        tmp_path / "registry",
        tmp_path / "runs",
        db_path=tmp_path / "nonexistent" / "trader.db",
        regime_b_marker_path=tmp_path / "regime-b-conclusion.json",
        regime_b_v2_lifecycle=StrategyLifecycle.PAPER,
    )
    regime_b = checklist["checks"]["regime_b_conclusion_done"]
    assert regime_b["status"] == "PENDING"
    assert regime_b["details"]["reason"] == "regime_b_db_unreadable"


def test_regime_b_db_table_missing_is_pending_not_crash(tmp_path: Path) -> None:
    """R1-P2: DB file EXISTS but strategy_results table is absent
    (OperationalError) → fail-closed PENDING, never crash."""
    import sqlite3

    db_path = tmp_path / "trader-empty.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE unrelated (id INTEGER)")
    checklist = build_checklist(
        _config_off(tmp_path),
        tmp_path / "registry",
        tmp_path / "runs",
        db_path=db_path,
        regime_b_marker_path=tmp_path / "regime-b-conclusion.json",
        regime_b_v2_lifecycle=StrategyLifecycle.PAPER,
    )
    regime_b = checklist["checks"]["regime_b_conclusion_done"]
    assert regime_b["status"] == "PENDING"
    assert regime_b["details"]["reason"] == "regime_b_db_unreadable"
    assert "db_error" in regime_b["details"]


def test_regime_b_marker_corrupt_json_is_pending_not_crash(tmp_path: Path) -> None:
    """R1-P2: corrupt marker JSON → PENDING with marker_error,
    never crash ( AttributeError-free by design )."""
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    _ledger(runs_dir)
    db_path, marker_path = _regime_b_state(tmp_path)
    marker_path.write_text('{"concluded": tru', encoding="utf-8")  # corrupt
    checklist = build_checklist(
        _config_off(tmp_path),
        registry_root,
        runs_dir,
        now=NOW,
        db_path=db_path,
        regime_b_marker_path=marker_path,
        regime_b_v2_lifecycle=StrategyLifecycle.PAPER,
    )
    regime_b = checklist["checks"]["regime_b_conclusion_done"]
    assert regime_b["status"] == "PENDING"
    assert regime_b["details"]["reason"] == "regime_b_ruling_marker_missing"
    assert "marker_error" in regime_b["details"]
    assert checklist["promotion_ready"] is False


def test_regime_b_marker_scalar_and_loose_values_never_pass(tmp_path: Path) -> None:
    """R1-P1: bare-scalar marker ("true", [true], 123) must not
    crash; loose concluded values ("false"/"yes"/1) must NOT flip
    the gate to PASS — strict ``is True`` semantics."""
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    _ledger(runs_dir)
    db_path, _ = _regime_b_state(tmp_path, concluded=None)
    marker_path = tmp_path / "regime-b-conclusion.json"
    for bad_payload in (
        '"true"',
        "[true]",
        "123",
        '{"concluded": "true"}',
        '{"concluded": "false"}',
        '{"concluded": "yes"}',
        '{"concluded": 1}',
    ):
        marker_path.write_text(bad_payload, encoding="utf-8")
        checklist = build_checklist(
            _config_off(tmp_path),
            registry_root,
            runs_dir,
            now=NOW,
            db_path=db_path,
            regime_b_marker_path=marker_path,
            regime_b_v2_lifecycle=StrategyLifecycle.PAPER,
        )
        regime_b = checklist["checks"]["regime_b_conclusion_done"]
        assert regime_b["status"] == "PENDING", bad_payload
        assert regime_b["details"]["concluded"] is False, bad_payload
        assert checklist["promotion_ready"] is False, bad_payload


def test_regime_b_retired_lifecycle_passes_without_sample_count(tmp_path: Path) -> None:
    """#415: per the #110 final adjudication (2026-10-16) the V2
    challenger is RETIRED — the sequencing gate is DONE by
    construction: PASS even below the legacy n>=30 floor and without
    the hand-authored marker (终裁已出即 done)."""
    from trader.strategy_versions import EDGE_SIZED_V2_DEFINITION

    assert EDGE_SIZED_V2_DEFINITION.lifecycle is StrategyLifecycle.RETIRED
    db_path, marker_path = _regime_b_state(
        tmp_path, settled=REGIME_B_MIN_SAMPLES - 1, concluded=None
    )
    checklist = build_checklist(
        _config_off(tmp_path),
        tmp_path / "registry",
        tmp_path / "runs",
        now=NOW,
        db_path=db_path,
        regime_b_marker_path=marker_path,
    )
    regime_b = checklist["checks"]["regime_b_conclusion_done"]
    assert regime_b["status"] == "PASS"
    assert regime_b["details"]["reason"] == "regime_b_final_adjudication_retired"


def test_no_ledger_records_is_pending_not_fail(tmp_path: Path) -> None:
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    checklist = build_checklist(
        _config_off(tmp_path), registry_root, tmp_path / "runs", now=NOW
    )
    provenance = checklist["checks"]["delegation_provenance_stamped"]
    assert provenance["status"] == "PENDING"
    assert provenance["details"]["reason"] == "no_ledger_records"
    assert checklist["promotion_ready"] is False


def test_stale_ledger_is_pending_not_pass(tmp_path: Path) -> None:
    """P2-2: rows exist but NONE inside the 14-day recency window —
    the control group is not accumulating: PENDING, never PASS."""
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    stale = "2026-01-01T00:00:00+00:00"  # far outside the window
    _ledger(runs_dir, started_at=stale, finished_at=stale)
    checklist = build_checklist(_config_off(tmp_path), registry_root, runs_dir, now=NOW)
    provenance = checklist["checks"]["delegation_provenance_stamped"]
    assert provenance["status"] == "PENDING"
    assert provenance["details"]["reason"] == "no_recent_records"
    assert provenance["details"]["stale_or_untimestamped"] == 2
    assert provenance["details"]["recent_record_count"] == 0
    assert checklist["checks"]["registry_loadable"]["status"] == "PASS"
    assert checklist["promotion_ready"] is False
    assert checklist["exit_code"] == EXIT_NOT_READY


def test_recency_cutoff_boundary_is_inclusive(tmp_path: Path) -> None:
    """P3(R2): pin the exact cutoff semantics — a row stamped at
    precisely ``now - RECENCY_WINDOW_DAYS`` counts as recent (>=),
    one second older is stale. Prevents silent off-by-one drift in
    the control-group accumulation check."""
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    # NOW = 2026-09-19T00:00:00+00:00 → cutoff = 2026-09-05T00:00:00+00:00
    at_cutoff = "2026-09-05T00:00:00+00:00"
    _ledger(runs_dir, started_at=at_cutoff, finished_at=at_cutoff)
    checklist = build_checklist(_config_off(tmp_path), registry_root, runs_dir, now=NOW)
    provenance = checklist["checks"]["delegation_provenance_stamped"]
    assert provenance["status"] == "PASS"
    assert provenance["details"]["recent_record_count"] == 2

    one_second_older = "2026-09-04T23:59:59+00:00"
    runs_dir_older = tmp_path / "runs-older"
    _ledger(runs_dir_older, started_at=one_second_older, finished_at=one_second_older)
    checklist = build_checklist(
        _config_off(tmp_path), registry_root, runs_dir_older, now=NOW
    )
    provenance = checklist["checks"]["delegation_provenance_stamped"]
    assert provenance["status"] == "PENDING"
    assert provenance["details"]["recent_record_count"] == 0


def test_cli_exit_codes(tmp_path: Path, capsys) -> None:
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    # CLI path uses wall-clock now — stamp the fixture with fresh
    # timestamps so the recency window (P2-2) sees them.
    fresh = datetime.now(tz=UTC).isoformat(timespec="seconds")
    _ledger(runs_dir, started_at=fresh, finished_at=fresh)
    db_path, marker_path = _regime_b_state(tmp_path)
    # all green → 0
    assert (
        readiness_main(
            [
                "--config",
                str(_config_off(tmp_path)),
                "--registry-root",
                str(registry_root),
                "--runs-dir",
                str(runs_dir),
                "--db-path",
                str(db_path),
                "--regime-b-marker",
                str(marker_path),
                "--json",
            ]
        )
        == EXIT_READY
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["promotion_ready"] is True
    assert payload["read_only"] is True
    # flag already ON → hard refusal 2
    assert (
        readiness_main(
            [
                "--config",
                str(_config_on(tmp_path)),
                "--registry-root",
                str(registry_root),
                "--runs-dir",
                str(runs_dir),
            ]
        )
        == EXIT_FLAG_ALREADY_ON
    )



# ── 3b. #302 PR-D3: zero SUPPORTED domain lessons → PENDING ────────────


def test_zero_domain_lessons_is_pending_not_pass(tmp_path: Path) -> None:
    """domain 证据未积累 → domain 检查项 PENDING，整体不 ready。"""
    registry_root = tmp_path / "registry"
    registry = LessonRegistry(registry_root)
    registry.create_lesson(_lesson("L001", league="eng_1"))
    runs_dir = tmp_path / "runs"
    _ledger(runs_dir)
    checklist = build_checklist(_config_off(tmp_path), registry_root, runs_dir, now=NOW)
    domain = checklist["checks"]["domain_injectable_lessons"]
    assert domain["status"] == "PENDING"
    assert domain["details"]["supported_injectable"] == 0
    # 观察项存在但不作门槛
    assert "scene_wordlist_coverage" in domain["details"]
    assert checklist["promotion_ready"] is False
    assert checklist["exit_code"] == EXIT_NOT_READY


# ── 4. read-only contract ────────────────────────────────────────────────


def test_checklist_writes_nothing(tmp_path: Path) -> None:
    registry_root = tmp_path / "registry"
    _registry(registry_root)
    runs_dir = tmp_path / "runs"
    _ledger(runs_dir)
    config = _config_off(tmp_path)
    before = _fs_snapshot(tmp_path)
    build_checklist(config, registry_root, runs_dir, now=NOW)
    after = _fs_snapshot(tmp_path)
    assert before == after  # no file created/written/touched anywhere


def test_hash_preview_leaves_config_untouched(tmp_path: Path) -> None:
    config = _config_off(tmp_path)
    text_before = config.read_text(encoding="utf-8")
    stat_before = config.stat().st_mtime_ns
    checklist = build_checklist(config, tmp_path / "registry", tmp_path / "runs")
    assert config.read_text(encoding="utf-8") == text_before
    assert config.stat().st_mtime_ns == stat_before
    preview = checklist["checks"]["hash_preview_changed"]
    assert preview["details"]["changed"] is True
    assert (
        preview["details"]["current_revision"] != preview["details"]["shadow_revision"]
    )
    assert preview["details"]["current_revision"].startswith("sha256:")
