"""Hermetic V3-04V3d4b2b2a source-bound child-input owned-staging tests.

Every test runs against explicit isolated temporary roots and V3
stores under ``tmp_path`` (never the live DB or the live ``data/``
tree) and proves the frozen d4b2b2a owned-staging ceiling over
genuine multi-unit original and reconciled V3-04V3c4c2 completions
minted by the unchanged predecessor chain and loaded file-direct
from the focused c4c2 suite: one public entry accepting only the
genuine completion, the exact built-in integer ordinal, and the
explicit initialized private root; the deterministic ``v3cip_``
publication identity; the exact d3b bytes staged under one fresh
OS-CSPRNG nonce; and the exact canonical ownership intent published
by same-directory no-replace hard link with the frozen fsync order.

The only normal result is the fixed value-only
``OWNED_NOT_PUBLISHED`` disposition: the canonical content leaf and
the commit record remain provably absent after every successful
path, and no module or API surface can produce a ``COMMITTED``
publication result. No pre-existing target, commit, temporary, or
intent is ever adopted — an exact-byte pre-seeded target conflicts,
an orphan temporary without a valid durable matching intent is
``UNOWNED_TEMP`` and preserved, and a foreign or malformed intent is
one fixed value-free conflict — while an exact valid matching intent
with proven staged-inode and nonce continuity is the frozen recovery
continuation, including the intent-link-before-unlink crash row.

The crash matrix is exercised through test-planted partial states
(the test, never the code, builds every crashed tree) and injected
failures — short writes, zero writes, file and directory fsync
failures, link collisions, link/unlink failures, tampered staging
bytes, symlinks, hard links, and hostile exception text — every one
failing with one fixed value-free typed rejection with suppressed
cause and context, no path or value ever rendered, and the complete
prior tree preserved. On Windows the entry refuses with the one
fixed durability rejection before the first filesystem mutation; on
POSIX the private modes, single-link requirements, nonce grammar,
and record codec are proven byte-for-byte against independently
recomputed canonical bytes.
"""

import hashlib
import importlib.util
import inspect
import json
import os
import stat
import subprocess
import sys
import traceback
from pathlib import Path

import pytest

from trader.application.sidecar_child_binding_evidence import (
    encode_sidecar_child_binding_source_payload,
)
from trader.application.sidecar_child_input_content import (
    _NOT_GENUINE_COMPLETION_TEXT as _APP_GENUINE_TEXT,
)
from trader.application.sidecar_child_input_content import (
    _ORDINAL_ARGUMENT_TEXT as _APP_ORDINAL_TEXT,
)
from trader.application.sidecar_child_input_content import (
    SidecarChildInputContentRejection,
    derive_sidecar_child_input_content,
)
from trader.application.sidecar_child_input_content_root import (
    initialize_sidecar_child_input_content_root,
)
from trader.application.sidecar_child_input_staging import (
    SIDECAR_CHILD_INPUT_PUBLICATION_ID_PREFIX,
    SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA,
    SIDECAR_CHILD_INPUT_PUBLICATION_INTENT_SCHEMA,
    SidecarChildInputStagingDisposition,
    stage_sidecar_child_input_content,
)
from trader.persistence.sidecar_child_input_content_root_store import (
    _ROOT_CONFLICT_TEXT,
    _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    _ROOT_NOT_INITIALIZED_TEXT,
    _ROOT_REFUSED_TEXT,
    SidecarChildInputContentRootStoreRejection,
)
from trader.persistence.sidecar_child_input_staging_store import (
    _DURABILITY_UNSUPPORTED_TEXT,
    _INTENT_SCHEMA,
    _MAX_INTENT_RECORD_BYTES,
    _MAX_PAYLOAD_BYTES,
    _PUBLICATION_ID_PREFIX,
    _SHARD_NAME_CAP,
    _STAGING_ARGUMENT_TEXT,
    _STAGING_CONFLICT_TEXT,
    _UNOWNED_TEMP_TEXT,
    SidecarChildInputStagingStoreRejection,
    _decode_intent,
    _derive_publication_id,
    _encode_intent,
    _stage_private_sidecar_child_input_content,
)

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_input_staging_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4c1.c4b1

_POSIX = os.name == "posix"

#: POSIX-only staging protocol proof; the Windows contract has its
#: own fixed pre-mutation refusal proof below.
posix_only = pytest.mark.skipif(not _POSIX, reason="posix-only staging protocol")

#: The complementary Windows proof of the fixed pre-mutation refusal.
windows_only = pytest.mark.skipif(_POSIX, reason="windows durability refusal")

#: The fixed seam texts every staging failure may take — asserting
#: membership in this closed set is the value-free proof.
_STAGING_TEXTS = frozenset(
    {
        _STAGING_ARGUMENT_TEXT,
        _DURABILITY_UNSUPPORTED_TEXT,
        _STAGING_CONFLICT_TEXT,
        _UNOWNED_TEMP_TEXT,
    }
)

#: Later-gate publication dispositions and record kinds that must not
#: exist as any attribute of either d4b2b2a module: this slice has no
#: content or commit publication surface at all.
_ABSENT_MODULE_ATTRIBUTES = (
    "COMMITTED",
    "FOREIGN_CONTENT_CONFLICT",
    "FOREIGN_INTENT_CONFLICT",
    "FOREIGN_TARGET_CONFLICT",
    "INCOMPLETE_OWNED_PUBLICATION",
    "COMMIT_RECORD_CONFLICT",
)

#: Every durable table the genuine scene can touch; the no-write
#: proofs count them all before and after staging.
_DURABLE_TABLES = (
    "jobs",
    "job_transition_events",
    "job_due_selections",
    "daily_review_sidecar_occurrences",
    "daily_review_sidecar_checkpoints",
    "daily_review_sidecar_prepare_manifests",
    "daily_review_sidecar_spawn_attempt_requests",
    "daily_review_sidecar_spawn_provider_attempts",
    "daily_review_sidecar_spawn_provider_outcomes",
    "daily_review_sidecar_spawn_provider_reconciliations",
    "daily_review_sidecar_child_job_bindings",
)


# -- scene and fixture plumbing -------------------------------------------------------


def _committed(scene):
    """One genuine committed completion and its accepted inventory."""

    inventory = c4c2._accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result


def _committed_reconciled(scene):
    """One genuine committed completion over reconciled proofs."""

    inventory = c4c2._reconciled_accepted_inventory(scene)
    result = c4c2._complete_spawn(
        c4c2._Port(scene.repository), c4c2._request(inventory)
    )
    assert result.disposition is c4c2.COMMITTED
    return result


def _derived(completion, ordinal: int):
    """The derived content value of one unit of the genuine source."""

    return derive_sidecar_child_input_content(completion, ordinal)


def _source_sha256(completion) -> str:
    """The complete d3b source-payload digest of the genuine source."""

    return encode_sidecar_child_binding_source_payload(completion).sha256


def _publication_id(completion, ordinal: int) -> str:
    """The deterministic publication identity of one source/unit."""

    content = _derived(completion, ordinal)
    return _derive_publication_id(
        _source_sha256(completion), ordinal, content.sha256
    )


