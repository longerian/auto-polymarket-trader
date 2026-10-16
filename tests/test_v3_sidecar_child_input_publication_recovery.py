"""Hermetic V3-04V3d4b2a child-input publication recovery characterization.

Every test runs against explicit isolated temporary content roots under
``tmp_path`` (never the live DB or the live ``data/`` tree) and proves,
over genuine original and reconciled V3-04V3c4c2 completions minted by
the unchanged predecessor chain and loaded file-direct from the focused
c4c2 suite, exactly the frozen d4b2a finding: the public d4b1 resolver
returns one and the same value — the exact derived d3b bytes, digest,
canonical reference, and store path — for byte-identical files that
reached the canonical path through distinct fixture histories: direct
pre-seeding, an atomic temporary-file rename (over an absent or a stale
hostile target), and a modeled crash boundary where the content file is
present while this modeled fixture holds no separate publication record
in its selected content root at the observed crash point. Because the
observation is identical across those histories and stays invariant to
an unrelated file beside the store within the same root, none of these
successes can be named ``published``, ``owned``, ``committed``, or
``recovered`` on d4b1 evidence alone: a successful read proves only the
instantaneous presence of the exact canonical bytes, fixture
construction proves only test setup, and a modeled crash position
proves no historical commit fact — d4b1 evidence cannot classify a
record held outside the selected root or in any unspecified location,
nor any historical ownership. A crash before the rename — staged
exact bytes beside an absent canonical path — rejects exactly like any
missing file, and that rejection equally proves no publication fact.

Byte identity is preserved everywhere: the returned payload is the
exact on-disk bytes, compared directly and never decoded, re-encoded,
or normalized. The canonical d3b profile is compact newline-free JSON,
so the controlled test-local CRLF/LF vectors — trailing and injected
LF, trailing and injected CRLF, and an injected space — are genuine
byte drift and fail closed alongside missing, empty, truncated, and
single-byte-flipped content, with the drifted bytes left exactly as
planted: the resolver creates, repairs, and rewrites nothing, and every
resolver call leaves the fixture tree byte-identical to the instant
before it. The frozen modules expose no marker grammar, publication
state enum, ownership token, or recovery routine, and the returned
value carries exactly its four data fields — there is no surface on
which any read could record a publication state.
"""

import dataclasses
import importlib.util
import os
from pathlib import Path

import pytest

from trader.application import (
    SidecarChildInputContent,
    encode_sidecar_child_input_payload,
    project_sidecar_child_job_specs,
    resolve_sidecar_child_input_content,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.persistence.sidecar_child_input_content_read import (
    _CONTENT_MISMATCH_TEXT,
    _CONTENT_UNREADABLE_TEXT,
    SidecarChildInputContentReadRejection,
)

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_input_publication_recovery_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4c1.c4b1

#: The fixed read-module texts every filesystem failure may take here —
#: asserting membership in this closed set is the value-free proof.
_READ_TEXTS = frozenset({_CONTENT_UNREADABLE_TEXT, _CONTENT_MISMATCH_TEXT})

#: The symbol vocabulary this slice must never grow: no marker grammar,
#: publication state enum, ownership token, or recovery routine exists
#: on the frozen d4b1 modules, and none may appear.
_PUBLICATION_VOCABULARY = ("publish", "commit", "owner", "marker", "recover")

#: The one fixed data surface of a resolved value — nothing else.
_CONTENT_FIELDS = {"ref", "sha256", "store_path", "payload"}

#: Attribute spellings no resolved value may ever answer to; a frozen
#: slotted dataclass raises AttributeError (or TypeError on local
#: Python 3.14) for each of them.
_ABSENT_ATTRIBUTES = ("state", "published", "committed", "recovered", "owner")


# -- scene and fixture-history plumbing ------------------------------------------------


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


def _content_root(tmp_path, name: str = "content-root") -> Path:
    """One explicit isolated empty ordinary content root."""

    root = tmp_path / name
    root.mkdir()
    return root


def _canonical_target(root: Path, content: SidecarChildInputContent) -> Path:
    """The one fixed derived store path of one canonical digest."""

    shard = root / "child-inputs" / "sha256" / content.sha256[:2]
    return shard / f"{content.sha256}.json"


def _leaf_entry(content: SidecarChildInputContent) -> tuple[str, tuple]:
    """The one expected snapshot entry of one canonical content file."""

    return (
        f"child-inputs/sha256/{content.sha256[:2]}/{content.sha256}.json",
        ("file", content.payload),
    )


def _direct_pre_seed_history(root: Path, content: SidecarChildInputContent) -> Path:
    """Fixture history 1: exact bytes written straight to the path.

    Construction proves only test setup: placing the exact canonical
    bytes at the derived path claims no publication and commits
    nothing.
    """

    target = _canonical_target(root, content)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content.payload)
    return target


