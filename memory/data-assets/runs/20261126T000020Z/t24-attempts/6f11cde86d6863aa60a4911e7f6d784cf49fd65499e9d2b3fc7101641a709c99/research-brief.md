# Codex T-24 research brief 20261126T000020Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015, m016, m017, m018, m019, m020, m021, m022, m023. If one run cannot finish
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

- m002: FC Red Bull Salzburg vs Ararat-Armenia FA (uel; kickoff 2026-11-27T01:45:00+08:00)
- m012: Juventus FC vs AS Omónoia Leukosías (uel; kickoff 2026-11-27T04:00:00+08:00)
- m015: Olympique Lyonnais vs Lillestrøm SK (uel; kickoff 2026-11-27T04:00:00+08:00)
- m017: Sunderland AFC vs Jagiellonia Białystok (uel; kickoff 2026-11-27T04:00:00+08:00)
- m001: Beşiktaş JK vs MH Hapoel Be'er Sheva (uel; kickoff 2026-11-27T01:45:00+08:00)
- m018: TSG 1899 Hoffenheim vs SK Puntigamer Sturm Graz (uel; kickoff 2026-11-27T04:00:00+08:00)
- m008: RU Saint-Gilloise vs KKS Lech Poznań (uel; kickoff 2026-11-27T01:45:00+08:00)
- m006: Olympique de Marseille vs PFK Levski Sofia (uel; kickoff 2026-11-27T01:45:00+08:00)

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

- m001 (uel; Beşiktaş JK vs MH Hapoel Be'er Sheva): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m002 (uel; FC Red Bull Salzburg vs Ararat-Armenia FA): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m003 (uel; FC Viktoria Plzeň vs Sport Lisboa e Benfica): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m004 (uel; GNK Dinamo Zagreb vs Bayer 04 Leverkusen): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m005 (uel; Olympiakós SFP vs AC Milan): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m006 (uel; Olympique de Marseille vs PFK Levski Sofia): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m007 (uel; RC Celta de Vigo vs AFC Bournemouth): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m008 (uel; RU Saint-Gilloise vs KKS Lech Poznań): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m009 (uel; AC Sparta Praha vs AZ): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m010 (uel; Crystal Palace FC vs Real Sociedad de Fútbol): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m011 (uel; Ferencvárosi TC vs NK Celje): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m012 (uel; Juventus FC vs AS Omónoia Leukosías): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m013 (uel; NEC vs Stade Rennais FC 1901): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m014 (uel; OFI vs RSC Anderlecht): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m015 (uel; Olympique Lyonnais vs Lillestrøm SK): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m016 (uel; SC União Torreense vs Celtic FC): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m017 (uel; Sunderland AFC vs Jagiellonia Białystok): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m018 (uel; TSG 1899 Hoffenheim vs SK Puntigamer Sturm Graz): languages: the league and both clubs' primary local languages, English; useful local query terms: injury/absence, suspension, expected lineup, press conference, match preview; source focus: official competition and club pages first, then reliable local beat reporting
- m019 (bun; SV Werder Bremen vs Borussia Mönchengladbach): languages: German, English; useful local query terms: Verletzte, Ausfaelle, Sperre, voraussichtliche Aufstellung, Pressekonferenz; source focus: Bundesliga and both clubs' German-language official pages
- m020 (fl1; Stade Brestois 29 vs Paris FC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m021 (sea; Venezia FC vs Bologna FC 1909): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m022 (epl; Nottingham Forest FC vs Chelsea FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m023 (lal; Levante UD vs Real Racing Club): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages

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
