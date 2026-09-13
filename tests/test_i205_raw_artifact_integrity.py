"""Issue #205 regression: raw artifact integrity scan + quarantine repair.

Observed in the wild (2026-09-13): all 30 football-data raw CSVs were
rewritten by a text-mode writer (CRLF→LF normalization), so every file's
on-disk bytes no longer matched its name hash8. The PR #141 append-only
guard correctly raised ``RawArtifactConflictError`` (fail-closed), but
there was no way to *prove* the breach or repair it without hand-massaging
files. These tests pin the new contract:

1. scan detects CRLF→LF tampering (name hash8 vs actual bytes)
2. quarantine moves (never deletes) violated evidence, auditable
3. re-ingest after quarantine re-persists canonical bytes idempotently
4. unstamped/legacy names report as violations (cannot prove integrity)
5. CLI ``--verify-raw`` exits non-zero on violation (offline path)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.football_ingest import main as ingest_main  # noqa: E402
from trader.football.providers import (  # noqa: E402
    persist_raw_artifact,
    quarantine_raw_artifacts,
    raw_artifact_name_hash,
    raw_payload_hash,
    scan_raw_integrity,
)


def _persist_sample(raw_root: Path) -> tuple[Path, bytes]:
    """Persist one CRLF-flavored CSV exactly like football_data does."""
    payload = "Div,Date,HomeTeam,AwayTeam\r\nE0,13/09/2026,Arsenal,Chelsea\r\n"
    payload_hash = raw_payload_hash(payload)
    artifact = persist_raw_artifact(
        raw_root,
        "football-data",
        payload,
        name=f"E0-2627-{payload_hash[7:15]}.csv",
    )
    return artifact, payload.encode("utf-8")


def test_scan_ok_for_pristine_artifact(tmp_path):
    artifact, _ = _persist_sample(tmp_path / "raw")
    report = scan_raw_integrity(tmp_path / "raw")
    assert len(report) == 1
    path, stamped, actual, ok = report[0]
    assert path == artifact
    assert stamped is not None and stamped == actual
    assert ok is True


def test_scan_detects_crlf_to_lf_tamper(tmp_path):
    """The exact issue #205 corruption mode: text-mode rewrite."""
    artifact, original_bytes = _persist_sample(tmp_path / "raw")
    # text-mode rewrite: universal-newline read, \n-only write
    tampered = original_bytes.replace(b"\r\n", b"\n")
    assert tampered != original_bytes
    artifact.write_bytes(tampered)

    report = scan_raw_integrity(tmp_path / "raw")
    assert len(report) == 1
    path, stamped, actual, ok = report[0]
    assert ok is False
    assert stamped == raw_artifact_name_hash(path)
    assert actual != stamped


def test_quarantine_refuses_pristine_artifact(tmp_path):
    """Review P2-1: quarantine must never be an append-only bypass."""
    raw_root = tmp_path / "raw"
    artifact, _ = _persist_sample(raw_root)  # pristine, hash-matching
    try:
        quarantine_raw_artifacts(raw_root, [artifact], label="L")
    except Exception as exc:  # noqa: BLE001
        assert "pristine artifact" in str(exc)
    else:
        raise AssertionError("expected quarantine to refuse a pristine artifact")
    assert artifact.exists()  # untouched


def test_quarantine_moves_and_preserves_bytes_then_reingest_restores(tmp_path):
    raw_root = tmp_path / "raw"
    artifact, original_bytes = _persist_sample(raw_root)
    tampered = original_bytes.replace(b"\r\n", b"\n")
    artifact.write_bytes(tampered)

    report = scan_raw_integrity(raw_root)
    violations = [entry[0] for entry in report if not entry[3]]
    assert violations == [artifact]

    moved = quarantine_raw_artifacts(raw_root, violations, label="20260913T013000Z")
    assert len(moved) == 1
    quarantined = moved[0]
    assert quarantined.parent.name == "20260913T013000Z"
    assert quarantined.parent.parent.name == ".quarantine"
    # evidence preserved byte-for-byte (never deleted)
    assert quarantined.read_bytes() == tampered
    assert not artifact.exists()

    # re-ingest the canonical payload: same name, canonical bytes,
    # idempotent on the second call
    payload_text = original_bytes.decode("utf-8")
    restored = persist_raw_artifact(
        raw_root,
        "football-data",
        payload_text,
        name=artifact.name,
    )
    assert restored == artifact
    assert restored.read_bytes() == original_bytes
    assert persist_raw_artifact(
        raw_root,
        "football-data",
        payload_text,
        name=artifact.name,
    ) == restored

    # post-repair scan is clean AND quarantined files are not rescanned
    report = scan_raw_integrity(raw_root)
    assert [entry[3] for entry in report] == [True]


def test_scan_flags_unstamped_name_as_violation(tmp_path):
    provider_dir = tmp_path / "raw" / "football-data"
    provider_dir.mkdir(parents=True)
    (provider_dir / "legacy-layout.csv").write_bytes(b"Div,Date\n")
    report = scan_raw_integrity(tmp_path / "raw")
    assert len(report) == 1
    _, stamped, _, ok = report[0]
    assert stamped is None
    assert ok is False


def test_quarantine_refuses_destination_collision(tmp_path):
    raw_root = tmp_path / "raw"
    artifact, original_bytes = _persist_sample(raw_root)
    tampered = original_bytes.replace(b"\r\n", b"\n")
    artifact.write_bytes(tampered)
    quarantine_raw_artifacts(raw_root, [artifact], label="L")
    # simulate a second file with the same name quarantined under the
    # same label: must fail loudly, never overwrite quarantine evidence
    sibling = raw_root / "football-data" / artifact.name
    sibling.write_bytes(b"other")
    try:
        quarantine_raw_artifacts(raw_root, [sibling], label="L")
    except Exception as exc:  # noqa: BLE001
        assert "already exists" in str(exc)
    else:
        raise AssertionError("expected quarantine destination collision to raise")


def test_quarantine_rejects_path_traversal_label_and_outside_root(tmp_path):
    raw_root = tmp_path / "raw"
    artifact, original_bytes = _persist_sample(raw_root)
    artifact.write_bytes(original_bytes.replace(b"\r\n", b"\n"))
    # label whitelist rejects separators / traversal
    for bad in ("../evil", "a/b", ".."):
        try:
            quarantine_raw_artifacts(raw_root, [artifact], label=bad)
        except Exception as exc:  # noqa: BLE001
            assert "forbidden characters" in str(exc)
        else:
            raise AssertionError(f"expected label {bad!r} to be rejected")
    # artifact outside the raw root is refused
    outside = tmp_path / "elsewhere.csv"
    outside.write_bytes(b"x")
    try:
        quarantine_raw_artifacts(raw_root, [outside], label="L")
    except Exception as exc:  # noqa: BLE001
        assert "outside raw root" in str(exc)
    else:
        raise AssertionError("expected outside-root path to be refused")
    assert artifact.exists() and outside.exists()


def test_cli_verify_raw_exits_nonzero_on_violation(tmp_path, monkeypatch, capsys):
    raw_root = tmp_path / "raw"
    artifact, original_bytes = _persist_sample(raw_root)
    artifact.write_bytes(original_bytes.replace(b"\r\n", b"\n"))
    db_path = tmp_path / "football.db"
    rc = ingest_main(
        [
            "--db",
            str(db_path),
            "--raw-dir",
            str(raw_root),
            "--verify-raw",
        ]
    )
    assert rc == 1
    err = capsys.readouterr().err
    assert "INTEGRITY_VIOLATION" in err
    assert "actual_hash8" in err
