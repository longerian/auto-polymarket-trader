# Codex T-24 research brief 20260820T040251Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007. If one run cannot finish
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
scheduled base occurrence (every 6h at 00/06/12/18) FIRST —
this occurrence is its last serviceable slot — then orders by clearer
current market leadership and an earlier kickoff so bounded-loss
strategy has a realistic chance to pass its deterministic market
strength gate.

- m002: Arsenal FC vs Coventry City FC (epl; kickoff 2026-08-22T03:00:00+08:00)
- m005: Tigres de la UANL vs Atlante FC (mex; kickoff 2026-08-22T09:00:00+08:00)
- m001: Olympique de Marseille vs RC Strasbourg Alsace (fl1; kickoff 2026-08-22T02:45:00+08:00)
- m007: Querétaro FC vs Deportivo Toluca FC (mex; kickoff 2026-08-22T11:10:00+08:00)
- m006: FC Juárez vs CF América (mex; kickoff 2026-08-22T11:00:00+08:00)
- m003: Real Betis Balompié vs Real Sociedad de Fútbol (lal; kickoff 2026-08-22T03:00:00+08:00)
- m004: Club León FC vs CF Monterrey (mex; kickoff 2026-08-22T09:00:00+08:00)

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

- m001 (fl1; Olympique de Marseille vs RC Strasbourg Alsace): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m002 (epl; Arsenal FC vs Coventry City FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m003 (lal; Real Betis Balompié vs Real Sociedad de Fútbol): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m004 (mex; Club León FC vs CF Monterrey): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m005 (mex; Tigres de la UANL vs Atlante FC): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m006 (mex; FC Juárez vs CF América): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m007 (mex; Querétaro FC vs Deportivo Toluca FC): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media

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
