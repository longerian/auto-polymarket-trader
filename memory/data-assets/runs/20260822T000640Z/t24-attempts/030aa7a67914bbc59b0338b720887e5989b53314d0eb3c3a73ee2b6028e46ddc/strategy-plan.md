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

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.52 | 0.51 | 5 | 7.16 | 0.50 | 19.062785 | 15.250228 | 3.812557 | 3.347443 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m017-t24-030aa7a67914-1_1_1-conservative --approve
```

## m018: Frosinone Calcio vs Juventus FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.67 | 0.68 | 5 | 11.20 | 1.00 | 38.13908 | 30.511264 | 7.627816 | 3.572184 |
- conservative blocker: approved maximum price exceeded

## m019: Venezia FC vs US Lecce

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.44 | 0.49 | 5 | 8.43 | 0.50 | 19.06529 | 15.252232 | 3.813058 | 4.616942 |
- conservative blocker: approved maximum price exceeded

## m020: Getafe CF vs Real Racing Club

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.45 | 0.44 | 5 | 8.25 | 0.50 | 19.07297 | 15.258376 | 3.814594 | 4.435406 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m020-t24-030aa7a67914-1_1_1-conservative --approve
```

## m021: Paris Saint-Germain FC vs Stade Rennais FC 1901

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded
- Blocker: authoritative platform fee is unavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.62 | 0.64 | 5 | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: approved maximum price exceeded
- conservative blocker: authoritative platform fee is unavailable

## m022: Atalanta BC vs US Sassuolo Calcio

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.63 | 0.63 | 5 | 11.89 | 1.00 | 38.14639 | 30.517112 | 7.629278 | 4.260722 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m022-t24-030aa7a67914-1_1_1-conservative --approve
```

## m023: Torino FC vs AC Milan

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.54 | 0.52 | 5 | 6.90 | 0.50 | 19.05849 | 15.246792 | 3.811698 | 3.088302 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m023-t24-030aa7a67914-1_1_1-conservative --approve
```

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
| conservative | NO TRADE | home | 0.56 | 0.6 | 5 | 13.33 | 1.00 | 38.14513 | 30.516104 | 7.629026 | 5.700974 |
- conservative blocker: approved maximum price exceeded

## m026: SE Palmeiras vs CR Vasco da Gama

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.63 | 0.6 | 5 | 11.89 | 1.00 | 38.14639 | 30.517112 | 7.629278 | 4.260722 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m026-t24-030aa7a67914-1_1_1-conservative --approve
```

## m027: Elche CF vs FC Barcelona

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.75 | 0.72 | 5 | 10.04 | 1.00 | 38.120625 | 30.496500 | 7.624125 | 2.415875 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m027-t24-030aa7a67914-1_1_1-conservative --approve
```

## m028: New England Revolution vs New York City FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4229, gap=0.0995

## m029: Associação Chapecoense de Futebol vs São Paulo FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.47 | 0.47 | 5 | 7.90 | 0.50 | 19.056975 | 15.245580 | 3.811395 | 4.088605 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m029-t24-030aa7a67914-1_1_1-conservative --approve
```

## m030: Santos FC vs Mirassol FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.52 | 0.54 | 5 | 7.16 | 0.50 | 19.062785 | 15.250228 | 3.812557 | 3.347443 |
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
python trader.py execute --strategy daily-20260822T000640Z-m032-t24-030aa7a67914-1_1_1-conservative --approve
```

## m033: Atlanta United FC vs Sporting Kansas City

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.59 | 0.58 | 5 | 12.67 | 1.00 | 38.14272 | 30.514176 | 7.628544 | 5.041456 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260822T000640Z-m033-t24-030aa7a67914-1_1_1-conservative --approve
```
