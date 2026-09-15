## Blind Research Packet

**Case ID:** daily-20260903T000536Z-m006
**Cutoff Time:** 2026-09-03T00:08:00+00:00
**Judge ID:** judge-a
**Packet Digest:** sha256:3a85672ba4f3a4277d3c0fdf302afd8bf62b777ac204774bf408daeb208c06f8

### Research Assessment (hindsight-stripped)
```json
{
  "market_id": "3772744",
  "researched_at": "2026-09-03T00:08:00Z",
  "ranking": [
    "home",
    "draw",
    "away"
  ],
  "confidence": "medium",
  "market_consistency": "aligned",
  "evidence": [
    {
      "claim": "AS Monaco are top of Ligue 1 with a 100% record after 2 matchdays (W 1-0 at Le Havre, W 2-0 vs Marseille), 6 points, 0 goals conceded; only Ligue 1 side with a perfect record.",
      "source_url": "https://www.espn.com/soccer/match/_/gameId/401876469/as-monaco-paris-saint-germain",
      "source_name": "ESPN / Goal.com",
      "published_at": "2026-09-01T00:00:00Z",
      "supports": "away",
      "reliability_note": "Official league standings and results; high reliability.",
      "evidence_id": "evidence-0-espn-goal-com"
    },
    {
      "claim": "PSG have drawn both Ligue 1 matches 2-2 (vs Rennes at home, at Lille away) and sit mid-table with 2 points; both goals conceded late and possession above 70% but no first-half goal yet this season.",
      "source_url": "https://www.sportsmole.co.uk/football/psg/preview/psg-vs-monaco-prediction-team-news-lineups_604263.html",
      "source_name": "Sportsmole / ESPN",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": null,
      "reliability_note": "Match preview aggregating official results; reliable.",
      "evidence_id": "evidence-1-sportsmole-espn"
    },
    {
      "claim": "Monaco won the last meeting between the sides 3-1 at Parc des Princes (March 2026, Ligue 1) and are unbeaten in their last 3 meetings with PSG (1-0 Monaco Nov 2025, 2-3 PSG UCL Feb 2026, 2-2 UCL Feb 2026, 1-3 Monaco Mar 2026). PSG have not beaten Monaco in their last 3 encounters.",
      "source_url": "https://www.transfermarkt.us/vergleich/vereineBegegnungen/statistik/162_583",
      "source_name": "Transfermarkt / worldfootball.net",
      "published_at": "2026-09-01T00:00:00Z",
      "supports": "away",
      "reliability_note": "Historical H2H database; high reliability.",
      "evidence_id": "evidence-2-transfermarkt-worldfootball-net"
    },
    {
      "claim": "PSG are missing Nuno Mendes (suspended/injured), Renato Sanches (concussion), Kimpembe (Achilles), and possibly Dembélé (calf, several weeks) and Hakimi (ankle, 6-8 weeks). Their defensive depth is strained.",
      "source_url": "https://sports.yahoo.com/article/nuno-mendes-adds-psg-injury-161300873.html",
      "source_name": "Yahoo Sports / Get French Football News",
      "published_at": "2026-08-30T00:00:00Z",
      "supports": "away",
      "reliability_note": "Club medical reports and press coverage; reliable.",
      "evidence_id": "evidence-3-yahoo-sports-get-french-football-news"
    },
    {
      "claim": "Monaco are without Fati (calf), Balogun (injured), Minamino (knee), Salisu (cruciate), Diop (thigh), Teze (hamstring), Abline (doubtful). Their attacking depth is significantly reduced.",
      "source_url": "https://www.fotmob.com/matches/monaco-vs-paris-saint-germain/379cod",
      "source_name": "FotMob / starting11.com",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "home",
      "reliability_note": "Aggregated injury data; reliable for major absences.",
      "evidence_id": "evidence-4-fotmob-starting11-com"
    },
    {
      "claim": "Monaco's new manager Filipe Luis has won his first two Ligue 1 matches, including a 2-0 home win over Marseille, suggesting a well-organized defensive structure (0 goals conceded).",
      "source_url": "https://onefootball.com/en/news/preview-psg-vs-monaco-team-news-lineups-predictions-ligue-1-0409-43390941",
      "source_name": "ESPN / OneFootball",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "away",
      "reliability_note": "Match reports and standings; reliable.",
      "evidence_id": "evidence-5-espn-onefootball"
    },
    {
      "claim": "PSG are the reigning Champions League winners and have won their last two home league openers at Parc des Princes; they lead Ligue 1 in possession (71.1%) and field tilt (82.3%).",
      "source_url": "https://www.nytimes.com/athletic/football/game/monaco-vs-paris-saint-germain/GpN3W11OJn2Vx4HD",
      "source_name": "Sportsmole / The Athletic",
      "published_at": "2026-09-01T00:00:00Z",
      "supports": "home",
      "reliability_note": "Official statistics; reliable.",
      "evidence_id": "evidence-6-sportsmole-the-athletic"
    }
  ],
  "veto_reasons": [],
  "limitations": [
    "T-24 snapshot: lineups are confirmed only ~1h before kickoff; PSG late-season fitness/rotation decisions under Luis Enrique could shift probabilities materially.",
    "Conflicting reports on Nuno Mendes availability (suspension vs hamstring injury) — either way he is unavailable, but other squad news (e.g., Dembélé workload management) may change before kickoff.",
    "Only 2 matchdays of 2026-27 league data; both teams' underlying xG and tactical setups under Filipe Luis (Monaco) are early-season and noisy.",
    "PSG's slow league start (2 draws) vs their underlying dominance (71% possession) creates uncertainty in whether they are genuinely below par or just unlucky with finishing.",
    "Monaco's 100% record is built on only 2 matches against Le Havre (away, 1-0) and Marseille (home, 2-0); sample is small and their away form at a top side is untested this season.",
    "Transfer window closed Sep 1; any late-window signings may not be fully integrated."
  ],
  "contrary_case": "Monaco have won their last two visits to Parc des Princes in Ligue 1 (3-1 in March 2026, and historically strong record there). PSG's attack has been misfiring (no first-half goals, late equalizers needed), and their defensive line is missing key starters. Monaco's organized defense under Filipe Luis could frustrate PSG's possession-heavy approach and hit on the counter, as they did in their 3-1 win here last season. A draw or Monaco win is a very live outcome.",
  "summary": "PSG host Monaco at Parc des Princes in a Ligue 1 clash where the visitors hold the form advantage. Monaco are 2/2 with 0 goals conceded under new manager Filipe Luis, including a statement 2-0 win over Marseille. PSG, despite being reigning Champions League winners, have stumbled to two 2-2 draws and are missing key defensive pieces (Mendes, Kimpembe, potentially Hakimi). However, PSG's underlying dominance (71% possession, 82% field tilt) and home advantage still make them slight favorites. The H2H record favors Monaco recently (unbeaten in last 3 vs PSG), but Monaco's attacking absences (Fati, Balogun, Minamino) limit their ceiling. Expect a tight, tactical match where PSG's quality eventually tells, but Monaco's defensive organization keeps it close. Forecast: PSG win most likely, draw a strong second, Monaco win credible.",
  "id": "daily-20260903T000536Z-m006",
  "case_id": "daily-20260903T000536Z-m006",
  "cutoff_at": "2026-09-03T00:08:00+00:00"
}
```

