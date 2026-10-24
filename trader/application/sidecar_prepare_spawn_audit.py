"""V3-04V3e1b occurrence-scoped PREPARE/SPAWN evidence audit
composition.

One isolated small read-only application composition over the frozen
contract ``docs/architecture/2026-10-23-v3-04v3e1a-occurrence-scoped-
prepare-spawn-audit-plan.md``, its V3-04V3e1b extension
``docs/architecture/2026-10-23-v3-04v3e1b-terminal-inventory-
fingerprint-audit-plan.md``, its V3-04V3e1e1 extension
``docs/architecture/2026-10-24-v3-04v3e1e1-child-input-publication-
audit-adr.md``, and its V3-04V3e1e2 extension
``docs/architecture/2026-10-24-v3-04v3e1e2-full-batch-child-input-
publication-audit-adr.md``: a caller holding one explicit
occurrence id may request one bounded read-only audit of that
occurrence's durable daily-review PREPARE and SPAWN evidence. The
composition wires exactly one port call — the narrow read-only
durable prepare/spawn audit scene repository seam, whose single
``BEGIN``/``COMMIT`` read transaction already covers the occurrence
registration, the parent projection and complete transition ledger,
the complete checkpoint prefix, the PREPARE manifest row with its
redundant columns, the complete spawn-attempt request batch, and — the
e1b extension — the complete occurrence-scoped c4b2 provider
authorization, c4b2 original-outcome, and c4b3a reconciliation
observation batches, and — the V3-04V3e1c extension — the complete
occurrence-scoped frozen-v14 child registration/binding batch, and —
the V3-04V3e1d extension — every referenced child's current ``jobs``
projection and complete bounded ``job_transition_events`` ledger read
in that same one transaction — and
then classifies that one completed read view
through the plan's closed vocabulary. It never composes separately
committed public readers into an alleged single snapshot.

The occurrence identifier selects the audit scope only. It supplies no
expected task count, work plan, task identity, SPAWN evidence, or
trust: expected work is derived exclusively from the strictly persisted
V3-04V3c1 manifest's ordered work items and tasks, never from caller
counts, a ``c4c2`` completion object, parent job status, process exit,
or an empty collection. The audit never requires a genuine c4c2
completion to observe its absence: a missing SPAWN COMPLETED boundary
is a first-class observable state classified ``EXPECTED_SPAWN_MISSING``
— an observation about missing durable checkpoint evidence only, never
an assertion that no provider call happened. A sequence-4 boundary that
passes the exact phase-evidence validation below yields
``SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_DOWNSTREAM_UNPROVEN``: the
persisted completion record is provably bound to the validated
manifest through the re-derived c4a spawn descriptor, **and** its
carried c4c1 terminal-inventory pair — classification, canonical
fingerprint bytes, fingerprint, and derived id — is independently
rebuilt from the same read view's own strictly decoded c4b1/c4b2/c4b3a
provider rows through the unchanged c4b3b terminal derivation and the
c4c1 canonical payload/id builders, and equals the sequence-4-carried
pair only after that completed rebuild. The rebuild trusts no
caller-supplied genuine c4c1/c4b3b/c4c2 value, no previously minted
service-memory capability or result, no parent status, and never the
carried pair itself: every transient validator input is reconstructed
solely from this exact read scene and has no authority outside this one
observation, and the carried pair is only ever compared against the
completed rebuild — never re-hashed as its own trust anchor. Any
missing, extra, duplicate, orphan, wrong-linked, reordered, repeated,
unresolved-UNKNOWN, over-limit, or forged provider or sequence-4 fact
is fail-visible corruption, never absence and never a positive
classification; downstream work — child registration, child execution,
accepted outputs, delivery, or run completeness — remains unproven. No
member ever returns GREEN, complete, successful, or permission to
continue work. The e1c extension audits the child registration and
binding batch of exactly that verified view without ever demanding a
genuine c4c2 completion: after the independently verified sequence-4
inventory pair, an occurrence with no binding rows is the precise
missing-registration-evidence observation, and a present batch is
compared column by column — every payload byte, every copied
fingerprint, the initial scheduled snapshot, every UTC schedule and
attempt field, the input ref/hash/payload, the whole-batch source
payload, and the deterministic binding id — against the complete
expected batch freshly re-derived from this same read view's validated
manifest, checkpoint chain, provider facts, verified inventory pair,
and immutable parent snapshot through the unchanged c4d1
specification and d3b payload builders with the frozen d4c1 policy
matrix restated under its no-package-load clause; only
the complete unique batch that exactly equals that derivation is the
verified-batch observation, and it proves registration/binding
structure only. The unchanged d3b structural row validator that
demands a genuine completion as its trust anchor is never used; the
V3-04V3e1d extension then proves each verified binding's child
current chain inside the same completed read view — never through the
old d3c3/d3c4a public entry points and never over a caller-supplied
completion: after the whole batch has been independently re-derived
and compared, each carried child scene is correlated to exactly its
verified binding row and proved through the unchanged d3c3 module-
private pure contracts — the strict initial-snapshot decoder, the
exact nested scalar/class fence with the canonical event fingerprint
and transition-kernel replay, and the anchored chain/head checks —
so only the complete batch whose every child has a structurally valid
current projection and a chain anchored at the binding's exact
initial ``SCHEDULED`` snapshot yields the one
``CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN``
observation, and it proves exactly that one-snapshot structural fact:
no child currentness after the commit, schedulability, claim/lease
authority, Agent invocation, provider activity, output validity or
acceptance, delivery, child success, or parent completion. The
V3-04V3e1e1 extension adds one opt-in refinement of exactly that
all-chains-positive view: supplied together — never one without the
other — one explicit isolated child-input content-root path and one
exact built-in positive integer unit ordinal select exactly one unit
of the **same freshly derived expected batch** — the root and the
ordinal are selectors only, and no caller byte, digest, ref,
publication id, persisted binding BLOB/hash/ref, stored ``COMMITTED``
disposition, or c4c2 completion object is ever accepted as
verification authority. Every d4b2b2b verifier argument is derived
anew from that one independently verified SQLite read scene — the
canonical d3b child-input bytes, their digest and canonical
reference, the whole-batch source-payload digest, the selected unit
ordinal, and the deterministic d4b2b1 publication identity recomputed
through the unchanged identity helper — and then, only after the
complete binding batch and every child current chain of that view
have passed, the existing strict
``trader.persistence.sidecar_child_input_publication_read``
read-only private verifier is called exactly once, unchanged, with
the caller's root revalidated through its own frozen d4b2b1
private-root verification first: a platform lacking the required
no-follow descriptor/durability operations — Windows above all —
fails closed with the frozen root-store rejection before any
filesystem access, no Windows verifier or fallback exists, and a
missing shard/publication, partial chain, foreign same-byte inode,
malformed record, or changed root is never positive evidence. The
verification order is intentionally **SQLite snapshot first,
POSIX filesystem second**: SQLite and the later filesystem
descriptors are different storage systems and never form one atomic
cross-storage snapshot, so the one additive classification of a
passed proof says only that the complete e1d facts and chains passed
inside one completed SQLite read view and that the exact derived
selected unit's canonical bytes, ownership intent, durable commit
record, target inode, and protocol-temporary absence independently
passed the frozen d4b2b2b read verifier beneath the explicit root
during the later filesystem check — never that the database and the
files matched at one instant, that publication remains current, or
that anything is schedulable, claimable, leased, executable,
successful, GREEN, complete, or authorized. A view that classifies
anything but the e1d all-chains positive keeps its original e1d
classification unchanged — a verified empty/absent binding batch
keeps the precise missing-registration-evidence observation and
never probes the root or reports a file conflict — and a selected
ordinal that does not resolve to exactly one derived unit is the one
typed fixed request rejection, never a partial positive. The
one writer-time ``registered_at`` field with no deterministic source
is validated only as one identical canonical actual-UTC batch
metadata spelling and never derives a child identity, source truth,
or positive evidence. A strictly valid persisted manifest with an empty
work-items tuple is the one ``ZERO_EXPECTED_TASKS`` observation — a
bounded-plan fact, never a success; a present manifest row the frozen
contract could not have produced is corruption, not a zero count.

The V3-04V3e1e2 extension adds one separate, clearly named full-batch
opt-in entry point over exactly that same proven selected-unit
capability — ``audit_sidecar_prepare_spawn_evidence_full_batch(port,
occurrence_id, publication_root)`` — that neither reinterprets nor
extends the e1e1 root-only selected-unit request contract and adds no
selector mode to it: the new entry point takes the existing
occurrence selector plus exactly one explicit isolated child-input
content-root path and nothing else — never unit bytes, refs, digests,
source payloads, publication ids, binding records, verifier
callbacks, c4c2 completion objects, or stored enum authority — and a
root of any other shape than the frozen explicit spelling is the one
typed fixed-text request rejection raised before any port read. The
complete e1d audit of exactly one SQLite read scene runs first and
unchanged; only the one view whose whole binding batch and every
child current chain have passed — the one classification
``CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN``
would have been returned — reaches the full-batch publication proof,
and the complete ordered unit set is derived exclusively from that
same one independently verified read scene through the very
derivation the e1e1 selected-unit proof already consumes — never
from a persisted copied binding value, a caller-supplied publication
value, a c4c2 completion, or a ``COMMITTED`` enum. For N > 0 the
existing strict
``trader.persistence.sidecar_child_input_publication_read``
read-only private verifier is then called exactly once per derived
unit in deterministic ascending ordinal order beneath the explicit
root, with the caller's root revalidated through its own frozen
d4b2b1 private-root verification first — a platform lacking the
required no-follow descriptor/durability operations, Windows above
all, fails closed with the frozen root-store rejection before any
filesystem access — and the one additive full-batch classification
is returned only after every one of those N calls has passed. Any
unit failure is one fixed value-free rejection with no result, no
successful prefix, no partial count, and no per-unit detail; a
verified absent/empty binding batch keeps the precise
missing-registration-evidence observation, never probes the root,
and is never a vacuous full-batch pass; and a present divergent
binding fails before any filesystem access. The ordered observation
must not silently switch private-root identities between units: one
validated d4b2b1 root-record identity is pinned through the
unchanged root verification seam before the first unit and
re-observed around every per-unit verifier call — before and after
each one — and an explicit path swapped to another otherwise-valid
private root mid-batch is one fixed value-free root rejection with
no result and no prefix; the continuity requirement does not make
the sequence atomic, and filesystem state can still change between
observations and after the final read. The observation scope is
deliberately cross-storage, sequential, and non-atomic: the one
SQLite scene acquisition and the N later filesystem verifications
are separate observations across distinct storage systems — never
one atomic batch and never one simultaneous DB/filesystem state —
so the one positive classification states only that all DB facts
were derived from the same completed, validated e1d scene and that
each derived publication independently passed the unchanged
verifier during its own later read beneath the one anchored root
identity; it never proves post-read
currentness, durable cross-storage truth, scheduling, claim/lease
authority, Agent/Gateway/provider invocation, execution, success,
GREEN, or approval, and it carries only the already bounded e1d
observations plus the already bounded unit count — never a root
path, publication id, digest, ref, payload, or record, and no
selected-unit ordinal.

The one immutable redacted observation carries the closed
classification plus manifest-derived expected task count/identities
only when the manifest is strictly present and valid, and otherwise
only bounded observations of the same read view: the checkpoint head
sequence, the observed spawn-unit count, the parent status, attempt,
and lease observations, and — for the e1d child current-chain
classification and its e1e1 selected-unit and e1e2 full-batch
refinements — the already bounded e1d per-child observations, with
the e1e1 refinement carrying exactly the one additive selected unit
ordinal alone: never the root path, a publication
id, digest, ref, payload, or record. A historical or terminal parent is
reported through those observations and is never rewritten or
interpreted as successful SPAWN. The result is read-only evidence of
one completed read view only: it is not a durable registration
verdict, an exact replay resolver, a claim/lease write fence, a
policy authorization, a completion gate, a schedulability verdict, a
child success, a parent finish, or a run GREEN claim, it cannot be
handed to a writer as authorization, and a completed read view
provides no fence against a writer committing afterward.

A malformed argument — anything but an exact non-empty ``str`` — or a
port without the one read method is a typed fixed-text request
rejection raised before any port read, and the one port read preserves
the repository's typed rejection category — the unregistered
occurrence included — as a fresh fixed value-free error of the same
class with no port-supplied exception object ever propagating. Every
other port failure and every SQL/transaction uncertainty is the one
``READ_UNAVAILABLE`` fail-visible observation, and every present
corruption — malformed, inconsistent, oversized, unknown-version, or
cross-wired durable evidence, a duplicated manifest row, a checkpoint
prefix shorter than the sequence-1 prepare-intent boundary, a chain
that advanced past the manifest-acceptance boundary without its
manifest row, SPAWN checkpoint evidence linked to another manifest, an
extra or duplicate spawn unit relative to the exact manifest-derived
task set, any missing, extra, duplicate, orphan, wrong-linked,
reordered, repeated, unresolved-UNKNOWN, over-limit, or forged c4b2/
c4b3a provider row or rebuilt-inventory mismatch, or any partial,
extra, duplicate, misordered, repeated-identity, wrong-source,
cross-occurrence, cross-unit, stale-source, re-fingerprinted,
forged-binding-id, initial-snapshot-mismatch, unknown-version,
over-limit, inconsistent-timestamp, malformed, or otherwise divergent
persisted child binding row beside a verified sequence-4 pair — and,
the e1d extension, any missing child projection, cross-wired or
scrambled child scene, unanchored, gapped, re-fingerprinted,
kernel-false, noncanonical, head-drifted, or over-limit child
current chain beside a present binding row — is
the one
``CORRUPT_OR_UNSUPPORTED`` fail-visible
observation. Neither is ever downgraded to absence, and a value is
never echoed: no id, handle, ref, token, digest, payload, SQL, or
hostile exception text ever reaches an observation, error, repr, or
chained context. The e1e1 selector pair follows the same discipline:
supplying only one of the root and the ordinal — or a root or ordinal
of any other shape than the frozen explicit spellings — is the one
typed fixed-text request rejection before any port read, a selected
ordinal that resolves against the derived batch to anything but
exactly one unit is the one typed fixed request rejection after every
e1d proof has passed, and the frozen publication verifier's own typed
root/platform/publication rejection categories survive the audit
boundary as fresh fixed value-free errors of the same classes whose
distinct messages exist only as the verifier's own closed fixed
texts — never a cause, a context, or an echoed value. The e1e2
full-batch root follows that discipline unchanged: any root shape
other than the one frozen explicit spelling is the one typed
fixed-text request rejection before any port read, any per-unit
verifier failure — including one after earlier units already passed
— is that same fixed value-free rejection of the verifier's own
closed category with no result, prefix, partial count, or per-unit
detail, a validated root identity that changes between the ordered
per-unit checks is one fixed value-free root rejection, and the
full-batch entry alone converts neither a hostile port exception
nor an unexpected OS failure into an observation: each raises one
fixed typed value-free error of its stage's own category — the
audit read's unavailability class for a hostile port failure, the
publication-read rejection with its frozen conflict text for an
unexpected verification failure — with no cause, context, or
echoed value.

The read repository is strict, but the port itself is not the
repository, so before any classification leaves this composition the
frozen scene contract and the pure predecessor validators run again
over the returned scene's own values, reusing — never duplicating —
the existing c2/c3/c4b1 pure checks: the pure parent constructor and
chain validator, the pure checkpoint chain validator, the immutable
parent fingerprint recomputation, the manifest's occurrence, parent,
and sequence-1 intent binding, and every spawn-attempt record's
occurrence binding. Over the proven scene the audit then performs the
exact persisted phase-evidence validation: the sequence-2 PREPARE
COMPLETED row must carry exactly the frozen c3c three-entry mint tuple
with its manifest and work-plan pairs resolving the validated manifest
exactly; the sequence-3 SPAWN INTENT row must carry exactly the frozen
c4a five-entry mint tuple whose descriptor pair equals the descriptor
independently re-derived from the read view's own manifest through the
existing pure c4a derivation contracts — the content-addressed
comparison of the SPAWN intent evidence against the manifest-derived
expected task inventory; and the sequence-4 SPAWN COMPLETED row must
carry exactly the frozen c4c2 three-entry mint tuple whose descriptor
pair equals that same re-derived descriptor and whose sequence-3 pair
resolves the read view's own record, with its c4c1 inventory pair
compared only against the independently rebuilt complete terminal
inventory over the read view's own provider rows. Every observed spawn
unit must additionally map to exactly one distinct manifest task with
identical task, work-item, route, blind-packet, and output semantics
and identical flattening ordinals. The e1b rebuild maps every
descriptor unit of the re-derived descriptor to exactly one persisted
c4b1 request, c4b2 authorization/outcome pair, and c4b3a terminal
proof source, re-derives the per-unit terminal truth through the
unchanged c4b3b single source of truth, recomputes the per-unit proof
fingerprint and id through the unchanged c4b3b canonical builders, and
reassembles the complete c4c1 classification, canonical fingerprint
bytes, fingerprint, and derived id through the unchanged c4c1 builders
over transient stand-in values reconstructed solely from the read
scene — genuine capability-bearing c4a/c4b3b/c4c1 objects are never
constructible here and never demanded. A structurally valid but
internally false scene — a re-fingerprinted forged sequence-3/
sequence-4 evidence tuple, a forged inventory pair, or a self-
consistently re-fingerprinted divergent binding row included — or any
comparison failure over injected scene values is the
``CORRUPT_OR_UNSUPPORTED`` observation, never a proof and never a
leaked value.

The module imports only the standard library, the public pure
``trader.jobs`` values, the persistence error taxonomy, the public
pure transition and checkpoint chain validators, the read
repository's plain scene value contract, the existing pure c4a
descriptor derivation, c4b3b terminal-derivation/proof-fingerprint,
and c4c1 inventory payload/classification/id builder contracts, the
public pure d3b canonical payload encoders with their module-private
payload builders, the c4d1 specification identity derivations with
the strict spec constructor, the d4b1 canonical child-input reference
prefix, the strict actual-UTC codec helpers of the persistence
serialization contract, the deterministic binding-id derivation of
the private registration writer seam (their module-private
single-sourced payload/id builders imported exactly as the d3 family
imports its module-private pure checks), and — the e1d extension —
the existing d3c3 pure child-chain contracts: the module-private
strict initial-snapshot decoder, the exact nested scalar/class fence
with its canonical event fingerprint and transition-kernel replay,
the frozen event-head fingerprint derivation, and the plain
per-child observation value, imported unchanged exactly as the d3
family imports its module-private pure checks so no second decoder,
transition kernel, canonicalization profile, or snapshot codec ever
exists here, and — the e1e1 extension — the frozen d4b2b2b private
read-only publication verifier handoff and the staging seam's
deterministic publication-identity derivation, imported unchanged —
the same frozen handoffs the claim family imports — but **lazily, on
the first actual selected-unit or e1e2 full-batch proof and never at
module import time**, because this composition is loaded by the application package
aggregator and the frozen d4b2b2a/d4b2b2b no-package-load clauses
forbid importing ``trader.application`` — Product Control included —
from ever loading either filesystem seam, plus the d4b2b1 root-store
rejection class and its closed fixed texts (that module the
persistence package aggregator already loads), so no second verifier,
root rule, or identity codec ever exists here. The frozen
d4c1 policy
matrix and its twelve-hour UTC boundary rule are restated here — never
imported — because the d4c1 ADR forbids importing the
``trader.application`` package from ever loading the policy module.
It must not be
imported by any scheduler, Agent, Product Control, CLI, V2, or trading
module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from enum import StrEnum, auto
from types import SimpleNamespace
from typing import NoReturn, Protocol

from trader.application.sidecar_child_binding_evidence import (
    SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION,
    SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
    SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA,
    _checkpoint_payload,
    _descriptor_summary,
    _identity_payload,
    _inventory_summary,
    _mint_payload,
    _proof_summary,
    _spec_summary,
    _unit_payload,
    encode_sidecar_child_binding_envelope,
    encode_sidecar_child_input_payload,
    encode_sidecar_child_job_snapshot,
)
from trader.application.sidecar_child_chain_proof import (
    SidecarChildChainObservation,
    _bound_initial_snapshot,
    _child_scene_self_consistent,
    _derive_sidecar_child_event_head_fingerprint,
)
from trader.application.sidecar_child_input_content import (
    SIDECAR_CHILD_INPUT_REF_PREFIX,
)
from trader.application.sidecar_child_job_spec import (
    SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION,
    SIDECAR_CHILD_JOB_TYPE,
    SidecarChildJobSpec,
    _derive_idempotency_key,
    _derive_job_id,
    _derive_spec_fingerprint,
    _derive_spec_id,
)
from trader.application.sidecar_spawn_effect_proof import (
    SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION,
    SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION,
    SidecarSpawnEffectProofSource,
    SidecarSpawnEffectVerifierIdentity,
    _derive_proof_id,
    _derive_terminal_truth,
    _proof_fingerprint_payload,
)
from trader.application.sidecar_spawn_intent import (
    SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION,
    SidecarSpawnIntentDescriptor,
    SidecarSpawnUnitDescriptor,
    _canonical_dumps,
    _derive_descriptor_id,
    _derive_unit_id,
    _descriptor_fingerprint_payload_values,
    _sha256_hex,
    _unit_fingerprint_payload,
)
from trader.application.sidecar_spawn_terminal_inventory import (
    SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION,
    SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION,
    SidecarSpawnTerminalInventoryClassification,
    _derive_classification,
    _derive_inventory_id,
    _inventory_fingerprint_payload,
    _prove_inventory_relation,
)
from trader.application.sidecar_spawn_terminal_inventory import (
    _canonical_dumps as _inventory_canonical_dumps,
)
from trader.application.sidecar_spawn_terminal_inventory import (
    _sha256_hex as _inventory_sha256_hex,
)
from trader.jobs import (
    SIDECAR_CHECKPOINT_SEQUENCE,
    DomainJob,
    JobIdentity,
    JobStatus,
    JobSubjectType,
)
from trader.persistence.errors import (
    SidecarChildInputPublicationReadRejection,
    SidecarPrepareSpawnAuditReadCorruption,
    SidecarPrepareSpawnAuditReadRejection,
    SidecarPrepareSpawnAuditReadUnavailable,
)
from trader.persistence.job_events import validate_transition_chain
from trader.persistence.serialization import format_utc, parse_exact_utc
from trader.persistence.sidecar_checkpoint import (
    daily_review_sidecar_parent_fingerprint,
    validate_sidecar_checkpoint_chain,
)
from trader.persistence.sidecar_child_input_content_root_store import (
    _CONCRETE_PATH_TYPES,
    _DURABILITY_UNSUPPORTED_TEXT,
    _ROOT_CONFLICT_TEXT,
    _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    _ROOT_NAMESPACE_PENDING_TEXT,
    _ROOT_NOT_INITIALIZED_TEXT,
    _ROOT_REFUSED_TEXT,
    SidecarChildInputContentRootStoreRejection,
)
from trader.persistence.sidecar_child_registration_store import (
    _derive_binding_id,
)
from trader.persistence.sidecar_prepare_spawn_audit_read import (
    SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS,
    SidecarPrepareSpawnAuditScene,
)

#: The fixed checkpoint sequence of the one SPAWN COMPLETED boundary:
#: the exact phase-evidence validation of this cell — including the
#: independently rebuilt c4c1 terminal-inventory pair comparison, but
#: never anything downstream of it — is the one fact
#: ``SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_DOWNSTREAM_UNPROVEN``
#: reports: the inventory pair is independently verified against the
#: read view's own persisted provider facts, and downstream work stays
#: unproven.
_SPAWN_COMPLETION_SEQUENCE = 4

#: The frozen d4c1 child-envelope policy matrix, restated here because
#: the d4c1 ADR forbids importing the ``trader.application`` package
#: from ever loading the policy module — its fresh-interpreter import
#: guard proves that package boundary — so this composition restates
#: the frozen v1 values instead of importing them: the fixed policy key
#: and version, the fixed initial attempt matrix, and the fixed
#: twelve-hour UTC deadline grid. The focused e1c tests pin this
#: restatement against the policy module's own public derivation over
#: genuine sources.
_CHILD_POLICY_KEY = "daily-review-sidecar-child-envelope.v1"
_CHILD_POLICY_VERSION = 1
_CHILD_ATTEMPT_COUNT = 0
_CHILD_MAX_ATTEMPTS = 3
_CHILD_DEADLINE_GRID_HOURS = 12

_CHAIN_LAST_SEQUENCE = len(SIDECAR_CHECKPOINT_SEQUENCE)

_MALFORMED_OCCURRENCE_TEXT = (
    "the occurrence-scoped prepare/spawn evidence audit requires one "
    "exact non-empty text occurrence id"
)

_PORT_ARGUMENT_TEXT = (
    "audit_sidecar_prepare_spawn_evidence requires one port carrying "
    "the read-only durable prepare/spawn audit scene read of the "
    "isolated V3 store"
)

_PORT_REJECTED_TEXT = (
    "the read-only durable prepare/spawn audit scene read rejected the "
    "request scope through the injected port; no observation is "
    "returned"
)

#: Private sentinels marking the one port read's classified failure
#: outcome. Every fresh fixed-text error or fail-visible observation is
#: produced only after the handler has finished, so neither
#: ``__cause__`` nor ``__context__`` can carry the port-supplied
#: exception object or its text.
_PORT_REJECTED = object()
_PORT_CORRUPT = object()
_PORT_UNAVAILABLE = object()

_SCENE_INTEGRITY_TEXT = (
    "the durable prepare/spawn audit scene returned for the requested "
    "occurrence fails its frozen scene contract, parent projection, "
    "transition-chain, checkpoint-chain, immutable parent fingerprint, "
    "manifest binding, spawn-evidence manifest linkage, "
    "spawn-unit manifest membership revalidation, child registration "
    "binding batch derivation — the independently re-derived child-job "
    "specifications, policy envelope and initial scheduled snapshots, "
    "whole-batch source payload, deterministic binding identities, or "
    "one identical canonical registration timestamp disagreeing with "
    "the persisted complete binding batch — or child current-chain "
    "correlation — a child scene not paired to exactly its verified "
    "binding row, a binding snapshot that does not strictly decode as "
    "the exact initial scheduled DomainJob, an unanchored, gapped, "
    "re-fingerprinted, kernel-false, noncanonical, impostor-bearing, "
    "or head-drifted child event chain, or an empty child ledger "
    "beside a drifted current projection; internally "
    "inconsistent scene data never becomes an audit observation"
)


class SidecarPrepareSpawnAuditClassification(StrEnum):
    """The closed classification vocabulary of the one audit result.

    Deliberately smaller than the #260 reconciliation vocabulary: no
    claim about expected judge transcripts, artifacts, deliveries,
    completeness across occurrences, alert routing, or any action
    following an anomaly. No member is ever GREEN, complete,
    successful, or permission to continue work. ``MISSING_PLAN`` covers
    the two genuine manifest-absence shapes — the valid sequence-1
    prefix and, per the Codex scope correction, the valid empty
    checkpoint prefix of a registered occurrence whose PREPARE has not
    yet emitted its sequence-1 intent — and reports only that no plan
    was found, with expected tasks unknown either way. The SPAWN-positive
    vocabulary states exactly that the persisted sequence-4 boundary
    record is provably bound to the validated manifest through the
    re-derived c4a spawn descriptor **and** that its c4c1
    terminal-inventory pair — classification, canonical fingerprint
    bytes, fingerprint, and derived id — was independently rebuilt from
    the same read view's own persisted c4b1/c4b2/c4b3a provider rows
    through the unchanged c4b3b/c4c1 derivation contracts and equals
    the sequence-4-carried pair. The e1b member preserved that one
    combined statement; from V3-04V3e1c the verified sequence-4 view is
    emitted only through its two refinements — the inventory pair is
    verified **and** the occurrence has no child binding rows
    (``..._CHILD_BATCH_ABSENT_DOWNSTREAM_UNPROVEN``, the precise
    missing-registration-evidence observation that never claims a
    registration call was or was not attempted), or the inventory pair
    is verified **and** the complete unique binding batch exactly
    equals the batch independently re-derived from the same read
    view's validated manifest, checkpoint chain, provider facts,
    verified inventory pair, and immutable parent snapshot
    (``..._CHILD_BATCH_VERIFIED_DOWNSTREAM_UNPROVEN``, which proves
    registration/binding structure only). Either way all downstream
    work — child currency, claim, start, execution, accepted outputs,
    delivery, run completeness, parent completion — stays unproven.
    From V3-04V3e1d the verified-batch view is emitted only through
    its own child current-chain refinement
    ``CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN``:
    beyond the exactly re-derived and compared complete batch, every
    referenced child's current projection and complete bounded event
    ledger — read in the same one SQLite snapshot — proved
    structurally valid and anchored at its binding's exact initial
    ``SCHEDULED`` snapshot through the unchanged d3c3 pure contracts.
    That observation carries only bounded per-child observations of
    that one read view (current status, attempt count, lease pair,
    transition-event count, and the frozen d3c3 event-head
    fingerprint) and states exactly one structural fact: no child
    currentness after the commit, schedulability, claim/lease
    authority, Agent invocation, provider activity, output validity
    or acceptance, delivery, child success, or parent completion is
    proven, and no field of it is ever success, complete, or GREEN.
    From V3-04V3e1e1 the all-chains-positive view is refined once
    more, only when the explicit opt-in selector pair — one isolated
    child-input content-root path together with one exact built-in
    positive unit ordinal — is supplied:
    ``SELECTED_UNIT_DURABLE_PUBLICATION_CHAIN_VERIFIED_READ_ONLY_
    CROSS_STORAGE_NON_ATOMIC`` states exactly that the complete e1d
    facts and chains passed inside one completed SQLite read view and
    that the selected unit's freshly derived canonical bytes,
    ownership intent, durable commit record, target inode, and
    protocol-temporary absence independently passed the unchanged
    frozen d4b2b2b read verifier beneath the explicit root during the
    later filesystem check. The scope is deliberately
    **cross-storage and non-atomic**: SQLite and the filesystem are
    different storage systems, the verification is SQLite-snapshot
    first and POSIX-filesystem second, and no simultaneous DB/FS
    state, publication currentness after either observation,
    schedulability, claim, lease, execution, child success, or GREEN
    is ever claimed. It carries only the already bounded e1d
    per-child observations plus the selected unit ordinal — never a
    root path, publication id, digest, ref, payload, or record — and
    no field of it is ever success, complete, or GREEN. From
    V3-04V3e1e2 the same all-chains-positive view is refined once
    more, only through the separate explicit full-batch entry point
    carrying one explicit isolated child-input content-root path and
    no unit ordinal:
    ``FULL_BATCH_DURABLE_PUBLICATION_CHAINS_VERIFIED_READ_ONLY_
    CROSS_STORAGE_NON_ATOMIC`` states exactly that the complete e1d
    facts and chains passed inside one completed SQLite read view and
    that **every** unit of the full ordered set freshly derived from
    that same scene — in deterministic ascending ordinal order, for
    N > 0 — independently passed the unchanged frozen d4b2b2b read
    verifier beneath the explicit root during the later filesystem
    reads. The scope is deliberately **cross-storage, sequential,
    and non-atomic**: the one SQLite scene acquisition and the N
    later filesystem verifications are separate observations across
    distinct storage systems, never one atomic batch and never one
    simultaneous DB/FS state, so no post-read currentness,
    schedulability, claim, lease, execution, child success, or GREEN
    is ever claimed. It carries only the already bounded e1d
    per-child observations — whose count is the already bounded unit
    count — and no selected-unit ordinal, root path, publication id,
    digest, ref, payload, or record, and no field of it is ever
    success, complete, or GREEN.
    """

    MISSING_PLAN = auto()
    EXPECTED_SPAWN_MISSING = auto()
    SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_DOWNSTREAM_UNPROVEN = (
        auto()
    )
    SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_ABSENT_DOWNSTREAM_UNPROVEN = (
        auto()
    )
    SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_VERIFIED_DOWNSTREAM_UNPROVEN = (  # noqa: E501
        auto()
    )
    CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN = (
        auto()
    )
    SELECTED_UNIT_DURABLE_PUBLICATION_CHAIN_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC = (  # noqa: E501
        auto()
    )
    FULL_BATCH_DURABLE_PUBLICATION_CHAINS_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC = (  # noqa: E501
        auto()
    )
    ZERO_EXPECTED_TASKS = auto()
    READ_UNAVAILABLE = auto()
    CORRUPT_OR_UNSUPPORTED = auto()


#: The e1c absent-batch refinement of the SPAWN-positive vocabulary:
#: the sequence-4 terminal inventory pair is independently verified
#: and the occurrence carries no child binding rows.
_CHILD_BATCH_ABSENT_CLASSIFICATION = (
    SidecarPrepareSpawnAuditClassification
    .SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_ABSENT_DOWNSTREAM_UNPROVEN
)

#: The e1c verified-batch refinement of the SPAWN-positive vocabulary:
#: the sequence-4 terminal inventory pair is independently verified
#: and the complete unique binding batch exactly equals the
#: independently re-derived expected batch.
_CHILD_BATCH_VERIFIED_CLASSIFICATION = (
    SidecarPrepareSpawnAuditClassification
    .SPAWN_COMPLETION_INVENTORY_PAIR_VERIFIED_CHILD_BATCH_VERIFIED_DOWNSTREAM_UNPROVEN
)

#: The e1d child current-chain refinement of the verified-batch view:
#: the complete batch has been exactly re-derived and compared, and
#: every referenced child's current projection and complete bounded
#: event ledger of the same one read view proved structurally valid
#: and anchored at its binding's exact initial ``SCHEDULED``
#: snapshot. The one positive classification the e1d audit emits; it
#: carries only bounded per-child observations of that one completed
#: snapshot and no success, complete, or GREEN field.
_CHILD_CHAINS_VALID_CLASSIFICATION = (
    SidecarPrepareSpawnAuditClassification
    .CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN
)

#: The e1e1 selected-unit durable-publication-chain refinement of the
#: all-chains-positive view: read-only, cross-storage, non-atomic.
#: Emitted only when the opt-in root/ordinal pair was supplied, the
#: complete e1d proofs all passed inside the one SQLite read scene,
#: the requested ordinal resolved to exactly one freshly derived
#: expected batch unit, and the unchanged frozen d4b2b2b verifier
#: independently proved that one unit's complete committed record
#: chain beneath the explicit root during the later filesystem check.
_SELECTED_UNIT_PUBLICATION_CLASSIFICATION = (
    SidecarPrepareSpawnAuditClassification.SELECTED_UNIT_DURABLE_PUBLICATION_CHAIN_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC  # noqa: E501
)

#: The e1e2 full-batch durable-publication-chains refinement of the
#: all-chains-positive view: read-only, cross-storage, sequential, and
#: non-atomic. Emitted only by the separate explicit full-batch entry
#: point when the complete e1d proofs all passed inside the one SQLite
#: read scene, the full ordered unit set was derived exclusively from
#: that same one verified scene, and the unchanged frozen d4b2b2b
#: verifier independently proved every unit's complete committed record
#: chain beneath the explicit root in deterministic ascending ordinal
#: order — the one fixed full-batch classification, returned only
#: after all N > 0 calls have passed.
_FULL_BATCH_PUBLICATION_CLASSIFICATION = (
    SidecarPrepareSpawnAuditClassification.FULL_BATCH_DURABLE_PUBLICATION_CHAINS_VERIFIED_READ_ONLY_CROSS_STORAGE_NON_ATOMIC  # noqa: E501
)

#: The closed whitelist of the frozen d4b2b1 root-store's own fixed
#: value-free rejection texts, for the re-raise discipline over the
#: root/platform rejection category the publication verifier
#: propagates from its private-root revalidation. The root-store
#: module is already loaded by the persistence package aggregator, so
#: its texts and the root-path spelling set are imported at module
#: level without ever loading a filesystem seam.
_ROOT_STORE_FAILURE_TEXTS = frozenset(
    {
        _ROOT_REFUSED_TEXT,
        _DURABILITY_UNSUPPORTED_TEXT,
        _ROOT_NOT_INITIALIZED_TEXT,
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
        _ROOT_NAMESPACE_PENDING_TEXT,
        _ROOT_CONFLICT_TEXT,
    }
)

_SELECTOR_PAIR_TEXT = (
    "the opt-in selected-unit child-input publication proof of the "
    "occurrence-scoped prepare/spawn evidence audit requires exactly "
    "one explicit child-input content-root path together with one "
    "exact built-in positive integer unit ordinal; supplying only "
    "one of the two, or any other selector shape, is refused"
)

_SELECTED_UNIT_RESOLUTION_TEXT = (
    "the requested selected unit ordinal does not resolve to exactly "
    "one unit of the freshly re-derived expected child binding batch "
    "of the same one verified read view; no publication proof is "
    "returned and the filesystem root is never probed"
)

_FULL_BATCH_ROOT_TEXT = (
    "the opt-in full-batch child-input publication proof of the "
    "occurrence-scoped prepare/spawn evidence audit requires exactly "
    "one explicit child-input content-root path; any other selector "
    "shape is refused"
)

#: The e1e2 root-identity continuity rejection: the explicit root's
#: validated d4b2b1 record identity changed between the ordered
#: per-unit verifications — a path swapped to another otherwise-valid
#: private root mid-batch — so the one ordered observation refuses to
#: continue across two private-root identities and returns no batch
#: result. Fixed, value-free, and never carrying a path or identity.
_FULL_BATCH_ROOT_SWAP_TEXT = (
    "the explicit child-input content root of the full-batch "
    "child-input publication proof changed its validated identity "
    "between the ordered per-unit verifications; the one ordered "
    "observation refuses to continue and no batch result is returned"
)

#: The e1e2 hostile-read rejection: an uncategorized exception the
#: port raised where only the repository's ordinary typed categories
#: — rejection, corruption, or unavailability — may appear. The e1d
#: and e1e1 entries keep characterizing it as the READ_UNAVAILABLE
#: observation; only the full-batch entry refuses to mint any
#: observation from a hostile failure and raises this fixed typed
#: value-free error instead.
_FULL_BATCH_HOSTILE_READ_TEXT = (
    "the full-batch child-input publication proof accepts only the "
    "ordinary typed failure categories of the one prepare/spawn "
    "audit scene read; an uncategorized hostile port failure raises "
    "this fixed error and no observation is returned"
)


@dataclass(frozen=True, slots=True, repr=False)
class SidecarPrepareSpawnAuditObservation:
    """One immutable redacted observation of one completed read view.

    Carries the audited occurrence id, the one closed classification,
    the manifest-derived expected task count and ordered task ids —
    only when the manifest is strictly present and valid — the
    bounded checkpoint-head, spawn-unit, and parent observations of
    the same read view, and — only for the e1d child current-chain
    classification and its e1e1 selected-unit and e1e2 full-batch
    refinements — one
    bounded per-child observation per verified binding ordinal,
    reusing the existing d3c3 plain observation value unchanged
    (current status, attempt count, lease pair, transition-event
    count, and the frozen event-head fingerprint of that one read
    view). The e1e1 selected-unit classification carries exactly one
    additive scalar — the selected unit ordinal alone — and nothing
    else beyond those already bounded e1d observations, while the
    e1e2 full-batch classification adds no scalar at all: it carries
    exactly those already bounded e1d observations, whose count is
    the already bounded unit count — never the
    root path, a publication id, digest, ref, payload, or record, and
    never a claim that the SQLite snapshot and the later filesystem
    checks shared one instant or that publication stayed current. The
    container is immutable with a fixed redacted repr. It is
    **UNTRUSTED read-view evidence only**: never a completion gate, a
    GREEN or success claim, an authorization to continue work, a
    writer or capability, and never a durable registration or replay
    verdict. Constructing one directly is a pure shape fence only; a
    self-consistent value proves nothing about any durable store.
    """

    occurrence_id: str
    classification: SidecarPrepareSpawnAuditClassification
    checkpoint_head_sequence: int | None
    expected_task_count: int | None
    expected_task_ids: tuple[str, ...] | None
    observed_spawn_unit_count: int | None
    parent_status: JobStatus | None
    parent_attempt_count: int | None
    parent_lease_owner: str | None
    parent_lease_until: datetime | None
    child_chains: tuple[SidecarChildChainObservation, ...] | None = None
    selected_unit_ordinal: int | None = None

    _REPR_TEXT = "<sidecar prepare/spawn evidence audit observation>"

    def __post_init__(self) -> None:
        if type(self.occurrence_id) is not str or not self.occurrence_id.strip():
            raise ValueError("malformed audit observation")
        if (
            type(self.classification)
            is not SidecarPrepareSpawnAuditClassification
        ):
            raise ValueError("malformed audit observation")
        fail_visible = self.classification in (
            SidecarPrepareSpawnAuditClassification.READ_UNAVAILABLE,
            SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
        )
        if fail_visible:
            # The two fail-visible classifications carry the scope and
            # the classification only: no observation field of an
            # unproven or unread view may present itself as evidence.
            for value in (
                self.checkpoint_head_sequence,
                self.expected_task_count,
                self.expected_task_ids,
                self.observed_spawn_unit_count,
                self.parent_status,
                self.parent_attempt_count,
                self.parent_lease_owner,
                self.parent_lease_until,
                self.child_chains,
                self.selected_unit_ordinal,
            ):
                if value is not None:
                    raise ValueError("malformed audit observation")
            return
        if (
            type(self.checkpoint_head_sequence) is not int
            or not 0 <= self.checkpoint_head_sequence <= _CHAIN_LAST_SEQUENCE
        ):
            raise ValueError("malformed audit observation")
        if self.checkpoint_head_sequence == 0 and (
            self.classification
            is not SidecarPrepareSpawnAuditClassification.MISSING_PLAN
        ):
            # The checkpoint head 0 is the Codex scope correction's one
            # valid empty-prefix shape and reports only that no plan
            # was found; every derived classification presupposes a
            # reached boundary.
            raise ValueError("malformed audit observation")
        if (self.expected_task_count is None) != (self.expected_task_ids is None):
            raise ValueError("malformed audit observation")
        if self.expected_task_ids is not None:
            if (
                type(self.expected_task_ids) is not tuple
                or type(self.expected_task_count) is not int
                or self.expected_task_count < 0
                or self.expected_task_count != len(self.expected_task_ids)
            ):
                raise ValueError("malformed audit observation")
            for task_id in self.expected_task_ids:
                if type(task_id) is not str or not task_id:
                    raise ValueError("malformed audit observation")
        elif (
            self.classification
            is not SidecarPrepareSpawnAuditClassification.MISSING_PLAN
        ):
            # Every content classification but MISSING_PLAN is derived
            # from a strictly present and valid manifest.
            raise ValueError("malformed audit observation")
        if (
            type(self.observed_spawn_unit_count) is not int
            or not (
                0
                <= self.observed_spawn_unit_count
                <= SIDECAR_PREPARE_SPAWN_AUDIT_MAX_SPAWN_UNITS
            )
        ):
            raise ValueError("malformed audit observation")
        if type(self.parent_status) is not JobStatus:
            raise ValueError("malformed audit observation")
        if (
            type(self.parent_attempt_count) is not int
            or self.parent_attempt_count < 0
        ):
            raise ValueError("malformed audit observation")
        if (self.parent_lease_owner is None) != (self.parent_lease_until is None):
            raise ValueError("malformed audit observation")
        if self.parent_lease_owner is not None and (
            type(self.parent_lease_owner) is not str
            or not self.parent_lease_owner.strip()
        ):
            raise ValueError("malformed audit observation")
        if self.parent_lease_until is not None and (
            type(self.parent_lease_until) is not datetime
            or type(self.parent_lease_until.tzinfo) is not timezone
            or self.parent_lease_until.utcoffset() != timedelta(0)
        ):
            raise ValueError("malformed audit observation")
        if self.classification in (
            _CHILD_CHAINS_VALID_CLASSIFICATION,
            _SELECTED_UNIT_PUBLICATION_CLASSIFICATION,
            _FULL_BATCH_PUBLICATION_CLASSIFICATION,
        ):
            # The one e1d positive classification and its e1e1
            # selected-unit and e1e2 full-batch refinements carry
            # exactly one bounded
            # per-child observation per verified binding ordinal —
            # the plain d3c3 observation value, in canonical ordinal
            # order, one per expected task — and nothing else may
            # carry child observations.
            if (
                type(self.child_chains) is not tuple
                or not self.child_chains
                or self.expected_task_count != len(self.child_chains)
            ):
                raise ValueError("malformed audit observation")
            for index, observation in enumerate(self.child_chains, start=1):
                if (
                    type(observation) is not SidecarChildChainObservation
                    or observation.unit_ordinal != index
                ):
                    raise ValueError("malformed audit observation")
            if self.classification is _SELECTED_UNIT_PUBLICATION_CLASSIFICATION:
                # The e1e1 refinement adds exactly one scalar: the
                # selected built-in positive unit ordinal of one of
                # the carried verified child observations — never a
                # root path, publication id, digest, ref, or payload.
                if type(
                    self.selected_unit_ordinal
                ) is not int or not 1 <= self.selected_unit_ordinal <= len(
                    self.child_chains
                ):
                    raise ValueError("malformed audit observation")
            elif self.selected_unit_ordinal is not None:
                raise ValueError("malformed audit observation")
        elif self.child_chains is not None or self.selected_unit_ordinal is not None:
            raise ValueError("malformed audit observation")

    def __repr__(self) -> str:
        return self._REPR_TEXT


class SidecarPrepareSpawnAuditPort(Protocol):
    """The one-method read-only port over the repository seam.

    Structurally satisfied by the isolated V3 store's read-only
    durable prepare/spawn audit scene repository factory. The protocol
    deliberately carries no parent, manifest, checkpoint, spawn-unit,
    or expected-count input and no write, claim, or dispatch method:
    the occurrence id scopes the read and nothing else.
    """

    def read_durable_prepare_spawn_audit_scene(
        self, occurrence_id: str
    ) -> SidecarPrepareSpawnAuditScene:
        """Return the occurrence's strictly decoded audit scene."""
        ...


