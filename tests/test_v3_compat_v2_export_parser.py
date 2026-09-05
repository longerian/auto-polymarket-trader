"""V3-01E1: legacy V2 candidate export parser (trader/compat/).

Coverage for the pure bytes-in/DTO-out boundary: a valid parse with both
typed evidence and preserved nullable/invalid scalar evidence, empty
exports, non-interpretation of ``observed_required_action``, payload and
digest type/mismatch rejection, exact verified ``payload_sha256``
provenance on the parsed export (validated as lowercase hex64 on direct
construction), malformed UTF-8/JSON, non-standard JSON constants, and
non-finite exponent-overflow scalars in nested legacy fields (finite
float evidence stays preserved verbatim),
duplicate object keys at every structured level, exact
envelope/record/legacy key shapes, wrong ``$schema`` constants, canonical
envelope UTC enforcement, provenance (source ref/hash, snapshot hash)
validation, snapshot-hash tampering (including direct construction of a
``V2CandidateObservation`` whose legacy record breaks the fingerprint
invariant), duplicate ``source_ref`` and
duplicate proven ``(workflow_id, candidate_key)`` rejection (unproven
identity duplicates stay importable), frozen/slots result records with
tuple records and fail-closed direct construction, and the AST dependency
boundary: ``trader/compat`` imports no V2 production module
(operations/storage/automation/cli) and only the exact allowed trader
modules — its own package, ``trader.domain.candidate``, and the pure
``trader.persistence.legacy_import``/``serialization`` modules, proven by
a synthetic rejected ``trader.persistence.repository`` import — and no V2
production module imports ``trader/compat``.

The parser performs no database read/write, routing, or authority change
in this phase; the deterministic comparison is V3-01E2.
"""

import ast
import dataclasses
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.compat import (
    V2_CANDIDATE_EXPORT_SCHEMA,
    V2CandidateExport,
    V2CandidateObservation,
    parse_v2_candidate_export,
)
from trader.domain.candidate import CandidateState, TerminalReason
from trader.persistence.legacy_import import (
    LegacyCandidateExport,
    legacy_record_json,
    legacy_semantic_fingerprint,
)

NOW = datetime(2026, 9, 4, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 9, 4, 12, 30, 30, 123456, tzinfo=UTC)
EXPORTED_AT = "2026-09-05T01:30:00Z"


def _legacy_record(**overrides) -> LegacyCandidateExport:
    values = {
        "source_ref": "v2-export/run-2026-09-04/m001",
        "source_hash": "b" * 64,
        "workflow_id": "workflow-1",
        "candidate_key": "m001",
        "market_id": "market-1",
        "event_id": "event-1",
        "state": CandidateState.NO_TRADE,
        "version": 3,
        "terminal_reason": TerminalReason(
            "representative_terminal", "no-trade window closed"
        ),
        "strategy_id": None,
        "approval_fingerprint": None,
        "created_at": NOW,
        "updated_at": LATER,
        "snapshot_hash": "0" * 64,
    }
    values.update(overrides)
    draft = LegacyCandidateExport(**values)
    return dataclasses.replace(
        draft, snapshot_hash=legacy_semantic_fingerprint(draft)
    )


def _record_payload(record: LegacyCandidateExport, observed="none") -> dict:
    return {
        "legacy": json.loads(legacy_record_json(record)),
        "observed_required_action": observed,
    }


def _document(records=()) -> dict:
    return {
        "$schema": V2_CANDIDATE_EXPORT_SCHEMA,
        "export_id": "export-1",
        "exported_at": EXPORTED_AT,
        "records": list(records),
    }


def _parse(document: dict) -> V2CandidateExport:
    payload = json.dumps(document, separators=(",", ":")).encode("utf-8")
    return parse_v2_candidate_export(
        payload, hashlib.sha256(payload).hexdigest()
    )


def _parse_text(text: str) -> V2CandidateExport:
    payload = text.encode("utf-8")
    return parse_v2_candidate_export(
        payload, hashlib.sha256(payload).hexdigest()
    )


