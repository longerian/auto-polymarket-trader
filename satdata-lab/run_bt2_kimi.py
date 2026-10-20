#!/usr/bin/env python3
"""B+T2 arm (#422): rerun the full-92 Kimi cohort with structured injury/suspension
team news injected into the prompt (from Discord archive extraction, pre-kickoff PIT).

Design:
- Byte-identical prompt to B-arm except the TEAM NEWS section, which is filled with
  structured records from outputs/discord_injury_structured/{mid}.json (empty →
  same "unavailable" line as B arm).
- Market-blind contract unchanged; resume-safe (skips markets already on disk).
- Predictions -> runs/satdata-lab/bt2-<ts>/predictions/<mid>.json
"""
from __future__ import annotations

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
OUT = REPO / "satdata-lab/outputs"
SNAP_DIR = OUT / "pit_snapshots"
INJ_DIR = OUT / "discord_injury_structured"
PILOT_MAN = RUNS / "pilot-20261016T074409Z/manifest.json"
NEW_MAN = RUNS / "full97-20261019T131751Z/manifest.json"
OLD_MAN = RUNS / "full97-kimi-20261016T113800Z/manifest.json"

sys.path.insert(0, str(REPO / "satdata-lab"))
from inject_template import render_prompt, fmt_recent, fmt_standing, fmt_h2h, fmt_table_window  # noqa: E402

BASE = os.environ.get("KIMI_BASE_URL", "https://api.kimi.com/coding")
MODEL = "kimi-for-coding"
ANSWER_RE = re.compile(
    r"home[^01\d]{0,3}(0?\.\d+)\D{0,20}?draw[^01\d]{0,3}(0?\.\d+)\D{0,20}?away[^01\d]{0,3}(0?\.\d+)",
    re.I | re.S,
)

TYPE_ZH = {"injury": "伤缺", "suspension": "停赛", "doubt": "出战存疑", "returning": "预计复出/回归", "rest": "轮休"}


def team_news_block(mid: str, snap: dict) -> str:
    f = INJ_DIR / f"{mid}.json"
    if not f.exists():
        return None
    d = json.loads(f.read_text())
    recs = d.get("records") or []
    if not recs:
        return None
    h, a = snap["home"]["name"], snap["away"]["name"]
    by_team: dict[str, list] = {h: [], a: [], "?": []}
    for r in recs:
        if r.get("pit_class") not in ("t24", "t2"):
            continue
        side = r.get("side")
        team = h if side == "home" else a if side == "away" else "?"
        t = TYPE_ZH.get(r.get("type"), r.get("type", "?"))
        note = " [T-24后新增]" if "new_since_t24" in (r.get("detail") or "") else ""
        by_team[team].append(f"{r['player']}（{t}{note}）")
    lines = []
    for team in (h, a, "?"):
        if by_team[team]:
            label = team if team != "?" else "归属不明"
            lines.append(f"  {label}: " + "、".join(by_team[team]))
    return "\n".join(lines) if lines else None


def render_prompt_bt2(snap: dict, mid: str) -> str:
    base = render_prompt(snap)
    news = team_news_block(mid, snap)
    if news is None:
        return base  # no data -> keep B-arm wording verbatim
    old = """=== TEAM NEWS ===
Injuries/suspensions: unavailable (no reliable pre-match source retained for this match)
Expected lineups: unavailable"""
    new = f"""=== TEAM NEWS (pre-match injury/suspension report, as known before kickoff) ===
{news}
Expected lineups: unavailable"""
    assert old in base, "team news anchor not found"
    return base.replace(old, new)


def call_kimi(prompt: str) -> str:
    body = json.dumps({"model": MODEL, "max_tokens": 2048,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(
        f"{BASE}/v1/messages", data=body,
        headers={"x-api-key": os.environ["KIMI_API_KEY"],
                 "anthropic-version": "2023-06-01",
                 "content-type": "application/json"}, method="POST")
    for attempt in range(100):
        try:
            with urllib.request.urlopen(req, timeout=480) as resp:
                data = json.loads(resp.read())
            return "".join(b.get("text", "") for b in data.get("content", []))
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < 99:
                wait = 1200 if attempt >= 1 else 120
                print(f"HTTP {e.code}, retry {attempt+1} in {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise


def main():
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = RUNS / f"bt2-{ts}"
    pdir = run_dir / "predictions"
    pdir.mkdir(parents=True, exist_ok=True)

    # reuse same cohort + prompts as B-arm runs
    jobs = []  # (mid, prompt_path or inline)
    pilot_man = json.loads(PILOT_MAN.read_text())
    for rec in pilot_man["records"]:
        jobs.append((rec["market_id"], RUNS / "pilot-kimi-20261016T112900Z/prompts" / f"{rec['market_id']}.prompt.txt"))
    for man in (NEW_MAN, OLD_MAN):
        m = json.loads(man.read_text())
        for rec in m["records"]:
            mid = rec["market_id"]
            p = NEW_MAN.parent / NEW_MAN.name / "prompts" / f"{mid}.prompt.txt"
            p2 = OLD_MAN.parent / OLD_MAN.name / "prompts" / f"{mid}.prompt.txt"
            if mid not in [j[0] for j in jobs]:
                jobs.append((mid, p if p.exists() else p2))

    done = 0
    for mid, prompt_path in jobs:
        out_f = pdir / f"{mid}.json"
        if out_f.exists():
            done += 1
            continue
        snap = json.loads((SNAP_DIR / f"{mid}.json").read_text())
        prompt = render_prompt_bt2(snap, mid)
        (run_dir / "prompts").mkdir(exist_ok=True)
        (run_dir / "prompts" / f"{mid}.prompt.txt").write_text(prompt)
        try:
            ans = call_kimi(prompt)
        except Exception as e:
            print(f"[{mid}] FAILED: {e}", flush=True)
            continue
        m = ANSWER_RE.search(ans)
        if not m:
            print(f"[{mid}] NO PARSE: {ans[:120]!r}", flush=True)
            continue
        p = {"home": float(m.group(1)), "draw": float(m.group(2)), "away": float(m.group(3))}
        s = sum(p.values())
        p = {k: round(v / s, 4) for k, v in p.items()}
        out_f.write_text(json.dumps({
            "market_id": mid, "arm": "b_t2", "model": MODEL,
            "forecast_probabilities": p, "created_at": datetime.now(timezone.utc).isoformat(),
        }, ensure_ascii=False, indent=1))
        done += 1
        print(f"[{done}/{len(jobs)}] {mid} {p}", flush=True)
    print(f"run {run_dir.name}: done {done}/{len(jobs)}", flush=True)


if __name__ == "__main__":
    main()
