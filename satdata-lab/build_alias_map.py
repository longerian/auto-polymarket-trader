#!/usr/bin/env python3
"""satdata-lab step 1: entity resolution (Polymarket team name -> warehouse canonical team id).

Golden set = trader.db settled ∩ T24 research ∩ warehouse (eng.1/esp.1/ger.1/ita.1/fra.1).

Outputs (satdata-lab/outputs/):
  alias_map.json       — market_team_name -> {canonical_team_id, warehouse_name, method}
  golden_set.json      — one row per matched market (with fixture id, league, kickoff)
  alias_report.json    — match rate + unmatched list

Read-only on all source dbs.
"""
from __future__ import annotations

import difflib
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]          # wt-satdata-lab
APOL = REPO.parent / "auto-polymarket-trader"
TRADER_DB = APOL / "data/trader.db"
FOOTBALL_DB = APOL / "data/football/football.db"
OUT = REPO / "satdata-lab/outputs"

LEAGUE_TO_COMP = {
    "epl": "eng.1", "lal": "esp.1", "bun": "ger.1", "sea": "ita.1", "fl1": "fra.1",
}

STOPWORDS = {"fc", "cf", "sc", "afc", "ac", "as", "ss", "cd", "club", "de",
             "the", "fbc", "if", "sk", "sv", "nk", "vfl", "vfb", "tsv",
             "calcio", "cp", "ud", "sad", "sa", "bc", "rcd", "us", "aj",
             "sco", "ssd", "real", "city", "united", "town", "albion"}


def norm(name: str) -> list[str]:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    toks = [t for t in s.split() if t not in STOPWORDS and not t.isdigit()]
    return toks or s.split()


def tok_match(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) >= 3 and len(b) >= 3 and (a.startswith(b) or b.startswith(a)):
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def score(market_name: str, wh_name: str) -> tuple[float, float]:
    """Return (token_overlap_ratio, full_string_similarity) — higher is better."""
    mt, wt = norm(market_name), norm(wh_name)
    if not mt or not wt:
        return (0.0, 0.0)
    used = set()
    pairs = 0
    for a in mt:
        for i, b in enumerate(wt):
            if i not in used and tok_match(a, b):
                used.add(i)
                pairs += 1
                break
    ratio = pairs / max(len(mt), len(wt))
    full = difflib.SequenceMatcher(
        None, " ".join(sorted(mt)), " ".join(sorted(wt))
    ).ratio()
    return (ratio, full)


# Manual overrides (curated 2026-10-16, spot-checked against football.db teams):
# market display name -> warehouse teams.name (same competition)
MANUAL_OVERRIDES = {
    "BV Borussia 09 Dortmund": "Dortmund",
    "Stade Rennais FC 1901": "Rennes",
    "Real Racing Club": "Santander",
    "RC Strasbourg Alsace": "Strasbourg",
    "Paris Saint-Germain FC": "Paris SG",
    "Borussia Mönchengladbach": "M'gladbach",
    "Brighton & Hove Albion FC": "Brighton",
    "Rayo Vallecano de Madrid": "Vallecano",
    "RC Celta de Vigo": "Celta",
    "RC Deportivo A Coruña": "La Coruna",
    "RCD Espanyol de Barcelona": "Espanol",
    "Athletic Club": "Ath Bilbao",
    "Manchester City FC": "Man City",
    "Manchester United FC": "Man United",
    "FC Internazionale Milano": "Inter",
    "AC Milan": "Milan",
}


def parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tdb = sqlite3.connect(f"file:{TRADER_DB}?immutable=1", uri=True)
    tdb.row_factory = sqlite3.Row
    fdb = sqlite3.connect(f"file:{FOOTBALL_DB}?immutable=1", uri=True)
    fdb.row_factory = sqlite3.Row

    # --- golden candidates: settled T24 markets in warehouse leagues
    rows = tdb.execute(
        "SELECT DISTINCT k.market_id, k.league, k.title, k.starts_at, "
        "       m.winning_outcome, m.resolved_at "
        "FROM research_runs r "
        "JOIN market_resolutions m ON m.market_id = r.market_id "
        "JOIN markets k ON k.market_id = r.market_id "
        "WHERE r.phase='T24' AND k.league IN (?,?,?,?,?)",
        tuple(LEAGUE_TO_COMP),
    ).fetchall()

    # warehouse team names per competition
    teams_by_comp: dict[str, dict[str, str]] = {}  # comp -> {team_id: name}
    for f in fdb.execute(
        "SELECT DISTINCT f.competition_id, f.home_team_id, t.name "
        "FROM fixtures f JOIN teams t ON t.canonical_team_id = f.home_team_id"
    ):
        teams_by_comp.setdefault(f["competition_id"], {})[f["home_team_id"]] = f["name"]
    for f in fdb.execute(
        "SELECT DISTINCT f.competition_id, f.away_team_id, t.name "
        "FROM fixtures f JOIN teams t ON t.canonical_team_id = f.away_team_id"
    ):
        teams_by_comp.setdefault(f["competition_id"], {}).setdefault(f["away_team_id"], f["name"])

    # market snapshot gives cleanest home/away names
    snaps: dict[str, dict] = {}
    for r in tdb.execute(
        "SELECT market_id, payload_json FROM market_snapshots ORDER BY captured_at"
    ):
        try:
            p = json.loads(r["payload_json"])
            if p.get("home_team") and p.get("kickoff_at"):
                snaps[r["market_id"]] = p
        except Exception:
            pass

    alias: dict[str, dict] = {}
    golden, unmatched = [], []
    for row in rows:
        mid = row["market_id"]
        comp = LEAGUE_TO_COMP[row["league"]]
        p = snaps.get(mid)
        home = p["home_team"] if p else row["title"].split(" vs.")[0].strip()
        away = p["away_team"] if p else row["title"].split("vs.")[-1].strip()
        kickoff = parse_ts(p["kickoff_at"] if p else row["starts_at"])
        if not p:  # kickoff precision fallback from starts_at
            pass

        def resolve(name: str) -> tuple[str | None, str, str]:
            if name in MANUAL_OVERRIDES:
                target = MANUAL_OVERRIDES[name]
                for tid, tname in teams_by_comp.get(comp, {}).items():
                    if tname == target:
                        return tid, tname, "manual"
                return None, target, "manual_missing_in_comp"
            ranked = sorted(
                ((score(name, tname), tid, tname) for tid, tname in teams_by_comp.get(comp, {}).items()),
                reverse=True,
            )
            if not ranked or ranked[0][0][0] < 0.5:
                return None, "", "none"
            best = ranked[0]
            method = "exact" if best[0][0] == 1.0 else "token_fuzzy"
            if len(ranked) > 1 and ranked[1][0][0] >= 0.5:
                # ambiguity: require clear full-string separation
                if best[0][1] - ranked[1][0][1] < 0.05 and ranked[1][0][0] == best[0][0]:
                    method = "ambiguous"
            return best[1], best[2], method

        hid, hname, hm = resolve(home)
        aid, aname, am = resolve(away)
        alias[home] = {"canonical_team_id": hid, "warehouse_name": hname, "method": hm}
        alias[away] = {"canonical_team_id": aid, "warehouse_name": aname, "method": am}

        fixture = None
        if hid and aid:
            # fixture match: same comp, same home/away, kickoff within 36h
            f = fdb.execute(
                "SELECT canonical_fixture_id, kickoff_at, season FROM fixtures "
                "WHERE competition_id=? AND home_team_id=? AND away_team_id=? "
                "AND kickoff_at BETWEEN ? AND ? LIMIT 1",
                (comp, hid, aid,
                 (kickoff - timedelta(hours=36)).isoformat(), (kickoff + timedelta(hours=36)).isoformat()),
            ).fetchone()
            fixture = dict(f) if f else None
        rec = {
            "market_id": mid, "league": row["league"], "competition_id": comp,
            "home_market_name": home, "away_market_name": away,
            "home_team_id": hid, "away_team_id": aid,
            "kickoff_at": kickoff.isoformat(), "winning_outcome": row["winning_outcome"],
            "fixture": fixture["canonical_fixture_id"] if fixture else None,
            "season": fixture["season"] if fixture else None,
        }
        (golden if fixture else unmatched).append(rec)

    matched_names = sum(1 for v in alias.values() if v["canonical_team_id"])
    report = {
        "settled_t24_top5_markets": len(rows),
        "distinct_team_names": len(alias),
        "team_names_matched": matched_names,
        "team_match_rate": round(matched_names / len(alias), 4),
        "fixtures_matched": len(golden),
        "fixture_match_rate": round(len(golden) / len(rows), 4),
        "by_league": {},
    }
    for g in golden:
        report["by_league"][g["league"]] = report["by_league"].get(g["league"], 0) + 1

    (OUT / "alias_map.json").write_text(json.dumps(alias, ensure_ascii=False, indent=1))
    (OUT / "golden_set.json").write_text(json.dumps(golden, ensure_ascii=False, indent=1))
    (OUT / "alias_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    (OUT / "golden_unmatched.json").write_text(json.dumps(unmatched, ensure_ascii=False, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
