"""Issue #296 regression suite: read-side paper settlement dedup (plan C).

Root cause: after the quota incident the backfilled research rewrite changed
input fingerprints, strategy ids gained ``-t24-<fingerprint>`` suffixes, order
idempotency keys stopped colliding, and the same ``(market, phase)`` decision
opportunity was paper-settled once per fingerprint variant (three waves:
9/5, 9/13, 9/19 — e.g. market 4273050 "Brighton vs Arsenal" carries two T24
settled variants double-counting ~-7.61 PnL).

Plan C contract (user ruling, issue #296):

- the DB ledger keeps every historical row untouched (zero writes / zero
  deletes — this suite also asserts the detector path never mutates);
- the canonical paper statistics projection dedups fingerprint-variant
  settlements at the *read* layer: per lineage group
  ``(market, phase, strategy_definition_id, mode, is_baseline)`` only the
  earliest ``paper_settled`` row counts;
- legitimate multiplicity is never collapsed (superseded sole settlements,
  T24 vs T2 multi-channel, distinct strategy definition versions, distinct
  modes);
- excluded rows stay auditable via ``paper_duplicate_result_rows`` with a
  ``duplicate: True`` marker.
"""

import json
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from trader.performance_query import (  # noqa: E402
    SCOPE_PAPER,
    canonical_result_rows,
    paper_duplicate_result_rows,
    performance_summary,
)

SCHEMA = (PROJECT_ROOT / "trader" / "schema.sql").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# fixtures (shape mirrors the real 4273050 rows — see issue #296)
# ---------------------------------------------------------------------------

def _make_db(tmp_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(tmp_path / "trader.db")
    conn.executescript(SCHEMA)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_market(conn: sqlite3.Connection, market_id: str) -> None:
    conn.execute(
        """
        INSERT INTO markets(
            market_id, event_id, league, title, starts_at, rules,
            rules_verified, neg_risk, payload_json
        ) VALUES (?, 'e1', 'epl', 'Home vs Away', '2026-09-19T18:00:00Z',
                  '90 minutes', 1, 0, '{}')
        """,
        (market_id,),
    )


def _seed_definition(conn: sqlite3.Connection, key: str = "sk") -> None:
    conn.execute(
        """
        INSERT INTO strategy_definitions(
            id, strategy_key, version, lifecycle, payload_schema_version,
            parameters_json, code_revision, created_at
        ) VALUES (1, ?, '1_1_1', 'live', 1, '{}', 'rev-1',
                  '2026-09-18T00:00:00Z')
        """,
        (key,),
    )


def _seed_strategy(
    conn: sqlite3.Connection,
    strategy_id: str,
    market_id: str,
    *,
    phase: str,
    created_at: str,
    status: str = "superseded",
    definition_id: int | None = 1,
) -> None:
    conn.execute(
        "INSERT INTO research_runs(id, market_id, phase, created_at, assessment_json)"
        " VALUES (?, ?, ?, ?, '{}')",
        (f"r-{strategy_id}", market_id, phase, created_at),
    )
    conn.execute(
        """
        INSERT INTO strategies(
            id, research_id, market_id, mode, is_baseline, status,
            valid_until, payload_json, strategy_definition_id,
            definition_lifecycle, decision_phase, created_at
        ) VALUES (?, ?, ?, 'conservative', 0, ?,
                  '2026-09-20T00:00:00Z', ?, ?, 'live', ?, ?)
        """,
        (
            strategy_id,
            f"r-{strategy_id}",
            market_id,
            status,
            json.dumps({"covered_outcomes": ["home"], "side": "BUY"}),
            definition_id,
            phase,
            created_at,
        ),
    )


def _seed_paper_result(
    conn: sqlite3.Connection,
    strategy_id: str,
    market_id: str,
    *,
    realized_pnl: str,
    executed_cost: str,
    resolved_at: str = "2026-09-19T17:11:14Z",
    decision_hit: int = 0,
) -> None:
    conn.execute(
        """
        INSERT INTO strategy_results(
            strategy_id, market_id, resolved_at, winning_outcome,
            decision_hit, decision_return_per_share, execution_status,
            executed_shares, executed_cost, fee_amount, payout,
            realized_pnl, payload_json
        ) VALUES (?, ?, ?, 'away', ?, '-0.95', 'paper_settled', '8', ?,
                  '0', '0', ?, '{}')
        """,
        (strategy_id, market_id, resolved_at, decision_hit,
         executed_cost, realized_pnl),
    )


# ---------------------------------------------------------------------------
# the 9/19 Brighton vs Arsenal pattern (market 4273050)
# ---------------------------------------------------------------------------

def _seed_296_fixture(conn: sqlite3.Connection) -> None:
    """Two T24 fingerprint variants settled + one T2 settled, mirroring
    the real market-4273050 rows from the 9/19 wave."""
    _seed_market(conn, "4273050")
    _seed_definition(conn, "football_1x2_edge_sized")
    # original T24 settlement (earliest — canonical)
    _seed_strategy(
        conn,
        "daily-20260918T000408Z-m007-1_1_1-conservative",
        "4273050",
        phase="T24",
        created_at="2026-09-18T12:08:28Z",
    )
    _seed_paper_result(
        conn,
        "daily-20260918T000408Z-m007-1_1_1-conservative",
        "4273050",
        realized_pnl="-7.6154",
        executed_cost="7.6154",
    )
    # fingerprint-suffix variant settled again (#296 artifact)
    _seed_strategy(
        conn,
        "daily-20260918T000408Z-m007-t24-c729e91898a5-1_1_1-conservative",
        "4273050",
        phase="T24",
        created_at="2026-09-19T11:00:51Z",
    )
    _seed_paper_result(
        conn,
        "daily-20260918T000408Z-m007-t24-c729e91898a5-1_1_1-conservative",
        "4273050",
        realized_pnl="-7.6096",
        executed_cost="7.6096",
    )
    # T2 channel settlement (legitimate, different phase)
    _seed_strategy(
        conn,
        "daily-20260918T000408Z-m007-t2-437d3fd8a221-1_1_1-conservative",
        "4273050",
        phase="T2",
        created_at="2026-09-19T12:31:16Z",
        status="candidate",
    )
    _seed_paper_result(
        conn,
        "daily-20260918T000408Z-m007-t2-437d3fd8a221-1_1_1-conservative",
        "4273050",
        realized_pnl="-7.4499",
        executed_cost="7.4499",
    )
    conn.commit()


def test_296_brighton_arsenal_variant_settles_count_once(tmp_path) -> None:
    """Same market+phase fingerprint variants: only the earliest settled
    row enters canonical paper statistics."""
    conn = _make_db(tmp_path)
    _seed_296_fixture(conn)

    rows = canonical_result_rows(conn, scope=SCOPE_PAPER)
    ids = {r["strategy_id"] for r in rows}
    assert len(rows) == 2  # T24 canonical + T2 — NOT 3
    assert "daily-20260918T000408Z-m007-1_1_1-conservative" in ids
    assert "daily-20260918T000408Z-m007-t2-437d3fd8a221-1_1_1-conservative" in ids
    assert (
        "daily-20260918T000408Z-m007-t24-c729e91898a5-1_1_1-conservative"
        not in ids
    )
    pnl = sum(
        Decimal(str(r["realized_pnl"]))
        for r in rows
        if r["realized_pnl"] is not None
    )
    assert pnl == Decimal("-7.6154") + Decimal("-7.4499")


def test_296_summary_reports_duplicate_audit_counts(tmp_path) -> None:
    conn = _make_db(tmp_path)
    _seed_296_fixture(conn)

    summary = performance_summary(conn)
    paper = summary["canonical"]["paper_cash"]
    assert paper["settled_count"] == 2
    assert Decimal(paper["realized_pnl"]) == Decimal("-15.0653")
    audit = paper["duplicate_settlements"]
    assert audit["excluded_count"] == 1
    assert Decimal(audit["excluded_realized_pnl"]) == Decimal("-7.6096")


def test_296_duplicate_rows_carry_marker_in_audit_view(tmp_path) -> None:
    conn = _make_db(tmp_path)
    _seed_296_fixture(conn)

    dups = paper_duplicate_result_rows(conn, "4273050")
    assert len(dups) == 1
    row = dups[0]
    assert (
        row["strategy_id"]
        == "daily-20260918T000408Z-m007-t24-c729e91898a5-1_1_1-conservative"
    )
    assert row["duplicate"] is True
    assert "issue296_fingerprint_variant_settlement" in row["duplicate_reason"]
    # unfiltered audit view sees the same cohort
    assert len(paper_duplicate_result_rows(conn)) == 1


def test_296_ledger_rows_never_modified(tmp_path) -> None:
    """Plan C invariant: the dedup is read-only — every seeded
    strategy_results row survives verbatim."""
    conn = _make_db(tmp_path)
    _seed_296_fixture(conn)
    before = conn.execute(
        "SELECT COUNT(*), GROUP_CONCAT(strategy_id) FROM strategy_results"
    ).fetchone()
    performance_summary(conn)
    tuple(paper_duplicate_result_rows(conn))
    canonical_result_rows(conn, scope=SCOPE_PAPER)
    after = conn.execute(
        "SELECT COUNT(*), GROUP_CONCAT(strategy_id) FROM strategy_results"
    ).fetchone()
    assert tuple(before) == tuple(after)
    assert before[0] == 3


# ---------------------------------------------------------------------------
# legitimate multiplicity is never collapsed
# ---------------------------------------------------------------------------

def test_296_legit_superseded_sole_settlement_stays(tmp_path) -> None:
    """Issue #92 R2 semantics preserved: a superseded lineage whose single
    settled row is the only settlement of its group stays in paper_cash."""
    conn = _make_db(tmp_path)
    _seed_market(conn, "m-p")
    _seed_definition(conn)
    _seed_strategy(
        conn, "p-old", "m-p", phase="T24", created_at="2026-09-01T01:00:00Z"
    )
    _seed_paper_result(
        conn, "p-old", "m-p", realized_pnl="3.2", executed_cost="4.8"
    )
    # newer sibling of the SAME group, never settled (no execution)
    _seed_strategy(
        conn, "p-new", "m-p", phase="T24", created_at="2026-09-01T02:00:00Z"
    )
    conn.commit()

    paper = performance_summary(conn)["canonical"]["paper_cash"]
    assert paper["settled_count"] == 1
    assert Decimal(paper["realized_pnl"]) == Decimal("3.2")
    assert paper["duplicate_settlements"]["excluded_count"] == 0
    assert paper_duplicate_result_rows(conn) == ()


def test_296_multichannel_t24_vs_t2_both_counted(tmp_path) -> None:
    """T-24 and T-2 are different decision phases — one settled order
    each is legitimate multi-channel, not a duplicate."""
    conn = _make_db(tmp_path)
    _seed_market(conn, "m-ch")
    _seed_definition(conn)
    _seed_strategy(
        conn, "s-t24", "m-ch", phase="T24", created_at="2026-09-10T01:00:00Z"
    )
    _seed_paper_result(
        conn, "s-t24", "m-ch", realized_pnl="-1.0", executed_cost="2.0"
    )
    _seed_strategy(
        conn, "s-t2", "m-ch", phase="T2", created_at="2026-09-10T12:00:00Z"
    )
    _seed_paper_result(
        conn, "s-t2", "m-ch", realized_pnl="2.0", executed_cost="3.0"
    )
    conn.commit()

    paper = performance_summary(conn)["canonical"]["paper_cash"]
    assert paper["settled_count"] == 2
    assert Decimal(paper["realized_pnl"]) == Decimal("1.0")
    assert paper["duplicate_settlements"]["excluded_count"] == 0


def test_296_distinct_definition_versions_both_counted(tmp_path) -> None:
    """Different strategy definition versions are distinct observations
    even within the same market+phase."""
    conn = _make_db(tmp_path)
    _seed_market(conn, "m-v")
    conn.executemany(
        """
        INSERT INTO strategy_definitions(
            id, strategy_key, version, lifecycle, payload_schema_version,
            parameters_json, code_revision, created_at
        ) VALUES (?, ?, ?, 'live', 1, '{}', 'rev-1',
                  '2026-09-01T00:00:00Z')
        """,
        [(1, "sk-a", "1_1_1"), (2, "sk-b", "1_2_0")],
    )
    _seed_strategy(
        conn, "s-v1", "m-v", phase="T24",
        created_at="2026-09-10T01:00:00Z", definition_id=1,
    )
    _seed_paper_result(
        conn, "s-v1", "m-v", realized_pnl="1.0", executed_cost="2.0"
    )
    _seed_strategy(
        conn, "s-v2", "m-v", phase="T24",
        created_at="2026-09-10T02:00:00Z", definition_id=2,
    )
    _seed_paper_result(
        conn, "s-v2", "m-v", realized_pnl="-0.5", executed_cost="1.0"
    )
    conn.commit()

    paper = performance_summary(conn)["canonical"]["paper_cash"]
    assert paper["settled_count"] == 2
    assert Decimal(paper["realized_pnl"]) == Decimal("0.5")
    assert paper["duplicate_settlements"]["excluded_count"] == 0


def test_296_distinct_modes_both_counted(tmp_path) -> None:
    """A/B dual paper books (issue #92): different modes are separate
    attribution books and never collapse."""
    conn = _make_db(tmp_path)
    _seed_market(conn, "m-ab")
    _seed_definition(conn)
    for mode, sid in (("conservative", "s-cons"), ("aggressive", "s-aggr")):
        conn.execute(
            "INSERT INTO research_runs(id, market_id, phase, created_at,"
            " assessment_json) VALUES (?, 'm-ab', 'T24',"
            " '2026-09-10T01:00:00Z', '{}')",
            (f"r-{sid}",),
        )
        conn.execute(
            """
            INSERT INTO strategies(
                id, research_id, market_id, mode, is_baseline, status,
                valid_until, payload_json, strategy_definition_id,
                definition_lifecycle, decision_phase, created_at
            ) VALUES (?, ?, 'm-ab', ?, 0, 'superseded',
                      '2026-09-11T00:00:00Z', '{}', 1, 'live', 'T24',
                      '2026-09-10T01:00:00Z')
            """,
            (sid, f"r-{sid}", mode),
        )
        _seed_paper_result(
            conn, sid, "m-ab", realized_pnl="1.0", executed_cost="2.0"
        )
    conn.commit()

    paper = performance_summary(conn)["canonical"]["paper_cash"]
    assert paper["settled_count"] == 2
    assert paper["duplicate_settlements"]["excluded_count"] == 0


# ---------------------------------------------------------------------------
# P3 hardening (PR #301 review): resolved_at is TEXT and its stored format
# has drifted across writers ("...Z" suffix, "+00:00" offsets, fractional
# seconds — the live ledger carries all three). Lexical string ordering is
# not chronology across those formats, so canonical selection and audit
# ordering must compare normalized timestamps (julianday), not raw TEXT.
# ---------------------------------------------------------------------------

def _seed_variant_pair(
    conn: sqlite3.Connection,
    market_id: str,
    early_id: str,
    early_resolved_at: str,
    dup_id: str,
    dup_resolved_at: str,
) -> None:
    """Two T24 fingerprint variants of one lineage group with
    caller-controlled resolved_at TEXT formats."""
    _seed_market(conn, market_id)
    _seed_definition(conn)
    for sid, resolved_at, created_at in (
        (early_id, early_resolved_at, "2026-09-18T00:00:00Z"),
        (dup_id, dup_resolved_at, "2026-09-19T00:00:00Z"),
    ):
        _seed_strategy(
            conn, sid, market_id, phase="T24", created_at=created_at
        )
        _seed_paper_result(
            conn, sid, market_id,
            realized_pnl="-1.0", executed_cost="2.0",
            resolved_at=resolved_at,
        )
    conn.commit()


def test_296_offset_timestamp_ranks_chronologically(tmp_path) -> None:
    """P3-1: a "+08:00" offset row that lexically sorts AFTER a later
    "Z" row still ranks as the EARLIEST settlement (canonical)."""
    conn = _make_db(tmp_path)
    # 01:00+08:00 == 2026-09-18T17:00Z (earliest instant) but its TEXT
    # sorts after "2026-09-19T00:30:00Z" — lexical order would invert.
    _seed_variant_pair(
        conn, "m-fmt1",
        early_id="s-offset-early",
        early_resolved_at="2026-09-19T01:00:00+08:00",
        dup_id="s-z-late",
        dup_resolved_at="2026-09-19T00:30:00Z",
    )
    ids = {
        r["strategy_id"]
        for r in canonical_result_rows(conn, scope=SCOPE_PAPER)
    }
    assert ids == {"s-offset-early"}
    dups = paper_duplicate_result_rows(conn)
    assert len(dups) == 1
    assert dups[0]["strategy_id"] == "s-z-late"


def test_296_fractional_seconds_rank_after_whole_seconds(tmp_path) -> None:
    """P3-1: '.' (0x2E) sorts before 'Z' (0x5A), so lexically
    "...:00.500Z" < "...:00Z" — the 0.5s-LATER fractional row must not
    win the canonical slot through string comparison."""
    conn = _make_db(tmp_path)
    _seed_variant_pair(
        conn, "m-fmt2",
        early_id="s-whole-second",
        early_resolved_at="2026-09-19T09:00:00Z",
        dup_id="s-fractional-late",
        dup_resolved_at="2026-09-19T09:00:00.500Z",
    )
    ids = {
        r["strategy_id"]
        for r in canonical_result_rows(conn, scope=SCOPE_PAPER)
    }
    assert ids == {"s-whole-second"}
    assert paper_duplicate_result_rows(conn)[0]["strategy_id"] == (
        "s-fractional-late"
    )


def test_296_audit_view_orders_chronologically_mixed_formats(
    tmp_path,
) -> None:
    """P3-2: the audit view's own ORDER BY must use the same
    normalized-timestamp ordering, not raw TEXT."""
    conn = _make_db(tmp_path)
    _seed_market(conn, "m-fmt3")
    _seed_definition(conn)
    variants = (
        # (id, resolved_at TEXT, chronological position)
        ("s-canonical", "2026-09-19T00:00:00Z", 0),
        # fractional-late: lexically FIRST but chronologically second
        ("s-dup-frac", "2026-09-19T10:00:00.500Z", 1),
        # offset row: 12:00+08:00 == 04:00Z — chronologically between
        ("s-dup-offset", "2026-09-19T12:00:00+08:00", 2),
    )
    for sid, resolved_at, _pos in variants:
        _seed_strategy(
            conn, sid, "m-fmt3", phase="T24",
            created_at="2026-09-18T00:00:00Z",
        )
        _seed_paper_result(
            conn, sid, "m-fmt3",
            realized_pnl="-1.0", executed_cost="2.0",
            resolved_at=resolved_at,
        )
    conn.commit()

    # chronological: offset (==04:00Z) before fractional (10:00:00.5Z);
    # raw TEXT order would invert them ("10:00:00.5..." < "12:00:00+08:00")
    dups = paper_duplicate_result_rows(conn, "m-fmt3")
    assert [row["strategy_id"] for row in dups] == [
        "s-dup-offset",
        "s-dup-frac",
    ]


def test_296_duplicate_rows_link_canonical_strategy_id(tmp_path) -> None:
    """P3-3: audit completeness — each duplicate row carries
    duplicate_of_strategy_id pointing at the canonical (earliest)
    settlement of its lineage group."""
    conn = _make_db(tmp_path)
    _seed_296_fixture(conn)

    dups = paper_duplicate_result_rows(conn)
    assert len(dups) == 1
    assert dups[0]["duplicate_of_strategy_id"] == (
        "daily-20260918T000408Z-m007-1_1_1-conservative"
    )
    # and the canonical row itself is not its own duplicate target
    canonical_ids = {
        r["strategy_id"]
        for r in canonical_result_rows(conn, scope=SCOPE_PAPER)
    }
    assert dups[0]["duplicate_of_strategy_id"] in canonical_ids