def audit_sidecar_prepare_spawn_evidence(
    port: SidecarPrepareSpawnAuditPort,
    occurrence_id: str,
    publication_root: object = None,
    selected_unit_ordinal: object = None,
) -> SidecarPrepareSpawnAuditObservation:
    """Audit one occurrence's durable PREPARE/SPAWN evidence read-only.

    A malformed argument — anything but an exact non-empty ``str`` —
    rejects as the typed fixed-text request rejection before any port
    interaction. The composition then performs exactly one repository
    read strictly by the caller's occurrence id: the read's typed
    rejection category survives as a fresh fixed value-free error of
    the same class, the read's typed corruption becomes the
    ``CORRUPT_OR_UNSUPPORTED`` fail-visible observation, and every
    other port failure — unexpected persistence subclasses and any
    callable that raises anything — is the ``READ_UNAVAILABLE``
    fail-visible observation, all with cause and context suppressed.
    Over a returned scene the frozen scene contract and the pure
    predecessor validators run again over the scene's own values, then
    the audit's own closed comparisons classify the view; every
    comparison failure over injected scene values is the
    ``CORRUPT_OR_UNSUPPORTED`` observation. Expected work is derived
    exclusively from the validated manifest's ordered work items and
    tasks: no caller expected count is accepted or consulted, no
    ``c4c2`` completion, parent status, process exit, or empty
    collection ever supplies expected work, and the empty task set is
    reported as ``ZERO_EXPECTED_TASKS`` — an observation, never a
    success. Nothing is created, written, claimed, scheduled,
    replayed, dispatched, or authorized; no capability is returned.

    The V3-04V3e1e1 opt-in selected-unit publication proof is a pair
    of arguments, never one without the other: one explicit
    child-input content-root path — an exact non-empty ``str`` or one
    concrete ``pathlib`` flavor, exactly the spellings the frozen
    d4b2b1 root seam itself accepts — and one exact built-in positive
    integer unit ordinal. Both are **selectors only**: no caller
    byte, digest, ref, publication id, binding row, completion
    object, or verifier override is ever accepted, and the pair is
    fenced before any port read. The complete e1d audit runs first
    and unchanged; only a view whose every e1d proof passed — the one
    classification ``CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_
    DOWNSTREAM_UNPROVEN`` would have been returned — reaches the
    ordinal resolution against the freshly re-derived expected batch
    of that same one read scene, and only an ordinal selecting
    exactly one derived unit proceeds to the one unchanged
    d4b2b2b verifier call beneath the caller's root. Every other
    e1d classification — the verified empty/absent binding batch
    included — is returned unchanged and never probes the root; the
    verifier's own typed root/platform/publication rejection
    categories survive as fresh fixed value-free errors of the same
    classes; and the one additive positive classification is
    read-only, cross-storage, and non-atomic: it states one completed
    SQLite snapshot fact plus one later independent filesystem fact,
    never one simultaneous DB/FS state, never currentness, and never
    any schedulable, claimable, executable, successful, or GREEN
    claim.
    """
    if type(occurrence_id) is not str or not occurrence_id.strip():
        raise SidecarPrepareSpawnAuditReadRejection(
            _MALFORMED_OCCURRENCE_TEXT
        ) from None
    # The opt-in e1e1 selector fence runs before any port
    # interaction: the pair arrives together or not at all, and each
    # member carries exactly its frozen explicit spelling. The root
    # spelling is validated for type only here — every path semantic
    # (absolute, plain final component, the conservative
    # production-data refusal, and the platform descriptor-durability
    # gate that fails Windows closed) stays inside the frozen d4b2b1
    # root seam the verifier itself revalidates.
    publication_request: tuple[object, int] | None = None
    if (publication_root is None) != (selected_unit_ordinal is None):
        raise SidecarPrepareSpawnAuditReadRejection(_SELECTOR_PAIR_TEXT) from None
    if publication_root is not None:
        root_is_spelling = (
            type(publication_root) is str and bool(publication_root.strip())
        ) or type(publication_root) in _CONCRETE_PATH_TYPES
        if (
            not root_is_spelling
            or type(selected_unit_ordinal) is not int
            or selected_unit_ordinal < 1
        ):
            raise SidecarPrepareSpawnAuditReadRejection(_SELECTOR_PAIR_TEXT) from None
        publication_request = (publication_root, selected_unit_ordinal)
    scene, observation, verified_batch = _read_one_audit_view(
        port, occurrence_id
    )
    if publication_request is None:
        return observation
    if verified_batch is None:
        # Every classification but the e1d all-chains positive keeps
        # its original e1d result unchanged: the selected-unit
        # publication proof runs only over the one view whose whole
        # batch and every child chain have already passed, so a
        # missing plan, a missing SPAWN boundary, a zero-task plan, a
        # verified empty/absent binding batch, an unreadable view, or
        # any corruption returns as-is and never probes the
        # filesystem root — an absent batch is the precise
        # missing-registration-evidence observation, never a file
        # conflict.
        return observation
    return _verify_selected_unit_publication(
        scene,
        occurrence_id,
        observation,
        verified_batch,
        publication_request,
    )


