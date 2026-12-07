# Daily strategy plan 20261012T000510Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: Racing Club de Lens vs Sporting CP

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.3831, gap=0.0199

## m002: Sabah FK vs SK Slavia Praha

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m003: Arsenal FC vs Lille OSC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m004: Club Atlético de Madrid vs Manchester United FC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m005: FC Internazionale Milano vs Club Brugge KV

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m006: Galatasaray SK vs FC Barcelona

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m007: RB Leipzig vs PSV

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.56 | 0.56 | 5 | 13.60 | 1.00 | 38.0800 | 30.464000 | 7.616000 | 5.984000 |
| conservative | NO TRADE | home | 0.56 | N/A | N/A | N/A | 1.00 | N/A | N/A | N/A | N/A |
- conservative blocker: strategy definition is not live

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20261012T000510Z-m007-t24-638a684ed127-1_1_1-conservative --approve
```

## m008: Viking FK vs FC Bayern München

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m009: Villarreal CF vs SSC Napoli

Decision: NO_TRADE
Research: invalid
- Blocker: research top outcome conflicts with market leader
- Blocker: research requires at least 2 independent publishers
