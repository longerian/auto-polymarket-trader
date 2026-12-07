# Codex T-24 research brief 20260822T000640Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015, m016, m017, m018, m019, m020, m021, m022, m023, m024, m025, m026, m027, m028, m029, m030, m031, m032, m033. If one run cannot finish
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

- m027: Elche CF vs FC Barcelona (lal; kickoff 2026-08-24T03:30:00+08:00)
- m005: Vancouver Whitecaps FC vs FC Dallas (mls; kickoff 2026-08-23T09:30:00+08:00)
- m013: Manchester City FC vs AFC Bournemouth (epl; kickoff 2026-08-23T21:00:00+08:00)
- m018: Frosinone Calcio vs Juventus FC (sea; kickoff 2026-08-24T00:30:00+08:00)
- m009: CF Cruz Azul vs Atlas FC (mex; kickoff 2026-08-23T11:00:00+08:00)
- m006: Los Angeles FC vs Portland Timbers (mls; kickoff 2026-08-23T10:30:00+08:00)
- m021: Paris Saint-Germain FC vs Stade Rennais FC 1901 (fl1; kickoff 2026-08-24T02:45:00+08:00)
- m022: Atalanta BC vs US Sassuolo Calcio (sea; kickoff 2026-08-24T02:45:00+08:00)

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

- m001 (mls; Austin FC vs Philadelphia Union): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m002 (mls; Nashville SC vs Columbus Crew): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m003 (mls; St. Louis City SC vs Houston Dynamo): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m004 (mex; Club Puebla vs Club Santos Laguna): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m005 (mls; Vancouver Whitecaps FC vs FC Dallas): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m006 (mls; Los Angeles FC vs Portland Timbers): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m007 (mls; San Diego FC vs Colorado Rapids SC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m008 (mls; San Jose Earthquakes vs Minnesota United FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m009 (mex; CF Cruz Azul vs Atlas FC): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m010 (kor; Daejeon Hana Citizen FC vs Gangwon FC): languages: Korean, English only as a supplement; useful local query terms: 부상, 결장, 출전 정지, 예상 선발, 선발 명단, 기자회견, 경기 프리뷰; source focus: K League and both clubs' Korean pages, then Korean local sports media
- m011 (kor; Gwangju FC vs Incheon United FC): languages: Korean, English only as a supplement; useful local query terms: 부상, 결장, 출전 정지, 예상 선발, 선발 명단, 기자회견, 경기 프리뷰; source focus: K League and both clubs' Korean pages, then Korean local sports media
- m012 (epl; Brighton & Hove Albion FC vs Aston Villa FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m013 (epl; Manchester City FC vs AFC Bournemouth): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m014 (fl1; Angers SCO vs Lille OSC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m015 (lal; Club Atlético de Madrid vs Villarreal CF): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m016 (fl1; Le Havre AC vs AS Monaco FC): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m017 (epl; Newcastle United FC vs Liverpool FC): languages: English; useful local query terms: injury news, suspension, predicted lineup, press conference, team news; source focus: Premier League and both clubs' official team-news pages
- m018 (sea; Frosinone Calcio vs Juventus FC): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m019 (sea; Venezia FC vs US Lecce): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m020 (lal; Getafe CF vs Real Racing Club): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m021 (fl1; Paris Saint-Germain FC vs Stade Rennais FC 1901): languages: French, English; useful local query terms: blesses, absents, suspendus, composition probable, conference de presse; source focus: Ligue 1 and both clubs' French-language official pages
- m022 (sea; Atalanta BC vs US Sassuolo Calcio): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m023 (sea; Torino FC vs AC Milan): languages: Italian, English; useful local query terms: infortunati, squalificati, probabile formazione, convocati, conferenza stampa; source focus: Lega Serie A and both clubs' Italian-language official pages
- m024 (bra; EC Vitória vs EC Bahia): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m025 (bra; Red Bull Bragantino vs Grêmio FBPA): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m026 (bra; SE Palmeiras vs CR Vasco da Gama): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m027 (lal; Elche CF vs FC Barcelona): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m028 (mls; New England Revolution vs New York City FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m029 (bra; Associação Chapecoense de Futebol vs São Paulo FC): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m030 (bra; Santos FC vs Mirassol FC): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m031 (bra; Coritiba FBC vs SC Corinthians Paulista): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m032 (mex; Atlético San Luis vs CF Pachuca): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m033 (mls; Atlanta United FC vs Sporting Kansas City): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats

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
