# Daily strategy plan 20260812T000017Z

Preferred mode: conservative

No order or cancellation was sent.

## m001: AS Omónoia Leukosías vs Lincoln Red Imps FC

Decision: NO_TRADE
Research: invalid
- Blocker: research invalid: ValidationError

## m002: Beşiktaş JK vs FC Hradec Králové

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | home | 0.75 | 0.75 | 5 | 10.10 | 1.00 | 38.34844 | 30.678752 | 7.669688 | 2.430312 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260812T000017Z-m002-t24-84f7dd9bff56-1_1_1-conservative --approve
```

## m003: Górnik Zabrze vs Ferencvárosi TC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers
- Blocker: research top outcome conflicts with market leader

## m004: Páfos FC vs FC Red Bull Salzburg

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers
- Blocker: market leader is not decisive enough: top=0.4112, gap=0.0914

## m005: Universitatea Craiova CS vs Kuopion PS

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m006: KF Víkingur vs FC Thun

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least one evidence source

## m007: KÍ vs KKS Lech Poznań

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m008: PFK CSKA Sofia vs MH Maccabi Tel Aviv

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least one evidence source

## m009: RSC Anderlecht vs PAOK

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least one evidence source

## m010: Rangers FC vs Jagiellonia Białystok

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least 2 independent publishers

## m011: Heart of Midlothian FC vs Sport Lisboa e Benfica

Decision: RECOMMEND
Research: accepted

| Mode | Status | Covered | Limit | Ask | Minimum | Target | Risk scale | Reference capital | Cash reserve | Max loss | Profit |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| conservative | READY | away | 0.68 | 0.68 | 5 | 11.10 | 1.00 | 38.34384 | 30.675072 | 7.668768 | 3.431232 |

Manual execution after operator approval:

```powershell
python trader.py execute --strategy daily-20260812T000017Z-m011-t24-84f7dd9bff56-1_1_1-conservative --approve
```

## m012: KF Egnatia Rrogozhinë vs Shamrock Rovers FC

Decision: NO_TRADE
Research: invalid
- Blocker: research requires at least one evidence source
