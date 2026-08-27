"""Issue #104: cleanup reference-integrity contract tests.

Kimi acceptance 5: the eval artifact cleanup script must never create
envelope→artifact dangling references — a stale artifact still named by
a live envelope survives cleanup.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from cleanup_eval_artifacts import (  # noqa: E402
    apply_envelope_reference_protection,
    envelope_referenced_paths,
    find_stale_files,
)


def _age(path: Path, days: float) -> None:
    stamp = path.stat().st_mtime - days * 86400
    os.utime(path, (stamp, stamp))


def _make_envelope(base: Path, run_id: str, output_path: str) -> Path:
    envelope_dir = base / "runs" / run_id
    envelope_dir.mkdir(parents=True, exist_ok=True)
    envelope_path = envelope_dir / "candidate.envelope.json"
    envelope_path.write_text(
        json.dumps({"task_id": f"{run_id}-t24", "output_path": output_path}),
        encoding="utf-8",
    )
    return envelope_path


def test_referenced_stale_artifact_is_protected(tmp_path: Path) -> None:
    base = tmp_path
    # a stale artifact inside a retention directory
    artifact = base / "data/eval-reports/run-1/report.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("{}", encoding="utf-8")
    _age(artifact, days=200)
    # ...but a live envelope still references it
    _make_envelope(base, "run-1", str(artifact))

    stale = find_stale_files(base / "data/eval-reports", 90, _now(), base)
    assert artifact in stale
    kept = apply_envelope_reference_protection(stale, base)
    assert artifact in kept


def test_unreferenced_stale_artifact_still_deletable(tmp_path: Path) -> None:
    base = tmp_path
    artifact = base / "data/eval-reports/run-2/report.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("{}", encoding="utf-8")
    _age(artifact, days=200)
    # an envelope exists for a DIFFERENT artifact
    other = base / "data/eval-reports/run-2/other.json"
    other.write_text("{}", encoding="utf-8")
    _make_envelope(base, "run-2", str(other))

    stale = find_stale_files(base / "data/eval-reports", 90, _now(), base)
    kept = apply_envelope_reference_protection(stale, base)
    assert artifact not in kept


def test_corrupt_envelope_protects_its_run_directory(tmp_path: Path) -> None:
    base = tmp_path
    run_dir = base / "runs/run-3"
    run_dir.mkdir(parents=True)
    (run_dir / "candidate.envelope.json").write_text("{not json", encoding="utf-8")
    referenced = envelope_referenced_paths(base)
    assert run_dir.resolve() in referenced
    # any stale path under that run dir is kept
    kept = apply_envelope_reference_protection([run_dir / "x.json"], base)
    assert run_dir / "x.json" in kept


def test_forbidden_path_reference_also_protects(tmp_path: Path) -> None:
    base = tmp_path
    authoritative = base / "runs/run-4/research/epl-a-b.json"
    authoritative.parent.mkdir(parents=True)
    authoritative.write_text("{}", encoding="utf-8")
    _age(authoritative, days=400)
    _make_envelope(base, "run-4", str(base / "elsewhere.json"))
    # rewrite envelope to include forbidden_path
    envelope_path = base / "runs/run-4/candidate.envelope.json"
    envelope_path.write_text(
        json.dumps(
            {"output_path": str(base / "elsewhere.json"),
             "forbidden_path": str(authoritative)}
        ),
        encoding="utf-8",
    )
    referenced = envelope_referenced_paths(base)
    assert authoritative.resolve() in referenced


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)
