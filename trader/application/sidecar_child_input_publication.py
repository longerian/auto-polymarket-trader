"""V3-04V3d4b2b2b source-bound child-input durable publication.

One isolated application module over the frozen publication plan
``docs/architecture/2026-10-20-v3-04v3d4b2b2b-child-input-durable-publication-plan.md``
and the binding d4b2b1 publication protocol: it exposes exactly one
public operation,
``publish_sidecar_child_input_content(root, completion, unit_ordinal)``,
which accepts only a genuine original or reconciled V3-04V3c4c2
``COMMITTED`` completion, one exact built-in integer unit ordinal
present exactly once in the complete projected descriptor inventory,
and one explicit initialized private root path — and nothing else.
No caller may supply or override bytes, a digest, a ref, a nonce, an
intent or commit record, a destination leaf, a handle, a time, or an
identity: every fact is freshly derived inside, through the
unchanged d4b1 deriver ``derive_sidecar_child_input_content`` for the
selected unit's exact d3b child-input bytes, through the unchanged
d3b whole-batch source-payload encoder for the complete source
digest, and through the frozen d4b2b1 tuple identity computed inside
the persistence seam. Reconciled sources are never promoted to
current-parent reads or execution capabilities.

Every filesystem fact is delegated to the narrow private POSIX
staging/publication seam
``trader.persistence.sidecar_child_input_staging_store``: the private
root is revalidated and reopened through pinned no-follow
descriptors, the digest-derived shard created exclusively under the
exclusive namespace lock, and the frozen publication state machine
run over one bounded name-only shard observation — a valid durable
matching intent and its nonce-bound staged payload are proven
against the freshly derived source, the canonical content leaf is
published only by atomic same-directory no-replace hard link from
that exact staged inode, the verified staging link alone is removed,
the exact matching commit record is written and durably published
under the already validated intent nonce, and every crash boundary
from the intent link through the final commit fsync is continued
only along its frozen transition. An orphan temporary, a foreign or
malformed intent, commit, or target — matching bytes with a foreign
identity included — a multi-linked leaf, an unknown name, directory
drift, or missing cap headroom is a fixed value-free refusal with
every file preserved.

The only normal result is the sole fixed value-only ``COMMITTED``
disposition of ``SidecarChildInputPublicationDisposition`` — the one
public product-facing value anywhere that may say committed, and
only this complete writer/replay path may return it. It states
exactly what the protocol proved: one exact canonical content target
single-linked at its deterministic path, one matching durable intent
and commit record, exact expected bytes, and a fresh final shard
directory fsync. It is content-store evidence only — not a child
scheduling, execution, registration, or approval authority, and it
carries no payload bytes, ref, digest, nonce, path, or reusable
capability. The earlier staging operation keeps its unchanged
ceiling: it still returns only ``OWNED_NOT_PUBLISHED`` and never
performs content or commit publication. On Windows this operation
fails with the one fixed durability rejection before the first
filesystem mutation.

Failures keep their established fixed value-free typed categories
with suppressed cause and context: the d4b1/d3b derivation
rejections for a non-genuine source or a bad ordinal, the d4b2b1
root-store rejection for a refused, uninitialized, incomplete,
pending, or conflicting private root, and the seam's own typed
staging rejection for a conflict, an unowned temporary, or an
unsupported durability platform. No path, identity, publication id,
nonce, digest, payload, or hostile value is ever rendered.

This module imports only the standard library, the unchanged d4b1
content deriver, the pure d3b source-payload encoder, the public
pure c4c2 committed result type, and the one private
staging/publication filesystem seam; it performs no database,
network, subprocess, environment, or clock access — the persistence
layer's advisory namespace lock is an in-process kernel call and
never launches a process — and it must not be imported by any
scheduler, runtime, Product Control, CLI, UI, V2, or trading module.
"""

from __future__ import annotations

from enum import StrEnum

from trader.application.sidecar_child_binding_evidence import (
    encode_sidecar_child_binding_source_payload,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_spawn_completion import (
    SidecarSpawnCompletionResult,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _COMMIT_SCHEMA,
    _PUBLICATION_ID_PREFIX,
    _PUBLICATION_IDENTITY_SCHEMA,
    _derive_publication_id,
    _publish_private_sidecar_child_input_content,
)

#: The frozen identity domain marker of the deterministic publication
#: identity, restated from the persistence seam as public contract
#: data.
SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA = _PUBLICATION_IDENTITY_SCHEMA

#: The one fixed opaque prefix of every publication identity.
SIDECAR_CHILD_INPUT_PUBLICATION_ID_PREFIX = _PUBLICATION_ID_PREFIX

#: The exact schema marker of the versioned commit record this
#: operation durably publishes — the one record format whose exact
#: bytes complete a publication.
SIDECAR_CHILD_INPUT_PUBLICATION_COMMIT_SCHEMA = _COMMIT_SCHEMA


class SidecarChildInputPublicationDisposition(StrEnum):
    """The one fixed value-only committed publication disposition.

    ``COMMITTED`` states exactly what the complete d4b2b2b proof
    established: the canonical content leaf is single-linked at its
    deterministic path carrying the exact freshly derived bytes at
    the stable identity bound by the durable matching intent, the
    exact matching commit record is durable with its intent hash and
    every source/unit/ref/digest/size/nonce/target relationship
    verified, and the pinned shard directory has just been fsynced.
    It is pure data — content-store evidence only, no payload bytes,
    ref, digest, nonce, path, or reusable capability is carried —
    and it is never child scheduling, execution, registration, or
    approval authority. The closed vocabulary holds exactly this one
    member: no intermediate, incomplete, or uncertain publication
    disposition exists anywhere on this surface, and no failure path
    can produce it.
    """

    COMMITTED = "committed"


def publish_sidecar_child_input_content(
    root: object,
    completion: SidecarSpawnCompletionResult,
    unit_ordinal: object,
) -> SidecarChildInputPublicationDisposition:
    """Publish one genuine unit's canonical content and commit record.

    The one d4b2b2b entry: it derives everything internally from the
    genuine source — the selected unit's exact d3b child-input bytes
    and canonical reference through the unchanged d4b1 deriver, the
    complete d3b source-payload digest through the unchanged d3b
    encoder, and the deterministic ``v3cip_`` publication identity
    inside the seam — and delegates every filesystem fact to the
    narrow private POSIX staging/publication seam over the caller's
    revalidated initialized private root. The returned disposition
    is the sole committed observation, returned only after the
    complete exact-byte, identity, record-chain, single-link, and
    directory-durability verification.
    """

    content = derive_sidecar_child_input_content(completion, unit_ordinal)
    source = encode_sidecar_child_binding_source_payload(completion)
    _publish_private_sidecar_child_input_content(
        root,
        content.payload,
        content.sha256,
        _derive_publication_id(
            source.sha256,
            unit_ordinal,
            content.sha256,
        ),
        source.sha256,
        unit_ordinal,
        content.ref,
    )
    return SidecarChildInputPublicationDisposition.COMMITTED
