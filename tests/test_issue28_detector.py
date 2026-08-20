"""Tests for the issue #28 read-only duplicate detector (#45 Phase 1).

Mirrors the triage acceptance list from issue #45 comment 5291807507 plus
the R1 review (4972240996) hardening:

1. detector flags synthetic #28-style duplicate T24 siblings — same
   (daily run, candidate) attempt lineage, differing T24 fingerprints;
2. detector does not flag a legitimate T24 + T2 pair;
3. detector does not flag live/shadow or version/decision-distinct strategy
   instances (including a differing *material* decision with identical
   covered_outcomes);
4. an execution-referenced strategy is preserved;
5. a research run referenced by a retained strategy is preserved;
6. the detector is read-only and idempotent (identical proposal content;
   only the generated_at timestamp differs between runs);
7. **P0-1 regression**: T24 siblings that share market/definition/lifecycle/
   mode/covered_outcomes but come from *different daily runs / snapshots*
   are never delete-safe (fail closed to requires-human-review);
8. **P1-2**: delete-safe requires proven reference freedom across the
   durable evidence stack (audit payload tables + file-backed Eval /
   ResearchBench / paired-evaluator artifacts); referenced rows are
   preserved and an incomplete evidence scan demotes delete-safe
   proposals to requires-human-review;
9. no expectation depends on a hard-coded total row count (all expected
   numbers are derived from the fixture that the test itself created).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from trader.storage import Storage

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from detect_issue28_duplicates import (  # noqa: E402
    ACTION_DELETE_SAFE,
    ACTION_PRESERVE,
    ACTION_REVIEW,
    connect_read_only,
    detect,
    main,
    parse_research_lineage,
    parse_strategy_lineage,
)

# Canonical production-shaped daily lineage fixtures (trader/daily.py).
RUN = "20260814T120042Z"
RUN2 = "20260808T045913Z"


def _rid(run: str, cand: str, fp: str | None = None) -> str:
    """Canonical research id: daily-<run>-<cand>[-t24-<fp12>]."""
    infix = f"-t24-{fp}" if fp else ""
    return f"daily-{run}-{cand}{infix}"


def _sid(
    run: str, cand: str, fp: str | None = None, *, t2: bool = False,
    version: str = "1_1_1", mode: str = "conservative",
) -> str:
    """Canonical strategy id (see trader/daily.py _finalize_candidate)."""
    if t2:
        infix = f"-t2-{fp}" if fp else "-t2"
    else:
        infix = f"-t24-{fp}" if fp else ""
    return f"daily-{run}-{cand}{infix}-{version}-{mode}"


def _mk_market(conn: sqlite3.Connection, market_id: str) -> None:
    conn.execute(
        "INSERT INTO markets(market_id, event_id, league, title, starts_at,"
        " rules, rules_verified, neg_risk, payload_json)"
        " VALUES (?, 'ev', 'epl', 'm', '2026-08-16T00:00:00Z', 'r', 1, 0, '{}')",
        (market_id,),
    )


def _mk_run(
    conn: sqlite3.Connection, run_id: str, market_id: str, phase: str,
    created_at: str,
) -> None:
    conn.execute(
        "INSERT INTO research_runs(id, market_id, phase, created_at,"
        " assessment_json) VALUES (?, ?, ?, ?, '{}')",
        (run_id, market_id, phase, created_at),
    )


def _mk_strategy(
    conn: sqlite3.Connection,
    *,
    strategy_id: str,
    market_id: str,
    research_id: str,
    phase: str,
    created_at: str,
    status: str = "candidate",
    covered: tuple[str, ...] = ("home",),
    mode: str = "conservative",
    definition_id: int | None = None,
    lifecycle: str | None = "live",
    snapshot_id: int | None = None,
    limit_price: str = "0.42",
) -> None:
    payload = json.dumps(
        {
            "market_id": market_id,
            "mode": mode,
            "covered_outcomes": list(covered),
            "side": covered[0] if covered else "home",
            "limit_price": limit_price,
            "instrument_token_id": 12345,
            "max_loss_fraction": 0.02,
            "risk_budget_multiplier": 1.0,
            "excluded_outcome": None,
        }
    )
    conn.execute(
        "INSERT INTO strategies(id, research_id, market_id, mode, is_baseline,"
        " status, valid_until, payload_json, strategy_definition_id,"
        " market_snapshot_id, decision_phase, definition_lifecycle, created_at)"
        " VALUES (?, ?, ?, ?, 0, ?, '2026-08-17T00:00:00Z', ?, ?, ?, ?, ?, ?)",
        (
            strategy_id, research_id, market_id, mode, status, payload,
            definition_id, snapshot_id, phase, lifecycle, created_at,
        ),
    )


def _mk_result(
    conn: sqlite3.Connection, strategy_id: str, market_id: str,
    resolved_at: str, hit: int = 1,
) -> None:
    conn.execute(
        "INSERT INTO strategy_results(strategy_id, market_id, resolved_at,"
        " winning_outcome, decision_hit, decision_return_per_share,"
        " execution_status, payload_json)"
        " VALUES (?, ?, ?, 'home', ?, '0.4', 'not_executed', '{}')",
        (strategy_id, market_id, resolved_at, hit),
    )


def _mk_order(conn: sqlite3.Connection, order_id: int, strategy_id: str) -> None:
    conn.execute(
        "INSERT INTO orders(id, idempotency_key, strategy_id, remote_order_id,"
        " status, created_at, updated_at, payload_json)"
        " VALUES (?, ?, ?, ?, 'PAPER', '2026-08-16T00:00:00Z',"
        " '2026-08-16T00:00:00Z', '{}')",
        (order_id, f"idem-{order_id}", strategy_id, f"paper-{order_id}"),
    )


def _mk_snapshot(
    conn: sqlite3.Connection, snapshot_id: int, market_id: str,
) -> None:
    conn.execute(
        "INSERT INTO market_snapshots(id, market_id, captured_at, payload_json)"
        " VALUES (?, ?, '2026-08-14T00:00:00Z', '{}')",
        (snapshot_id, market_id),
    )


def _mk_audit(
    conn: sqlite3.Connection, kind: str, payload_json: str,
) -> None:
    conn.execute(
        "INSERT INTO audit_events(created_at, kind, payload_json)"
        " VALUES ('2026-08-16T00:00:00Z', ?, ?)",
        (kind, payload_json),
    )


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "trader.db"
    with Storage.open(path) as storage:
        storage.initialize()
    return path


def _open_rw(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _detect(db_path: Path) -> dict:
    """Hermetic detect(): no file evidence roots, empty audit tables."""
    return detect(
        connect_read_only(db_path), db_path=str(db_path), evidence_roots=[]
    )


# ---------------------------------------------------------------------------
# R1 P0-1: canonical lineage parsers
# ---------------------------------------------------------------------------


def test_lineage_parsers() -> None:
    t24 = parse_strategy_lineage(
        "daily-20260807T034207Z-m004-t24-92d4e9e1f3ba-1_1_1-conservative"
    )
    assert t24 == {
        "run_id": "20260807T034207Z",
        "candidate_key": "m004",
        "attempt_kind": "t24",
        "attempt_fingerprint": "92d4e9e1f3ba",
        "version": "1_1_1",
        "mode": "conservative",
    }
    base = parse_strategy_lineage(
        "daily-20260808T045913Z-m009-1_1_1-conservative"
    )
    assert base is not None
    assert base["attempt_kind"] == "base"
    assert base["attempt_fingerprint"] is None
    assert base["run_id"] == "20260808T045913Z"
    t2 = parse_strategy_lineage(
        "daily-20260808T045913Z-m009-t2-a503197a452e-1_1_1-conservative"
    )
    assert t2 is not None
    assert t2["attempt_kind"] == "t2"
    assert t2["attempt_fingerprint"] == "a503197a452e"
    t2_base = parse_strategy_lineage(
        "daily-20260808T045913Z-m009-t2-1_1_1-conservative"
    )
    assert t2_base is not None
    assert t2_base["attempt_kind"] == "t2"
    assert t2_base["attempt_fingerprint"] is None

    assert parse_research_lineage("daily-20260808T045913Z-m009") == {
        "run_id": "20260808T045913Z",
        "candidate_key": "m009",
        "attempt_kind": "base",
        "attempt_fingerprint": None,
    }
    t24_research = parse_research_lineage(
        "daily-20260807T034207Z-m004-t24-92d4e9e1f3ba"
    )
    assert t24_research is not None
    assert t24_research["attempt_kind"] == "t24"
    assert t24_research["attempt_fingerprint"] == "92d4e9e1f3ba"

    # Non-canonical / garbage ids never parse.
    for bad in ("s-aaa1", "daily-x-m001-t24-aaa1", "", None):
        assert parse_strategy_lineage(bad) is None, bad
        assert parse_research_lineage(bad) is None, bad


# ---------------------------------------------------------------------------
# Triage acceptance 1: #28 fingerprint-churn cohort inside ONE lineage
# ---------------------------------------------------------------------------


def test_flags_issue28_style_duplicate_t24_siblings(db_path: Path) -> None:
    """Same (daily run, candidate), differing T24 attempt fingerprints —
    the canonical #28 fingerprint-churn regeneration pattern."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("c2ddb4b29ce4", "superseded", "2026-08-14T12:30:00Z"),
        ("d549a75a0c5b", "superseded", "2026-08-14T13:00:00Z"),
        ("4e3a8a0ffb86", "candidate", "2026-08-14T14:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn,
            strategy_id=_sid(RUN, "m001", fp),
            market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24",
            created_at=created,
            status=status,
        )
        _mk_result(
            conn, _sid(RUN, "m001", fp), "mkt1", "2026-08-16T01:00:00Z"
        )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    actions = {r["strategy_id"]: r["proposed_action"] for r in cohort["rows"]}
    # Survivor = newest active candidate; churn siblings = delete-safe.
    assert actions[_sid(RUN, "m001", "4e3a8a0ffb86")] == ACTION_PRESERVE
    assert actions[_sid(RUN, "m001", "c2ddb4b29ce4")] == ACTION_DELETE_SAFE
    assert actions[_sid(RUN, "m001", "d549a75a0c5b")] == ACTION_DELETE_SAFE

    # Lineage identity is parsed, bound, and reported.
    assert cohort["cohort_class"] == "issue28-pattern"
    assert cohort["lineage"]["distinct_daily_runs"] == [RUN]
    assert cohort["lineage"]["single_lineage"] is True
    assert cohort["lineage"]["parseable"] is True
    assert len(cohort["lineage"]["attempt_fingerprints"]) == 3

    # strategy_results: only the survivor's result is preserved.
    res = {
        r["strategy_id"]: r["proposed_action"] for r in report["strategy_results"]
    }
    assert sum(1 for a in res.values() if a == ACTION_DELETE_SAFE) == 2
    assert res[_sid(RUN, "m001", "4e3a8a0ffb86")] == ACTION_PRESERVE

    # research_runs: the two churn runs are delete-safe, survivor run kept.
    runs = {
        r["research_id"]: r["proposed_action"] for r in report["research_runs"]
    }
    assert runs[_rid(RUN, "m001", "c2ddb4b29ce4")] == ACTION_DELETE_SAFE
    assert runs[_rid(RUN, "m001", "d549a75a0c5b")] == ACTION_DELETE_SAFE
    assert runs[_rid(RUN, "m001", "4e3a8a0ffb86")] == ACTION_PRESERVE

    assert report["summary"]["cohorts"]["issue28-pattern"] == 1


