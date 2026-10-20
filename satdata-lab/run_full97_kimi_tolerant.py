#!/usr/bin/env python3
"""satdata-lab full-97 B-kimi run: golden-set cohort with A baseline minus the
20 pilot-kimi matches -> 77 remaining, market-blind PIT prompts (byte-spec
identical to pilot render_prompt), Kimi predictions with per-match checkpoint
files under runs/satdata-lab/<RUN_ID>/predictions/<mid>.json.

Market-blind contract: no odds/prices/results fetched; PIT snapshot data only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
APOL = REPO.parent / "auto-polymarket-trader"
OUT = REPO / "satdata-lab/outputs"
RUNS = REPO / "runs/satdata-lab"
PILOT_KIMI = RUNS / "pilot-kimi-20261016T112900Z"

sys.path.insert(0, str(REPO / "satdata-lab"))
from inject_template import render_prompt  # noqa: E402

BASE = os.environ.get("KIMI_BASE_URL", "https://api.kimi.com/coding")
DEFAULT_MODEL = "kimi-for-coding"
ANSWER_RE = re.compile(
    r"home[^01\d]{0,3}(0?\.\d+)\D{0,20}?draw[^01\d]{0,3}(0?\.\d+)\D{0,20}?away[^01\d]{0,3}(0?\.\d+)",
    re.I | re.S,
)


def load_baseline(golden: list[dict]) -> list[dict]:
    led = sqlite3.connect(APOL / "data/strategy-v2/ledgers.db")
    led.row_factory = sqlite3.Row
    by_mid = {r["market_id"]: r for r in led.execute(
        "SELECT market_id, p_raw, q_mid, outcome, settled_at "
        "FROM forecast_ledger WHERE settled_at IS NOT NULL")}
    out = []
    for rec in golden:
        b = by_mid.get(rec["market_id"])
        if not b:
            continue
        out.append({
            **rec,
            "a_p_raw": json.loads(b["p_raw"]),
            "market_q_mid": json.loads(b["q_mid"]),
        })
    return out


def call_kimi(prompt: str, model: str, max_tokens: int = 2048) -> str:
    body = json.dumps({
        "model": model,
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        f"{BASE}/v1/messages", data=body,
        headers={"x-api-key": os.environ["KIMI_API_KEY"],
                 "anthropic-version": "2023-06-01",
                 "content-type": "application/json"}, method="POST")
    for attempt in range(100):
        try:
            with urllib.request.urlopen(req, timeout=480) as resp:
                data = json.loads(resp.read())
            break
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < 99:
                wait = 1200 if attempt >= 1 else 120
                print(f"HTTP {e.code}, retry {attempt+1} in {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise
    return "".join(p.get("text", "") for p in data.get("content", []) if p.get("type") == "text")


def parse_probs(text: str):
    m = ANSWER_RE.search(text)
    if not m:
        return None
    h, d, a = (float(x) for x in m.groups())
    if abs(h + d + a - 1.0) > 0.06 or min(h, d, a) < 0:
        return None
    return {"home": h, "draw": d, "away": a}


def confidence_of(p: dict[str, float]) -> str:
    mx = max(p.values())
    if mx >= 0.60:
        return "high"
    if mx >= 0.45:
        return "medium"
    return "low"


def evidence_of(text: str) -> str:
    # strip the final JSON line, take the reasoning tail (most concise summary
    # is usually right before the JSON)
    body = re.sub(r"\{[^{}]*\}\s*$", "", text.strip())
    lines = [l.strip() for l in body.splitlines() if l.strip()]
    take = lines[-6:]
    s = " ".join(take)
    return (s[:400] + "…") if len(s) > 400 else s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default=None)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--batch", type=int, default=10, help="matches per flush/print checkpoint")
    ap.add_argument("--max", type=int, default=0, help="0 = all remaining")
    args = ap.parse_args()

    run_id = args.run_id or datetime.now(timezone.utc).strftime("full97-%Y%m%dT%H%M%SZ")
    run_dir = RUNS / run_id
    pred_dir = run_dir / "predictions"
    pred_dir.mkdir(parents=True, exist_ok=True)

    pilot_mids = set()
    for f in PILOT_KIMI.glob("predictions/*.json"):
        pilot_mids.add(f.stem)

    golden = json.loads((OUT / "golden_set.json").read_text())
    cohort = load_baseline(golden)
    remaining = [r for r in cohort if r["market_id"] not in pilot_mids]
    # skip already-done (resume support)
    _mfp = run_dir / "manifest.json"
    _sk = set(json.loads(_mfp.read_text()).get("skipped_unparseable", [])) if _mfp.exists() else set()
    todo = [r for r in remaining if r["market_id"] not in _sk and not (pred_dir / f"{r['market_id']}.json").exists()]
    if args.max:
        todo = todo[:args.max]

    manifest_path = run_dir / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
    else:
        manifest = {
            "run_id": run_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "type": "B-kimi full-97 expansion (remaining 77 = 97 baseline cohort - 20 pilot-kimi)",
            "pilot_run": str(PILOT_KIMI.relative_to(REPO)),
            "b_group_model": f"kimi/{args.model} (same family as A-group)",
            "contract": "market-blind; no odds/price lookup; no result lookup; PIT snapshot only",
            "cohort_with_a_baseline": len(cohort),
            "pilot_completed": len(pilot_mids),
            "remaining": len(remaining),
            "records": [],
        }

    recs_by_mid = {r["market_id"]: r for r in manifest["records"]}
    prompt_dir = run_dir / "prompts"
    prompt_dir.mkdir(exist_ok=True)

    quota_error = None
    skipped = manifest.get("skipped_unparseable", [])
    done = 0
    for i, rec in enumerate(todo, 1):
        mid = rec["market_id"]
        snap = json.loads((OUT / "pit_snapshots" / f"{mid}.json").read_text())
        prompt = render_prompt(snap)
        (prompt_dir / f"{mid}.prompt.txt").write_text(prompt)
        try:
            text = call_kimi(prompt, args.model)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            if e.code == 403 and "usage limit" in detail:
                quota_error = detail
                break
            raise
        probs = parse_probs(text)
        tries = 0
        while probs is None and tries < 2:
            tries += 1
            text = call_kimi(prompt + "\n\nAnswer STRICTLY as:\n{\"home\": 0.xx, \"draw\": 0.xx, \"away\": 0.xx} (sum=1.00)", args.model)
            probs = parse_probs(text)
        if probs is None:
            print(f"SKIP {mid}: unparseable after retries", flush=True)
            skipped.append(mid)
            continue
        pred = {
            "market_id": mid,
            "model": f"kimi/{args.model}",
            "forecast_probabilities": probs,
            "confidence": confidence_of(probs),
            "evidence": evidence_of(text),
            "veto_reasons": [],
        }
        (pred_dir / f"{mid}.json").write_text(json.dumps(pred, ensure_ascii=False, indent=1))
        recs_by_mid[mid] = {
            "market_id": mid, "league": rec["league"],
            "match": f"{rec['home_market_name']} vs {rec['away_market_name']}",
            "kickoff_at": rec["kickoff_at"], "outcome": rec["winning_outcome"],
            "a_p_raw": rec["a_p_raw"], "market_q_mid": rec["market_q_mid"],
        }
        done += 1
        if done % args.batch == 0 or i == len(todo):
            manifest["records"] = list(recs_by_mid.values())
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
            print(f"[{done}/{len(todo)}] flushed; last={mid} {probs}", flush=True)
        time.sleep(1.0)

    manifest["records"] = list(recs_by_mid.values())
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1))
    total_preds = len(list(pred_dir.glob("*.json")))
    manifest["skipped_unparseable"] = skipped
    print(f"run {run_id}: {total_preds}/{len(remaining)} predictions on disk; skipped={skipped}")
    if quota_error:
        (run_dir / "quota_interruption.json").write_text(json.dumps(
            {"completed_matches": total_preds, "total_matches": len(remaining),
             "http_status": 403, "error": quota_error[:1000],
             "recorded_at": datetime.now(timezone.utc).isoformat()},
            ensure_ascii=False, indent=1))
        print("QUOTA INTERRUPTED", file=sys.stderr)


if __name__ == "__main__":
    main()
