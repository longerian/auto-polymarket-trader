# Daily strategy plan 20261211T000057Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Hamburger SV vs FC Schalke 04

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m002: AJ Auxerre vs Toulouse FC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m003: Udinese Calcio vs Frosinone Calcio

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.45 | 0.43 | 5 | 6.58 | 0.50 | 15.21214 | 12.169712 | 3.042428 | 3.537572 |
| conservative | NO TRADE | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
- conservative blocker: strategy unavailable: ValueError

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m003-t24-db667fb802bf-1_1_1-conservative --approve
```

## m004: Elche CF vs Sevilla FC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m005: Levante UD vs Deportivo Alavés

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3632, gap=0.0100

## m006: Cagliari Calcio vs Venezia FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is ambiguous

## m007: 1. FC Köln vs RB Leipzig

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.52 | 0.53 | 5 | 5.71 | 0.50 | 15.202305 | 12.161844 | 3.040461 | 2.669539 |
- conservative blocker: approved maximum price exceeded
| conservative | NO TRADE | away | 0.52 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

## m008: BV Borussia 09 Dortmund vs FC Augsburg

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.63 | 0.63 | 5 | 9.48 | 1.00 | 30.41445 | 24.331560 | 6.082890 | 3.397110 |
| conservative | NO TRADE | home | 0.63 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m008-t24-db667fb802bf-1_1_1-conservative --approve
```

## m009: SC Paderborn 07 vs SV 07 Elversberg

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.4171, gap=0.0804

## m010: VfB Stuttgart vs 1. FC Union Berlin

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m011: Fulham FC vs Brentford FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.43 | 0.43 | 5 | 6.88 | 0.50 | 15.213575 | 12.170860 | 3.042715 | 3.837285 |
| conservative | NO TRADE | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A | N/A |
- conservative blocker: strategy unavailable: ValueError

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m011-t24-db667fb802bf-1_1_1-conservative --approve
```

## m012: Ipswich Town FC vs Newcastle United FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.48 | 0.47 | 5 | 6.18 | 0.50 | 15.217635 | 12.174108 | 3.043527 | 3.136473 |
| conservative | NO TRADE | away | 0.48 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m012-t24-db667fb802bf-1_1_1-conservative --approve
```

## m013: Liverpool FC vs Leeds United FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.54 | 0.5 | 5 | 5.50 | 0.50 | 15.19155 | 12.153240 | 3.038310 | 2.461690 |
| conservative | NO TRADE | home | 0.54 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m013-t24-db667fb802bf-1_1_1-conservative --approve
```

## m014: Villarreal CF vs Rayo Vallecano de Madrid

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m015: Paris Saint-Germain FC vs Paris FC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m016: US Lecce vs US Sassuolo Calcio

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3632, gap=0.0100

## m017: Borussia Mönchengladbach vs Eintracht Frankfurt

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4286, gap=0.0985

## m018: Manchester City FC vs Chelsea FC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.61 | 0.6 | 5 | 9.78 | 1.00 | 30.41067 | 24.328536 | 6.082134 | 3.697866 |
| conservative | NO TRADE | home | 0.61 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m018-t24-db667fb802bf-1_1_1-conservative --approve
```

## m019: Málaga CF vs FC Barcelona

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.89 | 0.89 | 5 | 6.80 | 1.00 | 30.42643 | 24.341144 | 6.085286 | 0.714714 |
| conservative | NO TRADE | away | 0.89 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m019-t24-db667fb802bf-1_1_1-conservative --approve
```

## m020: Angers SCO vs RC Strasbourg Alsace

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.51 | 0.5 | 5 | 5.82 | 0.50 | 15.204605 | 12.163684 | 3.040921 | 2.779079 |
| conservative | NO TRADE | away | 0.51 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m020-t24-db667fb802bf-1_1_1-conservative --approve
```

## m021: Le Havre AC vs Le Mans FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3731, gap=0.0299

## m022: OGC Nice vs Racing Club de Lens

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4030, gap=0.0697

## m023: Stade Brestois 29 vs ES Troyes AC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.56 | 0.56 | 5 | 5.31 | 0.50 | 15.1951 | 12.156080 | 3.039020 | 2.270980 |
| conservative | NO TRADE | home | 0.56 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261211T000057Z-m023-t24-db667fb802bf-1_1_1-conservative --approve
```

## m024: Como 1907 vs Bologna FC 1909

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m025: Real Betis Balompié vs Real Racing Club

Decision: NO_TRADE
Research: invalid
- Blocker: Specialist sandbox could not reach any external data source during this run (web_search provider returned HTTP 402; web_fetch to all external endpoints blocked by network policy), so no current form, H2H, injury, or lineup evidence could be independently verified for this T-24 window.
- Blocker: research requires at least 2 independent publishers
