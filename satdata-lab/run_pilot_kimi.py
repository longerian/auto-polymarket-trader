#!/usr/bin/env python3
"""satdata-lab pilot B-group rerun via Kimi (model alignment with A-group).

A-group (forecast_ledger T-24 research) was produced by Kimi; the original
pilot-20261016T074409Z used glm-5.2 as a documented deviation because the
Kimi coding-plan quota was exhausted. This runner re-sends the SAME 20
prompts (byte-identical, reused from the original run directory) to the
Kimi coding-plan Anthropic-compatible endpoint and scores A vs B(kimi).

Call path (same credentials as the T-24 research / OpenClaw kimi provider):
  POST {BASE}/v1/messages   (anthropic-messages)
  headers: x-api-key, anthropic-version: 2023-06-01
  model: kimi-for-coding (kimi/kimi-for-coding), fallback flag: --model k3

Quota fail-closed: a 403 permission_error (monthly usage limit) aborts the
run; completed matches are still scored and the interruption point is
persisted to quota_interruption.json.

Usage:
  python satdata-lab/run_pilot_kimi.py \
      --src runs/satdata-lab/pilot-20261016T074409Z \
      --run-id pilot-kimi-<ts>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs/satdata-lab"
BASE = os.environ.get("KIMI_BASE_URL", "https://api.kimi.com/coding")
DEFAULT_MODEL = "kimi-for-coding"
ANSWER_RE = re.compile(
    r"home[^\d]{0,40}([01]\.\d+)\s+draw[^\d]{0,40}([01]\.\d+)\s+away[^\d]{0,40}([01]\.\d+)",
    re.I | re.S,
)


def call_kimi(prompt: str, model: str, max_tokens: int = 2048) -> str:
    body = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        f"{BASE}/v1/messages",
        data=body,
        headers={
            "x-api-key": os.environ["KIMI_API_KEY"],
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=480) as resp:
        data = json.loads(resp.read())
    parts = data.get("content", [])
    return "".join(p.get("text", "") for p in parts if p.get("type") == "text")


def parse_probs(text: str) -> dict[str, float] | None:
    m = ANSWER_RE.search(text)
    if not m:
        return None
    h, d, a = (float(x) for x in m.groups())
    if abs(h + d + a - 1.0) > 0.06:
        return None
    return {"home": h, "draw": d, "away": a}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=Path, default=RUNS / "pilot-20261016T074409Z")
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    run_id = args.run_id or datetime.now(timezone.utc).strftime("pilot-kimi-%Y%m%dT%H%M%SZ")
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    manifest = json.loads((args.src / "manifest.json").read_text())
    preds: dict[str, dict] = {}
    raws: dict[str, str] = {}
    quota_error = None
    done = 0
    for i, rec in enumerate(manifest["records"], 1):
        mid = rec["market_id"]
        prompt = (args.src / f"{mid}.prompt.txt").read_text()
        (run_dir / f"{mid}.prompt.txt").write_text(prompt)  # byte-identical reuse
        try:
            text = call_kimi(prompt, args.model)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            if e.code == 403 and "usage limit" in detail:
                quota_error = detail
                break
            raise
        raws[mid] = text
        probs = parse_probs(text)
        if probs is None:
            # one deterministic retry with stricter instruction appended
            text2 = call_kimi(prompt + "\n\nAnswer STRICTLY as:\nhome=0.xx draw=0.xx away=0.xx (sum=1.00)", args.model)
            raws[mid] = text2
            probs = parse_probs(text2)
            if probs is None:
                raise RuntimeError(f"{mid}: unparseable model answer")
        preds[mid] = probs
        done = i
        print(f"[{i}/{len(manifest['records'])}] {mid} -> {probs}")
        time.sleep(1.0)

    (run_dir / "raw_answers.json").write_text(json.dumps(raws, ensure_ascii=False, indent=1))
    out = {
        "model": f"kimi/{args.model}",
        "source_run": str(args.src.relative_to(REPO)),
        "prompts": "byte-identical reuse from source run",
        "predictions": preds,
    }
    (run_dir / "predictions_b.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))

    if quota_error is not None:
        (run_dir / "quota_interruption.json").write_text(json.dumps({
            "interrupted_at_record": done,
            "completed_matches": done,
            "total_matches": len(manifest["records"]),
            "http_status": 403,
            "error": quota_error[:1000],
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }, ensure_ascii=False, indent=1))
        print(f"QUOTA INTERRUPTED after {done}/{len(manifest['records'])} matches", file=sys.stderr)

    print(f"run dir: {run_dir} (completed {done})")
    if done == len(manifest["records"]):
        print("next: python satdata-lab/score_pilot.py", run_dir)


if __name__ == "__main__":
    main()
