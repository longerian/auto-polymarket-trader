# Codex T-24 research brief 20261208T000720Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010. If one run cannot finish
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

- m007: Liverpool FC vs FC Porto (ucl; kickoff 2026-12-10T04:00:00+08:00)
- m002: ŠK Slovan Bratislava vs FK Shakhtar Donetsk (ucl; kickoff 2026-12-10T01:45:00+08:00)
- m010: VfB Stuttgart vs Lille OSC (ucl; kickoff 2026-12-10T04:00:00+08:00)
- m008: PSV vs Club Atlético de Madrid (ucl; kickoff 2026-12-10T04:00:00+08:00)
- m004: Arsenal FC vs Real Madrid CF (ucl; kickoff 2026-12-10T04:00:00+08:00)
- m003: Rayo Vallecano de Madrid vs Athletic Club (lal; kickoff 2026-12-10T03:00:00+08:00)
- m006: LASK Linz vs Fenerbahçe SK (ucl; kickoff 2026-12-10T04:00:00+08:00)
- m009: Racing Club de Lens vs FK Bodø/Glimt (ucl; kickoff 2026-12-10T04:00:00+08:00)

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

- m001 (ucl; Real Betis Balompié vs Como 1907): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m002 (ucl; ŠK Slovan Bratislava vs FK Shakhtar Donetsk): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m003 (lal; Rayo Vallecano de Madrid vs Athletic Club): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m004 (ucl; Arsenal FC vs Real Madrid CF): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m005 (ucl; BV Borussia 09 Dortmund vs FC Internazionale Milano): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m006 (ucl; LASK Linz vs Fenerbahçe SK): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m007 (ucl; Liverpool FC vs FC Porto): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m008 (ucl; PSV vs Club Atlético de Madrid): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m009 (ucl; Racing Club de Lens vs FK Bodø/Glimt): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m010 (ucl; VfB Stuttgart vs Lille OSC): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting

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
