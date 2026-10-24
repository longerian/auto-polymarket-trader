# V3-04V3f1a C2b receipt-keyed immutable publication read foundation

- Status: **FROZEN CODEX ADR — read-only receipt/output-keyed publication lookup**
- Date: 2026-10-24
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: isolated `v3` at `6731baba179736b6a03e23bc8332506251189ebd` (PR #469)
- Scope: one C2b repository lookup capability; no child bridge or output association
- Plan, module/safety boundaries, acceptance, and review decision: Codex
- Concrete file/code implementation and findings revisions: operator-configured local Claude Code CLI

## Feasibility and threat model

The C2b v3 schema already enforces `UNIQUE (receipt_id, selected_output_ref)` on immutable `agent_publication_intents`. This is a durable lookup edge for one exact C2a receipt ID and one selected output reference. It says only that C2b accepted that pair as its immutable publication intent. It does not connect the receipt to a STARTED child, prove who supplied the receipt ID, or prove current bytes or downstream acceptance.

The current `AgentPublicationRepository.get(publication_id)` is the only public record read, and its intent and commit selects are separate statements with no explicit read transaction. Its result is caller-keyed and cannot be treated as an atomic receipt/output lookup. C2a's immutable receipt codec, C2b intent/commit codecs, root binding, existing fixed error classes, and current-version V3 store validation are reusable. The unique index permits exact pair location without schema or migration changes.

Threats in scope are a caller-supplied foreign/malformed key, corrupt or duplicate intent rows, intent/receipt/commit disagreement, wrong publication root, unsupported store or record schema, and concurrent commit/lookup races. The response must derive only from a single SQLite read snapshot and strict reconstruction of all relevant durable rows; caller-copied records are never evidence. SQLite uniqueness is defense in depth, not a substitute for rejecting a duplicate/corrupt fixture.

## Decision

Add one public, read-only method named `get_by_receipt_output(receipt_id, selected_output_ref)` on the existing `AgentPublicationRepository`. It returns the existing immutable `AgentPublicationRecord` or `None` for an absent exact pair. It does not read output bytes or inspect the publication filesystem.

The implementation must use one explicit SQLite `BEGIN` / `COMMIT` read transaction on the repository's validated connection, with all pair lookup, C2a receipt lookup, intent reconstruction, root binding check, and optional C2b commit lookup/validation inside that snapshot. It must not call `get()` as a second non-atomic read, `_publication_transaction`, `recover`, or any write-capable/ filesystem-verifying path. If the connection cannot safely start or finish that scoped transaction, classify the result through the existing fixed, value-free store error surface and fail closed. Every error path rolls back only the transaction started by this method.

For a present row, re-use the exact existing C2a receipt, C2b intent, and C2b commit decoders and the existing explicit-root binding check. Validate the receipt fingerprint against the decoded intent and validate each decoded commit field against its decoded intent (publication ID, intent fingerprint, receipt ID/fingerprint, selected output ref/digest, root identity, and canonical target identity). State is PREPARED only when no commit row exists; it is COMMITTED only when its strictly decoded, matching commit row exists. COMMITTED describes only the durable C2b record in this snapshot.

Malformed input maps to the repository's fixed request rejection. No matching pair returns `None`; a valid but unrelated receipt/ref is not guessed, normalized, or widened. Any matching but malformed, multiply matched, foreign-root, receipt-missing/mismatched, commit-missing/mismatched, or unknown-schema record fails closed using the existing fixed corruption/root/store error classes as applicable. Never include IDs, refs, paths, SQL, payloads, exception causes, or other values in public error text, context, or repr.

The lookup adds no schema, index, migration, writer, production caller, API/CLI/UI, or new authority. Existing `publish`, `recover`, and `get(publication_id)` behavior remains unchanged. A positive lookup is a **record lookup**, not a proof: it establishes no child association, Gateway acceptance provenance beyond the decoded C2a receipt row, live publication bytes, currentness, delivery, child success, GREEN, or execution permission.

## Module and safety boundaries

Allowed: existing C2b repository/model/codec/error modules and focused C2b tests; a narrowly scoped characterization assertion only if required to prove no production caller or public import expansion.

Forbidden: C2a accept or C2b publish/recover invocation from the new method; child/receipt bridge or mapping; output-byte or filesystem target access; directory traversal; schema/write migration; new index; Agent, Gateway, provider, OpenClaw configuration/credential/runtime-profile, scheduler, Prefect, CLI/API/UI or production caller; V2/master/live database; `data/` or `data/trader.db`; strategy, research, risk, approval, trading, or execution changes.

All test databases and publication roots use explicit isolated V3 `CandidateStore` fixtures and `tmp_path`. Tests must compare durable rows and connection transaction state before and after reads. No production store or data directory may be opened.

## Acceptance matrix

1. Exact receipt/output pair locates one PREPARED and one COMMITTED record; same receipt with multiple output refs resolves only the requested pair.
2. Absent pair, valid foreign receipt, and valid foreign output ref return no record. Invalid key shapes reject with fixed sanitized request errors.
3. Wrong root, tampered intent/receipt/commit, unsupported store/record schema, duplicate/corrupt rows, and injected SQL/transaction failures fail closed with stable existing error classes and no value-bearing message, context, or cause.
4. A concurrent writer committing between lookup SQL statements cannot produce a mixed PREPARED/COMMITTED view; one snapshot yields one internally consistent state. Transaction start/commit failure returns no record and does not leave this method's transaction open.
5. Read-only assertions show no database row, schema, filesystem target, or output byte changes/reads. PREPARED is never promoted by lookup; COMMITTED makes no assertion about the target's present contents.
6. Existing `publish`, `recover`, and `get` tests/behavior remain unchanged. No production import/caller, permission expansion, child association, Gateway dispatch, or runtime-profile trust claim is introduced.
7. Run focused C2b tests, affected V3/packaging and characterization suites, Ruff, compile checks, and exact diff/scope checks. Local validation must finish within the existing CI/full-suite 35-minute budget; do not skip tests or extend that budget.
8. One independent PR targets only `v3`. Merge only after Codex records an adversarial exact-head review **PASS**, and the exact PR head has green Linux `focused-tests`, `v3-characterization`, and `full-suite` checks within the existing 35-minute full-suite budget. Then record the consumed/unconsumed semantic ledger and review/CI evidence on #143/#181, fast-forward the clean primary `v3` checkout, and safely clean this feature worktree/branch.

## Stop conditions and non-goals

Stop and report the smallest unresolved seam if the unique index cannot support strict exact-pair selection or if the lookup cannot reconstruct receipt, intent, commit, root, and state within the one read transaction without schema changes. In that case, revise this ADR to characterization-only and do not return a proof-shaped result.

This slice deliberately leaves unconsumed the C6a child-to-receipt bridge, C6b dispatch/runtime-profile trust, C2a receipt provenance beyond its own stored semantics, current output bytes, output association/acceptance/delivery, child or parent completion, occurrence/global completeness, scheduling/claim/lease, runtime integration/cutover, and all V2/production/trading semantics.
