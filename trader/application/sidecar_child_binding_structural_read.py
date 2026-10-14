"""V3-04V3d3c1 persisted child-binding structural read composition.

One isolated small application composition over the frozen contract
``docs/architecture/2026-10-13-v3-04v3d3c1-persisted-child-binding-
read-foundation-plan.md``: it wires the three already-frozen seams of
this family into one read-only flow — the existing c4d1/d3b
genuine-source validation handoff, the new narrow read-only repository
seam, and the existing d3b pure structural validator. A caller holding
exactly one genuine c4c2 committed ``SidecarSpawnCompletionResult`` may
request the bounded persisted row snapshot of that completion's derived
occurrence and receive the plain d3b structural result over it. The
result is **UNTRUSTED / STRUCTURAL evidence of one consistent read view
only**: it is not a durable registration verdict, an exact replay
resolver, a current-head/claim/lease proof, an authorized policy, an
admission, a schedulability statement, a child success, a parent
success, or a run GREEN claim. This module creates no binding or job
row, exposes no write API, performs no provider, Agent, clock, or
network call, and cannot be handed to a writer as authorization.

The genuine source alone scopes the read: the composition first
revalidates the completion through the unchanged c4d1 projector (which
invokes the existing c4c2 module-private genuine-result handoff)
before the port is touched at all, then reads strictly by the
occurrence id derived from that projection. No caller-supplied
occurrence, count, copied spec, subset, row, or source payload can
override the genuine source — the public function accepts only the
port and the completion, the one-method port protocol carries no
write surface, and a hostile port attribute is normalized to the one
fixed typed rejection without any hostile text surviving a cause or
context. An absent row set over an existing occurrence returns
``None``; a present row set that the d3b validator accepts returns its
plain structure unchanged; a present but incomplete, divergent,
tampered, noncanonical, or malformed set — including malformed present
data returned by a hostile port, normalized here so no codec-level
argument error ever leaks — is typed fixed-text corruption and is
never returned as ``None``, a shorter prefix, or a partial value. The
repository's own typed failures keep their exact categories: a
malformed request or an unregistered occurrence is its typed
rejection, present structural drift is its typed corruption, and an
unavailable or uncertain SQLite read is its typed read-unavailable
failure — the composition neither collapses those categories nor
wraps them.

The module imports only the standard library, the public pure d3b
codec entry and result, the public pure c4d1 projector, the
persistence error taxonomy, and the read repository's plain snapshot
value contract. It must not be imported by any scheduler, Agent,
Product Control, CLI, V2, or trading module.
"""

from __future__ import annotations

from typing import Protocol

from trader.application.sidecar_child_binding_evidence import (
    SidecarChildBindingEvidenceStructure,
    validate_sidecar_child_binding_evidence_rows,
)
from trader.application.sidecar_child_job_spec import (
    project_sidecar_child_job_specs,
)
from trader.persistence.errors import SidecarChildBindingReadCorruption
from trader.persistence.sidecar_child_binding_read import (
    SidecarChildBindingStructuralRowSnapshot,
)

_PORT_ARGUMENT_TEXT = (
    "read_sidecar_child_binding_structural_evidence requires one port "
    "carrying the read-only structural child-job binding row snapshot "
    "read of the isolated V3 store"
)

_PRESENT_INVALID_TEXT = (
    "the persisted child-job binding rows of the genuine completion's "
    "occurrence are present but do not structurally reconstruct against "
    "that genuine source; corrupt rows are never normalized, truncated, "
    "or repaired"
)


class SidecarChildBindingStructuralReadPort(Protocol):
    """The one-method read-only port over the repository seam.

    Structurally satisfied by the isolated V3 store's read-only
    structural child-job binding repository factory. The protocol
    deliberately carries no occurrence override, no row input, and no
    write, claim, or dispatch method.
    """

    def read_structural_child_job_binding_rows(
        self, occurrence_id: str
    ) -> SidecarChildBindingStructuralRowSnapshot | None:
        """Return the occurrence's untrusted structural row snapshot."""
        ...


def read_sidecar_child_binding_structural_evidence(
    port: SidecarChildBindingStructuralReadPort,
    completion: object,
) -> SidecarChildBindingEvidenceStructure | None:
    """Read one genuine completion's persisted structural row evidence.

    First revalidates the genuine c4c2 source through the existing
    c4d1/d3b handoff — the unchanged projector invoking the c4c2
    module-private genuine-result validation — so a forged, copied, or
    zero-write completion rejects with its typed fixed-secret-safe
    error before any port call. Then reads strictly by the occurrence
    id derived from that projection, and finally hands the untrusted
    persisted rows to the existing d3b pure structural validator, which
    decodes every BLOB independently, recomputes all four digests, and
    proves every redundant column and the complete 1..64 canonical
    membership against the genuine completion. An absent row set
    returns ``None``; a complete consistent set returns the plain
    structural result; a present but incomplete, invalid, or malformed
    set — including malformed present data from a hostile port —
    raises the one typed fixed-text corruption error with suppressed
    chaining and never becomes absence or a prefix. The returned
    structure is untrusted structural data only: nothing is created,
    written, claimed, scheduled, or authorized, and no policy marker,
    time, attempt bound, or input reference inside it is treated as an
    authorized decision.
    """
    # The genuine source is validated before the port is touched at
    # all: a forged completion rejects with zero port interaction, so a
    # hostile port attribute can never run, observe, or leak for it.
    # The projection both validates the source and derives the
    # occurrence id, and no caller argument can substitute either.
    specs = project_sidecar_child_job_specs(completion)
    reader = None
    try:
        candidate = getattr(port, "read_structural_child_job_binding_rows", None)
        if callable(candidate):
            reader = candidate
    except Exception:
        reader = None
    if reader is None:
        # Raised after the handler: no hostile property error survives
        # as a hidden cause or context.
        raise TypeError(_PORT_ARGUMENT_TEXT)
    snapshot = reader(specs[0].occurrence_id)
    if snapshot is None:
        return None
    # Malformed present data from a hostile port normalizes to the one
    # typed fixed-text corruption error — raised only after the handler
    # so no hostile property or codec error survives as a hidden cause
    # or context.
    structure = None
    malformed = False
    try:
        rows = snapshot.rows
        structure = validate_sidecar_child_binding_evidence_rows(completion, rows)
    except Exception:
        malformed = True
    if malformed or structure is None:
        raise SidecarChildBindingReadCorruption(_PRESENT_INVALID_TEXT)
    return structure
