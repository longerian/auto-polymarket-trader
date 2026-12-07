# Daily strategy plan 20260907T000302Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: AEK vs LASK Linz

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: Club Brugge KV vs Aston Villa FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m003: BV Borussia 09 Dortmund vs Villarreal CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.54 | 0.54 | 5 | 7.04 | 0.50 | 19.0080 | 15.206400 | 3.801600 | 3.238400 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260907T000302Z-m003-1_1_1-conservative --approve
```

## m004: FC Porto vs Manchester City FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.051100 + 7.609600 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.58 | 0.58 | 5 | 13.12 | 1.00 | 38.0480 | 30.438400 | 7.609600 | 5.510400 |

## m005: Lille OSC vs Real Betis Balompié

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m006: Real Madrid CF vs FC Internazionale Milano

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.051100 + 7.606700 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.61 | 0.61 | 5 | 12.47 | 1.00 | 38.0335 | 30.426800 | 7.606700 | 4.863300 |