def test_valid_parse_returns_typed_export_and_observations():
    typed = _legacy_record()
    preserved = _legacy_record(
        source_ref="v2-export/run-2026-09-04/m002",
        candidate_key=None,
        workflow_id="  ",
        market_id=None,
        event_id=None,
        state="corrupted_state",
        version=None,
        terminal_reason=None,
        strategy_id="strategy-or-not",
        approval_fingerprint=None,
        created_at="2026-09-04 12:00",
        updated_at="not-a-timestamp",
    )

    parsed = _parse(
        _document(
            [
                _record_payload(typed, observed="none"),
                _record_payload(preserved, observed=None),
            ]
        )
    )

    assert isinstance(parsed, V2CandidateExport)
    assert parsed.schema == V2_CANDIDATE_EXPORT_SCHEMA
    assert parsed.export_id == "export-1"
    assert parsed.exported_at == datetime(2026, 9, 5, 1, 30, tzinfo=UTC)
    assert isinstance(parsed.records, tuple)
    assert len(parsed.records) == 2

    first, second = parsed.records
    assert isinstance(first, V2CandidateObservation)
    assert first.observed_required_action == "none"
    assert first.legacy == typed
    assert first.legacy.state is CandidateState.NO_TRADE
    assert first.legacy.terminal_reason == TerminalReason(
        "representative_terminal", "no-trade window closed"
    )
    assert first.legacy.created_at == NOW
    assert first.legacy.updated_at == LATER  # microseconds round-trip

    # Preserved evidence: nullable/invalid scalars stay verbatim, never
    # inferred or repaired, and the snapshot still verifies.
    assert second.observed_required_action is None
    assert second.legacy == preserved
    assert second.legacy.state == "corrupted_state"
    assert second.legacy.version is None
    assert second.legacy.candidate_key is None
    assert second.legacy.workflow_id == "  "
    assert second.legacy.created_at == "2026-09-04 12:00"
    assert second.legacy.updated_at == "not-a-timestamp"
    assert (
        legacy_semantic_fingerprint(second.legacy)
        == second.legacy.snapshot_hash
        == preserved.snapshot_hash
    )
    assert legacy_record_json(second.legacy) == legacy_record_json(preserved)


def test_empty_records_export_is_valid():
    parsed = _parse(_document())

    assert parsed.records == ()
    assert parsed.exported_at == datetime(2026, 9, 5, 1, 30, tzinfo=UTC)


