"""V3-04C: Product Control candidate explanation
(trader/application/product_control_read.py + store timeline
derivation in trader/application/product_control_store.py).

Hermetic fake-port coverage of the facade contract plus tmp_path
real-store coverage of the adapter derivation, for the Codex-approved
V3-04C contract in
``docs/architecture/v3-04c-product-control-candidate-explanation-plan.md``,
following its acceptance matrix:

1. strictness of every new typed model — frozen/slots, exact declared
   types only (bool is never an int, tuples never lists, UTC-only
   datetimes, lowercase hex64 digests, positive originating attempt),
   the exact V1 contract version on every public model including
   every failure response, mutually exclusive response shapes, and
   the next-cursor binding (version, resource, snapshot id, positive
   advancing offset);
2. timeline-internal adjacency from the anchor (no version gap, exact
   prior states, exactly-one-version steps, bound candidate and
   anchor ids) and snapshot-level linkage (no orphan, no duplicate,
   exact full Candidate head agreement) with a backward-compatible
   default-empty tuple;
3. native and imported timelines — the version-0 discovered anchor
   versus a later-starting imported anchor — with zero and nonzero
   event counts, every ``CandidateState`` as a reachable current
   head, and every legal transition family/branch of the domain
   kernel (``ALLOWED_TRANSITIONS``) proven inside at least one
   timeline of a real store;
4. typed event identity and order — the exact
   ``(candidate_id, result_version)`` pair, strictly ascending, with
   the SQLite row id provably absent;
5. exact current-candidate binding and action parity through the
   authoritative projector, equal to the candidate detail read over
   the same snapshot;
6. deterministic response equality, exact pinned replay across
   pages, and current-truth advancement never changing a pinned
   timeline; bounded 1..200 page sizes, boundaries, the final page,
   and the empty page at offset == total count;
7. pin and cursor discipline — ``snapshot_id`` plus ``cursor``
   together, wrong resource/version/fingerprint, and lost snapshots
   fail closed before or at exactly one port call, never rebinding;
8. corruption fails closed before any slicing — forged semantic
   fingerprints, event gaps, malformed evidence payloads, orphan
   events, and projection/head drift over a real store;
9. deterministic concurrency — with the store in WAL mode and the
   capture's identity proof as the only timing hook, a writer commit
   of one transition for the explained candidate between
   read-transaction pinning and the authoritative reads never mixes
   projection and timeline truth: the pinned explanation stays
   old-and-consistent, the fresh current explanation is
   new-and-consistent under a different snapshot id, and the pinned
   snapshot replays unmutated;
10. the fixed failure precedence — ``TypeError`` before port use,
   unsupported version before request/binding invalidity, load
   failures over entity absence, ``NOT_FOUND`` only after one valid
   snapshot, and a present candidate without exactly one complete
   matching timeline (including legacy default-empty snapshots) as
   ``SOURCE_CORRUPT``;
11. safe exposure and omission — the command idempotency key, actor,
    raw evidence refs, and row id absent from fields, ``repr``, and
    ``asdict``, with planted secret sentinels never reaching any
    rendering;
12. snapshot identity and cache semantics unchanged by timelines —
    the raw-row digest and ``pcv1-`` envelope reproduce exactly,
    unchanged truth returns the exact object with the clock uncalled,
    and retention eviction/restart answers snapshot-unavailable
    through the facade;
13. every store is a temporary isolated V3 store through public APIs;
    the live V2 ``data/trader.db`` is never opened, moved, or
    written.
"""

import dataclasses
import json
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from trader.application import (
    PRODUCT_CONTROL_READ_CONTRACT_VERSION,
    PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA,
    CandidateExplanationRead,
    CandidateOrigin,
    CandidateRead,
    CandidateTimeline,
    CandidateTimelineEventRead,
    ExplainCandidateRequest,
    ExplainCandidateResponse,
    GetCandidateRequest,
    ProductControlCursor,
    ProductControlFailure,
    ProductControlFailureCode,
    ProductControlReadFacade,
    ProductControlResource,
    ProductControlSnapshot,
    ProductControlSourceCorrupt,
    ProductControlSourceUnavailable,
    ProductControlStoreSnapshotAdapter,
)
from trader.application import product_control_store as store_module
from trader.domain import CandidateTransition, EvidenceRef, TerminalReason
from trader.domain.candidate import (
    CAPITAL_TERMINAL_STATES,
    Candidate,
    CandidateIdentity,
    CandidateState,
)
from trader.domain.candidate_actions import project_candidate_required_action
from trader.domain.transitions import ALLOWED_TRANSITIONS
from trader.persistence import (
    CandidateStore,
    LegacyCandidateExport,
    derive_candidate_id,
    legacy_semantic_fingerprint,
)

NOW = datetime(2026, 9, 18, 12, 0, tzinfo=UTC)
CREATED = NOW - timedelta(hours=2)
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
WRONG_HEX = "9" * 64
SECRET = "s3cr3t-SENTINEL-zzz"

#: Bounded wait of every concurrency barrier so the suite cannot hang.
_BARRIER_TIMEOUT = 30.0

UNAVAILABLE_TEXT = "the product control source is unavailable"
CORRUPT_TEXT = "the product control source is corrupt"

#: The main happy-path state chain (mirrors the kernel's table).
_MAIN_CHAIN = (
    CandidateState.T24_RESEARCH_PENDING,
    CandidateState.T24_RESEARCH_VALID,
    CandidateState.T24_FINALIZED,
    CandidateState.T2_SCHEDULED,
    CandidateState.T2_RESEARCH_PENDING,
    CandidateState.T2_FINALIZED,
    CandidateState.TRADE_ELIGIBLE,
    CandidateState.EXECUTION_PENDING,
    CandidateState.EXECUTED,
    CandidateState.SETTLED,
    CandidateState.REVIEWED,
)


# -- hermetic fixture builders ---------------------------------------------------


def _identity(candidate_id: str, *, workflow_id: str = "workflow-1"):
    return CandidateIdentity(
        candidate_id=candidate_id,
        workflow_id=workflow_id,
        candidate_key=f"key-{candidate_id}",
        market_id=f"market-{candidate_id}",
        event_id="event-1",
    )


def _attachments(state: CandidateState):
    """The hermetic per-state snapshot/event field spelling."""

    terminal = (
        TerminalReason("representative_terminal")
        if state in CAPITAL_TERMINAL_STATES
        else None
    )
    strategy = (
        "strategy-1"
        if state
        in {
            CandidateState.TRADE_ELIGIBLE,
            CandidateState.EXECUTION_PENDING,
            CandidateState.EXECUTED,
            CandidateState.REJECTED,
            CandidateState.REMOTE_UNKNOWN,
            CandidateState.SETTLED,
        }
        else None
    )
    approval = (
        SHA_A
        if state
        in {
            CandidateState.EXECUTION_PENDING,
            CandidateState.EXECUTED,
            CandidateState.REJECTED,
            CandidateState.REMOTE_UNKNOWN,
            CandidateState.SETTLED,
        }
        else None
    )
    return terminal, strategy, approval


def _event_read(
    candidate_id: str,
    result_version: int,
    prior_state: CandidateState,
    result_state: CandidateState,
    *,
    terminal_reason=None,
    strategy_id=None,
    approval_fingerprint=None,
    input_fingerprint: str = SHA_A,
    semantic_fingerprint: str = SHA_B,
    evidence=(SHA_C,),
    occurred_at=None,
    recorded_at=None,
) -> CandidateTimelineEventRead:
    return CandidateTimelineEventRead(
        contract_version=1,
        candidate_id=candidate_id,
        result_version=result_version,
        prior_version=result_version - 1,
        schema_version=1,
        prior_state=prior_state,
        result_state=result_state,
        occurred_at=occurred_at or CREATED + timedelta(minutes=result_version),
        recorded_at=recorded_at
        or CREATED + timedelta(minutes=result_version, seconds=30),
        input_fingerprint=input_fingerprint,
        evidence_sha256=tuple(evidence),
        semantic_fingerprint=semantic_fingerprint,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        originating_job_id="job-1",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )


