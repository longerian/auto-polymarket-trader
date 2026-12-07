# Daily strategy plan 20260904T120149Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: ACF Fiorentina vs Torino FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-09-05T11:00:00Z; strategy would be born-expired

## m002: Bayer 04 Leverkusen vs 1. FC Union Berlin

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.68 | 0.68 | 5 | 11.19 | 1.00 | 38.0460 | 30.436800 | 7.609200 | 3.580800 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260904T120149Z-m002-t24-5e7b95136b14-1_1_1-conservative --approve
```

## m003: Borussia Mönchengladbach vs SV 07 Elversberg

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.51 | 0.51 | 5 | 7.46 | 0.50 | 19.0230 | 15.218400 | 3.804600 | 3.655400 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260904T120149Z-m003-t24-5e7b95136b14-1_1_1-conservative --approve
```

## m004: SC Paderborn 07 vs SC Freiburg

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.49 | 0.49 | 5 | 7.77 | 0.50 | 19.0365 | 15.229200 | 3.807300 | 3.962700 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260904T120149Z-m004-t24-5e7b95136b14-1_1_1-conservative --approve
```

## m005: SV Werder Bremen vs RB Leipzig

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.56 | 0.56 | 5 | 13.59 | 1.00 | 38.0520 | 30.441600 | 7.610400 | 5.979600 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260904T120149Z-m005-t24-5e7b95136b14-1_1_1-conservative --approve
```

## m006: TSG 1899 Hoffenheim vs BV Borussia 09 Dortmund

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m007: Brentford FC vs Sunderland AFC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.59 | 0.59 | 5 | 12.90 | 1.00 | 38.0550 | 30.444000 | 7.611000 | 5.289000 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260904T120149Z-m007-t24-5e7b95136b14-1_1_1-conservative --approve
```

## m008: Brighton & Hove Albion FC vs Leeds United FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.49 | 0.49 | 5 | 7.77 | 0.50 | 19.0365 | 15.229200 | 3.807300 | 3.962700 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260904T120149Z-m008-t24-5e7b95136b14-1_1_1-conservative --approve
```

## m009: Fulham FC vs Crystal Palace FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m010: Manchester City FC vs Coventry City FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 34.249800 + 7.610400 > 40
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 7.610400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.84 | 0.84 | 5 | 9.06 | 1.00 | 38.0520 | 30.441600 | 7.610400 | 1.449600 |

## m011: Nottingham Forest FC vs Tottenham Hotspur FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m012: Athletic Club vs Club Atlético de Madrid

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m013: Racing Club de Lens vs FC Lorient

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 34.249800 + 7.609800 > 40
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 7.609800 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.66 | 0.66 | 5 | 11.53 | 1.00 | 38.0490 | 30.439200 | 7.609800 | 3.920200 |

## m014: FC Internazionale Milano vs SSC Napoli

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 34.249800 + 7.614000 > 40
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 7.614000 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.6 | 0.6 | 5 | 12.69 | 1.00 | 38.0700 | 30.456000 | 7.614000 | 5.076000 |

## m015: FC Schalke 04 vs FC Bayern München

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 34.249800 + 7.611000 > 40
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 7.611000 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.86 | 0.86 | 5 | 8.85 | 1.00 | 38.0550 | 30.444000 | 7.611000 | 1.239000 |

## m016: Hull City AFC vs Aston Villa FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 3.805400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.53 | 0.53 | 5 | 7.18 | 0.50 | 19.0270 | 15.221600 | 3.805400 | 3.374600 |

## m017: Rayo Vallecano de Madrid vs Real Racing Club

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m018: Le Havre AC vs Stade Brestois 29

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m019: OGC Nice vs Le Mans FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 3.805400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.53 | 0.53 | 5 | 7.18 | 0.50 | 19.0270 | 15.221600 | 3.805400 | 3.374600 |

## m020: AS Roma vs Atalanta BC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 34.249800 + 7.610400 > 40
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 7.610400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.56 | 0.56 | 5 | 13.59 | 1.00 | 38.0520 | 30.441600 | 7.610400 | 5.979600 |

## m021: Villarreal CF vs RC Deportivo A Coruña

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 34.249800 + 7.609800 > 40
- Blocker: unresolved portfolio risk budget would be exceeded: 60.884600 + 7.609800 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.66 | 0.66 | 5 | 11.53 | 1.00 | 38.0490 | 30.439200 | 7.609800 | 3.920200 |
