"""Issue #250: deterministic hindsight-attribution audit contract.

The ``audit-90-step2-hindsight`` cron must never eyeball field names
again (2026-09-16 23:05 misjudgement: checked ``published_at`` instead
of the contracted ``post_match_published_at`` and falsely reported
missing timestamps on a perfectly valid promoted artifact). These tests
pin the fail-closed contract of
``scripts/audit_hindsight_attributions.py``:

- promoted/ is the valid-only zone: one invalid file => audit reports
  failure (non-zero semantic ``promoted_zone_clean=False``) and the
  failure reason is the validator's own message;
- a fully valid promoted zone audits clean;
- staging files are validated too, with per-file pass/fail reasons,
  but staging failures do NOT fail the audit (staging is the gate's
  holding pen, failures there are expected).
"""

import importlib.util
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

SCRIPT = PROJECT_ROOT / "scripts" / "audit_hindsight_attributions.py"

spec = importlib.util.spec_from_file_location("audit_hindsight_attributions", SCRIPT)
mod = importlib.util.module_from_spec(spec)
sys.modules["audit_hindsight_attributions"] = mod
spec.loader.exec_module(mod)


VALID_ATTRIBUTION = {
    "market_id": "1111111",
    "task_id": "2026-09-16-hindsight-1111111-a1",
    "attribution_class": "match_variance",
    "attribution_rationale": "variance dominated; no gap",
    "missing_signal_candidates": [],
    "post_match_evidence": [
        {
            "post_match_claim": "claim text",
            "post_match_source_url": "https://example.com/match",
            "post_match_source_name": "Example Media",
            "post_match_source_type": "professional_media",
            "post_match_published_at": "2026-09-16T20:00:00+00:00",
            "reliability_note": "consistent across sources",
        }
    ],
}

# Same shape but missing reliability_note => must be rejected by the
# deterministic validator (the exact staging failure observed 9/16).
INVALID_ATTRIBUTION = json.loads(json.dumps(VALID_ATTRIBUTION))
INVALID_ATTRIBUTION["market_id"] = "2222222"
INVALID_ATTRIBUTION["task_id"] = "2026-09-16-hindsight-2222222-a1"
del INVALID_ATTRIBUTION["post_match_evidence"][0]["reliability_note"]


def _write(root: Path, zone: str, market_id: str, payload: dict) -> None:
    zone_dir = root / "data" / "hindsight-gaps" / zone
    zone_dir.mkdir(parents=True, exist_ok=True)
    (zone_dir / f"{market_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )


def test_promoted_zone_corruption_fails_closed(tmp_path):
    _write(tmp_path, "attributions", "1111111", VALID_ATTRIBUTION)
    _write(tmp_path, "attributions", "2222222", INVALID_ATTRIBUTION)

    report = mod.audit(tmp_path / "data")

    assert report["promoted_total"] == 2
    assert report["promoted_pass"] == 1
    assert report["promoted_zone_clean"] is False
    assert len(report["promoted_failures"]) == 1
    failure = report["promoted_failures"][0]
    assert failure["market_id"] == "2222222"
    assert "reliability_note" in failure["reason"]


def test_clean_promoted_zone_and_staging_reasons(tmp_path):
    _write(tmp_path, "attributions", "1111111", VALID_ATTRIBUTION)
    _write(tmp_path, ".staging", "2222222", INVALID_ATTRIBUTION)

    report = mod.audit(tmp_path / "data")

    assert report["promoted_zone_clean"] is True
    assert report["promoted_failures"] == []
    assert report["attribution_class_distribution"] == {
        "match_variance": 1
    }
    staging = {item["market_id"]: item for item in report["staging"]}
    assert staging["2222222"]["status"] == "fail"
    assert "reliability_note" in staging["2222222"]["reason"]


def test_valid_artifact_with_contracted_timestamp_passes(tmp_path):
    # Anti-regression for the 9/16 misjudgement: a contracted
    # ``post_match_published_at`` (NOT bare ``published_at``) must audit
    # clean — the exact case the eyeball audit falsely flagged.
    _write(tmp_path, "attributions", "1111111", VALID_ATTRIBUTION)

    report = mod.audit(tmp_path / "data")

    assert report["promoted_zone_clean"] is True
    assert report["promoted_pass"] == 1