def audit_sidecar_prepare_spawn_evidence_full_batch(
    port: SidecarPrepareSpawnAuditPort,
    occurrence_id: str,
    publication_root: object,
) -> SidecarPrepareSpawnAuditObservation:
    """Audit every unit's durable child-input publication, read-only.

    The V3-04V3e1e2 separate explicit full-batch opt-in entry point —
    a distinct name, never a selector mode of the e1e1 root-only
    selected-unit API above: it takes the existing occurrence
    selector plus exactly one explicit child-input content-root path
    — an exact non-empty ``str`` or one concrete ``pathlib`` flavor,
    exactly the spellings the frozen d4b2b1 root seam itself accepts
    — and nothing else, so a malformed argument or a root of any
    other shape is the typed fixed-text request rejection raised
    before any port interaction. The complete e1d audit of exactly
    one repository read runs first and unchanged; only the one view
    whose every e1d proof passed — the one classification
    ``CHILD_CURRENT_CHAINS_STRUCTURALLY_VALID_DOWNSTREAM_UNPROVEN``
    would have been returned — reaches the full-batch publication
    proof, whose complete ordered unit set is derived exclusively
    from that same one read scene. For N > 0 the unchanged frozen
    d4b2b2b verifier is then called exactly once per derived unit in
    deterministic ascending ordinal order beneath the caller's root,
    and the one additive full-batch classification — read-only,
    cross-storage, sequential, and non-atomic — is returned only
    after every one of those N calls has passed: it states one
    completed SQLite snapshot fact plus N later independent
    filesystem facts, never one simultaneous DB/FS state, never one
    atomic batch, never currentness, and never any schedulable,
    claimable, executable, successful, or GREEN claim.

    Every other e1d classification — the verified empty/absent
    binding batch included — is returned unchanged and never probes
    the root: an absent batch keeps the precise
    missing-registration-evidence observation and is never a
    vacuous full-batch pass. One validated d4b2b1 root identity is
    pinned before the first unit and re-observed around every
    per-unit verifier call, so a path swapped to another
    otherwise-valid private root between units is one fixed
    value-free root rejection with no result and no prefix — a
    continuity requirement that does not make the sequence atomic.
    Any per-unit verifier failure — including one after earlier
    units already passed — is one fixed value-free rejection of the
    verifier's own typed category with no result, no successful
    prefix, no partial count, and no per-unit detail. This entry
    point alone also refuses to mint an observation from a hostile
    failure: an uncategorized port exception raises one fixed typed
    value-free unavailability error, and an unexpected OS-level
    failure during the ordered proof raises one fixed typed
    value-free error of the publication-read category — never a
    cause, a context, or an echoed value.
    """
    if type(occurrence_id) is not str or not occurrence_id.strip():
        raise SidecarPrepareSpawnAuditReadRejection(
            _MALFORMED_OCCURRENCE_TEXT
        ) from None
    # The full-batch root fence runs before any port interaction: the
    # explicit opt-in is the root alone — never a unit ordinal, byte,
    # digest, ref, publication id, binding record, completion object,
    # or verifier override — and it carries exactly the frozen
    # explicit spelling. The root spelling is validated for type only
    # here; every path semantic — absolute, plain final component, the
    # conservative production-data refusal, and the platform
    # descriptor-durability gate that fails Windows closed — stays
    # inside the frozen d4b2b1 root seam the verifier itself
    # revalidates.
    root_is_spelling = (
        type(publication_root) is str and bool(publication_root.strip())
    ) or type(publication_root) in _CONCRETE_PATH_TYPES
    if not root_is_spelling:
        raise SidecarPrepareSpawnAuditReadRejection(
            _FULL_BATCH_ROOT_TEXT
        ) from None
    scene, observation, verified_batch = _read_one_audit_view(
        port, occurrence_id, hostile_read_is_error=True
    )
    if verified_batch is None:
        # Every classification but the e1d all-chains positive keeps
        # its original e1d result unchanged: the full-batch
        # publication proof runs only over the one view whose whole
        # batch and every child chain have already passed, so a
        # missing plan, a missing SPAWN boundary, a zero-task plan, a
        # verified empty/absent binding batch, an unreadable view, or
        # any corruption returns as-is and never probes the
        # filesystem root — an absent or empty batch is never a
        # vacuous full-batch pass and never a file conflict.
        return observation
    return _verify_full_batch_publications(
        scene,
        occurrence_id,
        observation,
        verified_batch,
        publication_root,
    )


# -- the one shared read-and-audit prologue -----------------------------------


def _read_one_audit_view(
    port: SidecarPrepareSpawnAuditPort,
    occurrence_id: str,
    *,
    hostile_read_is_error: bool = False,
) -> tuple[
    SidecarPrepareSpawnAuditScene | None,
    SidecarPrepareSpawnAuditObservation,
    tuple | None,
]:
    """Resolve the port, perform the one read, audit the one view.

    The single shared prologue of both audit entry points — the e1a
    port resolution, the exactly-one repository read with its typed
    category mapping, the scene type fence, and the fenced audit —
    extracted verbatim so the e1e2 full-batch entry point performs
    the identical one-read e1d audit the e1e1 selected-unit entry
    point performs, with no second reader, mapping, or audit.
    Returns the audited scene (``None`` on every fail-visible path
    where no scene was audited), the one observation, and the freshly
    re-derived expected batch — present only beside the e1d
    all-chains positive observation, the single derived-fact source
    both publication proofs may ever consume.

    The repository's ordinary typed categories — rejection, corruption,
    and unavailability — keep their established mappings for both
    entry points. Anything else escaping the port is hostile: the
    e1d/e1e1 entries keep characterizing it as the ``READ_UNAVAILABLE``
    fail-visible observation exactly as before, while the full-batch
    entry — and only it, through ``hostile_read_is_error`` — refuses
    to mint any observation from a hostile failure and raises one
    fixed typed value-free error after the handler has finished.
    """

    reader = None
    try:
        candidate = getattr(port, "read_durable_prepare_spawn_audit_scene", None)
        if callable(candidate):
            reader = candidate
    except Exception:
        reader = None
    if reader is None:
        # Raised after the handler: no hostile property error survives
        # as a hidden cause or context, and the typed fixed-text
        # request rejection carries no value and performs no port I/O.
        raise SidecarPrepareSpawnAuditReadRejection(
            _PORT_ARGUMENT_TEXT
        ) from None
    # Exactly one repository read. The read's typed rejection,
    # corruption, and unavailable **categories** survive, but the
    # injected port — unlike the repository — can construct those
    # classes over arbitrary value-bearing text, so no port-supplied
    # exception object ever propagates and neither a cause nor a
    # context can carry the port-supplied exception or its text.
    outcome: object = None
    hostile = False
    try:
        scene = reader(occurrence_id)
    except SidecarPrepareSpawnAuditReadRejection:
        outcome = _PORT_REJECTED
    except SidecarPrepareSpawnAuditReadCorruption:
        outcome = _PORT_CORRUPT
    except SidecarPrepareSpawnAuditReadUnavailable:
        # The repository's ordinary decoded unavailability category —
        # every SQL/transaction uncertainty its transaction shell
        # already classified — keeps the READ_UNAVAILABLE observation
        # for both entry points.
        outcome = _PORT_UNAVAILABLE
    except Exception:
        # Anything else escaping a port is hostile by construction:
        # the real repository converts every non-typed failure to its
        # typed unavailability before the boundary. Only the full-batch
        # entry refuses to characterize a hostile failure as an
        # observation; the flag keeps the e1d/e1e1 mapping unchanged.
        if hostile_read_is_error:
            hostile = True
        else:
            outcome = _PORT_UNAVAILABLE
    if hostile:
        # Raised after the handler: no hostile exception object or
        # text survives as a cause, context, or value.
        raise SidecarPrepareSpawnAuditReadUnavailable(
            _FULL_BATCH_HOSTILE_READ_TEXT
        ) from None
    if outcome is _PORT_REJECTED:
        raise SidecarPrepareSpawnAuditReadRejection(
            _PORT_REJECTED_TEXT
        ) from None
    if outcome is _PORT_CORRUPT:
        return (
            None,
            _fail_visible(
                occurrence_id,
                SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
            ),
            None,
        )
    if outcome is _PORT_UNAVAILABLE:
        return (
            None,
            _fail_visible(
                occurrence_id,
                SidecarPrepareSpawnAuditClassification.READ_UNAVAILABLE,
            ),
            None,
        )
    if type(scene) is not SidecarPrepareSpawnAuditScene:
        return (
            None,
            _fail_visible(
                occurrence_id,
                SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
            ),
            None,
        )
    # Every comparison over the returned scene then runs under one
    # fence so no hostile property or comparison error can ever leak
    # as a cause, context, or value-bearing failure. The fenced audit
    # also hands back the freshly re-derived expected batch — but
    # only for the one view whose complete binding batch and every
    # child current chain have already passed, so the e1e1
    # selected-unit and e1e2 full-batch publication steps can derive
    # every verifier argument anew from that same one independently
    # verified read scene and never from a persisted copied binding
    # value.
    try:
        audit_result = _audit(scene)
    except Exception:
        return (
            None,
            _fail_visible(
                occurrence_id,
                SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
            ),
            None,
        )
    observation, verified_batch = audit_result
    return scene, observation, verified_batch


