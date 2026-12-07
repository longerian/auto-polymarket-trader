# Daily strategy plan 20260906T000458Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Everton FC vs Manchester United FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-06T11:00:00Z; strategy would be born-expired

## m002: ES Troyes AC vs RC Strasbourg Alsace

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.3909, gap=0.0609

## m003: Frosinone Calcio vs Venezia FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3731, gap=0.0199

## m004: Parma Calcio 1913 vs AC Monza

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is ambiguous

## m005: Hamburger SV vs 1. FSV Mainz 05

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.3970, gap=0.0704

## m006: Valencia CF vs FC Barcelona

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-06T12:15:00Z; strategy would be born-expired

## m007: Angers SCO vs Stade Rennais FC 1901

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-06T13:15:00Z; strategy would be born-expired

## m008: Eintracht Frankfurt vs FC Augsburg

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-06T13:30:00Z; strategy would be born-expired

## m009: Arsenal FC vs Chelsea FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-06T13:30:00Z; strategy would be born-expired

## m010: Bologna FC 1909 vs US Sassuolo Calcio

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-06T14:00:00Z; strategy would be born-expired

## m011: Deportivo Alavés vs CA Osasuna

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4129, gap=0.0995

## m012: Málaga CF vs Levante UD

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3970, gap=0.0905

## m013: Olympique de Marseille vs Paris FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-06T16:45:00Z; strategy would be born-expired

## m014: Juventus FC vs AC Milan

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m015: RCD Espanyol de Barcelona vs Sevilla FC

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.4171, gap=0.1206

## m016: Cagliari Calcio vs US Lecce

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.48 | 0.48 | 5 | 7.93 | 0.50 | 19.0320 | 15.225600 | 3.806400 | 4.123600 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260906T000458Z-m016-t24-617364c2f675-1_1_1-conservative --approve
```

## m017: Getafe CF vs RC Celta de Vigo

Decision: NO_TRADE
Research: invalid
- Blocker: total_data_outage: all external web search and fetch channels failed during research window (DNS resolution blocked to private/internal IPs, consistent with known Clash TUN exogenous network boundary); no current-season form, squad, injury, or lineup data could be retrieved
- Blocker: no_live_data: forecast is based solely on structural/historical knowledge of the two clubs with zero visibility into 2026-27 La Liga season state
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.3869, gap=0.0503

## m018: Udinese Calcio vs SS Lazio

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.3532, gap=0.0199

## m019: Elche CF vs Real Sociedad de Fútbol

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.43 | 0.43 | 5 | 8.85 | 0.50 | 19.0275 | 15.222000 | 3.805500 | 5.044500 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260906T000458Z-m019-t24-617364c2f675-1_1_1-conservative --approve
```