def _pair(
    candidate_id: str,
    steps,
    *,
    origin: CandidateOrigin = CandidateOrigin.NATIVE,
    anchor: Candidate | None = None,
    workflow_id: str = "workflow-1",
):
    """One mechanically consistent (candidate, timeline) pair.

    The candidate is the exact head the timeline projects — the anchor
    for zero events, else the anchor's identity/created_at with the
    final event's state, version, attachments, and occurred_at — so
    every pair satisfies the snapshot's exact head agreement.
    """

    identity = _identity(candidate_id, workflow_id=workflow_id)
    if anchor is None:
        anchor = Candidate.discovered(identity, occurred_at=CREATED)
    events = []
    version = anchor.version
    state = anchor.state
    for target in steps:
        terminal, strategy, approval = _attachments(target)
        events.append(
            _event_read(
                candidate_id,
                version + 1,
                state,
                target,
                terminal_reason=terminal,
                strategy_id=strategy,
                approval_fingerprint=approval,
            )
        )
        version += 1
        state = target
    if events:
        final = events[-1]
        candidate = Candidate(
            identity=anchor.identity,
            state=final.result_state,
            version=final.result_version,
            created_at=anchor.created_at,
            updated_at=final.occurred_at,
            terminal_reason=final.terminal_reason,
            strategy_id=final.strategy_id,
            approval_fingerprint=final.approval_fingerprint,
        )
    else:
        candidate = anchor
    timeline = CandidateTimeline(
        contract_version=1,
        candidate_id=candidate_id,
        origin=origin,
        anchor=anchor,
        events=tuple(events),
    )
    return candidate, timeline


def _imported_anchor(candidate_id: str, *, workflow_id: str) -> Candidate:
    """The exact proven imported snapshot: NO_TRADE at version 7."""

    return Candidate(
        identity=_identity(candidate_id, workflow_id=workflow_id),
        state=CandidateState.NO_TRADE,
        version=7,
        created_at=CREATED,
        updated_at=CREATED + timedelta(minutes=10),
        terminal_reason=TerminalReason("legacy_no_trade"),
    )


def _snapshot(
    *,
    snapshot_id: str = "snap-1",
    captured_at: datetime = NOW,
    candidates=(),
    timelines=(),
    jobs=(),
    receipts=(),
    publications=(),
) -> ProductControlSnapshot:
    return ProductControlSnapshot(
        snapshot_id=snapshot_id,
        captured_at=captured_at,
        candidates=candidates,
        jobs=jobs,
        receipts=receipts,
        publications=publications,
        candidate_timelines=timelines,
    )


class FakePort:
    """In-memory port double recording every requested snapshot id."""

    def __init__(self, *snapshots: ProductControlSnapshot):
        self._snapshots = {
            snapshot.snapshot_id: snapshot for snapshot in snapshots
        }
        self._current = snapshots[0].snapshot_id if snapshots else None
        self.calls: list[str | None] = []

    def add(self, snapshot: ProductControlSnapshot) -> None:
        self._snapshots[snapshot.snapshot_id] = snapshot

    def set_current(self, snapshot_id: str) -> None:
        self._current = snapshot_id

    def load(self, snapshot_id: str | None) -> ProductControlSnapshot | None:
        self.calls.append(snapshot_id)
        if snapshot_id is None:
            if self._current is None:
                raise ProductControlSourceUnavailable()
            return self._snapshots[self._current]
        return self._snapshots.get(snapshot_id)


class NoneCurrentPort:
    """Broken port double returning None for every current load."""

    def __init__(self) -> None:
        self.calls: list[str | None] = []

    def load(self, snapshot_id: str | None):
        self.calls.append(snapshot_id)
        return None


class RaisingPort:
    """Port double raising one fixed error on every load."""

    def __init__(self, error: BaseException):
        self._error = error
        self.calls: list[str | None] = []

    def load(self, snapshot_id: str | None):
        self.calls.append(snapshot_id)
        raise self._error


def _request(candidate_id: str = "cand-a", **overrides):
    defaults = dict(contract_version=1, candidate_id=candidate_id)
    defaults.update(overrides)
    return ExplainCandidateRequest(**defaults)


def _explain(port, request) -> ExplainCandidateResponse:
    return ProductControlReadFacade(port).explain_candidate(request)


# -- 1. strict typed models ------------------------------------------------------


def test_event_read_is_strict_about_every_field():
    good = _event_read(
        "cand-a", 1, CandidateState.DISCOVERED,
        CandidateState.T24_RESEARCH_PENDING,
    )
    assert good.contract_version == PRODUCT_CONTROL_READ_CONTRACT_VERSION
    for field, bad in (
        ("contract_version", 2),
        ("contract_version", True),
        ("candidate_id", ""),
        ("candidate_id", " "),
        ("candidate_id", 5),
        ("result_version", -1),
        ("result_version", True),
        ("schema_version", "1"),
        ("schema_version", True),
        ("prior_state", "discovered"),
        ("result_state", 7),
        ("prior_version", -1),
        ("prior_version", 1.0),
        ("occurred_at", datetime(2026, 9, 18, 12, 0)),
        ("recorded_at", "2026-09-18T12:00:00Z"),
        ("input_fingerprint", "g" * 64),
        ("input_fingerprint", "a" * 63),
        ("semantic_fingerprint", "B" * 64),
        ("terminal_reason", "reason"),
        ("strategy_id", ""),
        ("approval_fingerprint", "z" * 64),
        ("originating_job_id", " "),
        ("originating_attempt", 0),
        ("originating_attempt", True),
        ("occurrence_id", ""),
    ):
        with pytest.raises(ValueError, match=field):
            dataclasses.replace(good, **{field: bad})
    for bad_evidence in ([SHA_C], (), ("x" * 64,), (SHA_C, 5)):
        with pytest.raises(ValueError, match="evidence_sha256"):
            dataclasses.replace(good, evidence_sha256=bad_evidence)
    frozen = _event_read("cand-a", 1, CandidateState.DISCOVERED,
                         CandidateState.T24_RESEARCH_PENDING)
    with pytest.raises(dataclasses.FrozenInstanceError):
        frozen.result_version = 2
    with pytest.raises((AttributeError, TypeError)):
        frozen.extra = "forbidden"


def test_event_read_exposes_only_the_safe_fields():
    event = _event_read(
        "cand-a",
        2,
        CandidateState.T24_RESEARCH_PENDING,
        CandidateState.T24_RESEARCH_VALID,
        strategy_id="strategy-1",
        approval_fingerprint=SHA_A,
    )
    names = {field.name for field in dataclasses.fields(event)}
    assert names == {
        "contract_version",
        "candidate_id",
        "result_version",
        "schema_version",
        "prior_state",
        "result_state",
        "prior_version",
        "occurred_at",
        "recorded_at",
        "input_fingerprint",
        "evidence_sha256",
        "semantic_fingerprint",
        "terminal_reason",
        "strategy_id",
        "approval_fingerprint",
        "originating_job_id",
        "originating_attempt",
        "occurrence_id",
    }
    for banned in ("idempotency", "actor", "ref", "row"):
        assert banned not in names
    rendered = repr(event) + repr(dataclasses.asdict(event))
    for banned in ("idempotency", "actor", "row_id", "ref"):
        assert banned not in rendered


def test_timeline_proves_internal_adjacency_from_the_anchor():
    candidate, timeline = _pair("cand-a", _MAIN_CHAIN[:3])
    assert timeline.events[0].prior_state is CandidateState.DISCOVERED
    assert timeline.events[0].prior_version == 0
    assert [event.result_version for event in timeline.events] == [1, 2, 3]

    zero_candidate, zero_timeline = _pair("cand-zero", ())
    assert zero_timeline.events == ()
    assert zero_candidate.version == 0

    imported = _imported_anchor("cand-imp", workflow_id="workflow-legacy")
    imp_candidate, imp_timeline = _pair(
        "cand-imp",
        (CandidateState.REVIEWED,),
        origin=CandidateOrigin.LEGACY_IMPORT,
        anchor=imported,
    )
    assert imp_timeline.anchor.version == 7
    assert imp_timeline.events[0].prior_version == 7
    assert imp_candidate.version == 8

    first, second, third = timeline.events
    for field, bad in (
        ("candidate_id", "cand-other"),
        ("prior_version", 99),
        ("prior_state", CandidateState.REVIEWED),
        ("result_version", first.prior_version + 2),
    ):
        with pytest.raises(ValueError):
            dataclasses.replace(
                timeline, events=(dataclasses.replace(first, **{field: bad}),)
            )
    with pytest.raises(ValueError, match="anchor must bind"):
        dataclasses.replace(timeline, candidate_id="cand-other")
    with pytest.raises(ValueError, match="origin must be"):
        dataclasses.replace(timeline, origin="native")
    with pytest.raises(ValueError, match="anchor must be"):
        dataclasses.replace(timeline, anchor="discovered")
    with pytest.raises(ValueError, match="events must be a tuple"):
        dataclasses.replace(timeline, events=[first])
    with pytest.raises(ValueError, match="events items must be"):
        dataclasses.replace(timeline, events=(first, "event"))
    # Out-of-order events break adjacency even with the same members.
    with pytest.raises(ValueError):
        dataclasses.replace(timeline, events=(second, first, third))
    assert second.prior_version == first.result_version


