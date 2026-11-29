# V3-06N: Prefect child-input publication characterization

- Date: 2026-11-29
- Parent / semantic ledger: #143 / #181
- Base `v3` SHA: `56bf5caf6f166ab2681d180101873e9372457e63`
- Scope: fixture-only loopback Prefect characterization and this ADR

## Decision

Extend the existing V3-06G fixture-only Prefect flow and its sole typed
task with exactly one V3-06N accepted mode
(`spawn_completion_input_publication`, driven by the one new
`provider-completion-input-publication` scenario of the independent
test driver). The mode reuses the unchanged real two-unit
C4A/C4B1/C4B2/C4B3B/C4C1 chain and the genuine sequence-4 C4C2
`COMMITTED` completion with its exact same-request prefix-4 replay —
the same sample every 06K/06L/06M accepted row uses — and adds only
publication-boundary evidence around it. Like the 06M rows, the
scenario seeds the parent `DomainJob` with the far-future fixed
deadline so the unchanged pure d4c1 envelope policy remains derivable
inside the row.

Inside the one task process that owns the genuine completion, the mode
explicitly initializes one fixture-specific fresh private POSIX root
under the temporary scenario root that holds the isolated V3 store,
through the unchanged `initialize_sidecar_child_input_content_root`,
and verifies it byte-identically through the unchanged
`verify_sidecar_child_input_content_root`. It selects exactly one
fixed preselected ordinal (ordinal 1), derives both units' canonical
D3B content through the unchanged
`derive_sidecar_child_input_content`, and invokes the unchanged
`publish_sidecar_child_input_content` with exactly the genuine
completion, the ordinal, and the root; it then invokes the identical
request again and proves the exact replay — the same sole `COMMITTED`
disposition with every exact authorized leaf (canonical content,
intent, and commit) byte-, mode-, link-count-, and file-identity
identical and no new leaf of any kind. The strict D3B canonical bytes,
reference, digest, and derived store path are proven by the deriver
and by `resolve_sidecar_child_input_content` before and after the
replay; the intent and commit records are inspected only at their
exact authorized leaf names (opened read-only no-follow — never by
globbing or link-following) for the frozen canonical key sets, bytes,
nonce, publication identity shape, exact source/unit/ref/digest/size
binding, and the target file identity. The other unit's publication
stays typed-absent before and after every step, proven through the
same strict resolver over that unit's own derived canonical reference
and the read seam's fixed typed value-free rejection. One controlled
invalid built-in integer ordinal (3, an exact `int` outside the
two-unit inventory) is rejected by the unchanged derivation alone with
its fixed typed value-free message and zero filesystem writes,
re-proven by the unchanged exact leaf state, strict resolutions, and
root identity. The unchanged pure d4c1 policy re-derived over the same
genuine completion still labels every source-bound child candidate's
input publication explicitly `unverified` and binds the selected
candidate to exactly the published ref and digest: publication is
content-store evidence only and upgrades no label. The provider and
C4C2 counting ports, both stub counters, the four-row prefix, and the
persisted parent facts stay exactly at their post-C4C2 values.

## Permitted evidence and transport

Everything about the publication stays inside the task process: the
root path, root identity, store id, refs, digests, payload bytes,
intent/commit records, nonces, publication identity, handles, proofs,
and full values are never serialized, returned, logged, or rendered.
The bounded Prefect result of the mode is exactly the 06K four-field
safe summary (C4C2 disposition value, committed sequence-4 checkpoint
id and semantic fingerprint, gated inventory id) plus one fixed
publication classification string (`published`) and the preselected
fixed integer ordinal — the only integer the result carries. The
test-owned executor observes that tuple through the same one bounded
client read plus the bounded read-only unit/authorization discovery
join, and republishes only the fixed classification/ordinal summary.
The existing independent strict V3-store reader subprocess re-proves
the unchanged four-row prefix, the unique parent with its exact
attempt/lease facts, both unit/outcome rows, the zero-row
child-binding table, and the unchanged table counts. No child job,
binding, schedule, claim, lease, or sequence-5 row exists anywhere,
and no seq5/registration effect of any kind is simulated.

## Boundaries

No production module, publication/root/staging contract, C4C2/C4D1
surface, V2 code, CI configuration, runner, proxy, or production
network behavior changes; the five additionally imported d4-family
modules are loaded only inside the one new branch of the test fixture.
No runtime/provider/gateway/OpenClaw credentials, production database
or data, cron, trading, authorization, strategy, risk, or research
semantics are used. The only filesystem artifacts are the isolated
characterization's existing temporary state, the fixture-fresh private
content root beneath it, and the one published digest's protocol
leaves — all removed by the scenario's existing state-root cleanup.
This characterization grants no registration, scheduling,
child-success, parent-finish, GREEN, approval, or execution authority,
and the `unverified` publication label of the d4c1 candidates is
deliberately unchanged.

## Validation

Concrete edits were made by Claude Code using the operator-configured
GLM model in the isolated branch checkout. Codex owns independent
review of the final exact PR head and the required Linux CI gates.
Local
execution of Python and Ruff was blocked by the session's command
permission mode, so no compile, lint, or test run was performed by the
implementer in this session. Codex owns the broader Linux validation
(focused 06N characterization, the 06A-M regressions, static
import/boundary guards, Ruff, and the full suite) and the independent
review; this ADR claims no CI outcome and no review decision.
