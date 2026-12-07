#!/usr/bin/env python3
"""satdata-lab step 3: market-blind injection template.

PIT snapshot (JSON) -> structured prompt text block for the B-group
(structured-saturation) forecast. ⛔ Never contains market prices/odds,
bookmaker lines, or anything market-derived — only pre-match football facts
as of kickoff-24h.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SNAP_DIR = REPO / "satdata-lab/outputs/pit_snapshots"


def fmt_recent(games: list[dict]) -> str:
    if not games:
        return "  (no prior matches on record)"
    lines = []
    for m in games:
        shots = f", shots {m['shots_for']}-{m['shots_against']} (SOT {m['sot_for']}-{m['sot_against']})" \
            if m.get("shots_for") is not None else ""
        lines.append(
            f"  - {m['date']} [{m['competition']}] vs {m['opponent']} ({m['venue']}): "
            f"{m['goals_for']}-{m['goals_against']} ({m['result']}{shots})"
        )
    return "\n".join(lines)


def fmt_standing(s: dict | None, name: str) -> str:
    if not s:
        return f"  {name}: no current-season table entry yet (season early / no completed matches)"
    return (f"  {name}: rank {s['rank']}, {s['P']}P {s['W']}W {s['D']}D {s['L']}L, "
            f"GF {s['GF']} GA {s['GA']} GD {s['GD']:+d}, {s['Pts']} pts")


def fmt_h2h(games: list[dict], a: str, b: str) -> str:
    if not games:
        return f"  (no prior {a} vs {b} meetings on record)"
    return "\n".join(f"  - {m['date']} [{m['competition']}] {m['home_team']} {m['score']} {m['away_team']}"
                     for m in games)


def fmt_table_window(rows: list[dict]) -> str:
    if not rows:
        return "  (empty)"
    return "\n".join(
        f"  {r['rank']:>2}. {r['team']:<16} {r['P']}P {r['W']}W {r['D']}D {r['L']}L "
        f"{r['GF']}:{r['GA']} GD{r['GD']:+d} {r['Pts']}pts"
        for r in rows)


def render_prompt(snap: dict) -> str:
    h, a = snap["home"], snap["away"]
    return f"""You are a football match-outcome forecaster. Predict the 1X2 (home win / draw / away win)
probability distribution for the following match, using ONLY the structured data below.
All data is a point-in-time snapshot as of 24 hours before kickoff ({snap['as_of']}).
No betting-market information (prices/odds) is available or permitted.

=== MATCH (90-minute result only) ===
Competition: {snap['competition']} (season {snap['season']})
Kickoff: {snap['kickoff']}
Home team: {h['name']}  |  Away team: {a['name']}

=== Elo RATINGS (computed from full league history, season-start regression + match updates) ===
{h['name']}: {h['elo']}
{a['name']}: {a['elo']}
(Elo difference home-away: {round(h['elo'] - a['elo'], 1):+}; home advantage is already worth ~+65 in these ratings.)

=== CURRENT SEASON TABLE (as of snapshot time; window around the two teams) ===
{fmt_standing(h['standing'], h['name'])}
{fmt_standing(a['standing'], a['name'])}
Neighbouring table rows:
{fmt_table_window(snap['standings_window'])}

=== RECENT FORM — last {len(h['recent']) or '0'} completed matches, {h['name']} (newest first) ===
{fmt_recent(h['recent'])}

=== RECENT FORM — last {len(a['recent']) or '0'} completed matches, {a['name']} (newest first) ===
{fmt_recent(a['recent'])}

=== HEAD-TO-HEAD, most recent {len(snap['h2h_last5']) or '0'} meetings ===
{fmt_h2h(snap['h2h_last5'], h['name'], a['name'])}

=== TEAM NEWS ===
Injuries/suspensions: unavailable (no reliable pre-match source retained for this match)
Expected lineups: unavailable

=== TASK ===
Estimate the probabilities of home win / draw / away win for the 90-minute result.
Reason briefly from the data (Elo gap, table position, form, shots, H2H), then output
exactly one JSON object on the last line:
{{"home": <0-1>, "draw": <0-1>, "away": <0-1>}}
The three probabilities must sum to 1.0 (2 decimal places is fine)."""


def main() -> None:
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else None
    out_dir = REPO / "satdata-lab/outputs/prompts"
    out_dir.mkdir(parents=True, exist_ok=True)
    files = [Path(target)] if target else sorted(SNAP_DIR.glob("*.json"))
    n = 0
    for f in files:
        snap = json.loads(f.read_text())
        (out_dir / f"{snap['market_id']}.txt").write_text(render_prompt(snap))
        n += 1
    print(f"rendered {n} prompts -> {out_dir}")


if __name__ == "__main__":
    main()
