#!/usr/bin/env python3
"""satdata-lab step 2: point-in-time feature snapshot builder.

For each golden-set fixture, build features strictly as-of kickoff-24h from the
read-only football warehouse (final_score base = 9,205 finished matches).

Features per side: standings (comp+season), last N=10 matches (score/shots),
H2H last 5, Elo (self-computed from full final_score history, season-start
regression toward 1500 + rolling update). injuries/lineups marked unavailable.

⛔ Leakage law: every underlying match must have kickoff (observed_at) <= as_of
(two-hour post-match visibility buffer applied in the OPPOSITE, safe direction:
we only include matches whose kickoff is at least 24h+2h before our fixture's
kickoff, i.e. fully finished and reported before as_of). The snapshot must not
contain the target fixture's own score or any later match. A built-in scan
fails closed (exit 1) on violation.
"""
from __future__ import annotations

import json
import math
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
APOL = REPO.parent / "auto-polymarket-trader"
FOOTBALL_DB = APOL / "data/football/football.db"
OUT = REPO / "satdata-lab/outputs"
GOLDEN = OUT / "golden_set.json"
SNAP_DIR = OUT / "pit_snapshots"

RECENT_N = 10
H2H_N = 5
ELO_HOME_ADV = 65.0
ELO_K = 20.0
VISIBILITY_BUFFER = timedelta(hours=2)  # a match is "visible" at kickoff + buffer


def parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


