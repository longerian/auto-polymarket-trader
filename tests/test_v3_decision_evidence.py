"""V3-09A1: pure decision evidence envelope (trader/decision_evidence.py).

Synthetic, in-memory-only coverage for the Codex-approved frozen slice
plan — an evidence binding envelope, not readiness, replay, or storage:

1. deterministic pure sealing: reseal equals seal, the declared digest
   equals the independently recomputed canonical digest, verification
   succeeds, and equivalent item orderings seal identically;
2. exact bytes are the evidence: byte-different but JSON-semantically
   equal contents bind different artifact and envelope digests, and
   identical bytes reseal identically;
3. identity and role changes change the digest: decision identifier,
   code revision (40- and 64-hex), consumption instant, and the bound
   role set each independently move the digest;
4. all four known roles seal with no missing roles, and the role
   vocabulary is exactly configuration/prompt/schema/producer_output;
5. partial evidence stays observable: ``missing_roles`` reports the
   exact unbound known roles, the envelope field set is exactly
   contract_version/identity/items/digest, and no readiness or
   FULL/PARTIAL/NON_REPLAYABLE field exists;
6. duplicate roles, content/artifact digest mismatches, late
   observations, non-UTC or spoofed datetimes, wrong exact types,
   mutable containers, and empty item tuples are rejected fail-closed;
7. verification never trusts the declared digest: a format-valid but
   stale digest, a digest sealed for another identity, and a digest
   sealed for another item set all verify ``False``;
8. unknown roles — hindsight, settlement, and every other raw string
   or foreign enum member — are rejected without coercion;
9. the module's import boundary is statically exact: standard library
   plus only ``trader.agents.contracts.ArtifactRef``, never
   ``trader.persistence.serialization`` or any other trader module.

Every timestamp and identifier is a fixed synthetic literal (repo
revision ``ea18c9dc8a271889dd51231a0bd0a37828554975``); no file, DB,
network, subprocess, producer, or replay execution participates.
L-014 is not complete; this slice binds bytes, it judges nothing.
"""

import ast
import dataclasses
import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from trader.agents.contracts import ArtifactRef, FallbackLayer
from trader.decision_evidence import (
    DECISION_EVIDENCE_CONTRACT_VERSION,
    DECISION_EVIDENCE_ROLES,
    IDENTIFIER_MAX_LENGTH,
    DecisionEvidenceEnvelope,
    DecisionEvidenceItem,
    DecisionEvidenceRole,
    DecisionIdentity,
    recompute_decision_evidence_digest,
    seal_decision_evidence,
    verify_decision_evidence,
)

REPO_REVISION = "ea18c9dc8a271889dd51231a0bd0a37828554975"
REPO_REVISION_64_HEX = "f" * 64

CONSUMED_AT = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
CONFIGURATION_OBSERVED_AT = datetime(2026, 12, 6, 11, 30, tzinfo=UTC)
PROMPT_OBSERVED_AT = datetime(2026, 12, 6, 11, 40, tzinfo=UTC)
SCHEMA_OBSERVED_AT = datetime(2026, 12, 6, 11, 50, tzinfo=UTC)
OUTPUT_OBSERVED_AT = datetime(2026, 12, 6, 11, 55, tzinfo=UTC)

CONFIGURATION_BYTES = (
    b'{"mode":"paper","max_stake_usdc":8,"strategy":"synthetic-fixture"}'
)
PROMPT_BYTES = b"synthetic decision prompt: classify the synthetic fixture input only"
SCHEMA_BYTES = (
    b'{"type":"object","required":["label"],"properties":'
    + b'{"label":{"enum":["a","b"]}}}'
)
PRODUCER_OUTPUT_BYTES = b'{"label":"a","confidence":"low"}'


class _SpoofedUtcDatetime(datetime):
    """Naive subclass claiming a zero offset; exactness must reject it."""

    def utcoffset(self, _tzinfo=None) -> timedelta:
        return timedelta(0)


class _PlainDecisionIdentitySubclass(DecisionIdentity):
    """Ordinary subclass; exactness must reject it."""


def _artifact(ref: str, content: bytes) -> ArtifactRef:
    return ArtifactRef(ref=ref, sha256=hashlib.sha256(content).hexdigest())


