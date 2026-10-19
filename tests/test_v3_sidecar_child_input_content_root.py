"""Hermetic V3-04V3d4b2b1 private child-input root foundation tests.

Every test runs against explicit isolated temporary roots under
``tmp_path`` (never the live DB or the live ``data/`` tree) and proves
the frozen d4b2b1 root-only contract: the narrow public pair
``initialize_sidecar_child_input_content_root`` /
``verify_sidecar_child_input_content_root`` creates only a fresh
private POSIX root — one exclusive ``0700`` directory owned by the
current effective uid — its exact canonical versioned root record
bound to the root's device/inode identity, and the two fixed private
``0700`` namespace directories ``child-inputs/sha256``, and nothing
else. This slice writes no child-input payload, publication intent,
or commit record; it can never return a publication ``COMMITTED``
disposition, recover a content publication, or claim a content leaf.

Fresh exclusive initialization, exact replay of an already valid
private root, and the source-independent fixed record schema are
proven byte-for-byte: the marker is exactly the strict canonical
sorted-key compact UTF-8 JSON of the frozen key set, its ``store_id``
is fresh 128-bit lowercase hex, and its ``owner_uid`` and
``root_identity`` are re-derived from the live filesystem facts on
every call. The strict record codec is proven directly over
malformed vectors — BOM, duplicate keys, unsorted keys, whitespace,
trailing bytes, wrong shapes and schema, uppercase or wrong-length
hex, oversized records — and again through planted on-disk markers.

The crash matrix is exercised through test-planted partial states
(the test, never the code, builds every crashed tree): an empty
private root, a partial marker, a fully valid marker without the
root-directory fsync, and valid markers with absent fixed subtrees
all classify exactly — the incomplete root is refused permanently
with no repair, removal, or adoption, and only the exact missing
subtrees are ever created. Existing unmarked roots, foreign entries
at every checked directory level, wrong directory or file modes,
hard-linked markers, replaced root or marker identities, wrong
owner-uid records, non-directory roots, symlinked roots and
ancestors, group/other-writable ancestors, and every production
``data`` spelling fail closed with one fixed value-free typed
rejection with suppressed cause and context, and every failing path
leaves the tree byte-identical to the instant before it. On POSIX
the root and fixed directory modes, file mode, owner, and the fsync
order — payload file fsync before the first root-directory fsync,
each subtree creation followed by its parent-directory fsync — are
verified directly. On Windows both operations fail with the one
fixed durability rejection before the first filesystem mutation.
"""

import dataclasses
import inspect
import json
import os
import signal
import stat
import traceback
from pathlib import Path

import pytest

from trader.application import (
    SIDECAR_CHILD_INPUT_STORE_ROOT_IDENTITY_KIND,
    SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME,
    SIDECAR_CHILD_INPUT_STORE_ROOT_SCHEMA,
    SidecarChildInputContentRootIdentity,
    initialize_sidecar_child_input_content_root,
    verify_sidecar_child_input_content_root,
)
from trader.persistence.sidecar_child_input_content_root_store import (
    _DURABILITY_UNSUPPORTED_TEXT,
    _MAX_ROOT_RECORD_BYTES,
    _ROOT_CONFLICT_TEXT,
    _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    _ROOT_NAMESPACE_PENDING_TEXT,
    _ROOT_NOT_INITIALIZED_TEXT,
    _ROOT_REFUSED_TEXT,
    SidecarChildInputContentRootStoreRejection,
    _decode_root_record,
    _encode_root_record,
)

_POSIX = os.name == "posix"

#: POSIX-only private-root protocol proof; the Windows contract has
#: its own fixed durability proof below.
posix_only = pytest.mark.skipif(not _POSIX, reason="posix-only root protocol")

#: The complementary Windows proof of the fixed pre-mutation refusal.
windows_only = pytest.mark.skipif(_POSIX, reason="windows durability refusal")

#: The fixed seam texts every filesystem failure may take — asserting
#: membership in this closed set is the value-free proof.
_REJECTION_TEXTS = frozenset(
    {
        _ROOT_REFUSED_TEXT,
        _DURABILITY_UNSUPPORTED_TEXT,
        _ROOT_NOT_INITIALIZED_TEXT,
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
        _ROOT_NAMESPACE_PENDING_TEXT,
        _ROOT_CONFLICT_TEXT,
    }
)

#: The exact data surface of one verified root identity — nothing else.
_IDENTITY_FIELDS = {"store_id", "owner_uid", "device", "file"}

#: Attribute spellings no verified root identity may ever answer to; a
#: frozen slotted dataclass raises AttributeError (or TypeError on
#: local Python 3.14) for each of them.
_ABSENT_ATTRIBUTES = (
    "state",
    "published",
    "committed",
    "recovered",
    "disposition",
    "owner",
)

#: Later-gate publication dispositions and record kinds that must not
#: exist as any attribute of either frozen d4b2b1 module: this slice
#: has no content publication surface at all.
_ABSENT_MODULE_ATTRIBUTES = (
    "COMMITTED",
    "FOREIGN_CONTENT_CONFLICT",
    "FOREIGN_INTENT_CONFLICT",
    "FOREIGN_TARGET_CONFLICT",
    "INCOMPLETE_OWNED_PUBLICATION",
    "COMMIT_RECORD_CONFLICT",
)


