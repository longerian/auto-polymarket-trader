# T-24 and T-2 research schema

Use Codex web access and cite evidence-backed sources. Do not invent sources or
probabilities. The research artifact ranks the market's three 90-minute outcomes;
it does not replace market probabilities or calculate a stake.

Search in the competition's primary local language first. Prefer official
league and club sources in that language for match identity, availability,
suspensions, press conferences, squads, and match centres; use English or
other-language reporting only to supplement them. For K League this means Korean
queries and Korean official club/K League sources; for Liga MX, Spanish sources.
Keep the original source URL and describe any translation or availability limit
in `reliability_note`.

For Liga MX specifically, check the official Liga MX fixture/disciplinary pages
and both clubs' Spanish-language official squad, medical/team-news, press
conference, and match-centre pages before Mexican media or prediction sites.

Before assigning confidence, follow the candidate-specific language plan in the
generated research brief and exhaust this source ladder:

1. official competition, disciplinary, and both clubs' local-language pages;
2. reliable local beat reporters or established local sports publications;
3. independent form/statistics sources and venue weather;
4. betting previews only as weak context or a lead to verify elsewhere.

Aim for at least three material evidence items from at least two independent
publishers, including a primary/local source when available. A single prediction
site cannot support medium or high confidence. If the current run has not
completed the source ladder, leave the candidate artifact missing so a later
run can continue; do not create a shallow low-confidence file just to finish the
batch. After a genuine full search, low confidence remains valid. For live
strategy 1.1.1 it is a soft limitation rather than an automatic blocker, but it
can only proceed when the independent-source minimum, market-leader alignment,
and market-strength thresholds all pass and no hard veto exists.

At T-24, do not require a confirmed lineup that is not normally released yet.
Current availability plus a reliable expected lineup and both teams' match-cycle
reporting can be sufficient. Missing a dedicated travel or weather article is
also not an automatic veto: verify rest/travel from the schedule and venue, and
weather from a reliable forecast, then record only material effects.

Write one UTF-8 JSON object at the exact candidate path requested by the
workflow. Build every value from the current candidate or cited research. The
table is schema guidance, not a copyable artifact:

| Field | Required source-derived value |
|---|---|
| `market_id` | `<market id copied from the candidate manifest>` |
| `researched_at` | `<current UTC timestamp generated at research time>` |
| `ranking` | `<complete evidence-based permutation of home, draw, away>` |
| `confidence` | `<low, medium, or high justified by current source quality>` |
| `market_consistency` | `<aligned or conflict after comparing the first-ranked result with the current market leader>` |
| `evidence` | `<one or more current evidence objects derived from opened sources>` |
| `veto_reasons` | `<hard source-derived blockers; use an empty array only after actively checking for vetoes>` |
| `limitations` | `<soft uncertainty or information gaps that do not independently forbid a trade>` |
| `contrary_case` | `<strongest sourced case against the preferred outcome>` |
| `summary` | `<concise conclusion supported by the listed evidence>` |

Each `evidence` object must contain these source-derived fields:

| Field | Required source-derived value |
|---|---|
| `claim` | `<specific fact supported by the opened source>` |
| `source_url` | `<actual URL of the opened source>` |
| `source_name` | `<actual publisher or primary source name>` |
| `published_at` | `<source publication timestamp in UTC, or null only when unavailable>` |
| `supports` | `<home, draw, away, or null according to the claim>` |
| `reliability_note` | `<specific reason the source is usable and any limitation>` |

## Validate the contract

- Set `ranking` to each of `home`, `draw`, and `away` exactly once.
- Include at least one relevant evidence item and cite its actual URL in the
  conversational result.
- Include a non-empty `contrary_case`, even when the preferred result looks
  strong.
- Add a `veto_reasons` item for unclear 90-minute settlement, material evidence
  contradicting the market leader, stale material facts, missing tradable
  prices, or another hard reason to make no trade. Put ordinary weak evidence,
  unavailable confirmed T-24 lineups, and non-material context gaps in
  `limitations`; lower `confidence` accordingly.
- Never add an AI probability, Kelly fraction, invented numerical edge, stake,
  price, fee, or order instruction. Python/SQLite owns every deterministic value.
- Validate the finished JSON through the workflow rather than copying a sample.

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
