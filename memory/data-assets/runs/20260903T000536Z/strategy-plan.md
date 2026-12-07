# Daily strategy plan 20260903T000536Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Olympique Lyonnais vs AJ Auxerre

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.64 | 0.64 | 5 | 11.89 | 1.00 | 38.0480 | 30.438400 | 7.609600 | 4.280400 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260903T000536Z-m001-1_1_1-conservative --approve
```

## m002: VfB Stuttgart vs 1. FC Köln

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.64 | 0.64 | 5 | 11.89 | 1.00 | 38.0480 | 30.438400 | 7.609600 | 4.280400 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260903T000536Z-m002-1_1_1-conservative --approve
```

## m003: Genoa CFC vs Como 1907

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.54 | 0.54 | 5 | 7.04 | 0.50 | 19.0080 | 15.206400 | 3.801600 | 3.238400 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260903T000536Z-m003-1_1_1-conservative --approve
```

## m004: Ipswich Town FC vs Liverpool FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.64 | 0.64 | 5 | 11.89 | 1.00 | 38.0480 | 30.438400 | 7.609600 | 4.280400 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260903T000536Z-m004-1_1_1-conservative --approve
```

## m005: Real Betis Balompié vs Real Madrid CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.71 | 0.71 | 5 | 10.72 | 1.00 | 38.0560 | 30.444800 | 7.611200 | 3.108800 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260903T000536Z-m005-1_1_1-conservative --approve
```

## m006: Paris Saint-Germain FC vs AS Monaco FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 34.241600 + 7.609000 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.7 | 0.7 | 5 | 10.87 | 1.00 | 38.0450 | 30.436000 | 7.609000 | 3.261000 |