# -- fixture plumbing ----------------------------------------------------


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


def _assert_value_free(error: BaseException) -> None:
    """Assert one typed failure is exactly a fixed value-free text.

    The chain must be genuinely empty — ``__cause__`` and
    ``__context__`` both ``None`` — because ``from None`` alone only
    suppresses the display of a still-populated context.
    """

    assert str(error) in _REJECTION_TEXTS, str(error)
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True


def _assert_rejects(operation, root, text: str) -> None:
    """One operation must fail with the one fixed text and no values."""

    with pytest.raises(SidecarChildInputContentRootStoreRejection) as error:
        operation(root)
    _assert_value_free(error.value)
    assert str(error.value) == text


def _hex_owner() -> str:
    """The current effective uid in the record's lowercase-hex form."""

    return format(os.geteuid(), "x")


def _hex_identity(path: Path) -> tuple[str, str]:
    """The current device/inode identity of one path, lowercase hex."""

    info = os.stat(path)
    return format(info.st_dev, "x"), format(info.st_ino, "x")


def _canonical_record_bytes(
    store_id: str, owner_uid: str, device: str, file: str
) -> bytes:
    """The independently computed canonical record bytes."""

    payload = {
        "$schema": "v3.sidecar-child-input-store-root.v1",
        "owner_uid": owner_uid,
        "root_identity": {
            "device": device,
            "file": file,
            "kind": "posix-dev-ino-v1",
        },
        "store_id": store_id,
    }
    text = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return text.encode("utf-8")


def _plant_record(
    root: Path,
    *,
    store_id: str | None = None,
    owner_uid: str | None = None,
    device: str | None = None,
    file: str | None = None,
) -> bytes:
    """Plant one exact root record as the test, never the code, would.

    The planted marker is written at mode ``0600`` owned by the test
    process with canonical bytes derived from the root's live
    identity, unless a field is explicitly overridden to model a
    foreign or replaced record.
    """

    actual_device, actual_file = _hex_identity(root)
    blob = _canonical_record_bytes(
        store_id if store_id is not None else "ab" * 16,
        owner_uid if owner_uid is not None else _hex_owner(),
        device if device is not None else actual_device,
        file if file is not None else actual_file,
    )
    marker = root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    marker.write_bytes(blob)
    os.chmod(marker, 0o600)
    return blob


# --  1. the frozen public surface ---------------------------------------


def test_the_public_surface_is_exactly_two_one_argument_operations():
    for operation in (
        initialize_sidecar_child_input_content_root,
        verify_sidecar_child_input_content_root,
    ):
        signature = inspect.signature(operation)
        assert list(signature.parameters) == ["root"]
        for parameter in signature.parameters.values():
            assert parameter.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
            )
            assert parameter.default is inspect.Parameter.empty
        assert signature.return_annotation is not inspect.Signature.empty
    assert SIDECAR_CHILD_INPUT_STORE_ROOT_SCHEMA == (
        "v3.sidecar-child-input-store-root.v1"
    )
    assert SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME == (
        ".child-input-store-root.v1.json"
    )
    assert SIDECAR_CHILD_INPUT_STORE_ROOT_IDENTITY_KIND == "posix-dev-ino-v1"
    assert _MAX_ROOT_RECORD_BYTES == 1024


def test_identity_value_is_frozen_value_only_data():
    identity = SidecarChildInputContentRootIdentity(
        store_id="0" * 32, owner_uid="3e8", device="801", file="2a"
    )
    assert repr(identity) == "<sidecar child input content root identity>"
    assert {field.name for field in dataclasses.fields(identity)} == (_IDENTITY_FIELDS)
    for absent in _ABSENT_ATTRIBUTES:
        with pytest.raises((AttributeError, TypeError)):
            getattr(identity, absent)
    with pytest.raises((TypeError, dataclasses.FrozenInstanceError)):
        identity.store_id = "1" * 32
    for drift in (
        {"store_id": "0" * 31},
        {"store_id": "0" * 33},
        {"store_id": "A" * 32},
        {"store_id": "z" * 32},
        {"store_id": ""},
        {"owner_uid": ""},
        {"owner_uid": "0" * 17},
        {"owner_uid": "AB"},
        {"device": ""},
        {"device": "0" * 17},
        {"file": ""},
        {"file": "0" * 17},
        {"store_id": 0},
        {"owner_uid": None},
    ):
        with pytest.raises(ValueError):
            SidecarChildInputContentRootIdentity(
                **{**dataclasses.asdict(identity), **drift}
            )


def test_no_publication_disposition_exists_on_either_module():
    import trader.application.sidecar_child_input_content_root as app_module
    import trader.persistence.sidecar_child_input_content_root_store as seam

    for module in (app_module, seam):
        for absent in _ABSENT_MODULE_ATTRIBUTES:
            assert not hasattr(module, absent), absent
        assert not hasattr(module, "DURABILITY_UNSUPPORTED")


