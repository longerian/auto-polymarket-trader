"""Hermetic V3-04V3d4b2b2b durable child-input publication tests.

Every test runs against explicit isolated temporary roots and V3
stores under ``tmp_path`` (never the live DB or the live ``data/``
tree) and proves the frozen d4b2b2b publication boundary over
genuine multi-unit original and reconciled V3-04V3c4c2 completions
minted by the unchanged predecessor chain and loaded file-direct
from the focused c4c2 suite: one separately named public entry
accepting only the genuine completion, the exact built-in integer
ordinal, and the explicit initialized private root; the canonical
content leaf published only by atomic same-directory no-replace
hard link from the exact intent-bound staged inode; the verified
staging link alone removed; the exact matching commit record written
and durably published under the already validated intent nonce; and
the sole ``COMMITTED`` disposition returned only after the complete
exact-byte, identity, source, record-chain, single-link, and
directory-durability verification, on fresh publication and replay
alike.

The crash matrix is exercised through test-planted partial states
(the test, never the code, builds every crashed tree) and injected
failures — short and zero writes, file and directory fsync failures,
link collisions and failures, unlink failures, tampered bytes,
symlinks, hard links, and hostile exception text — every one failing
with one fixed value-free typed rejection with suppressed cause and
context, no path or value ever rendered, and the complete prior tree
preserved. No pre-existing target, commit, temporary, or intent is
ever adopted: an exact-byte pre-seeded target or a same-byte foreign
target conflicts, a foreign or malformed intent, commit, or commit
relationship conflicts, an orphan temporary without a valid durable
matching intent is ``UNOWNED_TEMP`` and preserved, and every
preserved foreign or unowned leaf stays byte-identical. The earlier
staging API keeps its frozen ceiling — only ``OWNED_NOT_PUBLISHED``,
never a content or commit publication — and the publication
admission reserves the frozen four-name publication peak under the
4096-entry observation cap before any mutation. On Windows the entry
refuses with the one fixed durability rejection before the first
filesystem mutation; on POSIX the private modes, single-link
requirements, nonce grammar, and both record codecs are proven
byte-for-byte against independently recomputed canonical bytes.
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
from trader.application.sidecar_child_input_publication import (
    SIDECAR_CHILD_INPUT_PUBLICATION_COMMIT_SCHEMA,
    SIDECAR_CHILD_INPUT_PUBLICATION_ID_PREFIX,
    SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA,
    SidecarChildInputPublicationDisposition,
    publish_sidecar_child_input_content,
)
from trader.application.sidecar_child_input_staging import (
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
    _COMMIT_SCHEMA,
    _DURABILITY_UNSUPPORTED_TEXT,
    _INTENT_SCHEMA,
    _MAX_COMMIT_RECORD_BYTES,
    _MAX_PAYLOAD_BYTES,
    _PUBLICATION_ID_PREFIX,
    _SHARD_NAME_CAP,
    _STAGING_ARGUMENT_TEXT,
    _STAGING_CONFLICT_TEXT,
    _UNOWNED_TEMP_TEXT,
    SidecarChildInputStagingStoreRejection,
    _decode_commit,
    _derive_publication_id,
    _encode_commit,
    _publish_private_sidecar_child_input_content,
)

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_input_publication_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4c1.c4b1

_POSIX = os.name == "posix"

#: POSIX-only publication protocol proof; the Windows contract has
#: its own fixed pre-mutation refusal proof below.
posix_only = pytest.mark.skipif(not _POSIX, reason="posix-only publication protocol")

#: The complementary Windows proof of the fixed pre-mutation refusal.
windows_only = pytest.mark.skipif(_POSIX, reason="windows durability refusal")

#: The fixed seam texts every publication failure may take —
#: asserting membership in this closed set is the value-free proof.
_PUBLICATION_TEXTS = frozenset(
    {
        _STAGING_ARGUMENT_TEXT,
        _DURABILITY_UNSUPPORTED_TEXT,
        _STAGING_CONFLICT_TEXT,
        _UNOWNED_TEMP_TEXT,
    }
)

#: Every durable table the genuine scene can touch; the no-write
#: proofs count them all before and after publication.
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
    return _derive_publication_id(_source_sha256(completion), ordinal, content.sha256)


def _publish(root, completion, ordinal: int):
    """The one publication entry over one genuine source/unit."""

    return publish_sidecar_child_input_content(root, completion, ordinal)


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


def _plant_file(path: Path, blob: bytes, mode: int = 0o600) -> Path:
    path.write_bytes(blob)
    os.chmod(path, mode)
    return path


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


def _assert_publication_rejects(operation, text: str) -> None:
    """One publication operation must fail with the one fixed text."""

    with pytest.raises(SidecarChildInputStagingStoreRejection) as error:
        operation()
    _assert_value_free(error.value, _PUBLICATION_TEXTS)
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


def _commit_payload(
    *,
    publication_id: str,
    intent_sha256: str,
    source_payload_sha256: str,
    unit_ordinal: int,
    child_input_sha256: str,
    payload_size: int,
    nonce: str,
    device: str,
    file: str,
) -> dict:
    """The exact frozen commit key set with the chosen field values."""

    return {
        "$schema": "v3.sidecar-child-input-publication-commit.v1",
        "child_input_ref": f"v3://child-inputs/sha256:{child_input_sha256}",
        "child_input_sha256": child_input_sha256,
        "intent_sha256": intent_sha256,
        "nonce": nonce,
        "payload_size": payload_size,
        "publication_id": publication_id,
        "source_payload_sha256": source_payload_sha256,
        "target_file_identity": {
            "device": device,
            "file": file,
            "kind": "posix-dev-ino-v1",
        },
        "unit_ordinal": unit_ordinal,
    }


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


def _owned_nonce(root: Path, digest: str) -> str:
    """The staged nonce recorded by one owned intent."""

    fields = json.loads(_intent_path(root, digest).read_bytes().decode("utf-8"))
    return fields["nonce"]


def _expected_commit_blob(
    root: Path, completion, ordinal: int, digest: str, nonce: str
) -> bytes:
    """The exact canonical commit bytes of one published chain."""

    intent_blob = _intent_path(root, digest).read_bytes()
    content = _derived(completion, ordinal)
    info = os.stat(_target(root, digest))
    return _canonical_bytes(
        _commit_payload(
            publication_id=_publication_id(completion, ordinal),
            intent_sha256=hashlib.sha256(intent_blob).hexdigest(),
            source_payload_sha256=_source_sha256(completion),
            unit_ordinal=ordinal,
            child_input_sha256=content.sha256,
            payload_size=len(content.payload),
            nonce=nonce,
            device=format(info.st_dev, "x"),
            file=format(info.st_ino, "x"),
        )
    )


def _plant_owned_staging(
    root: Path, completion, ordinal: int, nonce: str = "5c" * 16
) -> tuple:
    """Plant the owned-staging tree {intent + staged payload}; facts."""

    content = _derived(completion, ordinal)
    _plant_shard(root, content.sha256)
    staged = _plant_file(_payload_temp(root, content.sha256, nonce), content.payload)
    info = os.stat(staged)
    blob = _intent_for(
        root,
        completion,
        ordinal,
        content.sha256,
        nonce,
        format(info.st_dev, "x"),
        format(info.st_ino, "x"),
    )
    _plant_file(_intent_path(root, content.sha256), blob)
    return content, nonce, blob


def _plant_published_target(
    root: Path, completion, ordinal: int, nonce: str = "5c" * 16
) -> tuple:
    """Plant {intent + single-link target}; return (content, nonce)."""

    content, nonce, _ = _plant_owned_staging(root, completion, ordinal, nonce)
    staged = _payload_temp(root, content.sha256, nonce)
    os.link(staged, _target(root, content.sha256))
    staged.unlink()
    assert os.stat(_target(root, content.sha256)).st_nlink == 1
    return content, nonce


def _plant_commit_record(
    root: Path, completion, ordinal: int, digest: str, blob: bytes, nonce: str
) -> Path:
    """Plant the commit leaf from one record temporary (two links)."""

    record = _plant_file(_record_temp(root, digest, nonce), blob)
    os.link(record, _commit_path(root, digest))
    record.unlink()
    return _commit_path(root, digest)


def _plant_co_tenants(shard: Path, prefix: str, count: int, digest: str) -> None:
    """Plant grammar-valid sibling co-tenant content leaves."""

    for index in range(count):
        sibling = prefix + f"{index:062x}"
        assert sibling != digest
        (shard / f"{sibling}.json").write_bytes(b"co-tenant")


# --  1. the frozen public surface ---------------------------------------


def test_the_public_surface_is_exactly_one_entry_and_one_committed_value():
    signature = inspect.signature(publish_sidecar_child_input_content)
    assert list(signature.parameters) == ["root", "completion", "unit_ordinal"]
    for parameter in signature.parameters.values():
        assert parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
        assert parameter.default is inspect.Parameter.empty
    assert signature.return_annotation is not inspect.Signature.empty
    members = set(SidecarChildInputPublicationDisposition)
    assert members == {SidecarChildInputPublicationDisposition.COMMITTED}
    assert SidecarChildInputPublicationDisposition.COMMITTED.value == "committed"
    assert SIDECAR_CHILD_INPUT_PUBLICATION_IDENTITY_SCHEMA == (
        "v3.sidecar-child-input-publication-identity.v1"
    )
    assert (
        SIDECAR_CHILD_INPUT_PUBLICATION_ID_PREFIX
        == _PUBLICATION_ID_PREFIX
        == ("v3cip_")
    )
    assert (
        SIDECAR_CHILD_INPUT_PUBLICATION_COMMIT_SCHEMA
        == _COMMIT_SCHEMA
        == ("v3.sidecar-child-input-publication-commit.v1")
    )
    assert _MAX_COMMIT_RECORD_BYTES == 4096
    assert _MAX_PAYLOAD_BYTES == 1_048_576


def test_exactly_one_public_value_says_committed_nowhere_else():
    """The sole committed spelling and the unchanged staging ceiling.

    The staging disposition still holds exactly its one member, the
    publication modules carry no intermediate or foreign publication
    classification vocabulary, and neither new surface is a package
    aggregate export: the public APIs live only on their dedicated
    module paths.
    """

    import trader.application as application_package
    import trader.application.sidecar_child_input_publication as app_module
    import trader.persistence as persistence_package
    import trader.persistence.sidecar_child_input_staging_store as seam

    assert {member.name for member in SidecarChildInputStagingDisposition} == {
        "OWNED_NOT_PUBLISHED"
    }
    absent_everywhere = (
        "OWNED_NOT_PUBLISHED",
        "FOREIGN_CONTENT_CONFLICT",
        "FOREIGN_INTENT_CONFLICT",
        "FOREIGN_TARGET_CONFLICT",
        "INCOMPLETE_OWNED_PUBLICATION",
        "COMMIT_RECORD_CONFLICT",
    )
    for module in (app_module, seam):
        for absent in absent_everywhere:
            assert not hasattr(module, absent), absent
    assert {member.name for member in SidecarChildInputPublicationDisposition} == {
        "COMMITTED"
    }
    for aggregator in (application_package, persistence_package):
        for exported in (
            "publish_sidecar_child_input_content",
            "SidecarChildInputPublicationDisposition",
            "_publish_private_sidecar_child_input_content",
        ):
            assert exported not in aggregator.__all__
            assert not hasattr(aggregator, exported)


def test_importing_product_control_modules_loads_no_publication_surface():
    """The import-boundary regression extended to the new module.

    Importing the Product Control application module or any
    persistence module executes its package aggregator; neither may
    transitively load either staging module or the new publication
    module.
    """

    probe = (
        "import json, sys\n"
        "import trader.application.product_control_read\n"
        "import trader.persistence.sidecar_child_binding_read\n"
        "watched = [\n"
        "    'trader.application.sidecar_child_input_staging',\n"
        "    'trader.persistence.sidecar_child_input_staging_store',\n"
        "    'trader.application.sidecar_child_input_publication',\n"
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
            SidecarChildInputPublicationDisposition,
        ):
            with pytest.raises(SidecarChildInputContentRejection) as error:
                publish_sidecar_child_input_content("unused", hostile, 1)
            _assert_value_free(
                error.value, frozenset({_APP_GENUINE_TEXT, _APP_ORDINAL_TEXT})
            )
            assert str(error.value) == _APP_GENUINE_TEXT
        for bad_ordinal in (True, False, 1.0, "1", None, 0, -1, 5, 65, 2**64):
            with pytest.raises(SidecarChildInputContentRejection) as error:
                publish_sidecar_child_input_content("unused", completion, bad_ordinal)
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
            _assert_publication_rejects(
                lambda drift=drift: _publish_private_sidecar_child_input_content(
                    **{**good, **drift}
                ),
                _STAGING_ARGUMENT_TEXT,
            )


# --  2. the strict commit-record codec ----------------------------------


def test_commit_codec_encodes_the_exact_frozen_bytes():
    blob = _encode_commit(
        publication_id="v3cip_" + "ab" * 32,
        intent_sha256="cd" * 32,
        source_payload_sha256="ce" * 32,
        unit_ordinal=3,
        child_input_ref="v3://child-inputs/sha256:" + "ef" * 32,
        child_input_sha256="ef" * 32,
        payload_size=128,
        nonce="12" * 16,
        device="801",
        file="2a",
    )
    assert blob == _canonical_bytes(
        _commit_payload(
            publication_id="v3cip_" + "ab" * 32,
            intent_sha256="cd" * 32,
            source_payload_sha256="ce" * 32,
            unit_ordinal=3,
            child_input_sha256="ef" * 32,
            payload_size=128,
            nonce="12" * 16,
            device="801",
            file="2a",
        )
    )
    assert _decode_commit(blob) == (
        "v3cip_" + "ab" * 32,
        "cd" * 32,
        "ce" * 32,
        3,
        "v3://child-inputs/sha256:" + "ef" * 32,
        "ef" * 32,
        128,
        "12" * 16,
        "801",
        "2a",
    )


def test_commit_encoder_fences_every_field():
    good = dict(
        publication_id="v3cip_" + "ab" * 32,
        intent_sha256="cd" * 32,
        source_payload_sha256="ce" * 32,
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
        {"publication_id": "v3cip_" + "ab" * 31},
        {"intent_sha256": "CD" * 32},
        {"intent_sha256": "cd" * 31},
        {"source_payload_sha256": "CE" * 32},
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
        _assert_publication_rejects(
            lambda drift=drift: _encode_commit(**{**good, **drift}),
            _STAGING_ARGUMENT_TEXT,
        )
    mismatched = dict(good, child_input_ref="v3://child-inputs/sha256:" + "cd" * 32)
    _assert_publication_rejects(
        lambda: _encode_commit(**mismatched), _STAGING_ARGUMENT_TEXT
    )


def test_commit_decoder_rejects_every_noncanonical_vector():
    valid = _canonical_bytes(
        _commit_payload(
            publication_id="v3cip_" + "ab" * 32,
            intent_sha256="cd" * 32,
            source_payload_sha256="ce" * 32,
            unit_ordinal=1,
            child_input_sha256="ef" * 32,
            payload_size=9,
            nonce="12" * 16,
            device="801",
            file="2a",
        )
    )
    assert _decode_commit(valid) is not None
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
        _mutate(**{"$schema": "v3.sidecar-child-input-publication-commit.v2"}),
        _mutate(**{"$schema": _INTENT_SCHEMA}),
        _mutate(
            target_file_identity={
                "kind": "windows-volume-fileindex-v1",
                "device": "801",
                "file": "2a",
            }
        ),
        json.dumps(fields, sort_keys=False, separators=(", ", ": ")).encode(),
        b'{"$schema":"v3.sidecar-child-input-publication-commit.v1",'
        b'"$schema":"v3.sidecar-child-input-publication-commit.v1"}',
        b'{"$schema":"v3.sidecar-child-input-publication-commit.v1","x":NaN}',
    ]
    for drift in (
        {"publication_id": "v3cip_" + "AB" * 32},
        {"publication_id": "ab" * 32},
        {"intent_sha256": "CD" * 32},
        {"intent_sha256": 12345678},
        {"source_payload_sha256": "CE" * 32},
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
        {"target_file_identity": {"kind": "posix-dev-ino-v1", "device": "801"}},
        {"target_file_identity": "801:2a"},
        {"extra": 1},
    ):
        vectors.append(_mutate(**drift))
    for vector in vectors:
        assert _decode_commit(vector) is None, vector[:80]


# --  3. the fresh complete publication ----------------------------------


@posix_only
def test_fresh_publication_creates_exactly_the_committed_state(tmp_path):
    with c4b1._attempt_scene(tmp_path, "fresh.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        db_path = tmp_path / "fresh.db"
        before = {table: c4c2._row_count(db_path, table) for table in _DURABLE_TABLES}
        root = _init_root(tmp_path)
        root_before = _tree_snapshot(root)
        result = _publish(root, completion, 1)
        assert result is SidecarChildInputPublicationDisposition.COMMITTED
        after = {table: c4c2._row_count(db_path, table) for table in _DURABLE_TABLES}
        assert after == before
        # The root tree gains exactly the one shard and this digest's
        # three durable protocol leaves; every temporary is gone.
        new_entries = set(_tree_snapshot(root)) - set(root_before)
        assert new_entries == {
            f"child-inputs/sha256/{content.sha256[:2]}",
            f"child-inputs/sha256/{content.sha256[:2]}/{content.sha256}.json",
            f"child-inputs/sha256/{content.sha256[:2]}/"
            f".{content.sha256}.publication-intent.v1.json",
            f"child-inputs/sha256/{content.sha256[:2]}/"
            f".{content.sha256}.publication-commit.v1.json",
        }
        shard = _shard(root, content.sha256)
        assert stat.S_IMODE(os.stat(shard).st_mode) == 0o700
        names = sorted(os.listdir(shard))
        assert len(names) == 3
        # The canonical content leaf: exact bytes, private, single link.
        target = _target(root, content.sha256)
        assert target.read_bytes() == content.payload
        info = os.stat(target)
        assert stat.S_IMODE(info.st_mode) == 0o600
        assert info.st_uid == os.geteuid()
        assert info.st_nlink == 1
        # The intent binds the target inode as its staged identity.
        intent_blob = _intent_path(root, content.sha256).read_bytes()
        fields = json.loads(intent_blob.decode("utf-8"))
        nonce = fields["nonce"]
        assert (format(info.st_dev, "x"), format(info.st_ino, "x")) == (
            fields["staged_file_identity"]["device"],
            fields["staged_file_identity"]["file"],
        )
        assert intent_blob == _intent_for(
            root,
            completion,
            1,
            content.sha256,
            nonce,
            fields["staged_file_identity"]["device"],
            fields["staged_file_identity"]["file"],
        )
        intent_info = os.stat(_intent_path(root, content.sha256))
        assert stat.S_IMODE(intent_info.st_mode) == 0o600
        assert intent_info.st_nlink == 1
        # The commit record binds the exact intent bytes, the intent
        # nonce, and the target identity — byte-for-byte the frozen
        # canonical record.
        commit_blob = _commit_path(root, content.sha256).read_bytes()
        assert commit_blob == _expected_commit_blob(
            root, completion, 1, content.sha256, nonce
        )
        commit_info = os.stat(_commit_path(root, content.sha256))
        assert stat.S_IMODE(commit_info.st_mode) == 0o600
        assert commit_info.st_nlink == 1
        # No protocol temporary of this digest survives.
        assert not any(shard.glob(f".{content.sha256}.*.tmp"))


@posix_only
def test_reconciled_source_publishes_and_replays_byte_identically(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion = _committed_reconciled(scene)
        content = _derived(completion, 4)
        root = _init_root(tmp_path, "reconciled-root")
        assert _publish(root, completion, 4) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        snapshot = _tree_snapshot(root)
        assert _publish(root, completion, 4) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert _tree_snapshot(root) == snapshot
        assert _target(root, content.sha256).read_bytes() == content.payload


@posix_only
def test_every_unit_of_one_batch_publishes_independently(tmp_path):
    with c4b1._attempt_scene(tmp_path, "batch.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        digests = []
        for ordinal in (1, 2, 3, 4):
            content = _derived(completion, ordinal)
            assert _publish(root, completion, ordinal) is (
                SidecarChildInputPublicationDisposition.COMMITTED
            )
            digests.append(content.sha256)
            assert _target(root, content.sha256).read_bytes() == content.payload
            assert _commit_path(root, content.sha256).is_file()
        assert len(set(digests)) == 4
        shards = {path.name for path in (root / "child-inputs" / "sha256").iterdir()}
        assert shards == {digest[:2] for digest in digests}


@posix_only
def test_publication_after_explicit_staging_consumes_the_owned_state(tmp_path):
    """The two public entries compose exactly at the owned boundary."""

    with c4b1._attempt_scene(tmp_path, "compose.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 2)
        root = _init_root(tmp_path)
        staged = stage_sidecar_child_input_content(root, completion, 2)
        assert staged is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        nonce = _owned_nonce(root, content.sha256)
        assert not _target(root, content.sha256).exists()
        assert not _commit_path(root, content.sha256).exists()
        assert _publish(root, completion, 2) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        # The staged payload temporary is retired; the durable nonce
        # and staged inode identity carry through to the target and
        # the commit record.
        assert not _payload_temp(root, content.sha256, nonce).exists()
        assert _owned_nonce(root, content.sha256) == nonce
        assert os.stat(_target(root, content.sha256)).st_nlink == 1
        assert _commit_path(root, content.sha256).read_bytes() == (
            _expected_commit_blob(root, completion, 2, content.sha256, nonce)
        )


@posix_only
def test_staging_ceiling_survives_the_publication_gate(tmp_path):
    """The earlier staging API still never publishes and now conflicts
    over a committed digest it must not touch."""

    with c4b1._attempt_scene(tmp_path, "ceiling.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        assert not _target(root, content.sha256).exists()
        assert not _commit_path(root, content.sha256).exists()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: stage_sidecar_child_input_content(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        # The committed tree is preserved untouched by the refusal.
        assert _tree_snapshot(root) == before
        # A fresh digest on the same root still stages (never
        # publishes) and then publishes through the new entry.
        other = _derived(completion, 3)
        assert (
            stage_sidecar_child_input_content(root, completion, 3)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        assert not _target(root, other.sha256).exists()
        assert _publish(root, completion, 3) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_publication_replays_idempotently_with_a_fresh_final_fsync(
    tmp_path, monkeypatch
):
    with c4b1._attempt_scene(tmp_path, "replay.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        snapshot = _tree_snapshot(root)
        shard_ino = os.stat(_shard(root, content.sha256)).st_ino
        real_fsync = os.fsync
        dir_fsyncs = [0]

        def _counting_fsync(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode) and info.st_ino == shard_ino:
                dir_fsyncs[0] += 1
            return real_fsync(fd)

        with monkeypatch.context() as patched:
            patched.setattr(os, "fsync", _counting_fsync)
            assert _publish(root, completion, 1) is (
                SidecarChildInputPublicationDisposition.COMMITTED
            )
        # Replay repeats the full proof including a fresh final
        # shard-directory fsync, and mutates nothing.
        assert dir_fsyncs[0] >= 1
        assert _tree_snapshot(root) == snapshot


@posix_only
def test_each_publication_invocation_makes_exactly_one_bounded_observation(
    tmp_path, monkeypatch
):
    """The bounded-inspection regression extended to publication.

    Exactly one capped name-only observation of the pinned shard
    happens per invocation — fresh publication and committed replay
    alike — and the unbounded whole-directory listing is never
    applied to the shard or the namespace directory.
    """

    import trader.persistence.sidecar_child_input_staging_store as seam

    with c4b1._attempt_scene(tmp_path, "one-listing.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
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
            assert _publish(root, completion, 1) is (
                SidecarChildInputPublicationDisposition.COMMITTED
            )
            assert observations[0] == 1
            assert unbounded_shard_listings[0] == 0
            assert _publish(root, completion, 1) is (
                SidecarChildInputPublicationDisposition.COMMITTED
            )
            assert observations[0] == 2
            assert unbounded_shard_listings[0] == 0
        assert not any(_shard(root, content.sha256).glob("*.tmp"))


# --  4. the frozen crash-boundary recovery -------------------------------


@posix_only
def test_intent_link_crash_row_recovers_through_publication(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crash-intent.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content = _derived(completion, 1)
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
        # The test, never the code, builds the crashed tree: intent
        # linked from its record temporary, not yet unlinked.
        record = _plant_file(_record_temp(root, content.sha256, nonce), blob)
        os.link(record, _intent_path(root, content.sha256))
        assert os.stat(_intent_path(root, content.sha256)).st_nlink == 2
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert not record.exists()
        assert not staged.exists()
        assert os.stat(_target(root, content.sha256)).st_nlink == 1
        assert _commit_path(root, content.sha256).read_bytes() == (
            _expected_commit_blob(root, completion, 1, content.sha256, nonce)
        )


@posix_only
def test_linked_target_crash_rows_recover_the_staging_unlink(tmp_path):
    """Both two-link target rows — content-link uncertainty and the
    durable staging hard link — resolve through the same proof."""

    with c4b1._attempt_scene(tmp_path, "crash-linked.db") as scene:
        completion = _committed(scene)
        for ordinal in (1, 2):
            root = _init_root(tmp_path, f"linked-root-{ordinal}")
            content = _derived(completion, ordinal)
            _plant_shard(root, content.sha256)
            nonce = "7a" * 16
            staged = _plant_file(
                _payload_temp(root, content.sha256, nonce), content.payload
            )
            info = os.stat(staged)
            _plant_file(
                _intent_path(root, content.sha256),
                _intent_for(
                    root,
                    completion,
                    ordinal,
                    content.sha256,
                    nonce,
                    format(info.st_dev, "x"),
                    format(info.st_ino, "x"),
                ),
            )
            os.link(staged, _target(root, content.sha256))
            assert os.stat(_target(root, content.sha256)).st_nlink == 2
            assert _publish(root, completion, ordinal) is (
                SidecarChildInputPublicationDisposition.COMMITTED
            )
            # Only the verified staging link was removed; the target
            # is single-linked at the staged inode and the commit
            # record binds that exact identity.
            assert not staged.exists()
            target_info = os.stat(_target(root, content.sha256))
            assert target_info.st_nlink == 1
            assert (target_info.st_dev, target_info.st_ino) == (
                info.st_dev,
                info.st_ino,
            )
            assert _commit_path(root, content.sha256).read_bytes() == (
                _expected_commit_blob(root, completion, ordinal, content.sha256, nonce)
            )


@posix_only
def test_third_link_appearing_between_the_two_link_checks_conflicts(
    tmp_path, monkeypatch
):
    """The staged-name fact must prove two links on its own handle.

    The two-link crash row is planted with exactly two links; a
    foreign third name is hard-linked onto the staged inode after
    the target was opened but before the staging name is opened, so
    the target fact holds two links while the fresh staged-name fact
    holds three. The staging name is never unlinked, nothing is
    claimed, and the whole crashed tree — the foreign link included
    — is preserved byte-identically.
    """

    import trader.persistence.sidecar_child_input_staging_store as seam

    with c4b1._attempt_scene(tmp_path, "crash-third-link.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content = _derived(completion, 1)
        _plant_shard(root, content.sha256)
        nonce = "6b" * 16
        staged = _plant_file(
            _payload_temp(root, content.sha256, nonce), content.payload
        )
        info = os.stat(staged)
        _plant_file(
            _intent_path(root, content.sha256),
            _intent_for(
                root,
                completion,
                1,
                content.sha256,
                nonce,
                format(info.st_dev, "x"),
                format(info.st_ino, "x"),
            ),
        )
        os.link(staged, _target(root, content.sha256))
        assert os.stat(_target(root, content.sha256)).st_nlink == 2
        sibling = content.sha256[:2] + "c" * 62
        assert sibling != content.sha256
        extra = _shard(root, content.sha256) / f"{sibling}.json"
        real_load = seam._load_entry
        planted = [False]

        def _linking_load(dir_fd, name, ceiling):
            loaded = real_load(dir_fd, name, ceiling)
            if (
                loaded is not None
                and not planted[0]
                and name == f"{content.sha256}.json"
                and stat.S_ISREG(loaded[0].st_mode)
                and (loaded[0].st_dev, loaded[0].st_ino) == (info.st_dev, info.st_ino)
            ):
                # Between the target fact and the staging-name fact,
                # a foreign actor adds the third link.
                planted[0] = True
                os.link(staged, extra)
            return loaded

        with monkeypatch.context() as patched:
            patched.setattr(seam, "_load_entry", _linking_load)
            before = _tree_snapshot(root)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert planted[0]
        snapshot_with_extra = _tree_snapshot(root)
        assert snapshot_with_extra != before
        assert extra.exists()
        assert staged.read_bytes() == content.payload
        assert os.stat(_target(root, content.sha256)).st_nlink == 3
        # The refusal is stable over the now-static foreign tree and
        # removes nothing; only the test's own unlink restores the
        # two-link crash row, which then recovers as frozen.
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == snapshot_with_extra
        extra.unlink()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert not staged.exists()


@posix_only
def test_single_link_target_without_commit_completes(tmp_path):
    """The staging-unlink-uncertain and no-commit rows share one tree."""

    with c4b1._attempt_scene(tmp_path, "crash-nocommit.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content, nonce = _plant_published_target(root, completion, 3)
        assert not _commit_path(root, content.sha256).exists()
        assert _publish(root, completion, 3) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert _target(root, content.sha256).read_bytes() == content.payload
        assert os.stat(_target(root, content.sha256)).st_nlink == 1
        assert _commit_path(root, content.sha256).read_bytes() == (
            _expected_commit_blob(root, completion, 3, content.sha256, nonce)
        )


@posix_only
def test_complete_commit_temp_crash_row_is_adopted(tmp_path):
    """A crash after the commit temporary was fully written continues
    by adopting the exact complete canonical record."""

    with c4b1._attempt_scene(tmp_path, "crash-temp.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content, nonce = _plant_published_target(root, completion, 1)
        # The exact commit record the writer would create, written by
        # the test as the crashed record temporary.
        blob = _expected_commit_blob(root, completion, 1, content.sha256, nonce)
        temp = _plant_file(_record_temp(root, content.sha256, nonce), blob)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert not temp.exists()
        assert _commit_path(root, content.sha256).read_bytes() == blob
        assert os.stat(_commit_path(root, content.sha256)).st_nlink == 1
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_partial_commit_temp_is_preserved_without_authority(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crash-partial.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content, nonce = _plant_published_target(root, completion, 1)
        for blob in (b"", b"{", b"x" * 4097, b"partial-record"):
            temp = _plant_file(_record_temp(root, content.sha256, nonce), blob)
            before = _tree_snapshot(root)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            # The partial temporary is preserved byte-identically and
            # no commit leaf ever appears; the refusal is stable.
            assert _tree_snapshot(root) == before
            assert temp.read_bytes() == blob
            assert not _commit_path(root, content.sha256).exists()
            temp.unlink()


@posix_only
def test_commit_link_before_final_fsync_recovers_to_committed(tmp_path):
    with c4b1._attempt_scene(tmp_path, "crash-commit.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content, nonce = _plant_published_target(root, completion, 2)
        blob = _expected_commit_blob(root, completion, 2, content.sha256, nonce)
        # The test plants the commit linked from its record temporary
        # with the unlink not yet done: the commit leaf has two links.
        record = _plant_file(_record_temp(root, content.sha256, nonce), blob)
        os.link(record, _commit_path(root, content.sha256))
        assert os.stat(_commit_path(root, content.sha256)).st_nlink == 2
        assert _publish(root, completion, 2) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert not record.exists()
        assert os.stat(_commit_path(root, content.sha256)).st_nlink == 1
        assert _commit_path(root, content.sha256).read_bytes() == blob


# --  5. no adoption: foreign and unowned states --------------------------


@posix_only
def test_pre_seeded_exact_target_is_never_adopted(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seed-target.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_shard(root, content.sha256)
        _plant_file(_target(root, content.sha256), content.payload)
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        assert not _intent_path(root, content.sha256).exists()


@posix_only
def test_same_byte_foreign_target_identity_conflicts(tmp_path):
    """A target with exact bytes but a foreign inode is never claimed."""

    with c4b1._attempt_scene(tmp_path, "foreign-target.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_owned_staging(root, completion, 1)
        # A foreign file with the exact bytes, hard-linked to the
        # canonical name: identity differs from the staged inode.
        foreign = _plant_file(
            _shard(root, content.sha256) / f"{content.sha256[:2]}foreign.tmp",
            content.payload,
        )
        os.link(foreign, _target(root, content.sha256))
        foreign.unlink()
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        assert _target(root, content.sha256).read_bytes() == content.payload
        assert not _commit_path(root, content.sha256).exists()


@posix_only
def test_pre_seeded_and_foreign_commit_records_conflict(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seed-commit.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        # A commit without the full chain conflicts, whatever bytes.
        _plant_shard(root, content.sha256)
        for blob in (b"{}", b"junk", b"x"):
            planted = _plant_file(_commit_path(root, content.sha256), blob)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert planted.read_bytes() == blob
            planted.unlink()
        # A fully valid target plus a commit record whose exact bytes
        # are wrong for this chain conflicts and is preserved.
        content, nonce = _plant_published_target(root, completion, 1)
        good = json.loads(
            _expected_commit_blob(root, completion, 1, content.sha256, nonce).decode(
                "utf-8"
            )
        )
        drifts = (
            {"intent_sha256": "0" * 64},
            {"nonce": "ee" * 16},
            {"unit_ordinal": 2},
            {"source_payload_sha256": "0" * 64},
            {"publication_id": "v3cip_" + "00" * 32},
            {"payload_size": good["payload_size"] + 1},
            {
                "target_file_identity": {
                    "device": "999",
                    "file": "999",
                    "kind": "posix-dev-ino-v1",
                }
            },
            {"child_input_ref": f"v3://child-inputs/sha256:{'0' * 64}"},
            {"child_input_sha256": "0" * 64},
        )
        for drift in drifts:
            blob = _canonical_bytes({**good, **drift})
            planted = _plant_file(_commit_path(root, content.sha256), blob)
            before = _tree_snapshot(root)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            planted.unlink()
        # Malformed, oversized, and noncanonical records too.
        spaced = json.dumps(good, sort_keys=True).replace('":', '": ').encode("utf-8")
        for blob in (b"x", b"{", b"\xef\xbb\xbf{}", b"x" * 4097, spaced):
            planted = _plant_file(_commit_path(root, content.sha256), blob)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert planted.read_bytes() == blob
            planted.unlink()


@posix_only
def test_tampered_committed_chain_conflicts_and_is_preserved(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tampered.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        original = _target(root, content.sha256).read_bytes()
        # Tampered target bytes beneath a durable commit: preserved,
        # never repaired or re-published.
        _target(root, content.sha256).write_bytes(original[:-1] + b"X")
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        # A widened target mode is equally a conflict.
        os.chmod(_target(root, content.sha256), 0o644)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        os.chmod(_target(root, content.sha256), 0o600)
        _target(root, content.sha256).write_bytes(original)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_foreign_intents_and_missing_staged_payloads_conflict(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_shard(root, content.sha256)
        nonce = "9a" * 16
        good = dict(
            publication_id=_publication_id(completion, 1),
            source_payload_sha256=_source_sha256(completion),
            unit_ordinal=1,
            child_input_sha256=content.sha256,
            payload_size=len(content.payload),
            nonce=nonce,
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
            blob = _canonical_bytes(_intent_payload(**{**good, **drift}))
            _plant_file(_intent_path(root, content.sha256), blob)
            before = _tree_snapshot(root)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            _intent_path(root, content.sha256).unlink()
        # A valid intent whose staged payload is absent conflicts.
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
        _plant_file(_intent_path(root, content.sha256), blob)
        staged.unlink()
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        # A foreign extra hard link on the intent conflicts.
        staged = _plant_file(
            _payload_temp(root, content.sha256, nonce), content.payload
        )
        os.link(
            _intent_path(root, content.sha256),
            staged.with_name(f".{content.sha256}.{'33' * 16}.record.tmp"),
        )
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )


@posix_only
def test_foreign_nonce_temporaries_are_ignored_and_preserved(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign-nonce.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        # Orphan temporaries of foreign nonces alongside the valid
        # matching intent never establish ownership or block it.
        orphans = (
            _plant_file(
                _payload_temp(root, content.sha256, "ee" * 16), content.payload
            ),
            _plant_file(_record_temp(root, content.sha256, "ff" * 16), b"foreign"),
        )
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        for orphan in orphans:
            assert orphan.exists()
        assert orphans[0].read_bytes() == content.payload
        assert orphans[1].read_bytes() == b"foreign"
        # Replay keeps ignoring and preserving them.
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert orphans[0].exists() and orphans[1].exists()


@posix_only
def test_staged_temporary_next_to_a_commit_conflicts(tmp_path):
    with c4b1._attempt_scene(tmp_path, "temp-commit.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content, nonce = _plant_published_target(root, completion, 1)
        blob = _expected_commit_blob(root, completion, 1, content.sha256, nonce)
        _plant_commit_record(root, completion, 1, content.sha256, blob, nonce)
        # The staged payload temporary surviving beside a commit leaf
        # is a foreign fact the protocol never produces.
        staged = _plant_file(
            _payload_temp(root, content.sha256, nonce), content.payload
        )
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        staged.unlink()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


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
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _UNOWNED_TEMP_TEXT,
            )
            assert _tree_snapshot(root) == before
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _UNOWNED_TEMP_TEXT,
            )
            path.unlink()


@posix_only
def test_unknown_leaves_and_symlinks_conflict(tmp_path):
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
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            planted.unlink()
        for symlink_target in (
            _target(root, content.sha256),
            _commit_path(root, content.sha256),
            _intent_path(root, content.sha256),
        ):
            try:
                symlink_target.symlink_to(_shard(root, content.sha256))
            except (OSError, NotImplementedError):
                pytest.skip("symlinks unavailable")
            before = _tree_snapshot(root)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            symlink_target.unlink()


@posix_only
def test_extra_hard_link_on_target_or_commit_conflicts(tmp_path):
    with c4b1._attempt_scene(tmp_path, "extra-link.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        content, nonce = _plant_published_target(root, completion, 1)
        shard = _shard(root, content.sha256)
        sibling = content.sha256[:2] + "d" * 62
        assert sibling != content.sha256
        # A grammar-valid sibling content name hard-linked to the
        # single-link target: no protocol partner of this digest
        # accounts for the second link, so the target is never
        # claimed and the co-tenant link is left untouched.
        extra = shard / f"{sibling}.json"
        os.link(_target(root, content.sha256), extra)
        try:
            before = _tree_snapshot(root)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
        finally:
            extra.unlink()
        blob = _expected_commit_blob(root, completion, 1, content.sha256, nonce)
        _plant_commit_record(root, completion, 1, content.sha256, blob, nonce)
        os.link(_commit_path(root, content.sha256), extra)
        try:
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
        finally:
            extra.unlink()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_sibling_publications_in_a_shared_shard_are_never_inspected(tmp_path):
    with c4b1._attempt_scene(tmp_path, "sibling.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        sibling = content.sha256[:2] + "0" * 62
        assert sibling != content.sha256
        planted = (
            _plant_file(shard / f"{sibling}.json", b"sibling-content"),
            _plant_file(shard / f".{sibling}.publication-intent.v1.json", b"{}"),
            _plant_file(shard / f".{sibling}.{'aa' * 16}.payload.tmp", b"partial"),
            _plant_file(shard / f".{sibling}.publication-commit.v1.json", b"{}"),
        )
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        for leaf, blob in zip(planted, (b"sibling-content", b"{}", b"partial", b"{}")):
            assert leaf.read_bytes() == blob


@posix_only
def test_entry_rejects_roots_outside_the_private_protocol(tmp_path):
    with c4b1._attempt_scene(tmp_path, "roots.db") as scene:
        completion = _committed(scene)
        absent = tmp_path / "absent-root"
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
            _publish(absent, completion, 1)
        assert str(error.value) == _ROOT_NOT_INITIALIZED_TEXT
        assert error.value.__cause__ is None
        assert not absent.exists()
        unmarked = tmp_path / "unmarked"
        unmarked.mkdir(0o700)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
            _publish(unmarked, completion, 1)
        assert str(error.value) == _ROOT_INITIALIZATION_INCOMPLETE_TEXT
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
                _publish(hostile, completion, 1)
            assert str(error.value) == _ROOT_REFUSED_TEXT
            assert error.value.__cause__ is None
        assert not (tmp_path / "data").exists()


@posix_only
def test_widened_shard_conflicts_before_publication(tmp_path):
    with c4b1._attempt_scene(tmp_path, "modes.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        os.chmod(root, 0o755)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
            _publish(root, completion, 1)
        assert str(error.value) == _ROOT_CONFLICT_TEXT
        os.chmod(root, 0o700)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        content = _derived(completion, 1)
        shard = _shard(root, content.sha256)
        os.chmod(shard, 0o755)
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        os.chmod(shard, 0o700)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


# --  6. cap admission and headroom ---------------------------------------


@posix_only
def test_fresh_publication_admits_at_the_peak_boundary_and_recovers(tmp_path):
    """Exactly the admissible boundary: the observed names leave the
    frozen four-name publication peak free, so publication proceeds
    and the next bounded observation still sees every entry."""

    with c4b1._attempt_scene(tmp_path, "cap-admit.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 4, content.sha256
        )
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        # The committed tree sits one slot under the cap and the
        # next bounded observation still sees every entry.
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 1
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_fresh_publication_without_peak_headroom_refuses_before_mutation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "cap-headroom.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 3, content.sha256
        )
        # One slot short of the frozen publication peak: the single
        # bounded observation succeeds, but the fresh publication is
        # refused before any mutation — the tree is byte-identical
        # and this digest owns nothing.
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        assert not _intent_path(root, content.sha256).exists()
        assert not any(shard.glob(f".{content.sha256}.*"))


@posix_only
def test_staged_state_without_publication_headroom_is_preserved(tmp_path):
    """A staging admitted at the d4b2b2a three-slot boundary leaves
    no room for the publication peak: publication refuses before any
    mutation and the owned staging state survives intact."""

    with c4b1._attempt_scene(tmp_path, "cap-staged.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 3, content.sha256
        )
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 1
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        # The owned staging state is still exactly what the staging
        # API proves and replays.
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )


@posix_only
def test_staged_continuation_admits_at_its_exact_boundary(tmp_path):
    """The two-governing-name continuation adds two names at its peak:
    a staged state observed at cap-minus-two publishes to the exact
    cap and the next invocation replays it."""

    with c4b1._attempt_scene(tmp_path, "cap-staged-admit.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 4, content.sha256
        )
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 2
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 1
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_continuation_headroom_counts_preserved_foreign_nonce_temps(tmp_path):
    """Preserved same-digest foreign-nonce temporaries are never
    discounted from the continuation admission.

    A staged state at cap-minus-two plus two preserved foreign-nonce
    temporaries sits at the cap: the continuation that would add two
    names must refuse before any mutation — the tree stays
    byte-identical with every preserved temporary intact — and the
    same continuation publishes once the test alone removes them.
    """

    with c4b1._attempt_scene(tmp_path, "cap-foreign.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 4, content.sha256
        )
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 2
        orphans = [
            _plant_file(_payload_temp(root, content.sha256, nonce), content.payload)
            for nonce in ("e1" * 16, "e2" * 16)
        ]
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        for orphan in orphans:
            assert orphan.exists()
        # The owned staging state survives the refusal untouched and
        # the staging API still replays it.
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )
        for orphan in orphans:
            orphan.unlink()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 1


@posix_only
def test_linked_continuation_headroom_counts_preserved_foreign_temps(tmp_path):
    """The one-additional-name linked continuation admits the same way.

    The three-name linked staging row at cap-minus-one plus one
    preserved foreign-nonce record temporary sits at the cap: the
    continuation that would add the commit-record temporary and leaf
    must refuse before any mutation, and completes once the test
    alone removes the preserved temporary.
    """

    with c4b1._attempt_scene(tmp_path, "cap-foreign-linked.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 4, content.sha256
        )
        nonce = "7b" * 16
        staged = _plant_file(
            _payload_temp(root, content.sha256, nonce), content.payload
        )
        info = os.stat(staged)
        _plant_file(
            _intent_path(root, content.sha256),
            _intent_for(
                root,
                completion,
                1,
                content.sha256,
                nonce,
                format(info.st_dev, "x"),
                format(info.st_ino, "x"),
            ),
        )
        os.link(staged, _target(root, content.sha256))
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 1
        orphan = _plant_file(_record_temp(root, content.sha256, "e3" * 16), b"foreign")
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        assert orphan.read_bytes() == b"foreign"
        assert os.stat(_target(root, content.sha256)).st_nlink == 2
        orphan.unlink()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 1


@posix_only
def test_committed_state_at_the_cap_still_replays(tmp_path):
    """A committed tree at exactly the observation cap replays: pure
    verification adds no name and needs no headroom."""

    with c4b1._attempt_scene(tmp_path, "cap-committed.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        shard = _plant_shard(root, content.sha256)
        _plant_co_tenants(
            shard, content.sha256[:2], _SHARD_NAME_CAP - 4, content.sha256
        )
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP - 1
        # The test — never the code — fills the last slot with one
        # grammar-valid co-tenant; replay still observes every entry.
        sibling = content.sha256[:2] + "e" * 62
        assert sibling != content.sha256
        (shard / f"{sibling}.json").write_bytes(b"co-tenant")
        assert len(os.listdir(shard)) == _SHARD_NAME_CAP
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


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
        before = _tree_snapshot(root)
        _assert_publication_rejects(
            lambda: _publish(root, completion, 1),
            _STAGING_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == before
        assert not _intent_path(root, content.sha256).exists()


# --  7. the pinned namespace lock ----------------------------------------


@posix_only
def test_namespace_lock_contention_refuses_before_mutation(tmp_path):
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
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
            assert not _shard(root, content.sha256).exists()
        finally:
            os.close(holder)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_failed_lock_primitive_rejects_durably_before_mutation(tmp_path, monkeypatch):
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
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        assert _tree_snapshot(root) == before
        assert not _shard(root, content.sha256).exists()


# --  8. injected failures at every durability boundary -------------------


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
            assert _publish(root, completion, 1) is (
                SidecarChildInputPublicationDisposition.COMMITTED
            )
        assert _target(root, content.sha256).read_bytes() == content.payload
        nonce = _owned_nonce(root, content.sha256)
        assert _commit_path(root, content.sha256).read_bytes() == (
            _expected_commit_blob(root, completion, 1, content.sha256, nonce)
        )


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
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        shard = _shard(root, content.sha256)
        names = sorted(entry.name for entry in shard.iterdir())
        assert len(names) == 1 and names[0].endswith(".payload.tmp")
        assert not _intent_path(root, content.sha256).exists()


@posix_only
def test_commit_temp_file_fsync_failure_recovers_through_adoption(
    tmp_path, monkeypatch
):
    with c4b1._attempt_scene(tmp_path, "fsync-commit.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        real_fsync = os.fsync
        file_fsyncs = [0]

        def _failing_file_fsync(fd):
            if not stat.S_ISDIR(os.fstat(fd).st_mode):
                file_fsyncs[0] += 1
                if file_fsyncs[0] == 3:
                    raise OSError("disk-full")
            return real_fsync(fd)

        with monkeypatch.context() as patched:
            patched.setattr(os, "fsync", _failing_file_fsync)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        # The crash row: durable intent and target with a complete
        # unflushed commit temporary — the next invocation proves the
        # exact bytes, flushes the file, and completes.
        shard = _shard(root, content.sha256)
        names = sorted(os.listdir(shard))
        assert f"{content.sha256}.json" in names
        assert not _commit_path(root, content.sha256).exists()
        assert any(name.endswith(".record.tmp") for name in names)
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_directory_fsync_failure_after_commit_recovers_by_replay(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "fsync-dir.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        real_fsync = os.fsync
        shard_ino = None
        dir_fsyncs = [0]

        def _failing_dir_fsync(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                if shard_ino is not None and info.st_ino == shard_ino:
                    dir_fsyncs[0] += 1
                    if dir_fsyncs[0] == 3:
                        raise OSError("no-flush")
            return real_fsync(fd)

        _plant_shard(root, content.sha256)
        shard_ino = os.stat(_shard(root, content.sha256)).st_ino
        with monkeypatch.context() as patched:
            patched.setattr(os, "fsync", _failing_dir_fsync)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        # The on-disk tree is already the complete committed state;
        # one later invocation replays the full proof and the fresh
        # directory fsync.
        nonce = _owned_nonce(root, content.sha256)
        assert _commit_path(root, content.sha256).read_bytes() == (
            _expected_commit_blob(root, completion, 1, content.sha256, nonce)
        )
        assert not any(_shard(root, content.sha256).glob("*.tmp"))
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_directory_fsync_failure_after_staging_unlink_recovers(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "fsync-unlink.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        real_fsync = os.fsync
        shard_ino = [None]
        dir_fsyncs = [0]

        def _failing_dir_fsync(fd):
            info = os.fstat(fd)
            if stat.S_ISDIR(info.st_mode):
                if shard_ino[0] is not None and info.st_ino == shard_ino[0]:
                    dir_fsyncs[0] += 1
                    if dir_fsyncs[0] == 2:
                        raise OSError("no-flush")
            return real_fsync(fd)

        _plant_shard(root, content.sha256)
        shard_ino[0] = os.stat(_shard(root, content.sha256)).st_ino
        with monkeypatch.context() as patched:
            patched.setattr(os, "fsync", _failing_dir_fsync)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        # The intent and single-link target survived; the staging
        # uncertainty resolves on the next invocation.
        assert _intent_path(root, content.sha256).is_file()
        assert _target(root, content.sha256).read_bytes() == content.payload
        assert os.stat(_target(root, content.sha256)).st_nlink == 1
        assert not _commit_path(root, content.sha256).exists()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_link_collision_conflicts_and_preserves_the_owned_state(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "collision.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        assert (
            stage_sidecar_child_input_content(root, completion, 1)
            is SidecarChildInputStagingDisposition.OWNED_NOT_PUBLISHED
        )

        def _colliding_link(*args, **kwargs):
            raise FileExistsError()

        with monkeypatch.context() as patched:
            patched.setattr(os, "link", _colliding_link)
            before = _tree_snapshot(root)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
            assert _tree_snapshot(root) == before
        # The owned state is intact and the same publication
        # completes once the collision injection is gone.
        assert not _target(root, content.sha256).exists()
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )


@posix_only
def test_commit_link_failure_preserves_the_exact_temporary(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "link-fail.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)
        _plant_published_target(root, completion, 1)

        def _failing_link(*args, **kwargs):
            raise OSError("cross-device")

        with monkeypatch.context() as patched:
            patched.setattr(os, "link", _failing_link)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        # The complete commit temporary is preserved and the next
        # invocation adopts exactly it.
        nonce = _owned_nonce(root, content.sha256)
        temp = _record_temp(root, content.sha256, nonce)
        assert temp.is_file()
        assert temp.read_bytes() == _expected_commit_blob(
            root, completion, 1, content.sha256, nonce
        )
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert not temp.exists()


@posix_only
def test_record_unlink_failure_recovers_the_intent_crash_row(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "unlink-fail.db") as scene:
        completion = _committed(scene)
        content = _derived(completion, 1)
        root = _init_root(tmp_path)

        def _failing_unlink(*args, **kwargs):
            raise OSError("busy")

        with monkeypatch.context() as patched:
            patched.setattr(os, "unlink", _failing_unlink)
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        # The first protocol unlink — the intent's own record
        # temporary — failed: the intent leaf keeps two links and the
        # crash row is exactly the preserved on-disk state.
        nonce = _owned_nonce(root, content.sha256)
        assert os.stat(_intent_path(root, content.sha256)).st_nlink == 2
        assert _record_temp(root, content.sha256, nonce).is_file()
        assert _payload_temp(root, content.sha256, nonce).is_file()
        assert not _target(root, content.sha256).exists()
        assert not _commit_path(root, content.sha256).exists()
        # One later invocation completes the intent phase and drives
        # the same publication to its committed proof.
        assert _publish(root, completion, 1) is (
            SidecarChildInputPublicationDisposition.COMMITTED
        )
        assert not _payload_temp(root, content.sha256, nonce).exists()
        assert os.stat(_target(root, content.sha256)).st_nlink == 1


@posix_only
def test_tampered_staging_bytes_conflict_before_publication(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "tamper-staging.db") as scene:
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
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _STAGING_CONFLICT_TEXT,
            )
        assert not _intent_path(root, content.sha256).exists()
        assert not _target(root, content.sha256).exists()


@posix_only
def test_hostile_exception_text_never_escapes(tmp_path, monkeypatch):
    with c4b1._attempt_scene(tmp_path, "hostile.db") as scene:
        completion = _committed(scene)
        root = _init_root(tmp_path)
        sentinel = "codex-sentinel-publication-leak-d4b2b2b"
        real_open = os.open

        def _hostile_open(path, flags, mode=0o777, **kwargs):
            if flags & os.O_CREAT and flags & os.O_EXCL:
                raise OSError(2, f"leak {sentinel} /secret/path")
            return real_open(path, flags, mode, **kwargs)

        with monkeypatch.context() as patched:
            patched.setattr(os, "open", _hostile_open)
            with pytest.raises(SidecarChildInputStagingStoreRejection) as excinfo:
                _publish(root, completion, 1)
        error = excinfo.value
        _assert_value_free(error, _PUBLICATION_TEXTS)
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
            _assert_publication_rejects(
                lambda: _publish(root, completion, 1),
                _DURABILITY_UNSUPPORTED_TEXT,
            )
        assert _tree_snapshot(root) == before


# --  9. the Windows durability refusal ----------------------------------


@windows_only
def test_windows_refuses_before_the_first_mutation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "windows.db") as scene:
        completion = _committed(scene)
    root = tmp_path / "fresh-root"
    with pytest.raises(SidecarChildInputStagingStoreRejection) as excinfo:
        _publish(root, completion, 1)
    error = excinfo.value
    _assert_value_free(error, _PUBLICATION_TEXTS)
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
            _publish(hostile, completion, 1)
        assert str(excinfo.value) == _DURABILITY_UNSUPPORTED_TEXT
        assert excinfo.value.__cause__ is None
    assert _tree_snapshot(planted) == before
