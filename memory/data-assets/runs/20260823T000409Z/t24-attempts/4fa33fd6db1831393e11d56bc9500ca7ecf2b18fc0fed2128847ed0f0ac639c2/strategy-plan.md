# Daily strategy plan 20260823T000409Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Brighton & Hove Albion FC vs Aston Villa FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T11:00:00Z; strategy would be born-expired

## m002: Manchester City FC vs AFC Bournemouth

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T11:00:00Z; strategy would be born-expired

## m003: Angers SCO vs Lille OSC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T11:00:00Z; strategy would be born-expired

## m004: Club Atlético de Madrid vs Villarreal CF

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T13:00:00Z; strategy would be born-expired

## m005: Le Havre AC vs AS Monaco FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m006: Newcastle United FC vs Liverpool FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m007: Frosinone Calcio vs Juventus FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.67 | 0.68 | 5 | 11.20 | 1.00 | 38.13908 | 30.511264 | 7.627816 | 3.572184 |
- conservative blocker: approved maximum price exceeded

## m008: Venezia FC vs US Lecce

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m009: Getafe CF vs Real Racing Club

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m010: Paris Saint-Germain FC vs Stade Rennais FC 1901

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m011: Atalanta BC vs US Sassuolo Calcio

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.63 | 0.63 | 5 | 11.89 | 1.00 | 38.14639 | 30.517112 | 7.629278 | 4.260722 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260823T000409Z-m011-t24-4fa33fd6db18-1_1_1-conservative --approve
```

## m012: Torino FC vs AC Milan

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m013: Elche CF vs FC Barcelona

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.74 | 0.72 | 5 | 10.17 | 1.00 | 38.11818 | 30.494544 | 7.623636 | 2.546364 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260823T000409Z-m013-t24-4fa33fd6db18-1_1_1-conservative --approve
```

## m014: Bologna FC 1909 vs SS Lazio

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m015: CA Osasuna vs Levante UD

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m016: AS Roma vs ACF Fiorentina

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.59 | 0.59 | 5 | 12.67 | 1.00 | 38.14272 | 30.514176 | 7.628544 | 5.041456 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260823T000409Z-m016-t24-4fa33fd6db18-1_1_1-conservative --approve
```

## m017: Fulham FC vs Chelsea FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.53 | 0.53 | 5 | 7.03 | 0.50 | 19.067295 | 15.253836 | 3.813459 | 3.216541 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260823T000409Z-m017-t24-4fa33fd6db18-1_1_1-conservative --approve
```

## m018: Málaga CF vs RC Deportivo A Coruña

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing
