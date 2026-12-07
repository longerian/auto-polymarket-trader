# Daily strategy plan 20261207T000123Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Viking FK vs Feyenoord Rotterdam

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: Villarreal CF vs Sabah FK

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m003: AEK vs Galatasaray SK

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m004: AS Roma vs Sporting CP

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m005: Aston Villa FC vs Paris Saint-Germain FC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m006: FC Barcelona vs Manchester City FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.49 | 0.49 | 5 | 6.05 | 0.50 | 15.200475 | 12.160380 | 3.040095 | 3.009905 |
| conservative | NO TRADE | home | 0.49 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261207T000123Z-m006-1_1_1-conservative --approve
```

## m007: FC Bayern München vs SK Slavia Praha

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.86 | 0.86 | 5 | 7.02 | 1.00 | 30.397305 | 24.317844 | 6.079461 | 0.940539 |
| conservative | NO TRADE | home | 0.86 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261207T000123Z-m007-1_1_1-conservative --approve
```

## m008: Manchester United FC vs RB Leipzig

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m009: SSC Napoli vs Club Brugge KV

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.56 | 0.56 | 5 | 10.63 | 1.00 | 30.41881 | 24.335048 | 6.083762 | 4.546238 |
| conservative | NO TRADE | home | 0.56 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261207T000123Z-m009-1_1_1-conservative --approve
```
