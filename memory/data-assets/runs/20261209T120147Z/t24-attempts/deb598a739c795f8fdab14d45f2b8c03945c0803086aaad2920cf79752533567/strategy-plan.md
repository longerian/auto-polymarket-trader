# Daily strategy plan 20261209T120147Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: AS Omónoia Leukosías vs Celtic FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-10T15:45:00Z; strategy would be born-expired

## m002: AZ vs SK Puntigamer Sturm Graz

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-10T15:45:00Z; strategy would be born-expired

## m003: Ararat-Armenia FA vs NEC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-10T15:45:00Z; strategy would be born-expired

## m004: Jagiellonia Białystok vs Crystal Palace FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-10T15:45:00Z; strategy would be born-expired

## m005: MH Hapoel Be'er Sheva vs Juventus FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-10T15:45:00Z; strategy would be born-expired

## m006: NK Celje vs Olympiakós SFP

Decision: NO_TRADE
Research: invalid
- Blocker: Missing verified point-in-time team features: the delivered FootballFeatureSnapshotV1 block carried metadata only, leaving Elo, recent form, injuries, and lineup status unknown at decision time.
- Blocker: External research channels failed (Brave web_search provider_error; web_fetch blocked by private-IP SSRF guard), so no independent pre-match reports could verify team state.
- Blocker: Forecast is prior-dominated rather than evidence-backed; confidence is low and the assessment should not authorize an automated trade.

## m007: Olympique de Marseille vs RC Celta de Vigo

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m008: RSC Anderlecht vs TSG 1899 Hoffenheim

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m009: Stade Rennais FC 1901 vs GNK Dinamo Zagreb

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-10T15:45:00Z; strategy would be born-expired

## m010: AC Milan vs Sunderland AFC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.56 | 0.52 | 5 | 10.63 | 1.00 | 30.41881 | 24.335048 | 6.083762 | 4.546238 |
| conservative | NO TRADE | home | 0.56 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261209T120147Z-m010-t24-deb598a739c7-1_1_1-conservative --approve
```

## m011: AFC Bournemouth vs FC Viktoria Plzeň

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m012: Bayer 04 Leverkusen vs Beşiktaş JK

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.65 | 0.7 | 5 | 9.20 | 1.00 | 30.42325 | 24.338600 | 6.084650 | 3.115350 |
- conservative blocker: approved maximum price exceeded
| conservative | NO TRADE | home | 0.65 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m013: FC Red Bull Salzburg vs AC Sparta Praha

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m014: KKS Lech Poznań vs Ferencvárosi TC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m015: Olympique Lyonnais vs RU Saint-Gilloise

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m016: PFK Levski Sofia vs Lillestrøm SK

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.57 | 0.56 | 5 | 10.45 | 1.00 | 30.422825 | 24.338260 | 6.084565 | 4.365435 |
| conservative | NO TRADE | home | 0.57 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261209T120147Z-m016-t24-deb598a739c7-1_1_1-conservative --approve
```

## m017: Real Sociedad de Fútbol vs SC União Torreense

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m018: Sport Lisboa e Benfica vs OFI

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.87 | 0.89 | 5 | 6.95 | 1.00 | 30.429015 | 24.343212 | 6.085803 | 0.864197 |
- conservative blocker: approved maximum price exceeded
| conservative | NO TRADE | home | 0.87 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live
