# Daily strategy plan 20261026T000510Z

Preferred mode: conservative

No order or cancellation was sent.

## m003: Torino FC vs Como 1907

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.56 | 0.56 | 5 | 10.56 | 1.00 | 30.2185 | 24.174800 | 6.043700 | 4.516300 |
| conservative | NO TRADE | away | 0.56 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261026T000510Z # strategy daily-20261026T000510Z-m003-t2-cb3c8bb30482-1_1_1-conservative --approve
```
