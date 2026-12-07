# Daily strategy plan 20261204T000105Z

Preferred mode: conservative

No order or cancellation was sent.

## m019: AS Monaco FC vs Angers SCO

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.79 | 0.78 | 5 | 7.62 | 1.00 | 30.41504 | 24.332032 | 6.083008 | 1.536992 |
| conservative | NO TRADE | home | 0.79 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261204T000105Z # strategy daily-20261204T000105Z-m019-t2-c0d829faff66-1_1_1-conservative --approve
```
