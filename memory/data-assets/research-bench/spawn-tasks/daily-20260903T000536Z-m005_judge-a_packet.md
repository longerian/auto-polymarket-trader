## Blind Research Packet

**Case ID:** daily-20260903T000536Z-m005
**Cutoff Time:** 2026-09-03T00:06:00+00:00
**Judge ID:** judge-a
**Packet Digest:** sha256:97a2b4001a29fc4c8020b2cf79025f4caef40e7b8d7c23467f7797711c0141d0

### Research Assessment (hindsight-stripped)
```json
{
  "market_id": "3775007",
  "researched_at": "2026-09-03T00:06:00Z",
  "ranking": [
    "away",
    "draw",
    "home"
  ],
  "confidence": "medium",
  "market_consistency": "aligned",
  "evidence": [
    {
      "claim": "Real Madrid opened 2026-27 La Liga with 3 wins from 3 (Malaga 4-0 H, Real Sociedad 4-1 H, Espanyol 2-1 A), 9 points, +8 goal difference, sitting 2nd behind Barcelona only on goals scored.",
      "source_url": "https://www.espn.com/soccer/match/_/gameId/401882894/real-madrid-real-betis",
      "source_name": "ESPN / Forebet La Liga standings",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "away",
      "reliability_note": "Official standings data, high reliability.",
      "evidence_id": "evidence-0-espn-forebet-la-liga-standings"
    },
    {
      "claim": "Real Madrid's underlying numbers are elite so far: 2.82 xG per game and 0.80 xGA per game (+2.0 xG differential), versus Betis 1.24 xG and 1.85 xGA (-0.6 differential).",
      "source_url": "https://www.espn.com/soccer/match/_/gameId/401882894/real-madrid-real-betis",
      "source_name": "ESPN team stats",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "away",
      "reliability_note": "xG from ESPN match pages; 3-game sample, directionally informative.",
      "evidence_id": "evidence-1-espn-team-stats"
    },
    {
      "claim": "Betis lost their most recent league match 5-2 away to Levante on 2026-08-29, a defensive collapse (Levante 2.99 xG, 4 big chances); prior to that Betis won 1-0 vs Real Sociedad (H) and 1-0 at Valencia (A).",
      "source_url": "https://www.sofascore.com/news/levante-ud-5-2-real-betis-clinical-hosts-punish-betis",
      "source_name": "ESPN / Sofascore match report",
      "published_at": "2026-08-29T00:00:00Z",
      "supports": "away",
      "reliability_note": "Confirmed result across ESPN, FOX Sports, Sofascore.",
      "evidence_id": "evidence-2-espn-sofascore-match-report"
    },
    {
      "claim": "Real Madrid are winless in their last four away visits to Betis per Goal.com's September 2026 preview; recent H2H at Betis: 1-1 (Apr 2026, Betis equalized on the last play), Betis 2-1 (Mar 2025), 0-0 (May 2024). Madrid won the most recent meeting 5-1 in January 2026, but that was at the Bernabeu.",
      "source_url": "https://www.365scores.com/en-us/football/match/laliga-11/real-betis-real-madrid-131-146-11",
      "source_name": "Goal.com preview / 365scores H2H / realmadrid.com match report",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "home",
      "reliability_note": "H2H results cross-verified across realmadrid.com, BBC, 365scores; venue-specific pattern is a genuine counterweight to form.",
      "evidence_id": "evidence-3-goal-com-preview-365scores-h2h-realmadrid-com-match-report"
    },
    {
      "claim": "Real Madrid carry a significant injury list: Rodrygo (ACL, out long-term), Eder Militao (hamstring, ~October), Ferland Mendy (out), Tchouameni, Endrick, Raul Asencio, Thiago Pitarch (all muscle/ligament, some near return). Mbappe is fit and in form (3 league goals, anytime-scorer favorite in previews).",
      "source_url": "https://www.transfermarkt.com/real-madrid/sperrenundverletzungen/verein/418",
      "source_name": "Transfermarkt / BeSoccer injury listings",
      "published_at": "2026-09-01T00:00:00Z",
      "supports": "home",
      "reliability_note": "Aggregated injury databases; exact return dates approximate. Squad depth partially offsets absences.",
      "evidence_id": "evidence-4-transfermarkt-besoccer-injury-listings"
    },
    {
      "claim": "Antony is in strong early-season form for Betis (3 goals and 1 assist in 4 appearances per LaLiga.com), giving the hosts a genuine attacking outlet despite the Levante collapse.",
      "source_url": "https://www.laliga.com/en-US/news/antony-is-back-to-his-best-at-real-betis",
      "source_name": "LaLiga.com",
      "published_at": "2026-08-30T00:00:00Z",
      "supports": "home",
      "reliability_note": "Official league editorial; performance claim consistent with Betis results.",
      "evidence_id": "evidence-5-laliga-com"
    },
    {
      "claim": "The match is played at Estadio de La Cartuja (Seville), Betis's temporary home during the Villamarin redevelopment; it remains a Betis home crowd in Seville, and the April 2026 H2H at this venue ended 1-1.",
      "source_url": "https://en.wikipedia.org/wiki/Real_Betis",
      "source_name": "Wikipedia / realmadrid.com / 365scores venue data",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "draw",
      "reliability_note": "Venue fact well established; home-edge magnitude at neutral-ish larger stadium is the uncertain part.",
      "evidence_id": "evidence-6-wikipedia-realmadrid-com-365scores-venue-data"
    },
    {
      "claim": "WinDrawWin's model preview predicts a Real Madrid away win (with low relative confidence), and Goal.com's betting expert expects Madrid to extend their 100% league record while noting Betis are likely to score — consistent with an away-win lean but not a blowout assumption.",
      "source_url": "https://www.windrawwin.com/us/picks/spain-la-liga/real-betis-v-real-madrid/881759",
      "source_name": "WinDrawWin / Goal.com previews",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "away",
      "reliability_note": "Editorial/model opinion, moderate reliability; used as a sanity check, not a primary input.",
      "evidence_id": "evidence-7-windrawwin-goal-com-previews"
    }
  ],
  "veto_reasons": [],
  "limitations": [
    "Season sample is only 3 rounds for both teams; early-season form is noisy.",
    "Conflicting reports on Real Madrid's manager (Mourinho per September 2026 previews; Arbeloa per April 2026 BBC report) — managerial identity treated as low-reliability context, not a probability driver.",
    "Real Madrid injury list is long (Rodrygo ACL, Militao, Mendy, Tchouameni, Endrick, Asencio, Pitarch) and return dates are approximate; exact matchday squad unavailable at T-24.",
    "Betis playing at Estadio de La Cartuja (not Benito Villamarin) due to stadium redevelopment; home-advantage magnitude at the temporary venue is uncertain, though H2H results there still favor Betis resilience.",
    "No access to decision-time market prices by contract; probabilities are fundamentals-based only."
  ],
  "contrary_case": "The case against an away win is real: Real Madrid have failed to win any of their last four visits to Betis (including a 1-1 at La Cartuja in April 2026 where Betis equalized on the final play, a 2-1 Betis win in March 2025, and a 0-0 in May 2024), so this venue has repeatedly neutralized superior Madrid sides. Madrid are missing Rodrygo, Militao, Mendy and several squad players, thinning both defense and attack. Betis started the season with consecutive 1-0 wins and have an in-form Antony; if the Levante 5-2 was an outlier rather than a trend, a Betis side with a strong home crowd in Seville could plausibly take points. A draw is the single most likely contrarian outcome, and a Betis home win is live enough that the away probability should not be pushed into the high-0.5s.",
  "summary": "La Liga Round 4, Real Betis vs Real Madrid at Estadio de La Cartuja (Betis's temporary Seville home), 2026-09-04 19:00 UTC. Real Madrid arrive with a perfect 3-0-0 record, +8 GD and elite underlying numbers (2.82 xG / 0.80 xGA per game), while Betis sit 2-0-1 after a 5-2 collapse at Levante that followed two 1-0 wins; Madrid's xG differential (+2.0/game vs Betis -0.6) and Mbappe's form justify an away-win lean. The counterweights are venue history (Madrid winless in their last four visits to Betis, including a 1-1 at La Cartuja in April 2026) and a long Madrid injury list (Rodrygo, Militao, Mendy, Tchouameni, Endrick, Asencio). Balancing superior current form and quality against a genuinely difficult away venue, the forecast is away 0.52 / draw 0.26 / home 0.22, medium confidence, no vetoes.",
  "id": "daily-20260903T000536Z-m005",
  "case_id": "daily-20260903T000536Z-m005",
  "cutoff_at": "2026-09-03T00:06:00+00:00"
}
```