def _identity(**overrides) -> DecisionIdentity:
    fields: dict[str, object] = {
        "decision_id": "decision-synthetic-09a-1",
        "code_revision": REPO_REVISION,
        "consumed_at": CONSUMED_AT,
    }
    fields.update(overrides)
    return DecisionIdentity(**fields)


def _item(
    role: DecisionEvidenceRole,
    content: bytes,
    observed_at: datetime,
    ref: str,
) -> DecisionEvidenceItem:
    return DecisionEvidenceItem(
        role=role,
        observed_at=observed_at,
        artifact=_artifact(ref, content),
        content=content,
    )


def _configuration_item(
    content: bytes = CONFIGURATION_BYTES,
) -> DecisionEvidenceItem:
    return _item(
        DecisionEvidenceRole.CONFIGURATION,
        content,
        CONFIGURATION_OBSERVED_AT,
        "synthetic-configuration-1",
    )


def _prompt_item(content: bytes = PROMPT_BYTES) -> DecisionEvidenceItem:
    return _item(
        DecisionEvidenceRole.PROMPT,
        content,
        PROMPT_OBSERVED_AT,
        "synthetic-prompt-1",
    )


def _schema_item() -> DecisionEvidenceItem:
    return _item(
        DecisionEvidenceRole.SCHEMA,
        SCHEMA_BYTES,
        SCHEMA_OBSERVED_AT,
        "synthetic-schema-1",
    )


def _producer_output_item() -> DecisionEvidenceItem:
    return _item(
        DecisionEvidenceRole.PRODUCER_OUTPUT,
        PRODUCER_OUTPUT_BYTES,
        OUTPUT_OBSERVED_AT,
        "synthetic-producer-output-1",
    )


def _all_four_items() -> tuple[DecisionEvidenceItem, ...]:
    return (
        _configuration_item(),
        _prompt_item(),
        _schema_item(),
        _producer_output_item(),
    )


# -- 1. deterministic pure sealing -----------------------------------------


def test_seal_is_deterministic_resealable_and_permutation_stable() -> None:
    identity = _identity()
    items = _all_four_items()

    first = seal_decision_evidence(identity, items)
    second = seal_decision_evidence(identity, items)

    assert first is not second
    assert first == second
    assert first.digest == second.digest
    assert first.contract_version == DECISION_EVIDENCE_CONTRACT_VERSION == 1
    assert first.items == items
    assert first.identity == identity

    assert recompute_decision_evidence_digest(first) == first.digest
    assert verify_decision_evidence(first) is True

    reordered = seal_decision_evidence(identity, tuple(reversed(items)))
    assert reordered.digest == first.digest
    assert verify_decision_evidence(reordered) is True


# -- 2. exact bytes are the evidence ----------------------------------------


def test_semantically_equal_json_but_different_bytes_bind_differently() -> None:
    compact = b'{"a":1,"b":2}'
    rearranged = b'{"b": 2, "a": 1}'
    different_values = b'{"a":1,"b":3}'
    assert json.loads(compact) == json.loads(rearranged)
    assert json.loads(compact) != json.loads(different_values)
    assert compact != rearranged
    compact_artifact = _artifact("synthetic-configuration-1", compact)
    rearranged_artifact = _artifact("synthetic-configuration-1", rearranged)
    assert compact_artifact.sha256 != rearranged_artifact.sha256

    compact_sealed = seal_decision_evidence(
        _identity(), (_configuration_item(compact),)
    )
    rearranged_sealed = seal_decision_evidence(
        _identity(), (_configuration_item(rearranged),)
    )
    different_sealed = seal_decision_evidence(
        _identity(), (_configuration_item(different_values),)
    )

    assert compact_sealed.digest != rearranged_sealed.digest
    assert compact_sealed.digest != different_sealed.digest
    assert verify_decision_evidence(compact_sealed) is True
    assert verify_decision_evidence(rearranged_sealed) is True
    assert verify_decision_evidence(different_sealed) is True

    same_bytes_again = seal_decision_evidence(
        _identity(), (_configuration_item(compact),)
    )
    assert same_bytes_again.digest == compact_sealed.digest


# -- 3. identity and role changes change the digest -------------------------