# -- the e1e1 selected-unit publication proof ---------------------------------


def _verify_selected_unit_publication(
    scene: SidecarPrepareSpawnAuditScene,
    occurrence_id: str,
    observation: SidecarPrepareSpawnAuditObservation,
    verified_batch: tuple,
    publication_request: tuple,
) -> SidecarPrepareSpawnAuditObservation:
    """Prove one selected unit's durable publication chain, read-only.

    Runs only after the complete e1d audit of the one read scene has
    passed — the caller hands over the freshly re-derived expected
    batch of that same scene, never a persisted binding row, a caller
    byte, a stored ``COMMITTED`` disposition, or a c4c2 completion
    object. The requested ordinal must select exactly one derived
    unit; anything else is the one typed fixed request rejection and
    the filesystem root is never probed. Over the selected row every
    d4b2b2b verifier argument is derived anew — the canonical d3b
    child-input bytes, their digest and canonical reference, the
    whole-batch source-payload digest, the unit ordinal, and the
    deterministic d4b2b1 publication identity recomputed through the
    unchanged identity helper — and the existing strict read verifier
    is called exactly once, unchanged, with the caller's root: its
    own frozen d4b2b1 private-root revalidation runs first and fails
    every platform lacking the required no-follow descriptor/
    durability operations — Windows above all — closed before any
    filesystem access. The verifier's typed root/platform/publication
    rejection categories survive as fresh fixed value-free errors of
    the same classes, every distinct message kept only when it is
    exactly one of the verifier's own closed frozen texts, and the
    one additive positive classification is returned only after the
    complete passed proof: cross-storage and non-atomic by
    construction — the SQLite snapshot completed first, the pinned
    filesystem descriptors verified second — and never a claim of
    one simultaneous DB/FS state, currentness, schedulability,
    claimability, execution, child success, or GREEN.
    """

    root, unit_ordinal = publication_request
    selected = [row for row in verified_batch if row["unit_ordinal"] == unit_ordinal]
    if len(selected) != 1:
        # A missing, duplicate, or out-of-range selection is the one
        # typed fixed request rejection — raised here in normal flow,
        # only after every e1d proof of the view has passed, never a
        # partial positive — and nothing was derived from any
        # persisted copied binding value.
        raise SidecarPrepareSpawnAuditReadRejection(
            _SELECTED_UNIT_RESOLUTION_TEXT
        ) from None
    row = selected[0]
    # The two frozen filesystem seams are imported here, on the first
    # actual selected-unit proof, never at module import time: the
    # frozen d4b2b2a/d4b2b2b no-package-load clauses — proven by their
    # fresh-interpreter import guards — forbid importing the
    # application package (Product Control included) from ever loading
    # the staging or publication modules, and this composition is a
    # package-loaded module. The names are exactly the unchanged
    # frozen handoffs; no copied protocol exists here.
    import trader.persistence.sidecar_child_input_publication_read as read_seam
    import trader.persistence.sidecar_child_input_staging_store as staging_seam

    publication_failure: BaseException | None = None
    unexpected = False
    try:
        publication_id = staging_seam._derive_publication_id(
            row["source_payload_sha256"],
            unit_ordinal,
            row["child_input_payload_sha256"],
        )
        read_seam._verify_private_sidecar_child_input_publication(
            root,
            row["child_input_payload"],
            row["child_input_payload_sha256"],
            publication_id,
            row["source_payload_sha256"],
            unit_ordinal,
            row["child_input_ref"],
        )
    except SidecarChildInputPublicationReadRejection as typed:
        publication_failure = _fresh_publication_read_failure(typed)
    except SidecarChildInputContentRootStoreRejection as typed:
        publication_failure = _fresh_root_store_failure(typed)
    except Exception:
        # No derivation over scene-derived values may fail for a view
        # the e1d audit already proved; any unexpected failure here is
        # fail-visible corruption, never a positive or a leak.
        unexpected = True
    if unexpected:
        return _fail_visible(
            occurrence_id,
            SidecarPrepareSpawnAuditClassification.CORRUPT_OR_UNSUPPORTED,
        )
    if publication_failure is not None:
        # Raised only after the handler has finished: the frozen
        # verifier's typed category survives with one of its own
        # closed fixed value-free texts and neither a cause nor a
        # context can carry the caught exception or any value.
        raise publication_failure from None
    return _observe(
        scene,
        _SELECTED_UNIT_PUBLICATION_CLASSIFICATION,
        expected_task_ids=observation.expected_task_ids,
        child_chains=observation.child_chains,
        selected_unit_ordinal=unit_ordinal,
    )


# -- the e1e2 full-batch publication proof ------------------------------------


def _verify_full_batch_publications(
    scene: SidecarPrepareSpawnAuditScene,
    occurrence_id: str,
    observation: SidecarPrepareSpawnAuditObservation,
    verified_batch: tuple,
    root: object,
) -> SidecarPrepareSpawnAuditObservation:
    """Prove every derived unit's durable publication chain, read-only.

    Runs only after the complete e1d audit of the one read scene has
    passed — the caller hands over the freshly re-derived expected
    batch of that same scene, never a persisted binding row, a caller
    byte, a stored ``COMMITTED`` disposition, or a c4c2 completion
    object. The full ordered unit set is taken from that batch in
    deterministic ascending ordinal order; for N > 0 every
    d4b2b2b verifier argument is derived anew per unit — the
    canonical d3b child-input bytes, their digest and canonical
    reference, the whole-batch source-payload digest, the unit
    ordinal, and the deterministic d4b2b1 publication identity
    recomputed through the unchanged identity helper — and the
    existing strict read verifier is called exactly once per unit,
    unchanged, with the caller's root: its own frozen d4b2b1
    private-root revalidation runs first and fails every platform
    lacking the required no-follow descriptor/durability operations —
    Windows above all — closed before any filesystem access.

    One validated root identity is pinned through the unchanged
    d4b2b1 root verification seam before the first unit and re-observed
    around every per-unit verifier call — before and after each one —
    so the ordered observation must not silently switch private-root
    identities between units: a path swapped to another
    otherwise-valid private root mid-batch is the one fixed
    value-free root-identity rejection with no result and no prefix.
    The continuity requirement does not make the sequence atomic:
    filesystem state can still change between observations and after
    the final read, and the one additive full-batch classification —
    returned only after all N calls have passed — stays read-only,
    cross-storage, sequential, and non-atomic, never a claim of one
    simultaneous DB/FS state, one atomic batch, currentness,
    schedulability, claimability, execution, child success, or GREEN.
    Any unit failure — including one after earlier units already
    passed — is one fixed value-free rejection of the verifier's
    typed category with no result, no successful prefix, no partial
    count, and no per-unit detail, and any unexpected failure — a
    hostile OS-level exception the frozen seams let escape — raises
    one fixed typed value-free error of the publication-read category
    instead of minting any observation. The returned observation
    carries exactly the already bounded e1d observations — whose
    count is the already bounded unit count — and no selected-unit
    ordinal, root path, publication id, digest, ref, payload, or
    record.
    """

    ordered = sorted(
        verified_batch, key=lambda row: row["unit_ordinal"]
    )
    # The two frozen filesystem seams are imported here, on the first
    # actual full-batch proof, never at module import time — exactly
    # as the e1e1 selected-unit proof imports them: the frozen
    # d4b2b2a/d4b2b2b no-package-load clauses forbid importing the
    # application package (Product Control included) from ever
    # loading the staging or publication modules, and this
    # composition is a package-loaded module. The d4b2b1 root-store
    # seam is imported lazily the same way so the identity checks
    # resolve through the module object at call time, exactly as the
    # verifier handoff does. The names are exactly the unchanged
    # frozen handoffs; no copied protocol exists here.
    import trader.persistence.sidecar_child_input_content_root_store as root_seam
    import trader.persistence.sidecar_child_input_publication_read as read_seam
    import trader.persistence.sidecar_child_input_staging_store as staging_seam

    conflict_text = read_seam._VERIFICATION_CONFLICT_TEXT
    publication_failure: BaseException | None = None
    identity_changed = False
    unexpected = False
    try:
        # The one anchored d4b2b1 root-record identity of this ordered
        # observation: (store id, owner uid, device, inode).
        anchored_identity = (
            root_seam._verify_private_sidecar_child_input_content_root(root)
        )
        for row in ordered:
            publication_id = staging_seam._derive_publication_id(
                row["source_payload_sha256"],
                row["unit_ordinal"],
                row["child_input_payload_sha256"],
            )
            if (
                root_seam._verify_private_sidecar_child_input_content_root(
                    root
                )
                != anchored_identity
            ):
                identity_changed = True
                break
            read_seam._verify_private_sidecar_child_input_publication(
                root,
                row["child_input_payload"],
                row["child_input_payload_sha256"],
                publication_id,
                row["source_payload_sha256"],
                row["unit_ordinal"],
                row["child_input_ref"],
            )
            if (
                root_seam._verify_private_sidecar_child_input_content_root(
                    root
                )
                != anchored_identity
            ):
                identity_changed = True
                break
    except SidecarChildInputPublicationReadRejection as typed:
        publication_failure = _fresh_publication_read_failure(typed)
    except SidecarChildInputContentRootStoreRejection as typed:
        publication_failure = _fresh_root_store_failure(typed)
    except Exception:
        # No derivation over scene-derived values may fail for a view
        # the e1d audit already proved, and no hostile OS-level
        # failure the frozen seams let escape may become an
        # observation or leak: the full-batch entry raises one fixed
        # typed value-free error of the publication-read category —
        # never a positive, a prefix, or a value.
        unexpected = True
    if unexpected:
        raise SidecarChildInputPublicationReadRejection(
            conflict_text
        ) from None
    if identity_changed:
        # Raised only after the handler has finished: the explicit
        # root's validated identity changed between the ordered
        # per-unit verifications, so the one ordered observation
        # refuses to continue across two private-root identities —
        # a fixed value-free root rejection with no result and no
        # prefix, and never a path or identity value.
        raise SidecarChildInputContentRootStoreRejection(
            _FULL_BATCH_ROOT_SWAP_TEXT
        ) from None
    if publication_failure is not None:
        # Raised only after the handler has finished: the frozen
        # verifier's typed category survives with one of its own
        # closed fixed value-free texts and neither a cause nor a
        # context can carry the caught exception, any earlier unit's
        # success, or any value.
        raise publication_failure from None
    return _observe(
        scene,
        _FULL_BATCH_PUBLICATION_CLASSIFICATION,
        expected_task_ids=observation.expected_task_ids,
        child_chains=observation.child_chains,
    )


def _fresh_publication_read_failure(
    typed: SidecarChildInputPublicationReadRejection,
) -> SidecarChildInputPublicationReadRejection:
    """One fresh fixed-text rejection of the verifier's own category.

    The verifier is invoked directly, never injected, so a caught
    failure of its category always carries one of its closed frozen
    texts; the exact-text guard keeps that invariant at this boundary
    even under an impossible-by-construction foreign text, which
    re-renders as the category's canonical conflict text. The seam
    module is re-imported lazily — it is necessarily already loaded
    when a verifier failure reaches here — so the closed whitelist is
    rebuilt from the frozen texts themselves, never restated.
    """

    import trader.persistence.sidecar_child_input_publication_read as read_seam

    rendered: str | None = None
    try:
        rendered = str(typed)
    except Exception:
        rendered = None
    known_texts = frozenset(
        {
            read_seam._VERIFICATION_ARGUMENT_TEXT,
            read_seam._VERIFICATION_CONFLICT_TEXT,
        }
    )
    text = (
        rendered
        if rendered is not None and rendered in known_texts
        else read_seam._VERIFICATION_CONFLICT_TEXT
    )
    return SidecarChildInputPublicationReadRejection(text)


def _fresh_root_store_failure(
    typed: SidecarChildInputContentRootStoreRejection,
) -> SidecarChildInputContentRootStoreRejection:
    """One fresh fixed-text rejection of the d4b2b1 root category.

    The same closed-text re-render discipline over the root/platform
    rejection class the frozen verifier propagates from its
    private-root revalidation: the frozen root-refused text is the
    fallback of an impossible-by-construction foreign text.
    """

    rendered: str | None = None
    try:
        rendered = str(typed)
    except Exception:
        rendered = None
    text = (
        rendered
        if rendered is not None and rendered in _ROOT_STORE_FAILURE_TEXTS
        else _ROOT_REFUSED_TEXT
    )
    return SidecarChildInputContentRootStoreRejection(text)


# -- the one classification over the returned scene -------------------------


