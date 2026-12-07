# Daily strategy plan 20260914T000407Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Rayo Vallecano de Madrid vs RCD Espanyol de Barcelona

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.44 | 0.44 | 5 | 8.66 | 0.50 | 19.0520 | 15.241600 | 3.810400 | 4.849600 |
| conservative | NO TRADE | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
- conservative blocker: strategy unavailable: ValueError

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260914T000407Z-m001-1_1_1-conservative --approve
```

## m002: Deportivo Alavés vs Valencia CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.52 | 0.52 | 5 | 7.33 | 0.50 | 19.0580 | 15.246400 | 3.811600 | 3.518400 |
| conservative | NO TRADE | home | 0.52 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260914T000407Z-m002-1_1_1-conservative --approve
```

## m003: Elche CF vs Real Madrid CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.78 | 0.78 | 5 | 9.77 | 1.00 | 38.1030 | 30.482400 | 7.620600 | 2.149400 |
| conservative | NO TRADE | away | 0.78 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260914T000407Z-m003-1_1_1-conservative --approve
```