def test_identity_and_role_changes_change_the_digest() -> None:
    identity = _identity()
    partial = (_configuration_item(), _prompt_item())
    base = seal_decision_evidence(identity, partial)

    other_decision_id = seal_decision_evidence(
        _identity(decision_id="decision-synthetic-09a-2"), partial
    )
    other_code_revision = seal_decision_evidence(
        _identity(code_revision=REPO_REVISION_64_HEX), partial
    )
    other_consumed_at = seal_decision_evidence(
        _identity(consumed_at=CONSUMED_AT + timedelta(seconds=1)),
        partial,
    )
    grown_role_set = seal_decision_evidence(identity, (*partial, _schema_item()))
    other_role_subset = seal_decision_evidence(
        identity, (_schema_item(), _prompt_item())
    )

    for varied in (
        other_decision_id,
        other_code_revision,
        other_consumed_at,
        grown_role_set,
        other_role_subset,
    ):
        assert varied.digest != base.digest
        assert verify_decision_evidence(varied) is True


# -- 4. all four known roles ------------------------------------------------


def test_all_four_roles_seal_with_no_missing_roles() -> None:
    sealed = seal_decision_evidence(_identity(), _all_four_items())

    assert sealed.missing_roles == frozenset()
    assert verify_decision_evidence(sealed) is True
    assert set(DecisionEvidenceRole) == DECISION_EVIDENCE_ROLES
    assert DECISION_EVIDENCE_ROLES == frozenset(
        {
            DecisionEvidenceRole.CONFIGURATION,
            DecisionEvidenceRole.PROMPT,
            DecisionEvidenceRole.SCHEMA,
            DecisionEvidenceRole.PRODUCER_OUTPUT,
        }
    )


# -- 5. partial evidence observability, no readiness ------------------------


def test_partial_missing_roles_stay_observable_without_readiness() -> None:
    sealed = seal_decision_evidence(
        _identity(), (_configuration_item(), _prompt_item())
    )

    assert sealed.missing_roles == frozenset(
        {DecisionEvidenceRole.SCHEMA, DecisionEvidenceRole.PRODUCER_OUTPUT}
    )
    assert verify_decision_evidence(sealed) is True
    assert isinstance(sealed.missing_roles, frozenset)

    three_of_four = seal_decision_evidence(
        _identity(),
        (_configuration_item(), _prompt_item(), _schema_item()),
    )
    assert three_of_four.missing_roles == frozenset(
        {DecisionEvidenceRole.PRODUCER_OUTPUT}
    )

    assert {field.name for field in dataclasses.fields(DecisionEvidenceEnvelope)} == {
        "contract_version",
        "identity",
        "items",
        "digest",
    }
    assert not hasattr(sealed, "readiness")
    assert not hasattr(DecisionEvidenceRole, "FULL")
    assert not hasattr(DecisionEvidenceRole, "PARTIAL")
    assert not hasattr(DecisionEvidenceRole, "NON_REPLAYABLE")


# -- 6. fail-closed structural rejections -----------------------------------


def test_duplicate_roles_are_rejected() -> None:
    identity = _identity()
    duplicate = _item(
        DecisionEvidenceRole.PROMPT,
        b"synthetic other prompt bytes",
        PROMPT_OBSERVED_AT,
        "synthetic-prompt-2",
    )
    items = (_prompt_item(), duplicate)

    with pytest.raises(ValueError, match="items must not repeat a role"):
        DecisionEvidenceEnvelope(
            DECISION_EVIDENCE_CONTRACT_VERSION, identity, items, "0" * 64
        )
    with pytest.raises(ValueError, match="items must not repeat a role"):
        seal_decision_evidence(identity, items)


def test_content_not_matching_artifact_sha256_is_rejected() -> None:
    declared = ArtifactRef(ref="synthetic-configuration-1", sha256="0" * 64)
    with pytest.raises(ValueError, match="content must match the artifact"):
        DecisionEvidenceItem(
            role=DecisionEvidenceRole.CONFIGURATION,
            observed_at=CONFIGURATION_OBSERVED_AT,
            artifact=declared,
            content=CONFIGURATION_BYTES,
        )

    swapped = _item(
        DecisionEvidenceRole.PROMPT,
        PROMPT_BYTES,
        PROMPT_OBSERVED_AT,
        "synthetic-prompt-1",
    )
    assert swapped.artifact.sha256 != hashlib.sha256(CONFIGURATION_BYTES).hexdigest()
    # Construction itself fail-closes on the hash mismatch, so the
    # seal call underneath is defense in depth: it only runs if the
    # constructor gate ever opens.
    with pytest.raises(ValueError, match="content must match the artifact"):
        mismatched = DecisionEvidenceItem(
            role=DecisionEvidenceRole.CONFIGURATION,
            observed_at=CONFIGURATION_OBSERVED_AT,
            artifact=swapped.artifact,
            content=CONFIGURATION_BYTES,
        )
        seal_decision_evidence(_identity(), (mismatched,))


