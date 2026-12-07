# Daily strategy plan 20261020T000401Z

Preferred mode: conservative

No order or cancellation was sent.

## m005: Club Brugge KV vs Racing Club de Lens

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.53 | 0.53 | 5 | 7.05 | 0.50 | 19.12154 | 15.297232 | 3.824308 | 3.225692 |
| conservative | NO TRADE | home | 0.53 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20261020T000401Z # strategy daily-20261020T000401Z-m005-t2-a4f99ffec415-1_1_1-conservative --approve
```
