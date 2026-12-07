# Daily strategy plan 20260814T120042Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: KÍ vs KKS Lech Poznań

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.62 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m002: Deportivo Alavés vs Getafe CF

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4070, gap=0.0603

## m003: Fluminense FC vs SE Palmeiras

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3568, gap=0.0201

## m004: Sevilla FC vs Rayo Vallecano de Madrid

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4129, gap=0.1095

## m005: CA Paranaense vs Red Bull Bragantino

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.5 | 0.5 | 5 | 7.46 | 0.50 | 19.11625 | 15.293000 | 3.823250 | 3.636750 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m005-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m006: Atlante FC vs Deportivo Toluca FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.66 | 0.64 | 5 | 11.39 | 1.00 | 38.22598 | 30.580784 | 7.645196 | 3.744804 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m006-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m007: Atlanta United FC vs New York Red Bulls

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m008: CF Montréal vs D.C. United SC

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: research requires at least 2 independent publishers

## m009: Charlotte FC vs Columbus Crew

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.43 | 0.43 | 5 | 8.64 | 0.50 | 19.10542 | 15.284336 | 3.821084 | 4.818916 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m009-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m010: Orlando City SC vs FC Cincinnati

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.44 | 0.44 | 5 | 8.45 | 0.50 | 19.11052 | 15.288416 | 3.822104 | 4.627896 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m010-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m011: Toronto FC vs New England Revolution

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m012: São Paulo FC vs Coritiba FBC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.57 | 0.58 | 5 | 13.13 | 1.00 | 38.225045 | 30.580036 | 7.645009 | 5.484991 |
- conservative blocker: approved maximum price exceeded

## m013: Houston Dynamo vs Los Angeles Galaxy

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.55 | 0.55 | 5 | 6.80 | 0.50 | 19.12075 | 15.296600 | 3.824150 | 2.975850 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m013-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m014: Nashville SC vs Inter Miami CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.43 | 0.39 | 5 | 8.64 | 0.50 | 19.10542 | 15.284336 | 3.821084 | 4.818916 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m014-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m015: CF Monterrey vs FC Juárez

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.64 | 5 | 11.56 | 1.00 | 38.227475 | 30.581980 | 7.645495 | 3.914505 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m015-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m016: Colorado Rapids SC vs Sporting Kansas City

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.66 | 0.66 | 5 | 11.39 | 1.00 | 38.22598 | 30.580784 | 7.645196 | 3.744804 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m016-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m017: Real Salt Lake vs Minnesota United FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.54 | 0.56 | 5 | 6.92 | 0.50 | 19.113735 | 15.290988 | 3.822747 | 3.097253 |
- conservative blocker: approved maximum price exceeded

## m018: Los Angeles FC vs San Diego FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.61 | 0.61 | 5 | 12.29 | 1.00 | 38.21545 | 30.572360 | 7.643090 | 4.646910 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m018-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m019: San Jose Earthquakes vs St. Louis City SC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.47 | 0.45 | 5 | 7.92 | 0.50 | 19.10522 | 15.284176 | 3.821044 | 4.098956 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m019-t24-f7e4b7f9f634-1_1_1-conservative --approve
```

## m020: Atlas FC vs Tigres de la UANL

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m021: Bucheon FC 1995 vs Jeonbuk Hyundai Motors FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m022: Incheon United FC vs Gimcheon Sangmu FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m023: Ulsan HD FC vs Gangwon FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing
