# Daily strategy plan 20260817T220037Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Club Atlético de Madrid vs Málaga CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.76 | 0.76 | 5 | 9.92 | 1.00 | 38.148355 | 30.518684 | 7.629671 | 2.290329 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260817T220037Z-m001-1_1_1-conservative --approve
```

## m002: Celtic FC vs LASK Linz

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.61 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m003: MH Hapoel Be'er Sheva vs Sabah FK

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4030, gap=0.0995

## m004: NEC vs FK Bodø/Glimt

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3970, gap=0.0302

## m005: ŠK Slovan Bratislava vs NK Celje

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.57 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable
