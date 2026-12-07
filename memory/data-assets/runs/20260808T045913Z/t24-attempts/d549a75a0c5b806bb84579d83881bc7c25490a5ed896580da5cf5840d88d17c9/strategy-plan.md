# Daily strategy plan 20260808T045913Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Bucheon FC 1995 vs Gwangju FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: MarketRejected

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.51 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: MarketRejected

## m002: FC Anyang vs Daejeon Hana Citizen FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m003: Gimcheon Sangmu FC vs FC Seoul

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: MarketRejected

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.49 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: MarketRejected

## m004: Jeonbuk Hyundai Motors FC vs Jeju SK FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: MarketRejected

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.56 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: MarketRejected

## m005: Pohang Steelers FC vs Ulsan HD FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m006: Grêmio FBPA vs São Paulo FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4091, gap=0.1111

## m007: New England Revolution vs Houston Dynamo

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3930, gap=0.0597

## m008: Clube do Remo vs CA Mineiro

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3869, gap=0.0704

## m009: Coritiba FBC vs Associação Chapecoense de Futebol

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: MarketRejected

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.6 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: MarketRejected

## m010: Botafogo FR vs Fluminense FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3970, gap=0.0905

## m011: Cruzeiro EC vs Mirassol FC

Decision: NO_TRADE
Research: invalid
- Blocker: research market_id does not match candidate

## m012: EC Bahia vs CR Vasco da Gama

Decision: NO_TRADE
Research: invalid
- Blocker: research market_id does not match candidate

## m013: SE Palmeiras vs SC Internacional

Decision: NO_TRADE
Research: invalid
- Blocker: research market_id does not match candidate

## m014: Red Bull Bragantino vs SC Corinthians Paulista

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m015: Santos FC vs CA Paranaense

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.45 | 0.45 | 5 | 8.29 | 0.50 | 19.165445 | 15.332356 | 3.833089 | 4.456911 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260808T045913Z-m015-t24-d549a75a0c5b-1_1_1-conservative --approve
```

## m016: CR Flamengo vs EC Vitória

Decision: NO_TRADE
Research: invalid
- Blocker: research market_id does not match candidate