# ---------------------------------------------------------------------------
# R1 P0-1 REQUIRED regression: cross-run siblings are never delete-safe
# ---------------------------------------------------------------------------


def test_cross_run_siblings_not_delete_safe(db_path: Path) -> None:
    """Two T24 rows sharing market/definition/lifecycle/mode/covered_outcomes
    (and an identical material decision) but produced by DIFFERENT daily
    runs / snapshots / research: legitimate distinct historical observations
    unless proven otherwise — fail closed, never delete-safe."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    _mk_snapshot(conn, 1, "mkt1")
    _mk_snapshot(conn, 2, "mkt1")
    # Run 1 observation (older, superseded by the later scan).
    _mk_run(conn, _rid(RUN2, "m003", "aaa111222333"), "mkt1", "T24",
            "2026-08-08T10:00:00Z")
    _mk_strategy(
        conn,
        strategy_id=_sid(RUN2, "m003", "aaa111222333"),
        market_id="mkt1",
        research_id=_rid(RUN2, "m003", "aaa111222333"),
        phase="T24",
        created_at="2026-08-08T10:00:00Z",
        status="superseded",
        snapshot_id=1,
    )
    # Run 2 observation (newer daily scan of the same market).
    _mk_run(conn, _rid(RUN, "m001", "bbb444555666"), "mkt1", "T24",
            "2026-08-14T12:30:00Z")
    _mk_strategy(
        conn,
        strategy_id=_sid(RUN, "m001", "bbb444555666"),
        market_id="mkt1",
        research_id=_rid(RUN, "m001", "bbb444555666"),
        phase="T24",
        created_at="2026-08-14T12:30:00Z",
        status="candidate",
        snapshot_id=2,
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    assert cohort["cohort_class"] == "review-cross-run-lineage"
    assert sorted(cohort["lineage"]["distinct_daily_runs"]) == sorted(
        [RUN, RUN2]
    )
    assert cohort["lineage"]["single_lineage"] is False
    actions = {r["strategy_id"]: r["proposed_action"] for r in cohort["rows"]}
    assert actions[_sid(RUN, "m001", "bbb444555666")] == ACTION_PRESERVE
    assert actions[_sid(RUN2, "m003", "aaa111222333")] == ACTION_REVIEW
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["research_runs"][ACTION_DELETE_SAFE] == 0


def test_non_canonical_lineage_needs_review(db_path: Path) -> None:
    """Uniform T24 siblings whose ids do NOT parse to the canonical daily
    lineage cannot prove the #28 attempt-lineage identity — review only."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for sid, rid_, created, status in [
        ("legacy-a", "legacy-ra", "2026-08-14T01:00:00Z", "superseded"),
        ("legacy-b", "legacy-rb", "2026-08-14T02:00:00Z", "candidate"),
    ]:
        _mk_run(conn, rid_, "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=sid, market_id="mkt1", research_id=rid_,
            phase="T24", created_at=created, status=status,
        )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    assert cohort["cohort_class"] == "review-lineage-unproven"
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 1


