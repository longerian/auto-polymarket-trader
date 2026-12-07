# Daily strategy plan 20260917T000347Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: FC Bayern München vs 1. FC Union Berlin

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.93 | 0.93 | 5 | 8.19 | 1.00 | 38.0835 | 30.466800 | 7.616700 | 0.573300 |
| conservative | NO TRADE | home | 0.93 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260917T000347Z-m001-1_1_1-conservative --approve
```

## m002: AS Monaco FC vs Racing Club de Lens

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.48 | 0.48 | 5 | 7.93 | 0.50 | 19.0320 | 15.225600 | 3.806400 | 4.123600 |
| conservative | NO TRADE | home | 0.48 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260917T000347Z-m002-1_1_1-conservative --approve
```

## m003: AC Monza vs US Sassuolo Calcio

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4129, gap=0.1095

## m004: Brentford FC vs Chelsea FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4030, gap=0.0597

## m005: RCD Espanyol de Barcelona vs Elche CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.54 | 0.54 | 5 | 7.05 | 0.50 | 19.0350 | 15.228000 | 3.807000 | 3.243000 |
| conservative | NO TRADE | home | 0.54 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260917T000347Z-m005-1_1_1-conservative --approve
```
