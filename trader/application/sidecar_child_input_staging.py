"""V3-04V3d4b2b2a source-bound child-input owned staging.

One isolated application module over the frozen owned-staging plan
``docs/architecture/2026-10-20-v3-04v3d4b2b2a-child-input-owned-staging-plan.md``
and the binding d4b2b1 publication protocol: it exposes exactly one
public operation,
``stage_sidecar_child_input_content(root, completion, unit_ordinal)``,
which accepts only a genuine original or reconciled V3-04V3c4c2
``COMMITTED`` completion, one exact built-in integer unit ordinal
present exactly once in the complete projected descriptor inventory,
and one explicit initialized private root path — and nothing else.
No caller may supply or override bytes, a digest, a ref, a nonce, an
intent, a destination leaf, a handle, a time, or an identity: every
fact is freshly derived inside, through the unchanged d4b1 deriver
``derive_sidecar_child_input_content`` for the selected unit's exact
d3b child-input bytes and through the unchanged d3b whole-batch
source-payload encoder for the complete source digest. Reconciled
sources are never promoted to current-parent reads or execution
capabilities.

The deterministic publication identity is the frozen d4b2b1 tuple
identity — ``v3cip_`` plus SHA-256 over the canonical UTF-8 JSON
array of the ordered tuple of the fixed identity domain marker, the
complete d3b source-payload SHA-256, the exact unit ordinal, and the
exact child-input SHA-256 — computed inside the persistence seam and
never accepted from a caller. Every filesystem fact is delegated to
the narrow private
POSIX staging seam
``trader.persistence.sidecar_child_input_staging_store``: the
private root is revalidated and reopened through pinned no-follow
descriptors, the digest-derived shard created exclusively, the exact
d3b bytes staged under one fresh 128-bit OS-CSPRNG nonce, and the
exact canonical ownership intent published by atomic same-directory
no-replace hard link with the frozen fsync order. Recovery is the
one bounded frozen continuation; an orphan temporary, a pre-existing
canonical content leaf, a commit record, a foreign intent, or any
drift is a fixed value-free refusal with every file preserved.

The only normal result is the fixed value-only
``OWNED_NOT_PUBLISHED`` disposition: the durable intent owns a
staged payload under this protocol. It is not a child input at the
canonical path, not a readable d4b1 content leaf, not a
registration, and not an execution capability, and it carries no
payload bytes, ref, digest, nonce, path, or reusable capability. No
canonical content leaf is created, linked, removed, repaired, or
adopted by this operation; no commit record is read or written; and
no ``COMMITTED`` publication result exists anywhere on this surface —
the content and commit publication authority is the separately
reviewed d4b2b2b gate. On Windows the operation fails with the one
fixed durability rejection before the first filesystem mutation.

Failures keep their established fixed value-free typed categories
with suppressed cause and context: the d4b1/d3b derivation
rejections for a non-genuine source or a bad ordinal, and the d4b2b1
root-store rejection for a refused, uninitialized, incomplete,
pending, or conflicting private root, plus the staging seam's own
typed staging rejection for a conflict, an unowned temporary, or an
unsupported durability platform. No path, identity, publication id,
nonce, digest, payload, or hostile value is ever rendered.

This module imports only the standard library, the unchanged d4b1
content deriver, the pure d3b source-payload encoder, the public
pure c4c2 committed result type, and the one private staging
filesystem seam; it performs no database, network, subprocess,
environment, or clock access — the persistence layer's advisory
namespace lock is an in-process kernel call and never launches a
process — and it must not be imported by any scheduler, runtime,
Product Control, CLI, UI, V2, or trading module.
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
    _PUBLICATION_ID_PREFIX,
    _PUBLICATION_IDENTITY_SCHEMA,
    _derive_publication_id,
    _stage_private_sidecar_child_input_content,
)

#: The frozen identity domain marker of the deterministic publication
#: identity, restated from the staging seam as public contract data.
SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA = _PUBLICATION_IDENTITY_SCHEMA

#: The one fixed opaque prefix of every publication identity.
SIDECAR_CHILD_INPUT_PUBLICATION_ID_PREFIX = _PUBLICATION_ID_PREFIX

#: The exact schema marker of the versioned ownership-intent record
#: this operation durably publishes — the one record format of the
#: d4b2b2a ceiling.
SIDECAR_CHILD_INPUT_PUBLICATION_INTENT_SCHEMA = (
    "v3.sidecar-child-input-publication-intent.v1"
)


class SidecarChildInputStagingDisposition(StrEnum):
    """The one fixed value-only owned-staging disposition.

    ``OWNED_NOT_PUBLISHED`` states exactly what this slice proves:
    the exact ownership intent is durable, its nonce-bound staged
    payload is proven exact by bytes, size, digest, and stable
    identity, and the shard directory has been fsynced. It is pure
    data with zero authority — no payload bytes, ref, digest, nonce,
    path, or reusable capability is carried, and it is never a
    statement that a child input exists at the canonical path, is
    readable through d4b1, is registered, or is executable. The
    closed vocabulary holds exactly this one member: no ``COMMITTED``
    — or any other publication, content, or commit disposition — can
    be produced by, constructed through, or confused with this type
    anywhere in this slice; that authority is the separately
    reviewed d4b2b2b gate.
    """

    OWNED_NOT_PUBLISHED = "owned_not_published"


def stage_sidecar_child_input_content(
    root: object,
    completion: SidecarSpawnCompletionResult,
    unit_ordinal: object,
) -> SidecarChildInputStagingDisposition:
    """Stage one genuine unit's exact bytes under a durable intent.

    The one d4b2b2a entry: it derives everything internally from the
    genuine source — the selected unit's exact d3b child-input bytes
    and canonical reference through the unchanged d4b1 deriver, the
    complete d3b source-payload digest through the unchanged d3b
    encoder, and the deterministic ``v3cip_`` publication identity
    inside the seam — and delegates every filesystem fact to the
    narrow private POSIX staging seam over the caller's revalidated
    initialized private root. The returned disposition is only the
    owned-staging observation; it publishes no content leaf, writes
    no commit record, and is never a committed publication fact.
    """

    content = derive_sidecar_child_input_content(completion, unit_ordinal)
    source = encode_sidecar_child_binding_source_payload(completion)
    _stage_private_sidecar_child_input_content(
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
    return SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
