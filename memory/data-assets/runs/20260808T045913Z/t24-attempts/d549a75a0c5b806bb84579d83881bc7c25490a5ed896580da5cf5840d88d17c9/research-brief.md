# Codex T-24 research brief 20260808T045913Z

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

- m016: CR Flamengo vs EC Vitória (bra; kickoff 2026-08-10T06:30:00+08:00)
- m013: SE Palmeiras vs SC Internacional (bra; kickoff 2026-08-10T03:00:00+08:00)
- m009: Coritiba FBC vs Associação Chapecoense de Futebol (bra; kickoff 2026-08-09T07:30:00+08:00)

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

- m001 (kor; Bucheon FC 1995 vs Gwangju FC): languages: Korean, English only as a supplement; useful local query terms: 부상, 결장, 출전 정지, 예상 선발, 선발 명단, 기자회견, 경기 프리뷰; source focus: K League and both clubs' Korean pages, then Korean local sports media
- m002 (kor; FC Anyang vs Daejeon Hana Citizen FC): languages: Korean, English only as a supplement; useful local query terms: 부상, 결장, 출전 정지, 예상 선발, 선발 명단, 기자회견, 경기 프리뷰; source focus: K League and both clubs' Korean pages, then Korean local sports media
- m003 (kor; Gimcheon Sangmu FC vs FC Seoul): languages: Korean, English only as a supplement; useful local query terms: 부상, 결장, 출전 정지, 예상 선발, 선발 명단, 기자회견, 경기 프리뷰; source focus: K League and both clubs' Korean pages, then Korean local sports media
- m004 (kor; Jeonbuk Hyundai Motors FC vs Jeju SK FC): languages: Korean, English only as a supplement; useful local query terms: 부상, 결장, 출전 정지, 예상 선발, 선발 명단, 기자회견, 경기 프리뷰; source focus: K League and both clubs' Korean pages, then Korean local sports media
- m005 (kor; Pohang Steelers FC vs Ulsan HD FC): languages: Korean, English only as a supplement; useful local query terms: 부상, 결장, 출전 정지, 예상 선발, 선발 명단, 기자회견, 경기 프리뷰; source focus: K League and both clubs' Korean pages, then Korean local sports media
- m006 (bra; Grêmio FBPA vs São Paulo FC): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m007 (mls; New England Revolution vs Houston Dynamo): languages: English, Spanish where the club or local coverage uses it; useful local query terms: MLS player status report, injury report, suspension, predicted lineup, press conference, match preview; source focus: MLS player-status reporting, both club sites, and established local beats
- m008 (bra; Clube do Remo vs CA Mineiro): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m009 (bra; Coritiba FBC vs Associação Chapecoense de Futebol): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m010 (bra; Botafogo FR vs Fluminense FC): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m011 (bra; Cruzeiro EC vs Mirassol FC): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m012 (bra; EC Bahia vs CR Vasco da Gama): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m013 (bra; SE Palmeiras vs SC Internacional): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m014 (bra; Red Bull Bragantino vs SC Corinthians Paulista): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m015 (bra; Santos FC vs CA Paranaense): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media
- m016 (bra; CR Flamengo vs EC Vitória): languages: Portuguese, English only as a supplement; useful local query terms: lesionados, desfalques, suspensos, provavel escalacao, relacionados, coletiva; source focus: CBF/competition and both clubs' Portuguese pages, then Brazilian media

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
