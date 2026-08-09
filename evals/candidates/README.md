# Continuous Eval Candidate Queue

Phase 4 turns failed Eval checks into durable **candidate** regression cases.
It deliberately stops before benchmark promotion or production mutation.

## Continuous loop

```text
production run
    ↓
production / trajectory / research eval
    ↓
failed required check
    ↓
deterministic candidate fingerprint
    ↓
evals/candidates/generated/<fingerprint>.json
    ↓
review / root-cause fix
    ↓
targeted eval + full regression
    ↓
explicit Silver/Gold benchmark decision
```

## One-command production loop

```bash
python scripts/run_continuous_eval.py \
  --db data/trader.db \
  --limit 20
```

This writes the production report to:

```text
data/eval-reports/production-latest.json
```

and review-only candidates to:

```text
evals/candidates/generated/
```

By default the wrapper exits successfully even when the **evaluated system** has
failures, because an Eval failure is evidence to record rather than a failure of
the mining script itself. Use `--fail-on-eval` only in a CI/regression gate where
a non-zero exit is desired.

You can also mine any saved Eval Harness report directly:

```bash
python scripts/mine_eval_candidates.py \
  --report data/eval-reports/production-latest.json \
  --out-dir evals/candidates/generated
```

Use `--dry-run` to inspect proposed candidates without writing files.

## Append-only identity

A candidate fingerprint is derived from:

- source Eval case id/category;
- workflow id when present;
- failed required check;
- hash of the source case evidence.

The observation timestamp is **not** part of identity, so replaying the same
failure does not create duplicate cases. Existing candidate files are skipped,
not overwritten. If the underlying failure evidence changes materially, the
source hash and candidate fingerprint change, producing a new review item.

## Governance

Every generated case is hard-coded as:

```json
{
  "tier": "candidate",
  "status": "needs_review",
  "governance": {
    "may_auto_promote_to_gold": false,
    "may_modify_live_state": false
  }
}
```

The generated `proposed_expectation` is only a review hint that the failed check
should pass. It is **not** Gold truth. OpenClaw may investigate the root cause,
propose a concrete regression fixture/rubric, and rerun evals, but it must not:

- promote the candidate to Gold without the explicit benchmark review path;
- delete/relax an existing failing benchmark merely to obtain PASS;
- retry trades or modify live strategy state because a candidate was generated;
- rewrite the source evidence to collapse distinct incidents.

## Human involvement

Most production engineering failures can be turned into candidate cases without
human work. Human review is reserved for:

- deciding whether a reusable candidate becomes a permanent benchmark;
- subjective Research/Veto Gold labels;
- ambiguous or promotion-critical expectations.

The result is a growing regression corpus without allowing the tested Agent to
write its own final exam answers.

The Phase 4 commands are implemented but are not automatically inserted into the
current OpenClaw cron in this PR. Deployment can replace the Phase 0 daily
production-eval command with `run_continuous_eval.py` only after the stacked PRs
have been reviewed and merged in order.