class Warehouse:
    def __init__(self, db_path: Path) -> None:
        con = sqlite3.connect(f"file:{db_path}?immutable=1", uri=True)
        con.row_factory = sqlite3.Row
        self.con = con
        # match list: id, comp, season, kickoff, home_id, away_id, score, shots
        # (final_score has multiple observation rows per fixture — dedupe by
        #  canonical_fixture_id, keeping the latest-fetched observation)
        seen_fx: dict[str, dict] = {}
        for r in con.execute(
            "SELECT f.canonical_fixture_id AS fx, f.competition_id AS comp, f.season AS season, "
            "f.kickoff_at AS kickoff, f.home_team_id AS home, f.away_team_id AS away, "
            "o.fetched_at AS fetched, "
            "o.value_json AS score "
            "FROM fixtures f JOIN feature_observations o "
            "  ON o.entity_type='fixture' AND o.entity_id=f.canonical_fixture_id "
            " WHERE o.feature_key='final_score'"
        ):
            try:
                sc = json.loads(r["score"])
            except Exception:
                continue
            if not {"home_goals", "away_goals", "result"} <= sc.keys():
                continue
            seen_fx[r["fx"]] = {
                "fx": r["fx"], "comp": r["comp"], "season": r["season"],
                "kickoff": parse_ts(r["kickoff"]), "home": r["home"], "away": r["away"],
                "hg": sc["home_goals"], "ag": sc["away_goals"], "result": sc["result"],
                "hs": sc.get("hs"), "as_": sc.get("as"),
                "hst": sc.get("hst"), "ast": sc.get("ast"),
                "observed_at": parse_ts(r["kickoff"]),
                "_fetched": r["fetched"],
            }
        self.matches = sorted(seen_fx.values(), key=lambda m: (m["kickoff"], m["_fetched"]))
        # keep only the last fetched row per fixture
        latest: dict[str, dict] = {}
        for m in self.matches:
            latest[m["fx"]] = m
        self.matches = list(latest.values())
        self.matches.sort(key=lambda m: m["kickoff"])
        self.by_team: dict[str, list[dict]] = defaultdict(list)
        for i, m in enumerate(self.matches):
            m["idx"] = i
            self.by_team[m["home"]].append(m)
            self.by_team[m["away"]].append(m)
        self.team_names = {
            r["canonical_team_id"]: r["name"] for r in con.execute("SELECT canonical_team_id, name FROM teams")
        }
        self.comp_names = {
            r["canonical_competition_id"]: r["name"]
            for r in con.execute("SELECT canonical_competition_id, name FROM competitions")
        }
        # pre-computed elo timeline: list of (kickoff, elo_snapshot_dict) after each match
        self.elo_timeline: list[tuple[datetime, dict[str, float]]] = []
        self._compute_elo()

    # ---------- Elo ----------
    def _compute_elo(self) -> None:
        rating: dict[str, float] = {}
        last_season: dict[str, str] = {}
        for m in self.matches:
            # season-start regression toward the mean
            for t in (m["home"], m["away"]):
                prev = last_season.get(t)
                if prev is not None and prev != m["season"]:
                    rating[t] = rating.get(t, 1500.0) * 2 / 3 + 1500.0 / 3
                last_season[t] = m["season"]
                rating.setdefault(t, 1500.0)
            rh, ra = rating[m["home"]], rating[m["away"]]
            eh = 1.0 / (1.0 + 10 ** ((ra - (rh + ELO_HOME_ADV)) / 400.0))
            if m["result"] == "H":
                sh = 1.0
            elif m["result"] == "D":
                sh = 0.5
            else:
                sh = 0.0
            gd = abs(m["hg"] - m["ag"])
            k = ELO_K * min(3.0, 1.0 + gd * 0.5)
            rating[m["home"]] = rh + k * (sh - eh)
            rating[m["away"]] = ra + k * ((1 - sh) - (1 - eh))
            self.elo_timeline.append((m["kickoff"], dict(rating)))

    def elo_at(self, as_of: datetime) -> dict[str, float]:
        import bisect
        keys = [k for k, _ in self.elo_timeline]
        i = bisect.bisect_right(keys, as_of) - 1
        if i < 0:
            return {}
        return self.elo_timeline[i][1]

    # ---------- building blocks (all strictly before visible_deadline) ----------
    def visible_matches(self, as_of: datetime) -> list[dict]:
        """Matches fully finished AND reported strictly before as_of."""
        return [m for m in self.matches if m["kickoff"] + VISIBILITY_BUFFER < as_of]

    def standings(self, comp: str, season: str, visible: list[dict]) -> list[dict]:
        stats: dict[str, dict] = defaultdict(lambda: {"P": 0, "W": 0, "D": 0, "L": 0, "GF": 0, "GA": 0})
        for m in visible:
            if m["comp"] != comp or m["season"] != season:
                continue
            for t, gf, ga, res in ((m["home"], m["hg"], m["ag"], m["result"]),
                                   (m["away"], m["ag"], m["hg"], m["result"])):
                s = stats[t]
                s["P"] += 1
                s["GF"] += gf
                s["GA"] += ga
                r = res if t == m["home"] else {"H": "A", "A": "H", "D": "D"}[res]
                s["W" if r == "H" else "L" if r == "A" else "D"] += 1
        rows = []
        for t, s in stats.items():
            rows.append({"team_id": t, "team": self.team_names.get(t, t), **s,
                         "Pts": s["W"] * 3 + s["D"], "GD": s["GF"] - s["GA"]})
        rows.sort(key=lambda r: (-r["Pts"], -r["GD"], -r["GF"], r["team"]))
        for i, r in enumerate(rows, 1):
            r["rank"] = i
        return rows

    def recent(self, team: str, visible: list[dict], n: int) -> list[dict]:
        out = []
        for m in reversed(self.by_team.get(team, [])):
            if m["kickoff"] + VISIBILITY_BUFFER < as_of_global:
                home = m["home"] == team
                out.append({
                    "played_at": m["kickoff"].isoformat(),
                    "date": m["kickoff"].date().isoformat(), "competition": m["comp"],
                    "opponent": self.team_names.get(m["away"] if home else m["home"], "?"),
                    "venue": "H" if home else "A",
                    "goals_for": m["hg"] if home else m["ag"],
                    "goals_against": m["ag"] if home else m["hg"],
                    "shots_for": m["hs"] if home else m["as_"],
                    "shots_against": m["as_"] if home else m["hs"],
                    "sot_for": m["hst"] if home else m["ast"],
                    "sot_against": m["ast"] if home else m["hst"],
                    "result": (m["result"] if home else {"H": "A", "A": "H", "D": "D"}[m["result"]]),
                })
                if len(out) >= n:
                    break
        return out

    def h2h(self, a: str, b: str, visible: list[dict], n: int) -> list[dict]:
        out = []
        for m in reversed(self.matches):
            if {m["home"], m["away"]} != {a, b}:
                continue
            if not (m["kickoff"] + VISIBILITY_BUFFER < as_of_global):
                continue
            out.append({
                "played_at": m["kickoff"].isoformat(),
                "date": m["kickoff"].date().isoformat(), "competition": m["comp"],
                "home_team": self.team_names.get(m["home"], m["home"]),
                "away_team": self.team_names.get(m["away"], m["away"]),
                "score": f"{m['hg']}-{m['ag']}",
            })
            if len(out) >= n:
                break
        return out


as_of_global: datetime  # module-level guard used inside helpers