# --  2. the strict record codec ------------------------------------------


def test_record_codec_encodes_the_exact_fixed_schema_bytes():
    blob = _encode_root_record("ab" * 16, "3e8", "801", "2a")
    assert blob == _canonical_record_bytes("ab" * 16, "3e8", "801", "2a")
    assert b"\n" not in blob and b" " not in blob and b"\r" not in blob
    assert len(blob) <= _MAX_ROOT_RECORD_BYTES
    decoded = json.loads(blob.decode("utf-8"))
    assert set(decoded) == {"$schema", "store_id", "owner_uid", "root_identity"}
    assert set(decoded["root_identity"]) == {"kind", "device", "file"}
    assert _decode_root_record(blob) == ("ab" * 16, "3e8", "801", "2a")


def test_record_codec_rejects_every_malformed_vector():
    canonical = _canonical_record_bytes("ab" * 16, "3e8", "801", "2a")
    text = canonical.decode("utf-8")
    unsorted_text = (
        '{"$schema":"v3.sidecar-child-input-store-root.v1",'
        '"store_id":"' + "ab" * 16 + '","owner_uid":"3e8",'
        '"root_identity":{"kind":"posix-dev-ino-v1","device":"801","file":"2a"}}'
    )
    drifted = (
        b"",
        b"\xef\xbb\xbf" + canonical,
        canonical + b"\n",
        canonical + b" ",
        b" " + canonical,
        b"{}",
        b"[]",
        b"null",
        text.replace("3e8", "3E8").encode("utf-8"),
        text.replace('"3e8"', '"3e8","owner_uid":"3e8"').encode("utf-8"),
        text.replace("posix-dev-ino-v1", "posix-dev-ino-v2").encode("utf-8"),
        text.replace("v3.sidecar-child-input-store-root.v1", "other").encode("utf-8"),
        text.replace('"owner_uid":"3e8"', '"owner_uid":"3e8","owner_uid":"3e9"').encode(
            "utf-8"
        ),
        unsorted_text.encode("utf-8"),
        text.replace('"store_id"', '"store"').encode("utf-8"),
        (text[:-1] + ',"extra":"x"}').encode("utf-8"),
        text.replace('"801"', '"801","extra":"y"').encode("utf-8"),
        text.replace('"801"', "801").encode("utf-8"),
        text.replace('"3e8"', "3.5").encode("utf-8"),
        text.replace("3e8", "3e8 ").encode("utf-8"),
        text.replace('"2a"', '"\\ud800"').encode("utf-8"),
        ("0" * 64).join([text[:10], text[-10:]]).encode("utf-8"),
        canonical + b"\x00",
    )
    for vector in drifted:
        assert _decode_root_record(vector) is None, vector
    # A store_id one nibble short or long, and wrong-length identities,
    # are equally malformed.
    short = text.replace("ab" * 16, "ab" * 15).encode("utf-8")
    long_id = text.replace("ab" * 16, "ab" * 16 + "c").encode("utf-8")
    over_device = text.replace('"801"', '"' + "8" * 17 + '"').encode("utf-8")
    for vector in (short, long_id, over_device):
        assert _decode_root_record(vector) is None, vector
    assert _decode_root_record(canonical) == ("ab" * 16, "3e8", "801", "2a")
    assert _decode_root_record(b"x" * 1025) is None
    assert _decode_root_record(canonical + b"x" * 1000) is None


# --  3. fresh exclusive initialization on POSIX --------------------------


@posix_only
def test_fresh_initialization_creates_exactly_the_private_root(tmp_path):
    root = tmp_path / "child-input-root"
    identity = initialize_sidecar_child_input_content_root(str(root))
    # The exact fixed tree: one marker file and the two fixed private
    # namespace directories, and nothing else anywhere.
    assert _tree_snapshot(root).keys() == {
        SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME,
        "child-inputs",
        "child-inputs/sha256",
    }
    root_info = os.stat(root)
    assert stat.S_IMODE(root_info.st_mode) == 0o700
    assert root_info.st_uid == os.geteuid()
    child = root / "child-inputs"
    shard_root = child / "sha256"
    for directory in (child, shard_root):
        info = os.stat(directory)
        assert stat.S_IMODE(info.st_mode) == 0o700
        assert info.st_uid == os.geteuid()
        assert stat.S_ISDIR(info.st_mode)
    marker = root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    marker_info = os.stat(marker)
    assert stat.S_ISREG(marker_info.st_mode)
    assert stat.S_IMODE(marker_info.st_mode) == 0o600
    assert marker_info.st_uid == os.geteuid()
    assert marker_info.st_nlink == 1
    assert not marker.is_symlink()
    # The marker is exactly the strict canonical record bound to the
    # live root identity, owner, and a fresh 128-bit store id.
    device, file = _hex_identity(root)
    blob = marker.read_bytes()
    assert blob == _canonical_record_bytes(
        identity.store_id, _hex_owner(), device, file
    )
    assert len(blob) <= _MAX_ROOT_RECORD_BYTES
    assert _decode_root_record(blob) == (
        identity.store_id,
        _hex_owner(),
        device,
        file,
    )
    assert identity.store_id != "ab" * 16
    assert identity.owner_uid == _hex_owner()
    assert identity.device == device
    assert identity.file == file
    assert repr(identity) == "<sidecar child input content root identity>"


@posix_only
def test_replay_and_verify_return_one_stable_identity(tmp_path):
    root = tmp_path / "root"
    first = initialize_sidecar_child_input_content_root(root)
    planted = _tree_snapshot(root)
    second = initialize_sidecar_child_input_content_root(str(root) + "/")
    verified = verify_sidecar_child_input_content_root(root)
    assert first == second == verified
    assert (first.store_id, first.owner_uid) == (
        second.store_id,
        second.owner_uid,
    )
    # Replay proves the tree byte-identical: no rewrite, no repair, no
    # new entry anywhere.
    assert _tree_snapshot(root) == planted
    marker = root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    assert marker.read_bytes() == planted[SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME][1]


@posix_only
def test_two_roots_share_the_fixed_schema_with_fresh_store_ids(tmp_path):
    root_a = tmp_path / "root-a"
    root_b = tmp_path / "root-b"
    identity_a = initialize_sidecar_child_input_content_root(root_a)
    identity_b = initialize_sidecar_child_input_content_root(root_b)
    assert identity_a != identity_b
    assert identity_a.store_id != identity_b.store_id
    assert identity_a.owner_uid == identity_b.owner_uid
    record_a = json.loads(
        (root_a / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME)
        .read_bytes()
        .decode("utf-8")
    )
    record_b = json.loads(
        (root_b / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME)
        .read_bytes()
        .decode("utf-8")
    )
    # The record schema and key set are source-independent and fixed;
    # only the identity values differ.
    assert set(record_a) == set(record_b)
    assert record_a["$schema"] == record_b["$schema"]
    assert set(record_a["root_identity"]) == set(record_b["root_identity"])
    assert (
        record_a["root_identity"]["kind"]
        == record_b["root_identity"]["kind"]
        == "posix-dev-ino-v1"
    )


# --  4. the crash matrix over test-planted partial states ----------------


@posix_only
def test_empty_private_root_is_refused_permanently_without_repair(tmp_path):
    root = tmp_path / "crashed"
    root.mkdir(0o700)
    planted = _tree_snapshot(root)
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        root,
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        root,
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    )
    # Refused permanently: nothing was repaired, removed, or added.
    assert _tree_snapshot(root) == planted
    assert list(root.iterdir()) == []


@posix_only
def test_partial_and_malformed_markers_are_incomplete_without_repair(tmp_path):
    for name, blob in (
        ("torn", b'{"$schema":"v3.sidecar'),
        ("empty", b""),
        ("blank", b"   "),
        ("oversize", b"x" * 1025),
    ):
        root = tmp_path / name
        root.mkdir(0o700)
        marker = root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
        marker.write_bytes(blob)
        os.chmod(marker, 0o600)
        planted = _tree_snapshot(root)
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            root,
            _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
        )
        _assert_rejects(
            verify_sidecar_child_input_content_root,
            root,
            _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
        )
        assert _tree_snapshot(root) == planted


@posix_only
def test_valid_marker_without_subtrees_continues_initialization(tmp_path):
    root = tmp_path / "pending"
    root.mkdir(0o700)
    blob = _plant_record(root)
    planted = _tree_snapshot(root)
    # Verify is read-only: the fixed namespace is absent, so the root
    # is classified as pending and nothing is created.
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        root,
        _ROOT_NAMESPACE_PENDING_TEXT,
    )
    assert _tree_snapshot(root) == planted
    # Initialization continues by creating only the two fixed missing
    # subtrees; the marker bytes are untouched.
    identity = initialize_sidecar_child_input_content_root(root)
    after = _tree_snapshot(root)
    assert set(after) == {
        SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME,
        "child-inputs",
        "child-inputs/sha256",
    }
    assert after[SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME] == ("file", blob)
    assert identity.store_id == "ab" * 16
    assert verify_sidecar_child_input_content_root(root) == identity


@posix_only
def test_partial_subtree_state_creates_only_the_missing_subtree(tmp_path):
    root = tmp_path / "half"
    root.mkdir(0o700)
    blob = _plant_record(root)
    (root / "child-inputs").mkdir(0o700)
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        root,
        _ROOT_NAMESPACE_PENDING_TEXT,
    )
    identity = initialize_sidecar_child_input_content_root(root)
    after = _tree_snapshot(root)
    assert set(after) == {
        SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME,
        "child-inputs",
        "child-inputs/sha256",
    }
    assert after[SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME] == ("file", blob)
    assert stat.S_IMODE(os.stat(root / "child-inputs").st_mode) == 0o700
    assert stat.S_IMODE(os.stat(root / "child-inputs" / "sha256").st_mode) == (0o700)
    assert verify_sidecar_child_input_content_root(root) == identity


