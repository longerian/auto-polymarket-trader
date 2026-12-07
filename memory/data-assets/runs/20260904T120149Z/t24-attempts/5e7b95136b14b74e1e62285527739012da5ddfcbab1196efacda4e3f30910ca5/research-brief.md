# Codex T-24 research brief 20260904T120149Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015, m016, m017, m018, m019, m020, m021. If one run cannot finish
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

- m015: FC Schalke 04 vs FC Bayern München (bun; kickoff 2026-09-06T00:30:00+08:00)
- m010: Manchester City FC vs Coventry City FC (epl; kickoff 2026-09-05T22:00:00+08:00)
- m002: Bayer 04 Leverkusen vs 1. FC Union Berlin (bun; kickoff 2026-09-05T21:30:00+08:00)
- m013: Racing Club de Lens vs FC Lorient (fl1; kickoff 2026-09-05T23:15:00+08:00)
- m021: Villarreal CF vs RC Deportivo A Coruña (lal; kickoff 2026-09-06T03:00:00+08:00)
- m014: FC Internazionale Milano vs SSC Napoli (sea; kickoff 2026-09-06T00:00:00+08:00)
- m007: Brentford FC vs Sunderland AFC (epl; kickoff 2026-09-05T22:00:00+08:00)
- m005: SV Werder Bremen vs RB Leipzig (bun; kickoff 2026-09-05T21:30:00+08:00)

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

- m001 (sea; ACF Fiorentina vs Torino FC): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m002 (bun; Bayer 04 Leverkusen vs 1. FC Union Berlin): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m003 (bun; Borussia Mönchengladbach vs SV 07 Elversberg): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m004 (bun; SC Paderborn 07 vs SC Freiburg): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m005 (bun; SV Werder Bremen vs RB Leipzig): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m006 (bun; TSG 1899 Hoffenheim vs BV Borussia 09 Dortmund): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m007 (epl; Brentford FC vs Sunderland AFC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m008 (epl; Brighton & Hove Albion FC vs Leeds United FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m009 (epl; Fulham FC vs Crystal Palace FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m010 (epl; Manchester City FC vs Coventry City FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m011 (epl; Nottingham Forest FC vs Tottenham Hotspur FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m012 (lal; Athletic Club vs Club Atlético de Madrid): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m013 (fl1; Racing Club de Lens vs FC Lorient): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m014 (sea; FC Internazionale Milano vs SSC Napoli): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m015 (bun; FC Schalke 04 vs FC Bayern München): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m016 (epl; Hull City AFC vs Aston Villa FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m017 (lal; Rayo Vallecano de Madrid vs Real Racing Club): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m018 (fl1; Le Havre AC vs Stade Brestois 29): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m019 (fl1; OGC Nice vs Le Mans FC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m020 (sea; AS Roma vs Atalanta BC): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m021 (lal; Villarreal CF vs RC Deportivo A Coruña): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages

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