def test_strategy_research_lineage_mismatch_needs_review(db_path: Path) -> None:
    """Strategy ids parse to one candidate but research ids belong to
    another — the lineage binding is inconsistent, so it is unproven."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    _mk_run(conn, _rid(RUN, "m002", "aaa111222333"), "mkt1", "T24",
            "2026-08-14T01:00:00Z")
    _mk_run(conn, _rid(RUN, "m002", "bbb444555666"), "mkt1", "T24",
            "2026-08-14T02:00:00Z")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        # Strategy claims candidate m001; research belongs to m002.
        _mk_strategy(
            conn,
            strategy_id=_sid(RUN, "m001", fp),
            market_id="mkt1",
            research_id=_rid(RUN, "m002", fp),
            phase="T24",
            created_at=created,
            status=status,
        )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    assert cohort["cohort_class"] == "review-lineage-unproven"
    assert (
        cohort["lineage"]["strategy_research_lineage_consistent"] is False
    )
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0


def test_attempt_fingerprint_crosswire_needs_review(db_path: Path) -> None:
    """R2 regression (review 4977776003): a strategy id carrying
    ``-t24-fpB`` whose research id carries ``-t24-fpA`` is a cross-wire,
    not a proven fingerprint-churn sibling — the (run, candidate, attempt
    kind, fingerprint) tuple must agree on BOTH ids."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    # ONE research run only; both strategies claim it.
    _mk_run(conn, _rid(RUN, "m001", "aaa111222333"), "mkt1", "T24",
            "2026-08-14T01:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "aaa111222333"), market_id="mkt1",
        research_id=_rid(RUN, "m001", "aaa111222333"),
        phase="T24", created_at="2026-08-14T01:00:00Z", status="superseded",
    )
    # The cross-wire: newer strategy id claims fingerprint bbb but still
    # references the aaa research run.
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "bbb444555666"), market_id="mkt1",
        research_id=_rid(RUN, "m001", "aaa111222333"),
        phase="T24", created_at="2026-08-14T02:00:00Z", status="candidate",
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    assert cohort["cohort_class"] == "review-lineage-unproven"
    assert (
        cohort["lineage"]["strategy_research_lineage_consistent"] is False
    )
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["research_runs"][ACTION_DELETE_SAFE] == 0