def test_parsed_export_carries_exact_verified_payload_sha256():
    payload = json.dumps(
        _document([_record_payload(_legacy_record())]), separators=(",", ":")
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()

    parsed = parse_v2_candidate_export(payload, digest)

    # Immutable provenance: E2 comparison evidence can bind to these
    # exact export bytes.
    assert parsed.payload_sha256 == digest
    with pytest.raises(dataclasses.FrozenInstanceError):
        parsed.payload_sha256 = "0" * 64


def test_observed_required_action_is_not_interpreted():
    parsed = _parse(
        _document(
            [
                _record_payload(_legacy_record(), observed="made-up/action v9"),
                _record_payload(
                    _legacy_record(
                        candidate_key="m002",
                        source_ref="v2-export/run-2026-09-04/m002",
                    ),
                    observed="",
                ),
            ]
        )
    )

    assert [item.observed_required_action for item in parsed.records] == [
        "made-up/action v9",
        "",
    ]


@pytest.mark.parametrize(
    "payload", ["{}", None, 42, memoryview(b"{}"), bytearray(b"{}")]
)
def test_non_bytes_payload_fails_closed(payload):
    with pytest.raises(TypeError, match="payload must be bytes"):
        parse_v2_candidate_export(payload, "0" * 64)


@pytest.mark.parametrize(
    "digest", ["A" * 64, "b" * 63, "b" * 65, "z" * 64, "digest", "", None, 5]
)
def test_invalid_expected_sha256_fails_closed(digest):
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        parse_v2_candidate_export(b"{}", digest)


def test_different_digest_fails_closed():
    payload = json.dumps(_document([_record_payload(_legacy_record())])).encode(
        "utf-8"
    )
    actual = hashlib.sha256(payload).hexdigest()

    with pytest.raises(ValueError, match="does not match expected_sha256"):
        parse_v2_candidate_export(payload, "0" * 64)
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        parse_v2_candidate_export(payload, actual.upper())


def test_malformed_utf8_fails_closed():
    payload = b'{"$schema": "\xff\xfe"}'

    with pytest.raises(ValueError):
        parse_v2_candidate_export(
            payload, hashlib.sha256(payload).hexdigest()
        )


@pytest.mark.parametrize("text", ["", "{", "not json", '{"$schema":}', "[1,]"])
def test_malformed_json_fails_closed(text):
    with pytest.raises(ValueError):
        _parse_text(text)


@pytest.mark.parametrize(
    "text",
    [
        '{"export_id": "a", "export_id": "b"}',
        '{"records": [{"legacy": {}, "legacy": {}}]}',
        '{"records": [{"legacy": {"source_ref": "x", "source_ref": "y"}}]}',
        '{"records": [{"legacy": {"terminal_reason": '
        '{"code": "a", "code": "b"}}}]}',
    ],
)
def test_duplicate_json_object_keys_fail_closed(text):
    with pytest.raises(ValueError, match="duplicate JSON object key"):
        _parse_text(text)


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_non_standard_json_constants_fail_closed(constant):
    text = json.dumps(
        _document([_record_payload(_legacy_record())]), separators=(",", ":")
    )
    assert '"version":3' in text

    with pytest.raises(ValueError, match="is not valid JSON"):
        _parse_text(text.replace('"version":3', f'"version":{constant}'))


@pytest.mark.parametrize(
    ("field", "raw"),
    [
        ("version", "1e9999"),
        ("version", "-1e9999"),
        ("workflow_id", "1e9999"),
        ("market_id", "-1e9999"),
        ("state", "1e9999"),
        ("created_at", "-1e9999"),
    ],
)
def test_non_finite_exponent_scalars_fail_closed(field, raw):
    # Raw exponent text such as 1e9999 overflows to inf inside json.loads
    # without ever calling parse_constant, so only the shared scalar
    # guard can close this: every non-finite float fails closed instead
    # of becoming preserved evidence.
    record = _record_payload(_legacy_record())
    record["legacy"][field] = "sentinel"
    text = json.dumps(_document([record]), separators=(",", ":"))
    assert f'"{field}":"sentinel"' in text
    text = text.replace(f'"{field}":"sentinel"', f'"{field}":{raw}')

    with pytest.raises(
        ValueError, match=f"{field} must be a finite JSON scalar or null"
    ):
        _parse_text(text)


def test_non_finite_scalar_with_forged_matching_fingerprint_fails_closed():
    # The attack shape: 1e9999 parses to float('inf'), the snapshot hash
    # is forged over version=inf, and legacy_semantic_fingerprint
    # recomputes it exactly — so the fingerprint check alone cannot
    # catch it. The scalar guard must reject inf before the forged
    # fingerprint can be honored.
    attack = _legacy_record(version=float("inf"))
    text = json.dumps(
        _document([_record_payload(attack)]), separators=(",", ":")
    )
    assert '"version":Infinity' in text
    text = text.replace('"version":Infinity', '"version":1e9999')

    with pytest.raises(
        ValueError, match="version must be a finite JSON scalar or null"
    ):
        _parse_text(text)


def test_finite_exponent_scalar_evidence_is_preserved_verbatim():
    # Only non-finite floats are rejected: finite exponent evidence
    # stays verbatim and its snapshot still verifies, so the guard does
    # not overcorrect into discarding finite invalid scalar evidence.
    exponent = _legacy_record(version=100.0)
    plain_float = _legacy_record(
        market_id=4.25,
        source_ref="v2-export/run-2026-09-04/m002",
        candidate_key="m002",
    )
    text = json.dumps(
        _document([_record_payload(exponent), _record_payload(plain_float)]),
        separators=(",", ":"),
    )
    assert '"version":100.0' in text
    text = text.replace('"version":100.0', '"version":1e2')

    parsed = _parse_text(text)

    first, second = parsed.records
    assert first.legacy.version == 100.0
    assert isinstance(first.legacy.version, float)
    assert (
        legacy_semantic_fingerprint(first.legacy) == first.legacy.snapshot_hash
    )
    assert second.legacy.market_id == 4.25
    assert (
        legacy_semantic_fingerprint(second.legacy)
        == second.legacy.snapshot_hash
        == plain_float.snapshot_hash
    )


@pytest.mark.parametrize("text", ["[]", '"text"', "42", "null", "true"])
def test_non_object_envelope_fails_closed(text):
    with pytest.raises(ValueError, match="export envelope must be a JSON object"):
        _parse_text(text)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.pop("$schema"),
        lambda d: d.update({"$schema": "v3.compat.v2-candidate-export.v2"}),
        lambda d: d.update({"$schema": None}),
        lambda d: d.pop("export_id"),
        lambda d: d.update({"export_id": " "}),
        lambda d: d.update({"export_id": 7}),
        lambda d: d.pop("exported_at"),
        lambda d: d.update({"exported_at": "2026-09-05T01:30:00+00:00"}),
        lambda d: d.update({"exported_at": "2026-09-05T03:30:00+02:00"}),
        lambda d: d.update({"exported_at": "2026-09-05T01:30:00"}),
        lambda d: d.update({"exported_at": "2026-09-05T01:30:00.000Z"}),
        lambda d: d.update({"exported_at": "yesterday"}),
        lambda d: d.update({"exported_at": 1693884600}),
        lambda d: d.pop("records"),
        lambda d: d.update({"records": {}}),
        lambda d: d.update({"records": "records"}),
        lambda d: d.update({"unexpected": 1}),
    ],
)
def test_envelope_violations_fail_closed(mutate):
    document = _document()
    mutate(document)

    with pytest.raises(ValueError):
        _parse(document)