def _audit(
    scene: SidecarPrepareSpawnAuditScene,
) -> tuple[SidecarPrepareSpawnAuditObservation, tuple | None]:
    """Revalidate the scene's own values; classify; observe.

    Returns the observation plus — only for the one view whose
    complete binding batch was exactly re-derived and compared and
    whose every child current chain then passed — the freshly
    re-derived expected batch itself, the single source the e1e1
    selected-unit publication step may derive its verifier arguments
    from. Every other result pairs with ``None``.
    """

    # Rerun the scene's own shape fence — the sidecar parent contract,
    # the bounded non-empty checkpoint tuple in fixed sequence order,
    # the manifest presence fence, and every per-record identity
    # agreement included — so hostile port data can never reach the
    # comparisons unproven.
    SidecarPrepareSpawnAuditScene.__post_init__(scene)
    parent = scene.parent_job
    DomainJob.__post_init__(parent)
    validate_transition_chain(
        parent.identity.job_id, scene.parent_transition_events, parent
    )
    validate_sidecar_checkpoint_chain(
        scene.checkpoints,
        occurrence_id=scene.occurrence_id,
        parent_job_id=parent.identity.job_id,
        parent_job=parent,
    )
    if daily_review_sidecar_parent_fingerprint(parent) != (
        scene.parent_job_fingerprint
    ):
        _corrupt()
    checkpoints = scene.checkpoints
    head = len(checkpoints)
    manifest_record = scene.manifest
    if manifest_record is not None:
        # The c2b binding re-proven over the scene's own values: the
        # manifest's occurrence, complete parent identity, immutable
        # parent fingerprint, and every sequence-1 intent field must
        # equal the scene's own strictly revalidated truths.
        manifest = manifest_record.manifest
        intent = checkpoints[0]
        if (
            manifest.occurrence_id != scene.occurrence_id
            or manifest.parent_job_identity != parent.identity
            or manifest.parent_job_fingerprint != scene.parent_job_fingerprint
            or manifest.intent_checkpoint_id != intent.checkpoint_id
            or manifest.intent_fingerprint != intent.semantic_fingerprint
            or manifest.intent_operation_key != intent.operation_key
            or manifest.intent_idempotency_key != intent.idempotency_key
            or manifest.intent_evidence != intent.evidence
        ):
            _corrupt()
    else:
        # The scene fence already proves the prefix is one of the two
        # genuine-absence shapes — the empty prefix or the sequence-1
        # boundary — so a longer prefix beside an absent manifest row
        # can only be a hostile scene value; restate the invariant
        # defensively.
        if head >= 2:
            _corrupt()
    # The exact persisted phase evidence of every boundary this audit
    # can reach, proven against this same read view's own values —
    # never a caller or genuine c4c2 completion as trust anchor:
    #
    # sequence-2 PREPARE COMPLETED carries exactly the frozen c3c
    # three-entry mint tuple (carried proof pair, manifest pair,
    # work-plan pair) with the manifest and work-plan pairs resolving
    # the read view's validated manifest exactly;
    #
    # sequence-3 SPAWN INTENT carries exactly the frozen c4a
    # five-entry mint tuple (sequence-2 record pair, proof pair,
    # manifest pair, work-plan pair, descriptor pair) where the
    # descriptor pair must equal the descriptor independently
    # re-derived from the read view's own manifest through the
    # existing pure c4a derivation contracts — the content-addressed
    # comparison of the SPAWN intent evidence against the
    # manifest-derived expected task inventory;
    #
    # sequence-4 SPAWN COMPLETED carries exactly the frozen c4c2
    # three-entry mint tuple (inventory pair, descriptor pair,
    # sequence-3 record pair) with the descriptor pair equal to the
    # same re-derived descriptor and the sequence-3 pair resolving the
    # read view's own record. The e1b extension independently rebuilds
    # the complete c4c1 terminal inventory over this read view's own
    # provider rows and compares its derived pair to the carried one
    # only after the rebuild; anything the genuine chain could not
    # have produced — including any weaker rebuilt classification — is
    # present corruption, so the SPAWN-positive classification claims
    # exactly one inventory fact and never anything downstream.
    manifest_pair = None
    work_plan_pair = None
    proof_pair = None
    descriptor = None
    inventory_id = None
    inventory_fingerprint = None
    rebuilt_proofs = None
    if head >= 2:
        if manifest_record is None:
            _corrupt()
        manifest = manifest_record.manifest
        completion = checkpoints[1]
        completion_pair = (
            completion.checkpoint_id,
            completion.semantic_fingerprint,
        )
        manifest_pair = (
            manifest.manifest_id,
            manifest.manifest_fingerprint,
        )
        work_plan_pair = (
            manifest.work_plan.plan_id,
            manifest.work_plan.sha256,
        )
        evidence = completion.evidence
        if (
            len(evidence) != 3
            or _pair(evidence[1]) != manifest_pair
            or _pair(evidence[2]) != work_plan_pair
        ):
            _corrupt()
        # The c3b proof identity is carried: its durable proof row is
        # outside this read view, and it is re-anchored transitively
        # by the descriptor comparison below.
        proof_pair = _pair(evidence[0])
    if head >= 3:
        evidence = checkpoints[2].evidence
        descriptor = _rederived_descriptor(
            scene, manifest, checkpoints[1], proof_pair
        )
        descriptor_pair = (
            descriptor.descriptor_id,
            descriptor.descriptor_fingerprint,
        )
        if (
            len(evidence) != 5
            or _pair(evidence[0]) != completion_pair
            or _pair(evidence[1]) != proof_pair
            or _pair(evidence[2]) != manifest_pair
            or _pair(evidence[3]) != work_plan_pair
            or _pair(evidence[4]) != descriptor_pair
        ):
            _corrupt()
    if head >= 4:
        evidence = checkpoints[3].evidence
        intent_pair = (
            checkpoints[2].checkpoint_id,
            checkpoints[2].semantic_fingerprint,
        )
        if (
            len(evidence) != 3
            or _pair(evidence[1]) != descriptor_pair
            or _pair(evidence[2]) != intent_pair
        ):
            _corrupt()
        # The e1b independent terminal-inventory rebuild: the complete
        # c4c1 classification, canonical fingerprint bytes,
        # fingerprint, and derived id are recomputed over this read
        # view's own persisted provider rows and compared against the
        # sequence-4-carried pair only now, after the rebuild has
        # finished — the carried pair is never an input to it. The
        # committed sequence-4 boundary can carry only a nonempty
        # all-accepted inventory (the frozen c4c2 policy), so any
        # weaker rebuilt classification or any pair mismatch is present
        # corruption, never a positive observation. The rebuild also
        # returns its canonically ordered per-unit proof stand-ins —
        # the e1c child-binding derivation below consumes them as the
        # only proof identity source, never a stored binding row.
        (
            classification,
            inventory_id,
            inventory_fingerprint,
            _inventory_bytes,
            rebuilt_proofs,
        ) = _rebuild_terminal_inventory(
            scene, checkpoints[1], checkpoints[2], descriptor
        )
        if classification is not (
            SidecarSpawnTerminalInventoryClassification.ALL_ACCEPTED
        ):
            _corrupt()
        if (inventory_id, inventory_fingerprint) != _pair(evidence[0]):
            _corrupt()
    if manifest_record is None:
        # The two genuine-absence shapes of the Codex scope correction:
        # the valid empty prefix of a registered occurrence whose
        # PREPARE has not yet emitted its sequence-1 intent, and the
        # valid sequence-1 lineage with the manifest row genuinely
        # absent in the same read view — either way, no plan was found
        # and the expected tasks stay unknown.
        return _observe(
            scene,
            SidecarPrepareSpawnAuditClassification.MISSING_PLAN,
            expected_task_ids=None,
        ), None
    manifest = manifest_record.manifest
    tasks: list = []
    task_positions: dict[str, tuple[int, int, int, object, object]] = {}
    unit_ordinal = 0
    for work_item_ordinal, item in enumerate(manifest.work_items, start=1):
        for task_ordinal, task in enumerate(item.tasks, start=1):
            unit_ordinal += 1
            tasks.append(task)
            task_positions[task.task_id] = (
                unit_ordinal,
                work_item_ordinal,
                task_ordinal,
                item,
                task,
            )
    # Every observed spawn unit must reconstruct as exactly one
    # distinct manifest task — the audit's own narrow comparison over
    # already-strictly-decoded values: identical task, work-item,
    # route, blind-packet, and output semantics and identical
    # flattening ordinals, with the descriptor's frozen unit count
    # equal to the manifest's task total. An extra or duplicate unit
    # is corruption, never a truncated observation.
    for record in scene.spawn_attempts:
        request = record.request
        position = task_positions.get(request.task_id)
        if position is None:
            _corrupt()
        unit_ordinal, work_item_ordinal, task_ordinal, item, task = position
        if (
            request.unit_ordinal != unit_ordinal
            or request.work_item_ordinal != work_item_ordinal
            or request.task_ordinal != task_ordinal
            or request.descriptor_unit_count != len(tasks)
            or request.work_item_id != item.work_item_id
            or request.work_item_semantic_sha256 != item.semantic_sha256
            or request.task_spec_sha256 != task.task_spec_sha256
            or request.route_id != task.route.route_id
            or request.route_fingerprint != task.route.route_fingerprint
            or request.blind_packet_id != task.blind_packet.blind_packet_id
            or request.blind_packet_sha256 != task.blind_packet.sha256
            or request.outputs != task.outputs
        ):
            _corrupt()
    expected_task_ids = tuple(task.task_id for task in tasks)
    if not tasks:
        # The manifest contract can strictly represent the empty
        # work-items tuple; report it as the bounded-plan observation
        # and never treat the empty set as success. Any spawn unit
        # observed beside an empty manifest is corruption and already
        # rejected above.
        return _observe(
            scene,
            SidecarPrepareSpawnAuditClassification.ZERO_EXPECTED_TASKS,
            expected_task_ids=expected_task_ids,
        ), None
    if head < _SPAWN_COMPLETION_SEQUENCE:
        return _observe(
            scene,
            SidecarPrepareSpawnAuditClassification.EXPECTED_SPAWN_MISSING,
            expected_task_ids=expected_task_ids,
        ), None
    # The e1c downstream refinement: the inventory pair is already
    # independently verified above, so the verified sequence-4 view is
    # classified by its complete occurrence-scoped child binding batch
    # alone — no rows is the precise missing-registration-evidence
    # observation, only the complete unique batch exactly equal to the
    # independently re-derived expected batch is the verified
    # observation, and every present divergent row is corruption.
    return _audit_child_binding_batch(
        scene,
        checkpoints,
        descriptor,
        inventory_id,
        inventory_fingerprint,
        rebuilt_proofs,
        expected_task_ids,
    )


def _pair(item) -> tuple[str, str]:
    """Render one evidence ref as its plain identity pair."""

    return (item.ref, item.sha256)


def _rederived_descriptor(
    scene: SidecarPrepareSpawnAuditScene,
    manifest,
    completion,
    proof_pair: tuple[str, str],
) -> SidecarSpawnIntentDescriptor:
    """Re-derive the complete c4a spawn descriptor from the read view.

    The exact existing pure c4a derivation contracts — the
    single-sourced canonical unit-fingerprint payload, the
    scene-bound unit id, the descriptor-fingerprint payload, and the
    descriptor id, imported from the c4a module exactly as the d3
    family imports its module-private pure checks — run over this
    read view's own strictly revalidated values: the occurrence and
    immutable parent binding, the sequence-2 completion record's
    identity and keys, the carried c3b proof pair, the validated
    manifest and work plan, and the manifest's complete ordered work
    items and tasks flattened in the frozen c4a order. The strict
    unit and descriptor constructors re-prove every derived
    fingerprint and id, so a hostile scene value fails construction
    and never reaches the comparison. Pure derivation only — no SQL,
    no genuine completion object, and no trust anchored outside the
    read view.
    """

    occurrence_id = scene.occurrence_id
    units: list[SidecarSpawnUnitDescriptor] = []
    for work_item_ordinal, item in enumerate(manifest.work_items, start=1):
        for task_ordinal, task in enumerate(item.tasks, start=1):
            unit_fingerprint = _sha256_hex(
                _canonical_dumps(
                    _unit_fingerprint_payload(
                        ordinal=len(units) + 1,
                        work_item_ordinal=work_item_ordinal,
                        task_ordinal=task_ordinal,
                        work_item_id=item.work_item_id,
                        work_item_semantic_sha256=item.semantic_sha256,
                        task_id=task.task_id,
                        task_spec_sha256=task.task_spec_sha256,
                        route_id=task.route.route_id,
                        route_fingerprint=task.route.route_fingerprint,
                        blind_packet_id=task.blind_packet.blind_packet_id,
                        blind_packet_sha256=task.blind_packet.sha256,
                        outputs=task.outputs,
                    )
                )
            )
            units.append(
                SidecarSpawnUnitDescriptor(
                    ordinal=len(units) + 1,
                    work_item_ordinal=work_item_ordinal,
                    task_ordinal=task_ordinal,
                    work_item_id=item.work_item_id,
                    work_item_semantic_sha256=item.semantic_sha256,
                    task_id=task.task_id,
                    task_spec_sha256=task.task_spec_sha256,
                    route_id=task.route.route_id,
                    route_fingerprint=task.route.route_fingerprint,
                    blind_packet_id=task.blind_packet.blind_packet_id,
                    blind_packet_sha256=task.blind_packet.sha256,
                    outputs=task.outputs,
                    unit_fingerprint=unit_fingerprint,
                    unit_id=_derive_unit_id(
                        occurrence_id=occurrence_id,
                        parent_job_fingerprint=scene.parent_job_fingerprint,
                        prepare_completion_checkpoint_id=(
                            completion.checkpoint_id
                        ),
                        unit_fingerprint=unit_fingerprint,
                    ),
                )
            )
    descriptor_values = dict(
        descriptor_contract_version=(
            SIDECAR_SPAWN_INTENT_DESCRIPTOR_CONTRACT_VERSION
        ),
        occurrence_id=occurrence_id,
        parent_job_identity=scene.parent_job.identity,
        parent_job_fingerprint=scene.parent_job_fingerprint,
        prepare_completion_checkpoint_id=completion.checkpoint_id,
        prepare_completion_fingerprint=completion.semantic_fingerprint,
        prepare_completion_operation_key=completion.operation_key,
        prepare_completion_idempotency_key=completion.idempotency_key,
        prepare_proof_id=proof_pair[0],
        prepare_proof_fingerprint=proof_pair[1],
        prepare_manifest_id=manifest.manifest_id,
        prepare_manifest_fingerprint=manifest.manifest_fingerprint,
        prepare_work_plan_id=manifest.work_plan.plan_id,
        prepare_work_plan_ref=manifest.work_plan.ref,
        prepare_work_plan_sha256=manifest.work_plan.sha256,
        spawn_units=tuple(units),
    )
    fingerprint = _sha256_hex(
        _canonical_dumps(
            _descriptor_fingerprint_payload_values(**descriptor_values)
        )
    )
    descriptor = SidecarSpawnIntentDescriptor(
        **descriptor_values,
        descriptor_fingerprint=fingerprint,
        descriptor_id=_derive_descriptor_id(
            occurrence_id=occurrence_id,
            prepare_completion_checkpoint_id=completion.checkpoint_id,
            descriptor_fingerprint=fingerprint,
        ),
    )
    return descriptor


