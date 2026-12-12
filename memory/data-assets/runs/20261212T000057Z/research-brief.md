# Codex T-24 research brief 20261212T000057Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015, m016, m017, m018, m019. If one run cannot finish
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

- m019: Real Madrid CF vs CA Osasuna (lal; kickoff 2026-12-14T04:00:00+08:00)
- m007: FC Internazionale Milano vs Torino FC (sea; kickoff 2026-12-13T22:00:00+08:00)
- m002: Club Atlético de Madrid vs Valencia CF (lal; kickoff 2026-12-13T21:00:00+08:00)
- m013: Parma Calcio 1913 vs ACF Fiorentina (sea; kickoff 2026-12-14T01:00:00+08:00)
- m014: Real Sociedad de Fútbol vs Getafe CF (lal; kickoff 2026-12-14T01:30:00+08:00)
- m003: Arsenal FC vs AFC Bournemouth (epl; kickoff 2026-12-13T22:00:00+08:00)
- m004: Brighton & Hove Albion FC vs Everton FC (epl; kickoff 2026-12-13T22:00:00+08:00)
- m011: TSG 1899 Hoffenheim vs FC Bayern München (bun; kickoff 2026-12-14T00:30:00+08:00)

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
7. Optional `confirmation_conditions` (T-24 only, #658): you may attach explicit live-confirmation conditions to a candidate as a list of `{condition_id, description, severity, evidence_key}` objects. `severity` is the preset action when the condition is VIOLATED on later observable evidence and must be `downgrade` or `abstain`; `evidence_key` must be one of `lineups`, `injuries`, or `weather`. Every condition must reference a concretely observable pre-kickoff fact — which starters are confirmed (rotation size / key absences vs your expected XI), an injury or suspension added or removed relative to this report, or venue weather worsening to a stated threshold — because the T-40~T-30 live gate re-checks these against structured warehouse observations. A condition whose evidence is missing at decision time downgrades (never abstains). Omit the field entirely when no condition applies; do not attach vague or unobservable conditions.

## Candidate local-language plans

- m001 (sea; SS Lazio vs AS Roma): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m002 (lal; Club Atlético de Madrid vs Valencia CF): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m003 (epl; Arsenal FC vs AFC Bournemouth): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m004 (epl; Brighton & Hove Albion FC vs Everton FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m005 (epl; Sunderland AFC vs Nottingham Forest FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m006 (fl1; FC Lorient vs Lille OSC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m007 (sea; FC Internazionale Milano vs Torino FC): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m008 (bun; 1. FSV Mainz 05 vs SC Freiburg): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m009 (lal; RC Deportivo A Coruña vs Athletic Club): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m010 (fl1; Stade Rennais FC 1901 vs AS Monaco FC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m011 (bun; TSG 1899 Hoffenheim vs FC Bayern München): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m012 (epl; Coventry City FC vs Aston Villa FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m013 (sea; Parma Calcio 1913 vs ACF Fiorentina): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m014 (lal; Real Sociedad de Fútbol vs Getafe CF): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m015 (bun; SV Werder Bremen vs Bayer 04 Leverkusen): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m016 (epl; Crystal Palace FC vs Manchester United FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m017 (fl1; Olympique Lyonnais vs Olympique de Marseille): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m018 (sea; SSC Napoli vs AC Milan): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m019 (lal; Real Madrid CF vs CA Osasuna): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages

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
  "summary": "concise conclusion",
  "confirmation_conditions": [
    {
      "condition_id": "no-new-key-absence",
      "description": "no new injury or suspension vs this report for the preferred side's expected XI",
      "severity": "downgrade",
      "evidence_key": "injuries"
    }
  ]
}
```

The `confirmation_conditions` field is optional (omit it entirely when no
condition applies; T-2 research never writes it) — see source-process item 7
for the contract.
