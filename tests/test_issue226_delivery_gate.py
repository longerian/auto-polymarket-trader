"""Issue #226 supplemental fixes: code-level delivery gate + batch cap.

2026-09-14 22:53 incident: the sidecar orchestrator bypassed the
prompt-level delivery contract and sent 4 raw judge JSONs (full rationale)
straight to #evolve.  assert_delivery_clean only guards the composer path.
These tests pin the code-level gate:

1. finalize writes a delivery manifest (sha256 per authorized message)
2. scripts/gate_delivery.py ALLOWs exact composer strings, DENYs raw judge
   JSON / modified text, fail-closes on missing/corrupt manifest
3. prompt wires the gate + --max-batch 6 quota cap
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PROMPT = PROJECT_ROOT / "openclaw" / "prompts" / "daily-review-sidecar.md"

PYTHON = sys.executable


# --- manifest builder -------------------------------------------------------


def _fake_bundle() -> dict:
    return {
        "polymarket_aggregate": "Dual-Judge：processed=2 / Silver=2 / human-review=0 / errors=0",
        "evolve_silver_lines": [
            "Silver daily-001: label=adequate conf=0.8/0.75 adjudication=agreement",
            "Silver daily-002: label=thin_evidence conf=0.7/0.7 adjudication=agreement",
        ],
        "evolve_review_lines": [
            "<@1> 🧑‍⚖️ 待人工裁决 daily-003 reason=judge-disagreement",
        ],
        "evolve_error_lines": [
            "ERROR daily-004: PACKET_RELAY_DIGEST_MISMATCH (retryable)",
        ],
        "send_evolve": True,
    }


def test_build_delivery_manifest_fingerprints_every_authorized_line() -> None:
    import hashlib

    from scripts.finalize_dual_judge import build_delivery_manifest

    manifest = build_delivery_manifest(_fake_bundle())
    assert manifest["manifest_version"] == "1"
    assert manifest["send_evolve"] is True
    by_fingerprint = {e["sha256"]: e for e in manifest["authorized"]}
    assert len(by_fingerprint) == 4  # 2 silver + 1 review + 1 error
    for line in _fake_bundle()["evolve_silver_lines"]:
        digest = hashlib.sha256(line.encode("utf-8")).hexdigest()
        assert digest in by_fingerprint
        assert by_fingerprint[digest]["kind"] == "evolve_silver_lines"


def test_manifest_never_fingerprints_raw_judge_json() -> None:
    from scripts.finalize_dual_judge import build_delivery_manifest

    manifest = build_delivery_manifest(_fake_bundle())
    raw = json.dumps({"label": "adequate", "rationale": "secret reasoning" * 50})
    import hashlib

    assert hashlib.sha256(raw.encode("utf-8")).hexdigest() not in {
        e["sha256"] for e in manifest["authorized"]
    }


# --- gate CLI ---------------------------------------------------------------


def _run_gate(manifest: Path, message: str, tmp_path: Path) -> int:
    msg_file = tmp_path / "candidate.txt"
    msg_file.write_text(message, encoding="utf-8")
    proc = subprocess.run(
        [
            PYTHON,
            str(PROJECT_ROOT / "scripts" / "gate_delivery.py"),
            "--manifest",
            str(manifest),
            "--message-file",
            str(msg_file),
        ],
        capture_output=True,
        text=True,
    )
    return proc.returncode


def _write_manifest(tmp_path: Path) -> Path:
    from scripts.finalize_dual_judge import build_delivery_manifest

    manifest_path = tmp_path / "delivery-manifest.json"
    manifest_path.write_text(
        json.dumps(build_delivery_manifest(_fake_bundle())) + "\n",
        encoding="utf-8",
    )
    return manifest_path


def test_gate_allows_exact_composer_string(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    rc = _run_gate(manifest, _fake_bundle()["evolve_silver_lines"][0], tmp_path)
    assert rc == 0


def test_gate_denies_raw_judge_json(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    raw = json.dumps(
        {"label": "adequate", "rationale": "leaked reasoning", "confidence": 0.8},
        ensure_ascii=False,
    )
    assert _run_gate(manifest, raw, tmp_path) == 1


def test_gate_denies_modified_authorized_string(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    tweaked = _fake_bundle()["evolve_silver_lines"][0] + " (edited)"
    assert _run_gate(manifest, tweaked, tmp_path) == 1


def test_gate_fail_closed_on_missing_manifest(tmp_path: Path) -> None:
    rc = _run_gate(tmp_path / "nope.json", "anything", tmp_path)
    assert rc == 2


def test_gate_fail_closed_on_corrupt_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "delivery-manifest.json"
    manifest.write_text("{not json", encoding="utf-8")
    assert _run_gate(manifest, "anything", tmp_path) == 2


def test_gate_trailing_newline_is_tolerated(tmp_path: Path) -> None:
    manifest = _write_manifest(tmp_path)
    line = _fake_bundle()["evolve_review_lines"][0] + "\n"
    assert _run_gate(manifest, line, tmp_path) == 0


# --- prompt wiring ----------------------------------------------------------


def test_prompt_pins_max_batch_cap() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "--max-batch 6" in prompt
    assert "≤12 个 judge spawn" in prompt


def test_prompt_pins_delivery_gate_cli() -> None:
    prompt = PROMPT.read_text(encoding="utf-8")
    assert "scripts/gate_delivery.py" in prompt
    assert "delivery-manifest.json" in prompt
    assert "代码级投递闸门" in prompt
    assert "ALLOW" in prompt and "DENY" in prompt
    assert "deny 后不得改写重试原文" in prompt


def test_finalize_writes_manifest_flag_and_default() -> None:
    src = (PROJECT_ROOT / "scripts" / "finalize_dual_judge.py").read_text(
        encoding="utf-8"
    )
    assert "--delivery-manifest" in src
    assert "delivery-manifest.json" in src
    assert "build_delivery_manifest" in src
