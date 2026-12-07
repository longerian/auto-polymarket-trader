# Daily strategy plan 20260828T144244Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Real Racing Club vs Elche CF

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: FC Bayern München vs VfB Stuttgart

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-28T16:30:00Z; strategy would be born-expired

## m003: Lille OSC vs Paris Saint-Germain FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-28T16:45:00Z; strategy would be born-expired

## m004: AC Milan vs Venezia FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-28T16:45:00Z; strategy would be born-expired

## m005: Crystal Palace FC vs Manchester City FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-28T17:00:00Z; strategy would be born-expired

## m006: Deportivo Alavés vs Villarreal CF

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-28T17:30:00Z; strategy would be born-expired

## m007: Liverpool FC vs Nottingham Forest FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m008: 1. FC Köln vs TSG 1899 Hoffenheim

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m009: 1. FC Union Berlin vs Eintracht Frankfurt

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m010: 1. FSV Mainz 05 vs SC Paderborn 07

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-29T11:30:00Z; strategy would be born-expired

## m011: RB Leipzig vs Borussia Mönchengladbach

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-29T11:30:00Z; strategy would be born-expired

## m012: SV 07 Elversberg vs Bayer 04 Leverkusen

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-29T11:30:00Z; strategy would be born-expired

## m013: AFC Bournemouth vs Everton FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m014: Coventry City FC vs Hull City AFC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-29T12:00:00Z; strategy would be born-expired

## m015: Levante UD vs Real Betis Balompié

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m016: RC Strasbourg Alsace vs Racing Club de Lens

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m017: BV Borussia 09 Dortmund vs Hamburger SV

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.75 | 0.71 | 5 | 10.02 | 1.00 | 38.04469 | 30.435752 | 7.608938 | 2.411062 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260828T144244Z-m017-t24-47ae7827b44b-1_1_1-conservative --approve
```

## m018: Tottenham Hotspur FC vs Newcastle United FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m019: AC Monza vs Udinese Calcio

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m020: ACF Fiorentina vs Frosinone Calcio

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.6 | 0.58 | 5 | 12.43 | 1.00 | 38.0358 | 30.428640 | 7.607160 | 4.822840 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260828T144244Z-m020-t24-47ae7827b44b-1_1_1-conservative --approve
```

## m021: US Sassuolo Calcio vs Torino FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m022: Real Sociedad de Fútbol vs RCD Espanyol de Barcelona

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.52 | 0.54 | 5 | 7.14 | 0.50 | 19.00954 | 15.207632 | 3.801908 | 3.338092 |
- conservative blocker: approved maximum price exceeded

## m023: AJ Auxerre vs Angers SCO

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.5 | 0.48 | 5 | 7.42 | 0.50 | 19.01375 | 15.211000 | 3.802750 | 3.617250 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260828T144244Z-m023-t24-47ae7827b44b-1_1_1-conservative --approve
```

## m024: FC Lorient vs ES Troyes AC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.52 | 0.52 | 5 | 7.14 | 0.50 | 19.00954 | 15.207632 | 3.801908 | 3.338092 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260828T144244Z-m024-t24-47ae7827b44b-1_1_1-conservative --approve
```

## m025: Olympique Lyonnais vs Le Havre AC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.66 | 0.66 | 5 | 11.34 | 1.00 | 38.058175 | 30.446540 | 7.611635 | 3.728365 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260828T144244Z-m025-t24-47ae7827b44b-1_1_1-conservative --approve
```

## m026: Stade Brestois 29 vs Toulouse FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m027: Juventus FC vs Parma Calcio 1913

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.79 | 0.79 | 5 | 9.53 | 1.00 | 38.03876 | 30.431008 | 7.607752 | 1.922248 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260828T144244Z-m027-t24-47ae7827b44b-1_1_1-conservative --approve
```

## m028: Sevilla FC vs Club Atlético de Madrid

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m029: Chelsea FC vs Brighton & Hove Albion FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m030: Leeds United FC vs Brentford FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m031: Sunderland AFC vs Fulham FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m032: Paris FC vs OGC Nice

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m033: SC Freiburg vs SV Werder Bremen

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing
