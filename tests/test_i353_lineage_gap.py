"""Issue #353: proposal lineage gap — fail-cited pre-shadow gate + backfill.

Regression coverage for the evo-20261001-001 incident: a proposal whose
cited lessons never landed in the lineage created shadow v1.3.0 with a
LineError only surfacing as a post-hoc warning.

1. proposal WITH typed lesson_refs → pre-shadow lineage gate passes and
   the cited-lessons record is written BEFORE the shadow exists;
2. proposal with NO typed refs (or schema v1) → fail-closed: blocked
   before shadow creation, exit non-zero, no lineage dangling writes;
3. the backfill script is idempotent (replay writes nothing new).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from trader.lessons.lineage import LineageStore

NOW = "2026-10-02T00:00:00+00:00"
CUTOFF = "2026-01-01T00:00:00+00:00"

# hermetic supported-lesson registry, mirroring the #216 final-review
# producer-contract fixtures
sys.path.insert(0, str(Path(__file__).resolve().parent / "lessons"))
from test_final_review_regressions import (  # noqa: E402
    _supported_rate_registry,
    _typed_ref,
)


@pytest.fixture
def firewall_env(tmp_path: Path, monkeypatch):
    """Wire submit_proposal at a tmp registry + enabled sentinel."""
    from conftest import write_sanitized_config

    from scripts import submit_proposal as sp_mod

    registry, _ = _supported_rate_registry(tmp_path / "registry-root")
    sentinel = tmp_path / "data" / "evolution" / ".enabled"
    sentinel.parent.mkdir(parents=True, exist_ok=True)
    sentinel.touch()
    monkeypatch.setattr(sp_mod, "ENABLED_SENTINEL", sentinel)
    monkeypatch.setattr(sp_mod, "LESSONS_REGISTRY_ROOT", registry.root)
    monkeypatch.setattr(
        sp_mod, "_authoritative_resolved_count", lambda *a, **k: 100
    )
    monkeypatch.setattr(
        sp_mod, "_authoritative_league_samples", lambda *a, **k: None
    )
    config_path = tmp_path / "config.toml"
    write_sanitized_config(config_path)
    return registry, tmp_path, config_path


def _proposal_payload(ref: dict | None) -> dict:
    evidence = {
        "resolved_sample_count": 100,
        "references": [],
    }
    if ref is not None:
        evidence["lesson_refs"] = [ref]
    # NB: the no-ref variant deliberately mirrors the real
    # evo-20261001-001 narrative (free-text "lessons #2/#8/#12" —
    # NOT an unambiguous authority signal, so the budget free-text
    # guard does not catch it; only the #353 lineage gate does).
    hypothesis = (
        "raise minimum_top_probability citing validated lesson"
        if ref is not None
        else "filters the ambiguous near-coinflip band "
        "(lessons #2/#8/#12)"
    )
    return {
        "proposal_schema_version": 2 if ref is not None else 1,
        "proposal_id": "evo-i353-test-001",
        "strategy_key": "football_1x2_bounded_loss",
        "base_version": "1.1.1",
        "hypothesis": hypothesis,
        "falsification": "30 paired samples showing regression > 5pp",
        "changes": {"minimum_top_probability": "0.50"},
        "evidence": evidence,
        "created_at": NOW,
        "source": "i353-test",
    }


class TestLineageGate:
    def test_proposal_with_refs_passes_and_records_lineage(
        self, firewall_env
    ) -> None:
        """① typed refs → gate passes; citation record exists pre-shadow."""
        registry, tmp_path, config_path = firewall_env
        from scripts.submit_proposal import submit_proposal

        ref_obj = _typed_ref(registry, "L500")
        ref = {
            "lesson_id": ref_obj.lesson_id,
            "validation_id": ref_obj.validation_id,
            "validation_hash": ref_obj.validation_hash,
            "expected_status": "supported",
        }
        proposal_path = tmp_path / "proposal.json"
        proposal_path.write_text(json.dumps(_proposal_payload(ref)))

        result = submit_proposal(
            proposal_path,
            config_path=config_path,
            dry_run=True,
            receipts_dir=tmp_path / "receipts",
            lock_dir=tmp_path / "lock",
            tracker_dir=tmp_path / "tracker",
        )
        assert result["status"] == "created", result
        # the cited-lessons record landed in the lineage store
        citations = [
            r for r in LineageStore(registry.root).all_records()
            if r["record_type"] == "proposal_cited_lessons"
            and r["proposal_id"] == "evo-i353-test-001"
        ]
        assert len(citations) == 1
        assert citations[0]["lesson_refs"][0]["lesson_id"] == "L500"

    def test_proposal_without_refs_fail_closed_blocks_shadow(
        self, firewall_env
    ) -> None:
        """② no typed refs → blocked BEFORE shadow creation (exit≠0)."""
        registry, tmp_path, config_path = firewall_env
        from scripts.submit_proposal import submit_proposal

        proposal_path = tmp_path / "proposal-norefs.json"
        proposal_path.write_text(json.dumps(_proposal_payload(None)))

        result = submit_proposal(
            proposal_path,
            config_path=config_path,
            dry_run=True,
            receipts_dir=tmp_path / "receipts",
            lock_dir=tmp_path / "lock",
            tracker_dir=tmp_path / "tracker",
        )
        assert result["status"] == "invalid"
        assert "lineage fail-closed" in result["message"]
        assert "#353" in result["message"]
        # nothing was recorded in the lineage (no dangling writes)
        assert LineageStore(registry.root).all_records() == []

    def test_cli_exit_code_nonzero_on_lineage_gap(
        self, firewall_env
    ) -> None:
        """main() must exit non-zero when the lineage gate blocks."""
        registry, tmp_path, _ = firewall_env
        proposal_path = tmp_path / "proposal-norefs.json"
        proposal_path.write_text(json.dumps(_proposal_payload(None)))
        # subprocess isolation: sentinel + registry on disk under cwd
        import shutil

        run_root = tmp_path / "cli-run"
        run_root.mkdir()
        (run_root / "data" / "evolution").mkdir(parents=True)
        (run_root / "data" / "evolution" / ".enabled").touch()
        shutil.copytree(
            registry.root, run_root / "data" / "lesson-registry",
            dirs_exist_ok=True,
        )
        repo = Path(__file__).resolve().parents[1]
        proc = subprocess.run(
            [
                sys.executable, str(repo / "scripts" / "submit_proposal.py"),
                "--proposal", str(proposal_path),
                "--config", str(tmp_path / "config.toml"),
                "--receipts-dir", str(tmp_path / "receipts"),
                "--lock-dir", str(tmp_path / "lock"),
                "--tracker-dir", str(tmp_path / "tracker"),
            ],
            capture_output=True, text=True, cwd=str(run_root),
        )
        assert proc.returncode != 0
        # blocked before any shadow materialization (fail-closed exit)
        assert '"status": "invalid"' in proc.stdout
        assert '"shadow_version": null' in proc.stdout


class TestBackfillIdempotent:
    def test_backfill_script_idempotent(self, tmp_path: Path) -> None:
        """③ backfill replay writes nothing new (byte-identical store)."""
        root = tmp_path / "registry"
        run = lambda: subprocess.run(
            [
                sys.executable, "scripts/backfill_lineage_citations.py",
                "--proposal-id", "evo-20261001-001",
                "--registry-root", str(root),
            ],
            capture_output=True, text=True,
            cwd=str(Path(__file__).parents[1]),
        )
        first = run()
        assert first.returncode == 0, first.stderr
        snapshot = (root / "lineage.jsonl").read_text(encoding="utf-8")
        second = run()
        assert second.returncode == 0, second.stderr
        assert (root / "lineage.jsonl").read_text(
            encoding="utf-8") == snapshot
        # read-only verify passes on the backfilled chain
        verify = subprocess.run(
            [
                sys.executable, "scripts/backfill_lineage_citations.py",
                "--proposal-id", "evo-20261001-001",
                "--registry-root", str(root),
                "--verify",
            ],
            capture_output=True, text=True,
            cwd=str(Path(__file__).parents[1]),
        )
        assert verify.returncode == 0, verify.stdout + verify.stderr
        assert "VERIFY: PASS" in verify.stdout
        # observational citation shape recorded
        records = LineageStore(root).all_records()
        citation = next(
            r for r in records
            if r["record_type"] == "proposal_cited_lessons"
        )
        assert len(citation["lesson_refs"]) == 3
        assert all(
            ref["citation_kind"] == "observational"
            and ref["source_hash"].startswith("sha256:")
            for ref in citation["lesson_refs"]
        )


class TestObservationalRefs:
    def test_lineage_accepts_observational_refs(self, tmp_path: Path):
        """Backfill shape: observational refs satisfy record_proposal and
        unblock record_experiment (the evo-20261001-001 chain)."""
        store = LineageStore(tmp_path)
        refs = [
            {
                "lesson_id": "lessons-learned#2",
                "citation_kind": "observational",
                "source": "memory/patterns/lessons-learned.md#section-2",
                "source_hash": "sha256:" + "a" * 64,
            }
        ]
        store.record_proposal("evo-obs-001", lesson_refs=refs, at=NOW)
        store.record_experiment(
            "evo-obs-001", experiment_id="exp-obs-1", at=NOW
        )
        chain = store.lineage_for_lesson("lessons-learned#2")
        assert chain["distinct_validated_refs"] == 1
        assert chain["cited_by_proposals"][0]["experiments"][0][
            "experiment_id"
        ] == "exp-obs-1"

    def test_incomplete_observational_ref_rejected(self, tmp_path: Path):
        store = LineageStore(tmp_path)
        with pytest.raises(Exception, match="incomplete lesson ref"):
            store.record_proposal(
                "evo-obs-002",
                lesson_refs=[{
                    "lesson_id": "lessons-learned#8",
                    "citation_kind": "observational",
                    "source": "memory/patterns/lessons-learned.md#section-8",
                    # source_hash missing
                }],
                at=NOW,
            )
