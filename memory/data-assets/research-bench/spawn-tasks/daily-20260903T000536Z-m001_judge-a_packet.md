## Blind Research Packet

**Case ID:** daily-20260903T000536Z-m001
**Cutoff Time:** 2026-09-03T00:12:24+00:00
**Judge ID:** judge-a
**Packet Digest:** sha256:2e1a2be2f5480b9ed888f7d08279010656e175a25e04cb130e5ecac6a7696fe6

### Research Assessment (hindsight-stripped)
```json
{
  "market_id": "3772661",
  "researched_at": "2026-09-03T00:12:24Z",
  "ranking": [
    "home",
    "draw",
    "away"
  ],
  "confidence": "medium",
  "market_consistency": "aligned",
  "evidence": [
    {
      "claim": "Lyon sit 5th with 4 points after two Ligue 1 rounds (2-0 win at Toulouse, 1-1 home draw vs Le Havre), a steady if unspectacular start under Paulo Fonseca.",
      "source_url": "https://www.espn.com/soccer/team/results/_/id/167/lyon",
      "source_name": "ESPN",
      "published_at": "2026-08-30T00:00:00Z",
      "supports": "home",
      "reliability_note": "Official results listing; high reliability for results, no tactical detail.",
      "evidence_id": "evidence-0-espn"
    },
    {
      "claim": "Auxerre are 18th with 0 points after two rounds, losing 2-5 at Lens and 1-3 at home to Angers, conceding 8 goals in two matches.",
      "source_url": "https://www.espn.com/soccer/team/results/_/id/172/aj-auxerre",
      "source_name": "ESPN",
      "published_at": "2026-08-30T00:00:00Z",
      "supports": "home",
      "reliability_note": "Official results listing; high reliability for results.",
      "evidence_id": "evidence-1-espn"
    },
    {
      "claim": "Auxerre carry an extensive absentee list into this fixture: Makosso suspended (red card), Sierralta, Sekou Fofana (groin), Okoh and Diousse (cruciate ligament, out long-term), Senaya (hamstring) and Siwe (thigh) all unavailable, gutting their defensive and midfield depth.",
      "source_url": "https://starting11.com/fixtures/lyon-vs-auxerre",
      "source_name": "Starting11",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "home",
      "reliability_note": "Aggregated injury/suspension tracker; corroborated by Sportsmole preview which independently lists Okoh, Diousse, Sierralta, Senaya and Fofana as out.",
      "evidence_id": "evidence-2-starting11"
    },
    {
      "claim": "Lyon are unbeaten in their last seven home league matches against Auxerre (five wins), and won the most recent meeting 3-2 in April 2026; all-time H2H since 2003 reads Lyon 15 wins, 7 draws, Auxerre 3 wins.",
      "source_url": "https://m.aiscore.com/head-to-head/soccer-aj-auxerre-vs-lyon",
      "source_name": "AiScore",
      "published_at": "2026-09-01T00:00:00Z",
      "supports": "home",
      "reliability_note": "H2H statistics aggregator; historical record is factual, though older meetings carry limited predictive weight.",
      "evidence_id": "evidence-3-aiscore"
    },
    {
      "claim": "Lyon were eliminated from the Champions League qualifying playoff by Fenerbahce (1-2 home loss Aug 26 after 1-1 away), a midweek high-intensity European tie five days before this match that also carries a morale cost.",
      "source_url": "https://www.espn.com/soccer/team/results/_/id/167/lyon",
      "source_name": "ESPN",
      "published_at": "2026-08-27T00:00:00Z",
      "supports": "draw",
      "reliability_note": "Factual fixture record; fatigue impact is an inference.",
      "evidence_id": "evidence-4-espn"
    },
    {
      "claim": "Auxerre have scored at least 2 goals in each of their last 4 away Ligue 1 matches, indicating their attack (Namaso, Faivre, Labeau-Lascary) remains productive even when results go against them.",
      "source_url": "https://www.forebet.com/en/football/matches/lyon-auxerre-2495946",
      "source_name": "Forebet",
      "published_at": "2026-09-01T00:00:00Z",
      "supports": "away",
      "reliability_note": "Trend statistic from a modelling site; factually checkable but spans last season's squad context.",
      "evidence_id": "evidence-5-forebet"
    },
    {
      "claim": "Lyon's predicted XI (Greif; Athekame, Bacher, Niakhate, Tagliafico; Bidstrup, Morton; Nuamah, Tolisso, Boudache; Openda) is close to full strength, with only Duranville (muscle) among notable absences and Niakhate/Maitland-Niles merely doubtful.",
      "source_url": "https://www.fotmob.com/matches/auxerre-vs-lyon/2s1i32",
      "source_name": "FotMob",
      "published_at": "2026-09-02T00:00:00Z",
      "supports": "home",
      "reliability_note": "Predicted lineup, not confirmed; squad availability list is the reliable component.",
      "evidence_id": "evidence-6-fotmob"
    }
  ],
  "veto_reasons": [],
  "limitations": [
    "Season sample is only two rounds deep for both clubs, so early-season form signals are noisy.",
    "Lyon played a midweek UEFA Champions League qualifying playoff (Aug 26 vs Fenerbahce, eliminated on aggregate); residual fatigue/rotation risk is not fully quantifiable at T-24 before lineups are confirmed.",
    "Auxerre's extensive injury/suspension list is based on pre-match reporting; final team sheet could restore one or two names and modestly shift the picture.",
    "No xG-based model output was available for this specific fixture; probabilities are derived from form, squad quality, H2H and availability reporting."
  ],
  "contrary_case": "The case against a straightforward Lyon home win rests on three legs: (1) Lyon were beaten at home by Fenerbahce five days earlier and eliminated from the Champions League playoff, so fatigue, rotation and a morale dip are live risks; (2) Lyon's most recent league outing was a flat 1-1 home draw against Le Havre, showing they can be held by organized lower-table opposition at Groupama; (3) Auxerre, despite two defeats, have scored 2+ goals in four consecutive away Ligue 1 matches and carry genuine attacking threat through Namaso and Faivre, so a high-scoring draw or an away smash-and-grab is plausible if Lyon's midweek hangover is real. Auxerre's new coach Will Still also has a track record of organizing underdog sides effectively in Ligue 1.",
  "summary": "Lyon host Auxerre at Groupama Stadium in Ligue 1 round 3 with a clear fundamentals edge: 4 points from 2 rounds versus Auxerre's 0 points with 8 goals conceded, a near full-strength squad against an Auxerre side missing 7+ players (mostly defensive, including a suspended Makosso and long-term absentees Okoh and Diousse), and a dominant home H2H record (unbeaten in last 7 home vs Auxerre, 3-2 winners in April 2026). The main tempering factors are Lyon's midweek Champions League playoff elimination (fatigue/morale), their flat 1-1 home draw with Le Havre, and Auxerre's persistent away scoring threat. Net assessment: home win is the clear modal outcome, draw the credible secondary, away win a tail risk. Forecast: home 0.62 / draw 0.23 / away 0.15, medium confidence given the two-round season sample and Lyon's European midweek load.",
  "id": "daily-20260903T000536Z-m001",
  "case_id": "daily-20260903T000536Z-m001",
  "cutoff_at": "2026-09-03T00:12:24+00:00"
}
```

