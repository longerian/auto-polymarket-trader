"""Issue #107: harness evolution loop — evolution_events wiring.

Regression coverage per acceptance criteria:
1. every proposal (accepted or rejected) produces exactly one record
2. rejected proposals: rejection_reason non-empty 100% end-to-end
3. full lineage chain (parent → child) reconstructable from the table
4. duplicate proposals deduped against rejection history
5. loop disabled → zero writes
6. semantic boundary: strategy-target proposals rejected + recorded
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.evolution import EvolutionEvent
from trader.harness_evolution import (
    HARNESS_LOOP_SENTINEL,
    HarnessEvolutionLoop,
    HarnessProposal,
    StaticPairedEvaluator,
    find_rejected_by_description,
    lineage_chain,
    variant_content_key,
    variant_revision,
)
from trader.storage import Storage


def _storage(tmp_path: Path) -> Storage:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    return storage


def _loop(storage: Storage, **kwargs) -> HarnessEvolutionLoop:
    defaults = dict(
        evaluator=StaticPairedEvaluator(),
        min_improvement=0.0,
        enabled=True,
        revision_fn=lambda: "a" * 40,
    )
    defaults.update(kwargs)
    return HarnessEvolutionLoop(storage, **defaults)


def _proposal(
    *,
    target: str = "rubric",
    description: str = "tighten veto rubric wording",
    before: float | None = 0.41,
    after: float | None = 0.53,
    trace: str = "trace-1",
) -> HarnessProposal:
    return HarnessProposal(
        target=target,
        mutation_description=description,
        child_variant={"rubric.md": "v2 content"},
        proposer_trace_id=trace,
        fitness_before=before,
        fitness_after=after,
    )


# --- 1. one record per proposal, accept or reject ----------------------


def test_accepted_and_rejected_proposals_each_recorded_once(
    tmp_path: Path,
) -> None:
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage)
        accepted = loop.run_proposal(_proposal())
        rejected = loop.run_proposal(
            _proposal(description="drop evidence freshness gate", after=0.30)
        )
        assert accepted.status == "accepted"
        assert rejected.status == "rejected"
        assert storage.evolution_event_count() == 2
        rows = storage.fetch_evolution_events()
        assert rows[0]["accepted"] == 1
        assert rows[1]["accepted"] == 0
    finally:
        storage.close()


def test_accepted_event_carries_fitness_and_lineage_revisions(
    tmp_path: Path,
) -> None:
    storage = _storage(tmp_path)
    try:
        outcome = _loop(storage).run_proposal(_proposal())
        assert outcome.event is not None
        assert outcome.event.parent_revision == "a" * 40
        assert outcome.event.child_revision.startswith("variant:")
        row = storage.fetch_evolution_events()[0]
        assert row["fitness_before"] == 0.41
        assert row["fitness_after"] == 0.53
        assert row["proposer_trace_id"] == "trace-1"
        assert row["mutation_description"].startswith("[rubric]")
    finally:
        storage.close()


# --- 2. rejection_reason non-empty 100% end-to-end ---------------------


@pytest.mark.parametrize(
    "proposal",
    [
        # fitness regression
        _proposal(description="loosen judge gate", after=0.30),
        # unevaluated (no paired scores)
        _proposal(description="no scores attached", before=None, after=None),
    ],
)
def test_rejection_reason_always_non_empty(tmp_path: Path, proposal) -> None:
    storage = _storage(tmp_path)
    try:
        outcome = _loop(storage).run_proposal(proposal)
        assert outcome.status == "rejected"
        assert storage.evolution_event_count() == 1
        row = storage.fetch_evolution_events()[0]
        assert row["accepted"] == 0
        assert row["rejection_reason"]  # non-empty string
    finally:
        storage.close()


def test_constructor_rejection_reason_guarantee_holds_end_to_end(
    tmp_path: Path,
) -> None:
    """Every rejected row in the DB has non-empty rejection_reason
    (constructor-level check; DB CHECK already enforces at insert)."""
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage)
        for desc, after in [
            ("mut-a", 0.10),
            ("mut-b", None),
            ("mut-c", 0.41),  # equal → below threshold
        ]:
            loop.run_proposal(
                _proposal(description=desc, before=0.41, after=after)
            )
        rejected = storage.fetch_evolution_events(accepted=False)
        assert len(rejected) == 3
        assert all(r["rejection_reason"] for r in rejected)
    finally:
        storage.close()


# --- 3. lineage chain reconstruction -----------------------------------


def test_lineage_chain_rebuilds_parent_to_child(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    try:
        # hand-build a 3-hop chain: A → B → C → D
        now = datetime(2026, 9, 12, tzinfo=UTC)
        revisions = ["a" * 40, "b" * 40, "c" * 40, "d" * 40]
        for parent, child, i in zip(
            revisions, revisions[1:], range(3), strict=False
        ):
            storage.record_evolution_event(
                EvolutionEvent(
                    parent_revision=parent,
                    child_revision=child,
                    mutation_description=f"hop-{i}",
                    fitness_before=0.4,
                    fitness_after=0.5,
                    accepted=True,
                ),
                now,
            )
        chain = lineage_chain(storage, "d" * 40)
        assert [e["mutation_description"] for e in chain] == [
            "hop-0",
            "hop-1",
            "hop-2",
        ]
        assert chain[0]["parent_revision"] == "a" * 40
        assert chain[-1]["child_revision"] == "d" * 40
        # unknown revision → empty chain
        assert lineage_chain(storage, "z" * 40) == []
    finally:
        storage.close()


def test_lineage_chain_from_loop_events(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    try:
        outcome = _loop(storage).run_proposal(_proposal())
        child = outcome.child_revision
        chain = lineage_chain(storage, child)
        assert len(chain) == 1
        assert chain[0]["child_revision"] == child
        assert chain[0]["parent_revision"] == "a" * 40
    finally:
        storage.close()


# --- 4. duplicate proposals deduped against rejection history ----------


def test_duplicate_of_rejected_proposal_is_deduped(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage)
        first = loop.run_proposal(
            _proposal(description="drop evidence freshness gate", after=0.30)
        )
        assert first.status == "rejected"
        dup = find_rejected_by_description(
            storage, "[rubric] drop evidence freshness gate"
        )
        assert dup is not None
        second = loop.run_proposal(
            _proposal(description="drop evidence freshness gate", after=0.99)
        )
        # duplicate must NOT be accepted even with better claimed fitness
        assert second.status == "rejected"
        assert "duplicate" in (second.event.rejection_reason or "")
        # still recorded (one row per proposal)
        assert storage.evolution_event_count() == 2
        rows = storage.fetch_evolution_events()
        assert rows[1]["rejection_reason"].startswith("duplicate")
    finally:
        storage.close()


def test_find_rejected_by_description_none_when_clean(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    try:
        assert find_rejected_by_description(storage, "never seen") is None
    finally:
        storage.close()


# --- 5. disabled loop → zero writes -------------------------------------


def test_disabled_loop_writes_nothing(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage, enabled=False)
        outcome = loop.run_proposal(_proposal())
        assert outcome.status == "skipped-disabled"
        assert outcome.event is None
        assert storage.evolution_event_count() == 0
    finally:
        storage.close()


def test_default_enabled_follows_sentinel(tmp_path: Path) -> None:
    # no sentinel file in test cwd → default-off
    loop = HarnessEvolutionLoop(
        _ := None,  # type: ignore[arg-type]
        sentinel=tmp_path / "missing.enabled",
    )
    assert loop.enabled is False
    sentinel = tmp_path / "harness-loop.enabled"
    sentinel.write_text("", encoding="utf-8")
    loop_on = HarnessEvolutionLoop(None, sentinel=sentinel)  # type: ignore[arg-type]
    assert loop_on.enabled is True


# --- 6. semantic boundary (issue #107 scope item 3) ---------------------


def test_strategy_target_rejected_with_boundary_reason(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    try:
        outcome = _loop(storage).run_proposal(
            _proposal(target="strategy", description="tweak kelly fraction")
        )
        assert outcome.status == "rejected"
        row = storage.fetch_evolution_events()[0]
        assert row["accepted"] == 0
        assert "semantic boundary" in row["rejection_reason"]
    finally:
        storage.close()


def test_fetch_evolution_events_accept_filter(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage)
        loop.run_proposal(_proposal(description="ok-mut", after=0.9))
        loop.run_proposal(_proposal(description="bad-mut", after=0.1))
        assert len(storage.fetch_evolution_events()) == 2
        accepted = storage.fetch_evolution_events(accepted=True)
        rejected = storage.fetch_evolution_events(accepted=False)
        assert len(accepted) == 1 and accepted[0]["accepted"] == 1
        assert len(rejected) == 1 and rejected[0]["accepted"] == 0
    finally:
        storage.close()


# --- PR #180 review regressions -----------------------------------------


def test_rejected_events_carry_synthetic_variant_child_ids(
    tmp_path: Path,
) -> None:
    """P1-1: rejected events get variant_revision()-derived child ids
    (isomorphic to accepted), never child_revision=parent_revision."""
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage)
        for kwargs in (
            dict(target="strategy", description="strat-mut"),
            dict(description="regression-mut", after=0.10),
            dict(description="no-scores", before=None, after=None),
        ):
            outcome = loop.run_proposal(_proposal(**kwargs))
            assert outcome.status == "rejected"
            assert outcome.child_revision is not None
            assert outcome.child_revision.startswith("variant:")
            assert outcome.child_revision != "a" * 40
        # P2-5 rejection (empty trace id) also carries a synthetic id
        outcome = loop.run_proposal(_proposal(description="no-trace", trace=""))
        assert outcome.status == "rejected"
        assert outcome.child_revision.startswith("variant:")
    finally:
        storage.close()


def test_lineage_chain_not_shadowed_by_rejected_sibling(
    tmp_path: Path,
) -> None:
    """P1-1 regression: accepted a→b chain + a rejected proposal on b
    must not shadow the chain — lineage_chain(b) still returns the
    full a→b chain."""
    storage = _storage(tmp_path)
    try:
        parent = "a" * 40
        # hop 1: accepted a → child1
        loop = HarnessEvolutionLoop(
            storage,
            evaluator=StaticPairedEvaluator(),
            min_improvement=0.0,
            enabled=True,
            revision_fn=lambda: parent,
        )
        first = loop.run_proposal(_proposal(description="hop-1"))
        assert first.status == "accepted"
        child = first.child_revision
        # hop 2: accepted child → child2
        loop2 = HarnessEvolutionLoop(
            storage,
            evaluator=StaticPairedEvaluator(),
            min_improvement=0.0,
            enabled=True,
            revision_fn=lambda: child,
        )
        second = loop2.run_proposal(_proposal(description="hop-2"))
        child2 = second.child_revision
        # rejected proposal whose parent is the same child
        loop2.run_proposal(_proposal(description="bad-on-b", after=0.1))
        # lineage of child2 still full 2-hop chain, unshadowed
        chain = lineage_chain(storage, child2)
        assert [e["mutation_description"] for e in chain] == [
            "[rubric] hop-1",
            "[rubric] hop-2",
        ]
        # lineage of child (b) also intact
        assert [e["mutation_description"] for e in lineage_chain(storage, child)] == [
            "[rubric] hop-1"
        ]
    finally:
        storage.close()


def test_evaluator_crash_fails_closed(tmp_path: Path) -> None:
    """P2-2: evaluator exception → proposal persisted as rejected
    ('evaluator error: …'), never silently dropped."""

    def boom(_proposal: HarnessProposal):
        raise RuntimeError("eval harness exploded")

    storage = _storage(tmp_path)
    try:
        loop = _loop(storage, evaluator=boom)
        outcome = loop.run_proposal(_proposal())
        assert outcome.status == "rejected"
        assert storage.evolution_event_count() == 1
        row = storage.fetch_evolution_events()[0]
        assert row["accepted"] == 0
        assert "evaluator error" in row["rejection_reason"]
        assert "eval harness exploded" in row["rejection_reason"]
    finally:
        storage.close()


def test_variant_revision_includes_target_and_description() -> None:
    """P2-3: same parent + same content + different description must
    produce distinct synthetic child ids."""
    base = dict(parent_revision="a" * 40, child_variant={"rubric.md": "v2"})
    id1 = variant_revision(
        "a" * 40, {"rubric.md": "v2"}, target="rubric", mutation_description="d1"
    )
    id2 = variant_revision(
        "a" * 40, {"rubric.md": "v2"}, target="rubric", mutation_description="d2"
    )
    id3 = variant_revision(
        "a" * 40, {"rubric.md": "v2"}, target="prompt", mutation_description="d1"
    )
    assert len({id1, id2, id3}) == 3
    # legacy positional call (no target/description) stays stable
    assert variant_revision("a" * 40, {"rubric.md": "v2"}) == variant_revision(
        "a" * 40, {"rubric.md": "v2"}
    )


def test_same_content_different_description_distinct_variant_ids(
    tmp_path: Path,
) -> None:
    """P2-3 end-to-end: two proposals with identical variant content
    but different descriptions never share a variant id."""
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage)
        one = loop.run_proposal(_proposal(description="wording one", after=0.9))
        two = loop.run_proposal(_proposal(description="wording two", after=0.9))
        assert one.status == "accepted" and two.status == "accepted"
        assert one.child_revision != two.child_revision
        assert one.child_revision.startswith("variant:")
        rows = storage.fetch_evolution_events()
        assert rows[0]["child_revision"] != rows[1]["child_revision"]
    finally:
        storage.close()


def test_content_level_dedup_ignores_description_wording(
    tmp_path: Path,
) -> None:
    """P2-4: dedup key is (parent_revision + variant content hash);
    same content re-proposed under different wording is still a
    duplicate, and description lookup is only a human supplement."""
    storage = _storage(tmp_path)
    try:
        loop = _loop(storage)
        first = loop.run_proposal(
            _proposal(description="drop evidence gate", after=0.30)
        )
        assert first.status == "rejected"
        # different wording, same variant content → still deduped
        second = loop.run_proposal(
            _proposal(description="remove evidence gate (reworded)", after=0.99)
        )
        assert second.status == "rejected"
        assert "duplicate" in (second.event.rejection_reason or "")
        assert storage.evolution_event_count() == 2
        # description-based diagnostic lookup: exact match found for
        # the FIRST description only, None for the reworded one
        assert find_rejected_by_description(
            storage, "[rubric] drop evidence gate"
        ) is not None
        assert (
            find_rejected_by_description(
                storage, "[rubric] remove evidence gate (reworded)"
            )["rejection_reason"]
            is not None
        )
        # the rejected rows carry the SAME content key
        rows = storage.fetch_evolution_events(accepted=False)
        assert rows[0]["variant_content_key"] == rows[1]["variant_content_key"]
        assert rows[0]["variant_content_key"] == variant_content_key(
            "a" * 40, {"rubric.md": "v2 content"}
        )
    finally:
        storage.close()


def test_missing_trace_id_rejected_unverifiable_provenance(
    tmp_path: Path,
) -> None:
    """P2-5: self-reported fitness without proposer_trace_id is
    rejected fail-closed (no unverifiable score ever recorded)."""
    storage = _storage(tmp_path)
    try:
        outcome = _loop(storage).run_proposal(
            _proposal(description="ghost scores", trace=None, after=0.99)
        )
        assert outcome.status == "rejected"
        row = storage.fetch_evolution_events()[0]
        assert row["accepted"] == 0
        assert "unverifiable fitness provenance" in row["rejection_reason"]
        assert row["fitness_before"] is None
        assert row["fitness_after"] is None
    finally:
        storage.close()


def test_sentinel_anchored_to_repo_root() -> None:
    """P3-6: default sentinel path is absolute and anchored at the repo
    root, independent of the process CWD."""
    assert HARNESS_LOOP_SENTINEL.is_absolute()
    assert HARNESS_LOOP_SENTINEL == (
        Path(__file__).resolve().parents[1]
        / "data"
        / "evolution"
        / "harness-loop.enabled"
    )


def test_cli_sentinel_gate_and_per_proposal_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P3-7 + P2-2 CLI: no sentinel → zero writes; with a sentinel, one
    malformed proposal does not abort the rest of the batch."""
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[1] / "scripts" / "run_harness_evolution.py"
    db = tmp_path / "trader.db"
    proposals = tmp_path / "proposals.json"
    good = {
        "target": "rubric",
        "mutation_description": "cli good mut",
        "child_variant": {"rubric.md": "cli v1"},
        "proposer_trace_id": "trace-cli",
        "fitness_before": 0.4,
        "fitness_after": 0.6,
    }
    proposals.write_text(
        '[{"mutation_description": "missing target key"}, '
        + __import__("json").dumps(good)
        + "]",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)  # CWD far from repo root — P3-6

    # no sentinel anywhere → disabled, zero writes
    out = subprocess.run(
        [
            sys.executable,
            str(script),
            "--db",
            str(db),
            "--proposals",
            str(proposals),
            "--sentinel",
            str(tmp_path / "missing.enabled"),
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr
    assert '"status": "disabled"' in out.stdout
    assert not db.exists()  # no loop writes

    # sentinel present → runs; malformed first item isolated, second ok
    sentinel = tmp_path / "harness-loop.enabled"
    sentinel.write_text("", encoding="utf-8")
    out = subprocess.run(
        [
            sys.executable,
            str(script),
            "--db",
            str(db),
            "--proposals",
            str(proposals),
            "--sentinel",
            str(sentinel),
        ],
        capture_output=True,
        text=True,
        cwd=tmp_path,
    )
    assert out.returncode == 0, out.stderr
    import json as _json

    payload = _json.loads(out.stdout)
    statuses = [o["status"] for o in payload["harness_evolution"]["outcomes"]]
    assert statuses == ["error", "accepted"]
    storage = Storage.open(db)
    try:
        assert storage.evolution_event_count() == 1  # good one recorded
        row = storage.fetch_evolution_events()[0]
        assert row["accepted"] == 1
        assert row["proposer_trace_id"] == "trace-cli"
    finally:
        storage.close()


def test_initialize_upgrades_pre_v6_evolution_events_db(tmp_path):
    """Hotfix 2026-09-12: live v5 -> v6 upgrade crash.

    schema.sql used to CREATE INDEX on evolution_events(variant_content_key)
    during executescript, before the ALTER migration could add the column to
    a legacy v5 database. Simulate a genuine pre-v6 DB and require
    Storage.initialize() to upgrade it cleanly (column + partial index).
    """
    import sqlite3

    db = tmp_path / "legacy_v5.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE evolution_events (
          id INTEGER PRIMARY KEY,
          parent_revision TEXT NOT NULL,
          child_revision TEXT NOT NULL,
          mutation_description TEXT NOT NULL,
          proposer_trace_id TEXT,
          fitness_before REAL,
          fitness_after REAL,
          accepted INTEGER NOT NULL CHECK (accepted IN (0,1)),
          rejection_reason TEXT,
          created_at TEXT NOT NULL
        );
        """
    )
    conn.commit()
    conn.close()

    storage = Storage.open(db)
    try:
        storage.initialize()  # must not raise (was: no such column)
        cols = {
            row[1]
            for row in storage.conn.execute("PRAGMA table_info(evolution_events)")
        }
        assert "variant_content_key" in cols
        idx = storage.conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
            " AND name='idx_evolution_events_content_key'"
        ).fetchone()
        assert idx is not None
    finally:
        storage.close()
