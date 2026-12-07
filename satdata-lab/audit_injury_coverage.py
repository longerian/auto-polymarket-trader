#!/usr/bin/env python3
"""Coverage audit (#422 route C): for each golden-92 match, find T-24 staging
evidence files whose content mentions both teams AND injury/suspension info.

Match key: case-insensitive substring of distinctive team-name tokens taken
from the manifest `match` field ("TeamA vs TeamB").
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO.parent / "auto-polymarket-trader"
STAG_GLOB = "runs/*/research*/.staging/*[0-9]*.json"
INJ = re.compile(r"injur|suspension|suspend|suspend|doubtful|out for|sideline", re.I)

STOP = {"fc", "cf", "sc", "ac", "as", "ss", "ssc", "club", "de", "real", "united",
        "city", "town", "athletic", "sporting", " calcio", "afc", "bk", "if", "sv",
        "vfl", "vfb", "tsv", "sv", "ogc", "rc", "stade", "us", "us", "1", "04", "07",
        "1899", "borussia", "bayer", "juventus"}


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


def tokens(name: str) -> list[str]:
    return [t for t in re.split(r"[^A-Za-z0-9]+", name)
            if len(t) >= 4 and t.lower() not in STOP]


def main():
    # golden 92 records (A-baseline cohort): pilot 20 + full72 merged
    pilot_man = json.loads((REPO / "runs/satdata-lab/pilot-20261016T074409Z/manifest.json").read_text())
    full_man = json.loads((REPO / "runs/satdata-lab/full97-20261019T131751Z/manifest.json").read_text())
    old_man = json.loads((REPO / "runs/satdata-lab/full97-kimi-20261016T113800Z/manifest.json").read_text())
    old_by_id = {r["market_id"]: r for r in old_man["records"]}
    new_by_id = {r["market_id"]: r for r in full_man["records"]}
    merged = [new_by_id.get(mid) or old_by_id[mid]
              for mid in (new_by_id.keys() | old_by_id.keys())]
    records = pilot_man["records"] + merged
    assert len(records) == 92

    # load staging files once
    files = []
    for f in sorted(RUNS.glob(STAG_GLOB)):
        try:
            txt = f.read_text()
            j = json.loads(txt)
        except Exception:
            try:
                txt = f.read_text()
            except Exception:
                continue
            j = None
        files.append((f, slug(txt), txt))

    out, cov = [], 0
    for rec in records:
        home, away = rec["match"].split(" vs ")
        ht, at = tokens(home), tokens(away)
        hkey, akey = slug(home), slug(away)
        hits_team, hits_inj = [], []
        for f, stxt, txt in files:
            has_team = (hkey[:10] in stxt or any(slug(t) in stxt for t in ht)) and \
                       (akey[:10] in stxt or any(slug(t) in stxt for t in at))
            if has_team:
                hits_team.append(f)
                if INJ.search(txt):
                    hits_inj.append(f)
        if hits_inj:
            cov += 1
        out.append({"market_id": rec["market_id"], "match": rec["match"],
                    "kickoff": rec["kickoff_at"],
                    "evidence_files_team": len(hits_team),
                    "evidence_files_injury": len(hits_inj),
                    "injury_files": [str(f.relative_to(RUNS)) for f in hits_inj[:6]]})

    res = {"n": len(records), "covered_team": sum(1 for r in out if r["evidence_files_team"]),
           "covered_injury": cov}
    (REPO / "satdata-lab/outputs/injury_coverage_audit.json").write_text(
        json.dumps({"summary": res, "matches": out}, ensure_ascii=False, indent=1))
    print(json.dumps(res))
    no_inj = [r["match"] for r in out if not r["evidence_files_injury"]]
    print("no-injury-evidence:", len(no_inj))
    for m in no_inj[:15]:
        print(" -", m)


if __name__ == "__main__":
    main()