def test_observed_at_after_consumed_at_is_rejected() -> None:
    late = DecisionEvidenceItem(
        role=DecisionEvidenceRole.CONFIGURATION,
        observed_at=CONSUMED_AT + timedelta(microseconds=1),
        artifact=_artifact("synthetic-configuration-1", CONFIGURATION_BYTES),
        content=CONFIGURATION_BYTES,
    )

    with pytest.raises(
        ValueError, match="observed_at cannot be after identity consumed_at"
    ):
        seal_decision_evidence(_identity(), (late,))
    with pytest.raises(
        ValueError, match="observed_at cannot be after identity consumed_at"
    ):
        DecisionEvidenceEnvelope(
            DECISION_EVIDENCE_CONTRACT_VERSION,
            _identity(),
            (late,),
            "0" * 64,
        )

    boundary = _item(
        DecisionEvidenceRole.CONFIGURATION,
        CONFIGURATION_BYTES,
        CONSUMED_AT,
        "synthetic-configuration-1",
    )
    sealed = seal_decision_evidence(_identity(), (boundary,))
    assert verify_decision_evidence(sealed) is True


@pytest.mark.parametrize(
    "field",
    ["consumed_at", "observed_at"],
)
@pytest.mark.parametrize(
    "value",
    [
        datetime(2026, 12, 6, 11, 45),
        datetime(2026, 12, 6, 20, 0, tzinfo=timezone(timedelta(hours=8))),
        datetime(2026, 12, 6, 7, 0, tzinfo=timezone(timedelta(hours=-5))),
        _SpoofedUtcDatetime(2026, 12, 6, 11, 45),
        "2026-12-06T11:45:00Z",
    ],
    ids=["naive", "beijing-offset", "new-york-offset", "spoofed", "string"],
)
def test_non_utc_datetimes_are_rejected(field: str, value: object) -> None:
    with pytest.raises(ValueError, match=f"{field} must be a UTC-aware"):
        if field == "consumed_at":
            DecisionIdentity(
                decision_id="decision-synthetic-09a-1",
                code_revision=REPO_REVISION,
                consumed_at=value,  # type: ignore[arg-type]
            )
        else:
            DecisionEvidenceItem(
                role=DecisionEvidenceRole.CONFIGURATION,
                observed_at=value,  # type: ignore[arg-type]
                artifact=_artifact("synthetic-configuration-1", CONFIGURATION_BYTES),
                content=CONFIGURATION_BYTES,
            )


@pytest.mark.parametrize(
    "content",
    [
        bytearray(CONFIGURATION_BYTES),
        memoryview(CONFIGURATION_BYTES),
        CONFIGURATION_BYTES.decode("utf-8"),
    ],
    ids=["bytearray", "memoryview", "str"],
)
def test_non_exact_bytes_content_is_rejected(content: object) -> None:
    with pytest.raises(ValueError, match="content must be exact bytes"):
        DecisionEvidenceItem(
            role=DecisionEvidenceRole.CONFIGURATION,
            observed_at=CONFIGURATION_OBSERVED_AT,
            artifact=_artifact("synthetic-configuration-1", CONFIGURATION_BYTES),
            content=content,  # type: ignore[arg-type]
        )


class _BytesSubclass(bytes):
    """Ordinary bytes subclass; exactness must reject it."""


def test_bytes_subclass_content_is_rejected() -> None:
    with pytest.raises(ValueError, match="content must be exact bytes"):
        DecisionEvidenceItem(
            role=DecisionEvidenceRole.CONFIGURATION,
            observed_at=CONFIGURATION_OBSERVED_AT,
            artifact=_artifact("synthetic-configuration-1", CONFIGURATION_BYTES),
            content=_BytesSubclass(CONFIGURATION_BYTES),
        )