def build_snapshot(wh: Warehouse, rec: dict) -> dict:
    global as_of_global
    kickoff = parse_ts(rec["kickoff_at"])
    as_of = kickoff - timedelta(hours=24)
    as_of_global = as_of
    visible = wh.visible_matches(as_of)
    hid, aid = rec["home_team_id"], rec["away_team_id"]
    table = wh.standings(rec["competition_id"], rec["season"], visible)
    hrow = next((r for r in table if r["team_id"] == hid), None)
    arow = next((r for r in table if r["team_id"] == aid), None)
    around = []
    if hrow or arow:
        anchor = hrow["rank"] if hrow else arow["rank"]
        around = [dict(r, team_id=None, team_id_removed=True) for r in table
                  if abs(r["rank"] - anchor) <= 2]
        for r in around:
            r.pop("team_id")
            r.pop("team_id_removed", None)
    elo = wh.elo_at(as_of)
    snap = {
        "market_id": rec["market_id"],
        "fixture": rec["fixture"],
        "as_of": as_of.isoformat(),
        "kickoff": kickoff.isoformat(),
        "competition": wh.comp_names.get(rec["competition_id"], rec["competition_id"]),
        "season": rec["season"],
        "home": {
            "name": wh.team_names.get(hid, hid), "team_id": hid,
            "elo": round(elo.get(hid, 1500.0), 1),
            "standing": hrow, "recent": wh.recent(hid, visible, RECENT_N),
        },
        "away": {
            "name": wh.team_names.get(aid, aid), "team_id": aid,
            "elo": round(elo.get(aid, 1500.0), 1),
            "standing": arow, "recent": wh.recent(aid, visible, RECENT_N),
        },
        "h2h_last5": wh.h2h(hid, aid, visible, H2H_N),
        "standings_window": around,
        "injuries": "unavailable",
        "suspensions": "unavailable",
        "expected_lineups": "unavailable",
        "_meta": {
            "visible_matches_used": len(visible),
            "warehouse_total_matches": len(wh.matches),
        },
    }
    return snap


def leak_scan(snap: dict, wh: Warehouse, rec: dict) -> list[str]:
    """Fail-closed leakage scan. Returns list of violations (must be empty)."""
    v: list[str] = []
    as_of = parse_ts(snap["as_of"])
    kickoff = parse_ts(snap["kickoff"])
    target_fx = snap["fixture"]
    for side in ("home", "away"):
        for m in snap[side]["recent"]:
            if parse_ts(m["played_at"]) + VISIBILITY_BUFFER >= as_of:
                v.append(f"recent leak {side} {m['played_at']} not fully visible before as_of")
    for m in snap["h2h_last5"]:
        if parse_ts(m["played_at"]) + VISIBILITY_BUFFER >= as_of:
            v.append(f"h2h leak {m['played_at']} not fully visible before as_of")
    blob = json.dumps(snap)
    # the target fixture id may appear only as the snapshot header reference
    if blob.count(target_fx) > 1:
        v.append("target fixture id appears more than once")
    # the target fixture's own final-score observation must not be visible pre-as_of
    tgt = next((m for m in wh.matches if m["fx"] == target_fx), None)
    if tgt and tgt["kickoff"] + VISIBILITY_BUFFER < as_of:
        v.append("target fixture already finished before as_of (kickoff anchor mismatch)")
    # standings recompute guard: P of each window row must match the visible set
    visible = wh.visible_matches(as_of)
    from collections import defaultdict as _dd
    seen_p = _dd(int)
    for m in visible:
        if m["comp"] == rec["competition_id"] and m["season"] == rec["season"]:
            seen_p[m["home"]] += 1
            seen_p[m["away"]] += 1
    name2id = {n: t for t, n in wh.team_names.items()}
    for row in snap["standings_window"]:
        tid = name2id.get(row["team"])
        if tid is not None and row["P"] != seen_p.get(tid, 0):
            v.append(f"standings P mismatch for {row['team']}: {row['P']} != {seen_p.get(tid, 0)}")
    return v


def main() -> None:
    golden = json.loads(GOLDEN.read_text())
    wh = Warehouse(FOOTBALL_DB)
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    summary = {"built": 0, "failed": 0, "leak_violations": []}
    for rec in golden:
        if not rec["fixture"]:
            summary["failed"] += 1
            continue
        try:
            snap = build_snapshot(wh, rec)
            violations = leak_scan(snap, wh, rec)
            if violations:
                summary["leak_violations"].append({"market_id": rec["market_id"], "violations": violations})
                continue
            (SNAP_DIR / f"{rec['market_id']}.json").write_text(
                json.dumps(snap, ensure_ascii=False, indent=1))
            summary["built"] += 1
        except Exception as exc:  # noqa: BLE001
            summary["failed"] += 1
            summary.setdefault("errors", []).append({"market_id": rec["market_id"], "error": str(exc)})
    (OUT / "pit_snapshot_summary.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps({k: v for k, v in summary.items() if k != "errors"}, indent=1))
    if summary["leak_violations"] or summary["failed"]:
        print("LEAKAGE SCAN OR BUILD FAILURE — FAIL CLOSED", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