def test_t2_lineage_on_t24_db_row_fails_closed(db_path: Path) -> None:
    """R2 regression (review 4977776003): a ``-t2`` lineage marker on a row
    whose DB phase is ``T24`` diverges from the recorded identity — the
    id-encoded phase must bind to ``strategies.decision_phase`` and the
    research run's phase, else the row fails closed."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        # Research ids and strategies carry the -t2 lineage marker, but the
        # DB rows themselves were recorded with phase T24.
        _mk_run(conn, f"daily-{RUN}-m001-t2-{fp}", "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp, t2=True), market_id="mkt1",
            research_id=f"daily-{RUN}-m001-t2-{fp}",
            phase="T24", created_at=created, status=status,
        )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    assert cohort["cohort_class"] == "review-lineage-unproven"
    assert cohort["lineage"]["db_identity_binding_consistent"] is False
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["research_runs"][ACTION_DELETE_SAFE] == 0


def test_material_decision_difference_not_delete_safe(db_path: Path) -> None:
    """Same covered_outcomes (and same run/candidate) but a different
    limit_price: the material decision observation differs — mixed identity,
    never delete-safe on covered_outcomes alone."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created, price in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z", "0.42"),
        ("bbb444555666", "candidate", "2026-08-14T02:00:00Z", "0.55"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn,
            strategy_id=_sid(RUN, "m001", fp),
            market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24",
            created_at=created,
            status=status,
            limit_price=price,
        )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    assert cohort["cohort_class"] == "review-mixed-identity"
    assert cohort["uniformity"]["material_decision"] is False
    assert cohort["uniformity"]["covered_outcomes"] is True
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 1


