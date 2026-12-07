# Daily strategy plan 20260915T000150Z

Preferred mode: conservative

No order or cancellation was sent.

## m008: Olympiakós SFP vs Jagiellonia Białystok

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.76 | 0.76 | 5 | 9.90 | 1.00 | 38.07144 | 30.457152 | 7.614288 | 2.285712 |
| conservative | NO TRADE | home | 0.76 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Guarded batch execution after operator approval:

```powershell
python trader.py daily-execute --run 20260915T000150Z # strategy daily-20260915T000150Z-m008-t2-6d263bcdfbb8-1_1_1-conservative --approve
```
