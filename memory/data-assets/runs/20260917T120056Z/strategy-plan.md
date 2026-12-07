# Daily strategy plan 20260917T120056Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Tottenham Hotspur FC vs Aston Villa FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.48 | 0.48 | 5 | 7.93 | 0.50 | 19.0320 | 15.225600 | 3.806400 | 4.123600 |
| conservative | NO TRADE | home | 0.48 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260917T120056Z-m001-1_1_1-conservative --approve
```

## m002: CA Osasuna vs Rayo Vallecano de Madrid

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4070, gap=0.1005
