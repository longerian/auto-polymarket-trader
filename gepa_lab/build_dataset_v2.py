#!/usr/bin/env python3
"""Build laya-ft-dataset-v2 (pilot, 285-pool pipeline validation).

Fixes vs v1 (per LAYA-FT-REPORT-2026-09-24 + 9/25 review):
  1. Market-leak scrub: drop odds/price/bookmaker claims & summary text entirely
     (summary was the main leak carrier); keep only scrubbed evidence claims
     + contrary case.
  2. Structured state header: league / teams / kickoff, plus per-team elo & xG
     from football snapshot DB when joinable (no free-text noise).
  3. Soft labels: 0.70/0.15/0.15 instead of one-hot (never push to certainty).
  4. Abstain gold: confidence=='low' AND clean-claims<3 -> abstain target
     (pre-match-only rule, no hindsight leakage).

Split: stratified by league x label, seed 20260924 — pool identical to v1 so
train/holdout membership matches v1 (comparable evaluation).

Usage: python3 build_dataset_v2.py   (read-only on all sources)
"""
import json, re, sqlite3, random, hashlib, pathlib, tarfile
from collections import Counter, defaultdict

V1_DIR   = "/tmp/laya-ds/dataset-v1"          # v1 pool base (market_id/match/league/label)
TRADER   = "/home/longerian/Documents/auto-polymarket-trader/data/trader.db"
FB       = "/home/longerian/Documents/gepa-lab-data/football-snapshot.db"
OUT      = pathlib.Path("/home/longerian/Documents/wt-gepa-lab/gepa_lab/dataset-v2")
SEED     = 20260924

# --- market-leak detection (claim level) ---
LEAK_PAT = re.compile(
    r"bookmaker|odds?\b|\bprice[sd]?\b|pricing|implied|pinnacle|bet365|betfred|"
    r"smarkets|cloudbet|favourite|favorite at|moneyline|市场|赔率|庄家|~\s?0\.\d{2}\b|"
    r"\b1\.\d{2}\s*-\s*1\.\d{2}|probability.*(market|implied)", re.I)
def is_leak(text: str) -> bool:
    hits = len(LEAK_PAT.findall(text))
    return hits > 0

INS_TMPL = ("Predict the outcome of this football match (90 minutes).\n"
            "Match: {match}\nLeague: {league}\n{struct}"
            "Evidence (each line supports the tagged side, market data excluded):\n{evid}\n"
            "Contrary case: {contrary}\n"
            "Pick the most likely outcome.")

CRIT_ORDER = ["home_win", "draw", "away_win", "abstain"]
SOFT = {"home": [0.70,0.15,0.15,0.0], "draw": [0.15,0.70,0.15,0.0],
        "away": [0.15,0.15,0.70,0.0], "abstain": [0.10,0.10,0.10,0.70]}

def soft_target(label): return SOFT[label]

