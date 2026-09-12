"""Issue #104: evolution_events table + negative-result schema contract.

Locks Kimi acceptance 3 (schema_version contract for veto/limitation
fields) and 4 (evolution lineage ledger, including REJECTED proposals).
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.evolution import EvolutionEvent
from trader.migrations import CURRENT_SCHEMA_VERSION, EVOLUTION_EVENTS_MIGRATION
from trader.research_contract import (
    NEGATIVE_RESULT_FIELDS,
    RESEARCH_ASSESSMENT_CONTRACTS,
    RESEARCH_ASSESSMENT_CONTRACT_VERSION,
    contract_for,
    validate_research_assessment_payload,
)
from trader.storage import Storage

_SHA = "1" * 40
_SHA2 = "2" * 40


def _storage(tmp_path: Path) -> Storage:
    storage = Storage.open(tmp_path / "trader.db")
    storage.initialize()
    return storage


def _now() -> datetime:
    return datetime(2026, 8, 27, 10, tzinfo=UTC)


# --- evolution_events persistence -----------------------------------------


def test_evolution_events_table_created_by_migrations(tmp_path: Path) -> None:
    conn = sqlite3.connect(":memory:")
    schema = Path("trader/schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)
    # columns per Kimi acceptance 4
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(evolution_events)")
    }
    assert columns == {
        "id",
        "parent_revision",
        "child_revision",
        "mutation_description",
        "proposer_trace_id",
        "fitness_before",
        "fitness_after",
        "accepted",
        "rejection_reason",
        "created_at",
        "variant_content_key",
    }
    # PR #180 review P2-4: v6 adds the content-level dedup key column
    assert CURRENT_SCHEMA_VERSION == 6
    assert EVOLUTION_EVENTS_MIGRATION == (5, "evolution-events")


def test_record_accepted_evolution_event(tmp_path: Path) -> None:
    storage = _storage(tmp_path)
    storage.record_evolution_event(
        EvolutionEvent(
            parent_revision=_SHA,
            child_revision=_SHA2,
            mutation_description="tighten veto rubric wording",
            proposer_trace_id="trace-1",
            fitness_before=0.41,
            fitness_after=0.53,
            accepted=True,
        ),
        _now(),
    )
    assert storage.evolution_event_count() == 1
    row = storage.conn.execute(
        "SELECT * FROM evolution_events"
    ).fetchone()
    assert row["parent_revision"] == _SHA
    assert row["child_revision"] == _SHA2
    assert row["accepted"] == 1
    assert row["rejection_reason"] is None
    storage.close()


def test_rejected_evolution_events_are_first_class(tmp_path: Path) -> None:
    """Kimi acceptance 4: rejected proposals MUST be persisted."""
    storage = _storage(tmp_path)
    storage.record_evolution_event(
        EvolutionEvent(
            parent_revision=_SHA,
            child_revision=_SHA2,
            mutation_description="drop evidence freshness gate",
            fitness_before=0.5,
            accepted=False,
            rejection_reason="hindsight leak in proposed gate",
        ),
        _now(),
    )
    row = storage.conn.execute(
        "SELECT accepted, rejection_reason FROM evolution_events"
    ).fetchone()
    assert row["accepted"] == 0
    assert row["rejection_reason"] == "hindsight leak in proposed gate"
    storage.close()


def test_rejected_event_without_reason_fails_closed() -> None:
    with pytest.raises(ValueError, match="rejection_reason"):
        EvolutionEvent(
            parent_revision=_SHA,
            child_revision=_SHA2,
            mutation_description="x",
            accepted=False,
        )


def test_event_requires_explicit_revisions() -> None:
    with pytest.raises(ValueError, match="revisions"):
        EvolutionEvent(
            parent_revision="",
            child_revision=_SHA2,
            mutation_description="x",
            accepted=True,
        )


# --- negative-result schema contract (Kimi acceptance 3) ------------------


def _payload() -> dict:
    return {
        "market_id": "m1",
        "researched_at": "2026-08-25T00:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "medium",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "home favored",
                "source_url": "https://example.com/x",
                "source_name": "example",
            }
        ],
        "veto_reasons": ["keeper doubtful"],
        "limitations": ["thin away sample"],
        "contrary_case": "away may steal a point",
        "summary": "home favored overall",
    }


def test_valid_payload_conforms() -> None:
    assert validate_research_assessment_payload(_payload()) == ()


def test_missing_negative_result_field_is_a_violation() -> None:
    for field_name in NEGATIVE_RESULT_FIELDS:
        payload = _payload()
        del payload[field_name]
        errors = validate_research_assessment_payload(payload)
        assert any(field_name in e for e in errors), field_name


def test_malformed_negative_result_field_is_a_violation() -> None:
    payload = _payload()
    payload["veto_reasons"] = "keeper doubtful"  # str, not list
    errors = validate_research_assessment_payload(payload)
    assert any("veto_reasons" in e for e in errors)


def test_empty_contrary_case_is_a_violation() -> None:
    payload = _payload()
    payload["contrary_case"] = "   "
    assert validate_research_assessment_payload(payload)


def test_evidence_item_contract_enforced() -> None:
    payload = _payload()
    payload["evidence"][0].pop("source_url")
    errors = validate_research_assessment_payload(payload)
    assert any("source_url" in e for e in errors)


def test_contract_registry_locked_for_v1() -> None:
    """The exact v1 field set is immutable — edits fail this test."""
    v1 = contract_for(1)
    assert set(v1["top_level"]) == {
        "market_id",
        "researched_at",
        "ranking",
        "confidence",
        "market_consistency",
        "evidence",
        "veto_reasons",
        "limitations",
        "contrary_case",
        "summary",
    }
    assert set(v1["evidence_item"]) == {
        "claim",
        "source_url",
        "source_name",
    }
    assert v1["negative_result_fields"] == NEGATIVE_RESULT_FIELDS
    assert NEGATIVE_RESULT_FIELDS == {
        "veto_reasons",
        "limitations",
        "contrary_case",
    }
    # the current version must stay registered (add-only registry)
    assert RESEARCH_ASSESSMENT_CONTRACT_VERSION in RESEARCH_ASSESSMENT_CONTRACTS


def test_unknown_schema_version_fails_closed() -> None:
    with pytest.raises(ValueError, match="schema_version=999"):
        contract_for(999)


def test_new_versions_may_coexist() -> None:
    """Adding a new version alongside v1 is allowed (add-only registry).

    Issue #110 note: version 2 now REALLY exists (market-blind v2
    contract), so this pattern demonstration uses a scratch version id
    that will never be registered for real.
    """
    scratch = 900
    try:
        RESEARCH_ASSESSMENT_CONTRACTS[scratch] = dict(contract_for(1))
        assert set(contract_for(scratch)["top_level"]) == set(
            contract_for(1)["top_level"]
        )
        assert contract_for(1) is not contract_for(scratch)
        # the real v2 (issue #110) coexists with v1 untouched
        assert 2 in RESEARCH_ASSESSMENT_CONTRACTS
        assert "forecast_probabilities" in contract_for(2)["top_level"]
        assert "market_consistency" in contract_for(1)["top_level"]
    finally:
        del RESEARCH_ASSESSMENT_CONTRACTS[scratch]
    assert scratch not in RESEARCH_ASSESSMENT_CONTRACTS


def test_evolution_events_db_rejects_reasonless_rejection(tmp_path) -> None:
    """R1 (Kimi review): DB-level CHECK — a raw SQL write bypassing the
    EvolutionEvent dataclass cannot persist accepted=0 without a reason."""
    import sqlite3

    from trader.migrations import apply_migrations

    db = tmp_path / "evolution.db"
    conn = sqlite3.connect(db)
    schema = (
        Path(__file__).resolve().parents[1] / "trader" / "schema.sql"
    ).read_text(encoding="utf-8")
    conn.executescript(schema)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """
            INSERT INTO evolution_events(
                parent_revision, child_revision, mutation_description,
                accepted, created_at
            ) VALUES ('rev-a', 'rev-b', 'mutation', 0, '2026-08-27T00:00:00Z')
            """
        )
    # accepted=1 without reason is fine; accepted=0 WITH reason is fine
    conn.execute(
        """
        INSERT INTO evolution_events(
            parent_revision, child_revision, mutation_description,
            accepted, created_at
        ) VALUES ('rev-a', 'rev-c', 'mutation', 1, '2026-08-27T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO evolution_events(
            parent_revision, child_revision, mutation_description,
            accepted, rejection_reason, created_at
        ) VALUES (
            'rev-a', 'rev-d', 'mutation', 0, 'low fitness',
            '2026-08-27T00:00:00Z'
        )
        """
    )
    conn.close()
