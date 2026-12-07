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
Research: accepted
- Blocker: trading window closed at 2026-08-23T11:00:00Z; strategy would be born-expired

## m013: Manchester City FC vs AFC Bournemouth

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T11:00:00Z; strategy would be born-expired

## m014: Angers SCO vs Lille OSC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T11:00:00Z; strategy would be born-expired

## m015: Club Atlético de Madrid vs Villarreal CF

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m016: Le Havre AC vs AS Monaco FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T13:15:00Z; strategy would be born-expired

## m017: Newcastle United FC vs Liverpool FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T13:30:00Z; strategy would be born-expired

## m018: Frosinone Calcio vs Juventus FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T14:30:00Z; strategy would be born-expired

## m019: Venezia FC vs US Lecce

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T14:30:00Z; strategy would be born-expired

## m020: Getafe CF vs Real Racing Club

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T15:30:00Z; strategy would be born-expired

## m021: Paris Saint-Germain FC vs Stade Rennais FC 1901

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T16:45:00Z; strategy would be born-expired

## m022: Atalanta BC vs US Sassuolo Calcio

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T16:45:00Z; strategy would be born-expired

## m023: Torino FC vs AC Milan

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T16:45:00Z; strategy would be born-expired

## m024: EC Vitória vs EC Bahia

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3769, gap=0.0452

## m025: Red Bull Bragantino vs Grêmio FBPA

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T17:00:00Z; strategy would be born-expired

## m026: SE Palmeiras vs CR Vasco da Gama

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T17:00:00Z; strategy would be born-expired

## m027: Elche CF vs FC Barcelona

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-23T17:30:00Z; strategy would be born-expired

## m028: New England Revolution vs New York City FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4229, gap=0.0995

## m029: Associação Chapecoense de Futebol vs São Paulo FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.47 | 0.47 | 5 | 7.91 | 0.50 | 19.0811 | 15.264880 | 3.816220 | 4.093780 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m029-t24-d3b72886ad2c-1_1_1-conservative --approve
```

## m030: Santos FC vs Mirassol FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.52 | 0.53 | 5 | 7.16 | 0.50 | 19.062785 | 15.250228 | 3.812557 | 3.347443 |
- conservative blocker: approved maximum price exceeded

## m031: Coritiba FBC vs SC Corinthians Paulista

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3769, gap=0.0603

## m032: Atlético San Luis vs CF Pachuca

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.44 | 0.43 | 5 | 8.43 | 0.50 | 19.06529 | 15.252232 | 3.813058 | 4.616942 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m032-t24-d3b72886ad2c-1_1_1-conservative --approve
```

## m033: Atlanta United FC vs Sporting Kansas City

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.59 | 0.58 | 5 | 12.67 | 1.00 | 38.14272 | 30.514176 | 7.628544 | 5.041456 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m033-t24-d3b72886ad2c-1_1_1-conservative --approve
```
