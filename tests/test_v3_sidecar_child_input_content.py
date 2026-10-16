"""Hermetic V3-04V3d4b1 child-input content store foundation tests.

Every test runs against an explicit isolated temporary content root
and V3 store under ``tmp_path`` (never the live DB or the live
``data/`` tree) and proves the frozen d4b1 contract over genuine
multi-unit original and reconciled V3-04V3c4c2 completions minted by
the unchanged predecessor chain and loaded file-direct from the
focused c4c2 suite: the one canonical version-1 reference grammar and
internally derived store path, the pure derivation of the exact d3b
per-unit child input bytes from the genuine source alone, and the
strict read-only filesystem resolver.

The resolver never treats a supplied digest, copied spec, caller
bytes, pathname, or root as source authority: every expected value is
reprojected through c4d1 and encoded through d3b inside the boundary.
A successful read is proven to be only an instant observation — it
creates no marker, no publication, no durable row, and a later
mutation of the same path is caught by the next read, never by the
earlier success. Byte equality is authoritative over the digest, so a
simulated SHA-256 collision over different bytes still rejects.
Missing, empty, truncated, extended, tampered, oversized,
nonregular, symlinked, reparse-aliased, hard-linked, swapped, and
unreadable content, hostile path components, alternate root
spellings, symlink/junction roots, and the conservative lexical
``data``-component refusal (on the caller spelling before any
resolution and again on the resolved spelling) all fail closed with
one fixed value-free typed rejection with suppressed exception
chaining, and no failing path ever creates or repairs one byte. The
store path's embedded digest must agree with the expected payload
digest, the bounded read never consumes more than the ceiling plus
one overflow byte no matter how fast the file grows, and the
low-level seam is not a package export. Files written by this suite
are hermetic test fixtures only — they are not claimed product
publications.
"""

import importlib.util
import os
from pathlib import Path

import pytest

from trader.application import (
    SIDECAR_CHILD_INPUT_CONTENT_NAMESPACE_VERSION,
    SIDECAR_CHILD_INPUT_REF_PREFIX,
    SIDECAR_CHILD_INPUT_REF_SCHEMA,
    SIDECAR_CHILD_INPUT_STORE_SUBTREE,
    SidecarChildInputContent,
    SidecarChildInputContentRejection,
    encode_sidecar_child_input_payload,
    project_sidecar_child_job_specs,
    resolve_sidecar_child_input_content,
)
from trader.application.sidecar_child_input_content import (
    _NOT_GENUINE_COMPLETION_TEXT as _APP_GENUINE_TEXT,
)
from trader.application.sidecar_child_input_content import (
    _ORDINAL_ARGUMENT_TEXT as _APP_ORDINAL_TEXT,
)
from trader.application.sidecar_child_input_content import (
    _REF_ARGUMENT_TEXT as _APP_REF_TEXT,
)
from trader.application.sidecar_child_input_content import (
    _REF_MISMATCH_TEXT as _APP_REF_MISMATCH_TEXT,
)
from trader.application.sidecar_child_input_content import (
    _VALUE_TEXT as _APP_VALUE_TEXT,
)
from trader.application.sidecar_child_input_content import (
    derive_sidecar_child_input_content,
)
from trader.persistence.sidecar_child_input_content_read import (
    _ARGUMENT_TEXT,
    _CONTENT_MISMATCH_TEXT,
    _CONTENT_UNREADABLE_TEXT,
    _READ_CHUNK,
    _READ_LIMIT,
    _ROOT_REFUSED_TEXT,
    _SUBTREE_ABSENT_TEXT,
    SidecarChildInputContentReadRejection,
    _read_verified_sidecar_child_input_content,
)

# The focused c4c2 suite is the single source of the genuine
# completion scene harness (which itself loads the c4c1, c4b3b, c4b2,
# and c4b1 suites); loading it file-direct keeps this suite
# synchronized with the real predecessor chain instead of copying it.
_SPEC = importlib.util.spec_from_file_location(
    "focused_c4c2_child_input_content_scene",
    Path(__file__).resolve().parent / "test_v3_sidecar_spawn_completion.py",
)
c4c2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(c4c2)
c4b1 = c4c2.c4c1.c4b1

#: The fixed read-module texts every filesystem failure may take —
#: asserting membership in this closed set is the value-free proof.
_READ_TEXTS = frozenset(
    {
        _ARGUMENT_TEXT,
        _ROOT_REFUSED_TEXT,
        _SUBTREE_ABSENT_TEXT,
        _CONTENT_UNREADABLE_TEXT,
        _CONTENT_MISMATCH_TEXT,
    }
)

_APP_TEXTS = frozenset(
    {
        _APP_GENUINE_TEXT,
        _APP_ORDINAL_TEXT,
        _APP_REF_TEXT,
        _APP_REF_MISMATCH_TEXT,
    }
)

#: Every durable table the genuine scene can touch; the no-write
#: proofs count them all before and after derivation and resolution.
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


def _content_root(tmp_path, name: str = "content-root") -> Path:
    """One explicit isolated empty ordinary content root."""

    root = tmp_path / name
    root.mkdir()
    return root


def _fixture_file(root: Path, content: SidecarChildInputContent) -> Path:
    """Write one hermetic test fixture at the canonical store path.

    A fixture only: placing the exact canonical bytes at the derived
    path is not a publication, commits nothing, and is claimed by no
    one — the resolver below merely observes it.
    """

    shard = root / "child-inputs" / "sha256" / content.sha256[:2]
    # Two units of one genuine batch can share the two-hex shard
    # prefix, so the fixture shard directory is created idempotently.
    shard.mkdir(parents=True, exist_ok=True)
    target = shard / f"{content.sha256}.json"
    target.write_bytes(content.payload)
    return target


def _derived_units(completion) -> list[SidecarChildInputContent]:
    """The derived content value of every unit of one genuine source."""

    specs = project_sidecar_child_job_specs(completion)
    return [
        derive_sidecar_child_input_content(completion, spec.unit.ordinal)
        for spec in specs
    ]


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


def _assert_value_free(error: BaseException, texts: frozenset) -> None:
    """Assert one typed failure is exactly a fixed value-free text."""

    assert str(error) in texts, str(error)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True


