# Daily strategy plan 20261205T124527Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: CA Osasuna vs Elche CF

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m002: Everton FC vs Fulham FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4030, gap=0.0995

## m003: Newcastle United FC vs Sunderland AFC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-06T12:00:00Z; strategy would be born-expired

## m004: ES Troyes AC vs Olympique Lyonnais

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-06T12:00:00Z; strategy would be born-expired

## m005: SS Lazio vs Atalanta BC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-06T12:00:00Z; strategy would be born-expired

## m006: FC Schalke 04 vs BV Borussia 09 Dortmund

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-12-06T12:30:00Z; strategy would be born-expired

## m007: Athletic Club vs Real Madrid CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.66 | 0.66 | 5 | 9.06 | 1.00 | 30.40627 | 24.325016 | 6.081254 | 2.978746 |
| conservative | NO TRADE | away | 0.66 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261205T124527Z-m007-t24-90da9b6e195b-1_1_1-conservative --approve
```

## m008: Stade Rennais FC 1901 vs Stade Brestois 29

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m009: SV 07 Elversberg vs VfB Stuttgart

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.48 | 0.48 | 5 | 6.17 | 0.50 | 15.19301 | 12.154408 | 3.038602 | 3.131398 |
| conservative | NO TRADE | away | 0.48 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261205T124527Z-m009-t24-90da9b6e195b-1_1_1-conservative --approve
```

## m010: Tottenham Hotspur FC vs Arsenal FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.5 | 0.5 | 5 | 5.93 | 0.50 | 15.195625 | 12.156500 | 3.039125 | 2.890875 |
| conservative | NO TRADE | away | 0.5 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261205T124527Z-m010-t24-90da9b6e195b-1_1_1-conservative --approve
```

## m011: Juventus FC vs Udinese Calcio

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.65 | 5 | 9.20 | 1.00 | 30.42325 | 24.338600 | 6.084650 | 3.115350 |
| conservative | NO TRADE | home | 0.65 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261205T124527Z-m011-t24-90da9b6e195b-1_1_1-conservative --approve
```

## m012: Getafe CF vs Valencia CF

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m013: Olympique de Marseille vs OGC Nice

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m014: AC Milan vs Parma Calcio 1913

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.78 | 0.78 | 5 | 7.71 | 1.00 | 30.39976 | 24.319808 | 6.079952 | 1.630048 |
| conservative | NO TRADE | home | 0.78 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261205T124527Z-m014-t24-90da9b6e195b-1_1_1-conservative --approve
```

## m015: Club Atlético de Madrid vs Real Betis Balompié

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.65 | 5 | 9.20 | 1.00 | 30.42325 | 24.338600 | 6.084650 | 3.115350 |
| conservative | NO TRADE | home | 0.65 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261205T124527Z-m015-t24-90da9b6e195b-1_1_1-conservative --approve
```
