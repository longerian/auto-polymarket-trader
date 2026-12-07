# Daily strategy plan 20260915T000150Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: AS Omónoia Leukosías vs RC Celta de Vigo

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.49 | 0.49 | 5 | 7.77 | 0.50 | 19.0365 | 15.229200 | 3.807300 | 3.962700 |
| conservative | NO TRADE | away | 0.49 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260915T000150Z-m001-1_1_1-conservative --approve
```

## m002: Ararat-Armenia FA vs AC Sparta Praha

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.6 | 0.6 | 5 | 12.70 | 1.00 | 38.1000 | 30.480000 | 7.620000 | 5.080000 |
| conservative | NO TRADE | away | 0.6 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260915T000150Z-m002-1_1_1-conservative --approve
```

## m003: Club Atlético de Madrid vs CA Osasuna

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.69 | 0.69 | 5 | 11.04 | 1.00 | 38.0880 | 30.470400 | 7.617600 | 3.422400 |
| conservative | NO TRADE | home | 0.69 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260915T000150Z-m003-1_1_1-conservative --approve
```

## m004: RC Deportivo A Coruña vs Sevilla FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3731, gap=0.0597

## m005: AC Milan vs Sport Lisboa e Benfica

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader

## m006: Bayer 04 Leverkusen vs NK Celje

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.86 | 0.86 | 5 | 8.86 | 1.00 | 38.0980 | 30.478400 | 7.619600 | 1.240400 |
| conservative | NO TRADE | home | 0.86 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260915T000150Z-m006-1_1_1-conservative --approve
```

## m007: MH Hapoel Be'er Sheva vs GNK Dinamo Zagreb

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.5 | 0.5 | 5 | 7.62 | 0.50 | 19.0500 | 15.240000 | 3.810000 | 3.810000 |
| conservative | NO TRADE | away | 0.5 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260915T000150Z-m007-1_1_1-conservative --approve
```

## m008: Olympiakós SFP vs Jagiellonia Białystok

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.71 | 0.71 | 5 | 10.73 | 1.00 | 38.0915 | 30.473200 | 7.618300 | 3.111700 |
| conservative | NO TRADE | home | 0.71 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260915T000150Z-m008-1_1_1-conservative --approve
```

## m009: RSC Anderlecht vs Olympique Lyonnais

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.092800 + 3.807000 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.47 | 0.47 | 5 | 8.10 | 0.50 | 19.0350 | 15.228000 | 3.807000 | 4.293000 |
| conservative | NO TRADE | away | 0.47 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m010: SK Puntigamer Sturm Graz vs Stade Rennais FC 1901

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.092800 + 3.809700 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.51 | 0.51 | 5 | 7.47 | 0.50 | 19.0485 | 15.238800 | 3.809700 | 3.660300 |
| conservative | NO TRADE | away | 0.51 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m011: Sunderland AFC vs AZ

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.092800 + 7.620000 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.6 | 0.6 | 5 | 12.70 | 1.00 | 38.1000 | 30.480000 | 7.620000 | 5.080000 |
| conservative | NO TRADE | home | 0.6 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m012: FC Barcelona vs Real Racing Club

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.092800 + 7.616700 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.93 | 0.93 | 5 | 8.19 | 1.00 | 38.0835 | 30.466800 | 7.616700 | 0.573300 |
| conservative | NO TRADE | home | 0.93 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m013: Levante UD vs Athletic Club

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.092800 + 3.808800 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.46 | 0.46 | 5 | 8.28 | 0.50 | 19.0440 | 15.235200 | 3.808800 | 4.471200 |
| conservative | NO TRADE | away | 0.46 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live