### Evidence Items
[1] Real Madrid opened 2026-27 La Liga with 3 wins from 3 (Malaga 4-0 H, Real Sociedad 4-1 H, Espanyol 2-1 A), 9 points, +8 goal difference, sitting 2nd behind Barcelona only on goals scored. (Source: ESPN / Forebet La Liga standings, URL: https://www.espn.com/soccer/match/_/gameId/401882894/real-madrid-real-betis, Published: 2026-09-02T00:00:00Z)
[2] Real Madrid's underlying numbers are elite so far: 2.82 xG per game and 0.80 xGA per game (+2.0 xG differential), versus Betis 1.24 xG and 1.85 xGA (-0.6 differential). (Source: ESPN team stats, URL: https://www.espn.com/soccer/match/_/gameId/401882894/real-madrid-real-betis, Published: 2026-09-02T00:00:00Z)
[3] Betis lost their most recent league match 5-2 away to Levante on 2026-08-29, a defensive collapse (Levante 2.99 xG, 4 big chances); prior to that Betis won 1-0 vs Real Sociedad (H) and 1-0 at Valencia (A). (Source: ESPN / Sofascore match report, URL: https://www.sofascore.com/news/levante-ud-5-2-real-betis-clinical-hosts-punish-betis, Published: 2026-08-29T00:00:00Z)
[4] Real Madrid are winless in their last four away visits to Betis per Goal.com's September 2026 preview; recent H2H at Betis: 1-1 (Apr 2026, Betis equalized on the last play), Betis 2-1 (Mar 2025), 0-0 (May 2024). Madrid won the most recent meeting 5-1 in January 2026, but that was at the Bernabeu. (Source: Goal.com preview / 365scores H2H / realmadrid.com match report, URL: https://www.365scores.com/en-us/football/match/laliga-11/real-betis-real-madrid-131-146-11, Published: 2026-09-02T00:00:00Z)
[5] Real Madrid carry a significant injury list: Rodrygo (ACL, out long-term), Eder Militao (hamstring, ~October), Ferland Mendy (out), Tchouameni, Endrick, Raul Asencio, Thiago Pitarch (all muscle/ligament, some near return). Mbappe is fit and in form (3 league goals, anytime-scorer favorite in previews). (Source: Transfermarkt / BeSoccer injury listings, URL: https://www.transfermarkt.com/real-madrid/sperrenundverletzungen/verein/418, Published: 2026-09-01T00:00:00Z)
[6] Antony is in strong early-season form for Betis (3 goals and 1 assist in 4 appearances per LaLiga.com), giving the hosts a genuine attacking outlet despite the Levante collapse. (Source: LaLiga.com, URL: https://www.laliga.com/en-US/news/antony-is-back-to-his-best-at-real-betis, Published: 2026-08-30T00:00:00Z)
[7] The match is played at Estadio de La Cartuja (Seville), Betis's temporary home during the Villamarin redevelopment; it remains a Betis home crowd in Seville, and the April 2026 H2H at this venue ended 1-1. (Source: Wikipedia / realmadrid.com / 365scores venue data, URL: https://en.wikipedia.org/wiki/Real_Betis, Published: 2026-09-02T00:00:00Z)
[8] WinDrawWin's model preview predicts a Real Madrid away win (with low relative confidence), and Goal.com's betting expert expects Madrid to extend their 100% league record while noting Betis are likely to score — consistent with an away-win lean but not a blowout assumption. (Source: WinDrawWin / Goal.com previews, URL: https://www.windrawwin.com/us/picks/spain-la-liga/real-betis-v-real-madrid/881759, Published: 2026-09-02T00:00:00Z)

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
  "case_id": "daily-20260903T000536Z-m005",
  "judge_id": "judge-a",
  "packet_digest": "sha256:97a2b4001a29fc4c8020b2cf79025f4caef40e7b8d7c23467f7797711c0141d0",
  "label": "CLEAR | WATCH | VETO",
  "confidence": 0.0,
  "material_evidence_ids": [],
  "rationale": "..."
}
```
