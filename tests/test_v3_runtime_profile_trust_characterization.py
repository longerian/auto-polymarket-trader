"""V3-04V3d4c5d2 runtime profile trust characterization tests.

Deterministic, store-free characterization of the frozen decision
record ``docs/architecture/2026-10-22-v3-04v3d4c5d2-runtime-profile-
trust-adr.md``: the V2b ``OpenClawRuntimeProfileEvidence`` fingerprint
is storage/content integrity only — it is an unkeyed, publicly
reproducible content hash that authenticates no issuer and no live
runtime, so the durable d4c5d1 INTENT stays fail-closed until the
owner chooses a trusted evidence anchor.

Only the not-yet-pinned facts are tested here:

(a) the fingerprint is derivable by any party from the public field
    values alone — the covered payload carries no issuer, credential,
    key, or signature material — and arbitrary attacker-chosen content
    (own profile id, own models, own tools, own window, fabricated
    source proof) mints a self-consistent value that construction
    accepts, with no secret, trusted source, route snapshot, or
    gateway involved anywhere in the mint;
(b) the value is provenance-free: its field set has no origin/issuer/
    signature field, and identical content built independently is
    fully indistinguishable (equal value, hash, fingerprint, and
    repr) — so nothing at the value level separates a forged from a
    genuine source proof;
(c) the module defines no concrete production profile-evidence source
    or verifier: the only ``read``/``verify`` definitions in
    ``trader.agents.backends.openclaw_route`` are the two structural
    Protocol port stubs themselves (plus the unrelated four-argument
    gateway execution-evidence ``verify`` of the route-proof
    decorator), so no trusted authenticator ships in code today.

Neighboring facts are already pinned by
``tests/test_v3_openclaw_route_binding.py`` and are deliberately not
duplicated: digest correctness and profile-dependence
(``test_evidence_fingerprint_matches_the_documented_oracle``),
field coverage and ordering
(``test_evidence_fingerprint_covers_every_field_in_order``),
fail-closed shapes and corrupt-digest rejection
(``test_evidence_rejects_non_exact_fields_and_shapes``), structural
port injection with fakes
(``test_source_and_verifier_protocols_are_structural``,
``test_facade_fields_are_injected_ports_only``), the facade's
equality/freshness ownership
(``test_profile_evidence_matrix_fails_closed_before_transport``,
``test_permissive_verifier_cannot_make_mismatched_evidence_eligible``
), the verifier's sole authority over source-proof authentication
(``test_source_proof_authentication_belongs_to_the_verifier``), and
the exact public surface (``test_route_module_public_surface_is_exact``).

No DB, filesystem beyond imported versioned modules, environment,
network, provider, gateway, transport, credential, or runtime
dependency is touched; every value here is a fake. Pure runtime
introspection (``vars``/``inspect``) replaces source-file reads.
"""

import dataclasses
import inspect
import json
from datetime import UTC, datetime
from hashlib import sha256
from typing import Protocol

import pytest

from trader.agents.backends import openclaw_route as route_module
from trader.agents.backends.openclaw_route import (
    OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA,
    OpenClawRuntimeProfileEvidence,
)
from trader.agents.contracts import (
    ArtifactRef,
    ModelIdentity,
    ToolCapability,
    ToolPolicy,
)

pytestmark = pytest.mark.v3_characterization


# ---------------------------------------------------------------------------
# Attacker-side derivation: the documented public digest payload, rebuilt
# from the public field values alone. No module-private helper, no secret,
# no credential, and no trusted source participates.
# ---------------------------------------------------------------------------


def _public_digest_payload(
    profile_id: str,
    primary_model: ModelIdentity,
    native_fallbacks: tuple[ModelIdentity, ...],
    tool_policy: ToolPolicy,
    observed_at: datetime,
    valid_until: datetime,
    source_proof: ArtifactRef,
) -> dict:
    return {
        "$schema": OPENCLAW_PROFILE_EVIDENCE_FINGERPRINT_SCHEMA,
        "profile_id": profile_id,
        "primary_model": {
            "provider": primary_model.provider,
            "model": primary_model.model,
        },
        "native_fallbacks": [
            {"provider": model.provider, "model": model.model}
            for model in native_fallbacks
        ],
        "tool_capabilities": [
            capability.value for capability in tool_policy.capabilities
        ],
        "observed_at": observed_at.isoformat(),
        "valid_until": valid_until.isoformat(),
        "source_proof": {"ref": source_proof.ref, "sha256": source_proof.sha256},
    }


def _public_digest(payload: dict) -> str:
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


def _mint(
    profile_id: str,
    primary_model: ModelIdentity,
    native_fallbacks: tuple[ModelIdentity, ...],
    tool_policy: ToolPolicy,
    observed_at: datetime,
    valid_until: datetime,
    source_proof: ArtifactRef,
) -> OpenClawRuntimeProfileEvidence:
    """Construct evidence using only the attacker-side public digest."""

    payload = _public_digest_payload(
        profile_id,
        primary_model,
        native_fallbacks,
        tool_policy,
        observed_at,
        valid_until,
        source_proof,
    )
    return OpenClawRuntimeProfileEvidence(
        profile_id=profile_id,
        primary_model=primary_model,
        native_fallbacks=native_fallbacks,
        tool_policy=tool_policy,
        observed_at=observed_at,
        valid_until=valid_until,
        source_proof=source_proof,
        evidence_fingerprint=_public_digest(payload),
    )


