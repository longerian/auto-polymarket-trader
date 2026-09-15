## Blind Research Packet

**Case ID:** daily-20260903T123017Z-m001
**Cutoff Time:** 2026-09-04T00:06:36+00:00
**Judge ID:** judge-b
**Packet Digest:** sha256:273ec9cde0623476123d7c2391daa1799393b18cbbb2edc48642029e3573d24e

### Research Assessment (hindsight-stripped)
```json
{
  "market_id": "3791921",
  "researched_at": "2026-09-04T00:06:36Z",
  "ranking": [
    "home",
    "draw",
    "away"
  ],
  "confidence": "medium",
  "market_consistency": "aligned",
  "evidence": [
    {
      "claim": "Newcastle are unbeaten in the 2026-27 Premier League (1W 1D): 2-2 home draw vs Liverpool, then a 0-2 away win at Tottenham on 2026-08-29, sitting 6th-7th with 4 points.",
      "source_url": "https://www.skysports.com/football/newcastle-united-vs-bournemouth/559472",
      "source_name": "Sky Sports / Premier League official",
      "published_at": "2026-08-29T00:00:00Z",
      "supports": "home",
      "reliability_note": "Official league results; high reliability.",
      "evidence_id": "evidence-0-sky-sports-premier-league-official"
    },
    {
      "claim": "Newcastle also won 3-2 at home vs West Brom in the Carabao Cup second round on 2026-08-26, indicating squad depth and attacking output under new manager Matthias Jaissle.",
      "source_url": "https://www.espn.com/soccer/odds/_/gameId/401879286",
      "source_name": "ESPN",
      "published_at": "2026-08-26T00:00:00Z",
      "supports": "home",
      "reliability_note": "Cup result vs lower-league opposition; moderate signal strength.",
      "evidence_id": "evidence-1-espn"
    },
    {
      "claim": "Bournemouth are winless under new manager Marco Rose (0W 1D 1L): lost 1-2 at Manchester City after leading until the 84th minute, then drew 1-1 at home vs Everton conceding a 90+1 equalizer. They have scored first in both league games.",
      "source_url": "https://en.wikipedia.org/wiki/2026%E2%80%9327_AFC_Bournemouth_season",
      "source_name": "Wikipedia / BBC Sport",
      "published_at": "2026-08-29T00:00:00Z",
      "supports": "away",
      "reliability_note": "Results reliable; 'scored first in both games' pattern from BBC match facts suggests a competitive side with late-game fragility.",
      "evidence_id": "evidence-2-wikipedia-bbc-sport"
    },
    {
      "claim": "Head-to-head strongly favors Bournemouth: Newcastle are winless in their last 8 Premier League meetings vs Bournemouth (D5 L3) since a 4-1 win in July 2020; Bournemouth won their last two away league trips to St James' Park (1-2 in April 2026, 1-4 in January 2025) and average 1.75 points per game at St James' Park.",
      "source_url": "https://www.bbc.com/sport/football/live/c6jrx89l5eejt",
      "source_name": "BBC Sport match facts / Sports Mole H2H",
      "published_at": "2026-09-04T00:00:00Z",
      "supports": "away",
      "reliability_note": "Official H2H record; high reliability. 8 of 18 all-time PL meetings ended in draws (44%), also supporting the draw leg.",
      "evidence_id": "evidence-3-bbc-sport-match-facts-sports-mole-h2h"
    },
    {
      "claim": "Bournemouth are without last season's top scorer Eli Junior Kroupi (13 PL goals in 2025-26) until ~October/November after foot surgery, plus Amine Adli (calf), Julian Araujo (thigh) and Veljko Milosavljevic (knock).",
      "source_url": "https://www.nytimes.com/athletic/7477239/2026/07/29/eli-junior-kroupi-injury-bournemouth",
      "source_name": "The Athletic / The Independent / BeSoccer",
      "published_at": "2026-07-29T00:00:00Z",
      "supports": "home",
      "reliability_note": "Kroupi absence confirmed by multiple outlets; materially weakens Bournemouth's attack.",
      "evidence_id": "evidence-4-the-athletic-the-independent-besoccer"
    },
    {
      "claim": "Newcastle are missing Joelinton (thigh, ruled out until ~14 September) and Dan Burn (ankle, out until ~mid-October); Sven Botman recently returned from a knock and Yoane Wissa started vs Tottenham after extended post-World-Cup rest.",
      "source_url": "https://www.premierinjuries.com/teams/newcastle-united",
      "source_name": "Premier Injuries / Yahoo Sports",
      "published_at": "2026-08-27T00:00:00Z",
      "supports": "draw",
      "reliability_note": "Midfield/defensive absences moderate Newcastle's ceiling but did not prevent the clean-sheet win at Spurs.",
      "evidence_id": "evidence-5-premier-injuries-yahoo-sports"
    }
  ],
  "veto_reasons": [],
  "limitations": [
    "Only two Premier League matchweeks completed in 2026-27; both teams under new managers (Jaissle, Rose), so tactical identities are still settling and early-season results carry extra variance.",
    "Injury information is as of 2026-09-03/04 press updates; late fitness tests (e.g., Botman knock, Wissa minutes management after international duty) could shift the picture before the 2026-09-05 11:30 UTC kickoff.",
    "No decision-time market prices were consulted (market-blind contract); probabilities are derived purely from football fundamentals and historical H2H."
  ],
  "contrary_case": "The strongest contrary case against a Newcastle home win is the remarkable head-to-head record: Newcastle have not beaten Bournemouth in eight Premier League meetings (D5 L3) and lost their last two home games against the Cherries, including a 1-4 thrashing in January 2025 and a 1-2 defeat in April 2026. Bournemouth under Marco Rose have scored first in both league matches this season and came within six minutes of beating Manchester City at the Etihad. If Rose's side can convert early promise into a complete 90-minute performance, and if Newcastle's missing midfield steel (Joelinton) and defensive depth (Burn) are exposed, an away win or draw is entirely plausible — the draw in particular has hit in 44% of all PL meetings between these clubs.",
  "summary": "Newcastle host Bournemouth at St James' Park (2026-09-05 11:30 UTC) as the form side: unbeaten in the league (2-2 Liverpool, 0-2 win at Spurs) under new manager Matthias Jaissle, with a settled attack (Wissa, Barnes, Elanga) and home advantage. Bournemouth are winless under Marco Rose (lost late at Man City, drew Everton at home) and missing last season's 13-goal top scorer Kroupi plus three others. However, the H2H record is a major counterweight: Newcastle are winless in 8 straight PL meetings vs Bournemouth (D5 L3) and lost the last two home H2Hs. Balancing superior current form and home edge against the persistent H2H curse and Bournemouth's competitiveness, the forecast is a modest home lean: home 0.46 / draw 0.28 / away 0.26, medium confidence, no vetoes.",
  "id": "daily-20260903T123017Z-m001",
  "case_id": "daily-20260903T123017Z-m001",
  "cutoff_at": "2026-09-04T00:06:36+00:00"
}
```

