# Daily strategy plan 20260818T040214Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Columbus Crew vs CF Montréal

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.6 | 0.6 | 5 | 12.46 | 1.00 | 38.1276 | 30.502080 | 7.625520 | 4.834480 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m001-1_1_1-conservative --approve
```

## m002: D.C. United SC vs New England Revolution

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m003: FC Cincinnati vs New York City FC

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m004: New York Red Bulls vs Nashville SC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m005: Orlando City SC vs Chicago Fire FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m006: Philadelphia Union vs Inter Miami CF

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m007: Toronto FC vs Charlotte FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m008: Sporting Kansas City vs St. Louis City SC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.49 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m009: Minnesota United FC vs Atlanta United FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.55 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m010: Colorado Rapids SC vs Los Angeles FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m011: Real Salt Lake vs FC Dallas

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.51 | 0.51 | 5 | 7.30 | 0.50 | 19.07107 | 15.256856 | 3.814214 | 3.485786 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m011-1_1_1-conservative --approve
```

## m012: Seattle Sounders FC vs Austin FC

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m013: Los Angeles Galaxy vs San Jose Earthquakes

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m014: Portland Timbers vs San Diego FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PolyApiException

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.46 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PolyApiException

## m015: Vancouver Whitecaps FC vs Houston Dynamo

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: authoritative platform fee is unavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.62 | 0.62 | 5 | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: authoritative platform fee is unavailable
