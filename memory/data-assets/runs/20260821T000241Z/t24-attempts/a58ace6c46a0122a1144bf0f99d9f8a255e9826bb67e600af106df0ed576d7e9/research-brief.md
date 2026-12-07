# Codex T-24 research brief 20260821T000241Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015, m016, m017, m018, m019, m020, m021, m022, m023, m024, m025, m026. If one run cannot finish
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

- m007: FC Internazionale Milano vs AC Monza (sea; kickoff 2026-08-23T00:30:00+08:00)
- m024: Inter Miami CF vs Toronto FC (mls; kickoff 2026-08-23T07:30:00+08:00)
- m016: Fluminense FC vs Clube do Remo (bra; kickoff 2026-08-23T03:00:00+08:00)
- m017: RCD Espanyol de Barcelona vs Real Madrid CF (lal; kickoff 2026-08-23T03:30:00+08:00)
- m019: CD Guadalajara vs Club Tijuana (mex; kickoff 2026-08-23T07:07:00+08:00)
- m005: Racing Club de Lens vs AJ Auxerre (fl1; kickoff 2026-08-22T23:15:00+08:00)
- m023: FC Cincinnati vs Seattle Sounders FC (mls; kickoff 2026-08-23T07:30:00+08:00)
- m004: Athletic Club vs Sevilla FC (lal; kickoff 2026-08-22T23:00:00+08:00)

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

- m001 (epl; Everton FC vs Crystal Palace FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m002 (epl; Ipswich Town FC vs Sunderland AFC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m003 (epl; Nottingham Forest FC vs Leeds United FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m004 (lal; Athletic Club vs Sevilla FC): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m005 (fl1; Racing Club de Lens vs AJ Auxerre): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m006 (epl; Brentford FC vs Tottenham Hotspur FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m007 (sea; FC Internazionale Milano vs AC Monza): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m008 (sea; Udinese Calcio vs Como 1907): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m009 (lal; Valencia CF vs RC Celta de Vigo): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m010 (fl1; ES Troyes AC vs Paris FC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m011 (fl1; Le Mans FC vs Stade Brestois 29): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m012 (fl1; OGC Nice vs FC Lorient): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m013 (fl1; Toulouse FC vs Olympique Lyonnais): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m014 (sea; Genoa CFC vs SSC Napoli): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m015 (sea; Parma Calcio 1913 vs Cagliari Calcio): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m016 (bra; Fluminense FC vs Clube do Remo): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m017 (lal; RCD Espanyol de Barcelona vs Real Madrid CF): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m018 (bra; SC Internacional vs CA Mineiro): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m019 (mex; CD Guadalajara vs Club Tijuana): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m020 (bra; Cruzeiro EC vs CR Flamengo): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m021 (mls; CF Montréal vs Los Angeles Galaxy): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m022 (mls; Charlotte FC vs D.C. United SC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m023 (mls; FC Cincinnati vs Seattle Sounders FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m024 (mls; Inter Miami CF vs Toronto FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m025 (mls; New York Red Bulls vs Chicago Fire FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m026 (mls; Orlando City SC vs Real Salt Lake): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats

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