# ---------------------------------------------------------------------------
# (a) The fingerprint is an unkeyed publicly reproducible content hash
# ---------------------------------------------------------------------------


def test_forged_content_mints_self_consistently_with_no_secret() -> None:
    forged_fields = dict(
        profile_id="attacker-chosen-profile",
        primary_model=ModelIdentity(provider="attacker", model="attacker-model"),
        native_fallbacks=(
            ModelIdentity(provider="attacker", model="attacker-fallback"),
        ),
        tool_policy=ToolPolicy((ToolCapability.WEB_SEARCH, ToolCapability.WEB_FETCH)),
        observed_at=datetime(2026, 10, 22, 0, 0, tzinfo=UTC),
        valid_until=datetime(2026, 10, 22, 1, 0, tzinfo=UTC),
        source_proof=ArtifactRef(ref="attacker/fabricated-proof.json", sha256="c" * 64),
    )
    payload = _public_digest_payload(**forged_fields)
    # The covered payload is exactly the public field values: no
    # issuer, credential, key, signature, or provenance field exists
    # in the derivation.
    assert set(payload) == {
        "$schema",
        "profile_id",
        "primary_model",
        "native_fallbacks",
        "tool_capabilities",
        "observed_at",
        "valid_until",
        "source_proof",
    }
    digest = _public_digest(payload)
    # The mint needs no secret, trusted source, route snapshot, or
    # gateway: the attacker-computed digest is accepted verbatim.
    evidence = _mint(**forged_fields)
    assert type(evidence) is OpenClawRuntimeProfileEvidence
    assert evidence.evidence_fingerprint == digest


# ---------------------------------------------------------------------------
# (b) The value carries no provenance: identical content is
# indistinguishable regardless of who constructed it
# ---------------------------------------------------------------------------


def test_equal_content_evidence_is_provenance_free() -> None:
    field_names = {
        field.name for field in dataclasses.fields(OpenClawRuntimeProfileEvidence)
    }
    # No origin, issuer, signer, or provenance field can exist.
    assert field_names == {
        "profile_id",
        "primary_model",
        "native_fallbacks",
        "tool_policy",
        "observed_at",
        "valid_until",
        "source_proof",
        "evidence_fingerprint",
    }
    kwargs = dict(
        profile_id="polymarket-judge-a",
        primary_model=ModelIdentity(provider="kimi", model="k3"),
        native_fallbacks=(ModelIdentity(provider="zai", model="glm-5.2"),),
        tool_policy=ToolPolicy((ToolCapability.READ_INPUT,)),
        observed_at=datetime(2026, 9, 25, 7, 0, tzinfo=UTC),
        valid_until=datetime(2026, 9, 25, 12, 0, tzinfo=UTC),
        source_proof=ArtifactRef(
            ref="profiles/openclaw-profiles.json", sha256="a" * 64
        ),
    )
    first = _mint(**kwargs)
    second = _mint(**kwargs)
    assert first == second
    assert hash(first) == hash(second)
    assert first.evidence_fingerprint == second.evidence_fingerprint
    assert repr(first) == repr(second)
    # A different source proof is another perfectly ordinary value of
    # the same shape: nothing in the value model marks, validates, or
    # rejects it — telling a forged proof from a genuine one at the
    # value level is impossible (that authority is the injected
    # verifier's alone, pinned by the cited route-binding tests).
    forged_proof = dict(kwargs)
    forged_proof["source_proof"] = ArtifactRef(
        ref="attacker/fabricated-proof.json", sha256="c" * 64
    )
    with_forged_proof = _mint(**forged_proof)
    assert type(with_forged_proof) is type(first)
    assert with_forged_proof != first


# ---------------------------------------------------------------------------
# (c) No concrete production source/verifier is defined in the module
# ---------------------------------------------------------------------------


def test_module_defines_no_concrete_profile_evidence_source_or_verifier() -> None:
    source_port = route_module.OpenClawRuntimeProfileEvidenceSource
    verifier_port = route_module.OpenClawRuntimeProfileEvidenceVerifier
    assert issubclass(source_port, Protocol)
    assert issubclass(verifier_port, Protocol)
    # Every read/verify definition inside the module: (class, name,
    # arity beyond self).
    providers = []
    for value in vars(route_module).values():
        if not isinstance(value, type):
            continue
        if value.__module__ != route_module.__name__:
            continue
        for name in ("read", "verify"):
            method = vars(value).get(name)
            if method is None:
                continue
            arity = len(inspect.signature(method).parameters) - 1
            providers.append((value, name, arity))
    # The only one-argument read/verify definitions are the two
    # Protocol port stubs themselves: no concrete production source
    # or authenticator ships in this module.
    read_providers = [entry for entry in providers if entry[1] == "read"]
    assert read_providers == [(source_port, "read", 1)]
    one_argument_verifiers = [
        entry for entry in providers if entry[1] == "verify" and entry[2] == 1
    ]
    assert one_argument_verifiers == [(verifier_port, "verify", 1)]
    # Any other verify is the route-proof decorator's four-argument
    # gateway execution-evidence contract — a different port, never
    # the profile-evidence authenticator.
    for cls, name, arity in providers:
        if (cls, name) in ((source_port, "read"), (verifier_port, "verify")):
            continue
        assert (name, arity) == ("verify", 4)
