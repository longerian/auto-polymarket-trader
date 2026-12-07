# Daily strategy plan 20261024T121158Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: FC Internazionale Milano vs ACF Fiorentina

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.73 | 0.73 | 5 | 10.25 | 1.00 | 37.91757 | 30.334056 | 7.583514 | 2.666486 |
| conservative | NO TRADE | home | 0.73 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261024T121158Z # strategy daily-20261024T121158Z-m001-t2-d2df0a2474fb-1_1_1-conservative --approve
```
