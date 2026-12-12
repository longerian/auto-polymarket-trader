# V3-09A6 typed session-delegation contract

**Disposition:** `FOUNDATION`; a synthetic in-memory contract module in the V3-09A milestone row (L-014). It does not complete V3-09A, capture or store delegations, or perform any session handoff.

## Scope and rollback

Three new files on this slice branch: `trader/application/candidate_session_delegation_contract.py`, `tests/test_v3_candidate_session_delegation_contract.py`, and this note. No existing-file changes; no V2, store, config, CI, workflow, or `data/` changes; no migration (rollback = delete the three files).

## Design

One typed record, `SessionDelegationContract` (frozen, slots): a non-empty `session_id`, a `delegated_at` instant that is canonical UTC (tz-aware, zero offset, whole seconds), a non-empty `model` descriptor, and a `fallback_chain` tuple of non-empty model names. `__post_init__` rejects contradictory shapes with `ValueError` before any use. One verifier, `verify_session_delegation_chain`, returns a typed `SessionDelegationChainAssessment` (`ACCEPTED`/`REJECTED` verdict, fixed-text reasons): an accepted chain is non-empty, has no duplicate session ids, all fallback names non-empty, and every instant canonical; a malformed chain input (non-tuple, non-record members) is one typed rejection. The module consumes no bytes, so there is no decode surface; validation is typed-input-only. The verifier re-derives the record rules over the chain so a bypass of the constructor (e.g. `object.__setattr__` tampering) cannot pass — the tests exercise exactly that path. A pinned `SESSION_DELEGATION_CONTRACT_VERSION` (1) constants the shape. Everything is in-memory and synthetic.

## Trust limits

The verifier proves only structural well-formedness. It authenticates nothing: no producer identity, no signature, no linkage between a session id and any real session, and no claim that the described models or fallbacks exist or were used. Reasons are fixed texts that never echo session ids, model names, or instants. No storage, replay, or scheduling consumes this contract yet; wiring it to real capture or delegation flows is out of scope.

## Gaps

Persistence or capture of delegation records; linking chains to the 09A2 evidence store; model-descriptor pinning (the model string is free-form); fallback-chain ordering or acyclicity rules beyond non-emptiness; any runtime handoff semantics. Harness² (H2) remains PLANNED/HOLD.
