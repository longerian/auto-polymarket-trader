# Codex T-24 research brief 20260815T120805Z

Research these candidates thoroughly: m001, m002, m003, m004, m005, m006, m007, m008, m009, m010, m011, m012, m013, m014, m015, m016. If one run cannot finish
all candidates, complete a smaller subset well and leave the rest missing for the
next run. Do not create a shallow low-confidence file merely to mark a candidate
complete.

## Automation priority batch

An unattended occurrence must complete at most the first three unfinished
candidates from this batch before considering any lower-priority candidate. The
order favors clearer current market leadership and then an earlier kickoff so
bounded-loss strategy has a realistic chance to pass its deterministic market
strength gate.

- m014: Club Santos Laguna vs CD Guadalajara (mex; kickoff 2026-08-17T09:10:00+08:00)
- m012: CF América vs Atlético San Luis (mex; kickoff 2026-08-17T07:00:00+08:00)
- m009: Chicago Fire FC vs Portland Timbers (mls; kickoff 2026-08-17T06:00:00+08:00)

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

- m001 (bra; Associação Chapecoense de Futebol vs EC Bahia): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m002 (lal; Real Racing Club vs Villarreal CF): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m003 (lal; RCD Espanyol de Barcelona vs Levante UD): languages: Spanish, English; useful local query terms: lesionados, bajas, sancionados, alineacion probable, rueda de prensa; source focus: LaLiga and both clubs' Spanish-language official pages
- m004 (mex; Pumas de la UNAM vs Querétaro FC): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m005 (bra; CA Mineiro vs Grêmio FBPA): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m006 (bra; CR Vasco da Gama vs Santos FC): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m007 (bra; EC Vitória vs Botafogo FR): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m008 (bra; Mirassol FC vs CR Flamengo): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m009 (mls; Chicago Fire FC vs Portland Timbers): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m010 (mls; New York City FC vs Philadelphia Union): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m011 (bra; SC Corinthians Paulista vs Cruzeiro EC): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m012 (mex; CF América vs Atlético San Luis): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m013 (mls; Austin FC vs FC Dallas): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m014 (mex; Club Santos Laguna vs CD Guadalajara): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media
- m015 (mls; Seattle Sounders FC vs Vancouver Whitecaps FC): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m016 (mex; Club Tijuana vs CF Cruz Azul): languages: Spanish, English only as a supplement; useful local query terms: lesionados, bajas, suspendidos, alineacion probable, convocatoria, conferencia de prensa, previa; source focus: official Liga MX fixture/disciplinary pages and both clubs' Spanish official squad, medical, press-conference, and match-news pages; then reliable Mexican sports media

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