def _rebuild_terminal_inventory(
    scene: SidecarPrepareSpawnAuditScene,
    completion,
    intent_record,
    descriptor: SidecarSpawnIntentDescriptor,
) -> tuple[
    SidecarSpawnTerminalInventoryClassification,
    str,
    str,
    bytes,
    tuple,
]:
    """Independently rebuild the complete c4c1 terminal inventory.

    The one e1b derivation over this exact read scene's own strictly
    decoded persisted provider rows — never a caller-supplied genuine
    c4c1/c4b3b/c4c2 value, a previously minted service-memory
    capability or result, a parent status, or the sequence-4-carried
    pair: every descriptor unit of the re-derived c4a descriptor is
    mapped to exactly one persisted c4b1 request, one c4b2
    authorization/outcome pair, and one c4b3a terminal proof source;
    the per-unit terminal truth is re-derived through the unchanged
    c4b3b single source of truth (an unresolved ``UNKNOWN``, a repeated
    terminal decision, a foreign or reordered history row, or a
    wrong-linked pair all raise); the per-unit proof fingerprint and
    id are recomputed through the unchanged c4b3b canonical builders;
    and the complete c4c1 lineage/order/aliasing matrix,
    classification, canonical fingerprint bytes, fingerprint, and
    derived id are reassembled through the unchanged c4c1 builders over
    transient :class:`types.SimpleNamespace` stand-in values carrying
    only scene-reconstructed fields — inputs that have no authority
    outside this one observation, because the genuine capability-
    bearing c4a/c4b3b/c4c1 objects are never constructible here. The
    e1c extension additionally returns the canonically ordered per-unit
    proof stand-ins — each carrying only this rebuild's own recomputed
    proof id, proof fingerprint, and justified accepted handle — as
    the sole proof identity source of the child-job specification
    derivation, so the expected binding batch inherits nothing from any
    stored binding row. Any missing, extra, duplicate, orphan, or
    wrong-linked provider row, or any derivation failure, raises so
    the caller classifies present corruption; pure derivation only —
    no SQL and no IO.
    """

    units = descriptor.spawn_units
    c4b1_by_ordinal = {
        record.request.unit_ordinal: record
        for record in scene.spawn_attempts
    }
    attempts_by_id = {
        record.authorization.authorization_id: record
        for record in scene.provider_attempts
    }
    attempts_by_c4b1 = {
        record.authorization.provider_request.spawn_attempt_id: record
        for record in scene.provider_attempts
    }
    outcomes_by_authorization = {
        record.outcome.authorization_id: record
        for record in scene.provider_outcomes
    }
    history_by_authorization: dict[str, list] = {}
    for record in scene.provider_reconciliations:
        authorization_id = record.observation.request.authorization_id
        history_by_authorization.setdefault(authorization_id, []).append(
            record
        )
    proof_standins = []
    consumed_authorizations: set[str] = set()
    for unit in units:
        c4b1_record = c4b1_by_ordinal.get(unit.ordinal)
        if c4b1_record is None:
            _corrupt()
        attempt = attempts_by_c4b1.get(c4b1_record.request.attempt_id)
        if attempt is None:
            _corrupt()
        authorization_id = attempt.authorization.authorization_id
        outcome = outcomes_by_authorization.get(authorization_id)
        if outcome is None:
            _corrupt()
        history = tuple(history_by_authorization.get(authorization_id, ()))
        consumed_authorizations.add(authorization_id)
        # The unchanged c4b3b single source of truth over this read
        # scene's own decoded rows: re-proves the complete pair
        # binding and the complete bounded history — canonical strict
        # order, unique ids, one terminal fence, the exact canonical
        # reconciliation request — and derives the closed terminal
        # source/effect/observation/handle matrix. Any unresolved
        # UNKNOWN or contradictory history raises.
        truth = _derive_terminal_truth(attempt, outcome, history)
        proof_fingerprint = _inventory_sha256_hex(
            _inventory_canonical_dumps(
                _proof_fingerprint_payload(
                    proof_contract_version=(
                        SIDECAR_SPAWN_EFFECT_PROOF_CONTRACT_VERSION
                    ),
                    verifier_identity=(
                        SidecarSpawnEffectVerifierIdentity
                        .SPAWN_C4B2_C4B3A_TERMINAL
                    ),
                    verifier_version=SIDECAR_SPAWN_EFFECT_VERIFIER_VERSION,
                    attempt_record=attempt,
                    outcome_record=outcome,
                    reconciliation_history=history,
                    proof_source=truth.proof_source,
                    effect_disposition=truth.effect_disposition,
                    terminal_observation_id=truth.terminal_observation_id,
                    terminal_observation_fingerprint=(
                        truth.terminal_observation_fingerprint
                    ),
                    justified_external_handle=(
                        truth.justified_external_handle
                    ),
                )
            )
        )
        proof_id = _derive_proof_id(
            authorization_id=authorization_id,
            original_outcome_id=outcome.outcome.outcome_id,
            proof_source=truth.proof_source,
            terminal_evidence_id=(
                outcome.outcome.outcome_id
                if truth.proof_source
                is SidecarSpawnEffectProofSource.TERMINAL_ORIGINAL
                else truth.terminal_observation_id
            ),
            effect_disposition=truth.effect_disposition,
            proof_fingerprint=proof_fingerprint,
        )
        proof_standins.append(
            SimpleNamespace(
                attempt_record=attempt,
                effect_disposition=truth.effect_disposition,
                justified_external_handle=truth.justified_external_handle,
                proof_id=proof_id,
                proof_fingerprint=proof_fingerprint,
                proof_source=truth.proof_source,
            )
        )
    # Any provider row of this occurrence no descriptor unit consumed
    # is an extra fact the inventory never covers — corruption, never
    # a silently ignored row.
    if (
        consumed_authorizations != set(attempts_by_id)
        or consumed_authorizations != set(outcomes_by_authorization)
        or not set(history_by_authorization) <= consumed_authorizations
    ):
        _corrupt()
    # The transient c4a-result stand-in: exactly the three fields the
    # c4c1 canonical payload reads — the re-derived descriptor, the
    # read view's own sequence-2 record, and its own sequence-3
    # record. It carries no capability and grants nothing outside this
    # observation.
    result_standin = SimpleNamespace(
        descriptor=descriptor,
        prepare_completion=SimpleNamespace(checkpoint=completion),
        checkpoint=intent_record,
    )
    proofs = tuple(proof_standins)
    # The unchanged c4c1 complete lineage matrix, canonical ordering,
    # and accepted-handle aliasing fence over the same scene-derived
    # values; it returns the canonically ordered proof tuple.
    canonical = _prove_inventory_relation(result_standin, proofs)
    classification = _derive_classification(units, canonical)
    payload_text = _inventory_canonical_dumps(
        _inventory_fingerprint_payload(
            inventory_contract_version=(
                SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION
            ),
            verifier_version=(
                SIDECAR_SPAWN_TERMINAL_INVENTORY_VERIFIER_VERSION
            ),
            spawn_intent_result=result_standin,
            proofs=canonical,
            classification=classification,
        )
    )
    inventory_fingerprint = _inventory_sha256_hex(payload_text)
    inventory_id = _derive_inventory_id(
        occurrence_id=scene.occurrence_id,
        descriptor_id=descriptor.descriptor_id,
        inventory_fingerprint=inventory_fingerprint,
    )
    return (
        classification,
        inventory_id,
        inventory_fingerprint,
        payload_text.encode("utf-8"),
        canonical,
    )


# -- the e1c child registration and binding batch derivation -----------------


def _audit_child_binding_batch(
    scene: SidecarPrepareSpawnAuditScene,
    checkpoints,
    descriptor: SidecarSpawnIntentDescriptor,
    inventory_id: str,
    inventory_fingerprint: str,
    rebuilt_proofs: tuple,
    expected_task_ids: tuple[str, ...],
) -> tuple[SidecarPrepareSpawnAuditObservation, tuple | None]:
    """Classify the complete child binding batch of one verified view.

    Runs only after the sequence-4 terminal inventory pair has been
    independently verified. An empty persisted batch is the precise
    missing-registration-evidence observation — a statement that no
    binding rows exist in this read view, never a claim that a
    registration call was or was not attempted. A present batch is
    compared column by column against the expected complete batch
    freshly derived from this same read view's validated facts: any
    derivation failure, and any partial, extra, duplicate, misordered,
    wrong-source, cross-occurrence, cross-unit, re-fingerprinted,
    forged-identity, initial-snapshot-mismatch, unknown-version,
    inconsistent-timestamp, or otherwise divergent row is present
    corruption — never absence, never a prefix, never a positive
    classification. The one identical registration timestamp is
    validated as bounded canonical batch metadata only and derives no
    child identity, source truth, or positive evidence. Only after the
    whole batch has verified does the e1d extension prove each child's
    current chain over the same read view's carried child scenes; the
    one positive classification it can emit is the e1d child
    current-chain observation, never the bare verified-batch member.
    The freshly re-derived expected batch is returned beside that one
    positive observation alone — the single derived-fact source the
    e1e1 selected-unit publication step may consume; every other
    result pairs with ``None``.
    """

    if not scene.child_bindings:
        return _observe(
            scene,
            _CHILD_BATCH_ABSENT_CLASSIFICATION,
            expected_task_ids=expected_task_ids,
        ), None
    expected = _expected_child_binding_batch(
        scene,
        checkpoints,
        descriptor,
        inventory_id,
        inventory_fingerprint,
        rebuilt_proofs,
    )
    rows = scene.child_bindings
    if len(rows) != len(expected):
        _corrupt()
    registered_at = rows[0]["registered_at"]
    if _canonical_registered_at(registered_at) is None:
        _corrupt()
    for row in rows:
        if row["registered_at"] != registered_at:
            _corrupt()
    for expected_row, row in zip(expected, rows):
        for column, value in expected_row.items():
            if row[column] != value:
                _corrupt()
    # The whole verified batch is validated before any child-chain
    # positive classification: only the batch that exactly equals the
    # independent derivation reaches the e1d per-child current-chain
    # proof, and the one positive classification it can yield states
    # exactly the one-snapshot structural fact. The derived batch is
    # handed back beside it — and only beside it — as the one
    # derived-fact source the e1e1 selected-unit publication step may
    # ever consume.
    return _observe(
        scene,
        _CHILD_CHAINS_VALID_CLASSIFICATION,
        expected_task_ids=expected_task_ids,
        child_chains=_audit_child_current_chains(scene),
    ), expected


# -- the e1d child current-chain proof ---------------------------------------


def _audit_child_current_chains(
    scene: SidecarPrepareSpawnAuditScene,
) -> tuple[SidecarChildChainObservation, ...]:
    """Prove every verified binding's child current chain, then observe.

    Runs only after the complete binding batch has been independently
    re-derived and compared column by column, over the same one
    completed read view's carried child scenes — never a completion
    object as trust and never the old d3c3/d3c4a public entry points.
    Each child scene is first correlated to exactly its verified
    binding row; the unchanged d3c3 module-private pure contracts then
    re-prove, over the scene's own values, the exact nested
    scalar/class shape of every record, command, result, and embedded
    snapshot, each event's canonical semantic fingerprint and
    transition-kernel replay, the anchor at the binding's exact
    initial ``SCHEDULED`` ``DomainJob`` snapshot decoded through the
    d3b module-private strict snapshot decoder, the exact 1..n
    sequences with gapless snapshot continuity and head-equals-
    projection agreement, and — a valid empty ledger only beside a
    projection equal to that exact initial snapshot. Any correlation
    or comparison failure is present corruption, never a partial
    observation. The returned per-child observations are bounded
    structural observations of that one read view only, with the
    event-head fingerprint taken from the already frozen d3c3
    calculation unchanged.
    """

    rows = scene.child_bindings
    children = scene.child_scenes
    if len(children) != len(rows):
        _corrupt()
    observations: list[SidecarChildChainObservation] = []
    for binding_row, child in zip(rows, children):
        # The per-child binding correlation: the child scene this
        # audit proves must be exactly the child its verified binding
        # row references, never a scrambled or cross-wired neighbor —
        # the frozen scene contract already paired them positionally,
        # and the comparison is restated here over the verified row.
        if child.child_job_id != binding_row["child_job_id"]:
            _corrupt()
        _child_scene_self_consistent(child)
        initial = _bound_initial_snapshot(binding_row)
        if initial is None:
            _corrupt()
        if initial.identity.job_id != child.child_job_id:
            _corrupt()
        events = child.transition_events
        projection = child.current_projection
        if not events:
            # A valid empty event ledger requires the current
            # projection to be exactly the bound initial SCHEDULED
            # snapshot; any drift is corruption, never a partial
            # observation.
            if projection != initial:
                _corrupt()
        else:
            # The ledger must be anchored at the exact initial
            # SCHEDULED DomainJob snapshot encoded in the verified
            # binding — strictly stronger than the generic
            # initially-reachable anchor — and the unchanged pure
            # chain validator re-proves the exact 1..n sequences, the
            # gapless snapshot continuity, and the head-equals-
            # projection agreement.
            if events[0].prior_job != initial:
                _corrupt()
            try:
                validate_transition_chain(
                    child.child_job_id, events, projection
                )
            except Exception:
                _corrupt()
        observations.append(
            SidecarChildChainObservation(
                unit_ordinal=binding_row["unit_ordinal"],
                current_status=projection.status,
                attempt_count=projection.attempt_count,
                lease_owner=projection.lease_owner,
                lease_until=projection.lease_until,
                transition_event_count=len(events),
                # The frozen d3c3 event-head calculation, unchanged and
                # derived only here, strictly after the strict chain
                # validation above has re-proven the complete anchored
                # ledger and the head-equals-projection agreement over
                # this child's own verified values.
                event_head_fingerprint=(
                    _derive_sidecar_child_event_head_fingerprint(
                        events, projection
                    )
                ),
            )
        )
    return tuple(observations)