def test_canonical_microsecond_envelope_time_is_accepted():
    document = _document([_record_payload(_legacy_record())])
    document["exported_at"] = "2026-09-05T01:30:00.123456Z"
    parsed = _parse(document)

    assert parsed.exported_at == datetime(
        2026, 9, 5, 1, 30, 0, 123456, tzinfo=UTC
    )


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r.pop("legacy"),
        lambda r: r.pop("observed_required_action"),
        lambda r: r.update({"observed_required_action": 5}),
        lambda r: r.update({"observed_required_action": ["none"]}),
        lambda r: r.update({"legacy": "not-an-object"}),
        lambda r: r.update({"legacy": []}),
        lambda r: r.update({"unexpected": 1}),
    ],
)
def test_record_violations_fail_closed(mutate):
    record = _record_payload(_legacy_record())
    mutate(record)

    with pytest.raises(ValueError):
        _parse(_document([record]))


@pytest.mark.parametrize("item", [5, None, "record", [], 1.5])
def test_non_object_records_fail_closed(item):
    with pytest.raises(ValueError, match="record 0 must be a JSON object"):
        _parse(_document([item]))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda legacy: legacy.pop("$schema"),
        lambda legacy: legacy.update({"$schema": "v3.legacy-import.record.v2"}),
        lambda legacy: legacy.pop("source_ref"),
        lambda legacy: legacy.update({"source_ref": ""}),
        lambda legacy: legacy.update({"source_ref": 9}),
        lambda legacy: legacy.update({"source_hash": "B" * 64}),
        lambda legacy: legacy.update({"source_hash": "b" * 63}),
        lambda legacy: legacy.update({"snapshot_hash": "no-hex"}),
        lambda legacy: legacy.update({"unexpected": 1}),
        lambda legacy: legacy.pop("market_id"),
        lambda legacy: legacy.update({"workflow_id": {"nested": 1}}),
        lambda legacy: legacy.update({"state": ["no_trade"]}),
        lambda legacy: legacy.update({"version": {"n": 3}}),
        lambda legacy: legacy.update({"created_at": ["now"]}),
        lambda legacy: legacy.update({"terminal_reason": "expired"}),
        lambda legacy: legacy.update({"terminal_reason": {}}),
        lambda legacy: legacy.update({"terminal_reason": {"code": "a"}}),
        lambda legacy: legacy.update(
            {"terminal_reason": {"code": "a", "detail": "d", "extra": 1}}
        ),
        lambda legacy: legacy.update({"terminal_reason": {"code": "", "detail": None}}),
        lambda legacy: legacy.update({"terminal_reason": {"code": "a", "detail": " "}}),
        lambda legacy: legacy.update({"terminal_reason": {"code": 1, "detail": None}}),
        lambda legacy: legacy.update({"terminal_reason": {"code": "a", "detail": 2}}),
    ],
)
def test_legacy_record_violations_fail_closed(mutate):
    record = _record_payload(_legacy_record())
    mutate(record["legacy"])

    with pytest.raises(ValueError):
        _parse(_document([record]))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda legacy: legacy.update({"market_id": "market-tampered"}),
        lambda legacy: legacy.update({"state": "reviewed"}),
        lambda legacy: legacy.update({"snapshot_hash": "c" * 64}),
        lambda legacy: legacy.update({"created_at": "2026-09-05T01:30:00Z"}),
    ],
)
def test_snapshot_hash_mismatch_fails_closed(mutate):
    record = _record_payload(_legacy_record())
    mutate(record["legacy"])

    with pytest.raises(
        ValueError, match="snapshot_hash does not match the legacy semantic"
    ):
        _parse(_document([record]))