### Evidence Items
[1] Lyon sit 5th with 4 points after two Ligue 1 rounds (2-0 win at Toulouse, 1-1 home draw vs Le Havre), a steady if unspectacular start under Paulo Fonseca. (Source: ESPN, URL: https://www.espn.com/soccer/team/results/_/id/167/lyon, Published: 2026-08-30T00:00:00Z)
[2] Auxerre are 18th with 0 points after two rounds, losing 2-5 at Lens and 1-3 at home to Angers, conceding 8 goals in two matches. (Source: ESPN, URL: https://www.espn.com/soccer/team/results/_/id/172/aj-auxerre, Published: 2026-08-30T00:00:00Z)
[3] Auxerre carry an extensive absentee list into this fixture: Makosso suspended (red card), Sierralta, Sekou Fofana (groin), Okoh and Diousse (cruciate ligament, out long-term), Senaya (hamstring) and Siwe (thigh) all unavailable, gutting their defensive and midfield depth. (Source: Starting11, URL: https://starting11.com/fixtures/lyon-vs-auxerre, Published: 2026-09-02T00:00:00Z)
[4] Lyon are unbeaten in their last seven home league matches against Auxerre (five wins), and won the most recent meeting 3-2 in April 2026; all-time H2H since 2003 reads Lyon 15 wins, 7 draws, Auxerre 3 wins. (Source: AiScore, URL: https://m.aiscore.com/head-to-head/soccer-aj-auxerre-vs-lyon, Published: 2026-09-01T00:00:00Z)
[5] Lyon were eliminated from the Champions League qualifying playoff by Fenerbahce (1-2 home loss Aug 26 after 1-1 away), a midweek high-intensity European tie five days before this match that also carries a morale cost. (Source: ESPN, URL: https://www.espn.com/soccer/team/results/_/id/167/lyon, Published: 2026-08-27T00:00:00Z)
[6] Auxerre have scored at least 2 goals in each of their last 4 away Ligue 1 matches, indicating their attack (Namaso, Faivre, Labeau-Lascary) remains productive even when results go against them. (Source: Forebet, URL: https://www.forebet.com/en/football/matches/lyon-auxerre-2495946, Published: 2026-09-01T00:00:00Z)
[7] Lyon's predicted XI (Greif; Athekame, Bacher, Niakhate, Tagliafico; Bidstrup, Morton; Nuamah, Tolisso, Boudache; Openda) is close to full strength, with only Duranville (muscle) among notable absences and Niakhate/Maitland-Niles merely doubtful. (Source: FotMob, URL: https://www.fotmob.com/matches/auxerre-vs-lyon/2s1i32, Published: 2026-09-02T00:00:00Z)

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
  "case_id": "daily-20260903T000536Z-m001",
  "judge_id": "judge-a",
  "packet_digest": "sha256:2e1a2be2f5480b9ed888f7d08279010656e175a25e04cb130e5ecac6a7696fe6",
  "label": "CLEAR | WATCH | VETO",
  "confidence": 0.0,
  "material_evidence_ids": [],
  "rationale": "..."
}
```
