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
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PolyApiException

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.53 | N/A | N/A | N/A | 0.50 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PolyApiException

## m015: Parma Calcio 1913 vs Cagliari Calcio

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m016: Fluminense FC vs Clube do Remo

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: ConnectError

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.69 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: ConnectError

## m017: RCD Espanyol de Barcelona vs Real Madrid CF

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | away | 0.69 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m018: SC Internacional vs CA Mineiro

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m019: CD Guadalajara vs Club Tijuana

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: ConnectError

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.65 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: ConnectError

## m020: Cruzeiro EC vs CR Flamengo

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m021: CF Montréal vs Los Angeles Galaxy

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m022: Charlotte FC vs D.C. United SC

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.54 | 0.54 | 5 | 6.90 | 0.50 | 19.05849 | 15.246792 | 3.811698 | 3.088302 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260821T000241Z-m022-t24-6bb97a42e961-1_1_1-conservative --approve
```

## m023: FC Cincinnati vs Seattle Sounders FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PolyApiException

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.56 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PolyApiException

## m024: Inter Miami CF vs Toronto FC

Decision: NO_TRADE
Research: accepted
- Blocker: Preferred conservative strategy is blocked
- Blocker: live preflight failed: PublicDataUnavailable

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | NO TRADE | home | 0.7 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: live preflight failed: PublicDataUnavailable

## m025: New York Red Bulls vs Chicago Fire FC

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing

## m026: Orlando City SC vs Real Salt Lake

Decision: NO_TRADE
Research: awaiting_research
- Blocker: research file is missing