def test_native_anchor_must_be_the_exact_discovered_snapshot():
    candidate, timeline = _pair("cand-native-anchor", ())
    assert candidate is timeline.anchor
    assert timeline.anchor.state is CandidateState.DISCOVERED
    assert timeline.anchor.version == 0
    assert timeline.anchor.created_at == timeline.anchor.updated_at

    later_version = dataclasses.replace(timeline.anchor, version=1)
    terminal_state_anchor = dataclasses.replace(
        timeline.anchor,
        state=CandidateState.NO_TRADE,
        terminal_reason=TerminalReason("anchor_no_trade"),
    )
    drifted_time = dataclasses.replace(
        timeline.anchor, updated_at=CREATED + timedelta(seconds=1)
    )
    attached_anchor = dataclasses.replace(
        timeline.anchor,
        state=CandidateState.TRADE_ELIGIBLE,
        version=1,
        strategy_id="strategy-1",
    )
    for forged in (
        later_version,
        terminal_state_anchor,
        drifted_time,
        attached_anchor,
    ):
        assert type(forged) is Candidate
        with pytest.raises(ValueError, match="exact discovered"):
            dataclasses.replace(timeline, anchor=forged)

    # The imported origin keeps its later-starting anchor: only the
    # store capture's linked-export proof governs it, never this rule.
    imported = _imported_anchor(
        "cand-imp-anchor", workflow_id="workflow-legacy"
    )
    imported_timeline = CandidateTimeline(
        contract_version=1,
        candidate_id="cand-imp-anchor",
        origin=CandidateOrigin.LEGACY_IMPORT,
        anchor=imported,
        events=(),
    )
    assert imported_timeline.anchor.version == 7
    assert imported_timeline.anchor.state is CandidateState.NO_TRADE


def test_snapshot_timeline_linkage_and_default_empty():
    candidate, timeline = _pair("cand-a", _MAIN_CHAIN[:2])
    other, other_timeline = _pair("cand-b", ())
    joined = _snapshot(
        candidates=(candidate, other), timelines=(timeline, other_timeline)
    )
    assert joined.candidate_timelines == (timeline, other_timeline)
    legacy = _snapshot(candidates=(candidate,))
    assert legacy.candidate_timelines == ()
    assert legacy.candidates == (candidate,)

    with pytest.raises(ValueError, match="candidate_timelines must bind"):
        _snapshot(candidates=(candidate,), timelines=(other_timeline,))
    with pytest.raises(ValueError, match="candidate_timelines must not repeat"):
        _snapshot(
            candidates=(candidate, other),
            timelines=(timeline, dataclasses.replace(timeline, events=())),
        )
    with pytest.raises(ValueError, match="candidate_timelines must be a tuple"):
        _snapshot(candidates=(candidate,), timelines=[timeline])
    drifted_head, short_timeline = (
        _pair("cand-drift", _MAIN_CHAIN[:3])[0],
        _pair("cand-drift", _MAIN_CHAIN[:2])[1],
    )
    assert drifted_head.version == 3
    assert short_timeline.anchor.version + len(short_timeline.events) == 2
    with pytest.raises(ValueError, match="candidate_timelines must agree"):
        _snapshot(candidates=(drifted_head,), timelines=(short_timeline,))
    state_drift = dataclasses.replace(
        candidate, state=CandidateState.T24_FINALIZED
    )
    with pytest.raises(ValueError, match="candidate_timelines must agree"):
        _snapshot(candidates=(state_drift,), timelines=(timeline,))


def test_snapshot_head_agreement_is_exact():
    attached_candidate, attached_timeline = _pair(
        "cand-exact", _MAIN_CHAIN[:8]
    )
    assert attached_candidate.state is CandidateState.EXECUTION_PENDING
    assert attached_candidate.strategy_id is not None
    assert attached_candidate.approval_fingerprint is not None
    exact = _snapshot(
        candidates=(attached_candidate,), timelines=(attached_timeline,)
    )
    assert exact.candidate_timelines == (attached_timeline,)

    identity_drift = dataclasses.replace(
        attached_candidate,
        identity=_identity("cand-exact", workflow_id="workflow-other"),
    )
    created_drift = dataclasses.replace(
        attached_candidate,
        created_at=CREATED + timedelta(minutes=1),
    )
    updated_drift = dataclasses.replace(
        attached_candidate,
        updated_at=attached_candidate.updated_at + timedelta(minutes=1),
    )
    strategy_drift = dataclasses.replace(
        attached_candidate, strategy_id="strategy-other"
    )
    approval_drift = dataclasses.replace(
        attached_candidate, approval_fingerprint=SHA_B
    )
    for drifted in (
        identity_drift,
        created_drift,
        updated_drift,
        strategy_drift,
        approval_drift,
    ):
        assert drifted.identity.candidate_id == (
            attached_candidate.identity.candidate_id
        )
        with pytest.raises(
            ValueError, match="candidate_timelines must agree"
        ):
            _snapshot(candidates=(drifted,), timelines=(attached_timeline,))

    terminal_candidate, terminal_timeline = _pair(
        "cand-term", (CandidateState.NO_TRADE,)
    )
    assert terminal_candidate.terminal_reason is not None
    terminal_drift = dataclasses.replace(
        terminal_candidate, terminal_reason=TerminalReason("other_reason")
    )
    with pytest.raises(ValueError, match="candidate_timelines must agree"):
        _snapshot(candidates=(terminal_drift,), timelines=(terminal_timeline,))

    # The zero-event head is the exact anchor itself.
    zero_candidate, zero_timeline = _pair("cand-zero-exact", ())
    zero_ok = _snapshot(
        candidates=(zero_candidate,), timelines=(zero_timeline,)
    )
    assert zero_ok.candidate_timelines == (zero_timeline,)
    zero_drift = dataclasses.replace(
        zero_candidate, updated_at=CREATED + timedelta(seconds=1)
    )
    with pytest.raises(ValueError, match="candidate_timelines must agree"):
        _snapshot(candidates=(zero_drift,), timelines=(zero_timeline,))