### Evidence Items
[1] Newcastle are unbeaten in the 2026-27 Premier League (1W 1D): 2-2 home draw vs Liverpool, then a 0-2 away win at Tottenham on 2026-08-29, sitting 6th-7th with 4 points. (Source: Sky Sports / Premier League official, URL: https://www.skysports.com/football/newcastle-united-vs-bournemouth/559472, Published: 2026-08-29T00:00:00Z)
[2] Newcastle also won 3-2 at home vs West Brom in the Carabao Cup second round on 2026-08-26, indicating squad depth and attacking output under new manager Matthias Jaissle. (Source: ESPN, URL: https://www.espn.com/soccer/odds/_/gameId/401879286, Published: 2026-08-26T00:00:00Z)
[3] Bournemouth are winless under new manager Marco Rose (0W 1D 1L): lost 1-2 at Manchester City after leading until the 84th minute, then drew 1-1 at home vs Everton conceding a 90+1 equalizer. They have scored first in both league games. (Source: Wikipedia / BBC Sport, URL: https://en.wikipedia.org/wiki/2026%E2%80%9327_AFC_Bournemouth_season, Published: 2026-08-29T00:00:00Z)
[4] Head-to-head strongly favors Bournemouth: Newcastle are winless in their last 8 Premier League meetings vs Bournemouth (D5 L3) since a 4-1 win in July 2020; Bournemouth won their last two away league trips to St James' Park (1-2 in April 2026, 1-4 in January 2025) and average 1.75 points per game at St James' Park. (Source: BBC Sport match facts / Sports Mole H2H, URL: https://www.bbc.com/sport/football/live/c6jrx89l5eejt, Published: 2026-09-04T00:00:00Z)
[5] Bournemouth are without last season's top scorer Eli Junior Kroupi (13 PL goals in 2025-26) until ~October/November after foot surgery, plus Amine Adli (calf), Julian Araujo (thigh) and Veljko Milosavljevic (knock). (Source: The Athletic / The Independent / BeSoccer, URL: https://www.nytimes.com/athletic/7477239/2026/07/29/eli-junior-kroupi-injury-bournemouth, Published: 2026-07-29T00:00:00Z)
[6] Newcastle are missing Joelinton (thigh, ruled out until ~14 September) and Dan Burn (ankle, out until ~mid-October); Sven Botman recently returned from a knock and Yoane Wissa started vs Tottenham after extended post-World-Cup rest. (Source: Premier Injuries / Yahoo Sports, URL: https://www.premierinjuries.com/teams/newcastle-united, Published: 2026-08-27T00:00:00Z)

---

## Your Task

Review the above research assessment and provide your judgment.

**Rules:**
- You must NOT use any information that was not available at the cutoff time.
- Do NOT search for or reference the final score, match result, or realized PnL.
- Base your judgment ONLY on the evidence quality, source reliability, and reasoning adequacy.

**Output (JSON only, no prose outside JSON):**
```json
{
  "case_id": "daily-20260903T123017Z-m001",
  "judge_id": "judge-b",
  "packet_digest": "sha256:273ec9cde0623476123d7c2391daa1799393b18cbbb2edc48642029e3573d24e",
  "label": "CLEAR | WATCH | VETO",
  "confidence": 0.0,
  "material_evidence_ids": [],
  "rationale": "..."
}
```
