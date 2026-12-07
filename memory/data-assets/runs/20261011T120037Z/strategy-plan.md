# Daily strategy plan 20261011T120037Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Atalanta BC vs Venezia FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.62 | 0.62 | 5 | 12.29 | 1.00 | 38.0990 | 30.479200 | 7.619800 | 4.670200 |
| conservative | NO TRADE | home | 0.62 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261011T120037Z-m001-1_1_1-conservative --approve
```

## m002: Torino FC vs Udinese Calcio

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.4030, gap=0.0995

## m003: Coventry City FC vs Newcastle United FC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m004: Levante UD vs Sevilla FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3632, gap=0.0199