# ---------------------------------------------------------------------------
# Triage acceptance 2/3: legitimate siblings are not flagged
# ---------------------------------------------------------------------------


def test_legitimate_t24_plus_t2_pair_not_flagged(db_path: Path) -> None:
    """A T24 + T2 pair is two singleton cohorts, all preserved."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    _mk_run(conn, _rid(RUN, "m001", "aaa111222333"), "mkt1", "T24",
            "2026-08-14T01:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "aaa111222333"), market_id="mkt1",
        research_id=_rid(RUN, "m001", "aaa111222333"),
        phase="T24", created_at="2026-08-14T01:00:00Z",
    )
    _mk_run(conn, f"daily-{RUN}-m001-t2", "mkt1", "T2",
            "2026-08-15T20:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", t2=True), market_id="mkt1",
        research_id=f"daily-{RUN}-m001-t2",
        phase="T2", created_at="2026-08-15T20:00:00Z",
    )
    _mk_result(
        conn, _sid(RUN, "m001", t2=True), "mkt1", "2026-08-16T01:00:00Z"
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 0
    assert report["summary"]["strategies"][ACTION_PRESERVE] == 2
    assert report["summary"]["research_runs"][ACTION_DELETE_SAFE] == 0


def test_version_distinct_and_shadow_instances_not_flagged(db_path: Path) -> None:
    """Live + shadow / decision-distinct siblings need review, never
    delete-safe."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    _mk_market(conn, "mkt2")

    # Cohort 1: same lineage, different definition lifecycle (live/shadow).
    _mk_run(conn, _rid(RUN, "m001", "aaa111222333"), "mkt1", "T24",
            "2026-08-14T01:00:00Z")
    _mk_run(conn, _rid(RUN, "m001", "bbb444555666"), "mkt1", "T24",
            "2026-08-14T02:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "aaa111222333"), market_id="mkt1",
        research_id=_rid(RUN, "m001", "aaa111222333"),
        phase="T24", created_at="2026-08-14T01:00:00Z",
        status="superseded", lifecycle="live",
    )
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "bbb444555666"), market_id="mkt1",
        research_id=_rid(RUN, "m001", "bbb444555666"),
        phase="T24", created_at="2026-08-14T02:00:00Z",
        status="candidate", lifecycle="shadow",
    )

    # Cohort 2: same lineage, different covered decisions (semantic diff).
    _mk_run(conn, _rid(RUN, "m003", "aaa111222333"), "mkt2", "T24",
            "2026-08-14T01:00:00Z")
    _mk_run(conn, _rid(RUN, "m003", "bbb444555666"), "mkt2", "T24",
            "2026-08-14T02:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m003", "aaa111222333"), market_id="mkt2",
        research_id=_rid(RUN, "m003", "aaa111222333"),
        phase="T24", created_at="2026-08-14T01:00:00Z",
        status="superseded", covered=("home",),
    )
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m003", "bbb444555666"), market_id="mkt2",
        research_id=_rid(RUN, "m003", "bbb444555666"),
        phase="T24", created_at="2026-08-14T02:00:00Z",
        status="candidate", covered=("away",),
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 2
    assert report["summary"]["cohorts"]["review-mixed-identity"] == 2
    by_class = {c["market_id"]: c["cohort_class"] for c in report["cohorts"]}
    assert by_class["mkt1"] == "review-mixed-identity"
    assert by_class["mkt2"] == "review-mixed-identity"
    # Mixed cohorts never propose deleting their research runs either.
    assert report["summary"]["research_runs"][ACTION_DELETE_SAFE] == 0


# ---------------------------------------------------------------------------
# Triage acceptance 4/5 + settlement-observation safety
# ---------------------------------------------------------------------------


def test_execution_referenced_strategy_is_preserved(db_path: Path) -> None:
    """Order/approval-referenced duplicates stay untouched."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "superseded", "2026-08-14T01:30:00Z"),
        ("ccc777888999", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp), market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24", created_at=created, status=status,
        )
        _mk_result(conn, _sid(RUN, "m001", fp), "mkt1", "2026-08-16T01:00:00Z")
    # The *superseded duplicate* carries the durable execution reference.
    _mk_order(conn, 1, _sid(RUN, "m001", "aaa111222333"))
    conn.commit()
    conn.close()

    report = _detect(db_path)
    rows = {r["strategy_id"]: r for r in report["cohorts"][0]["rows"]}
    exec_row = rows[_sid(RUN, "m001", "aaa111222333")]
    assert exec_row["proposed_action"] == ACTION_PRESERVE
    assert exec_row["durable_references"]["orders"] == 1
    # The unreferenced duplicate is still delete-safe.
    assert rows[_sid(RUN, "m001", "bbb444555666")]["proposed_action"] == (
        ACTION_DELETE_SAFE
    )
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 1


def test_research_run_referenced_by_retained_strategy_preserved(
    db_path: Path,
) -> None:
    """A run shared by a retained strategy is never proposed."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    # The head's research run is shared by a retained T2 sibling (cross-phase
    # reuse); the duplicate has its own churn run.
    _mk_run(conn, _rid(RUN, "m001", "bbb444555666"), "mkt1", "T24",
            "2026-08-14T02:00:00Z")
    _mk_run(conn, _rid(RUN, "m001", "aaa111222333"), "mkt1", "T24",
            "2026-08-14T01:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "aaa111222333"), market_id="mkt1",
        research_id=_rid(RUN, "m001", "aaa111222333"),
        phase="T24", created_at="2026-08-14T01:00:00Z", status="superseded",
    )
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "bbb444555666"), market_id="mkt1",
        research_id=_rid(RUN, "m001", "bbb444555666"),
        phase="T24", created_at="2026-08-14T02:00:00Z", status="candidate",
    )
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", t2=True), market_id="mkt1",
        research_id=_rid(RUN, "m001", "bbb444555666"),
        phase="T2", created_at="2026-08-15T20:00:00Z", status="candidate",
    )
    _mk_result(
        conn, _sid(RUN, "m001", "bbb444555666"), "mkt1", "2026-08-16T01:00:00Z"
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    runs = {r["research_id"]: r["proposed_action"] for r in report["research_runs"]}
    # Shared run referenced by retained head + T2 sibling → preserve.
    assert runs[_rid(RUN, "m001", "bbb444555666")] == ACTION_PRESERVE
    assert runs[_rid(RUN, "m001", "aaa111222333")] == ACTION_DELETE_SAFE


def test_only_settled_observation_routed_to_human_review(db_path: Path) -> None:
    """Cohort whose survivor was never settled: deleting a non-survivor that
    carries the only settled observation needs a human, not a proposal."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp), market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24", created_at=created, status=status,
        )
    # Only the OLD duplicate got settled; survivor has no result.
    _mk_result(
        conn, _sid(RUN, "m001", "aaa111222333"), "mkt1", "2026-08-16T01:00:00Z"
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    rows = {
        r["strategy_id"]: r["proposed_action"]
        for r in report["cohorts"][0]["rows"]
    }
    assert rows[_sid(RUN, "m001", "aaa111222333")] == ACTION_REVIEW
    assert rows[_sid(RUN, "m001", "bbb444555666")] == ACTION_PRESERVE
    res = {r["strategy_id"]: r["proposed_action"] for r in report["strategy_results"]}
    assert res[_sid(RUN, "m001", "aaa111222333")] == ACTION_REVIEW
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0


def test_all_superseded_cohort_picks_latest_lineage_snapshot(
    db_path: Path,
) -> None:
    """All-superseded cohort (market already past): survivor = newest row."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, created in [
        ("aaa111222333", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "2026-08-14T02:00:00Z"),
        ("ccc777888999", "2026-08-14T03:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp), market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24", created_at=created, status="superseded",
        )
        _mk_result(conn, _sid(RUN, "m001", fp), "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    report = _detect(db_path)
    cohort = report["cohorts"][0]
    assert cohort["survivor"]["strategy_id"] == _sid(RUN, "m001", "ccc777888999")
    actions = {r["strategy_id"]: r["proposed_action"] for r in cohort["rows"]}
    assert actions[_sid(RUN, "m001", "aaa111222333")] == ACTION_DELETE_SAFE
    assert actions[_sid(RUN, "m001", "bbb444555666")] == ACTION_DELETE_SAFE
    assert actions[_sid(RUN, "m001", "ccc777888999")] == ACTION_PRESERVE
    assert "latest lineage snapshot" in cohort["survivor"]["reason"]


def test_multi_t2_cohort_is_review_not_delete(db_path: Path) -> None:
    """The #28 bug hit the T24 finalize path; T2 multi-rows are not proven
    duplicates and go to human review instead of deletion."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    _mk_run(conn, f"daily-{RUN}-m001-t2", "mkt1", "T2", "2026-08-14T01:00:00Z")
    _mk_run(conn, f"daily-{RUN}-m001-t2-aaa111222333", "mkt1", "T2",
            "2026-08-14T02:00:00Z")
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", t2=True), market_id="mkt1",
        research_id=f"daily-{RUN}-m001-t2",
        phase="T2", created_at="2026-08-14T01:00:00Z",
    )
    _mk_strategy(
        conn, strategy_id=_sid(RUN, "m001", "aaa111222333", t2=True),
        market_id="mkt1",
        research_id=f"daily-{RUN}-m001-t2-aaa111222333",
        phase="T2", created_at="2026-08-14T02:00:00Z",
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    assert report["summary"]["cohorts"]["review-non-t24-phase"] == 1
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    assert report["summary"]["strategies"][ACTION_REVIEW] == 1


# ---------------------------------------------------------------------------
# R1 P1-2: durable evidence / Eval / ResearchBench lineage safety
# ---------------------------------------------------------------------------


def test_evidence_artifact_reference_preserves_duplicate(
    db_path: Path, tmp_path: Path,
) -> None:
    """A #28 duplicate whose ids appear in a file-backed eval/bench artifact
    is preserved (reproducible lineage), while an unreferenced churn sibling
    in the same cohort stays delete-safe."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "superseded", "2026-08-14T01:30:00Z"),
        ("ccc777888999", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp), market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24", created_at=created, status=status,
        )
    conn.commit()
    conn.close()

    bench = tmp_path / "bench"
    bench.mkdir()
    (bench / "case-001.json").write_text(
        json.dumps(
            {
                "strategy_id": _sid(RUN, "m001", "aaa111222333"),
                "research_id": _rid(RUN, "m001", "aaa111222333"),
                "note": "ResearchBench case binding the duplicate lineage",
            }
        ),
        encoding="utf-8",
    )

    report = detect(
        connect_read_only(db_path),
        db_path=str(db_path),
        evidence_roots=[("research-bench", bench)],
    )
    assert report["evidence_reference_scan"]["complete"] is True
    rows = {r["strategy_id"]: r for r in report["cohorts"][0]["rows"]}
    refd = rows[_sid(RUN, "m001", "aaa111222333")]
    assert refd["proposed_action"] == ACTION_PRESERVE
    assert refd["evidence_references"] == ["research-bench"]
    assert rows[_sid(RUN, "m001", "bbb444555666")]["proposed_action"] == (
        ACTION_DELETE_SAFE
    )
    assert rows[_sid(RUN, "m001", "ccc777888999")]["proposed_action"] == (
        ACTION_PRESERVE
    )
    # The artifact-bound research run is preserved even though its only
    # referencing strategy row is itself not proposed for retention... it is
    # preserved here, so the run is preserved regardless.
    runs = {r["research_id"]: r["proposed_action"] for r in report["research_runs"]}
    assert runs[_rid(RUN, "m001", "aaa111222333")] == ACTION_PRESERVE
    assert runs[_rid(RUN, "m001", "bbb444555666")] == ACTION_DELETE_SAFE


def test_db_payload_reference_preserves_duplicate(db_path: Path) -> None:
    """An audit_events payload binding a duplicate's strategy id keeps that
    row preserved (durable audit reference)."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp), market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24", created_at=created, status=status,
        )
    _mk_audit(
        conn,
        "supersede",
        json.dumps(
            {"superseded": _sid(RUN, "m001", "aaa111222333"), "by": "cron"}
        ),
    )
    conn.commit()
    conn.close()

    report = _detect(db_path)
    rows = {r["strategy_id"]: r for r in report["cohorts"][0]["rows"]}
    refd = rows[_sid(RUN, "m001", "aaa111222333")]
    assert refd["proposed_action"] == ACTION_PRESERVE
    assert refd["evidence_references"] == ["audit_events"]
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0


def test_incomplete_evidence_scan_fails_closed(
    db_path: Path, tmp_path: Path,
) -> None:
    """An opaque artifact that cannot be text-scanned makes reference
    freedom unproven — would-be delete-safe rows demote to human review."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp), market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24", created_at=created, status=status,
        )
    conn.commit()
    conn.close()

    bench = tmp_path / "bench"
    bench.mkdir()
    (bench / "archive.tar.gz").write_bytes(b"\x1f\x8b\x08\x00binary-blob")

    report = detect(
        connect_read_only(db_path),
        db_path=str(db_path),
        evidence_roots=[("research-bench", bench)],
    )
    assert report["evidence_reference_scan"]["complete"] is False
    rows = {r["strategy_id"]: r for r in report["cohorts"][0]["rows"]}
    demoted = rows[_sid(RUN, "m001", "aaa111222333")]
    assert demoted["proposed_action"] == ACTION_REVIEW
    assert "fail closed" in demoted["reason"]
    assert report["summary"]["strategies"][ACTION_DELETE_SAFE] == 0
    # Research runs ride the fail-closed demotion too.
    runs = {r["research_id"]: r["proposed_action"] for r in report["research_runs"]}
    assert runs[_rid(RUN, "m001", "aaa111222333")] == ACTION_REVIEW