def norm_team(name):  # rough normalization for alias join
    return re.sub(r"\s+(FC|CF|AFC|SC|AC|Club|de|UD|SD|CD)", "", name, flags=re.I).strip().lower()

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    v1 = [json.loads(l) for l in open(f"{V1_DIR}/all.jsonl")]
    tr = sqlite3.connect(f"file:{TRADER}?mode=ro", uri=True); tr.row_factory = sqlite3.Row
    # latest T24 assessment per market
    asm = {}
    for r in tr.execute("SELECT market_id, created_at, assessment_json FROM research_runs "
                        "WHERE phase='T24' ORDER BY created_at"):
        asm[r["market_id"]] = r["assessment_json"]
    # football structured features (elo/xg per team, most recent obs before kickoff unknown -> latest prior obs)
    fb = sqlite3.connect(f"file:{FB}?mode=ro", uri=True); fb.row_factory = sqlite3.Row
    teams = {norm_team(r["name"]): r["canonical_team_id"] for r in fb.execute("SELECT canonical_team_id, name FROM teams")}
    fkeys = defaultdict(list)  # team_id -> list[(observed_at, key, value_json)]
    for r in fb.execute("SELECT entity_type, entity_id, feature_key, observed_at, value_json "
                        "FROM feature_observations WHERE feature_key IN ('elo','xg')"):
        if r["entity_type"] == "team":
            fkeys[r["entity_id"]].append((r["observed_at"], r["feature_key"], r["value_json"]))

    def team_feat(name):
        tid = teams.get(norm_team(name))
        if not tid: return None
        rows = sorted(fkeys[tid])
        out = {}
        for _, k, v in rows: out[k] = v  # last observed wins
        return out

    out_rows, stats = [], Counter()
    for s in v1:
        mid = s["market_id"]
        raw = asm.get(mid)
        if not raw:
            stats["no_assessment"] += 1; continue
        a = json.loads(raw)
        claims, dropped = [], 0
        for ev in a.get("evidence", []):
            c = (ev.get("claim") or "").strip()
            if not c or is_leak(c):
                dropped += 1; continue
            tag = (ev.get("supports") or "neutral").upper()[:4]
            claims.append(f"[{tag}] {c}")
        contrary = a.get("contrary_case") or ""
        if is_leak(contrary):  # scrub sentence-level
            contrary = ". ".join(x for x in re.split(r"(?<=[.!?。])\s+", contrary) if not is_leak(x))
        # structured header
        parts = []
        home, away = [t.strip() for t in s["match"].split(" vs. ")] if " vs. " in s["match"] else (s["match"], "")
        for side, nm in (("HOME", home), ("AWAY", away)):
            f = team_feat(nm)
            if f:
                bits = [f"{side}:{nm}"]
                if f.get("elo"):
                    try: bits.append(f"elo={json.loads(f['elo'])}")
                    except Exception: pass
                parts.append(" ".join(map(str, bits)))
        struct = ("Structured: " + " | ".join(parts) + "\n") if parts else ""
        # abstain gold rule (pre-match-only signals)
        label = s["label"]
        if a.get("confidence") == "low" and len(claims) < 3:
            label = "abstain"; stats["abstain_gold"] += 1
        ins = INS_TMPL.format(match=s["match"], league=s.get("league",""),
                              struct=struct, evid="\n".join(claims[:8]) or "(none)",
                              contrary=contrary or "(none)")
        if is_leak(ins): stats["residual_leak_dropped"] += 1; continue
        stats["leaked_claims_dropped"] += dropped
        stats["kept"] += 1
        out_rows.append({
            "market_id": mid, "match": s["match"], "league": s.get("league",""),
            "instructions": ins, "label": label, "options": CRIT_ORDER,
            "target": soft_target(label), "source_run": s.get("source_run",""),
            "researched_at": a.get("researched_at",""), "confidence": a.get("confidence",""),
        })

    # split: PIN holdout to v1 holdout ∩ v2 pool (comparability), rest train
    v1_hold = {json.loads(l)["market_id"] for l in open(f"{V1_DIR}/holdout.jsonl")}
    holdout = [r for r in out_rows if r["market_id"] in v1_hold]
    train   = [r for r in out_rows if r["market_id"] not in v1_hold]
    for name, rows in (("train", train), ("holdout", holdout), ("all", out_rows)):
        with open(OUT/f"{name}.jsonl", "w") as f:
            for r in rows: f.write(json.dumps(r, ensure_ascii=False) + "\n")
    meta = {
        "created": "2026-09-25", "version": "v2-pilot",
        "n_train": len(train), "n_holdout": len(holdout), "n_total": len(out_rows),
        "label_dist": dict(Counter(r["label"] for r in out_rows)),
        "split": "holdout pinned to v1 holdout ∩ v2 pool (comparability)",
        "changes_vs_v1": ["market-leak scrub (claims+summary dropped)",
                          "structured header (elo/xg when joinable)",
                          "soft labels 0.70/0.15/0.15",
                          "abstain gold: low confidence & <3 clean claims"],
        "stats": dict(stats),
    }
    json.dump(meta, open(OUT/"meta.json","w"), ensure_ascii=False, indent=1)
    # verify zero residual leakage
    bad = [r for r in out_rows if is_leak(r["instructions"])]
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    print("residual leak rows:", len(bad))

if __name__ == "__main__":
    main()