@posix_only
def test_absent_root_initializes_once_and_verifies_only_after(tmp_path):
    root = tmp_path / "absent"
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        root,
        _ROOT_NOT_INITIALIZED_TEXT,
    )
    assert not root.exists()
    identity = initialize_sidecar_child_input_content_root(root)
    assert verify_sidecar_child_input_content_root(root) == identity


# --  5. conflicts, replacement, and no adoption --------------------------


@posix_only
def test_unmarked_and_foreign_roots_are_conflicts_without_adoption(tmp_path):
    # A non-empty root without the marker never existed in any crash
    # state of this protocol: it is a fixed conflict.
    foreign = tmp_path / "unmarked"
    foreign.mkdir(0o700)
    (foreign / "unrelated.txt").write_bytes(b"foreign bytes")
    planted = _tree_snapshot(foreign)
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        foreign,
        _ROOT_CONFLICT_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        foreign,
        _ROOT_CONFLICT_TEXT,
    )
    assert _tree_snapshot(foreign) == planted
    # Foreign entries at every checked directory level conflict; the
    # shard level beneath sha256 is the later content-writer gate's
    # domain and is deliberately not a checked level of this slice.
    for name, plant in (
        ("root-level", lambda r: (r / "foreign").write_bytes(b"x")),
        (
            "child-level",
            lambda r: (r / "child-inputs" / "foreign").write_bytes(b"x"),
        ),
    ):
        root = tmp_path / name
        root.mkdir(0o700)
        _plant_record(root)
        (root / "child-inputs").mkdir(0o700)
        (root / "child-inputs" / "sha256").mkdir(0o700)
        plant(root)
        planted = _tree_snapshot(root)
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
        _assert_rejects(
            verify_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
        assert _tree_snapshot(root) == planted


@posix_only
def test_wrong_modes_owner_records_and_identities_conflict(tmp_path):
    # Wrong root directory mode.
    root = tmp_path / "mode-root"
    root.mkdir(0o700)
    _plant_record(root)
    os.chmod(root, 0o755)
    try:
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
        _assert_rejects(
            verify_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
    finally:
        os.chmod(root, 0o700)
    # Wrong namespace directory mode.
    root = tmp_path / "mode-child"
    root.mkdir(0o700)
    _plant_record(root)
    child = root / "child-inputs"
    child.mkdir(0o700)
    (child / "sha256").mkdir(0o700)
    os.chmod(child, 0o750)
    try:
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
    finally:
        os.chmod(child, 0o700)
    # Wrong marker file mode.
    root = tmp_path / "mode-marker"
    root.mkdir(0o700)
    _plant_record(root)
    marker = root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    os.chmod(marker, 0o644)
    try:
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
        _assert_rejects(
            verify_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
    finally:
        os.chmod(marker, 0o600)
    # A record naming a different owner uid is a foreign record.
    root = tmp_path / "foreign-owner"
    root.mkdir(0o700)
    wrong_owner = format((os.geteuid() + 1) % 256, "x")
    if wrong_owner == _hex_owner():
        wrong_owner = format((os.geteuid() + 2) % 256, "x")
    _plant_record(root, owner_uid=wrong_owner)
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        root,
        _ROOT_CONFLICT_TEXT,
    )
    # A marker bound to another root's device/inode identity models a
    # replaced root: the record never adopts the new directory.
    replaced = tmp_path / "replaced"
    replaced.mkdir(0o700)
    _plant_record(replaced, device="1", file="2")
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        replaced,
        _ROOT_CONFLICT_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        replaced,
        _ROOT_CONFLICT_TEXT,
    )


@posix_only
def test_hard_linked_marker_is_a_conflict(tmp_path):
    root = tmp_path / "hardlinked"
    root.mkdir(0o700)
    blob = _plant_record(root)
    alias = root / "alias"
    os.link(str(root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME), str(alias))
    planted = _tree_snapshot(root)
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        root,
        _ROOT_CONFLICT_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        root,
        _ROOT_CONFLICT_TEXT,
    )
    assert _tree_snapshot(root) == planted
    assert alias.read_bytes() == blob


@posix_only
def test_fifo_marker_entry_rejects_promptly_without_hanging(tmp_path):
    root = tmp_path / "fifo-marker"
    root.mkdir(0o700)
    marker = root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    os.mkfifo(str(marker))
    planted = _tree_snapshot(root)
    # A blocking marker open would hang this test forever; the alarm
    # converts any hang into a prompt failure, so the two rejections
    # below are proven bounded — not merely correct when they return.

    def _blocked(signum, frame):
        raise AssertionError("marker verification blocked on a non-regular entry")

    previous = signal.signal(signal.SIGALRM, _blocked)
    signal.setitimer(signal.ITIMER_REAL, 10.0)
    try:
        _assert_rejects(
            verify_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            root,
            _ROOT_CONFLICT_TEXT,
        )
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
    # The planted FIFO is left exactly as planted — never read,
    # unlinked, or repaired — and stays a non-regular entry.
    assert _tree_snapshot(root) == planted
    assert stat.S_ISFIFO(os.stat(marker).st_mode)


