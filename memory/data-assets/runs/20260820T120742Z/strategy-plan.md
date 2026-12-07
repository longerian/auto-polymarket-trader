# Daily strategy plan 20260820T120742Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: FC Anyang vs FC Seoul

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.5 | 0.5 | 5 | 7.44 | 0.50 | 19.0650 | 15.252000 | 3.813000 | 3.627000 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260820T120742Z-m001-1_1_1-conservative --approve
```

## m002: Jeju SK FC vs Gimcheon Sangmu FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3731, gap=0.0398

## m003: Jeonbuk Hyundai Motors FC vs Ulsan HD FC

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m004: Pohang Steelers FC vs Bucheon FC 1995

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3503, gap=0.0102

## m005: Hull City AFC vs Manchester United FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.72 | 0.72 | 5 | 10.44 | 1.00 | 38.11018 | 30.488144 | 7.622036 | 2.817964 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260820T120742Z-m005-1_1_1-conservative --approve
```
