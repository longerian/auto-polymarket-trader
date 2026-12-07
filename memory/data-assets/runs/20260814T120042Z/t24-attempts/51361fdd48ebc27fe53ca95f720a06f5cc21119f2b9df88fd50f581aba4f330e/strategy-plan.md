# Daily strategy plan 20260814T120042Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: KÍ vs KKS Lech Poznań

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-14T16:00:00Z; strategy would be born-expired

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

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.5 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m006: Atlante FC vs Deportivo Toluca FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: authoritative platform fee is unavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.66 | 0.63 | 5 | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: authoritative platform fee is unavailable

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

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PolyApiException

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.43 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PolyApiException

## m010: Orlando City SC vs FC Cincinnati

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.44 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m011: Toronto FC vs New England Revolution

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m012: São Paulo FC vs Coritiba FBC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.57 | 0.56 | 5 | 13.10 | 1.00 | 38.137705 | 30.510164 | 7.627541 | 5.472459 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m012-t24-51361fdd48eb-1_1_1-conservative --approve
```

## m013: Houston Dynamo vs Los Angeles Galaxy

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.55 | 0.56 | 5 | 6.78 | 0.50 | 19.064515 | 15.251612 | 3.812903 | 2.967097 |
- conservative blocker: approved maximum price exceeded

## m014: Nashville SC vs Inter Miami CF

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PolyApiException

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.43 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PolyApiException

## m015: CF Monterrey vs FC Juárez

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.63 | 5 | 11.53 | 1.00 | 38.12827 | 30.502616 | 7.625654 | 3.904346 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m015-t24-51361fdd48eb-1_1_1-conservative --approve
```

## m016: Colorado Rapids SC vs Sporting Kansas City

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.66 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m017: Real Salt Lake vs Minnesota United FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.54 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m018: Los Angeles FC vs San Diego FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.61 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m019: San Jose Earthquakes vs St. Louis City SC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.47 | 0.45 | 5 | 7.90 | 0.50 | 19.056975 | 15.245580 | 3.811395 | 4.088605 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260814T120042Z-m019-t24-51361fdd48eb-1_1_1-conservative --approve
```

## m020: Atlas FC vs Tigres de la UANL

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m021: Bucheon FC 1995 vs Jeonbuk Hyundai Motors FC

Decision: NO_TRADE
Research: invalid
- Blocker: K联赛熔断中：lessons-learned.md 记录 K联赛胜率 0%（0/4），AUTO_TUNING_RULES.md 熔断至 2026-08-20，本轮全线 NO_TRADE（人工补齐研究文件以解锁批量 lineage 门控，见 issue #53）
- Blocker: research requires at least 2 independent publishers

## m022: Incheon United FC vs Gimcheon Sangmu FC

Decision: NO_TRADE
Research: invalid
- Blocker: K联赛熔断中：lessons-learned.md 记录 K联赛胜率 0%（0/4），AUTO_TUNING_RULES.md 熔断至 2026-08-20，本轮全线 NO_TRADE（人工补齐研究文件以解锁批量 lineage 门控，见 issue #53）
- Blocker: research requires at least 2 independent publishers

## m023: Ulsan HD FC vs Gangwon FC

Decision: NO_TRADE
Research: invalid
- Blocker: K联赛熔断中：lessons-learned.md 记录 K联赛胜率 0%（0/4），AUTO_TUNING_RULES.md 熔断至 2026-08-20，本轮全线 NO_TRADE（人工补齐研究文件以解锁批量 lineage 门控，见 issue #53）
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.3618, gap=0.0050
