# Daily strategy plan 20261009T000502Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Genoa CFC vs ACF Fiorentina

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: 1. FC Union Berlin vs SV 07 Elversberg

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m003: 1. FSV Mainz 05 vs Bayer 04 Leverkusen

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m004: FC Augsburg vs FC Bayern München

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m005: SC Paderborn 07 vs VfB Stuttgart

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m006: TSG 1899 Hoffenheim vs Hamburger SV

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.68 | 0.68 | 5 | 11.20 | 1.00 | 38.0800 | 30.464000 | 7.616000 | 3.584000 |
| conservative | NO TRADE | home | 0.68 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261009T000502Z-m006-1_1_1-conservative --approve
```

## m007: Aston Villa FC vs Brentford FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m008: Chelsea FC vs AFC Bournemouth

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m009: Ipswich Town FC vs Fulham FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m010: Sunderland AFC vs Brighton & Hove Albion FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m011: Deportivo Alavés vs Club Atlético de Madrid

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m012: Lille OSC vs Le Havre AC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m013: FC Internazionale Milano vs Parma Calcio 1913

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.87 | 0.87 | 5 | 8.75 | 1.00 | 38.0625 | 30.450000 | 7.612500 | 1.137500 |
| conservative | NO TRADE | home | 0.87 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261009T000502Z-m013-1_1_1-conservative --approve
```

## m014: RB Leipzig vs Eintracht Frankfurt

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m015: Manchester United FC vs Tottenham Hotspur FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m016: FC Barcelona vs Getafe CF

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.91 | 0.91 | 5 | 8.37 | 1.00 | 38.0835 | 30.466800 | 7.616700 | 0.753300 |
| conservative | NO TRADE | home | 0.91 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261009T000502Z-m016-1_1_1-conservative --approve
```

## m017: AS Monaco FC vs Toulouse FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m018: FC Lorient vs Paris FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m019: Paris Saint-Germain FC vs Le Mans FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.91 | 0.91 | 5 | 8.37 | 1.00 | 38.0835 | 30.466800 | 7.616700 | 0.753300 |
| conservative | NO TRADE | home | 0.91 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261009T000502Z-m019-1_1_1-conservative --approve
```

## m020: Stade Brestois 29 vs Angers SCO

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m021: SSC Napoli vs Frosinone Calcio

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.67 | 0.67 | 5 | 11.36 | 1.00 | 38.0560 | 30.444800 | 7.611200 | 3.748800 |
| conservative | NO TRADE | home | 0.67 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261009T000502Z-m021-1_1_1-conservative --approve
```

## m022: Real Madrid CF vs Villarreal CF

Decision: NO_TRADE
Research: accepted
- Blocker: v1 paper risk book blocked
- Blocker: daily originated risk budget would be exceeded: 38.073100 + 7.613900 > 40

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.73 | 0.73 | 5 | 10.43 | 1.00 | 38.0695 | 30.455600 | 7.613900 | 2.816100 |
| conservative | NO TRADE | home | 0.73 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live
