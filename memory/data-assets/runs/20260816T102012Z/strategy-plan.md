# Daily strategy plan 20260816T102012Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: RC Deportivo A Coruña vs Elche CF

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: SC Internacional vs Clube do Remo

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m003: Club Necaxa vs Club León FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m004: CF Pachuca vs Club Puebla

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.65 | 5 | 11.54 | 1.00 | 38.16134 | 30.529072 | 7.632268 | 3.907732 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260816T102012Z-m004-1_1_1-conservative --approve
```
