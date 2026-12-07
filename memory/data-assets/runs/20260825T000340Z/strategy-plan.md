# Daily strategy plan 20260825T000340Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Real Madrid CF vs Real Sociedad de Fútbol

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.75 | 0.75 | 5 | 10.06 | 1.00 | 38.196565 | 30.557252 | 7.639313 | 2.420687 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260825T000340Z-m001-1_1_1-conservative --approve
```

## m002: AEK vs PFK Levski Sofia

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.65 | 0.66 | 5 | 11.55 | 1.00 | 38.19441 | 30.555528 | 7.638882 | 3.911118 |
- conservative blocker: approved maximum price exceeded

## m003: NK Celje vs ŠK Slovan Bratislava

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3970, gap=0.0905

## m004: Olympique Lyonnais vs Fenerbahçe SK

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.51 | 0.51 | 5 | 7.31 | 0.50 | 19.097195 | 15.277756 | 3.819439 | 3.490561 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260825T000340Z-m004-1_1_1-conservative --approve
```

## m005: Viking FK vs GNK Dinamo Zagreb

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4030, gap=0.0697
