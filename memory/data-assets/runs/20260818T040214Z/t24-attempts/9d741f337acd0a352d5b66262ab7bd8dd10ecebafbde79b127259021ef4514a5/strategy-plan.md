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
python trader.py execute --strategy daily-20260818T040214Z-m001-t24-9d741f337acd-1_1_1-conservative --approve
```

## m002: D.C. United SC vs New England Revolution

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.44 | 0.44 | 5 | 8.43 | 0.50 | 19.06529 | 15.252232 | 3.813058 | 4.616942 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m002-t24-9d741f337acd-1_1_1-conservative --approve
```

## m003: FC Cincinnati vs New York City FC

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m004: New York Red Bulls vs Nashville SC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4229, gap=0.0896

## m005: Orlando City SC vs Chicago Fire FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.44 | 0.44 | 5 | 8.43 | 0.50 | 19.06529 | 15.252232 | 3.813058 | 4.616942 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m005-t24-9d741f337acd-1_1_1-conservative --approve
```

## m006: Philadelphia Union vs Inter Miami CF

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3930, gap=0.0299

## m007: Toronto FC vs Charlotte FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4229, gap=0.0995

## m008: Sporting Kansas City vs St. Louis City SC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.49 | 0.49 | 5 | 7.59 | 0.50 | 19.06969 | 15.255752 | 3.813938 | 3.776062 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m008-t24-9d741f337acd-1_1_1-conservative --approve
```

## m009: Minnesota United FC vs Atlanta United FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.55 | 0.55 | 5 | 6.78 | 0.50 | 19.064515 | 15.251612 | 3.812903 | 2.967097 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m009-t24-9d741f337acd-1_1_1-conservative --approve
```

## m010: Colorado Rapids SC vs Los Angeles FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3950, gap=0.0500

## m011: Real Salt Lake vs FC Dallas

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.51 | 0.51 | 5 | 7.30 | 0.50 | 19.07107 | 15.256856 | 3.814214 | 3.485786 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m011-t24-9d741f337acd-1_1_1-conservative --approve
```

## m012: Seattle Sounders FC vs Austin FC

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m013: Los Angeles Galaxy vs San Jose Earthquakes

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4250, gap=0.0900

## m014: Portland Timbers vs San Diego FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.46 | 0.46 | 5 | 8.07 | 0.50 | 19.06215 | 15.249720 | 3.812430 | 4.257570 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260818T040214Z-m014-t24-9d741f337acd-1_1_1-conservative --approve
```

## m015: Vancouver Whitecaps FC vs Houston Dynamo

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.62 | 0.63 | 5 | 12.07 | 1.00 | 38.127925 | 30.502340 | 7.625585 | 4.444415 |
- conservative blocker: approved maximum price exceeded
