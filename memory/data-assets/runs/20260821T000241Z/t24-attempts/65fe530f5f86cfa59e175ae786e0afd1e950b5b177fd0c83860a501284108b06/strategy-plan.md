# Daily strategy plan 20260821T000241Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Everton FC vs Crystal Palace FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m002: Ipswich Town FC vs Sunderland AFC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.3596, gap=0.0099

## m003: Nottingham Forest FC vs Leeds United FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.4171, gap=0.1206

## m004: Athletic Club vs Sevilla FC

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T13:00:00Z; strategy would be born-expired

## m005: Racing Club de Lens vs AJ Auxerre

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T13:15:00Z; strategy would be born-expired

## m006: Brentford FC vs Tottenham Hotspur FC

Decision: NO_TRADE
Research: invalid
- Blocker: market leader is not decisive enough: top=0.3892, gap=0.0394

## m007: FC Internazionale Milano vs AC Monza

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T14:30:00Z; strategy would be born-expired

## m008: Udinese Calcio vs Como 1907

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T14:30:00Z; strategy would be born-expired

## m009: Valencia CF vs RC Celta de Vigo

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m010: ES Troyes AC vs Paris FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m011: Le Mans FC vs Stade Brestois 29

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m012: OGC Nice vs FC Lorient

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m013: Toulouse FC vs Olympique Lyonnais

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m014: Genoa CFC vs SSC Napoli

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T16:45:00Z; strategy would be born-expired

## m015: Parma Calcio 1913 vs Cagliari Calcio

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m016: Fluminense FC vs Clube do Remo

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T17:00:00Z; strategy would be born-expired

## m017: RCD Espanyol de Barcelona vs Real Madrid CF

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T17:30:00Z; strategy would be born-expired

## m018: SC Internacional vs CA Mineiro

Decision: NO_TRADE
Research: accepted
- Blocker: trading window closed at 2026-08-22T19:30:00Z; strategy would be born-expired

## m019: CD Guadalajara vs Club Tijuana

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.65 | 0.65 | 5 | 11.53 | 1.00 | 38.12827 | 30.502616 | 7.625654 | 3.904346 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260821T000241Z-m019-t24-65fe530f5f86-1_1_1-conservative --approve
```

## m020: Cruzeiro EC vs CR Flamengo

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m021: CF Montréal vs Los Angeles Galaxy

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m022: Charlotte FC vs D.C. United SC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.54 | 0.55 | 5 | 6.90 | 0.50 | 19.05849 | 15.246792 | 3.811698 | 3.088302 |
- conservative blocker: approved maximum price exceeded

## m023: FC Cincinnati vs Seattle Sounders FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.56 | 0.57 | 5 | 13.33 | 1.00 | 38.14513 | 30.516104 | 7.629026 | 5.700974 |
- conservative blocker: approved maximum price exceeded

## m024: Inter Miami CF vs Toronto FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: approved maximum price exceeded

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.7 | 0.73 | 5 | 10.73 | 1.00 | 38.118325 | 30.494660 | 7.623665 | 3.106335 |
- conservative blocker: approved maximum price exceeded

## m025: New York Red Bulls vs Chicago Fire FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m026: Orlando City SC vs Real Salt Lake

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing
