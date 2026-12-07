# Daily strategy plan 20260823T000409Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Brighton & Hove Albion FC vs Aston Villa FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: Manchester City FC vs AFC Bournemouth

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: ConnectTimeout

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.66 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: ConnectTimeout

## m003: Angers SCO vs Lille OSC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.56 | 0.56 | 5 | 13.33 | 1.00 | 38.14513 | 30.516104 | 7.629026 | 5.700974 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260823T000409Z-m003-1_1_1-conservative --approve
```

## m004: Club Atlético de Madrid vs Villarreal CF

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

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
- Blocker: live preflight failed: ConnectError

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.67 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: ConnectError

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

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: ConnectError

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.63 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: ConnectError

## m012: Torino FC vs AC Milan

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m013: Elche CF vs FC Barcelona

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.74 | 0.74 | 5 | 10.17 | 1.00 | 38.11818 | 30.494544 | 7.623636 | 2.546364 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260823T000409Z-m013-1_1_1-conservative --approve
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
python trader.py execute --strategy daily-20260823T000409Z-m016-1_1_1-conservative --approve
```

## m017: Fulham FC vs Chelsea FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.53 | 0.53 | 5 | 7.03 | 0.50 | 19.067295 | 15.253836 | 3.813459 | 3.216541 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260823T000409Z-m017-1_1_1-conservative --approve
```

## m018: Málaga CF vs RC Deportivo A Coruña

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing
