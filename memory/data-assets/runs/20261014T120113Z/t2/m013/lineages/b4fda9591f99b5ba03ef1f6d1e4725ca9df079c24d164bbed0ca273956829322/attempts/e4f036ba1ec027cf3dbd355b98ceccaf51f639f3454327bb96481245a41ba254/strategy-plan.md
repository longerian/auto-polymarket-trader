# Daily strategy plan 20261014T120113Z

Preferred mode: conservative

No order or cancellation was sent.

## m013: NEC vs PFK Levski Sofia

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.51 | 0.51 | 5 | 7.29 | 0.50 | 19.044945 | 15.235956 | 3.808989 | 3.481011 |
| conservative | NO TRADE | home | 0.51 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261014T120113Z # strategy daily-20261014T120113Z-m013-t2-e4f036ba1ec0-1_1_1-conservative --approve
```