def _init_root(tmp_path, name: str = "store-root") -> Path:
    """One explicitly initialized private content root."""

    root = tmp_path / name
    initialize_sidecar_child_input_content_root(root)
    return root


def _shard(root: Path, digest: str) -> Path:
    return root / "child-inputs" / "sha256" / digest[:2]


def _target(root: Path, digest: str) -> Path:
    return _shard(root, digest) / f"{digest}.json"


def _intent_path(root: Path, digest: str) -> Path:
    return _shard(root, digest) / f".{digest}.publication-intent.v1.json"


def _commit_path(root: Path, digest: str) -> Path:
    return _shard(root, digest) / f".{digest}.publication-commit.v1.json"


def _payload_temp(root: Path, digest: str, nonce: str) -> Path:
    return _shard(root, digest) / f".{digest}.{nonce}.payload.tmp"


def _record_temp(root: Path, digest: str, nonce: str) -> Path:
    return _shard(root, digest) / f".{digest}.{nonce}.record.tmp"


def _plant_shard(root: Path, digest: str) -> Path:
    """The test-planted private ``0700`` shard of one digest."""

    shard = _shard(root, digest)
    shard.mkdir(parents=True, exist_ok=True)
    os.chmod(shard, 0o700)
    return shard


def _tree_snapshot(root: Path) -> dict:
    """The complete recursive state of one root tree."""

    entries: dict = {}
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root)).replace(os.sep, "/")
        if path.is_symlink() or not path.is_file():
            entries[relative] = ("other", b"")
        else:
            entries[relative] = ("file", path.read_bytes())
    return entries


def _assert_value_free(error: BaseException, texts: frozenset) -> None:
    """Assert one typed failure is exactly a fixed value-free text.

    The chain must be genuinely empty — ``__cause__`` and
    ``__context__`` both ``None`` — because ``from None`` alone only
    suppresses the display of a still-populated context.
    """

    assert str(error) in texts, str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True


def _assert_staging_rejects(operation, text: str) -> None:
    """One staging operation must fail with the one fixed text."""

    with pytest.raises(SidecarChildInputStagingStoreRejection) as error:
        operation()
    _assert_value_free(error.value, _STAGING_TEXTS)
    assert str(error.value) == text


def _canonical_bytes(payload: dict) -> bytes:
    """The independently computed canonical JSON profile."""

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def _intent_payload(
    *,
    publication_id: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_sha256: str,
    payload_size: int,
    nonce: str,
    device: str,
    file: str,
) -> dict:
    """The exact frozen intent key set with the chosen field values."""

    return {
        "$schema": "v3.sidecar-child-input-publication-intent.v1",
        "child_input_ref": f"v3://child-inputs/sha256:{child_input_sha256}",
        "child_input_sha256": child_input_sha256,
        "nonce": nonce,
        "payload_size": payload_size,
        "publication_id": publication_id,
        "source_payload_sha256": source_payload_sha256,
        "staged_file_identity": {
            "device": device,
            "file": file,
            "kind": "posix-dev-ino-v1",
        },
        "unit_ordinal": unit_ordinal,
    }


def _plant_file(path: Path, blob: bytes, mode: int = 0o600) -> Path:
    path.write_bytes(blob)
    os.chmod(path, mode)
    return path


def _owned_nonce(root: Path, digest: str) -> str:
    """The staged nonce recorded by one owned intent."""

    fields = json.loads(_intent_path(root, digest).read_bytes().decode("utf-8"))
    return fields["nonce"]


def _intent_for(
    root: Path,
    completion,
    ordinal: int,
    digest: str,
    nonce: str,
    device: str,
    file: str,
) -> bytes:
    """The exact canonical intent bytes of one source/unit/identity."""

    content = _derived(completion, ordinal)
    return _canonical_bytes(
        _intent_payload(
            publication_id=_publication_id(completion, ordinal),
            source_payload_sha256=_source_sha256(completion),
            unit_ordinal=ordinal,
            child_input_sha256=content.sha256,
            payload_size=len(content.payload),
            nonce=nonce,
            device=device,
            file=file,
        )
    )


# --  1. the frozen public surface ---------------------------------------


def test_the_public_surface_is_exactly_one_entry_and_one_disposition():
    signature = inspect.signature(stage_sidecar_child_input_content)
    assert list(signature.parameters) == ["root", "completion", "unit_ordinal"]
    for parameter in signature.parameters.values():
        assert parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
        assert parameter.default is inspect.Parameter.empty
    assert signature.return_annotation is not inspect.Signature.empty
    members = set(SidecarChildInputStagingDisposition)
    assert members == {SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED}
    assert SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED.value == (
        "owned_not_published"
    )
    assert SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA == (
        "v3.sidecar-child-input-publication-identity.v1"
    )
    assert SIDECAR_CHILD_INPUT_PUBLICATION_ID_PREFIX == _PUBLICATION_ID_PREFIX == (
        "v3cip_"
    )
    assert SIDECAR_CHILD_INPUT_PUBLICATION_INTENT_SCHEMA == _INTENT_SCHEMA == (
        "v3.sidecar-child-input-publication-intent.v1"
    )
    assert _MAX_INTENT_RECORD_BYTES == 4096
    assert _MAX_PAYLOAD_BYTES == 1_048_576


def test_no_committed_surface_exists_anywhere():
    import trader.application as application_package
    import trader.application.sidecar_child_input_staging as app_module
    import trader.persistence as persistence_package
    import trader.persistence.sidecar_child_input_staging_store as seam

    for module in (app_module, seam):
        for absent in _ABSENT_MODULE_ATTRIBUTES:
            assert not hasattr(module, absent), absent
    assert "COMMITTED" not in {
        member.name for member in SidecarChildInputStagingDisposition
    }
    # Neither staging module is a package aggregate export: the public
    # API lives only on its dedicated module paths, so no unrelated
    # import of either package can load a staging surface.
    for aggregator in (application_package, persistence_package):
        assert "stage_sidecar_child_input_content" not in aggregator.__all__
        assert "SidecarChildInputStagingDisposition" not in aggregator.__all__
        assert "SidecarChildInputStagingStoreRejection" not in (
            aggregator.__all__
        )
        assert "_stage_private_sidecar_child_input_content" not in (
            aggregator.__all__
        )