@posix_only
def test_a_marker_from_another_root_is_never_adopted(tmp_path):
    source = tmp_path / "source"
    initialize_sidecar_child_input_content_root(source)
    marker_path = source / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    old_marker = marker_path.read_bytes()
    # A different directory carrying the exact valid record of the
    # first root: its device/inode binding does not match this root,
    # so the foreign marker is a conflict and is never adopted,
    # repaired, or overwritten. (Deleting and recreating the original
    # root is deliberately not asserted here: a same-uid recycler is
    # inside the trust model and the filesystem may legitimately
    # hand the freed inode back.)
    other = tmp_path / "other"
    other.mkdir(0o700)
    marker = other / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    marker.write_bytes(old_marker)
    os.chmod(marker, 0o600)
    planted = _tree_snapshot(other)
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        other,
        _ROOT_CONFLICT_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        other,
        _ROOT_CONFLICT_TEXT,
    )
    assert _tree_snapshot(other) == planted
    assert verify_sidecar_child_input_content_root(source).store_id != ""


@posix_only
def test_non_directory_root_is_refused_closed(tmp_path):
    planted_file = tmp_path / "planted-file"
    planted_file.write_bytes(b"not a directory")
    snapshot = _tree_snapshot(planted_file)
    # A file at the root spelling is a refused root, exactly like the
    # d4b1 ordinary-chain rule: it is never opened, classified, or
    # mutated.
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        planted_file,
        _ROOT_REFUSED_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        planted_file,
        _ROOT_REFUSED_TEXT,
    )
    assert _tree_snapshot(planted_file) == snapshot
    assert planted_file.read_bytes() == b"not a directory"


# --  6. root selection fences -------------------------------------------


@posix_only
def test_bad_root_arguments_and_spellings_refuse_closed(tmp_path):
    good = tmp_path / "good"
    good.mkdir(0o700)

    class _HostileStr(str):
        pass

    class _HostilePath(type(tmp_path)):
        pass

    for hostile in (
        None,
        42,
        b"/tmp/bytes",
        "",
        "   ",
        "relative/root",
        _HostileStr(str(good)),
        _HostilePath(good),
        str(good) + "\x00",
        "/",
    ):
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            hostile,
            _ROOT_REFUSED_TEXT,
        )
        _assert_rejects(
            verify_sidecar_child_input_content_root,
            hostile,
            _ROOT_REFUSED_TEXT,
        )
    # A dot-dot tail is refused lexically before any resolution; a
    # dot tail is normalized by the path grammar onto the empty
    # private-shaped directory, which classifies as the crashed empty
    # root. Nothing is adopted or created for either spelling.
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        str(tmp_path) + "/..",
        _ROOT_REFUSED_TEXT,
    )
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        str(good) + "/.",
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    )
    # Every production data spelling is refused purely lexically,
    # whether or not the tree exists.
    for spelling in (
        tmp_path / "data" / "root",
        tmp_path / "DATA" / "root",
        tmp_path / "DaTa" / "root",
        Path(str(tmp_path) + os.sep + "data"),
    ):
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            spelling,
            _ROOT_REFUSED_TEXT,
        )
        assert not (tmp_path / "data").exists()


@posix_only
def test_symlinked_roots_and_ancestors_refuse_closed(tmp_path):
    real = tmp_path / "real"
    real.mkdir(0o700)
    try:
        os.symlink(str(real), str(tmp_path / "alias"))
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")
    assert (tmp_path / "alias").is_symlink()
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        tmp_path / "alias" / "root",
        _ROOT_REFUSED_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        tmp_path / "alias" / "root",
        _ROOT_REFUSED_TEXT,
    )
    # A symlink at the root spelling itself is equally refused.
    try:
        os.symlink(str(real), str(tmp_path / "root-link"))
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable on this platform")
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        tmp_path / "root-link",
        _ROOT_REFUSED_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        tmp_path / "root-link",
        _ROOT_REFUSED_TEXT,
    )
    assert not (real / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME).exists()


@posix_only
def test_writable_ancestors_refuse_and_sticky_shared_directories_allow(
    tmp_path,
):
    root = tmp_path / "under-writable"
    os.chmod(tmp_path, 0o777)
    try:
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            root,
            _ROOT_REFUSED_TEXT,
        )
        assert not root.exists()
    finally:
        os.chmod(tmp_path, 0o700)
    os.chmod(tmp_path, 0o1777)
    try:
        # A sticky shared directory is the one allowed writable
        # ancestor, matching the /tmp trust model.
        identity = initialize_sidecar_child_input_content_root(root)
        assert stat.S_IMODE(os.stat(root).st_mode) == 0o700
        assert verify_sidecar_child_input_content_root(root) == identity
    finally:
        os.chmod(tmp_path, 0o700)
    os.chmod(tmp_path, 0o770)
    other = tmp_path / "under-group-writable"
    try:
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            other,
            _ROOT_REFUSED_TEXT,
        )
        assert not other.exists()
    finally:
        os.chmod(tmp_path, 0o700)


@posix_only
def test_nothing_is_written_outside_the_selected_root(tmp_path):
    before = {
        str(path): (path.is_dir(), path.read_bytes() if path.is_file() else b"")
        for path in sorted(tmp_path.rglob("*"))
    }
    root = tmp_path / "contained"
    initialize_sidecar_child_input_content_root(root)
    after = {
        str(path): (path.is_dir(), path.read_bytes() if path.is_file() else b"")
        for path in sorted(tmp_path.rglob("*"))
    }
    added = set(after) - set(before)
    assert added == {
        str(root),
        str(root / "child-inputs"),
        str(root / "child-inputs" / "sha256"),
        str(root / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME),
    }
    for key in set(before) & set(after):
        assert before[key] == after[key], key
    # No content, intent, or commit leaf grammar exists anywhere.
    for path in tmp_path.rglob("*"):
        if path.is_file():
            name = path.name
            assert not name.endswith(".json") or (
                name == SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
            )
            assert ".publication-intent." not in name
            assert ".publication-commit." not in name
            assert ".payload.tmp" not in name
            assert ".record.tmp" not in name


# --  7. the fsync order on POSIX ----------------------------------------


@posix_only
def test_initialization_flushes_files_and_parents_in_the_frozen_order(
    tmp_path, monkeypatch
):
    events: list[tuple[str, str]] = []
    fd_labels: dict[int, str] = {}
    real_open = os.open
    real_mkdir = os.mkdir
    real_fsync = os.fsync
    real_close = os.close

    def _label(path, dir_fd):
        if dir_fd is None:
            return str(path)
        parent = fd_labels.get(dir_fd, "?")
        return parent.rstrip("/") + "/" + str(path)

    def _open(path, flags, mode=0o777, *, dir_fd=None):
        fd = real_open(path, flags, mode, dir_fd=dir_fd)
        fd_labels[fd] = _label(path, dir_fd)
        kind = "open-dir" if flags & getattr(os, "O_DIRECTORY", 0) else "open"
        events.append((kind, fd_labels[fd]))
        return fd

    def _mkdir(path, mode=0o777, *, dir_fd=None):
        real_mkdir(path, mode, dir_fd=dir_fd)
        events.append(("mkdir", _label(path, dir_fd)))

    def _fsync(fd):
        real_fsync(fd)
        events.append(("fsync", fd_labels.get(fd, "?")))

    def _close(fd):
        fd_labels.pop(fd, None)
        real_close(fd)

    monkeypatch.setattr(os, "open", _open)
    monkeypatch.setattr(os, "mkdir", _mkdir)
    monkeypatch.setattr(os, "fsync", _fsync)
    monkeypatch.setattr(os, "close", _close)

    root = tmp_path / "ordered"
    marker = str(root) + "/" + SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME
    initialize_sidecar_child_input_content_root(root)

    def _index(event: tuple[str, str]) -> int:
        assert event in events, (event, events)
        return events.index(event)

    # The payload file is flushed before the first root-directory
    # flush, and every subtree creation is followed by its parent
    # directory flush before the next creation.
    root_flushes = [
        index for index, event in enumerate(events) if event == ("fsync", str(root))
    ]
    assert len(root_flushes) >= 2
    child = str(root) + "/child-inputs"
    shard = child + "/sha256"
    assert _index(("mkdir", str(root))) < _index(("fsync", marker))
    assert _index(("fsync", marker)) < root_flushes[0]
    assert root_flushes[0] < _index(("mkdir", child))
    assert _index(("mkdir", child)) < root_flushes[1]
    assert root_flushes[1] < _index(("mkdir", shard))
    assert _index(("mkdir", shard)) < _index(("fsync", child))
    # Verify performs no flush of anything.
    events.clear()
    verify_sidecar_child_input_content_root(root)
    assert [event for event in events if event[0] == "fsync"] == []


# --  8. the fail-closed error hygiene -----------------------------------


@posix_only
def test_flush_failure_rejects_with_no_chained_context_and_crash_state(
    tmp_path, monkeypatch
):
    sentinel = "codex-sentinel-fsync-failure-9027a16"

    def _failing_fsync(fd):
        raise OSError(sentinel)

    # The first flush of the fresh path — the parent flush right
    # after the exclusive root mkdir — fails with a value-bearing
    # OSError: the typed rejection must carry neither cause nor
    # context, and no rendering may expose the sentinel.
    root = tmp_path / "flush-fail"
    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", _failing_fsync)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            initialize_sidecar_child_input_content_root(root)
    error = excinfo.value
    assert str(error) == _DURABILITY_UNSUPPORTED_TEXT
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True
    formatted = "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    )
    assert sentinel not in formatted
    assert sentinel not in str(error)
    assert sentinel not in repr(error)
    # The frozen crash row for a failure after the root mkdir: the
    # empty private root stays exactly as the filesystem left it —
    # permanently incomplete, never repaired, removed, or adopted.
    assert root.is_dir()
    assert list(root.iterdir()) == []
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        root,
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    )
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        root,
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    )
    assert list(root.iterdir()) == []
    # The same proof at the post-marker root-directory flush of a
    # valid pending root: nothing is created or rewritten, the exact
    # marker remains, and the root stays completable by a later real
    # initialization.
    pending = tmp_path / "flush-fail-pending"
    pending.mkdir(0o700)
    blob = _plant_record(pending)
    planted = _tree_snapshot(pending)
    with monkeypatch.context() as patched:
        patched.setattr(os, "fsync", _failing_fsync)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            initialize_sidecar_child_input_content_root(pending)
    error = excinfo.value
    assert str(error) == _DURABILITY_UNSUPPORTED_TEXT
    assert error.__cause__ is None
    assert error.__context__ is None
    assert sentinel not in "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    )
    assert _tree_snapshot(pending) == planted
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        pending,
        _ROOT_NAMESPACE_PENDING_TEXT,
    )
    identity = initialize_sidecar_child_input_content_root(pending)
    assert identity.store_id == "ab" * 16
    assert blob == (pending / SIDECAR_CHILD_INPUT_STORE_ROOT_RECORD_NAME).read_bytes()