def _symlink_to(source: Path, target: Path, *, directory: bool = False) -> bool:
    """Try to create one symlink; report platform capability."""

    try:
        source.symlink_to(target, target_is_directory=directory)
    except (OSError, NotImplementedError):
        return False
    return source.is_symlink()


def _hard_link(donor: Path, target: Path) -> bool:
    """Try to create one hard link; report platform capability."""

    try:
        os.link(str(donor), str(target))
    except (OSError, NotImplementedError):
        return False
    return target.is_file() and donor.stat().st_nlink >= 2


# --  1. the namespace and the pure derivation ----------------------------------------


def test_derivation_is_the_exact_d3b_bytes_and_fixed_grammar(tmp_path):
    with c4b1._attempt_scene(tmp_path, "original.db") as scene:
        completion = _committed(scene)
        specs = project_sidecar_child_job_specs(completion)
        assert len(specs) == 4
        digests = set()
        for spec in specs:
            content = derive_sidecar_child_input_content(completion, spec.unit.ordinal)
            encoded = encode_sidecar_child_input_payload(spec)
            # The value is exactly the d3b canonical encoding of the
            # one selected projected unit — nothing else.
            assert content.payload == encoded.payload
            assert content.sha256 == encoded.sha256
            assert len(content.sha256) == 64
            # The one fixed version-1 grammar and derived path.
            assert content.ref == (f"v3://child-inputs/sha256:{encoded.sha256}")
            assert content.ref.startswith(SIDECAR_CHILD_INPUT_REF_PREFIX)
            assert SIDECAR_CHILD_INPUT_REF_SCHEMA == (
                "v3://child-inputs/sha256:<64 lowercase ascii hex>"
            )
            assert SIDECAR_CHILD_INPUT_STORE_SUBTREE == "child-inputs/sha256"
            assert content.store_path == (
                f"child-inputs/sha256/{encoded.sha256[:2]}/{encoded.sha256}.json"
            )
            assert SIDECAR_CHILD_INPUT_CONTENT_NAMESPACE_VERSION == 1
            # Value-free repr and bounded canonical bytes.
            assert repr(content) == "<sidecar child input content>"
            assert 0 < len(content.payload) <= 1_048_576
            digests.add(content.sha256)
        # Every genuine unit has its own distinct canonical content.
        assert len(digests) == 4


def test_reconciled_source_derives_byte_identically_on_replay(tmp_path):
    with c4b1._attempt_scene(tmp_path, "reconciled.db") as scene:
        completion = _committed_reconciled(scene)
        first = derive_sidecar_child_input_content(completion, 3)
        second = derive_sidecar_child_input_content(completion, 3)
        assert first == second
        assert first.payload == second.payload
        assert first.ref == second.ref
        assert first.store_path == second.store_path


def test_different_genuine_sources_never_share_digests(tmp_path):
    with c4b1._attempt_scene(tmp_path, "drift-a.db") as scene_a:
        completion_a = _committed(scene_a)
        with c4b1._attempt_scene(tmp_path, "drift-b.db") as scene_b:
            completion_b = _committed_reconciled(scene_b)
            content_a = derive_sidecar_child_input_content(completion_a, 1)
            content_b = derive_sidecar_child_input_content(completion_b, 1)
            # Altering the bound durable source changes the digest —
            # the two genuine scenes never alias one content value.
            assert content_a.sha256 != content_b.sha256
            assert content_a.payload != content_b.payload
            assert content_a.store_path != content_b.store_path


def test_derivation_rejects_non_genuine_completions(tmp_path):
    with c4b1._attempt_scene(tmp_path, "genuine.db") as scene:
        _committed(scene)

        class _Forged(list):
            pass

        for hostile in (
            None,
            42,
            "completion",
            _Forged(),
            SidecarChildInputContent,
        ):
            with pytest.raises(SidecarChildInputContentRejection) as error:
                derive_sidecar_child_input_content(hostile, 1)
            _assert_value_free(error.value, _APP_TEXTS)
            assert str(error.value) == _APP_GENUINE_TEXT


def test_derivation_rejects_bad_ordinals(tmp_path):
    with c4b1._attempt_scene(tmp_path, "ordinals.db") as scene:
        completion = _committed(scene)
        for bad_ordinal in (True, False, 1.0, "1", None, 0, -1, 5, 65, 2**64):
            with pytest.raises(SidecarChildInputContentRejection) as error:
                derive_sidecar_child_input_content(completion, bad_ordinal)
            _assert_value_free(error.value, _APP_TEXTS)
            assert str(error.value) == _APP_ORDINAL_TEXT


def test_value_construction_rejects_drifted_fields(tmp_path):
    with c4b1._attempt_scene(tmp_path, "value.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        drifts = (
            {"ref": content.ref.upper()},
            {"ref": content.ref[:-1]},
            {"ref": content.ref + "0"},
            {"sha256": content.sha256.upper()},
            {"sha256": "0" * 64},
            {"store_path": f"child-inputs/sha256/zz/{content.sha256}.json"},
            {"store_path": f"child-inputs/sha256/{content.sha256}.json"},
            {"store_path": f"other/sha256/{content.sha256[:2]}/{content.sha256}.json"},
            {"payload": b""},
            {"payload": content.payload + b"x"},
            {"payload": content.payload[:-1]},
            {"payload": "not bytes"},
        )
        for drift in drifts:
            with pytest.raises(ValueError, match="canonical"):
                SidecarChildInputContent(**{**dataclass_asdict(content), **drift})


def dataclass_asdict(value: SidecarChildInputContent) -> dict:
    """The plain field mapping of one content value (test helper)."""

    return {
        "ref": value.ref,
        "sha256": value.sha256,
        "store_path": value.store_path,
        "payload": value.payload,
    }


# --  2. the resolver happy paths ------------------------------------------------------


def test_resolver_verifies_every_unit_and_repeats(tmp_path):
    with c4b1._attempt_scene(tmp_path, "resolve-original.db") as scene:
        completion = _committed(scene)
        root = _content_root(tmp_path)
        contents = _derived_units(completion)
        for content in contents:
            target = _fixture_file(root, content)
            assert target.read_bytes() == content.payload
        for content in contents:
            resolved = resolve_sidecar_child_input_content(
                root, completion, _ordinal_of(completion, content), content.ref
            )
            assert resolved == content
            assert resolved.payload == content.payload
            # Same-byte repeat reads keep succeeding byte-identically.
            repeat = resolve_sidecar_child_input_content(
                root, completion, _ordinal_of(completion, content), content.ref
            )
            assert repeat == resolved
        # The read observed the on-disk bytes and changed nothing.
        for content in contents:
            target = (
                root
                / "child-inputs"
                / "sha256"
                / content.sha256[:2]
                / f"{content.sha256}.json"
            )
            assert target.read_bytes() == content.payload


def _ordinal_of(completion, content: SidecarChildInputContent) -> int:
    """The unit ordinal whose derived digest is one content value."""

    for spec in project_sidecar_child_job_specs(completion):
        if encode_sidecar_child_input_payload(spec).sha256 == content.sha256:
            return spec.unit.ordinal
    raise AssertionError("content value does not belong to this completion")


def test_reconciled_source_resolves_the_same_way(tmp_path):
    with c4b1._attempt_scene(tmp_path, "resolve-reconciled.db") as scene:
        completion = _committed_reconciled(scene)
        root = _content_root(tmp_path)
        for content in _derived_units(completion):
            _fixture_file(root, content)
            resolved = resolve_sidecar_child_input_content(
                root, completion, _ordinal_of(completion, content), content.ref
            )
            assert resolved == content


@pytest.mark.v3_characterization
def test_success_is_an_instant_observation_not_a_publication(tmp_path):
    with c4b1._attempt_scene(tmp_path, "observation.db") as scene:
        completion = _committed(scene)
        path = scene.store.path
        before = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        root = _content_root(tmp_path)
        content = derive_sidecar_child_input_content(completion, 2)
        target = _fixture_file(root, content)
        fixture_state = _tree_snapshot(root)
        resolved = resolve_sidecar_child_input_content(root, completion, 2, content.ref)
        assert resolved == content
        # No marker, commit artifact, marker file, or durable row was
        # created anywhere: the tree is byte-identical to the fixture
        # and every durable table count is unchanged.
        assert _tree_snapshot(root) == fixture_state
        after = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        assert after == before
        assert after["daily_review_sidecar_child_job_bindings"] == 0
        # The earlier success claims nothing durable: a hostile
        # mutation of the same path afterwards is caught by the next
        # read, never excused by the previous one.
        target.write_bytes(content.payload + b"tampered")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 2, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _CONTENT_MISMATCH_TEXT


# --  3. the supplied reference --------------------------------------------------------


def test_supplied_ref_for_the_wrong_genuine_unit_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "wrong-unit.db") as scene:
        completion = _committed(scene)
        root = _content_root(tmp_path)
        contents = _derived_units(completion)
        for content in contents:
            _fixture_file(root, content)
        for content in contents:
            for other in contents:
                if other.ref == content.ref:
                    continue
                with pytest.raises(SidecarChildInputContentRejection) as error:
                    resolve_sidecar_child_input_content(
                        root,
                        completion,
                        _ordinal_of(completion, content),
                        other.ref,
                    )
                _assert_value_free(error.value, _APP_TEXTS)
                assert str(error.value) == _APP_REF_MISMATCH_TEXT


def test_supplied_ref_from_a_foreign_scene_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "foreign-a.db") as scene_a:
        completion_a = _committed(scene_a)
        with c4b1._attempt_scene(tmp_path, "foreign-b.db") as scene_b:
            completion_b = _committed(scene_b)
            root = _content_root(tmp_path)
            for content in _derived_units(completion_b):
                _fixture_file(root, content)
            foreign = derive_sidecar_child_input_content(completion_a, 1)
            with pytest.raises(SidecarChildInputContentRejection) as error:
                resolve_sidecar_child_input_content(root, completion_b, 1, foreign.ref)
            assert str(error.value) == _APP_REF_MISMATCH_TEXT


def test_ref_grammar_rejects_every_alternate_spelling(tmp_path):
    with c4b1._attempt_scene(tmp_path, "grammar.db") as scene:
        completion = _committed(scene)
        root = _content_root(tmp_path)
        content = derive_sidecar_child_input_content(completion, 1)
        digest = content.sha256
        upper = digest.upper()
        bad_refs = (
            "",
            "   ",
            None,
            42,
            b"v3://child-inputs/sha256:" + digest.encode("ascii"),
            content.ref[:-1],
            content.ref + "0",
            content.ref + "/",
            content.ref + "?x=1",
            content.ref + "#fragment",
            content.ref.replace("sha256:", "sha256:/"),
            "v3://child-inputs/sha256:",
            "v3://child-inputs/SHA256:" + digest,
            "v3://child-inputs/sha256:" + upper,
            "v3://child-inputs/sha256:" + digest[:63],
            "v3://child-inputs/sha256:" + digest + digest,
            "v3:\\\\child-inputs\\\\sha256:" + digest.replace("/", ""),
            "v3://child-inputs%2fsha256:" + digest,
            "v3://child-inputs/sha256%3A" + digest,
            "v3://child-inputs/sha256:" + "." * 64,
            "v3://child-inputs/sha256:" + digest[:2] + "../" + digest[2:],
            "v3://child-inputs/sha256:" + digest[:-1] + "G",
            "v3://child-inputs/sha256:" + digest[:-1] + "\x00",
            "v3://child-inputs/sha256:" + digest[:-1] + "\x01",
            "v3://child-inputs/sha256:" + digest[:-1] + "é",
            "v3://child-inputs/sha256:" + digest[:-2] + "%41",
            "V3://CHILD-INPUTS/SHA256:" + digest,
            "v3://child-inputs/sha256 " + digest,
            "file://child-inputs/sha256:" + digest,
        )
        for bad_ref in bad_refs:
            with pytest.raises(SidecarChildInputContentRejection) as error:
                resolve_sidecar_child_input_content(root, completion, 1, bad_ref)
            _assert_value_free(error.value, _APP_TEXTS)
            assert str(error.value) == _APP_REF_TEXT


def test_derivation_and_ref_checks_precede_any_filesystem_access(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-io.db") as scene:
        completion = _committed(scene)
        # A nonsense root cannot be probed: the genuine-source,
        # ordinal, and reference checks fire first, so no filesystem
        # fact is ever consulted for a malformed request.
        with pytest.raises(SidecarChildInputContentRejection) as error:
            resolve_sidecar_child_input_content(12345, completion, 1, "not-a-ref")
        assert str(error.value) == _APP_REF_TEXT
        with pytest.raises(SidecarChildInputContentRejection) as error:
            resolve_sidecar_child_input_content(12345, completion, 99, None)
        assert str(error.value) == _APP_ORDINAL_TEXT
        with pytest.raises(SidecarChildInputContentRejection) as error:
            resolve_sidecar_child_input_content(12345, object(), 1, None)
        assert str(error.value) == _APP_GENUINE_TEXT


# --  4. the root boundary ------------------------------------------------------------


def test_root_must_be_absolute_existing_ordinary_directories(tmp_path):
    with c4b1._attempt_scene(tmp_path, "root.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        plain = tmp_path / "plain"
        plain.mkdir()
        file_root = tmp_path / "a-file"
        file_root.write_bytes(b"not a directory")
        through_file = file_root / "child-inputs"
        bad_roots = (
            None,
            42,
            "",
            "   ",
            "child-inputs",
            Path("relative-root"),
            tmp_path / "does-not-exist",
            file_root,
            through_file,
        )
        for bad_root in bad_roots:
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(
                    bad_root, completion, 1, content.ref
                )
            _assert_value_free(error.value, _READ_TEXTS)
            assert str(error.value) == _ROOT_REFUSED_TEXT
        # Nothing was created while refusing.
        assert not (plain / "child-inputs").exists()
        assert _tree_snapshot(plain) == {}


def test_data_component_roots_are_refused_lexically_before_any_access(tmp_path):
    with c4b1._attempt_scene(tmp_path, "data-refusal.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        # Each refused spelling exists as one ordinary directory
        # chain, so only the lexical fence — never a mere existence
        # failure — can refuse it: any ``data`` component anywhere,
        # the root itself, an ancestor above the root, or a
        # case-folded alias, refuses wherever that tree lives.
        existing = (
            tmp_path / "data",
            tmp_path / "work" / "data" / "isolated-root",
            tmp_path / "project-root" / "Data" / "content",
        )
        for root in existing:
            root.mkdir(parents=True, exist_ok=True)
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            _assert_value_free(error.value, _READ_TEXTS)
            assert str(error.value) == _ROOT_REFUSED_TEXT
        # A case-folded alias spelling refuses identically.
        folded = tmp_path / "DATA"
        folded.mkdir(parents=True, exist_ok=True)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(folded, completion, 1, content.ref)
        assert str(error.value) == _ROOT_REFUSED_TEXT
        # Nonexistent spellings refuse before any probe and nothing
        # is ever created inside or beside the refused trees.
        absent = tmp_path / "elsewhere" / "data" / "root"
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(absent, completion, 1, content.ref)
        assert str(error.value) == _ROOT_REFUSED_TEXT
        assert not absent.exists()
        for root in (*existing, folded):
            assert _tree_snapshot(root) == {}


def test_resolved_spelling_data_component_is_refused_after_resolution(
    tmp_path, monkeypatch
):
    import trader.persistence.sidecar_child_input_content_read as read_module

    with c4b1._attempt_scene(tmp_path, "resolved-refusal.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        fabricated = tmp_path / "primary" / "data" / "resolved-root"
        fabricated.mkdir(parents=True)
        original_realpath = os.path.realpath

        def _resolving_into_data(spelling):
            # Delegate to the real resolution for anything but this
            # test's root; for the root, report the spelling a
            # platform normalization or hidden indirection could
            # have introduced. The fabricated tree exists, so only
            # the resolved-spelling lexical fence can refuse it.
            if Path(spelling) == root:
                return str(fabricated)
            return original_realpath(spelling)

        monkeypatch.setattr(os.path, "realpath", _resolving_into_data)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _ROOT_REFUSED_TEXT
        # The fabricated spelling was refused textually and never
        # followed: nothing under it was created.
        assert _tree_snapshot(fabricated) == {}
        assert read_module._REFUSED_DATA_COMPONENT == "data"


def test_alias_into_a_data_tree_is_refused_before_following(tmp_path):
    with c4b1._attempt_scene(tmp_path, "alias-data.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        real = tmp_path / "work" / "data" / "real-root"
        real.mkdir(parents=True)
        alias = tmp_path / "alias-root"
        if not _symlink_to(alias, real, directory=True):
            pytest.skip("directory symlinks unavailable on this platform")
        # The alias spelling itself carries no ``data`` component; the
        # reparse component is rejected on the caller spelling before
        # the resolution could ever follow it into the data tree.
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(alias, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _ROOT_REFUSED_TEXT
        assert real.is_dir()


def test_symlinked_or_junctioned_root_components_refuse(tmp_path):
    with c4b1._attempt_scene(tmp_path, "alias-root.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        real = _content_root(tmp_path, "real-root")
        alias = tmp_path / "alias-root"
        if not _symlink_to(alias, real, directory=True):
            pytest.skip("directory symlinks unavailable on this platform")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(alias, completion, 1, content.ref)
        assert str(error.value) == _ROOT_REFUSED_TEXT
        # A symlink deeper in the ancestor chain is equally refused.
        parent = tmp_path / "parent"
        parent.mkdir()
        deep_alias = parent / "deep"
        if not _symlink_to(deep_alias, real, directory=True):
            pytest.skip("directory symlinks unavailable on this platform")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(
                deep_alias / "x", completion, 1, content.ref
            )
        assert str(error.value) == _ROOT_REFUSED_TEXT
        # A Windows junction inside the chain is refused (reparse).
        junction = tmp_path / "junction-root"
        try:
            import _winapi

            _winapi.CreateJunction(str(real), str(junction))
        except Exception:
            pytest.skip("junction creation unavailable on this platform")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(junction, completion, 1, content.ref)
        assert str(error.value) == _ROOT_REFUSED_TEXT


class _HostileStr(str):
    """A str subclass whose strip raises a caller secret."""

    def strip(self):
        raise RuntimeError("HOSTILE_ROOT_SECRET")


def _assert_root_boundary_value_free(error: BaseException) -> None:
    """The root boundary's stronger fence: no cause AND no context."""

    assert str(error) == _ROOT_REFUSED_TEXT
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True


def test_hostile_root_subclass_and_nul_roots_are_normalized_value_free(tmp_path):
    """The exact R2 reproductions, through the public resolver.

    A str subclass whose ``strip`` raises a caller secret and an
    absolute spelling with an embedded NUL both used to leak the raw
    RuntimeError/ValueError out of the root boundary the composed
    resolver reaches; both must normalize to one fresh fixed
    value-free typed root rejection with no cause and no context.
    """

    with c4b1._attempt_scene(tmp_path, "hostile-root.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        hostile_roots = (
            _HostileStr(str(tmp_path)),
            _HostileStr("not-even-absolute"),
            str(tmp_path) + "\0hostile",
            str(tmp_path) + "child-inputs\0/sha256",
            Path(str(tmp_path) + "\0hostile"),
        )
        for hostile_root in hostile_roots:
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(
                    hostile_root, completion, 1, content.ref
                )
            _assert_root_boundary_value_free(error.value)
            assert "HOSTILE_ROOT_SECRET" not in str(error.value)
            assert "\x00" not in str(error.value)
        # The same normalization holds through the module-private
        # seam's root handling directly.
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            _read_verified_sidecar_child_input_content(
                _HostileStr(str(tmp_path)),
                content.store_path,
                content.payload,
                content.sha256,
            )
        _assert_root_boundary_value_free(error.value)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            _read_verified_sidecar_child_input_content(
                str(tmp_path) + "\0hostile",
                content.store_path,
                content.payload,
                content.sha256,
            )
        _assert_root_boundary_value_free(error.value)
        # Nothing was created while refusing hostile spellings.
        assert not (tmp_path / "child-inputs").exists()


def test_root_boundary_rejections_carry_no_cause_or_context(tmp_path):
    with c4b1._attempt_scene(tmp_path, "root-context.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        file_root = tmp_path / "a-file"
        file_root.write_bytes(b"not a directory")
        refused = (
            None,
            42,
            "",
            "   ",
            "child-inputs",
            Path("relative-root"),
            tmp_path / "does-not-exist",
            file_root,
            tmp_path / "data",
            tmp_path / "work" / "data" / "root",
        )
        for root in refused:
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            _assert_root_boundary_value_free(error.value)
        # Valid plain str and Path roots still verify byte-for-byte.
        root = _content_root(tmp_path)
        target = _fixture_file(root, content)
        assert (
            resolve_sidecar_child_input_content(str(root), completion, 1, content.ref)
            == content
        )
        assert (
            resolve_sidecar_child_input_content(
                Path(str(root)), completion, 1, content.ref
            )
            == content
        )
        assert target.read_bytes() == content.payload


# --  5. the pre-existing subtree ------------------------------------------------------


def test_absent_subtree_or_shard_rejects_without_creation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "subtree.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        empty = _content_root(tmp_path, "empty-root")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(empty, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _SUBTREE_ABSENT_TEXT
        assert _tree_snapshot(empty) == {}
        partial = _content_root(tmp_path, "partial-root")
        (partial / "child-inputs").mkdir()
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(partial, completion, 1, content.ref)
        assert str(error.value) == _SUBTREE_ABSENT_TEXT
        assert _tree_snapshot(partial) == {"child-inputs": ("other", b"")}
        no_shard = _content_root(tmp_path, "no-shard-root")
        (no_shard / "child-inputs" / "sha256").mkdir(parents=True)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(no_shard, completion, 1, content.ref)
        assert str(error.value) == _SUBTREE_ABSENT_TEXT
        assert "child-inputs/sha256" in _tree_snapshot(no_shard)
        # A non-directory component is refused, not adopted.
        filed = _content_root(tmp_path, "filed-root")
        (filed / "child-inputs").write_bytes(b"not a directory")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(filed, completion, 1, content.ref)
        assert str(error.value) == _SUBTREE_ABSENT_TEXT
        # A symlinked shard directory is refused.
        linked = _content_root(tmp_path, "linked-root")
        real_shard = tmp_path / "real-shard"
        real_shard.mkdir()
        (linked / "child-inputs" / "sha256").mkdir(parents=True)
        shard_link = linked / "child-inputs" / "sha256" / content.sha256[:2]
        if not _symlink_to(shard_link, real_shard, directory=True):
            pytest.skip("directory symlinks unavailable on this platform")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(linked, completion, 1, content.ref)
        assert str(error.value) == _SUBTREE_ABSENT_TEXT


# --  6. the content file -------------------------------------------------------------


def test_missing_file_rejects_without_creation(tmp_path):
    with c4b1._attempt_scene(tmp_path, "missing.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        (root / "child-inputs" / "sha256" / content.sha256[:2]).mkdir(parents=True)
        state = _tree_snapshot(root)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _CONTENT_UNREADABLE_TEXT
        # The resolver created nothing.
        assert _tree_snapshot(root) == state


def _assert_no_cause_or_context(error: BaseException, text: str) -> None:
    """The OS-failure fence: fresh, value-free, cause- and context-free."""

    assert str(error) == text
    assert error.__cause__ is None
    assert error.__context__ is None
    assert error.__suppress_context__ is True


def test_os_failures_reject_with_no_cause_or_context(tmp_path, monkeypatch):
    """The exact R3 reproduction and its injected siblings.

    A missing leaf, an injected read-stage OS failure carrying the
    real filename, and an injected permission denial all used to
    leave the raw FileNotFoundError/PermissionError as ``__context__``
    of the typed rejection; every OS failure on the absent-subtree,
    open, read, and stat paths must now produce one fresh fixed
    value-free typed rejection raised outside the active handler,
    with ``__cause__`` and ``__context__`` both ``None`` and no
    filename or raw OS text echoed anywhere.
    """

    with c4b1._attempt_scene(tmp_path, "os-context.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        target = _fixture_file(root, content)
        # Positive control before and after every injected failure.
        assert (
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            == content
        )

        # The exact reproduction: a pre-existing shard with an absent
        # leaf, through the composed public resolver.
        target.unlink()
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_no_cause_or_context(error.value, _CONTENT_UNREADABLE_TEXT)
        assert content.sha256 not in str(error.value)
        assert target.name not in str(error.value)
        # And through the module-private seam.
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            _read_verified_sidecar_child_input_content(
                root, content.store_path, content.payload, content.sha256
            )
        _assert_no_cause_or_context(error.value, _CONTENT_UNREADABLE_TEXT)

        # An absent shard directory rejects freshly on the subtree
        # path (the identity walk normalizes its OSError to None).
        target.parent.rmdir()
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_no_cause_or_context(error.value, _SUBTREE_ABSENT_TEXT)

        # An injected read-stage OS failure carrying the real filename
        # cannot leak it as message, cause, or context.
        _fixture_file(root, content)
        original_read = os.read

        def _failing_read(fd, size):
            raise OSError(2, "injected-os-SENTINEL", target)

        monkeypatch.setattr(os, "read", _failing_read)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_no_cause_or_context(error.value, _CONTENT_UNREADABLE_TEXT)
        assert "injected-os-SENTINEL" not in str(error.value)
        assert str(target) not in str(error.value)

        # An injected permission denial at the same stage is equally
        # fresh and value-free.
        def _denying_read(fd, size):
            raise PermissionError(13, "permission-SENTINEL", target)

        monkeypatch.setattr(os, "read", _denying_read)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            _read_verified_sidecar_child_input_content(
                root, content.store_path, content.payload, content.sha256
            )
        _assert_no_cause_or_context(error.value, _CONTENT_UNREADABLE_TEXT)
        assert "permission-SENTINEL" not in str(error.value)
        monkeypatch.setattr(os, "read", original_read)

        # Positive control restored: the untouched file verifies again.
        assert (
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            == content
        )
        assert target.read_bytes() == content.payload


def test_empty_truncated_extended_and_tampered_bytes_reject(tmp_path):
    with c4b1._attempt_scene(tmp_path, "tampered.db") as scene:
        completion = _committed(scene)
        contents = _derived_units(completion)
        root = _content_root(tmp_path)
        target = _fixture_file(root, contents[0])
        good = contents[0].payload
        tampered = bytearray(good)
        tampered[len(tampered) // 2] ^= 0x01
        bad_blobs = (
            b"",
            good[:-1],
            good[:1],
            good + b"x",
            bytes(tampered),
            contents[1].payload,
            contents[2].payload,
        )
        for blob in bad_blobs:
            target.write_bytes(blob)
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(
                    root, completion, 1, contents[0].ref
                )
            _assert_value_free(error.value, _READ_TEXTS)
            assert str(error.value) == _CONTENT_MISMATCH_TEXT
        # Different bytes at the same path reject — and restoring the
        # exact canonical bytes makes the very same path verify again.
        target.write_bytes(good)
        resolved = resolve_sidecar_child_input_content(
            root, completion, 1, contents[0].ref
        )
        assert resolved == contents[0]


def test_oversized_files_reject(tmp_path):
    with c4b1._attempt_scene(tmp_path, "oversized.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        target = _fixture_file(root, content)
        ceiling = 1_048_576
        # One byte past the ceiling, prefix-correct: the bounded read
        # itself must refuse, never stream the excess.
        target.write_bytes(
            content.payload + b"0" * (ceiling + 1 - len(content.payload))
        )
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        assert str(error.value) == _CONTENT_MISMATCH_TEXT
        # Pure junk far beyond the ceiling rejects equally.
        target.write_bytes(b"0" * (ceiling + 17))
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)


def test_directory_at_the_leaf_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "dir-leaf.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        leaf = root / "child-inputs" / "sha256" / content.sha256[:2]
        leaf.mkdir(parents=True)
        (leaf / f"{content.sha256}.json").mkdir()
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) in (
            _CONTENT_MISMATCH_TEXT,
            _CONTENT_UNREADABLE_TEXT,
        )


def test_symlinked_leaf_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "symlink-leaf.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        shard = root / "child-inputs" / "sha256" / content.sha256[:2]
        shard.mkdir(parents=True)
        decoy = tmp_path / "decoy.json"
        decoy.write_bytes(content.payload)
        leaf = shard / f"{content.sha256}.json"
        if not _symlink_to(leaf, decoy):
            pytest.skip("symlinks unavailable on this platform")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        # Both branch outcomes are safe fail-closed refusals of the
        # leaf symlink: the pinned POSIX branch rejects it at the
        # no-follow open (content-unreadable), and the Windows
        # identity-binding fallback follows it to the decoy and fails
        # the post-open lstat agreement (content-mismatch). Exactly
        # these two fixed categories, freshly and value-free.
        outcome = str(error.value)
        assert outcome in (_CONTENT_MISMATCH_TEXT, _CONTENT_UNREADABLE_TEXT)
        _assert_no_cause_or_context(error.value, outcome)
        # No bytes were returned and nothing was written: the decoy
        # still holds only the fixture bytes and the tree still holds
        # only the directories and the symlink the test planted.
        assert decoy.read_bytes() == content.payload
        shard_relative = f"child-inputs/sha256/{content.sha256[:2]}"
        assert _tree_snapshot(root) == {
            "child-inputs": ("other", b""),
            "child-inputs/sha256": ("other", b""),
            shard_relative: ("other", b""),
            f"{shard_relative}/{content.sha256}.json": ("other", b""),
        }


def test_hard_linked_leaf_rejects(tmp_path):
    with c4b1._attempt_scene(tmp_path, "hardlink-leaf.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        donor = tmp_path / "donor.json"
        donor.write_bytes(content.payload)
        shard = root / "child-inputs" / "sha256" / content.sha256[:2]
        shard.mkdir(parents=True)
        leaf = shard / f"{content.sha256}.json"
        if not _hard_link(donor, leaf):
            pytest.skip("hard links unavailable on this platform")
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _CONTENT_MISMATCH_TEXT


@pytest.mark.v3_characterization
def test_simulated_sha_collision_over_different_bytes_still_rejects(
    tmp_path, monkeypatch
):
    import trader.persistence.sidecar_child_input_content_read as read_module

    class _CollidingDigest:
        """A hostile hashlib stand-in reporting the expected digest."""

        def __init__(self, expected: str) -> None:
            self._expected = expected

        def hexdigest(self) -> str:
            return self._expected

    class _CollidingHashlib:
        @staticmethod
        def sha256(_data: object) -> _CollidingDigest:
            return _CollidingDigest(expected)

    with c4b1._attempt_scene(tmp_path, "collision.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        expected = content.sha256
        root = _content_root(tmp_path)
        target = _fixture_file(root, content)
        tampered = bytearray(content.payload)
        tampered[len(tampered) // 2] ^= 0x01
        target.write_bytes(bytes(tampered))
        monkeypatch.setattr(read_module, "hashlib", _CollidingHashlib)
        # Even a digest oracle that reports the expected digest for
        # any input cannot make different bytes verify: byte equality
        # is authoritative and a matching digest alone is never
        # success.
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _CONTENT_MISMATCH_TEXT


@pytest.mark.skipif(os.name != "posix", reason="posix permission bits")
def test_unreadable_file_and_shard_reject_value_free(tmp_path):
    with c4b1._attempt_scene(tmp_path, "unreadable.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        target = _fixture_file(root, content)
        os.chmod(target, 0)
        try:
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            _assert_value_free(error.value, _READ_TEXTS)
            assert str(error.value) == _CONTENT_UNREADABLE_TEXT
            # A real kernel permission denial is also fresh and
            # context-free on the open path.
            _assert_no_cause_or_context(error.value, _CONTENT_UNREADABLE_TEXT)
        finally:
            os.chmod(target, 0o644)
        assert (
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            == content
        )
        shard = target.parent
        os.chmod(shard, 0)
        try:
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            _assert_value_free(error.value, _READ_TEXTS)
            assert error.value.__cause__ is None
            assert error.value.__context__ is None
        finally:
            os.chmod(shard, 0o755)


def test_path_replacement_and_same_bytes_new_inode(tmp_path):
    with c4b1._attempt_scene(tmp_path, "replacement.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        target = _fixture_file(root, content)
        assert (
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            == content
        )
        # Replacing the path with different bytes rejects.
        rival = tmp_path / "rival.json"
        rival.write_bytes(content.payload + b"rival")
        os.replace(rival, target)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
        assert str(error.value) == _CONTENT_MISMATCH_TEXT
        # A fresh inode carrying the exact canonical bytes at the same
        # canonical path verifies again: each read is one independent
        # instant observation with no memory between reads.
        copy = tmp_path / "copy.json"
        copy.write_bytes(content.payload)
        os.replace(copy, target)
        assert (
            resolve_sidecar_child_input_content(root, completion, 1, content.ref)
            == content
        )


# --  7. the seam's own argument fences ------------------------------------------------


def test_seam_rejects_hostile_arguments_value_free(tmp_path):
    with c4b1._attempt_scene(tmp_path, "seam.db") as scene:
        completion = _committed(scene)
        contents = _derived_units(completion)
        content = contents[0]
        root = _content_root(tmp_path)
        _fixture_file(root, content)
        digest = content.sha256
        # A shard spelling that is guaranteed to carry an uppercase
        # letter even when this scene's own shard is two digits.
        cased_shard = digest[:2] if any(char.isalpha() for char in digest[:2]) else "ab"
        bad_paths = (
            None,
            42,
            "",
            "child-inputs",
            "child-inputs/sha256",
            "child-inputs/sha256/" + digest[:2],
            f"child-inputs/sha256/{digest[:2]}",
            f"child-inputs/sha256/{digest[:2]}/{digest}",
            f"child-inputs/sha256/{digest[:2]}/{digest}.json.bak",
            f"child-inputs/sha256/{cased_shard.upper()}/{digest}.json",
            f"child-inputs/sha256/{digest[:2]}/{digest.upper()}.json",
            f"child-inputs/sha256/{digest[2:4]}/{digest}.json",
            f"child-inputs/sha256/../{digest[:2]}/{digest}.json",
            f"child-inputs\\sha256\\{digest[:2]}\\{digest}.json",
            f"/absolute/child-inputs/sha256/{digest[:2]}/{digest}.json",
            f"other/sha256/{digest[:2]}/{digest}.json",
            f"child-inputs/sha256/{digest[:2]}/{digest}.txt",
            f"child-inputs/sha256/{digest[:2]}/{digest[:-1]}G.json",
        )
        for bad_path in bad_paths:
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                _read_verified_sidecar_child_input_content(
                    root, bad_path, content.payload, content.sha256
                )
            _assert_value_free(error.value, _READ_TEXTS)
            assert str(error.value) == _ARGUMENT_TEXT
        bad_payloads = (None, "text", b"", b"x" * (1_048_577))
        for bad_payload in bad_payloads:
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                _read_verified_sidecar_child_input_content(
                    root, content.store_path, bad_payload, content.sha256
                )
            assert str(error.value) == _ARGUMENT_TEXT
        # The digest must already describe exactly the expected bytes.
        for bad_digest in (
            None,
            "",
            "0" * 63,
            "0" * 64,
            digest.upper(),
            digest[:-1] + "G",
        ):
            with pytest.raises(SidecarChildInputContentReadRejection) as error:
                _read_verified_sidecar_child_input_content(
                    root, content.store_path, content.payload, bad_digest
                )
            assert str(error.value) == _ARGUMENT_TEXT
        # The one exact spelling verifies through the seam directly.
        verified = _read_verified_sidecar_child_input_content(
            root, content.store_path, content.payload, content.sha256
        )
        assert verified == content.payload


def test_seam_refuses_a_path_digest_over_another_payloads_bytes(tmp_path):
    """The exact R1-1 reproduction: path digest A, payload/hash B.

    A file named for unit 2's canonical digest but holding unit 1's
    exact payload used to verify as unit 1's bytes; the seam must
    require the store path's embedded digest, the supplied digest,
    and the payload's digest to be one digest.
    """

    with c4b1._attempt_scene(tmp_path, "path-digest.db") as scene:
        completion = _committed(scene)
        first, second = _derived_units(completion)[:2]
        assert first.sha256 != second.sha256
        root = _content_root(tmp_path)
        # The file named for A (unit 2's path) containing B (unit 1's
        # exact canonical payload).
        target = _fixture_file(root, second)
        target.write_bytes(first.payload)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            _read_verified_sidecar_child_input_content(
                root, second.store_path, first.payload, first.sha256
            )
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _ARGUMENT_TEXT
        # The reversed wiring rejects identically.
        other = _fixture_file(root, first)
        other.write_bytes(second.payload)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            _read_verified_sidecar_child_input_content(
                root, first.store_path, second.payload, second.sha256
            )
        assert str(error.value) == _ARGUMENT_TEXT
        # The agreeing spelling still verifies: the fence narrows to
        # the disagreement, never to a blanket refusal.
        other.write_bytes(first.payload)
        assert (
            _read_verified_sidecar_child_input_content(
                root, first.store_path, first.payload, first.sha256
            )
            == first.payload
        )


def test_the_low_level_seam_is_not_a_package_export():
    import trader.persistence as package
    import trader.persistence.sidecar_child_input_content_read as module

    # The low-level caller bytes/hash/path surface is deliberately not
    # a package export: only the genuine-source application resolver
    # is a public entry that can be mistaken for child-input
    # resolution. The typed filesystem rejection remains the seam's
    # one package handoff because it propagates out of that resolver.
    assert "read_verified_sidecar_child_input_content" not in package.__all__
    assert not hasattr(package, "read_verified_sidecar_child_input_content")
    assert not hasattr(module, "read_verified_sidecar_child_input_content")
    assert "SidecarChildInputContentReadRejection" in package.__all__


def test_bounded_read_consumes_at_most_the_ceiling_plus_one_byte(tmp_path, monkeypatch):
    """The exact R1-3 reproduction: a read oracle that never ends.

    A controlled ``os.read`` oracle serving every request in full —
    a file growing as fast as the reader asks — must be refused after
    consuming exactly the ceiling plus the one overflow byte, with
    every request capped to the remaining allowance.
    """

    with c4b1._attempt_scene(tmp_path, "read-oracle.db") as scene:
        completion = _committed(scene)
        content = derive_sidecar_child_input_content(completion, 1)
        root = _content_root(tmp_path)
        _fixture_file(root, content)
        requests: list[int] = []

        def _growing_read(fd, size):
            requests.append(int(size))
            return b"0" * size

        monkeypatch.setattr(os, "read", _growing_read)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            _read_verified_sidecar_child_input_content(
                root, content.store_path, content.payload, content.sha256
            )
        _assert_value_free(error.value, _READ_TEXTS)
        assert str(error.value) == _CONTENT_MISMATCH_TEXT
        # The first request is the full streaming chunk; the second is
        # capped to the one remaining overflow byte; nothing beyond
        # 1,048,577 bytes is ever requested or consumed.
        assert _READ_CHUNK == 1_048_576
        assert _READ_LIMIT == 1_048_577
        assert requests == [1_048_576, 1]
        assert sum(requests) == 1_048_577


# --  8. fixed value-free failures everywhere -----------------------------------------


def test_every_failure_is_one_fixed_value_free_suppressed_text(tmp_path):
    with c4b1._attempt_scene(tmp_path, "failures.db") as scene:
        completion = _committed(scene)
        contents = _derived_units(completion)
        root = _content_root(tmp_path)
        target = _fixture_file(root, contents[0])
        scenarios = 0
        # Each distinct failure class raises one typed fixed text.
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(
                Path("relative"), completion, 1, contents[0].ref
            )
        _assert_value_free(error.value, _READ_TEXTS)
        scenarios += 1
        target.write_bytes(contents[1].payload)
        with pytest.raises(SidecarChildInputContentReadRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, contents[0].ref)
        _assert_value_free(error.value, _READ_TEXTS)
        scenarios += 1
        with pytest.raises(SidecarChildInputContentRejection) as error:
            resolve_sidecar_child_input_content(root, completion, 1, None)
        _assert_value_free(error.value, _APP_TEXTS)
        scenarios += 1
        with pytest.raises(SidecarChildInputContentRejection) as error:
            derive_sidecar_child_input_content(object(), 1)
        _assert_value_free(error.value, _APP_TEXTS)
        scenarios += 1
        # None of the fixed texts carries a path, digest, or content.
        for text in _READ_TEXTS | _APP_TEXTS | {_APP_VALUE_TEXT}:
            assert contents[0].sha256 not in text
            assert "child-inputs/sha256/" not in text
            assert str(root) not in text
            assert repr(contents[0].payload[:1]) not in text
        assert scenarios == 4


def test_no_scenario_creates_or_repairs_anything(tmp_path):
    with c4b1._attempt_scene(tmp_path, "no-mutation.db") as scene:
        completion = _committed(scene)
        contents = _derived_units(completion)
        root = _content_root(tmp_path)
        _fixture_file(root, contents[0])
        state = _tree_snapshot(root)
        target = (
            root
            / "child-inputs"
            / "sha256"
            / contents[0].sha256[:2]
            / f"{contents[0].sha256}.json"
        )
        # A full battery of failing reads over one snapshot.
        failures = [
            lambda: resolve_sidecar_child_input_content(
                root / "absent", completion, 1, contents[0].ref
            ),
            lambda: resolve_sidecar_child_input_content(
                root, completion, 9, contents[0].ref
            ),
            lambda: resolve_sidecar_child_input_content(
                root, completion, 1, contents[1].ref
            ),
            lambda: resolve_sidecar_child_input_content(
                root, completion, 1, contents[0].ref.upper()
            ),
        ]
        target.write_bytes(b"")
        failures.append(
            lambda: resolve_sidecar_child_input_content(
                root, completion, 1, contents[0].ref
            )
        )
        path = scene.store.path
        before = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        for failure in failures:
            with pytest.raises(
                (
                    SidecarChildInputContentRejection,
                    SidecarChildInputContentReadRejection,
                )
            ):
                failure()
        after = {table: c4c2._row_count(path, table) for table in _DURABLE_TABLES}
        assert after == before
        # Only the test's own fixture write changed the tree: the
        # resolver itself still created, repaired, and deleted nothing.
        mutated = _tree_snapshot(root)
        assert set(mutated) == set(state)
        assert mutated[
            f"child-inputs/sha256/{contents[0].sha256[:2]}/{contents[0].sha256}.json"
        ] == ("file", b"")