def _atomic_temp_rename_history(
    tmp_path,
    root: Path,
    content: SidecarChildInputContent,
    *,
    stale: bytes | None = None,
) -> Path:
    """Fixture history 2: exact bytes staged, then renamed atomically.

    The exact bytes are written to one temporary file in a staging area
    beside the store and moved onto the canonical path with one
    ``os.replace`` — over an absent target, or over freshly planted
    stale hostile bytes when ``stale`` is given. This models the
    classic atomic-write protocol shape as fixture construction only;
    nothing here is a durable publication protocol, and the rename
    writes no record of any kind.
    """

    target = _canonical_target(root, content)
    target.parent.mkdir(parents=True, exist_ok=True)
    if stale is not None:
        target.write_bytes(stale)
    staging = tmp_path / "staging"
    staging.mkdir(exist_ok=True)
    temp = staging / f"{content.sha256}.tmp"
    temp.write_bytes(content.payload)
    os.replace(temp, target)
    return target


def _tree_snapshot(root: Path) -> dict:
    """The complete recursive state of one content root."""

    entries: dict = {}
    for path in sorted(root.rglob("*")):
        relative = str(path.relative_to(root)).replace(os.sep, "/")
        if path.is_symlink() or not path.is_file():
            entries[relative] = ("other", b"")
        else:
            entries[relative] = ("file", path.read_bytes())
    return entries


def _assert_value_free(error: BaseException) -> None:
    """Assert one typed read failure is exactly a fixed value-free text."""

    assert str(error) in _READ_TEXTS, str(error)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


def _observed_read(
    root: Path, completion, ordinal: int, content: SidecarChildInputContent
) -> SidecarChildInputContent:
    """One resolver call proven to observe exactly and to change nothing.

    The complete tree state is captured immediately before the call and
    proven byte-identical immediately after it, so every success is
    established as one instantaneous observation that leaves no marker,
    record, or mutation anywhere under the root. The byte comparison is
    direct equality — never a decode, re-encode, or normalization.
    """

    before = _tree_snapshot(root)
    resolved = resolve_sidecar_child_input_content(
        root, completion, ordinal, content.ref
    )
    assert resolved == content
    assert type(resolved.payload) is bytes
    assert resolved.payload == content.payload
    assert resolved.ref == content.ref
    assert resolved.sha256 == content.sha256
    assert resolved.store_path == content.store_path
    assert _canonical_target(root, content).read_bytes() == content.payload
    assert _tree_snapshot(root) == before
    return resolved


# --  1. the distinct fixture histories ------------------------------------------------


def test_direct_pre_seeded_bytes_read_exactly_for_every_unit(tmp_path):
    with c4b1._attempt_scene(tmp_path, "original.db") as scene:
        completion = _committed(scene)
        root = _content_root(tmp_path)
        specs = project_sidecar_child_job_specs(completion)
        assert len(specs) == 4
        contents = []
        for spec in specs:
            content = derive_sidecar_child_input_content(completion, spec.unit.ordinal)
            encoded = encode_sidecar_child_input_payload(spec)
            # The derived expectation is exactly the d3b canonical
            # encoding of the one projected unit.
            assert content.payload == encoded.payload
            assert content.sha256 == encoded.sha256
            _direct_pre_seed_history(root, content)
            contents.append(content)
        for spec, content in zip(specs, contents):
            # The success is one instantaneous exact-byte read of the
            # fixture — it is not a publication, ownership, commit, or
            # recovery fact, and it changes no byte in the fixture tree.
            _observed_read(root, completion, spec.unit.ordinal, content)
        # The whole store holds exactly the four canonical files —
        # nothing else was created beside them.
        snapshot = _tree_snapshot(root)
        files = {key: value for key, value in snapshot.items() if value[0] == "file"}
        assert files == dict(_leaf_entry(content) for content in contents)


