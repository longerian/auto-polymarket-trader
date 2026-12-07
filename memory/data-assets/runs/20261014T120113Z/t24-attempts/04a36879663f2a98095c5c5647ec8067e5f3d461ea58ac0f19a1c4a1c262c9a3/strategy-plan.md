# Daily strategy plan 20261014T120113Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: AC Sparta Praha vs Lillestrøm SK

Decision: NO_TRADE
Research: accepted
- Blocker: issue #296 idempotency gate: v1 paper order 100276 (strategy daily-20261014T120113Z-m001-1_1_1-conservative) already committed for this market + T24 phase; duplicate placement for strategy daily-20261014T120113Z-m001-t24-04a36879663f-1_1_1-conservative skipped

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.72 | 0.72 | 5 | 10.59 | 1.00 | 38.1240 | 30.499200 | 7.624800 | 2.965200 |
| conservative | NO TRADE | home | 0.72 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m002: AZ vs MH Hapoel Be'er Sheva

Decision: NO_TRADE
Research: accepted
- Blocker: issue #296 idempotency gate: v1 paper order 100277 (strategy daily-20261014T120113Z-m002-1_1_1-conservative) already committed for this market + T24 phase; duplicate placement for strategy daily-20261014T120113Z-m002-t24-04a36879663f-1_1_1-conservative skipped

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.76 | 0.76 | 5 | 10.04 | 1.00 | 38.1520 | 30.521600 | 7.630400 | 2.409600 |
| conservative | NO TRADE | home | 0.76 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m003: FC Red Bull Salzburg vs AC Milan

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.49 | 0.49 | 5 | 7.78 | 0.50 | 19.0610 | 15.248800 | 3.812200 | 3.967800 |
| conservative | NO TRADE | away | 0.49 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261014T120113Z-m003-t24-04a36879663f-1_1_1-conservative --approve
```

## m004: KKS Lech Poznań vs Bayer 04 Leverkusen

Decision: NO_TRADE
Research: accepted
- Blocker: issue #296 idempotency gate: v1 paper order 100278 (strategy daily-20261014T120113Z-m004-1_1_1-conservative) already committed for this market + T24 phase; duplicate placement for strategy daily-20261014T120113Z-m004-t24-04a36879663f-1_1_1-conservative skipped

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.6 | 0.6 | 5 | 12.71 | 1.00 | 38.1300 | 30.504000 | 7.626000 | 5.084000 |
| conservative | NO TRADE | away | 0.6 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m005: NK Celje vs AS Omónoia Leukosías

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.3781, gap=0.0348

## m006: Olympique Lyonnais vs Crystal Palace FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.44 | 0.44 | 5 | 8.67 | 0.50 | 19.0740 | 15.259200 | 3.814800 | 4.855200 |
| conservative | NO TRADE | home | 0.44 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261014T120113Z-m006-t24-04a36879663f-1_1_1-conservative --approve
```

## m007: RU Saint-Gilloise vs Real Sociedad de Fútbol

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.3930, gap=0.0398

## m008: SC União Torreense vs Sunderland AFC

Decision: NO_TRADE
Research: accepted
- Blocker: issue #296 idempotency gate: v1 paper order 100279 (strategy daily-20261014T120113Z-m008-1_1_1-conservative) already committed for this market + T24 phase; duplicate placement for strategy daily-20261014T120113Z-m008-t24-04a36879663f-1_1_1-conservative skipped

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.71 | 0.71 | 5 | 10.74 | 1.00 | 38.1270 | 30.501600 | 7.625400 | 3.114600 |
| conservative | NO TRADE | away | 0.71 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m009: AFC Bournemouth vs SK Puntigamer Sturm Graz

Decision: NO_TRADE
Research: accepted
- Blocker: issue #296 idempotency gate: v1 paper order 100280 (strategy daily-20261014T120113Z-m009-1_1_1-conservative) already committed for this market + T24 phase; duplicate placement for strategy daily-20261014T120113Z-m009-t24-04a36879663f-1_1_1-conservative skipped

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.83 | 0.83 | 5 | 9.19 | 1.00 | 38.1385 | 30.510800 | 7.627700 | 1.562300 |
| conservative | NO TRADE | home | 0.83 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m010: Ferencvárosi TC vs FC Viktoria Plzeň

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.49 | 0.49 | 5 | 7.78 | 0.50 | 19.0610 | 15.248800 | 3.812200 | 3.967800 |
| conservative | NO TRADE | home | 0.49 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261014T120113Z-m010-t24-04a36879663f-1_1_1-conservative --approve
```

## m011: GNK Dinamo Zagreb vs RSC Anderlecht

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.48 | 0.48 | 5 | 7.94 | 0.50 | 19.0560 | 15.244800 | 3.811200 | 4.128800 |
| conservative | NO TRADE | home | 0.48 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261014T120113Z-m011-t24-04a36879663f-1_1_1-conservative --approve
```

## m012: Jagiellonia Białystok vs Ararat-Armenia FA

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.7 | 0.7 | 5 | 10.90 | 1.00 | 38.1500 | 30.520000 | 7.630000 | 3.270000 |
| conservative | NO TRADE | home | 0.7 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261014T120113Z-m012-t24-04a36879663f-1_1_1-conservative --approve
```

## m013: NEC vs PFK Levski Sofia

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.956600 + 3.811600 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.52 | 0.52 | 5 | 7.33 | 0.50 | 19.0580 | 15.246400 | 3.811600 | 3.518400 |
| conservative | NO TRADE | home | 0.52 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m014: Olympique de Marseille vs Olympiakós SFP

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4089, gap=0.0887

## m015: RC Celta de Vigo vs Juventus FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.956600 + 3.813400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.46 | 0.46 | 5 | 8.29 | 0.50 | 19.0670 | 15.253600 | 3.813400 | 4.476600 |
| conservative | NO TRADE | away | 0.46 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m016: Sport Lisboa e Benfica vs Celtic FC

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.956600 + 7.631400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.79 | 0.79 | 5 | 9.66 | 1.00 | 38.1570 | 30.525600 | 7.631400 | 2.028600 |
| conservative | NO TRADE | home | 0.79 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m017: Stade Rennais FC 1901 vs OFI

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: unresolved portfolio risk budget would be exceeded: 60.956600 + 7.631400 > 62

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.79 | 0.79 | 5 | 9.66 | 1.00 | 38.1570 | 30.525600 | 7.631400 | 2.028600 |
| conservative | NO TRADE | home | 0.79 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m018: TSG 1899 Hoffenheim vs Beşiktaş JK

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
