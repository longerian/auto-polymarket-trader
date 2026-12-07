# Daily strategy plan 20260822T000640Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Austin FC vs Philadelphia Union

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: Nashville SC vs Columbus Crew

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T22:30:00Z; strategy would be born-expired

## m003: St. Louis City SC vs Houston Dynamo

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m004: Club Puebla vs Club Santos Laguna

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m005: Vancouver Whitecaps FC vs FC Dallas

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T23:30:00Z; strategy would be born-expired

## m006: Los Angeles FC vs Portland Timbers

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T00:30:00Z; strategy would be born-expired

## m007: San Diego FC vs Colorado Rapids SC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m008: San Jose Earthquakes vs Minnesota United FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m009: CF Cruz Azul vs Atlas FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T01:00:00Z; strategy would be born-expired

## m010: Daejeon Hana Citizen FC vs Gangwon FC

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m011: Gwangju FC vs Incheon United FC

Decision: NO_TRADE
Research: invalid
- Blocker: K联赛熔断中（到期待观察）：2026-08-13 触发（连续3场错误 0/3），到期日 2026-08-20 已过但无新场次观察，规则要求保持暂停，扫描到的 K 联赛比赛全部 NO_TRADE

## m012: Brighton & Hove Albion FC vs Aston Villa FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m013: Manchester City FC vs AFC Bournemouth

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.66 | 0.66 | 5 | 11.36 | 1.00 | 38.1253 | 30.500240 | 7.625060 | 3.734940 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m013-t24-437267528c02-1_1_1-conservative --approve
```

## m014: Angers SCO vs Lille OSC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.56 | 0.56 | 5 | 13.33 | 1.00 | 38.14513 | 30.516104 | 7.629026 | 5.700974 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m014-t24-437267528c02-1_1_1-conservative --approve
```

## m015: Club Atlético de Madrid vs Villarreal CF

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m016: Le Havre AC vs AS Monaco FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m017: Newcastle United FC vs Liverpool FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m018: Frosinone Calcio vs Juventus FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.67 | 0.67 | 5 | 11.20 | 1.00 | 38.13908 | 30.511264 | 7.627816 | 3.572184 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m018-t24-437267528c02-1_1_1-conservative --approve
```

## m019: Venezia FC vs US Lecce

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m020: Getafe CF vs Real Racing Club

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m021: Paris Saint-Germain FC vs Stade Rennais FC 1901

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.62 | 0.64 | 5 | 12.07 | 1.00 | 38.127925 | 30.502340 | 7.625585 | 4.444415 |
- conservative blocker: approved maximum price exceeded

## m022: Atalanta BC vs US Sassuolo Calcio

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.63 | 0.63 | 5 | 11.89 | 1.00 | 38.14639 | 30.517112 | 7.629278 | 4.260722 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m022-t24-437267528c02-1_1_1-conservative --approve
```

## m023: Torino FC vs AC Milan

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m024: EC Vitória vs EC Bahia

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m025: Red Bull Bragantino vs Grêmio FBPA

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.56 | 0.59 | 5 | 13.33 | 1.00 | 38.14513 | 30.516104 | 7.629026 | 5.700974 |
- conservative blocker: approved maximum price exceeded

## m026: SE Palmeiras vs CR Vasco da Gama

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.63 | 0.62 | 5 | 11.89 | 1.00 | 38.14639 | 30.517112 | 7.629278 | 4.260722 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m026-t24-437267528c02-1_1_1-conservative --approve
```

## m027: Elche CF vs FC Barcelona

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.75 | 0.72 | 5 | 10.04 | 1.00 | 38.120625 | 30.496500 | 7.624125 | 2.415875 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m027-t24-437267528c02-1_1_1-conservative --approve
```

## m028: New England Revolution vs New York City FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m029: Associação Chapecoense de Futebol vs São Paulo FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m030: Santos FC vs Mirassol FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m031: Coritiba FBC vs SC Corinthians Paulista

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m032: Atlético San Luis vs CF Pachuca

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m033: Atlanta United FC vs Sporting Kansas City

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.59 | 0.58 | 5 | 12.67 | 1.00 | 38.14272 | 30.514176 | 7.628544 | 5.041456 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m033-t24-437267528c02-1_1_1-conservative --approve
```