def test_duplicate_source_ref_fails_closed():
    first = _legacy_record()
    second = dataclasses.replace(
        _legacy_record(candidate_key="m002"), source_ref=first.source_ref
    )

    with pytest.raises(ValueError, match="duplicate source_ref"):
        _parse(_document([_record_payload(first), _record_payload(second)]))


def test_duplicate_proven_legacy_key_fails_closed():
    first = _legacy_record()
    second = _legacy_record(source_ref="v2-export/run-2026-09-04/m002")

    with pytest.raises(
        ValueError, match=r"duplicate proven \(workflow_id, candidate_key\)"
    ):
        _parse(_document([_record_payload(first), _record_payload(second)]))


def test_duplicate_unproven_identity_stays_importable():
    first = _legacy_record(
        workflow_id=None, source_ref="v2-export/run-2026-09-04/m002"
    )
    second = _legacy_record(
        workflow_id="   ",
        candidate_key=None,
        source_ref="v2-export/run-2026-09-04/m003",
    )

    parsed = _parse(_document([_record_payload(first), _record_payload(second)]))

    assert len(parsed.records) == 2


def test_result_records_are_frozen_slots_with_tuple_records():
    parsed = _parse(_document([_record_payload(_legacy_record())]))

    for record_type in (V2CandidateExport, V2CandidateObservation):
        assert record_type.__dataclass_params__.frozen is True
        assert record_type.__slots__ == tuple(
            field.name for field in dataclasses.fields(record_type)
        )
    assert isinstance(parsed.records, tuple)

    with pytest.raises(dataclasses.FrozenInstanceError):
        parsed.export_id = "forged"
    with pytest.raises(dataclasses.FrozenInstanceError):
        parsed.records[0].observed_required_action = "forged"
    with pytest.raises(TypeError):
        parsed.records[0] = parsed.records[0]


def test_result_records_fail_closed_on_direct_construction():
    parsed = _parse(_document([_record_payload(_legacy_record())]))
    observation = parsed.records[0]

    with pytest.raises(
        ValueError, match="legacy must be a LegacyCandidateExport"
    ):
        V2CandidateObservation(legacy="row", observed_required_action=None)
    with pytest.raises(ValueError, match="observed_required_action"):
        V2CandidateObservation(
            legacy=observation.legacy, observed_required_action=5
        )
    with pytest.raises(ValueError, match="export_id"):
        dataclasses.replace(parsed, export_id=" ")
    with pytest.raises(ValueError, match="\\$schema must be"):
        dataclasses.replace(parsed, schema="other.v1")
    with pytest.raises(ValueError, match="records must be a tuple"):
        dataclasses.replace(parsed, records=[observation])
    with pytest.raises(ValueError, match="duplicate source_ref"):
        dataclasses.replace(parsed, records=(observation, observation))
    with pytest.raises(ValueError, match="payload_sha256"):
        dataclasses.replace(parsed, payload_sha256=parsed.payload_sha256.upper())
    with pytest.raises(ValueError, match="payload_sha256"):
        dataclasses.replace(parsed, payload_sha256="c" * 63)
    with pytest.raises(ValueError, match="payload_sha256"):
        dataclasses.replace(parsed, payload_sha256="not-hex")


def test_observation_direct_construction_rejects_snapshot_mismatch():
    tampered = dataclasses.replace(_legacy_record(), market_id="market-tampered")
    assert legacy_semantic_fingerprint(tampered) != tampered.snapshot_hash

    with pytest.raises(
        ValueError, match="snapshot_hash does not match the legacy semantic"
    ):
        V2CandidateObservation(legacy=tampered, observed_required_action=None)


