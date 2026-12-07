# Daily strategy plan 20260910T000336Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: 1. FC Union Berlin vs FC Schalke 04

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.43 | 0.43 | 5 | 8.85 | 0.50 | 19.0275 | 15.222000 | 3.805500 | 5.044500 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260910T000336Z-m001-1_1_1-conservative --approve
```

## m002: Stade Rennais FC 1901 vs Olympique de Marseille

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.46 | 0.46 | 5 | 8.27 | 0.50 | 19.0210 | 15.216800 | 3.804200 | 4.465800 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260910T000336Z-m002-1_1_1-conservative --approve
```

## m003: Venezia FC vs ACF Fiorentina

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3970, gap=0.0804

## m004: Sevilla FC vs Valencia CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.46 | 0.46 | 5 | 8.27 | 0.50 | 19.0210 | 15.216800 | 3.804200 | 4.465800 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260910T000336Z-m004-1_1_1-conservative --approve
```