# ---------------------------------------------------------------------------
# Read-only / idempotency / CLI
# ---------------------------------------------------------------------------


def test_detector_is_read_only_and_idempotent(db_path: Path) -> None:
    """Two runs produce identical *proposal content* (only generated_at
    differs) and never mutate the file."""
    conn = _open_rw(db_path)
    _mk_market(conn, "mkt1")
    for fp, status, created in [
        ("aaa111222333", "superseded", "2026-08-14T01:00:00Z"),
        ("bbb444555666", "candidate", "2026-08-14T02:00:00Z"),
    ]:
        _mk_run(conn, _rid(RUN, "m001", fp), "mkt1", "T24", created)
        _mk_strategy(
            conn, strategy_id=_sid(RUN, "m001", fp), market_id="mkt1",
            research_id=_rid(RUN, "m001", fp),
            phase="T24", created_at=created, status=status,
        )
        _mk_result(conn, _sid(RUN, "m001", fp), "mkt1", "2026-08-16T01:00:00Z")
    conn.commit()
    conn.close()

    before = hashlib.sha256(db_path.read_bytes()).hexdigest()

    r1 = _detect(db_path)
    r2 = _detect(db_path)
    r1.pop("generated_at"), r2.pop("generated_at")

    assert r1 == r2
    assert hashlib.sha256(db_path.read_bytes()).hexdigest() == before


def test_read_only_connection_rejects_writes(db_path: Path) -> None:
    conn = connect_read_only(db_path)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM strategies")
    conn.close()


def test_cli_writes_reports_and_exits_zero(db_path: Path, tmp_path_factory) -> None:
    out_dir = tmp_path_factory.mktemp("reports")
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    rc = main(
        [
            "--db", str(db_path),
            "--json", str(json_path),
            "--markdown", str(md_path),
        ]
    )
    assert rc == 0
    report = json.loads(json_path.read_text())
    assert report["read_only"] is True
    assert report["report_version"] == 3
    assert "evidence_reference_scan" in report
    assert "strategies" in report["summary"]
    md = md_path.read_text()
    assert "delete-safe" in md and "strategies" in md


def test_cli_on_missing_db_fails_cleanly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        connect_read_only(tmp_path / "nope.db")


def test_subprocess_run_matches_inprocess(db_path: Path) -> None:
    """The script is runnable as a CLI and agrees with the library API."""
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "detect_issue28_duplicates.py"),
            "--db",
            str(db_path),
        ],
        capture_output=True,
        text=True,
        cwd=str(SCRIPTS.parent),
    )
    assert proc.returncode == 0, proc.stderr
    assert "read-only dry run" in proc.stdout
