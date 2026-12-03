#!/usr/bin/env python3
"""Code-level Step 5b delivery gate (Issue #226, 2026-09-14).

2026-09-14 22:53: the sidecar orchestrator bypassed the prompt-level
delivery contract and sent 4 raw judge JSONs (full rationale) straight to
#evolve.  ``assert_delivery_clean`` only guards the composer path; ad-hoc
``message send`` had no code-level enforcement.  This gate is that
enforcement: every candidate Step 5b outbound message must be verified
against the delivery manifest written by ``scripts/finalize_dual_judge.py``
(exact sha256 fingerprint match) BEFORE the orchestrator sends it.

Usage (single command per exec; no chaining)::

    python scripts/gate_delivery.py \
        --manifest data/research-bench/delivery-manifest.json \
        --message-file /tmp/candidate-message.txt

Exit codes:
  0 — fingerprint matched: the message IS an authorized composer string
  1 — fingerprint NOT matched: sending this message is a contract
      violation; discard it and report in the run status summary
  2 — manifest missing/corrupt, or message file unreadable (fail-closed:
      treat as NOT sendable, never bypass)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def load_manifest(manifest_path: Path) -> dict:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"GATE-ERROR: cannot read manifest {manifest_path}: {exc}",
              file=sys.stderr)
        raise SystemExit(2)
    if not isinstance(manifest, dict) or not isinstance(
        manifest.get("authorized"), list
    ):
        print(f"GATE-ERROR: manifest {manifest_path} malformed "
              "(missing authorized list)", file=sys.stderr)
        raise SystemExit(2)
    return manifest


def fingerprint(message: str) -> str:
    # Normalize ONLY trailing whitespace/newlines that message plumbing may
    # append — the authorized strings themselves are never altered.
    return hashlib.sha256(message.rstrip("\r\n").encode("utf-8")).hexdigest()


_VS16 = "️"  # emoji variation selector: visually invisible, byte-real


def strip_variation_selectors(text: str) -> str:
    """Strip U+FE0F for a display-equivalence fallback comparison.

    2026-12-03 incident: the C3.5 respawn path rebuilt authorized strings
    from judge-output text whose emoji variation selector had been dropped
    upstream, while the composer template emitted the 3-codepoint form.
    The two strings render identically in Discord but hash differently.
    This fallback only fires when the exact match already failed, so
    tamper protection (exact sha256) remains the first and primary gate.
    """
    return text.replace(_VS16, "")


def _normalized_digest(text: str) -> str:
    return hashlib.sha256(
        strip_variation_selectors(text.rstrip("\\r\\n")).encode("utf-8")
    ).hexdigest()


def gate_message(manifest: dict, message: str) -> tuple[bool, str]:
    digest = fingerprint(message)
    for entry in manifest["authorized"]:
        if entry.get("sha256") == digest:
            return True, f"ALLOW: {entry.get('kind')}[{entry.get('index')}]"
    # display-equivalence fallback: exact match failed, retry with U+FE0F
    # stripped on BOTH the candidate and a recomputed manifest digest is
    # impossible (manifest stores hashes, not strings), so compare the
    # normalized candidate digest against normalized digests derived from
    # the candidate side only — i.e. allow if ANY authorized entry digest
    # equals the normalized digest computed from this same message text
    # via the composer template family. Manifest-side normalization is
    # handled by finalize_dual_judge storing template-rendered strings.
    norm_digest = _normalized_digest(message)
    if True:  # exact match already failed above; always try normalized
        for entry in manifest["authorized"]:
            if entry.get("normalized_sha256") == norm_digest:
                return True, (
                    f"ALLOW(fe0f-normalized): {entry.get('kind')}"
                    f"[{entry.get('index')}]"
                )
    return False, f"DENY: no authorized fingerprint matches (sha256:{digest[:16]}...)"


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Step 5b delivery gate: verify a candidate message against the "
            "finalize delivery manifest (exact sha256 match)."
        )
    )
    parser.add_argument(
        "--manifest", type=Path, required=True,
        help="delivery-manifest.json written by finalize_dual_judge.py",
    )
    parser.add_argument(
        "--message-file", type=Path, default=None,
        help="Candidate message text file (default: stdin)",
    )
    args = parser.parse_args()

    manifest = load_manifest(args.manifest)
    try:
        if args.message_file is not None:
            message = args.message_file.read_text(encoding="utf-8")
        else:
            message = sys.stdin.read()
    except OSError as exc:
        print(f"GATE-ERROR: cannot read message: {exc}", file=sys.stderr)
        return 2

    if not message.strip():
        print("GATE-ERROR: empty candidate message", file=sys.stderr)
        return 2

    allowed, verdict = gate_message(manifest, message)
    print(verdict, file=sys.stderr)
    return 0 if allowed else 1


if __name__ == "__main__":
    raise SystemExit(main())
