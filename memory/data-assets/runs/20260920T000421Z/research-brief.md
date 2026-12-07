# Codex T-24 research brief 20260920T000421Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015, m016, m017, m018, m019, m020. If one run cannot finish
all candidates, complete a smaller subset well and leave the rest missing for the
next run. Do not create a shallow low-confidence file merely to mark a candidate
complete.

## Automation priority batch

An unattended occurrence must complete only the unfinished candidates
listed in the machine-readable `scan_batch.batch_keys` field of the
`daily-run --source automation --json` output — the bounded occurrence
batch (at most 8 candidates, derived from the priority order
below). Each written `research/<candidate-key>.json` file is a durable
checkpoint: never redo a candidate whose file already exists; the next
occurrence resumes from the remaining set. The order below places any
candidate whose usable cutoff (kickoff − 60s) falls before the NEXT
scheduled base occurrence (every 12h at 08:00/20:00 Beijing) FIRST —
this occurrence is its last serviceable slot — then orders by clearer
current market leadership and an earlier kickoff so bounded-loss
strategy has a realistic chance to pass its deterministic market
strength gate.

- m002: Getafe CF vs Málaga CF (lal; kickoff 2026-09-20T20:00:00+08:00)
- m001: ACF Fiorentina vs SSC Napoli (sea; kickoff 2026-09-20T18:30:00+08:00)
- m019: AC Milan vs US Lecce (sea; kickoff 2026-09-21T02:45:00+08:00)
- m005: Manchester City FC vs Sunderland AFC (epl; kickoff 2026-09-20T21:00:00+08:00)
- m018: Olympique de Marseille vs Paris Saint-Germain FC (fl1; kickoff 2026-09-21T02:45:00+08:00)
- m016: Villarreal CF vs Levante UD (lal; kickoff 2026-09-21T00:30:00+08:00)
- m007: Frosinone Calcio vs Como 1907 (sea; kickoff 2026-09-20T21:00:00+08:00)
- m017: SC Paderborn 07 vs TSG 1899 Hoffenheim (bun; kickoff 2026-09-21T01:30:00+08:00)

## Required source process

1. Find each team's official local-language name from the league or club site.
2. Search the competition's primary local language before supplementing in
   English. Check the league and both clubs before aggregators.
3. Use this source ladder: official league/club and disciplinary pages; reliable
   local beat or major local sports reporting; independent form/statistics;
   venue weather and the published schedule for travel/rest context.
4. Betting previews and prediction sites may provide a contrary lead, but a
   single prediction site is never sufficient evidence for medium/high confidence.
5. At T-24, a confirmed lineup is normally unavailable. Do not veto solely for that reason when current availability, a reliable expected lineup, and both teams' match-cycle reporting have been checked. Weather or travel need not have a dedicated news article:
   verify them from forecast, venue, and schedule data and report only material
   effects.
6. Target at least three material evidence items from at least two independent
   publishers, including a primary/local source when available. A genuine full
   search that remains thin should use low confidence plus `limitations`; a
   time-limited or incomplete search should remain unfinished instead.

## Candidate local-language plans

- m001 (sea; ACF Fiorentina vs SSC Napoli): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m002 (lal; Getafe CF vs Málaga CF): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m003 (epl; AFC Bournemouth vs Liverpool FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m004 (epl; Leeds United FC vs Crystal Palace FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m005 (epl; Manchester City FC vs Sunderland AFC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m006 (fl1; AJ Auxerre vs Stade Brestois 29): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m007 (sea; Frosinone Calcio vs Como 1907): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m008 (sea; Parma Calcio 1913 vs Genoa CFC): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m009 (bun; Bayer 04 Leverkusen vs RB Leipzig): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m010 (lal; Club Atlético de Madrid vs Real Madrid CF): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m011 (fl1; OGC Nice vs Lille OSC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m012 (bun; FC Schalke 04 vs SV 07 Elversberg): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m013 (epl; Fulham FC vs Manchester United FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m014 (sea; Juventus FC vs Atalanta BC): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m015 (lal; RC Deportivo A Coruña vs Real Betis Balompié): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m016 (lal; Villarreal CF vs Levante UD): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m017 (bun; SC Paderborn 07 vs TSG 1899 Hoffenheim): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m018 (fl1; Olympique de Marseille vs Paris Saint-Germain FC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m019 (sea; AC Milan vs US Lecce): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m020 (lal; Valencia CF vs Real Sociedad de Fútbol): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages

Use Codex web access; do not invent sources or probabilities. Save each result
as `research/<candidate-key>.json` with this contract:

```json
{
  "market_id": "full market ID from candidates.json",
  "researched_at": "UTC ISO-8601 timestamp",
  "ranking": ["home", "draw", "away"],
  "confidence": "high",
  "market_consistency": "aligned",
  "evidence": [
    {
      "claim": "evidence claim",
      "source_url": "https://source.example/item",
      "source_name": "source name",
      "published_at": "UTC ISO-8601 timestamp",
      "supports": "home",
      "reliability_note": "why this source is usable"
    }
  ],
  "veto_reasons": [],
  "limitations": ["non-material uncertainty or source limitation"],
  "contrary_case": "strongest evidence against the preferred result",
  "summary": "concise conclusion"
}
```