def test_atomic_temp_rename_history_reads_the_identical_value(tmp_path):
    with c4b1._attempt_scene(tmp_path, "rename.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 2)
        root = _content_root(tmp_path)
        # Pre-existing stale hostile bytes at the canonical path fail
        # the read first, and the failed read repairs nothing.
        target = _canonical_target(root, content)
        target.parent.mkdir(parents=True)
        target.write_bytes(b"stale hostile bytes planted before the rename")
        stale_state = _tree_snapshot(root)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 2, content.ref)
        _assert_value_free(error.value)
        assert str(error.value) == _CONTENT_MISMATCH_TEXT
        assert _tree_snapshot(root) == stale_state
        assert target.read_bytes() != content.payload
        # The test — never the resolver — stages the exact bytes and
        # atomically replaces the stale file with them.
        _atomic_temp_rename_history(tmp_path, root, content)
        resolved_stale = _observed_read(root, completion, 2, content)
        # Over an absent target the same atomic history yields the same
        # observation, byte for byte.
        absent_root = _content_root(tmp_path, "absent-root")
        _atomic_temp_rename_history(tmp_path, absent_root, content)
        resolved_absent = _observed_read(absent_root, completion, 2, content)
        # No staging leftover survives, and the two observations are
        # one and the same value over byte-identical files.
        assert not (tmp_path / "staging" / f"{content.sha256}.tmp").exists()
        assert resolved_stale == resolved_absent
        assert resolved_absent.payload == content.payload


@pytest.mark.v3_characterization
def test_modeled_crash_boundary_reads_the_identical_value(tmp_path):
    """A crash between the content rename and any commit-record step.

    The staged exact bytes beside an absent canonical path model the
    instant before the rename; the exact bytes at the canonical path
    model the instant after it, with this modeled fixture holding no
    separate publication record in its selected content root at the
    observed crash point (the record's format and location are
    deliberately unspecified — none is invented here). The two reads
    differ only as absence and presence of the same bytes: neither
    observation carries a historical commit fact, and the success
    cannot be named ``recovered`` any more than ``committed``.
    """

    with c4b1._attempt_scene(tmp_path, "crash.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        target = _canonical_target(root, content)
        target.parent.mkdir(parents=True)
        # Crash position 1: before the rename — exact bytes staged in
        # the staging area, canonical path absent. The read fails
        # closed exactly like any missing file, creates nothing, and
        # proves only this instant's absence.
        staging = tmp_path / "staging"
        staging.mkdir()
        temp = staging / f"{content.sha256}.tmp"
        temp.write_bytes(content.payload)
        before = _tree_snapshot(root)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value)
        assert str(error.value) == _CONTENT_UNREADABLE_TEXT
        assert _tree_snapshot(root) == before
        assert not target.exists()
        # The test — never the resolver — completes the interrupted
        # rename; this is fixture construction, not recovery.
        os.replace(temp, target)
        # Crash position 2: after the rename, before any commit-record
        # write. This fixture's selected content root holds exactly the
        # subtree directories and the one content file — no separate
        # publication record exists in it — and the read succeeds with
        # the identical expected bytes.
        after_rename = _tree_snapshot(root)
        assert after_rename == {
            "child-inputs": ("other", b""),
            "child-inputs/sha256": ("other", b""),
            f"child-inputs/sha256/{content.sha256[:2]}": ("other", b""),
            _leaf_entry(content)[0]: _leaf_entry(content)[1],
        }
        resolved = _observed_read(root, completion, 1, content)
        # The observation is equally invariant to an unrelated file
        # beside the store within this same root: the crash leftover
        # changes nothing about the read, so a file outside the fixed
        # leaf is not an input to the observation. d4b1 evidence cannot
        # classify a record held outside the selected root or in any
        # unspecified location, nor any historical ownership.
        leftover = root / "crash-leftover.tmp"
        leftover.write_bytes(b"unrelated crash leftover bytes")
        with_leftover = _tree_snapshot(root)
        resolved_again = resolve_sidecar_child_input_content(
            root, completion, 1, content.ref
        )
        assert resolved_again == resolved
        assert _tree_snapshot(root) == with_leftover