@posix_only
def test_encode_failure_rejects_with_no_chained_context(tmp_path, monkeypatch):
    sentinel = "codex-sentinel-encode-failure-9027a16"

    def _failing_dumps(*args, **kwargs):
        raise Exception(sentinel)

    import trader.persistence.sidecar_child_input_content_root_store as seam

    # A failing canonical encoder inside the boundary must surface as
    # the fixed durability rejection with a fully empty exception
    # chain — never the raw encoder error or its text.
    root = tmp_path / "encode-fail"
    with monkeypatch.context() as patched:
        patched.setattr(seam.json, "dumps", _failing_dumps)
        with pytest.raises(SidecarChildInputContentRootStoreRejection) as excinfo:
            initialize_sidecar_child_input_content_root(root)
    error = excinfo.value
    assert str(error) == _DURABILITY_UNSUPPORTED_TEXT
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True
    formatted = "".join(
        traceback.format_exception(type(error), error, error.__traceback__)
    )
    assert sentinel not in formatted
    assert sentinel not in str(error)
    assert sentinel not in repr(error)
    # The root mkdir and its parent flush already happened before the
    # encoder ran: the durable state is the permanent empty root.
    assert root.is_dir()
    assert list(root.iterdir()) == []
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        root,
        _ROOT_INITIALIZATION_INCOMPLETE_TEXT,
    )


@posix_only
def test_flagless_platform_fails_closed_before_any_filesystem_access(
    tmp_path, monkeypatch
):
    import trader.persistence.sidecar_child_input_content_root_store as seam

    # The platform contract is explicit: POSIX alone is not enough —
    # the descriptor operations AND the O_NOFOLLOW/O_DIRECTORY/
    # O_NONBLOCK flags must exist, because POSIX itself does not
    # standardize the two no-follow flags. A platform without them
    # fails closed with the fixed durability rejection before any
    # filesystem access.
    assert seam._ROOT_STORE_OPERATIONS
    existing = tmp_path / "existing"
    existing.mkdir(0o700)
    before = _tree_snapshot(existing)
    with monkeypatch.context() as patched:
        patched.setattr(seam, "_ROOT_STORE_OPERATIONS", False)
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            tmp_path / "fresh",
            _DURABILITY_UNSUPPORTED_TEXT,
        )
        assert not (tmp_path / "fresh").exists()
        _assert_rejects(
            verify_sidecar_child_input_content_root,
            existing,
            _DURABILITY_UNSUPPORTED_TEXT,
        )
    assert _tree_snapshot(existing) == before


# --  9. the Windows durability refusal ----------------------------------


@windows_only
def test_windows_refuses_both_operations_before_the_first_mutation(tmp_path):
    root = tmp_path / "fresh-root"
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        root,
        _DURABILITY_UNSUPPORTED_TEXT,
    )
    assert not root.exists()
    assert list(tmp_path.iterdir()) == []
    # Even over an existing planted directory the refusal precedes
    # every filesystem fact and mutation.
    planted = tmp_path / "planted"
    planted.mkdir()
    before = _tree_snapshot(planted)
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        planted,
        _DURABILITY_UNSUPPORTED_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        planted,
        _DURABILITY_UNSUPPORTED_TEXT,
    )
    assert _tree_snapshot(planted) == before
    # The lexical production-data refusal still fires first, before
    # the platform gate, with no filesystem access.
    _assert_rejects(
        initialize_sidecar_child_input_content_root,
        tmp_path / "data" / "root",
        _ROOT_REFUSED_TEXT,
    )
    _assert_rejects(
        verify_sidecar_child_input_content_root,
        tmp_path / "data" / "root",
        _ROOT_REFUSED_TEXT,
    )
    assert not (tmp_path / "data").exists()


@windows_only
def test_windows_still_refuses_bad_root_arguments_lexically(tmp_path):
    for hostile in (None, 42, "", "relative/root", b"/tmp", "/"):
        _assert_rejects(
            initialize_sidecar_child_input_content_root,
            hostile,
            _ROOT_REFUSED_TEXT,
        )
