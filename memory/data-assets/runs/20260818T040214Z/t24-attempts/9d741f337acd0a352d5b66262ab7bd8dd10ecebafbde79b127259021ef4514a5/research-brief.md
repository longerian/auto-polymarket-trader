# Codex T-24 research brief 20260818T040214Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015. If one run cannot finish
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

- m015: Vancouver Whitecaps FC vs Houston Dynamo (mls; kickoff 2026-08-20T10:30:00+08:00)
- m012: Seattle Sounders FC vs Austin FC (mls; kickoff 2026-08-20T09:30:00+08:00)
- m001: Columbus Crew vs CF Montréal (mls; kickoff 2026-08-20T07:30:00+08:00)
- m009: Minnesota United FC vs Atlanta United FC (mls; kickoff 2026-08-20T08:30:00+08:00)
- m011: Real Salt Lake vs FC Dallas (mls; kickoff 2026-08-20T09:30:00+08:00)
- m003: FC Cincinnati vs New York City FC (mls; kickoff 2026-08-20T07:30:00+08:00)
- m008: Sporting Kansas City vs St. Louis City SC (mls; kickoff 2026-08-20T08:00:00+08:00)
- m014: Portland Timbers vs San Diego FC (mls; kickoff 2026-08-20T10:30:00+08:00)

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

- m001 (mls; Columbus Crew vs CF Montréal): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m002 (mls; D.C. United SC vs New England Revolution): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m003 (mls; FC Cincinnati vs New York City FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m004 (mls; New York Red Bulls vs Nashville SC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m005 (mls; Orlando City SC vs Chicago Fire FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m006 (mls; Philadelphia Union vs Inter Miami CF): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m007 (mls; Toronto FC vs Charlotte FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m008 (mls; Sporting Kansas City vs St. Louis City SC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m009 (mls; Minnesota United FC vs Atlanta United FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m010 (mls; Colorado Rapids SC vs Los Angeles FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m011 (mls; Real Salt Lake vs FC Dallas): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m012 (mls; Seattle Sounders FC vs Austin FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m013 (mls; Los Angeles Galaxy vs San Jose Earthquakes): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m014 (mls; Portland Timbers vs San Diego FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m015 (mls; Vancouver Whitecaps FC vs Houston Dynamo): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats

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
