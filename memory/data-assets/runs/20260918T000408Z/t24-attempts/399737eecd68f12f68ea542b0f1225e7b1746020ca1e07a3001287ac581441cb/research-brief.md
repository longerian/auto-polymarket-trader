# Codex T-24 research brief 20260918T000408Z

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

- m021: Sevilla FC vs FC Barcelona (lal; kickoff 2026-09-20T03:00:00+08:00)
- m009: Newcastle United FC vs Hull City AFC (epl; kickoff 2026-09-19T22:00:00+08:00)
- m014: Nottingham Forest FC vs Coventry City FC (epl; kickoff 2026-09-20T00:30:00+08:00)
- m010: Athletic Club vs Deportivo Alavés (lal; kickoff 2026-09-19T22:15:00+08:00)
- m007: Brighton & Hove Albion FC vs Arsenal FC (epl; kickoff 2026-09-19T22:00:00+08:00)
- m019: Toulouse FC vs Le Havre AC (fl1; kickoff 2026-09-20T02:45:00+08:00)
- m015: RC Celta de Vigo vs Real Racing Club (lal; kickoff 2026-09-20T00:30:00+08:00)
- m008: Everton FC vs Ipswich Town FC (epl; kickoff 2026-09-19T22:00:00+08:00)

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

- m001 (sea; Bologna FC 1909 vs Torino FC): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m002 (sea; Udinese Calcio vs Cagliari Calcio): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m003 (bun; Borussia Mönchengladbach vs 1. FSV Mainz 05): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m004 (bun; Eintracht Frankfurt vs SC Freiburg): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m005 (bun; Hamburger SV vs 1. FC Köln): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m006 (bun; SV Werder Bremen vs FC Augsburg): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m007 (epl; Brighton & Hove Albion FC vs Arsenal FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m008 (epl; Everton FC vs Ipswich Town FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m009 (epl; Newcastle United FC vs Hull City AFC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m010 (lal; Athletic Club vs Deportivo Alavés): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m011 (fl1; Paris FC vs RC Strasbourg Alsace): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m012 (sea; AS Roma vs FC Internazionale Milano): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m013 (bun; VfB Stuttgart vs BV Borussia 09 Dortmund): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m014 (epl; Nottingham Forest FC vs Coventry City FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m015 (lal; RC Celta de Vigo vs Real Racing Club): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m016 (fl1; Angers SCO vs ES Troyes AC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m017 (fl1; Le Mans FC vs FC Lorient): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m018 (fl1; Olympique Lyonnais vs Stade Rennais FC 1901): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m019 (fl1; Toulouse FC vs Le Havre AC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m020 (sea; Venezia FC vs SS Lazio): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m021 (lal; Sevilla FC vs FC Barcelona): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages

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