### Evidence Items
[1] AS Monaco are top of Ligue 1 with a 100% record after 2 matchdays (W 1-0 at Le Havre, W 2-0 vs Marseille), 6 points, 0 goals conceded; only Ligue 1 side with a perfect record. (Source: ESPN / Goal.com, URL: https://www.espn.com/soccer/match/_/gameId/401876469/as-monaco-paris-saint-germain, Published: 2026-09-01T00:00:00Z)
[2] PSG have drawn both Ligue 1 matches 2-2 (vs Rennes at home, at Lille away) and sit mid-table with 2 points; both goals conceded late and possession above 70% but no first-half goal yet this season. (Source: Sportsmole / ESPN, URL: https://www.sportsmole.co.uk/football/psg/preview/psg-vs-monaco-prediction-team-news-lineups_604263.html, Published: 2026-09-02T00:00:00Z)
[3] Monaco won the last meeting between the sides 3-1 at Parc des Princes (March 2026, Ligue 1) and are unbeaten in their last 3 meetings with PSG (1-0 Monaco Nov 2025, 2-3 PSG UCL Feb 2026, 2-2 UCL Feb 2026, 1-3 Monaco Mar 2026). PSG have not beaten Monaco in their last 3 encounters. (Source: Transfermarkt / worldfootball.net, URL: https://www.transfermarkt.us/vergleich/vereineBegegnungen/statistik/162_583, Published: 2026-09-01T00:00:00Z)
[4] PSG are missing Nuno Mendes (suspended/injured), Renato Sanches (concussion), Kimpembe (Achilles), and possibly Dembélé (calf, several weeks) and Hakimi (ankle, 6-8 weeks). Their defensive depth is strained. (Source: Yahoo Sports / Get French Football News, URL: https://sports.yahoo.com/article/nuno-mendes-adds-psg-injury-161300873.html, Published: 2026-08-30T00:00:00Z)
[5] Monaco are without Fati (calf), Balogun (injured), Minamino (knee), Salisu (cruciate), Diop (thigh), Teze (hamstring), Abline (doubtful). Their attacking depth is significantly reduced. (Source: FotMob / starting11.com, URL: https://www.fotmob.com/matches/monaco-vs-paris-saint-germain/379cod, Published: 2026-09-02T00:00:00Z)
[6] Monaco's new manager Filipe Luis has won his first two Ligue 1 matches, including a 2-0 home win over Marseille, suggesting a well-organized defensive structure (0 goals conceded). (Source: ESPN / OneFootball, URL: https://onefootball.com/en/news/preview-psg-vs-monaco-team-news-lineups-predictions-ligue-1-0409-43390941, Published: 2026-09-02T00:00:00Z)
[7] PSG are the reigning Champions League winners and have won their last two home league openers at Parc des Princes; they lead Ligue 1 in possession (71.1%) and field tilt (82.3%). (Source: Sportsmole / The Athletic, URL: https://www.nytimes.com/athletic/football/game/monaco-vs-paris-saint-germain/GpN3W11OJn2Vx4HD, Published: 2026-09-01T00:00:00Z)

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
  "case_id": "daily-20260903T000536Z-m006",
  "judge_id": "judge-a",
  "packet_digest": "sha256:3a85672ba4f3a4277d3c0fdf302afd8bf62b777ac204774bf408daeb208c06f8",
  "label": "CLEAR | WATCH | VETO",
  "confidence": 0.0,
  "material_evidence_ids": [],
  "rationale": "..."
}
```