def test_inexact_envelope_component_types_are_rejected() -> None:
    identity = _identity()
    items = (_configuration_item(),)
    digest = "0" * 64

    with pytest.raises(ValueError, match="contract_version must be exactly"):
        DecisionEvidenceEnvelope(True, identity, items, digest)
    with pytest.raises(ValueError, match="contract_version must be exactly"):
        DecisionEvidenceEnvelope(2, identity, items, digest)
    with pytest.raises(ValueError, match="contract_version must be exactly"):
        DecisionEvidenceEnvelope(
            "1",  # type: ignore[arg-type]
            identity,
            items,
            digest,
        )
    with pytest.raises(ValueError, match="identity must be a Decision"):
        DecisionEvidenceEnvelope(
            DECISION_EVIDENCE_CONTRACT_VERSION,
            _PlainDecisionIdentitySubclass(
                decision_id="decision-synthetic-09a-1",
                code_revision=REPO_REVISION,
                consumed_at=CONSUMED_AT,
            ),
            items,
            digest,
        )
    with pytest.raises(ValueError, match="items must be a tuple"):
        DecisionEvidenceEnvelope(
            DECISION_EVIDENCE_CONTRACT_VERSION,
            identity,
            list(items),
            digest,  # type: ignore[arg-type]
        )
    with pytest.raises(ValueError, match="items must be DecisionEvidenceItem values"):
        DecisionEvidenceEnvelope(
            DECISION_EVIDENCE_CONTRACT_VERSION,
            identity,
            (*items, "producer_output"),  # type: ignore[arg-type]
            digest,
        )
    with pytest.raises(ValueError, match="items must not be empty"):
        DecisionEvidenceEnvelope(
            DECISION_EVIDENCE_CONTRACT_VERSION, identity, (), digest
        )
    with pytest.raises(ValueError, match="items must be a tuple"):
        seal_decision_evidence(identity, list(items))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="identity must be a Decision"):
        seal_decision_evidence(
            _PlainDecisionIdentitySubclass(
                decision_id="decision-synthetic-09a-1",
                code_revision=REPO_REVISION,
                consumed_at=CONSUMED_AT,
            ),
            items,
        )


def test_identity_field_boundaries_are_rejected() -> None:
    good = {
        "decision_id": "decision-synthetic-09a-1",
        "code_revision": REPO_REVISION,
        "consumed_at": CONSUMED_AT,
    }

    with pytest.raises(ValueError, match="decision_id must be a canonical"):
        DecisionIdentity(**{**good, "decision_id": ""})
    with pytest.raises(ValueError, match="decision_id must be a canonical"):
        DecisionIdentity(**{**good, "decision_id": "has space"})
    with pytest.raises(ValueError, match="decision_id must be a canonical"):
        DecisionIdentity(**{**good, "decision_id": "a" * 257})
    assert (
        DecisionIdentity(
            **{**good, "decision_id": "a" * IDENTIFIER_MAX_LENGTH}
        ).decision_id
        == "a" * IDENTIFIER_MAX_LENGTH
    )

    for bad_revision in (
        "e" * 39,
        "e" * 41,
        REPO_REVISION.upper(),
        "z" * 40,
        12345,
    ):
        with pytest.raises(ValueError, match="code_revision must be a"):
            DecisionIdentity(**{**good, "code_revision": bad_revision})

    assert (
        _identity(code_revision=REPO_REVISION_64_HEX).code_revision
        == REPO_REVISION_64_HEX
    )


def test_records_are_frozen_against_mutation() -> None:
    sealed = seal_decision_evidence(_identity(), _all_four_items())

    with pytest.raises(dataclasses.FrozenInstanceError):
        sealed.digest = "0" * 64  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        sealed.items = sealed.items[:1]  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        sealed.items[0].content = b"tampered"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        sealed.identity.decision_id = "tampered"  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        sealed.identity.consumed_at = (  # type: ignore[misc]
            CONSUMED_AT + timedelta(hours=1)
        )


# -- 7. verification never trusts the declared digest ------------------------


