"""Frozen result contracts for the V2/V3 comparison (V3-01E2b1).

This is the contract half of the comparison phase (V3-01E2b): the
typed ``V2ComparisonStatus``/``V2ComparisonReason`` enums and the
frozen/slots ``V2ComparisonEntry``, ``V2ComparisonStatusCount``, and
``V2ComparisonResult`` records that the pending deterministic
comparison engine (V3-01E2b2, ``compare_v2_export_with_candidates``)
will emit against one parsed export and independent V3 candidate
snapshots. The module touches no path, file, database, environment
variable, config, artifact, or service; it imports, constructs, and
transitions no ``Candidate``; and it performs no pairing, candidate
materialization, export traversal, or classification of its own — it
only defines and validates the result shapes. Production authority
remains V2 until the V3-10 cutover.

The result carries the export's
``export_id``/``exported_at``/``payload_sha256`` provenance (binding
comparison evidence to the exact export bytes), per-entry comparison
evidence sorted by ``(source_ref, candidate_id)``, and exhaustive
zero-inclusive status counts. ``observed_required_action`` stays the
raw exported string — preserved verbatim, never interpreted here —
while ``v2_state``/``v3_state``/``projected_required_action`` carry
only typed claims a classification actually established.

Direct construction fails closed. An entry rejects any
status/reason/evidence combination the classifier could never produce:
every reason belongs to exactly one status, every evidence field is
required exactly where the fixed classification precedence establishes
it and forbidden where it does not, every match/mismatch reason must
match its stored compared evidence, and every stored
``v3_state``/``projected_required_action`` pair is revalidated against
the same immutable candidate-actions mapping the projector reads —
never a second copy — so a forged terminal ``NO_TRADE`` row claiming
``approve_trade`` fails (#130/#132). The result rejects unsorted
entries, duplicate attributions, a mismatched ``entry_count``, and
non-exhaustive, misordered, or redistributed counts. There is
deliberately no singular workflow action, stage, pending action, or
candidate selector — #130/#132 proved a shared workflow advertisement
leaks one sibling's decision onto another.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from trader.domain.candidate import CandidateState
from trader.domain.candidate_actions import (
    CANDIDATE_REQUIRED_ACTIONS,
    CandidateRequiredAction,
)
from trader.persistence.serialization import (
    require_hex64,
    require_text,
    require_utc,
)


class V2ComparisonStatus(StrEnum):
    """Typed outcome of one comparison entry."""

    MATCH = "match"
    MISMATCH = "mismatch"
    UNRESOLVED = "unresolved"


class V2ComparisonReason(StrEnum):
    """Typed deterministic reason refining one comparison status."""

    STATE_AND_ACTION_AGREE = "state_and_action_agree"
    STATE_DIFFERS = "state_differs"
    ACTION_DIFFERS = "action_differs"
    STATE_AND_ACTION_DIFFER = "state_and_action_differ"
    V2_IDENTITY_UNPROVEN = "v2_identity_unproven"
    MISSING_V3_COUNTERPART = "missing_v3_counterpart"
    V2_STATE_UNPROVEN = "v2_state_unproven"
    V2_ACTION_UNPROVEN = "v2_action_unproven"
    V3_WITHOUT_V2_OBSERVATION = "v3_without_v2_observation"


# Which reasons each status can ever carry; asserted exhaustive below so
# a new status or reason without a home fails at import time.
_REASONS_BY_STATUS: dict[V2ComparisonStatus, frozenset[V2ComparisonReason]] = {
    V2ComparisonStatus.MATCH: frozenset(
        {V2ComparisonReason.STATE_AND_ACTION_AGREE}
    ),
    V2ComparisonStatus.MISMATCH: frozenset(
        {
            V2ComparisonReason.STATE_DIFFERS,
            V2ComparisonReason.ACTION_DIFFERS,
            V2ComparisonReason.STATE_AND_ACTION_DIFFER,
        }
    ),
    V2ComparisonStatus.UNRESOLVED: frozenset(
        {
            V2ComparisonReason.V2_IDENTITY_UNPROVEN,
            V2ComparisonReason.MISSING_V3_COUNTERPART,
            V2ComparisonReason.V2_STATE_UNPROVEN,
            V2ComparisonReason.V2_ACTION_UNPROVEN,
            V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION,
        }
    ),
}


def _require_count(name: str, value: int) -> None:
    # ``bool`` is an ``int`` subclass, so it is excluded explicitly: audit
    # counts must be real non-negative integers.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _require_optional_text(name: str, value: object) -> None:
    if value is not None:
        require_text(name, value)


def _exact_action(value: object) -> CandidateRequiredAction | None:
    """The exact action for a raw observation, or ``None``.

    Never trimmed, coerced, or repaired: only a string exactly equal to
    a member value is a proven action; ``None``, blank text, stray
    whitespace, and unknown vocabulary stay unproven.
    """

    if not isinstance(value, str):
        return None
    try:
        return CandidateRequiredAction(value)
    except ValueError:
        return None


def _compared_reason(
    *, states_agree: bool, actions_agree: bool
) -> V2ComparisonReason:
    if states_agree and actions_agree:
        return V2ComparisonReason.STATE_AND_ACTION_AGREE
    if states_agree:
        return V2ComparisonReason.ACTION_DIFFERS
    if actions_agree:
        return V2ComparisonReason.STATE_DIFFERS
    return V2ComparisonReason.STATE_AND_ACTION_DIFFER


def _require(condition: bool, reason: V2ComparisonReason, message: str) -> None:
    if not condition:
        raise ValueError(f"{reason.value} {message}")


def _require_projected_action_matches_state(
    entry: V2ComparisonEntry, reason: V2ComparisonReason
) -> None:
    # Any entry carrying both V3 fields must agree with the immutable
    # candidate-actions source of truth — the same mapping the reused
    # projector reads, never a second copy — so a forged terminal
    # NO_TRADE row claiming approve_trade fails closed instead of
    # matching (#130/#132).
    _require(
        entry.projected_required_action
        is CANDIDATE_REQUIRED_ACTIONS[entry.v3_state],
        reason,
        "contradicts the V3 state's projected action",
    )


def _require_paired(entry: V2ComparisonEntry) -> None:
    # Every reason past identity/counterpart proof classifies one proven,
    # exactly paired record, so the shared evidence is required once.
    reason = entry.reason
    _require(entry.source_ref is not None, reason, "requires a source_ref")
    _require(
        entry.workflow_id is not None and entry.candidate_key is not None,
        reason,
        "requires the shared proven legacy key",
    )
    _require(entry.candidate_id is not None, reason, "requires a V3 counterpart")
    _require(entry.v3_state is not None, reason, "requires the V3 state")
    _require(
        entry.projected_required_action is not None,
        reason,
        "requires the projected action",
    )
    _require_projected_action_matches_state(entry, reason)


def _validate_entry_evidence(entry: V2ComparisonEntry) -> None:
    """Reject evidence the fixed-precedence classifier could never emit."""

    reason = entry.reason
    if reason is V2ComparisonReason.V2_IDENTITY_UNPROVEN:
        _require(entry.source_ref is not None, reason, "requires a source_ref")
        _require(
            entry.workflow_id is None and entry.candidate_key is None,
            reason,
            "cannot claim a proven legacy key",
        )
        _require(
            entry.candidate_id is None
            and entry.v3_state is None
            and entry.projected_required_action is None,
            reason,
            "cannot claim a V3 counterpart",
        )
        _require(entry.v2_state is None, reason, "never interprets the V2 state")
    elif reason is V2ComparisonReason.MISSING_V3_COUNTERPART:
        _require(entry.source_ref is not None, reason, "requires a source_ref")
        _require(
            entry.workflow_id is not None and entry.candidate_key is not None,
            reason,
            "requires the proven legacy key",
        )
        _require(
            entry.candidate_id is None
            and entry.v3_state is None
            and entry.projected_required_action is None,
            reason,
            "cannot claim a V3 counterpart",
        )
    elif reason is V2ComparisonReason.V2_STATE_UNPROVEN:
        _require_paired(entry)
        _require(entry.v2_state is None, reason, "cannot carry a proven V2 state")
    elif reason is V2ComparisonReason.V2_ACTION_UNPROVEN:
        _require_paired(entry)
        _require(entry.v2_state is not None, reason, "requires the proven V2 state")
        _require(
            _exact_action(entry.observed_required_action) is None,
            reason,
            "requires an unproven observed action",
        )
    elif reason is V2ComparisonReason.V3_WITHOUT_V2_OBSERVATION:
        _require(
            entry.source_ref is None
            and entry.v2_state is None
            and entry.observed_required_action is None,
            reason,
            "cannot claim V2 evidence",
        )
        _require(
            entry.candidate_id is not None
            and entry.workflow_id is not None
            and entry.candidate_key is not None,
            reason,
            "requires the V3 identity",
        )
        _require(
            entry.v3_state is not None
            and entry.projected_required_action is not None,
            reason,
            "requires the V3 evidence",
        )
        _require_projected_action_matches_state(entry, reason)
    else:
        _require_paired(entry)
        _require(entry.v2_state is not None, reason, "requires the proven V2 state")
        observed_action = _exact_action(entry.observed_required_action)
        _require(
            observed_action is not None, reason, "requires a proven observed action"
        )
        expected = _compared_reason(
            states_agree=entry.v2_state == entry.v3_state,
            actions_agree=observed_action == entry.projected_required_action,
        )
        _require(
            reason is expected,
            reason,
            f"does not match the compared evidence ({expected.value} does)",
        )


@dataclass(frozen=True, slots=True)
class V2ComparisonEntry:
    """One classified comparison row: status, reason, and its evidence.

    V2-side evidence is attributed through ``source_ref``; the V3 side
    through ``candidate_id``; ``workflow_id``/``candidate_key`` are the
    exact shared legacy key for paired rows and the V3 identity for
    V3-only rows. ``observed_required_action`` stays the raw exported
    string — preserved verbatim, never interpreted — while
    ``v2_state``/``v3_state``/``projected_required_action`` carry only
    typed claims a fixed-precedence classification actually established.
    Direct construction fails closed on any status/reason/evidence
    combination the classifier could never produce.
    """

    status: V2ComparisonStatus
    reason: V2ComparisonReason
    source_ref: str | None
    candidate_id: str | None
    workflow_id: str | None
    candidate_key: str | None
    v2_state: CandidateState | None
    v3_state: CandidateState | None
    observed_required_action: str | None
    projected_required_action: CandidateRequiredAction | None

    def __post_init__(self) -> None:
        if not isinstance(self.status, V2ComparisonStatus):
            raise ValueError("status must be a V2ComparisonStatus")
        if not isinstance(self.reason, V2ComparisonReason):
            raise ValueError("reason must be a V2ComparisonReason")
        if self.reason not in _REASONS_BY_STATUS[self.status]:
            raise ValueError(
                f"{self.reason.value!r} is not a {self.status.value} reason"
            )
        _require_optional_text("source_ref", self.source_ref)
        _require_optional_text("candidate_id", self.candidate_id)
        _require_optional_text("workflow_id", self.workflow_id)
        _require_optional_text("candidate_key", self.candidate_key)
        if self.v2_state is not None and not isinstance(
            self.v2_state, CandidateState
        ):
            raise ValueError("v2_state must be a CandidateState or null")
        if self.v3_state is not None and not isinstance(
            self.v3_state, CandidateState
        ):
            raise ValueError("v3_state must be a CandidateState or null")
        if self.projected_required_action is not None and not isinstance(
            self.projected_required_action, CandidateRequiredAction
        ):
            raise ValueError(
                "projected_required_action must be a "
                "CandidateRequiredAction or null"
            )
        if self.observed_required_action is not None and not isinstance(
            self.observed_required_action, str
        ):
            raise ValueError("observed_required_action must be a string or null")
        _validate_entry_evidence(self)


@dataclass(frozen=True, slots=True)
class V2ComparisonStatusCount:
    """One exhaustive ``V2ComparisonStatus`` bucket and its entry total."""

    status: V2ComparisonStatus
    count: int

    def __post_init__(self) -> None:
        if not isinstance(self.status, V2ComparisonStatus):
            raise ValueError("status must be a V2ComparisonStatus")
        _require_count("status count", self.count)


def _entry_sort_key(entry: V2ComparisonEntry) -> tuple[str, str]:
    return (entry.source_ref or "", entry.candidate_id or "")


@dataclass(frozen=True, slots=True)
class V2ComparisonResult:
    """Immutable deterministic comparison of one export with one snapshot.

    There is intentionally no singular workflow-level action, stage,
    pending action, or candidate selector: decision truth stays
    candidate-local (#130/#132). Construction fails closed: entries
    must be sorted by ``(source_ref, candidate_id)`` with unique
    attributions, and every status count bucket must exactly match the
    entries — not merely total them.
    """

    export_id: str
    exported_at: datetime
    payload_sha256: str
    entries: tuple[V2ComparisonEntry, ...]
    entry_count: int
    status_counts: tuple[V2ComparisonStatusCount, ...]

    def __post_init__(self) -> None:
        require_text("export_id", self.export_id)
        require_utc("exported_at", self.exported_at)
        require_hex64("payload_sha256", self.payload_sha256)
        if not isinstance(self.entries, tuple) or not all(
            isinstance(entry, V2ComparisonEntry) for entry in self.entries
        ):
            raise ValueError("entries must be a tuple of V2ComparisonEntry")
        _require_count("entry_count", self.entry_count)
        if self.entry_count != len(self.entries):
            raise ValueError("entry_count must match the entries")
        if not isinstance(self.status_counts, tuple) or not all(
            isinstance(count, V2ComparisonStatusCount)
            for count in self.status_counts
        ):
            raise ValueError(
                "status_counts must be a tuple of V2ComparisonStatusCount"
            )
        if tuple(count.status for count in self.status_counts) != tuple(
            V2ComparisonStatus
        ):
            raise ValueError(
                "status_counts must be exhaustive in V2ComparisonStatus order"
            )
        source_refs = [
            entry.source_ref for entry in self.entries if entry.source_ref
        ]
        candidate_ids = [
            entry.candidate_id for entry in self.entries if entry.candidate_id
        ]
        if len(set(source_refs)) != len(source_refs):
            raise ValueError("entries must have unique source_ref values")
        if len(set(candidate_ids)) != len(candidate_ids):
            raise ValueError("entries must have unique candidate_id values")
        if list(self.entries) != sorted(self.entries, key=_entry_sort_key):
            raise ValueError(
                "entries must be sorted by (source_ref, candidate_id)"
            )
        status_totals = {status: 0 for status in V2ComparisonStatus}
        for entry in self.entries:
            status_totals[entry.status] += 1
        for count in self.status_counts:
            if count.count != status_totals[count.status]:
                raise ValueError("status_counts must exactly match the entries")


assert set(_REASONS_BY_STATUS) == set(V2ComparisonStatus)
assert {
    reason for reasons in _REASONS_BY_STATUS.values() for reason in reasons
} == set(V2ComparisonReason)
