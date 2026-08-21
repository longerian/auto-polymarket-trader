# Missing Signals Register — Versioned Schema Contract

- **Schema version:** 3 (2026-08-21, PR #74 R3)
- **Authority:** this repo-side contract file is the single source of truth
  for the register's column layout and fail-closed rules. The live
  workspace-authority register
  (`~/.openclaw/workspace/memory/polymarket/patterns/missing-signals.md`)
  follows this schema; the repo-side rsync copy under
  `memory/patterns/missing-signals.md` may lag and is never edited directly.
- Regression tests (`tests/test_hindsight_gap_contracts.py`) pin the header
  line below verbatim, so the schema cannot drift silently even on machines
  without the OpenClaw workspace.

## Canonical header (v2)

```
| first_seen_at | last_seen_at | occurrence_count | 日期 | 联赛/场景 | missing_signal | pre_match_source_url | published_at | decision_cutoff_at | 赛后证据源 | 分类 |
```

## Columns

| Column | Meaning |
|---|---|
| `first_seen_at` / `last_seen_at` | First / most recent recurrence date of the scenario |
| `occurrence_count` | Recurrence counter; `>= 2` suggests AUTO_TUNING_RULES promotion (still via shadow/eval/human approval) |
| `日期` | Date of the entry |
| `联赛/场景` | League or scenario key used for must-check matching |
| `missing_signal` | The pre-match signal that was publicly available but missed |
| `pre_match_source_url` | URL proving pre-decision publication (required for must-check) |
| `published_at` | Publication timestamp of that source |
| `decision_cutoff_at` | Generated/frozen timestamp of the research artifact the decision actually used (T-2 overrides T-24). **The anti-hindsight boundary.** |
| `赛后证据源` | Post-match evidence source (analysis, presser, report) |
| `分类` | `未查` / `被淹没` / `源质量` / `观察` |

## Fail-closed rules (schema-level invariants)

1. Must-check (`未查`) entries require `pre_match_source_url` present and
   `published_at <= decision_cutoff_at`.
2. `decision_cutoff_at` is the decision-time artifact timestamp — **not
   kickoff**. Signals published after the decision cutoff but before kickoff
   are post-match observations only.
3. Missing or unobtainable `decision_cutoff_at` fails the whole entry closed
   to `观察`. The boundary is **not kickoff** — kickoff is never the rule.
4. Recurrence updates `last_seen_at` + increments `occurrence_count`; never
   duplicates a row for the same scenario.
5. **Consumer eligibility filter (R3):** the must-check gate (scan-12h.md
   step 4 + t2-dispatch.md T-2 ladder) consumes ONLY rows with
   `分类 == 未查` AND all three of `pre_match_source_url` /
   `published_at` / `decision_cutoff_at` valid (not missing, not
   `(待验证)`, not `n/a`) AND `published_at <= decision_cutoff_at`.
   Any missing field fails closed and must not affect high confidence.
   Category consumption semantics:
   - `观察`: post-mortem record only — never injected as a query, never
     gates confidence.
   - `源质量`: source exclusion / down-rank rule only — not a
     "must-search this signal" gate.
   - `被淹没`: requires explicit contrary_case / evidence-weight handling
     in research — NOT the same semantics as the `未查` must-check query gate.
6. **Legacy migration (R3):** any legacy `未查` row that cannot prove
   `published_at <= decision_cutoff_at` must be demoted to `观察`
   (verified rows may be re-promoted later); it must never remain in the
   must-check-eligible set.

## Attribution taxonomy (variance vs research gap, R3)

Every wrong market is classified into exactly one of:

- `research_gap` — a verifiable pre-match signal was missed / drowned /
  source-polluted. The ONLY category eligible for the must-check register,
  and only after decision-cutoff verification.
- `execution_of_known_risk` — the risk was identified pre-match; the result
  landed in the contrary case. No new missing signal.
- `match_variance` — model logic held but the outcome was dominated by
  finishing variance, keeper over-performance, deflections, red cards, etc.
  No new missing signal.
- `post_decision_information` — information that only appeared after the
  decision cutoff. Observation only.

Only `research_gap` entries that pass `published_at <= decision_cutoff_at`
may enter the must-check register. `match_variance` /
`post_decision_information` never become must-checks.

## Post-match source ladder (R3)

For each wrong market, evidence is gathered in strict priority order (not
ad-hoc web search):

1. First-party official sources: club site / official social / official
   YouTube, head-coach post-match presser, player interviews, league/cup
   official match report, disciplinary/injury update.
2. High-quality professional media: local-language mainstream sports media
   of the match's country/league first (K League → Korean, Liga MX →
   Spanish), then The Athletic / BBC / Sky / Guardian / ESPN. No
   English-only blanket searches.
3. Reliable beat reporters / football correspondents / tactical analysts:
   explain rotation, lineup intent, tactical changes, injury context,
   fixture objectives (the "why").
4. Structured match data: xG, shots, field tilt, lineup changes, sub
   timings, cards, injuries — to separate "research logic wrong" from
   "match variance".

Tooling (Tavily / TikHub) is a retrieval entry point only. Final evidence
must record the original source URL, publisher, and publication time;
aggregators / second-hand paraphrases never replace original statements.
Key attributions require a first-party source, or cross-confirmation from
at least two independent reliable sources; a single low-quality source
never enters attribution directly.

## Structured post-match evidence fields (R3)

Each post-match evidence record carries:

- `post_match_claim` — the key cause/signal the post-match material reveals
- `post_match_source_url`
- `post_match_source_name`
- `post_match_source_type`: `official_club | coach_presser |
  player_interview | official_match_report | professional_media |
  beat_reporter | tactical_analysis | match_data`
- `post_match_published_at`
- `reliability_note`
- `observed_match_fact` (optional): xG / lineup / cards / subs facts

## Claim → pre-match backsearch → evidence diff chain (R3)

Every candidate gap must: (1) state a `post_match_claim`; (2) back-search
pre-match material for `pre_match_source_url`; (3) verify
`published_at <= decision_cutoff_at` (else `观察`); (4) diff against the
decision-time research artifact's original `evidence[]` to classify
`未查` / `被淹没` / `源质量` / `观察`; (5) emit the mapping in the daily
report's Hindsight Gap section. The loop must answer: why did the match
differ from the prediction? Was the cause knowable at decision time? If
knowable, why did the research fail to use it?

## Changelog

- v3 (2026-08-21): R3 — consumer eligibility filter + category consumption
  semantics + legacy demotion rule; attribution taxonomy (variance vs
  research gap); post-match source ladder; structured post-match evidence
  fields; claim → pre-match backsearch → evidence diff chain.
- v2 (2026-08-21): add `decision_cutoff_at` column; anti-hindsight boundary
  redefined from kickoff to decision cutoff (PR #74 R2 review).
- v1 (2026-08-20): initial register seeded from dual-judge adjudication.