def _expected_child_binding_batch(
    scene: SidecarPrepareSpawnAuditScene,
    checkpoints,
    descriptor: SidecarSpawnIntentDescriptor,
    inventory_id: str,
    inventory_fingerprint: str,
    rebuilt_proofs: tuple,
) -> tuple[dict, ...]:
    """Independently derive the expected complete binding batch.

    Everything a genuine registration could have persisted is rebuilt
    from this same read view's validated facts alone — never from the
    persisted binding rows, their stored payload bytes, their copied
    fingerprints, the row count, or a caller-supplied genuine c4c2
    completion: the deterministic c4d1 child-job specifications are
    reconstructed per descriptor unit over the re-derived descriptor,
    the rebuilt inventory identity, the scene's own sequence-4 record,
    and the rebuild's per-unit proof stand-ins; the frozen d4c1 policy
    envelope — creation/schedule at the checkpoint's store-observed
    recorded time, the deadline at the next twelve-hour UTC boundary
    capped at the parent deadline, and the fixed attempt matrix — is
    re-derived over the immutable parent snapshot; and the d3b
    whole-batch source payload, per-unit input payload, initial
    scheduled snapshot, and policy envelope bytes are re-encoded
    through the unchanged public encoders over those freshly derived
    values, with every deterministic binding row field and the
    deterministic binding id recomputed exactly as the writer would.
    A scene whose facts no genuine batch could have been derived from
    — a recorded time at or after the parent deadline, an expired
    deadline cap, or any encoder failure — raises so present rows are
    classified corruption. Pure derivation only — no SQL, no IO, and
    no child input publication byte is ever read.
    """

    checkpoint = checkpoints[_SPAWN_COMPLETION_SEQUENCE - 1]
    specs = _derived_child_specs(
        scene,
        checkpoint,
        descriptor,
        inventory_id,
        inventory_fingerprint,
        rebuilt_proofs,
    )
    source = _expected_source_payload(specs)
    recorded_at = checkpoint.recorded_at
    if recorded_at.tzinfo is not UTC:
        recorded_at = recorded_at.astimezone(UTC)
    parent_deadline = scene.parent_job.deadline_at
    if recorded_at >= parent_deadline:
        # A genuine registration derives its candidates from this same
        # recorded time inside the parent's remaining lifetime; a scene
        # whose verified completion was recorded at or after the
        # parent deadline could never have produced a genuine batch,
        # so present binding rows are corruption.
        _corrupt()
    deadline_at = min(
        _next_child_deadline_boundary(recorded_at), parent_deadline
    )
    if deadline_at <= recorded_at:
        _corrupt()
    rows: list[dict] = []
    for spec in specs:
        input_payload = encode_sidecar_child_input_payload(spec)
        input_ref = SIDECAR_CHILD_INPUT_REF_PREFIX + input_payload.sha256
        child = DomainJob(
            identity=spec.job_identity,
            status=JobStatus.SCHEDULED,
            scheduled_at=recorded_at,
            deadline_at=deadline_at,
            attempt_count=_CHILD_ATTEMPT_COUNT,
            max_attempts=_CHILD_MAX_ATTEMPTS,
            input_ref=input_ref,
            input_hash=input_payload.sha256,
            created_at=recorded_at,
        )
        snapshot = encode_sidecar_child_job_snapshot(child)
        envelope = encode_sidecar_child_binding_envelope(
            spec,
            child,
            _CHILD_POLICY_KEY,
            _CHILD_POLICY_VERSION,
            input_payload.sha256,
        )
        rows.append(
            {
                "binding_schema_version": SIDECAR_CHILD_BINDING_SCHEMA_VERSION,
                "occurrence_id": spec.occurrence_id,
                "source_checkpoint_id": checkpoint.checkpoint_id,
                "source_checkpoint_sequence": checkpoint.sequence,
                "source_checkpoint_phase": checkpoint.phase.value,
                "source_checkpoint_kind": checkpoint.kind.value,
                "source_checkpoint_fingerprint": (
                    checkpoint.semantic_fingerprint
                ),
                "child_job_id": spec.job_identity.job_id,
                "parent_job_id": spec.parent_job_identity.job_id,
                "parent_job_fingerprint": spec.parent_job_fingerprint,
                "descriptor_contract_version": (
                    spec.descriptor_contract_version
                ),
                "descriptor_id": spec.descriptor_id,
                "descriptor_fingerprint": spec.descriptor_fingerprint,
                "inventory_contract_version": (
                    spec.inventory_contract_version
                ),
                "inventory_id": spec.inventory_id,
                "inventory_fingerprint": spec.inventory_fingerprint,
                "spec_contract_version": spec.spec_contract_version,
                "spec_id": spec.spec_id,
                "spec_fingerprint": spec.spec_fingerprint,
                "unit_id": spec.unit.unit_id,
                "unit_ordinal": spec.unit.ordinal,
                "unit_fingerprint": spec.unit.unit_fingerprint,
                "proof_id": spec.proof_id,
                "proof_fingerprint": spec.proof_fingerprint,
                "accepted_external_handle": spec.accepted_external_handle,
                "batch_unit_count": len(specs),
                "source_payload": source.payload,
                "source_payload_sha256": source.sha256,
                "envelope_payload": envelope.payload,
                "envelope_fingerprint": envelope.sha256,
                "child_job_snapshot": snapshot.payload,
                "child_job_fingerprint": snapshot.sha256,
                "child_created_at": child.created_at.isoformat(),
                "child_scheduled_at": child.scheduled_at.isoformat(),
                "child_deadline_at": child.deadline_at.isoformat(),
                "child_max_attempts": child.max_attempts,
                "child_input_ref": input_ref,
                "child_input_hash": input_payload.sha256,
                "child_input_payload": input_payload.payload,
                "child_input_payload_sha256": input_payload.sha256,
                "binding_id": _derive_binding_id(
                    scene.occurrence_id,
                    checkpoint.checkpoint_id,
                    spec.unit.ordinal,
                    spec.job_identity.job_id,
                ),
            }
        )
    return tuple(rows)


def _next_child_deadline_boundary(recorded_at: datetime) -> datetime:
    """The frozen d4c1 next twelve-hour UTC boundary rule, restated.

    The d4c1 ADR forbids importing the ``trader.application`` package
    from ever loading the policy module — its fresh-interpreter import
    guard proves that boundary — so the composition restates the frozen
    v1 rule
    instead of importing it: the next 00:00/12:00 UTC boundary strictly
    after the instant, with a timestamp exactly on a boundary receiving
    the following boundary twelve hours later, pure UTC date rollover,
    and any datetime overflow rejecting — never wrap, clamp, or consult
    current time. The focused e1c tests pin this restatement against
    the policy module's own public derivation over genuine sources.
    """

    try:
        midnight = datetime(
            recorded_at.year,
            recorded_at.month,
            recorded_at.day,
            tzinfo=UTC,
        )
        noon = midnight + timedelta(hours=_CHILD_DEADLINE_GRID_HOURS)
        if recorded_at < noon:
            return noon
        return midnight + timedelta(days=1)
    except (OverflowError, ValueError):
        _corrupt()


def _derived_child_specs(
    scene: SidecarPrepareSpawnAuditScene,
    checkpoint,
    descriptor: SidecarSpawnIntentDescriptor,
    inventory_id: str,
    inventory_fingerprint: str,
    rebuilt_proofs: tuple,
) -> tuple[SidecarChildJobSpec, ...]:
    """Reconstruct the deterministic c4d1 specification set per unit.

    The unchanged c4d1 canonical identity derivations — imported
    module-private exactly as the d3 family imports its module-private
    pure checks — run over this read view's own validated facts: the
    scene's occurrence, immutable parent identity and fingerprint, the
    re-derived c4a descriptor identity, the rebuilt c4c1 inventory
    identity, the scene's own strictly validated sequence-4 record,
    the descriptor unit, and the inventory rebuild's per-unit proof
    stand-in identity with its justified accepted handle. The strict
    spec constructor then re-proves every carried identity, so a
    hostile scene value fails construction and never reaches a
    comparison, and a value that survives is exactly the specification
    the genuine projector would have minted from this source. Pure
    derivation only — no SQL, no IO, and no genuine completion object
    is ever demanded or constructed.
    """

    specs: list[SidecarChildJobSpec] = []
    for unit, proof in zip(descriptor.spawn_units, rebuilt_proofs):
        fingerprint = _derive_spec_fingerprint(
            spec_contract_version=SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION,
            occurrence_id=scene.occurrence_id,
            parent_job_identity=scene.parent_job.identity,
            parent_job_fingerprint=scene.parent_job_fingerprint,
            descriptor_contract_version=(
                descriptor.descriptor_contract_version
            ),
            descriptor_id=descriptor.descriptor_id,
            descriptor_fingerprint=descriptor.descriptor_fingerprint,
            inventory_contract_version=(
                SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION
            ),
            inventory_id=inventory_id,
            inventory_fingerprint=inventory_fingerprint,
            checkpoint=checkpoint,
            unit=unit,
            proof_id=proof.proof_id,
            proof_fingerprint=proof.proof_fingerprint,
            accepted_external_handle=proof.justified_external_handle,
        )
        job_id = _derive_job_id(fingerprint, scene.occurrence_id, unit.unit_id)
        idempotency_key = _derive_idempotency_key(
            fingerprint, scene.occurrence_id, unit.unit_id
        )
        spec_id = _derive_spec_id(
            fingerprint,
            job_id,
            idempotency_key,
            scene.occurrence_id,
            unit.unit_id,
        )
        specs.append(
            SidecarChildJobSpec(
                spec_contract_version=(
                    SIDECAR_CHILD_JOB_SPEC_CONTRACT_VERSION
                ),
                spec_fingerprint=fingerprint,
                spec_id=spec_id,
                job_identity=JobIdentity(
                    job_id=job_id,
                    job_type=SIDECAR_CHILD_JOB_TYPE,
                    subject_type=JobSubjectType.OCCURRENCE,
                    subject_id=scene.occurrence_id,
                    idempotency_key=idempotency_key,
                ),
                occurrence_id=scene.occurrence_id,
                parent_job_identity=scene.parent_job.identity,
                parent_job_fingerprint=scene.parent_job_fingerprint,
                descriptor_contract_version=(
                    descriptor.descriptor_contract_version
                ),
                descriptor_id=descriptor.descriptor_id,
                descriptor_fingerprint=descriptor.descriptor_fingerprint,
                inventory_contract_version=(
                    SIDECAR_SPAWN_TERMINAL_INVENTORY_CONTRACT_VERSION
                ),
                inventory_id=inventory_id,
                inventory_fingerprint=inventory_fingerprint,
                checkpoint=checkpoint,
                unit=unit,
                proof_id=proof.proof_id,
                proof_fingerprint=proof.proof_fingerprint,
                accepted_external_handle=proof.justified_external_handle,
            )
        )
    if not specs or len(specs) != len(descriptor.spawn_units):
        _corrupt()
    return tuple(specs)


def _expected_source_payload(
    specs: tuple[SidecarChildJobSpec, ...],
):
    """Re-encode the canonical d3b whole-batch source payload.

    The one d3b payload whose public encoder demands a genuine c4c2
    completion this composition must never require: the exact frozen
    payload shape is reassembled over the freshly derived
    specification set through the unchanged d3b module-private
    canonical payload builders — imported exactly as the e1b
    derivation imports its predecessors' module-private builders — so
    every nested object and byte is single-sourced with the genuine
    encoder while the trust anchor stays this read view's own derived
    facts. Pure derivation only.
    """

    head = specs[0]
    payload = {
        "$schema": SIDECAR_CHILD_BINDING_SOURCE_PAYLOAD_SCHEMA,
        "codec_contract_version": (
            SIDECAR_CHILD_BINDING_EVIDENCE_CODEC_CONTRACT_VERSION
        ),
        "occurrence_id": head.occurrence_id,
        "parent_job_identity": _identity_payload(head.parent_job_identity),
        "parent_job_fingerprint": head.parent_job_fingerprint,
        "spawn_descriptor": _descriptor_summary(head),
        "spawn_inventory": _inventory_summary(head),
        "spawn_completion_checkpoint": _checkpoint_payload(head.checkpoint),
        "units": [
            {
                "unit": _unit_payload(spec.unit),
                "proof": _proof_summary(spec),
                "accepted_external_handle": spec.accepted_external_handle,
                "spec": _spec_summary(spec),
            }
            for spec in specs
        ],
        "batch_unit_count": len(specs),
    }
    return _mint_payload(payload)


def _canonical_registered_at(value) -> str | None:
    """Decode one persisted batch registration timestamp, or ``None``.

    The writer stored one exact canonical actual-UTC spelling; the
    audit accepts only that exact spelling — strict actual-UTC decode
    whose canonical re-encoding is the identical text — and derives
    nothing from the value: it is bounded identical batch metadata,
    never a trust anchor for any child identity, source truth, or
    positive classification, and never a wall-clock or lateness
    claim.
    """

    try:
        parsed = parse_exact_utc("registered_at", value)
        if format_utc(parsed) != value:
            return None
    except Exception:
        return None
    return value


def _observe(
    scene: SidecarPrepareSpawnAuditScene,
    classification: SidecarPrepareSpawnAuditClassification,
    *,
    expected_task_ids: tuple[str, ...] | None,
    child_chains: tuple[SidecarChildChainObservation, ...] | None = None,
    selected_unit_ordinal: int | None = None,
) -> SidecarPrepareSpawnAuditObservation:
    """Assemble the one immutable redacted observation."""

    return SidecarPrepareSpawnAuditObservation(
        occurrence_id=scene.occurrence_id,
        classification=classification,
        checkpoint_head_sequence=len(scene.checkpoints),
        expected_task_count=(
            None if expected_task_ids is None else len(expected_task_ids)
        ),
        expected_task_ids=expected_task_ids,
        observed_spawn_unit_count=len(scene.spawn_attempts),
        parent_status=scene.parent_job.status,
        parent_attempt_count=scene.parent_job.attempt_count,
        parent_lease_owner=scene.parent_job.lease_owner,
        parent_lease_until=scene.parent_job.lease_until,
        child_chains=child_chains,
        selected_unit_ordinal=selected_unit_ordinal,
    )


def _fail_visible(
    occurrence_id: str,
    classification: SidecarPrepareSpawnAuditClassification,
) -> SidecarPrepareSpawnAuditObservation:
    """The one fail-visible observation shape: scope and class only."""

    return SidecarPrepareSpawnAuditObservation(
        occurrence_id=occurrence_id,
        classification=classification,
        checkpoint_head_sequence=None,
        expected_task_count=None,
        expected_task_ids=None,
        observed_spawn_unit_count=None,
        parent_status=None,
        parent_attempt_count=None,
        parent_lease_owner=None,
        parent_lease_until=None,
        child_chains=None,
        selected_unit_ordinal=None,
    )


def _corrupt() -> NoReturn:
    """Signal one present corruption found by the audit comparisons."""

    raise SidecarPrepareSpawnAuditReadCorruption(
        _SCENE_INTEGRITY_TEXT
    ) from None
