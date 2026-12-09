# Daily strategy plan 20261208T000720Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Real Betis Balompié vs Como 1907

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.3831, gap=0.0199

## m002: ŠK Slovan Bratislava vs FK Shakhtar Donetsk

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.6 | 0.6 | 5 | 9.94 | 1.00 | 30.4164 | 24.333120 | 6.083280 | 3.856720 |
| conservative | NO TRADE | away | 0.6 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261208T000720Z-m002-t24-ef0d168efade-1_1_1-conservative --approve
```

## m003: Rayo Vallecano de Madrid vs Athletic Club

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.42 | 0.41 | 5 | 7.04 | 0.50 | 15.21274 | 12.170192 | 3.042548 | 3.997452 |
| conservative | NO TRADE | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
- conservative blocker: strategy unavailable: ValueError

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261208T000720Z-m003-t24-ef0d168efade-1_1_1-conservative --approve
```

## m004: Arsenal FC vs Real Madrid CF

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m005: BV Borussia 09 Dortmund vs FC Internazionale Milano

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.3869, gap=0.0201

## m006: LASK Linz vs Fenerbahçe SK

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4171, gap=0.0804

## m007: Liverpool FC vs FC Porto

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m008: PSV vs Club Atlético de Madrid

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.5 | 0.51 | 5 | 5.93 | 0.50 | 15.195625 | 12.156500 | 3.039125 | 2.890875 |
- conservative blocker: approved maximum price exceeded
| conservative | NO TRADE | away | 0.5 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m009: Racing Club de Lens vs FK Bodø/Glimt

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: market leader is not decisive enough: top=0.4171, gap=0.0704

## m010: VfB Stuttgart vs Lille OSC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.53 | 0.51 | 5 | 5.61 | 0.50 | 15.215865 | 12.172692 | 3.043173 | 2.566827 |
| conservative | NO TRADE | home | 0.53 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261208T000720Z-m010-t24-ef0d168efade-1_1_1-conservative --approve
```
