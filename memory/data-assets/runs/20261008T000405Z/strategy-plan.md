# Daily strategy plan 20261008T000405Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: BV Borussia 09 Dortmund vs SV Werder Bremen

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.73 | 0.73 | 5 | 10.43 | 1.00 | 38.0695 | 30.455600 | 7.613900 | 2.816100 |
| conservative | NO TRADE | home | 0.73 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261008T000405Z-m001-1_1_1-conservative --approve
```

## m002: Racing Club de Lens vs Olympique Lyonnais

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.3831, gap=0.0199

## m003: Málaga CF vs RCD Espanyol de Barcelona

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3532, gap=0.0100