def test_explain_request_and_response_contracts():
    assert _request().page_size == 50
    for bad in (0, -1, 201, True, 1.5, "50", None):
        with pytest.raises(ValueError, match="page_size"):
            _request(page_size=bad)
    assert _request(page_size=1).page_size == 1
    assert _request(page_size=200).page_size == 200
    for bad in ("", "   ", 9, "z" * 257):
        with pytest.raises(ValueError, match="candidate_id"):
            _request(candidate_id=bad)
    for bad_pin in ("", "snap 1", "w" * 129):
        with pytest.raises(ValueError, match="snapshot_id"):
            _request(snapshot_id=bad_pin)
    with pytest.raises(ValueError, match="cursor"):
        _request(cursor="opaque")
    for bad_version in (True, "1", 1.0, None):
        with pytest.raises(ValueError, match="contract_version"):
            _request(contract_version=bad_version)
    # Both pins together stay constructible: the facade owns the
    # exclusion so the version precedence stays observable.
    both = ExplainCandidateRequest(
        contract_version=1,
        candidate_id="cand-a",
        snapshot_id="snap-1",
        cursor=ProductControlCursor(
            contract_version=1,
            resource=ProductControlResource.CANDIDATE_EXPLANATION,
            snapshot_id="snap-1",
            next_offset=1,
            query_fingerprint="0" * 64,
        ),
    )
    assert both.snapshot_id == "snap-1" and both.cursor is not None

    candidate, timeline = _pair("cand-shape", (_MAIN_CHAIN[0],))
    read = CandidateRead(
        contract_version=1,
        candidate=candidate,
        required_action=project_candidate_required_action(candidate),
    )
    explanation = CandidateExplanationRead(
        contract_version=1,
        candidate=read,
        origin=timeline.origin,
        anchor=timeline.anchor,
        total_event_count=len(timeline.events),
        events=timeline.events,
    )
    ok = dict(
        contract_version=1,
        snapshot_id="snap-1",
        captured_at=NOW,
        explanation=explanation,
    )
    assert ExplainCandidateResponse(**ok).explanation is explanation
    assert ExplainCandidateResponse(
        contract_version=1,
        failure=ProductControlFailure(ProductControlFailureCode.NOT_FOUND),
    ).failure.code is ProductControlFailureCode.NOT_FOUND
    failure = ProductControlFailure(ProductControlFailureCode.NOT_FOUND)
    with pytest.raises(ValueError, match="no success fields"):
        ExplainCandidateResponse(**ok, failure=failure)
    with pytest.raises(ValueError, match="snapshot_id"):
        ExplainCandidateResponse(
            contract_version=1, captured_at=NOW, explanation=explanation
        )
    with pytest.raises(ValueError, match="items must be"):
        ExplainCandidateResponse(
            contract_version=1,
            snapshot_id="snap-1",
            captured_at=NOW,
            explanation="not-a-read",
        )
    bad_cursors = (
        ProductControlCursor(
            contract_version=1,
            resource=ProductControlResource.CANDIDATES,
            snapshot_id="snap-1",
            next_offset=1,
            query_fingerprint="0" * 64,
        ),
        ProductControlCursor(
            contract_version=2,
            resource=ProductControlResource.CANDIDATE_EXPLANATION,
            snapshot_id="snap-1",
            next_offset=1,
            query_fingerprint="0" * 64,
        ),
        ProductControlCursor(
            contract_version=1,
            resource=ProductControlResource.CANDIDATE_EXPLANATION,
            snapshot_id="snap-other",
            next_offset=1,
            query_fingerprint="0" * 64,
        ),
        ProductControlCursor(
            contract_version=1,
            resource=ProductControlResource.CANDIDATE_EXPLANATION,
            snapshot_id="snap-1",
            next_offset=0,
            query_fingerprint="0" * 64,
        ),
    )
    for cursor in bad_cursors:
        with pytest.raises(ValueError, match="next_cursor must bind"):
            ExplainCandidateResponse(**ok, next_cursor=cursor)
    with pytest.raises(ValueError, match="events must be one page"):
        CandidateExplanationRead(
            contract_version=1,
            candidate=read,
            origin=timeline.origin,
            anchor=timeline.anchor,
            total_event_count=0,
            events=timeline.events,
        )
    with pytest.raises(ValueError, match="anchor must bind"):
        CandidateExplanationRead(
            contract_version=1,
            candidate=read,
            origin=timeline.origin,
            anchor=_imported_anchor("cand-x", workflow_id="w"),
            total_event_count=1,
            events=timeline.events,
        )


def test_explain_response_success_requires_exactly_one_explanation():
    with pytest.raises(ValueError, match="exactly one"):
        ExplainCandidateResponse(
            contract_version=1, snapshot_id="snap-1", captured_at=NOW
        )
    with pytest.raises(ValueError, match="exactly one"):
        ExplainCandidateResponse(contract_version=1)
    failure = ProductControlFailure(ProductControlFailureCode.NOT_FOUND)
    rejected = ExplainCandidateResponse(contract_version=1, failure=failure)
    assert rejected.failure is failure
    assert rejected.explanation is None
    assert rejected.snapshot_id is None


def test_explain_response_cursor_binds_the_exact_next_page():
    candidate, timeline = _pair("cand-cursor", _MAIN_CHAIN[:5])
    port = FakePort(_snapshot(candidates=(candidate,), timelines=(timeline,)))
    good = _explain(
        port, _request(candidate_id="cand-cursor", page_size=2)
    )
    assert good.next_cursor is not None
    rebuilt = ExplainCandidateResponse(
        contract_version=1,
        snapshot_id=good.snapshot_id,
        captured_at=good.captured_at,
        explanation=good.explanation,
        next_cursor=good.next_cursor,
    )
    assert rebuilt.next_cursor is good.next_cursor

    later = _explain(
        port,
        _request(
            candidate_id="cand-cursor", page_size=2, cursor=good.next_cursor
        ),
    )
    assert later.next_cursor is not None
    assert later.explanation.total_event_count == 5
    for mutate in (
        lambda cursor: dataclasses.replace(
            cursor, query_fingerprint="0" * 64
        ),
        lambda cursor: dataclasses.replace(cursor, next_offset=5),
        lambda cursor: dataclasses.replace(cursor, next_offset=6),
    ):
        with pytest.raises(ValueError, match="next_cursor must bind"):
            ExplainCandidateResponse(
                contract_version=1,
                snapshot_id=later.snapshot_id,
                captured_at=later.captured_at,
                explanation=later.explanation,
                next_cursor=mutate(later.next_cursor),
            )
    empty_page = dataclasses.replace(later.explanation, events=())
    with pytest.raises(ValueError, match="next_cursor must bind"):
        ExplainCandidateResponse(
            contract_version=1,
            snapshot_id=later.snapshot_id,
            captured_at=later.captured_at,
            explanation=empty_page,
            next_cursor=later.next_cursor,
        )


# -- 2. facade success, ordering, pagination -------------------------------------


def test_explain_success_current_snapshot():
    candidate, timeline = _pair("cand-a", _MAIN_CHAIN[:5])
    port = FakePort(_snapshot(candidates=(candidate,), timelines=(timeline,)))
    response = _explain(port, _request())
    assert response.failure is None
    assert response.contract_version == 1
    assert response.snapshot_id == "snap-1"
    assert response.captured_at == NOW
    assert port.calls == [None]
    explanation = response.explanation
    assert explanation.contract_version == 1
    assert explanation.origin is CandidateOrigin.NATIVE
    assert explanation.anchor == timeline.anchor
    assert explanation.total_event_count == 5
    assert explanation.events == timeline.events[:50]
    assert response.next_cursor is None
    detail = ProductControlReadFacade(port).get_candidate(
        GetCandidateRequest(contract_version=1, candidate_id="cand-a")
    )
    assert detail.candidate == explanation.candidate
    assert explanation.candidate.required_action == (
        project_candidate_required_action(candidate)
    )


def test_explain_pages_boundaries_final_and_empty():
    candidate, timeline = _pair("cand-a", _MAIN_CHAIN[:5])
    port = FakePort(_snapshot(candidates=(candidate,), timelines=(timeline,)))
    pages = []
    cursor = None
    for _ in range(10):
        request = (
            _request(page_size=2)
            if cursor is None
            else _request(page_size=2, cursor=cursor)
        )
        response = _explain(port, request)
        assert response.failure is None
        pages.append(response)
        cursor = response.next_cursor
        if cursor is None:
            break
    assert len(pages) == 3
    versions = [
        [event.result_version for event in page.explanation.events]
        for page in pages
    ]
    assert versions == [[1, 2], [3, 4], [5]]
    assert all(
        page.explanation.total_event_count == 5 for page in pages
    )
    assert pages[0].next_cursor is not None
    assert pages[1].next_cursor is not None
    assert pages[2].next_cursor is None
    first_cursor = pages[0].next_cursor
    assert isinstance(first_cursor, ProductControlCursor)
    assert first_cursor.resource is ProductControlResource.CANDIDATE_EXPLANATION
    assert first_cursor.snapshot_id == "snap-1"
    assert first_cursor.next_offset == 2
    # The offset-equals-total page is empty and terminal: reach it by
    # continuing one past the final cursor's offset, which served event 5.
    end_cursor = dataclasses.replace(
        pages[1].next_cursor, next_offset=5
    )
    empty = _explain(port, _request(cursor=end_cursor))
    assert empty.explanation.events == ()
    assert empty.explanation.total_event_count == 5
    assert empty.next_cursor is None

    whole = _explain(port, _request(page_size=200))
    assert len(whole.explanation.events) == 5
    single = _explain(port, _request(page_size=1))
    assert [event.result_version for event in single.explanation.events] == [1]


