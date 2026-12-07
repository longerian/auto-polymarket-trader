# Daily strategy plan 20260816T102012Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: RC Deportivo A Coruña vs Elche CF

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4129, gap=0.0995

## m002: SC Internacional vs Clube do Remo

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.62 | 0.62 | 5 | 12.08 | 1.00 | 38.159515 | 30.527612 | 7.631903 | 4.448097 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260816T102012Z-m002-t24-eacaec18a39f-1_1_1-conservative --approve
```

## m003: Club Necaxa vs Club León FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4020, gap=0.0653

## m004: CF Pachuca vs Club Puebla

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.65 | 5 | 11.54 | 1.00 | 38.16134 | 30.529072 | 7.632268 | 3.907732 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260816T102012Z-m004-t24-eacaec18a39f-1_1_1-conservative --approve
```
