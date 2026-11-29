# V3-06M: Prefect child-envelope policy characterization

- Date: 2026-11-29
- Parent / semantic ledger: #143 / #181
- Base and sole merge target: `v3` at `48aefd054ee61699d77db794d508059ba3b52e03`
- Scope: fixture-only loopback Prefect characterization and this ADR

## Decision

Extend the existing V3-06G fixture-only Prefect flow and its sole typed task
with two V3-06M modes. Both reuse the real two-unit C4A/C4B/C4C chain from
V3-06K/06L, including the same-request C4C2 replay and the exact parent
DomainJob snapshot. The accepted mode calls the unchanged pure
`derive_sidecar_child_envelope_policy` on the genuine C4C2 `COMMITTED` result
and its genuine replay. The rejected mode calls it on the genuine typed
zero-write blocked C4C2 result from the existing mixed C4J inventory.

The accepted characterization checks descriptor order and each candidate's
source/spec/job identity, fixed policy key/version, sequence-4 `recorded_at`
time derivation, UTC cadence boundary capped by the exact parent deadline,
initial attempt values, canonical D3B bytes, D4B1 reference and digest, and the
explicit `unverified` publication label. Repeating the policy over the exact
same C4C2 replay must return the same candidates and proof. Existing C4C2 port
counters, provider stubs, strict readbacks and fresh independent reader remain
unchanged: the policy adds no spawn, persistence, child job/binding,
publication, claim/start, sequence 5, collect, clock or I/O source.

Only the fixed classification, two content-addressed prospective child job
identifiers, and policy fingerprint are added to the bounded Prefect result.
Full canonical bytes, handles, proofs, candidates, leases and input/output
values remain inside the task process. Prefect completion remains operational
evidence only; publication stays explicitly unverified.

The blocked mode must raise the policy's fixed typed rejection and return no
candidate identifiers or proof fingerprint. Its independently reopened store
must retain the original parent and the valid prefix-3 mixed-inventory facts,
with no sequence-4/5 checkpoint or child effect.

## Boundaries

No production module, policy parameter, C4C2/C4D1 contract, V2 surface, CI
configuration, runner, proxy or production network behavior changes. No
runtime/provider/gateway/OpenClaw credentials, production database or data,
cron, trading, authorization, strategy, risk or research semantics are used.
The only persistent artifacts are the isolated Prefect characterization's
existing temporary state, which is removed by its fixture cleanup.

## Implementation handoff record

The repository ownership workflow requires Claude Code to implement the
approved plan and Codex to review independently. The configured Claude Code
entrypoint returned HTTP 429 with the explicit message that the five-hour
usage allowance was exhausted until `2026-11-29 11:10:51`. A process check
found no running Claude Code session to terminate. Under the operator's
handoff instruction, Codex continued in the same isolated worktree and branch;
the base checkout and all protected 06I/06K artifacts were left untouched.

## Validation and review record

Local validation completed:

- Windows Prefect module: 56 passed, 46 expected platform skips.
- Existing child-job-spec and child-envelope policy/boundary suites: 125 passed.
- Linux focused 06K, 06L and 06M accepted/rejected scenarios: 6 passed on the
  final code.
- Linux 06A/B/C and 06G–L collection: 34 passed before the 06L indentation
  correction; the two 06L cases were then rerun with both 06M cases and all four
  passed.
- `py_compile`, Ruff on both changed Python files, and `git diff --check` passed.

Independent Codex review passed on final implementation commit
`34201209bff6ccd15e9cf14e2d1a55e6afd2e466`. The required `focused-tests`,
`v3-characterization`, and `full-suite` CI jobs passed on that implementation
head in [Actions run 46222920295](https://github.com/longerian/auto-polymarket-trader/actions/runs/46222920295).

This characterization does not grant registration, publication, scheduling,
child-success, parent-finish, GREEN, approval or execution authority.
