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
Research: awaiting_research
- Blocker: research file is missing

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
- Blocker: strategy expired

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.6 | 0.59 | 5 | 12.54 | 1.00 | 38.3724 | 30.697920 | 7.674480 | 4.865520 |
- conservative blocker: strategy expired

## m010: Botafogo FR vs Fluminense FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3970, gap=0.0905

## m011: Cruzeiro EC vs Mirassol FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.59 | 0.58 | 5 | 12.74 | 1.00 | 38.353455 | 30.682764 | 7.670691 | 5.069309 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260808T045913Z-m011-t24-0a3b1bc151bb-1_1_1-conservative --approve
```

## m012: EC Bahia vs CR Vasco da Gama

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.49 | 0.49 | 5 | 7.63 | 0.50 | 19.170185 | 15.336148 | 3.834037 | 3.795963 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260808T045913Z-m012-t24-0a3b1bc151bb-1_1_1-conservative --approve
```

## m013: SE Palmeiras vs SC Internacional

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.62 | 0.62 | 5 | 12.14 | 1.00 | 38.34905 | 30.679240 | 7.669810 | 4.470190 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260808T045913Z-m013-t24-0a3b1bc151bb-1_1_1-conservative --approve
```

## m014: Red Bull Bragantino vs SC Corinthians Paulista

Decision: NO_TRADE
Research: invalid
- Blocker: research market_id does not match candidate

## m015: Santos FC vs CA Paranaense

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m016: CR Flamengo vs EC Vitória

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.79 | 0.79 | 5 | 9.61 | 1.00 | 38.358075 | 30.686460 | 7.671615 | 1.938385 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260808T045913Z-m016-t24-0a3b1bc151bb-1_1_1-conservative --approve
```
