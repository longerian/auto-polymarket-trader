# Daily strategy plan 20260911T000548Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Genoa CFC vs Frosinone Calcio

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m002: 1. FSV Mainz 05 vs Eintracht Frankfurt

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.49 | 0.49 | 5 | 7.77 | 0.50 | 19.0365 | 15.229200 | 3.807300 | 3.962700 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260911T000548Z-m002-t24-0b33a73f69c8-1_1_1-conservative --approve
```

## m003: BV Borussia 09 Dortmund vs SC Paderborn 07

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.8 | 0.8 | 5 | 9.51 | 1.00 | 38.0400 | 30.432000 | 7.608000 | 1.902000 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260911T000548Z-m003-t24-0b33a73f69c8-1_1_1-conservative --approve
```

## m004: FC Augsburg vs Bayer 04 Leverkusen

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m005: SC Freiburg vs Borussia Mönchengladbach

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 7.615400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.58 | 0.58 | 5 | 13.13 | 1.00 | 38.0770 | 30.461600 | 7.615400 | 5.514600 |

## m006: TSG 1899 Hoffenheim vs VfB Stuttgart

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.4100, gap=0.0550

## m007: AFC Bournemouth vs Brentford FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3831, gap=0.0299

## m008: Aston Villa FC vs Nottingham Forest FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 3.805500 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.43 | 0.43 | 5 | 8.85 | 0.50 | 19.0275 | 15.222000 | 3.805500 | 5.044500 |

## m009: Chelsea FC vs Hull City AFC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 7.608000 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.8 | 0.8 | 5 | 9.51 | 1.00 | 38.0400 | 30.432000 | 7.608000 | 1.902000 |

## m010: Crystal Palace FC vs Ipswich Town FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 3.806400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.52 | 0.52 | 5 | 7.32 | 0.50 | 19.0320 | 15.225600 | 3.806400 | 3.513600 |

## m011: Liverpool FC vs Fulham FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 7.609200 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.68 | 0.68 | 5 | 11.19 | 1.00 | 38.0460 | 30.436800 | 7.609200 | 3.580800 |

## m012: CA Osasuna vs RCD Espanyol de Barcelona

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 3.807000 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.45 | 0.45 | 5 | 8.46 | 0.50 | 19.0350 | 15.228000 | 3.807000 | 4.653000 |

## m013: RC Strasbourg Alsace vs AS Monaco FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 3.807000 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.45 | 0.45 | 5 | 8.46 | 0.50 | 19.0350 | 15.228000 | 3.807000 | 4.653000 |

## m014: SS Lazio vs AC Milan

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4187, gap=0.1182

## m015: 1. FC Köln vs SV Werder Bremen

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m016: Tottenham Hotspur FC vs Everton FC

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m017: Athletic Club vs Elche CF

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 7.610700 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.69 | 0.69 | 5 | 11.03 | 1.00 | 38.0535 | 30.442800 | 7.610700 | 3.419300 |

## m018: AJ Auxerre vs OGC Nice

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3668, gap=0.0201

## m019: FC Lorient vs Toulouse FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3632, gap=0.0199

## m020: Le Havre AC vs Angers SCO

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3668, gap=0.0302

## m021: Paris FC vs Olympique Lyonnais

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.3731, gap=0.0100

## m022: Atalanta BC vs Cagliari Calcio

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 7.613600 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.62 | 0.62 | 5 | 12.28 | 1.00 | 38.0680 | 30.454400 | 7.613600 | 4.666400 |

## m023: Sunderland AFC vs Arsenal FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 7.611200 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.67 | 0.67 | 5 | 11.36 | 1.00 | 38.0560 | 30.444800 | 7.611200 | 3.748800 |

## m024: Real Madrid CF vs Rayo Vallecano de Madrid

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.874700 + 7.609500 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.89 | 0.89 | 5 | 8.55 | 1.00 | 38.0475 | 30.438000 | 7.609500 | 0.940500 |