def test_reconciled_source_reads_identically_across_all_three_histories(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion = _committed_reconciled(scene)
        content = derive_sidecar_child_input_content(completion, 3)
        resolved_values = []
        for name in ("pre-seeded", "renamed", "crash-boundary"):
            root = _content_root(tmp_path, f"root-{name}")
            if name == "pre-seeded":
                _direct_pre_seed_history(root, content)
            else:
                _atomic_temp_rename_history(tmp_path, root, content)
            resolved_values.append(_observed_read(root, completion, 3, content))
        # One and the same observation for every distinct history over
        # the reconciled genuine source.
        assert resolved_values[0] == resolved_values[1] == resolved_values[2]
        assert {value.payload for value in resolved_values} == {content.payload}


# --  2. no surface distinguishes a history or records a state -------------------------


@pytest.mark.v3_characterization
def test_no_history_or_publication_fact_distinguishes_the_observations(tmp_path):
    with c4b1._attempt_scene(tmp_path, "indistinguishable.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 4)
        roots = {
            "direct": _content_root(tmp_path, "direct-root"),
            "rename": _content_root(tmp_path, "rename-root"),
            "crash": _content_root(tmp_path, "crash-root"),
        }
        _direct_pre_seed_history(roots["direct"], content)
        _atomic_temp_rename_history(
            tmp_path, roots["rename"], content, stale=b"stale hostile bytes"
        )
        _atomic_temp_rename_history(tmp_path, roots["crash"], content)
        resolved = {
            name: _observed_read(root, completion, 4, content)
            for name, root in roots.items()
        }
        # The three histories produce byte-identical files and one and
        # the same returned value: no history is encoded anywhere in
        # the observation.
        assert resolved["direct"] == resolved["rename"] == resolved["crash"]
        for value in resolved.values():
            assert value == content
            assert value.payload == content.payload
        # The value carries exactly its four data fields — there is no
        # state, publication, ownership, commit, or recovery attribute
        # any read could record or any caller could read.
        assert {
            field.name for field in dataclasses.fields(resolved["direct"])
        } == _CONTENT_FIELDS
        for absent in _ABSENT_ATTRIBUTES:
            with pytest.raises((AttributeError, TypeError)):
                getattr(resolved["direct"], absent)
        # The frozen d4b1 modules expose no marker grammar, publication
        # state enum, ownership token, or recovery routine, and this
        # slice adds none: no symbol of either module names one.
        import trader.application.sidecar_child_input_content as app_module
        import trader.persistence.sidecar_child_input_content_read as read_module

        for module in (app_module, read_module):
            for name in dir(module):
                folded = name.lower()
                assert not any(word in folded for word in _PUBLICATION_VOCABULARY), name


# --  3. the fail-closed negative controls ---------------------------------------------


@pytest.mark.v3_characterization
def test_missing_partial_drifted_and_newline_drifted_reject_without_repair(
    tmp_path,
):
    with c4b1._attempt_scene(tmp_path, "negative-controls.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 2)
        payload = content.payload
        # The canonical d3b profile is compact newline-free JSON: every
        # newline or whitespace byte anywhere in these vectors is
        # genuine drift, so the CRLF/LF spellings below are controlled
        # test-local byte vectors, not source encodings.
        assert b"\n" not in payload
        assert b"\r" not in payload
        assert b" " not in payload
        middle = len(payload) // 2
        flipped = bytearray(payload)
        flipped[middle] ^= 0x01
        lf_injected = payload[:middle] + b"\n" + payload[middle:]
        crlf_injected = payload[:middle] + b"\r\n" + payload[middle:]
        # The two newline spellings stay distinct bytes; neither is a
        # normalization of the other or of the canonical bytes.
        assert lf_injected != crlf_injected
        assert lf_injected != payload and crlf_injected != payload
        drifted = (
            b"",
            payload[:1],
            payload[:-1],
            payload + b"\n",
            payload + b"\r\n",
            lf_injected,
            crlf_injected,
            payload[:middle] + b" " + payload[middle:],
            bytes(flipped),
        )
        root = _content_root(tmp_path)
        target = _direct_pre_seed_history(root, content)
        # Missing: the canonical path is absent, the shard remains, and
        # the failed read creates nothing — not even the leaf.
        target.unlink()
        missing_state = _tree_snapshot(root)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 2, content.ref)
        _assert_value_free(error.value)
        assert str(error.value) == _CONTENT_UNREADABLE_TEXT
        assert _tree_snapshot(root) == missing_state
        assert not target.exists()
        # Present but wrong: every drifted vector fails closed, and the
        # drifted bytes are left exactly as planted — no repair, no
        # rewrite, no quarantine anywhere in the fixture tree.
        for vector in drifted:
            target.write_bytes(vector)
            planted = _tree_snapshot(root)
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(root, completion, 2, content.ref)
            _assert_value_free(error.value)
            assert str(error.value) == _CONTENT_MISMATCH_TEXT
            assert _tree_snapshot(root) == planted
            assert target.read_bytes() == vector
        # Only an explicit fixture write — never the resolver — puts
        # the exact canonical bytes back, and they verify again.
        target.write_bytes(payload)
        restored = _tree_snapshot(root)
        _observed_read(root, completion, 2, content)
        assert _tree_snapshot(root) == restored
        assert target.read_bytes() == payload