COMPAT_PACKAGE_DIR = Path("trader", "compat")
FORBIDDEN_V2_IMPORT_ROOTS = (
    "trader.operations",
    "trader.storage",
    "trader.automation",
    "trader.cli",
)
# The exact modules trader/compat may import: its own modules (the V2
# export parser and the V2 comparison contracts + engine), the candidate
# domain types (candidate plus the candidate-actions source of truth),
# and the two pure persistence modules — never repository, store, or
# database siblings under trader.persistence.
ALLOWED_TRADER_IMPORTS = frozenset(
    {
        "trader.compat.v2_comparison",
        "trader.compat.v2_export",
        "trader.domain.candidate",
        "trader.domain.candidate_actions",
        "trader.persistence.legacy_import",
        "trader.persistence.serialization",
    }
)
ALLOWED_STDLIB_IMPORTS = {
    "__future__",
    "collections.abc",
    "dataclasses",
    "datetime",
    "enum",
    "hashlib",
    "hmac",
    "json",
    "math",
}
V2_COMPOSITION_ROOTS = {
    "cli.py",
    "operations.py",
    "automation.py",
    "storage.py",
    "execution.py",
    "approvals.py",
}


def _import_violations(filename: str, names: set[str]) -> list[str]:
    """Classify one module's imports against the boundary rules.

    Forbidden V2 production roots fail first; every other ``trader``
    import must be one of the exact allowed modules; everything else
    must be one of the exact allowed stdlib modules.
    """

    violations: list[str] = []
    for name in sorted(names):
        if _root_matches(name, FORBIDDEN_V2_IMPORT_ROOTS):
            violations.append(f"{filename}: forbidden import {name}")
        elif name.startswith("trader"):
            if name not in ALLOWED_TRADER_IMPORTS:
                violations.append(f"{filename}: unexpected import {name}")
        elif name not in ALLOWED_STDLIB_IMPORTS:
            violations.append(f"{filename}: unexpected import {name}")
    return violations


def test_compat_imports_no_v2_production_module():
    compat_root = Path(__file__).resolve().parents[1] / COMPAT_PACKAGE_DIR
    paths = sorted(compat_root.glob("*.py"))
    assert {"__init__.py", "v2_export.py"} <= {path.name for path in paths}

    violations: list[str] = []
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        violations.extend(
            _import_violations(path.name, _imported_modules("trader.compat", tree))
        )

    assert violations == []


def test_boundary_rejects_persistence_modules_outside_the_exact_allowlist():
    # Synthetic proof that the exact-module allowlist cannot be evaded:
    # the two permitted pure persistence modules pass while a repository
    # import — direct or package-level — is rejected.
    tree = ast.parse(
        "from trader.persistence.legacy_import import LegacyCandidateExport\n"
        "from trader.persistence.serialization import require_hex64\n"
        "import trader.persistence.repository\n"
        "from trader.persistence import repository_store\n"
    )

    violations = _import_violations(
        "synthetic_compat.py", _imported_modules("trader.compat", tree)
    )

    assert violations == [
        "synthetic_compat.py: unexpected import trader.persistence",
        "synthetic_compat.py: unexpected import trader.persistence.repository",
    ]


def test_no_v2_production_module_imports_compat():
    trader_root = Path(__file__).resolve().parents[1] / "trader"
    scanned: set[str] = set()
    violations: list[str] = []

    for path in sorted(trader_root.rglob("*.py")):
        relative = path.relative_to(trader_root).parts
        if relative[0] == "compat":
            continue
        scanned.add("/".join(relative))
        package = ".".join(("trader",) + relative[:-1])
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for name in sorted(_imported_modules(package, tree)):
            if _imports_compat(name):
                violations.append(f"{path}: imports {name}")

    # The repository CLI composition root sits outside the package tree.
    root_entry = Path(__file__).resolve().parents[1] / "trader.py"
    tree = ast.parse(root_entry.read_text(encoding="utf-8"), filename="trader.py")
    for name in sorted(_imported_modules("trader", tree)):
        if _imports_compat(name):
            violations.append(f"{root_entry}: imports {name}")

    assert V2_COMPOSITION_ROOTS <= scanned
    assert violations == []


def _imports_compat(name: str) -> bool:
    return name == "trader.compat" or name.startswith("trader.compat.")


def _root_matches(name: str, roots: tuple[str, ...]) -> bool:
    return any(name == root or name.startswith(root + ".") for root in roots)


def _imported_modules(package: str, tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            target = _absolute_from_target(package, node)
            if target is not None:
                names.add(target)
    return names


def _absolute_from_target(package: str, node: ast.ImportFrom) -> str | None:
    """Resolve an ast.ImportFrom to its absolute dotted module path."""

    module = node.module or ""
    if not node.level:
        return module or None
    parts = package.split(".") if package else []
    if node.level > 1:
        parts = parts[: len(parts) - (node.level - 1)]
    return ".".join([*parts, module]) if module else ".".join(parts)