def test_explain_query_identity_is_the_candidate_only():
    candidate, timeline = _pair("cand-a", _MAIN_CHAIN[:4])
    port = FakePort(_snapshot(candidates=(candidate,), timelines=(timeline,)))
    first = _explain(port, _request(page_size=1))
    assert first.next_cursor is not None
    continued = _explain(
        port, _request(page_size=200, cursor=first.next_cursor)
    )
    assert continued.failure is None
    assert [event.result_version for event in continued.explanation.events] == [
        2,
        3,
        4,
    ]
    other = _explain(
        port, _request(candidate_id="cand-b", cursor=first.next_cursor)
    )
    assert other.failure.code is ProductControlFailureCode.INVALID_CURSOR


def test_explain_pin_semantics_and_deterministic_replay():
    candidate, timeline = _pair("cand-a", _MAIN_CHAIN[:3])
    snap_one = _snapshot(candidates=(candidate,), timelines=(timeline,))
    advanced_candidate, advanced_timeline = _pair(
        "cand-a",
        _MAIN_CHAIN[:6],
    )
    snap_two = _snapshot(
        snapshot_id="snap-2",
        captured_at=NOW + timedelta(minutes=5),
        candidates=(advanced_candidate,),
        timelines=(advanced_timeline,),
    )
    port = FakePort(snap_two, snap_one)
    port.set_current("snap-2")

    pinned = _explain(port, _request(snapshot_id="snap-1"))
    assert pinned.snapshot_id == "snap-1"
    assert pinned.explanation.total_event_count == 3
    assert port.calls == ["snap-1"]

    again = _explain(port, _request(snapshot_id="snap-1"))
    assert again == pinned
    current = _explain(port, _request())
    assert current.snapshot_id == "snap-2"
    assert current.explanation.total_event_count == 6

    first_page = _explain(port, _request(page_size=2))
    second_page = _explain(port, _request(cursor=first_page.next_cursor))
    assert second_page.snapshot_id == "snap-2"
    repeat_second = _explain(port, _request(cursor=first_page.next_cursor))
    assert repeat_second == second_page


def test_explain_action_parity_for_every_state():
    for state in CandidateState:
        steps = () if state is CandidateState.DISCOVERED else (state,)
        candidate, timeline = _pair(f"cand-{state.value}", steps)
        port = FakePort(
            _snapshot(candidates=(candidate,), timelines=(timeline,))
        )
        candidate_id = candidate.identity.candidate_id
        response = _explain(port, _request(candidate_id=candidate_id))
        assert response.failure is None, state
        explanation = response.explanation
        assert explanation.candidate.candidate is candidate
        assert explanation.total_event_count == len(steps)
        assert explanation.candidate.required_action == (
            project_candidate_required_action(candidate)
        )
        if state is CandidateState.TRADE_ELIGIBLE:
            assert (
                explanation.candidate.required_action.value
                == "approve_trade"
            )


def test_imported_and_zero_event_timelines_explain():
    imported = _imported_anchor("cand-imp", workflow_id="workflow-legacy")
    zero_candidate, zero_timeline = _pair(
        "cand-imp",
        (),
        origin=CandidateOrigin.LEGACY_IMPORT,
        anchor=imported,
    )
    advanced, advanced_timeline = _pair(
        "cand-adv",
        (CandidateState.REVIEWED,),
        origin=CandidateOrigin.LEGACY_IMPORT,
        anchor=_imported_anchor("cand-adv", workflow_id="workflow-legacy"),
    )
    port = FakePort(
        _snapshot(
            candidates=(zero_candidate, advanced),
            timelines=(zero_timeline, advanced_timeline),
        )
    )
    zero = _explain(port, _request(candidate_id="cand-imp"))
    assert zero.failure is None
    assert zero.explanation.origin is CandidateOrigin.LEGACY_IMPORT
    assert zero.explanation.anchor.version == 7
    assert zero.explanation.total_event_count == 0
    assert zero.explanation.events == ()
    assert zero.next_cursor is None
    moved = _explain(port, _request(candidate_id="cand-adv"))
    assert moved.explanation.total_event_count == 1
    assert moved.explanation.events[0].prior_state is CandidateState.NO_TRADE
    assert moved.explanation.events[0].result_state is CandidateState.REVIEWED
    assert moved.explanation.events[0].prior_version == 7
    assert moved.explanation.events[0].result_version == 8


# -- 3. failure precedence and cursor binding ------------------------------------


def test_explain_type_error_precedes_everything():
    port = FakePort()
    with pytest.raises(
        TypeError, match="explain_candidate requires an exact"
    ):
        ProductControlReadFacade(port).explain_candidate("request")
    assert port.calls == []


def test_explain_version_then_pin_invalidity_before_port_use():
    port = FakePort()
    cursor = ProductControlCursor(
        contract_version=1,
        resource=ProductControlResource.CANDIDATE_EXPLANATION,
        snapshot_id="snap-1",
        next_offset=1,
        query_fingerprint="0" * 64,
    )
    unsupported = _explain(
        port, _request(contract_version=2, snapshot_id="snap-1", cursor=cursor)
    )
    assert (
        unsupported.failure.code
        is ProductControlFailureCode.UNSUPPORTED_CONTRACT_VERSION
    )
    both = _explain(port, _request(snapshot_id="snap-1", cursor=cursor))
    assert both.failure.code is ProductControlFailureCode.INVALID_CURSOR
    assert port.calls == []


def test_explain_cursor_binding_failures():
    candidate, timeline = _pair("cand-a", _MAIN_CHAIN[:3])
    port = FakePort(_snapshot(candidates=(candidate,), timelines=(timeline,)))
    good = _explain(port, _request(page_size=1))
    good_cursor = good.next_cursor
    assert good_cursor is not None
    for mutate in (
        lambda cursor: dataclasses.replace(
            cursor, resource=ProductControlResource.CANDIDATES
        ),
        lambda cursor: dataclasses.replace(cursor, contract_version=2),
        lambda cursor: dataclasses.replace(
            cursor, query_fingerprint="0" * 64
        ),
    ):
        response = _explain(port, _request(cursor=mutate(good_cursor)))
        assert (
            response.failure.code is ProductControlFailureCode.INVALID_CURSOR
        )
    lost_cursor = dataclasses.replace(good_cursor, snapshot_id="snap-gone")
    lost = _explain(port, _request(cursor=lost_cursor))
    assert (
        lost.failure.code is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE
    )
    assert port.calls[-1] == "snap-gone"


def test_explain_load_failures_outrank_absence():
    for error, code in (
        (ProductControlSourceUnavailable(),
         ProductControlFailureCode.SOURCE_UNAVAILABLE),
        (ProductControlSourceCorrupt(),
         ProductControlFailureCode.SOURCE_CORRUPT),
        (RuntimeError("boom"),
         ProductControlFailureCode.SOURCE_UNAVAILABLE),
    ):
        port = RaisingPort(error)
        response = _explain(port, _request(candidate_id="cand-missing"))
        assert response.failure.code is code
        assert response.failure.message in (
            UNAVAILABLE_TEXT,
            CORRUPT_TEXT,
        )
        assert port.calls == [None]
    none_port = NoneCurrentPort()
    response = _explain(none_port, _request(candidate_id="cand-missing"))
    assert response.failure.code is ProductControlFailureCode.SOURCE_UNAVAILABLE
    pinned_none = NoneCurrentPort()
    response = _explain(pinned_none, _request(snapshot_id="snap-1"))
    assert response.failure.code is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE


def test_explain_not_found_after_one_valid_snapshot():
    candidate, timeline = _pair("cand-present", ())
    port = FakePort(_snapshot(candidates=(candidate,), timelines=(timeline,)))
    response = _explain(port, _request(candidate_id="cand-missing"))
    assert response.failure.code is ProductControlFailureCode.NOT_FOUND
    assert response.explanation is None
    assert response.snapshot_id is None
    assert port.calls == [None]


