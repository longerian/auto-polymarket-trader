# Daily strategy plan 20261203T000036Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: FC Bayern München vs SC Paderborn 07

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.85 | 0.85 | 5 | 7.10 | 1.00 | 30.401315 | 24.321052 | 6.080263 | 1.019737 |
| conservative | NO TRADE | home | 0.85 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261203T000036Z # strategy daily-20261203T000036Z-m001-t2-eef2da419f78-1_1_1-conservative --approve
```
