# T-24 and T-2 research schema

Use Codex web access and cite evidence-backed sources. Do not invent sources or
probabilities. The research artifact ranks the market's three 90-minute outcomes;
it does not replace market probabilities or calculate a stake.

Write one UTF-8 JSON object at the exact candidate path requested by the
workflow. Use the full market id from the candidate manifest and a timezone-aware
UTC `researched_at` timestamp.

```json
{
  "market_id": "full market ID from candidates.json",
  "researched_at": "2026-07-20T12:00:00Z",
  "ranking": ["home", "draw", "away"],
  "confidence": "high",
  "market_consistency": "aligned",
  "evidence": [
    {
      "claim": "specific, attributable match fact",
      "source_url": "https://source.example/item",
      "source_name": "source name",
      "published_at": "2026-07-20T10:30:00Z",
      "supports": "home",
      "reliability_note": "why this source is usable"
    }
  ],
  "veto_reasons": [],
  "contrary_case": "strongest evidence against the preferred result",
  "summary": "concise conclusion"
}
```

## Validate the contract

- Set `ranking` to each of `home`, `draw`, and `away` exactly once.
- Set `confidence` to `low`, `medium`, or `high`.
- Set `market_consistency` to `aligned` or `conflict`.
- Include at least one relevant evidence item. Use `supports` as `home`, `draw`,
  `away`, or null when the source is contextual.
- Include a non-empty `contrary_case`, even when the preferred result looks
  strong.
- Add a `veto_reasons` item for unclear 90-minute settlement, weak or conflicting
  evidence, stale material facts, material price uncertainty, or another reason
  to make no trade.
- Never add an AI probability, Kelly fraction, invented numerical edge, stake,
  price, fee, or order instruction. Python/SQLite owns every deterministic value.

## Research at T-24

Verify match identity, kickoff, competition, 90-minute rules, team availability,
form context, schedule/travel, likely lineups, tactics, and relevant weather.
Prefer official and primary sources, then reliable independent reporting. Record
publication time and reliability limits. Treat historical head-to-head as weak
context rather than decisive evidence.

## Recheck at T-2

Use the same strict schema at the exact scoped T-2 path. Refresh late injuries,
suspensions, confirmed or likely lineups, weather, travel, material late news,
kickoff, market identity, and rules. Do not copy the T-24 conclusion without
current evidence. A missing or stale T-2 artifact blocks execution.
