"""Tests for Issue #530 — deterministic lesson_ref hash backfill.

The model-transcribed validation_hash must never reach the #215 firewall:
submit_proposal backfills every typed lesson_ref's hash from the immutable
registry artifact before schema validation, warns on transcription
mismatch, and fails closed on missing/unreadable artifacts.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import pytest

from submit_proposal import submit_proposal


@pytest.fixture()
def registry(tmp_path: Path) -> Path:
    root = tmp_path / "lesson-registry"
    vdir = root / "validations" / "L005"
    vdir.mkdir(parents=True)
    (vdir / "V001.json").write_text(
        json.dumps(
            {
                "lesson_id": "L005",
                "validation_id": "V001",
                "validation_hash": "sha256:8f72bb79e80d0f0c55148072a99515b81f086033ca35b06a08b6938e46b7ea50",
                "gate": "SUPPORTED",
            }
        ),
        encoding="utf-8",
    )
    return root


def _proposal(tmp_path: Path, hash_value: str) -> Path:
    p = tmp_path / "proposal.json"
    p.write_text(
        json.dumps(
            {
                "proposal_id": "evo-test-001",
                "proposal_schema_version": 2,
                "strategy_key": "football_1x2_bounded_loss",
                "baseline_version": "1.1.1",
                "created_at": "2026-11-08T04:00:00+00:00",
                "hypothesis": "global probability band adjustment",
                "changes": {"minimum_top_probability": "0.44"},
                "evidence": {
                    "resolved_sample_count": 669,
                    "lesson_refs": [
                        {
                            "lesson_id": "L005",
                            "validation_id": "V001",
                            "validation_hash": hash_value,
                            "expected_status": "supported",
                        }
                    ],
                },
            }
        ),
        encoding="utf-8",
    )
    return p


class TestHashBackfill:
    def test_typo_hash_backfilled_not_hash_mismatch(
        self, tmp_path: Path, registry: Path, monkeypatch, capsys
    ) -> None:
        """The exact evo-20261107-001 typo (8→9) must be corrected with WARN,
        and must NOT die at the firewall as hash_mismatch."""
        import submit_proposal as sp

        monkeypatch.setattr(sp, "LESSONS_REGISTRY_ROOT", registry)
        monkeypatch.setattr(sp, "_is_evolution_enabled", lambda: True)
        p = _proposal(
            tmp_path, "sha256:8f72bb79e80d0f0c55148072a99515b81f086033ca35b06a08b6939e46b7ea50"
        )
        result = submit_proposal(p, db_path=tmp_path / "nonexistent.db")
        assert "hash_mismatch" not in json.dumps(result)
        err = capsys.readouterr().err
        assert "WARN(#530)" in err

    def test_correct_hash_passes_silently(
        self, tmp_path: Path, registry: Path, monkeypatch, capsys
    ) -> None:
        import submit_proposal as sp

        monkeypatch.setattr(sp, "LESSONS_REGISTRY_ROOT", registry)
        monkeypatch.setattr(sp, "_is_evolution_enabled", lambda: True)
        good = "sha256:8f72bb79e80d0f0c55148072a99515b81f086033ca35b06a08b6938e46b7ea50"
        p = _proposal(tmp_path, good)
        result = submit_proposal(p, db_path=tmp_path / "nonexistent.db")
        err = capsys.readouterr().err
        assert "WARN(#530)" not in err

    def test_unknown_validation_fails_closed(
        self, tmp_path: Path, registry: Path, monkeypatch
    ) -> None:
        import submit_proposal as sp

        monkeypatch.setattr(sp, "LESSONS_REGISTRY_ROOT", registry)
        monkeypatch.setattr(sp, "_is_evolution_enabled", lambda: True)
        p = _proposal(tmp_path, "sha256:whatever")
        data = json.loads(p.read_text(encoding="utf-8"))
        data["evidence"]["lesson_refs"][0]["validation_id"] = "V999"
        p.write_text(json.dumps(data), encoding="utf-8")
        result = submit_proposal(p, db_path=tmp_path / "nonexistent.db")
        assert result["status"] == "invalid"
        assert "backfill failed" in result["message"]
