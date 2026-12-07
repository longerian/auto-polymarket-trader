# Daily strategy plan 20260918T000408Z

Preferred mode: conservative

No order or cancellation was sent.

## m008: Everton FC vs Ipswich Town FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.56 | 0.56 | 5 | 13.30 | 1.00 | 38.05928 | 30.447424 | 7.611856 | 5.688144 |
| conservative | NO TRADE | home | 0.56 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260918T000408Z # strategy daily-20260918T000408Z-m008-t2-056d070a6054-1_1_1-conservative --approve
```
