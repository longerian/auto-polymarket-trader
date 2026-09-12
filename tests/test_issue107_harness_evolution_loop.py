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
    HarnessEvolutionLoop,
    HarnessProposal,
    StaticPairedEvaluator,
    find_rejected_by_description,
    lineage_chain,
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
