# Daily strategy plan 20260829T000519Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Real Madrid CF vs Málaga CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.88 | 0.88 | 5 | 8.59 | 1.00 | 38.02278 | 30.418224 | 7.604556 | 0.985444 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260829T000519Z-m001-t24-b2673dd53c48-1_1_1-conservative --approve
```

## m002: Stade Rennais FC 1901 vs Le Mans FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.69 | 0.69 | 5 | 10.86 | 1.00 | 38.04774 | 30.438192 | 7.609548 | 3.250452 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260829T000519Z-m002-t24-b2673dd53c48-1_1_1-conservative --approve
```

## m003: FC Augsburg vs FC Schalke 04

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.45 | 0.45 | 5 | 8.23 | 0.50 | 19.026735 | 15.221388 | 3.805347 | 4.424653 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260829T000519Z-m003-t24-b2673dd53c48-1_1_1-conservative --approve
```

## m004: Manchester United FC vs Ipswich Town FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: ConnectError

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.7 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: ConnectError

## m005: SSC Napoli vs Como 1907

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3769, gap=0.0603

## m006: RC Deportivo A Coruña vs Valencia CF

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3731, gap=0.0597

## m007: AS Monaco FC vs Olympique de Marseille

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3990, gap=0.0606

## m008: Cagliari Calcio vs FC Internazionale Milano

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.68 | 0.68 | 5 | 11.01 | 1.00 | 38.032945 | 30.426356 | 7.606589 | 3.403411 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260829T000519Z-m008-t24-b2673dd53c48-1_1_1-conservative --approve
```

## m009: SS Lazio vs Genoa CFC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.46 | 0.46 | 5 | 8.05 | 0.50 | 19.014905 | 15.211924 | 3.802981 | 4.247019 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260829T000519Z-m009-t24-b2673dd53c48-1_1_1-conservative --approve
```

## m010: RC Celta de Vigo vs Athletic Club

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3930, gap=0.0796