def test_explain_present_candidate_without_timeline_is_corrupt():
    candidate, _timeline = _pair("cand-legacy", _MAIN_CHAIN[:2])
    legacy = _snapshot(candidates=(candidate,))
    port = FakePort(legacy)
    response = _explain(port, _request("cand-legacy"))
    assert response.failure.code is ProductControlFailureCode.SOURCE_CORRUPT
    assert response.explanation is None
    assert port.calls == [None]

    other, other_timeline = _pair("cand-covered", ())
    partial = _snapshot(
        candidates=(candidate, other), timelines=(other_timeline,)
    )
    partial_port = FakePort(partial)
    covered = _explain(partial_port, _request(candidate_id="cand-covered"))
    assert covered.failure is None
    uncovered = _explain(partial_port, _request(candidate_id="cand-legacy"))
    assert uncovered.failure.code is ProductControlFailureCode.SOURCE_CORRUPT


def test_explain_never_catches_base_exception():
    port = RaisingPort(KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        _explain(port, _request())


# -- 4. real-store adapter derivation --------------------------------------------


class _FixedClock:
    def __init__(self, moment: datetime) -> None:
        self._moment = moment
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return self._moment


def _open(tmp_path: Path, name: str = "v3-pce.db") -> CandidateStore:
    return CandidateStore.open(tmp_path / name)


def _adapter(store: CandidateStore, *, retention: int = 16,
             clock: _FixedClock | None = None):
    return ProductControlStoreSnapshotAdapter(
        store, retention, clock=clock or _FixedClock(NOW)
    )


def _sql(path: Path, *statements: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        for statement in statements:
            conn.execute(statement)
        conn.commit()
    finally:
        conn.close()


def _scalar(path: Path, query: str):
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(query).fetchone()
        return None if row is None else row[0]
    finally:
        conn.close()


def _candidate_identity(key: str, *, workflow_id: str = "workflow-1"):
    return CandidateIdentity(
        candidate_id=f"cand-{key}",
        workflow_id=workflow_id,
        candidate_key=key,
        market_id=f"market-{key}",
        event_id="event-1",
    )


def _command(
    target: CandidateState,
    step: int,
    key: str,
    *,
    terminal_reason=None,
    strategy_id=None,
    approval_fingerprint=None,
    actor: str = "test-kernel",
    evidence_ref: str | None = None,
) -> CandidateTransition:
    ref = evidence_ref or f"artifact://step-{step}"
    return CandidateTransition(
        target_state=target,
        expected_version=step - 1,
        idempotency_key=key,
        input_fingerprint=SHA_A,
        evidence=(EvidenceRef(ref=ref, sha256=SHA_B),),
        occurred_at=NOW + timedelta(minutes=step),
        actor=actor,
        terminal_reason=terminal_reason,
        strategy_id=strategy_id,
        approval_fingerprint=approval_fingerprint,
        originating_job_id="job-1",
        originating_attempt=1,
        occurrence_id="occurrence-1",
    )


def _walk_attachments(target: CandidateState) -> dict:
    if target in CAPITAL_TERMINAL_STATES:
        return {"terminal_reason": TerminalReason("representative_terminal")}
    if target is CandidateState.TRADE_ELIGIBLE:
        return {"strategy_id": "strategy-1"}
    if target is CandidateState.EXECUTION_PENDING:
        return {"strategy_id": "strategy-1", "approval_fingerprint": SHA_A}
    if target in {CandidateState.EXECUTED, CandidateState.SETTLED}:
        return {"strategy_id": "strategy-1"}
    return {}


def _walk(repository, candidate_id: str, steps) -> None:
    version = 0
    for target in steps:
        version += 1
        repository.apply_transition(
            candidate_id,
            _command(
                target,
                step=version,
                key=f"{candidate_id}-{version}",
                **_walk_attachments(target),
            ),
        )


def _legacy_export(
    *,
    candidate_key: str,
    workflow_id: str,
    snapshot_hash: str | None = None,
) -> LegacyCandidateExport:
    record = LegacyCandidateExport(
        source_ref=f"export://20260918/{candidate_key}",
        source_hash=SHA_C,
        workflow_id=workflow_id,
        candidate_key=candidate_key,
        market_id=f"market-{candidate_key}",
        event_id="event-1",
        state=CandidateState.NO_TRADE,
        version=7,
        terminal_reason=TerminalReason("legacy_no_trade"),
        strategy_id=None,
        approval_fingerprint=None,
        created_at=CREATED,
        updated_at=CREATED + timedelta(minutes=10),
        snapshot_hash=snapshot_hash or SHA_C,
    )
    if snapshot_hash is None:
        record = dataclasses.replace(
            record, snapshot_hash=legacy_semantic_fingerprint(record)
        )
    return record


def _store_scene(tmp_path: Path) -> SimpleNamespace:
    """Native two-event, linked imported (still and advanced), unresolved."""

    path = tmp_path / "v3-pce-scene.db"
    store = CandidateStore.open(path)
    repository = store.repository()

    native_id = repository.create(
        _candidate_identity("native"), occurred_at=NOW
    ).identity.candidate_id
    repository.apply_transition(
        native_id,
        _command(
            CandidateState.T24_RESEARCH_PENDING,
            step=1,
            key=f"idem-{SECRET}-1",
            actor=f"actor-{SECRET}",
            evidence_ref=f"artifact://{SECRET}/step-1",
        ),
    )
    repository.apply_transition(
        native_id,
        _command(
            CandidateState.T24_RESEARCH_VALID,
            step=2,
            key=f"{native_id}-2",
        ),
    )

    still = repository.import_legacy(
        _legacy_export(candidate_key="m001", workflow_id="workflow-legacy")
    )
    assert still.linked
    still_id = derive_candidate_id("workflow-legacy", "m001")

    advanced = repository.import_legacy(
        _legacy_export(candidate_key="m002", workflow_id="workflow-legacy")
    )
    assert advanced.linked
    advanced_id = derive_candidate_id("workflow-legacy", "m002")
    repository.apply_transition(
        advanced_id,
        _command(
            CandidateState.REVIEWED,
            step=8,
            key=f"{advanced_id}-8",
        ),
    )

    unresolved = repository.import_legacy(
        _legacy_export(
            candidate_key="m003",
            workflow_id="workflow-legacy-unresolved",
            snapshot_hash=SHA_A,
        )
    )
    assert not unresolved.linked

    return SimpleNamespace(
        store=store,
        path=path,
        native_id=native_id,
        still_id=still_id,
        advanced_id=advanced_id,
    )


def _store_explain(adapter_or_port, candidate_id: str, **overrides):
    facade = ProductControlReadFacade(adapter_or_port)
    return facade.explain_candidate(_request(candidate_id, **overrides))


def test_adapter_derives_native_and_imported_timelines(tmp_path):
    scene = _store_scene(tmp_path)
    adapter = _adapter(scene.store)
    snapshot = adapter.load(None)

    timelines = {
        timeline.candidate_id: timeline
        for timeline in snapshot.candidate_timelines
    }
    assert set(timelines) == {
        scene.native_id,
        scene.still_id,
        scene.advanced_id,
    }

    native = timelines[scene.native_id]
    assert native.origin is CandidateOrigin.NATIVE
    assert native.anchor.version == 0
    assert native.anchor.state is CandidateState.DISCOVERED
    native_candidate = next(
        candidate
        for candidate in snapshot.candidates
        if candidate.identity.candidate_id == scene.native_id
    )
    assert native.anchor.created_at == native_candidate.created_at
    assert [event.result_version for event in native.events] == [1, 2]

    still = timelines[scene.still_id]
    assert still.origin is CandidateOrigin.LEGACY_IMPORT
    assert still.anchor.version == 7
    assert still.anchor.state is CandidateState.NO_TRADE
    assert still.anchor.terminal_reason == TerminalReason("legacy_no_trade")
    assert still.events == ()

    advanced = timelines[scene.advanced_id]
    assert advanced.origin is CandidateOrigin.LEGACY_IMPORT
    assert advanced.anchor.version == 7
    assert len(advanced.events) == 1
    assert advanced.events[0].prior_version == 7
    assert advanced.events[0].result_version == 8

    facade = ProductControlReadFacade(adapter)
    for candidate_id, total in (
        (scene.native_id, 2),
        (scene.still_id, 0),
        (scene.advanced_id, 1),
    ):
        response = facade.explain_candidate(_request(candidate_id))
        assert response.failure is None, candidate_id
        assert response.explanation.total_event_count == total
        assert len(response.explanation.events) == total
    scene.store.close()


def test_adapter_events_match_the_stored_row_truth(tmp_path):
    scene = _store_scene(tmp_path)
    adapter = _adapter(scene.store)
    response = _store_explain(adapter, scene.native_id)
    events = response.explanation.events

    conn = sqlite3.connect(str(scene.path))
    try:
        rows = conn.execute(
            "SELECT schema_version, prior_state, result_state,"
            " prior_version, result_version, input_fingerprint,"
            " evidence_json, semantic_fingerprint, recorded_at,"
            " originating_job_id, originating_attempt, occurrence_id,"
            " strategy_id, approval_fingerprint"
            " FROM candidate_events WHERE candidate_id = ?"
            " ORDER BY result_version",
            (scene.native_id,),
        ).fetchall()
    finally:
        conn.close()
    assert len(rows) == len(events) == 2
    for event, row in zip(events, rows):
        assert event.schema_version == row[0]
        assert event.prior_state.value == row[1]
        assert event.result_state.value == row[2]
        assert event.prior_version == row[3]
        assert event.result_version == row[4]
        assert event.input_fingerprint == row[5]
        stored_evidence = json.loads(row[6])
        assert event.evidence_sha256 == tuple(
            item["sha256"] for item in stored_evidence
        )
        assert event.semantic_fingerprint == row[7]
        assert event.recorded_at == datetime.fromisoformat(
            row[8].replace("Z", "+00:00")
        )
        assert event.originating_job_id == row[9]
        assert event.originating_attempt == row[10]
        assert event.occurrence_id == row[11]
        assert event.strategy_id == row[12]
        assert event.approval_fingerprint == row[13]
    identity_pairs = {
        (event.candidate_id, event.result_version) for event in events
    }
    assert identity_pairs == {(scene.native_id, 1), (scene.native_id, 2)}
    scene.store.close()


def test_all_states_and_every_legal_edge_explain(tmp_path):
    store = _open(tmp_path, "v3-pce-edges.db")
    repository = store.repository()

    def path_to(state: CandidateState) -> tuple[CandidateState, ...]:
        if state is CandidateState.DISCOVERED:
            return ()
        if state in _MAIN_CHAIN:
            return _MAIN_CHAIN[: _MAIN_CHAIN.index(state) + 1]
        if state is CandidateState.NO_TRADE:
            return (CandidateState.NO_TRADE,)
        if state is CandidateState.REJECTED:
            return (*_MAIN_CHAIN[:8], CandidateState.REJECTED)
        if state is CandidateState.REMOTE_UNKNOWN:
            return (*_MAIN_CHAIN[:8], CandidateState.REMOTE_UNKNOWN)
        raise AssertionError(state)

    spawned = {}
    spawned[repository.create(
        _candidate_identity("head-discovered"), occurred_at=NOW
    ).identity.candidate_id] = ()
    for prior, targets in ALLOWED_TRANSITIONS.items():
        for target in targets:
            key = f"edge-{prior.value}-{target.value}"
            candidate_id = repository.create(
                _candidate_identity(key), occurred_at=NOW
            ).identity.candidate_id
            steps = (*path_to(prior), target)
            _walk(repository, candidate_id, steps)
            spawned[candidate_id] = steps

    adapter = _adapter(store)
    snapshot = adapter.load(None)
    heads = {
        candidate.identity.candidate_id: candidate
        for candidate in snapshot.candidates
    }
    assert len(heads) == len(spawned)
    assert {candidate.state for candidate in snapshot.candidates} == set(
        CandidateState
    )

    edges_seen = set()
    facade = ProductControlReadFacade(adapter)
    for candidate_id, steps in spawned.items():
        timeline = next(
            timeline
            for timeline in snapshot.candidate_timelines
            if timeline.candidate_id == candidate_id
        )
        candidate = heads[candidate_id]
        assert timeline.origin is CandidateOrigin.NATIVE
        assert timeline.anchor.version == 0
        assert timeline.anchor.state is CandidateState.DISCOVERED
        assert len(timeline.events) == len(steps) == candidate.version
        state = CandidateState.DISCOVERED
        version = 0
        for event in timeline.events:
            edges_seen.add((event.prior_state, event.result_state))
            assert event.prior_state is state
            assert event.prior_version == version
            assert event.result_version == version + 1
            state = event.result_state
            version = event.result_version
        assert state is candidate.state
        response = facade.explain_candidate(
            _request(candidate_id, page_size=200)
        )
        assert response.failure is None, candidate_id
        explanation = response.explanation
        assert explanation.total_event_count == len(steps)
        assert explanation.events == timeline.events
        assert explanation.candidate.candidate is candidate
        assert explanation.candidate.required_action == (
            project_candidate_required_action(candidate)
        )
        assert explanation.anchor == timeline.anchor
    expected_edges = {
        (prior, target)
        for prior, targets in ALLOWED_TRANSITIONS.items()
        for target in targets
    }
    assert edges_seen == expected_edges
    store.close()


def test_pinned_explanation_survives_truth_advancement(tmp_path):
    scene = _store_scene(tmp_path)
    adapter = _adapter(scene.store)
    first = adapter.load(None)
    pinned = _store_explain(adapter, scene.native_id,
                            snapshot_id=first.snapshot_id)
    assert pinned.explanation.total_event_count == 2

    scene.store.repository().apply_transition(
        scene.native_id,
        _command(
            CandidateState.T24_FINALIZED,
            step=3,
            key=f"{scene.native_id}-3",
        ),
    )
    current = adapter.load(None)
    assert current is not first
    assert current.snapshot_id != first.snapshot_id
    advanced = _store_explain(adapter, scene.native_id)
    assert advanced.explanation.total_event_count == 3
    assert advanced.snapshot_id == current.snapshot_id

    replay = _store_explain(adapter, scene.native_id,
                            snapshot_id=first.snapshot_id)
    assert replay == pinned
    assert replay.snapshot_id == first.snapshot_id
    assert replay.explanation.total_event_count == 2
    assert replay.explanation.events == pinned.explanation.events
    scene.store.close()


def test_concurrent_writer_commit_never_mixes_projection_and_timeline(
    tmp_path, monkeypatch
):
    path = tmp_path / "v3-pce-wal.db"
    store = CandidateStore.open(path)
    store.conn.execute("PRAGMA journal_mode = WAL").fetchone()
    repository = store.repository()
    native_id = repository.create(
        _candidate_identity("atomic"), occurred_at=NOW
    ).identity.candidate_id

    adapter = _adapter(store, clock=_FixedClock(NOW))
    facade = ProductControlReadFacade(adapter)
    original_proof = store_module._prove_current_identity
    pinned = threading.Event()
    release = threading.Event()

    def hooked_proof(connection, bound_file, bound_identity):
        # Timing hook only: the real identity proof runs first — its
        # reads pin this transaction's SQLite snapshot — then the
        # writer commits one transition for this exact candidate
        # before any authoritative table read continues.
        original_proof(connection, bound_file, bound_identity)
        pinned.set()
        assert release.wait(timeout=_BARRIER_TIMEOUT), (
            "the concurrent writer never committed"
        )

    monkeypatch.setattr(
        store_module, "_prove_current_identity", hooked_proof
    )

    outcome: dict[str, object] = {}

    def read_explanation():
        try:
            outcome["response"] = facade.explain_candidate(
                _request(native_id)
            )
        except BaseException as exc:  # noqa: BLE001 - collected below
            outcome["error"] = exc

    reader = threading.Thread(target=read_explanation)
    reader.start()
    assert pinned.wait(timeout=_BARRIER_TIMEOUT), "reader never pinned"
    repository.apply_transition(
        native_id,
        _command(
            CandidateState.T24_RESEARCH_PENDING,
            step=1,
            key=f"{native_id}-concurrent-1",
        ),
    )
    release.set()
    reader.join(timeout=_BARRIER_TIMEOUT)
    assert not reader.is_alive()
    assert "error" not in outcome, outcome.get("error")

    first = outcome["response"]
    assert first.failure is None
    first_explanation = first.explanation
    # Old-and-consistent: the pinned snapshot's projection and
    # timeline are both the exact pre-commit truth.
    assert (
        first_explanation.candidate.candidate.state
        is CandidateState.DISCOVERED
    )
    assert first_explanation.candidate.candidate.version == 0
    assert first_explanation.total_event_count == 0
    assert first_explanation.events == ()
    assert first.next_cursor is None
    assert first_explanation.origin is CandidateOrigin.NATIVE
    assert first_explanation.anchor == first_explanation.candidate.candidate

    # New-and-consistent: a fresh current explanation reflects the
    # committed transition wholly, never half of it.
    second = facade.explain_candidate(_request(native_id))
    assert second.failure is None
    assert second.snapshot_id != first.snapshot_id
    second_explanation = second.explanation
    assert (
        second_explanation.candidate.candidate.state
        is CandidateState.T24_RESEARCH_PENDING
    )
    assert second_explanation.candidate.candidate.version == 1
    assert second_explanation.total_event_count == 1
    event = second_explanation.events[0]
    assert event.result_state is second_explanation.candidate.candidate.state
    assert event.result_version == (
        second_explanation.candidate.candidate.version
    )
    assert event.prior_state is CandidateState.DISCOVERED
    assert event.prior_version == 0
    assert second_explanation.anchor == first_explanation.anchor

    # The pinned explanation neither mutated nor mixed after the
    # commit: its retained snapshot replays the exact old truth.
    replay = facade.explain_candidate(
        _request(native_id, snapshot_id=first.snapshot_id)
    )
    assert replay == first
    assert replay.explanation.candidate.candidate.version == 0
    assert replay.explanation.total_event_count == 0
    store.close()


def test_snapshot_identity_is_unchanged_by_timelines(tmp_path):
    scene = _store_scene(tmp_path)
    clock = _FixedClock(NOW)
    adapter = _adapter(scene.store, clock=clock)
    snapshot = adapter.load(None)
    assert snapshot.candidate_timelines
    assert adapter.load(None) is snapshot
    assert clock.calls == 1

    plan = (
        ("v3_schema_migrations", "version"),
        ("candidates", "candidate_id"),
        ("candidate_events", "id"),
        ("legacy_imports", "id"),
        ("jobs", "job_id"),
        ("job_transition_events", "id"),
        ("job_due_selections", "id"),
        ("agent_acceptance_receipts", "receipt_id"),
        ("agent_publication_intents", "publication_id"),
        ("agent_publication_commits", "publication_id"),
    )

    def canonical_json(payload: object) -> bytes:
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")

    conn = sqlite3.connect(str(scene.path))
    try:
        tables = []
        for table, primary_key in plan:
            cursor = conn.execute(
                f"SELECT * FROM {table} ORDER BY {primary_key}"
            )
            columns = [str(column[0]) for column in cursor.description]
            tables.append(
                {
                    "table": table,
                    "columns": columns,
                    "rows": [list(row) for row in cursor.fetchall()],
                }
            )
    finally:
        conn.close()
    source_digest = sha256(
        canonical_json(
            {"schema": PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA, "tables": tables}
        )
    ).hexdigest()
    envelope = {
        "schema": PRODUCT_CONTROL_STORE_SNAPSHOT_SCHEMA,
        "source_digest": source_digest,
        "captured_at": NOW.isoformat(),
        "generation": 1,
    }
    expected_id = "pcv1-" + sha256(canonical_json(envelope)).hexdigest()
    assert snapshot.snapshot_id == expected_id
    assert len(expected_id) == 69
    scene.store.close()


def test_corrupt_event_truth_fails_closed_before_slicing(tmp_path):
    scene = _store_scene(tmp_path)

    def tampered(*statements) -> ProductControlReadFacade:
        _sql(scene.path, *statements)
        adapter = _adapter(scene.store)
        return ProductControlReadFacade(adapter)

    forged = tampered(
        "UPDATE candidate_events SET semantic_fingerprint = '"
        + WRONG_HEX
        + "' WHERE candidate_id = '"
        + scene.native_id
        + "' AND result_version = 2"
    )
    response = forged.explain_candidate(_request(scene.native_id))
    assert response.failure.code is ProductControlFailureCode.SOURCE_CORRUPT
    assert response.failure.message == CORRUPT_TEXT
    assert response.explanation is None

    gapped = tampered(
        "DELETE FROM candidate_events WHERE candidate_id = '"
        + scene.native_id
        + "' AND result_version = 1"
    )
    assert (
        gapped.explain_candidate(_request(scene.native_id)).failure.code
        is ProductControlFailureCode.SOURCE_CORRUPT
    )

    malformed = tampered(
        "UPDATE candidate_events SET evidence_json = 'not-json'"
        " WHERE candidate_id = '"
        + scene.native_id
        + "' AND result_version = 2"
    )
    assert (
        malformed.explain_candidate(_request(scene.native_id)).failure.code
        is ProductControlFailureCode.SOURCE_CORRUPT
    )

    orphan = tampered(
        "UPDATE candidate_events SET candidate_id = 'cand-missing'"
        " WHERE candidate_id = '"
        + scene.native_id
        + "' AND result_version = 2"
    )
    assert (
        orphan.explain_candidate(_request(scene.native_id)).failure.code
        is ProductControlFailureCode.SOURCE_CORRUPT
    )

    drift = tampered(
        "UPDATE candidates SET state = 'reviewed' WHERE candidate_id = '"
        + scene.native_id
        + "'"
    )
    assert (
        drift.explain_candidate(_request(scene.native_id)).failure.code
        is ProductControlFailureCode.SOURCE_CORRUPT
    )
    scene.store.close()


def test_planted_secrets_never_reach_the_explanation(tmp_path):
    scene = _store_scene(tmp_path)
    adapter = _adapter(scene.store)
    response = _store_explain(adapter, scene.native_id)
    assert response.failure is None
    explanation = response.explanation
    rendered = (
        repr(response)
        + repr(explanation)
        + repr(dataclasses.asdict(explanation))
        + "".join(repr(event) for event in explanation.events)
        + "".join(
            repr(dataclasses.asdict(event)) for event in explanation.events
        )
    )
    assert SECRET not in rendered
    for event in explanation.events:
        names = {field.name for field in dataclasses.fields(event)}
        assert "idempotency_key" not in names
        assert "actor" not in names
    stored_key = _scalar(
        scene.path,
        "SELECT idempotency_key FROM candidate_events WHERE"
        " candidate_id = '"
        + scene.native_id
        + "' AND result_version = 1",
    )
    assert SECRET in stored_key
    scene.store.close()


def test_retention_eviction_and_restart_map_to_snapshot_unavailable(
    tmp_path,
):
    scene = _store_scene(tmp_path)
    adapter = _adapter(scene.store, retention=2)
    first = adapter.load(None)
    scene.store.repository().apply_transition(
        scene.native_id,
        _command(
            CandidateState.T24_FINALIZED,
            step=3,
            key=f"{scene.native_id}-3",
        ),
    )
    second = adapter.load(None)
    scene.store.repository().apply_transition(
        scene.native_id,
        _command(
            CandidateState.T2_SCHEDULED,
            step=4,
            key=f"{scene.native_id}-4",
        ),
    )
    third = adapter.load(None)
    assert len({first.snapshot_id, second.snapshot_id,
                third.snapshot_id}) == 3

    facade = ProductControlReadFacade(adapter)
    evicted = facade.explain_candidate(
        _request(scene.native_id, snapshot_id=first.snapshot_id)
    )
    assert (
        evicted.failure.code
        is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE
    )
    retained = facade.explain_candidate(
        _request(scene.native_id, snapshot_id=third.snapshot_id)
    )
    assert retained.failure is None

    fresh = ProductControlReadFacade(_adapter(scene.store))
    lost = fresh.explain_candidate(
        _request(scene.native_id, snapshot_id=third.snapshot_id)
    )
    assert lost.failure.code is ProductControlFailureCode.SNAPSHOT_UNAVAILABLE
    current = fresh.explain_candidate(_request(scene.native_id))
    assert current.failure is None
    assert current.explanation.total_event_count == 4
    scene.store.close()