def test_importing_product_control_modules_loads_no_staging_surface():
    """The R1 import-boundary regression, proven in a fresh process.

    Importing the Product Control application module or any
    persistence module executes its package aggregator; neither may
    transitively load either staging module.
    """

    probe = (
        "import json, sys\n"
        "import trader.application.product_control_read\n"
        "import trader.persistence.sidecar_child_binding_read\n"
        "watched = [\n"
        "    'trader.application.sidecar_child_input_staging',\n"
        "    'trader.persistence.sidecar_child_input_staging_store',\n"
        "]\n"
        "print(json.dumps([name for name in watched if name in sys.modules]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        cwd=Path(__file__).resolve().parents[1],
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == []


# --  2. the deterministic publication identity --------------------------


def test_publication_identity_matches_an_independent_fixed_vector():
    """The identity is the frozen tuple-array grammar, pinned by a
    vector computed here without ever calling the derivation.

    The expected value is the literal SHA-256 of the canonical JSON
    array ``["v3.sidecar-child-input-publication-identity.v1",
    <source sha-256>, 3, <child sha-256>]`` — compact separators and
    non-escaped Unicode — computed independently of the seam.
    """

    source_sha256 = "cd" * 32
    child_sha256 = "ef" * 32
    identity_tuple = json.dumps(
        [
            SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA,
            source_sha256,
            3,
            child_sha256,
        ],
        separators=(",", ":"),
        ensure_ascii=False,
    )
    assert identity_tuple == (
        '["v3.sidecar-child-input-publication-identity.v1",'
        f'"{source_sha256}",3,"{child_sha256}"]'
    )
    expected = "v3cip_" + hashlib.sha256(identity_tuple.encode("utf-8")).hexdigest()
    assert expected == (
        "v3cip_356cdbf7ec9125263b590b63097a487efc656fba22bb6297842514d58e45eb1e"
    )
    assert _derive_publication_id(source_sha256, 3, child_sha256) == expected


def test_publication_identity_is_deterministic_and_source_bound(tmp_path):
    with c4b1._attempt_scene(tmp_path, "identity-a.db") as scene:
        original = _committed(scene)
        with c4b1._attempt_scene(tmp_path, "identity-b.db") as scene_b:
            reconciled = _committed_reconciled(scene_b)
            first = _publication_id(original, 1)
            assert first == _publication_id(original, 1)
            assert first.startswith(SIDECAR_CHILD_INPUT_PUBLICATION_ID_PREFIX)
            assert len(first) == len(_PUBLICATION_ID_PREFIX) + 64
            assert all(char in "0123456789abcdef" for char in first[7:])
            # The identity binds the exact unit and both digests:
            # another ordinal or another genuine source never aliases.
            assert _publication_id(original, 2) != first
            assert _publication_id(original, 3) != first
            assert _publication_id(reconciled, 1) != first
            # The identity is SHA-256 over the canonical JSON array of
            # the frozen ordered tuple — independently recomputed
            # here, never a keyed object or delimiter concatenation.
            content = _derived(original, 1)
            source = encode_sidecar_child_binding_source_payload(original)
            tuple_text = json.dumps(
                [
                    SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA,
                    source.sha256,
                    1,
                    content.sha256,
                ],
                separators=(",", ":"),
                ensure_ascii=False,
            )
            assert first == "v3cip_" + hashlib.sha256(
                tuple_text.encode("utf-8")
            ).hexdigest()


def test_publication_identity_derivation_fences_its_arguments():
    for bad in (
        ("Z" * 64, 1, "0" * 64),
        ("0" * 63, 1, "0" * 64),
        ("0" * 64, True, "0" * 64),
        ("0" * 64, 0, "0" * 64),
        ("0" * 64, 65, "0" * 64),
        ("0" * 64, 1, "z" * 64),
        ("0" * 64, 1, "0" * 63),
    ):
        _assert_staging_rejects(
            lambda bad=bad: _derive_publication_id(*bad),
            _STAGING_ARGUMENT_TEXT,
        )


# --  3. the strict intent-record codec ----------------------------------


def test_intent_codec_encodes_the_exact_frozen_bytes():
    blob = _encode_intent(
        publication_id="v3cip_" + "ab" * 32,
        source_payload_sha256="cd" * 32,
        unit_ordinal=3,
        child_input_ref="v3://child-inputs/sha256:" + "ef" * 32,
        child_input_sha256="ef" * 32,
        payload_size=128,
        nonce="12" * 16,
        device="801",
        file="2a",
    )
    assert blob == _canonical_bytes(
        _intent_payload(
            publication_id="v3cip_" + "ab" * 32,
            source_payload_sha256="cd" * 32,
            unit_ordinal=3,
            child_input_sha256="ef" * 32,
            payload_size=128,
            nonce="12" * 16,
            device="801",
            file="2a",
        )
    )
    assert _decode_intent(blob) == (
        "v3cip_" + "ab" * 32,
        "cd" * 32,
        3,
        "v3://child-inputs/sha256:" + "ef" * 32,
        "ef" * 32,
        128,
        "12" * 16,
        "801",
        "2a",
    )


def test_intent_encoder_fences_every_field():
    good = dict(
        publication_id="v3cip_" + "ab" * 32,
        source_payload_sha256="cd" * 32,
        unit_ordinal=3,
        child_input_ref="v3://child-inputs/sha256:" + "ef" * 32,
        child_input_sha256="ef" * 32,
        payload_size=128,
        nonce="12" * 16,
        device="801",
        file="2a",
    )
    drifts = (
        {"publication_id": "v3cip_" + "AB" * 32},
        {"publication_id": "vxip_" + "ab" * 32},
        {"publication_id": "v3cip_" + "ab" * 31},
        {"source_payload_sha256": "CD" * 32},
        {"unit_ordinal": True},
        {"unit_ordinal": 0},
        {"unit_ordinal": 65},
        {"child_input_ref": "v3://child-inputs/sha256:" + "ef" * 31},
        {"payload_size": 0},
        {"payload_size": _MAX_PAYLOAD_BYTES + 1},
        {"nonce": "12" * 15},
        {"nonce": "12" * 17},
        {"device": ""},
        {"device": "0" * 17},
        {"file": "G"},
    )
    for drift in drifts:
        _assert_staging_rejects(
            lambda drift=drift: _encode_intent(**{**good, **drift}),
            _STAGING_ARGUMENT_TEXT,
        )
    # The reference must be exactly the canonical grammar of the
    # child-input digest — never an independent value.
    mismatched = dict(
        good, child_input_ref="v3://child-inputs/sha256:" + "cd" * 32
    )
    _assert_staging_rejects(
        lambda: _encode_intent(**mismatched), _STAGING_ARGUMENT_TEXT
    )


def test_intent_decoder_rejects_every_noncanonical_vector():
    valid = _canonical_bytes(
        _intent_payload(
            publication_id="v3cip_" + "ab" * 32,
            source_payload_sha256="cd" * 32,
            unit_ordinal=1,
            child_input_sha256="ef" * 32,
            payload_size=9,
            nonce="12" * 16,
            device="801",
            file="2a",
        )
    )
    assert _decode_intent(valid) is not None
    fields = json.loads(valid.decode("utf-8"))

    def _mutate(**changes):
        return _canonical_bytes({**fields, **changes})

    vectors = [
        b"",
        b"\xef\xbb\xbf" + valid,
        valid + b"\n",
        b" " + valid,
        b"not json",
        b"[]",
        b"{}",
        b"\xff\xfe",
        b"x" * 4097,
        _mutate(**{"$schema": "v3.sidecar-child-input-publication-intent.v2"}),
        _mutate(
            staged_file_identity={
                "kind": "windows-volume-fileindex-v1",
                "device": "801",
                "file": "2a",
            }
        ),
        json.dumps(fields, sort_keys=False, separators=(", ", ": ")).encode(),
        b'{"$schema":"v3.sidecar-child-input-publication-intent.v1",'
        b'"$schema":"v3.sidecar-child-input-publication-intent.v1"}',
        b'{"$schema":"v3.sidecar-child-input-publication-intent.v1","x":NaN}',
    ]
    for drift in (
        {"publication_id": "v3cip_" + "AB" * 32},
        {"publication_id": "ab" * 32},
        {"source_payload_sha256": "CD" * 32},
        {"unit_ordinal": True},
        {"unit_ordinal": 1.0},
        {"unit_ordinal": "1"},
        {"unit_ordinal": 0},
        {"child_input_ref": "v3://child-inputs/sha256:" + "ef" * 31},
        {"child_input_sha256": "EF" * 32},
        {"payload_size": 1.0},
        {"payload_size": "9"},
        {"payload_size": True},
        {"nonce": "12" * 15},
        {"nonce": 12345678},
        {"staged_file_identity": {"kind": "posix-dev-ino-v1", "device": "801"}},
        {"staged_file_identity": "801:2a"},
        {"extra": 1},
    ):
        vectors.append(_mutate(**drift))
    for vector in vectors:
        assert _decode_intent(vector) is None, vector[:80]


# --  4. exact source and ordinal binding --------------------------------


def test_entry_rejects_non_genuine_sources_and_bad_ordinals(tmp_path):
    with c4b1._attempt_scene(tmp_path, "binding.db") as scene:
        completion = _committed(scene)

        class _Forged(list):
            pass

        for hostile in (
            None,
            42,
            "completion",
            _Forged(),
            SidecarChildInputStagingDisposition,
        ):
            with pytest.raises(SidecarChildInputContentRejection) as error:
                stage_sidecar_child_input_content("unused", hostile, 1)
            _assert_value_free(
                error.value, frozenset({_APP_GENUINE_TEXT, _APP_ORDINAL_TEXT})
            )
            assert str(error.value) == _APP_GENUINE_TEXT
        for bad_ordinal in (True, False, 1.0, "1", None, 0, -1, 5, 65, 2**64):
            with pytest.raises(SidecarChildInputContentRejection) as error:
                stage_sidecar_child_input_content("unused", completion, bad_ordinal)
            _assert_value_free(
                error.value, frozenset({_APP_GENUINE_TEXT, _APP_ORDINAL_TEXT})
            )
            assert str(error.value) == _APP_ORDINAL_TEXT


def test_seam_forges_nothing_and_accepts_no_derived_drift(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seam-args.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 2)
        source = encode_sidecar_child_binding_source_payload(completion)
        good = dict(
            root="unused",
            payload=content.payload,
            payload_sha256=content.sha256,
            publication_id=_derive_publication_id(source.sha256, 2, content.sha256),
            source_payload_sha256=source.sha256,
            unit_ordinal=2,
            child_input_ref=content.ref,
        )
        for drift in (
            {"payload": content.payload[:-1]},
            {"payload": b""},
            {"payload_sha256": content.sha256.upper()},
            {"payload_sha256": "0" * 64},
            {"publication_id": "v3cip_" + "00" * 32},
            {"source_payload_sha256": "0" * 64},
            {"unit_ordinal": 3},
            {"child_input_ref": content.ref[:-1]},
        ):
            _assert_staging_rejects(
                lambda drift=drift: _stage_private_sidecar_child_input_content(
                    **{**good, **drift}
                ),
                _STAGING_ARGUMENT_TEXT,
            )


# --  5. the fresh owned-staging path ------------------------------------


@posix_only
def test_fresh_staging_creates_exactly_the_owned_state(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fresh.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        db_path = tmp_path / "fresh.db"
        before = {
            table: c4c2._row_count(db_path, table) for table in _DURABLE_TABLES
        }
        root = _init_root(tmp_path)
        root_before = _tree_snapshot(root)
        result = stage_sidecar_child_input_content(root, completion, 1)
        assert result is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        after = {
            table: c4c2._row_count(db_path, table) for table in _DURABLE_TABLES
        }
        assert after == before
        # The root's own tree keeps exactly its d4b2b1 shape plus
        # the one new digest-derived shard and its two owned leaves.
        new_entries = set(_tree_snapshot(root)) - set(root_before)
        assert new_entries == {
            f"child-inputs/sha256/{content.sha256[:2]}",
            f"child-inputs/sha256/{content.sha256[:2]}/"
            f".{content.sha256}.publication-intent.v1.json",
            f"child-inputs/sha256/{content.sha256[:2]}/"
            f".{content.sha256}.{_owned_nonce(root, content.sha256)}"
            ".payload.tmp",
        }
        shard = _shard(root, content.sha256)
        assert stat.S_IMODE(os.stat(shard).st_mode) == 0o700
        names = sorted(os.listdir(shard))
        assert len(names) == 2
        assert f".{content.sha256}.publication-intent.v1.json" in names
        assert [name for name in names if name.endswith(".payload.tmp")], names
        # The canonical content leaf and commit record stay absent.
        assert not _target(root, content.sha256).exists()
        assert not _commit_path(root, content.sha256).exists()
        # The intent is exactly the canonical frozen record over the
        # staged file's live identity.
        fields = json.loads(_intent_path(root, content.sha256).read_bytes())
        nonce = fields["nonce"]
        device = fields["staged_file_identity"]["device"]
        file = fields["staged_file_identity"]["file"]
        assert len(nonce) == 32
        assert all(char in "0123456789abcdef" for char in nonce)
        staged = _payload_temp(root, content.sha256, nonce)
        staged_info = os.stat(staged)
        assert (format(staged_info.st_dev, "x"), format(staged_info.st_ino, "x")) == (
            device,
            file,
        )
        assert staged.read_bytes() == content.payload
        assert stat.S_IMODE(staged_info.st_mode) == 0o600
        assert staged_info.st_nlink == 1
        assert staged_info.st_uid == os.geteuid()
        assert _intent_path(root, content.sha256).read_bytes() == (
            _intent_for(root, completion, 1, content.sha256, nonce, device, file)
        )
        intent_info = os.stat(_intent_path(root, content.sha256))
        assert stat.S_IMODE(intent_info.st_mode) == 0o600
        assert intent_info.st_nlink == 1
        assert intent_info.st_uid == os.geteuid()


@posix_only
def test_staging_replays_idempotently_through_recovery(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replay.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        first = stage_sidecar_child_input_content(root, completion, 1)
        nonce = _owned_nonce(root, content.sha256)
        snap = _tree_snapshot(root)
        second = stage_sidecar_child_input_content(root, completion, 1)
        assert first is second is (
            SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        # The bounded recovery replay creates nothing and removes
        # nothing: byte-identical tree and the same durable nonce.
        assert _tree_snapshot(root) == snap
        assert _owned_nonce(root, content.sha256) == nonce


@posix_only
def test_every_unit_of_one_batch_stages_independently(tmp_path):
    with c4b1._attempt_scene(tmp_path, "batch.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        digests = []
        for ordinal in (1, 2, 3, 4):
            content = _derived(completion, ordinal)
            result = stage_sidecar_child_input_content(root, completion, ordinal)
            assert result is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
            digests.append(content.sha256)
            # Every unit owns its own intent and staged payload in its
            # digest-derived shard; none reaches a content leaf.
            assert _intent_path(root, content.sha256).is_file()
            staged = _payload_temp(
                root, content.sha256, _owned_nonce(root, content.sha256)
            )
            assert staged.read_bytes() == content.payload
            assert not _target(root, content.sha256).exists()
            assert not _commit_path(root, content.sha256).exists()
        assert len(set(digests)) == 4
        # Sibling units sharing a two-hex shard prefix coexist.
        shards = {path.name for path in (root / "child-inputs" / "sha256").iterdir()}
        assert shards == {digest[:2] for digest in digests}


@posix_only
def test_reconciled_source_stages_and_replays_byte_identically(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion = _committed_reconciled(scene)
        content = _derived(completion, 4)
        root = _init_root(tmp_path, "reconciled-root")
        assert stage_sidecar_child_input_content(
            root, completion, 4
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        snap = _tree_snapshot(root)
        assert stage_sidecar_child_input_content(
            root, completion, 4
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        assert _tree_snapshot(root) == snap
        assert _payload_temp(
            root, content.sha256, _owned_nonce(root, content.sha256)
        ).read_bytes() == content.payload


@posix_only
def test_nonce_is_fresh_csprng_hex_per_publication(tmp_path):
    with c4b1._attempt_scene(tmp_path, "nonces.db") as scene_a:
        completion_a = _committed(scene_a)
        with c4b1._attempt_scene(tmp_path, "nonces-b.db") as scene_b:
            completion_b = _committed_reconciled(scene_b)
            nonces = set()
            for completion, ordinal in (
                (completion_a, 1),
                (completion_a, 2),
                (completion_b, 1),
                (completion_b, 2),
            ):
                content = _derived(completion, ordinal)
                root = _init_root(tmp_path, f"nonce-root-{len(nonces)}")
                stage_sidecar_child_input_content(root, completion, ordinal)
                nonce = _owned_nonce(root, content.sha256)
                assert len(nonce) == 32
                assert all(char in "0123456789abcdef" for char in nonce)
                nonces.add(nonce)
            # Every distinct publication draws fresh 128-bit entropy.
            assert len(nonces) == 4


# --  6. the private-root revalidation boundary ---------------------------


@posix_only
def test_entry_rejects_roots_outside_the_private_protocol(tmp_path):
    with c4b1._attempt_scene(tmp_path, "roots.db") as scene:
        completion = _committed(scene)
        # An absent root is not initialized: only initialization may
        # create it, and staging creates nothing.
        absent = tmp_path / "absent-root"
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
            stage_sidecar_child_input_content(absent, completion, 1)
        assert str(error.value) == _ROOT_NOT_INITIALIZED_TEXT
        assert error.value.__cause__ is None
        assert error.value.__context__ is None
        assert not absent.exists()
        # A plain unmarked directory is exactly the crashed d4b2b1
        # initialization: permanently incomplete, never adopted.
        unmarked = tmp_path / "unmarked"
        unmarked.mkdir(0o700)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
            stage_sidecar_child_input_content(unmarked, completion, 1)
        assert str(error.value) == _ROOT_INITIALIZATION_INCOMPLETE_TEXT
        # Every hostile root spelling is the fixed root refusal, and
        # nothing is ever created for it.
        for hostile in (
            None,
            42,
            "",
            "relative/root",
            b"/tmp/x",
            tmp_path / "data" / "root",
            str(tmp_path / "DATA"),
        ):
            with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
                stage_sidecar_child_input_content(hostile, completion, 1)
            assert str(error.value) == _ROOT_REFUSED_TEXT
            assert error.value.__cause__ is None
        assert not (tmp_path / "data").exists()


@posix_only
def test_widened_or_replaced_shard_conflicts_before_staging(tmp_path):
    with c4b1._attempt_scene(tmp_path, "modes.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        # A widened root directory is the d4b2b1 root conflict.
        os.chmod(root, 0o755)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
            stage_sidecar_child_input_content(root, completion, 1)
        assert str(error.value) == _ROOT_CONFLICT_TEXT
        os.chmod(root, 0o700)
        # A widened existing shard directory is the staging conflict.
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        content = _derived(completion, 1)
        shard = _shard(root, content.sha256)
        os.chmod(shard, 0o755)
        before = _tree_snapshot(root)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        os.chmod(shard, 0o700)
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED


# --  7. no adoption: pre-seeded protocol leaves --------------------------


@posix_only
def test_pre_seeded_exact_target_is_never_adopted(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seed-target.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_shard(root, content.sha256)
        _plant_file(_target(root, content.sha256), content.payload)
        before = _tree_snapshot(root)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        # The exact pre-seeded bytes are preserved and never adopted,
        # linked, removed, or completed — and no intent appears.
        assert _tree_snapshot(root) == before
        assert not _intent_path(root, content.sha256).exists()


@posix_only
def test_pre_seeded_commit_record_always_conflicts(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seed-commit.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_shard(root, content.sha256)
        for blob in (b"{}", b"junk", b"x"):
            planted = _plant_file(_commit_path(root, content.sha256), blob)
            before = _tree_snapshot(root)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            assert planted.read_bytes() == blob
            planted.unlink()


@posix_only
def test_orphan_temporaries_are_unowned_and_preserved(tmp_path):
    with c4b1._attempt_scene(tmp_path, "orphans.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_shard(root, content.sha256)
        nonce = "ab" * 16
        cases = (
            (_payload_temp(root, content.sha256, nonce), content.payload),
            (_payload_temp(root, content.sha256, nonce), b"partial"),
            (_record_temp(root, content.sha256, nonce), b"{}"),
        )
        for path, blob in cases:
            _plant_file(path, blob)
            before = _tree_snapshot(root)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _UNOWNED_TEMP_TEXT,
            )
            # Preserved byte-identically, never adopted or cleaned,
            # and the refusal is stable across repeated calls.
            assert _tree_snapshot(root) == before
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _UNOWNED_TEMP_TEXT,
            )
            path.unlink()


@posix_only
def test_foreign_intents_conflict_and_are_preserved(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        source = encode_sidecar_child_binding_source_payload(completion)
        root = _init_root(tmp_path)
        _plant_shard(root, content.sha256)
        good = dict(
            publication_id=_derive_publication_id(source.sha256, 1, content.sha256),
            source_payload_sha256=source.sha256,
            unit_ordinal=1,
            child_input_sha256=content.sha256,
            payload_size=len(content.payload),
            nonce="cd" * 16,
            device="801",
            file="2a",
        )
        for drift in (
            {"publication_id": "v3cip_" + "00" * 32},
            {"source_payload_sha256": "0" * 64},
            {"unit_ordinal": 2},
            {"child_input_sha256": "0" * 64},
            {"payload_size": len(content.payload) + 1},
            {"nonce": "ef" * 16},
            {"device": "999"},
            {"file": "999"},
        ):
            payload = {**good, **drift}
            blob = _canonical_bytes(_intent_payload(**payload))
            _plant_file(_intent_path(root, content.sha256), blob)
            before = _tree_snapshot(root)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            _intent_path(root, content.sha256).unlink()
        # Malformed record bytes at the exact intent name conflict too.
        for blob in (b"x", b"{", b"\xef\xbb\xbf{}", b"x" * 4097):
            _plant_file(_intent_path(root, content.sha256), blob)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            _intent_path(root, content.sha256).unlink()


@posix_only
def test_intent_without_staged_payload_or_with_mismatch_conflicts(tmp_path):
    with c4b1._attempt_scene(tmp_path, "mismatch.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        nonce = "9a" * 16
        temp = _payload_temp(root, content.sha256, nonce)

        def _plant_intent(device: str, file: str, size=None) -> None:
            blob = _intent_for(
                root, completion, 1, content.sha256, nonce, device, file
            )
            if size is not None:
                blob = _canonical_bytes(
                    {
                        **json.loads(blob.decode("utf-8")),
                        "payload_size": size,
                    }
                )
            _plant_file(_intent_path(root, content.sha256), blob)

        # A valid self-consistent intent whose staged payload is
        # absent cannot prove continuity and is never continued.
        _plant_intent("801", "2a")
        before = _tree_snapshot(root)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        # A staged payload present but bound to a different identity.
        _plant_file(temp, content.payload)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        # A staged payload with wrong bytes for the right identity.
        info = os.stat(temp)
        _plant_intent(format(info.st_dev, "x"), format(info.st_ino, "x"))
        _plant_file(temp, content.payload[:-1] + b"X")
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        # A wrong-size record for the same bytes.
        _plant_file(temp, content.payload)
        _plant_intent(format(info.st_dev, "x"), format(info.st_ino, "x"), size=1)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        # Wrong mode on the staged payload.
        _plant_intent(format(info.st_dev, "x"), format(info.st_ino, "x"))
        _plant_file(temp, content.payload, mode=0o644)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        # A foreign extra hard link makes the staged payload
        # multi-linked: never claimed or unlinked.
        _plant_file(temp, content.payload)
        extra = shard / f".{content.sha256}.{'bb' * 16}.payload.tmp"
        os.link(temp, extra)
        try:
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
        finally:
            extra.unlink()
        # A symlinked staged payload never opens through the alias.
        temp.unlink()
        try:
            temp.symlink_to(_target(root, content.sha256))
        except (OSError, NotImplementedError):
            pytest.skip("symlinks unavailable")
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )


@posix_only
def test_unknown_leaves_and_symlinked_intents_conflict(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unknown.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        for name in (
            "notes.txt",
            ".hidden",
            "UPPER.JSON",
            f".{content.sha256}.x.tmp",
        ):
            planted = shard / name
            planted.write_bytes(b"x")
            before = _tree_snapshot(root)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            planted.unlink()
        try:
            _intent_path(root, content.sha256).symlink_to(
                _target(root, content.sha256)
            )
        except (OSError, NotImplementedError):
            pytest.skip("symlinks unavailable")
        before = _tree_snapshot(root)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before


# --  8. the frozen recovery continuation --------------------------------


@posix_only
def test_recovery_continues_an_exact_durable_intent(tmp_path):
    with c4b1._attempt_scene(tmp_path, "recovery.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        # A genuine first staging establishes the owned state.
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        nonce = _owned_nonce(root, content.sha256)
        # An orphan temporary of a foreign nonce alongside the valid
        # matching intent is preserved and ignored: the durable
        # intent governs, and the recovery continuation still holds.
        orphan = _plant_file(
            _payload_temp(root, content.sha256, "ee" * 16), content.payload
        )
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        assert orphan.read_bytes() == content.payload
        # The staged payload is re-proven on every recovery: mutated
        # bytes beneath the durable intent are a conflict.
        staged = _payload_temp(root, content.sha256, nonce)
        staged.write_bytes(content.payload[:-1] + b"X")
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )


@posix_only
def test_intent_link_before_unlink_crash_row_recovers(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crash-link.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        # The test, never the code, builds the crashed tree: staged
        # payload in place, record temporary written, intent linked,
        # record temporary not yet unlinked (the leaf has two links).
        _plant_shard(root, content.sha256)
        nonce = "5c" * 16
        staged = _plant_file(
            _payload_temp(root, content.sha256, nonce), content.payload
        )
        info = os.stat(staged)
        blob = _intent_for(
            root,
            completion,
            1,
            content.sha256,
            nonce,
            format(info.st_dev, "x"),
            format(info.st_ino, "x"),
        )
        record = _plant_file(_record_temp(root, content.sha256, nonce), blob)
        os.link(record, _intent_path(root, content.sha256))
        assert os.stat(_intent_path(root, content.sha256)).st_nlink == 2
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        # The one safe transition completed: only the intent's own
        # second link was removed; everything else is intact.
        assert not record.exists()
        assert os.stat(_intent_path(root, content.sha256)).st_nlink == 1
        assert staged.read_bytes() == content.payload
        assert not _target(root, content.sha256).exists()
        assert not _commit_path(root, content.sha256).exists()


@posix_only
def test_foreign_extra_link_on_intent_conflicts(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crash-foreign-link.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_shard(root, content.sha256)
        nonce = "7d" * 16
        staged = _plant_file(
            _payload_temp(root, content.sha256, nonce), content.payload
        )
        info = os.stat(staged)
        blob = _intent_for(
            root,
            completion,
            1,
            content.sha256,
            nonce,
            format(info.st_dev, "x"),
            format(info.st_ino, "x"),
        )
        intent = _plant_file(_intent_path(root, content.sha256), blob)
        # An extra hard link at a foreign nonce grammar name is not
        # the intent's own record temporary: never unlinked, and the
        # multi-linked leaf is never claimed.
        os.link(intent, _record_temp(root, content.sha256, "33" * 16))
        before = _tree_snapshot(root)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before


@posix_only
def test_sibling_publications_in_a_shared_shard_are_never_inspected(tmp_path):
    with c4b1._attempt_scene(tmp_path, "sibling.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        sibling = content.sha256[:2] + "0" * 62
        assert sibling != content.sha256
        # Grammar-valid protocol leaves of a sibling digest sharing
        # the two-hex shard are tolerated co-tenants.
        planted = (
            _plant_file(shard / f"{sibling}.json", b"sibling-content"),
            _plant_file(
                shard / f".{sibling}.publication-intent.v1.json", b"{}"
            ),
            _plant_file(
                shard / f".{sibling}.{'aa' * 16}.payload.tmp", b"partial"
            ),
        )
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        # Never opened, read as authority, unlinked, or claimed: the
        # sibling bytes are byte-identical and this digest owns only
        # its own leaves.
        assert planted[0].read_bytes() == b"sibling-content"
        assert planted[1].read_bytes() == b"{}"
        assert planted[2].read_bytes() == b"partial"
        assert not _target(root, content.sha256).exists()
        assert not _commit_path(root, content.sha256).exists()


@posix_only
def test_each_invocation_makes_exactly_one_bounded_shard_observation(
    tmp_path, monkeypatch
):
    """The R1 bounded-inspection regression.

    Exactly one capped name-only observation of the pinned shard
    happens per invocation — the single grammar classification — and
    the recovery continuation rechecks by exact deterministic name
    only; the unbounded whole-directory listing is never applied to
    the shard.
    """

    import trader.persistence.sidecar_child_input_staging_store as seam

    with c4b1._attempt_scene(tmp_path, "one-listing.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        excluded = {
            os.stat(root).st_ino,
            os.stat(root / "child-inputs").st_ino,
        }
        real_bounded = seam._bounded_shard_names
        real_listed = seam._listed_entries
        observations = [0]
        unbounded_shard_listings = [0]

        def _counting_bounded(fd):
            observations[0] += 1
            return real_bounded(fd)

        def _guarded_listed(fd):
            entries = real_listed(fd)
            if entries is not None:
                try:
                    info = os.fstat(fd)
                except OSError:
                    info = None
                if (
                    info is not None
                    and stat.S_ISDIR(info.st_mode)
                    and info.st_ino not in excluded
                ):
                    unbounded_shard_listings[0] += 1
            return entries

        with monkeypatch.context() as patched:
            patched.setattr(seam, "_bounded_shard_names", _counting_bounded)
            patched.setattr(seam, "_listed_entries", _guarded_listed)
            assert stage_sidecar_child_input_content(
                root, completion, 1
            ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
            assert observations[0] == 1
            assert unbounded_shard_listings[0] == 0
            assert stage_sidecar_child_input_content(
                root, completion, 1
            ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
            assert observations[0] == 2
            assert unbounded_shard_listings[0] == 0


def _plant_co_tenants(shard: Path, prefix: str, count: int, digest: str) -> None:
    """Plant grammar-valid sibling co-tenant content leaves."""

    for index in range(count):
        sibling = prefix + f"{index:062x}"
        assert sibling != digest
        (shard / f"{sibling}.json").write_bytes(b"co-tenant")


@posix_only
def test_fresh_staging_admits_at_the_headroom_boundary_and_recovers(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cap-admit.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        prefix = content.sha256[:2]
        # Exactly the admissible boundary: the observed names leave
        # the three frozen crash-boundary slots free (payload
        # temporary, record temporary, intent leaf), so staging
        # proceeds and the durable state stays inspectable.
        _plant_co_tenants(shard, prefix, _SHARD_NAME_CAP - 3, content.sha256)
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        # The next invocation's single bounded observation still sees
        # every entry — the writer never manufactured an unrecoverable
        # overflow — and the frozen recovery continuation replays.
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        assert not _target(root, content.sha256).exists()
        assert not _commit_path(root, content.sha256).exists()


@posix_only
def test_fresh_staging_without_headroom_refuses_before_mutation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cap-headroom.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 2, content.sha256
        )
        # One slot short of the frozen headroom: the observation
        # itself succeeds, but the fresh transition is refused before
        # any mutation — the tree is byte-identical and this digest
        # owns nothing.
        before = _tree_snapshot(root)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        assert not _intent_path(root, content.sha256).exists()
        assert not any(shard.glob(f".{content.sha256}.*"))


@posix_only
def test_namespace_lock_contention_refuses_before_mutation(tmp_path):
    """The R3 concurrent-writer serialization regression.

    A separately opened descriptor holding the exclusive nonblocking
    advisory lock on the pinned ``sha256`` namespace directory makes
    every staging invocation refuse with the fixed contention
    conflict before any mutation — not even the missing shard is
    created — and staging proceeds normally once the holder closes
    its descriptor.
    """

    import fcntl

    with c4b1._attempt_scene(tmp_path, "lock.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        holder = os.open(
            root / "child-inputs" / "sha256",
            os.O_RDONLY | os.O_DIRECTORY,
        )
        try:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = _tree_snapshot(root)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            # Byte-identical root: no shard, leaf, or temporary was
            # created under contention.
            assert _tree_snapshot(root) == before
            assert not _shard(root, content.sha256).exists()
        finally:
            os.close(holder)
        # Closing the holder's descriptor releases the kernel lock
        # and the same publication stages normally.
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED


@posix_only
def test_failed_lock_primitive_rejects_durably_before_mutation(
    tmp_path, monkeypatch
):
    """The R4 lock-primitive failure regression.

    A failing ``flock`` — anything other than contention — is the
    fixed durability refusal before any mutation: the initialized
    root is byte-identical and not even the shard exists.
    """

    import trader.persistence.sidecar_child_input_staging_store as seam

    with c4b1._attempt_scene(tmp_path, "lock-fail.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)

        def _failing_flock(fd, operation):
            raise OSError("lock-service-down")

        with monkeypatch.context() as patched:
            patched.setattr(seam._fcntl, "flock", _failing_flock)
            before = _tree_snapshot(root)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        assert _tree_snapshot(root) == before
        assert not _shard(root, content.sha256).exists()


@posix_only
def test_shard_observation_overflows_fail_closed_at_the_cap(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cap-overflow.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP + 1, content.sha256
        )
        # One entry beyond the observation cap: the bounded iterator
        # itself overflows and the fixed conflict fires before any
        # mutation with the tree byte-identical.
        before = _tree_snapshot(root)
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        assert not _intent_path(root, content.sha256).exists()


# --  9. injected failures at every durability boundary -------------------


@posix_only
def test_short_writes_complete_to_exact_bytes(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "short.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        real_write = os.write

        def _short_write(fd, data):
            view = memoryview(data)
            return real_write(fd, view[: min(len(view), 7)])

        with monkeypatch.context() as patched:
            patched.setattr(os, "write", _short_write)
            assert stage_sidecar_child_input_content(
                root, completion, 1
            ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        staged = _payload_temp(
            root, content.sha256, _owned_nonce(root, content.sha256)
        )
        assert staged.read_bytes() == content.payload


@posix_only
def test_zero_writes_reject_durably_before_any_intent(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "zero.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)

        def _zero_write(fd, data):
            return 0

        with monkeypatch.context() as patched:
            patched.setattr(os, "write", _zero_write)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        shard = _shard(root, content.sha256)
        names = sorted(entry.name for entry in shard.iterdir())
        # The partial temporary is preserved as the crash row it is;
        # no intent was ever linked.
        assert len(names) == 1 and names[0].endswith(".payload.tmp")
        assert not _intent_path(root, content.sha256).exists()


@posix_only
def test_file_fsync_failure_leaves_the_unowned_crash_row(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "fsync-file.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        real_fsync = os.fsync
        file_fsyncs = [0]

        def _failing_file_fsync(fd):
            if not stat.S_ISDIR(os.fstat(fd).st_mode):
                file_fsyncs[0] += 1
                if file_fsyncs[0] == 2:
                    raise OSError("disk-full")
            return real_fsync(fd)

        with monkeypatch.context() as patched:
            patched.setattr(os, "fsync", _failing_file_fsync)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        shard = _shard(root, content.sha256)
        kinds = sorted(name.rsplit(".", 2)[-2] for name in os.listdir(shard))
        assert kinds == ["payload", "record"]
        assert not _intent_path(root, content.sha256).exists()
        # Both temporaries are now unowned: a later invocation sees
        # the preserved crash row and stops.
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _UNOWNED_TEMP_TEXT,
        )


@posix_only
def test_directory_fsync_failure_after_intent_recovers(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "fsync-dir.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        real_fsync = os.fsync
        dir_fsyncs = [0]

        def _failing_dir_fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                dir_fsyncs[0] += 1
                if dir_fsyncs[0] == 2:
                    raise OSError("no-flush")
            return real_fsync(fd)

        with monkeypatch.context() as patched:
            patched.setattr(os, "fsync", _failing_dir_fsync)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        # The intent-link-before-directory-fsync ambiguity: the exact
        # canonical intent and its staged payload are durable facts,
        # and one later invocation resolves the phase.
        nonce = _owned_nonce(root, content.sha256)
        assert _intent_path(root, content.sha256).is_file()
        assert _payload_temp(root, content.sha256, nonce).is_file()
        assert not _record_temp(root, content.sha256, nonce).exists()
        assert stage_sidecar_child_input_content(
            root, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED


@posix_only
def test_link_collision_conflicts_and_preserves_every_file(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "collision.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)

        def _colliding_link(*args, **kwargs):
            raise FileExistsError()

        with monkeypatch.context() as patched:
            patched.setattr(os, "link", _colliding_link)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
        shard = _shard(root, content.sha256)
        names = sorted(entry.name for entry in shard.iterdir())
        # This invocation's own just-created temporaries are preserved
        # — never overwritten, renamed, or cleaned — and no intent or
        # target leaf exists.
        assert len(names) == 2
        assert any(name.endswith(".payload.tmp") for name in names)
        assert any(name.endswith(".record.tmp") for name in names)
        assert not _intent_path(root, content.sha256).exists()
        assert not _target(root, content.sha256).exists()
        # The preserved temporaries are unowned without a durable
        # matching intent: a later invocation stops.
        _assert_staging_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _UNOWNED_TEMP_TEXT,
        )


@posix_only
def test_link_and_unlink_failures_reject_durably_and_recover(
    tmp_path, monkeypatch
):
    with c4b1._attempt_scene(tmp_path, "link-fail.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content = _derived(completion, 1)

        def _failing_link(*args, **kwargs):
            raise OSError("cross-device")

        with monkeypatch.context() as patched:
            patched.setattr(os, "link", _failing_link)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        shard = _shard(root, content.sha256)
        names = sorted(entry.name for entry in shard.iterdir())
        assert len(names) == 2
        assert not _intent_path(root, content.sha256).exists()

        def _failing_unlink(*args, **kwargs):
            raise OSError("busy")

        with monkeypatch.context() as patched:
            patched.setattr(os, "unlink", _failing_unlink)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _UNOWNED_TEMP_TEXT,
            )
        # A fresh digest on a fresh root exercises the unlink crash
        # row: the linked intent plus its own record temporary
        # survive, and one later invocation completes the phase.
        root_b = _init_root(tmp_path, "link-fail-root-b")
        with monkeypatch.context() as patched:
            patched.setattr(os, "unlink", _failing_unlink)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root_b, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        assert _intent_path(root_b, content.sha256).is_file()
        nonce = _owned_nonce(root_b, content.sha256)
        assert _record_temp(root_b, content.sha256, nonce).is_file()
        assert os.stat(_intent_path(root_b, content.sha256)).st_nlink == 2
        assert stage_sidecar_child_input_content(
            root_b, completion, 1
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        assert os.stat(_intent_path(root_b, content.sha256)).st_nlink == 1
        assert not _target(root_b, content.sha256).exists()
        assert not _commit_path(root_b, content.sha256).exists()
        # A wholly fresh publication still stages after the injections.
        assert stage_sidecar_child_input_content(
            root_b, completion, 2
        ) is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED


@posix_only
def test_tampered_staging_bytes_conflict_before_publication(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "tamper.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        real_write = os.write
        written = [0]

        def _tampering_write(fd, data):
            count = real_write(fd, data)
            written[0] += count
            if written[0] >= len(content.payload):
                # Tamper with the staged payload behind the writer's
                # back: the no-follow reopen must catch the drift.
                os.lseek(fd, -1, os.SEEK_END)
                real_write(fd, b"X")
            return count

        with monkeypatch.context() as patched:
            patched.setattr(os, "write", _tampering_write)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
        assert not _intent_path(root, content.sha256).exists()


@posix_only
def test_hostile_exception_text_never_escapes(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "hostile.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        sentinel = "codex-sentinel-staging-leak-d4b2b2a"
        real_open = os.open

        def _hostile_open(path, flags, mode=0o777, **kwargs):
            if flags & os.O_CREAT and flags & os.O_EXCL:
                raise OSError(2, f"leak {sentinel} /secret/path")
            return real_open(path, flags, mode, **kwargs)

        with monkeypatch.context() as patched:
            patched.setattr(os, "open", _hostile_open)
            with pytest.raises(SidecarChildInputStagingStoreRejection) as excinfo:
                stage_sidecar_child_input_content(root, completion, 1)
        error = excinfo.value
        _assert_value_free(error, _STAGING_TEXTS)
        assert str(error) == _DURABILITY_UNSUPPORTED_TEXT
        formatted = "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        )
        for rendered in (str(error), repr(error), formatted):
            assert sentinel not in rendered
            assert "/secret/path" not in rendered


@posix_only
def test_flagless_platform_fails_closed_before_any_filesystem_access(
    tmp_path, monkeypatch
):
    import trader.persistence.sidecar_child_input_staging_store as seam

    with c4b1._attempt_scene(tmp_path, "flagless.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        before = _tree_snapshot(root)
        with monkeypatch.context() as patched:
            patched.setattr(seam, "_STAGING_OPERATIONS", False)
            _assert_staging_rejects(
                lambda: stage_sidecar_child_input_content(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        assert _tree_snapshot(root) == before


# -- 10. the Windows durability refusal ----------------------------------


@windows_only
def test_windows_refuses_before_the_first_mutation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "windows.db") as scene:
        completion = _committed(scene)
    root = tmp_path / "fresh-root"
    with pytest.raises(SidecarChildInputStagingStoreRejection) as excinfo:
        stage_sidecar_child_input_content(root, completion, 1)
    error = excinfo.value
    _assert_value_free(error, _STAGING_TEXTS)
    assert str(error) == _DURABILITY_UNSUPPORTED_TEXT
    assert not root.exists()
    assert "fresh-root" not in {entry.name for entry in tmp_path.iterdir()}
    # Even over an existing planted tree the refusal precedes every
    # filesystem fact and mutation, whatever the root spelling.
    planted = tmp_path / "planted"
    planted.mkdir()
    (planted / "keep.txt").write_bytes(b"keep")
    before = _tree_snapshot(planted)
    for hostile in (planted, str(planted), tmp_path / "data" / "root", None, 42):
        with pytest.raises(SidecarChildInputStagingStoreRejection) as excinfo:
            stage_sidecar_child_input_content(hostile, completion, 1)
        assert str(excinfo.value) == _DURABILITY_UNSUPPORTED_TEXT
        assert excinfo.value.__cause__ is None
    assert _tree_snapshot(planted) == before