def test_wrong_digest_and_stale_identity_fail_verification() -> None:
    identity = _identity()
    items = (_configuration_item(), _prompt_item())
    sealed = seal_decision_evidence(identity, items)
    assert verify_decision_evidence(sealed) is True

    wrong_digest = dataclasses.replace(sealed, digest="0" * 64)
    assert wrong_digest.digest != sealed.digest
    assert recompute_decision_evidence_digest(wrong_digest) == sealed.digest
    assert verify_decision_evidence(wrong_digest) is False

    other_identity = _identity(decision_id="decision-synthetic-09a-2")
    stale_identity = DecisionEvidenceEnvelope(
        DECISION_EVIDENCE_CONTRACT_VERSION,
        other_identity,
        items,
        sealed.digest,
    )
    assert stale_identity.identity != sealed.identity
    assert verify_decision_evidence(stale_identity) is False

    subset_sealed = seal_decision_evidence(identity, items[:1])
    stale_items = DecisionEvidenceEnvelope(
        DECISION_EVIDENCE_CONTRACT_VERSION,
        identity,
        items,
        subset_sealed.digest,
    )
    assert stale_items.digest != sealed.digest
    assert verify_decision_evidence(stale_items) is False

    with pytest.raises(ValueError, match="digest must be a lowercase"):
        dataclasses.replace(sealed, digest="0" * 63)
    with pytest.raises(ValueError, match="digest must be a lowercase"):
        dataclasses.replace(sealed, digest="A" * 64)

    with pytest.raises(ValueError, match="envelope must be a DecisionEvidenceEnvelope"):
        recompute_decision_evidence_digest(sealed.items)  # type: ignore[arg-type]


# -- 8. unknown, hindsight, and settlement roles are rejected ----------------


@pytest.mark.parametrize(
    "role",
    ["hindsight", "settlement", "outcome", "FULL", "configuration "],
)
def test_unknown_role_strings_are_rejected_without_coercion(
    role: str,
) -> None:
    with pytest.raises(ValueError, match="role must be a DecisionEvidence"):
        DecisionEvidenceItem(
            role=role,  # type: ignore[arg-type]
            observed_at=CONFIGURATION_OBSERVED_AT,
            artifact=_artifact("synthetic-configuration-1", CONFIGURATION_BYTES),
            content=CONFIGURATION_BYTES,
        )


@pytest.mark.parametrize("role", ["hindsight", "settlement", "FULL"])
def test_role_vocabulary_lookup_rejects_absent_labels(role: str) -> None:
    with pytest.raises(ValueError):
        DecisionEvidenceRole(role)


def test_foreign_enum_member_is_rejected_as_a_role() -> None:
    with pytest.raises(ValueError, match="role must be a DecisionEvidence"):
        DecisionEvidenceItem(
            role=FallbackLayer.NONE,  # type: ignore[arg-type]
            observed_at=CONFIGURATION_OBSERVED_AT,
            artifact=_artifact("synthetic-configuration-1", CONFIGURATION_BYTES),
            content=CONFIGURATION_BYTES,
        )


# -- 9. static import boundary ----------------------------------------------


MODULE_PATH = Path(__file__).resolve().parents[1] / "trader" / "decision_evidence.py"
ALLOWED_STDLIB_IMPORTS = {
    "base64",
    "dataclasses",
    "datetime",
    "enum",
    "hashlib",
    "hmac",
    "json",
    "typing",
}


def _imported_modules(tree: ast.Module) -> set[str]:
    """Collect every module path the tree's imports can bind."""

    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add("<relative>" if node.level else (node.module or ""))
    return names


def test_module_imports_are_stdlib_plus_frozen_contracts_only() -> None:
    tree = ast.parse(MODULE_PATH.read_text(encoding="utf-8"), filename=str(MODULE_PATH))
    names = _imported_modules(tree)

    allowed = ALLOWED_STDLIB_IMPORTS | {"trader.agents.contracts"}
    assert {name for name in names if name not in allowed} == set()
    assert "trader.agents.contracts" in names
    assert not any(name.startswith("trader.persistence") for name in names), (
        "the pure module must not import trader.persistence.serialization"
    )
    assert not any(
        name.startswith("trader.") and name != "trader.agents.contracts"
        for name in names
    )


def test_import_boundary_checker_flags_synthetic_evasions() -> None:
    tree = ast.parse(
        "from trader.agents.contracts import ArtifactRef\n"
        "from trader.persistence.serialization import canonical_json\n"
        "import hashlib, requests\n"
        "from . import sibling\n"
    )
    names = _imported_modules(tree)
    allowed = ALLOWED_STDLIB_IMPORTS | {"trader.agents.contracts"}
    assert {name for name in names if name not in allowed} == {
        "trader.persistence.serialization",
        "requests",
        "<relative>",
    }
