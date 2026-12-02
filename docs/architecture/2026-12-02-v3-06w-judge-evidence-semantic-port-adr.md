# V3-06W judge-evidence semantic-port disposition

Status: **Evidence-disposition ADR — documentation only; implementation and production behavior are unchanged; PR review, validation, and merge outcomes are tracked in the PR and issue handoffs**
Date: 2026-12-02
Parent / semantic ledger: #143 / #181
Documentation base: `v3` at `f0923ac0f38e9d11984284e2219e7f1ca8349d2a` (PR #612 / V3-06V); sole merge target: `v3`
Scope owner and reviewer: Codex primary agent; the exact-head review outcome is tracked in the PR and issue handoffs
Documentation author: Claude Code, using the operator-configured model
Changed paths: this ADR only

## Decision

Record an evidence-based disposition for the master incidents/PRs
#602/#609 (receipt semantics), #615/#620/#621 (stable event time, mtime
drift, malformed receipt), and #610/#611 (OpenClaw sqlite transcript
source), plus a ledger assessment of #594/#592 (post-suppression READY
budget, prepare fail-closed) against #181. This ADR is documentation
only: it adds no code, test, schema, migration, dependency,
configuration, CI, or production behavior, and it makes no claim of
test-suite validation or production validation for this change.
Every V3 statement below cites tests, modules, or ADRs
already present at the exact base SHA; this ADR does not claim those
referenced tests were run for this change and does not treat them as
validation of V3 production behavior.

The port position in one sentence: V3 at this base already proves
strict, typed, fail-closed evidence semantics for its own durable
contracts (exact bound C2a receipts with exact C2b `COMMITTED`
publications, corruption-never-absence classification, filesystem
mtime and audit-time wall-clock reads never trusted as freshness or
truth authorities while persisted semantic event timestamps remain
typed evidence under their own contracts, deterministic replay
identity), while every legacy-mechanism port — legacy receipt JSON,
filesystem-mtime semantics, the OpenClaw sqlite transcript adapter,
post-suppression READY budgeting, prior-file preservation — is
deferred or not established, and no V3 evidence is stretched to
cover them.

## Evidence base at the exact base

- `tests/test_v3_sidecar_prepare_spawn_audit.py` — the
  V3-04V3e1b/e1c/e1d/e1e1/e1e2 occurrence-scoped PREPARE/SPAWN audit
  and the full-batch child-input publication composition over
  `trader/application/sidecar_prepare_spawn_audit.py`.
- `tests/test_v3_sidecar_spawn_effect_proof.py` — the terminal spawn
  effect proof over `trader/application/sidecar_spawn_effect_proof.py`.
- `tests/test_v3_sidecar_collect_effect_proof.py` — the C2a/C2b collect
  publication verifier over
  `trader/application/sidecar_collect_effect_proof.py`, hermetic
  strict-value fixtures only.
- `docs/architecture/2026-12-02-v3-06t-prefect-durable-sidecar-audit-adr.md`,
  `docs/architecture/2026-12-02-v3-06u-read-only-post-exit-audit-adr.md`,
  `docs/architecture/2026-12-02-v3-06v-prefect-interrupted-durable-audit-adr.md`
  — 06T/06U/06V prove isolated synthetic V3 SQLite state only, never
  an OpenClaw `agent.sqlite`.

## Per-incident disposition table

| Master item | Legacy semantics | Nearest V3 evidence at the base (node ids) | Not proven / deferred |
| --- | --- | --- | --- |
| #602 / #609 — receipt semantics | Legacy receipt-evidence recording/reading as the binding contract for downstream collection | `tests/test_v3_sidecar_collect_effect_proof.py`: `test_receipt_recorded_after_intent_rejects`, `test_publication_committed_before_intent_rejects`, `test_absent_receipt_rejects`, `test_absent_publications_reject`, `test_missing_publication_coverage_rejects`, `test_reordered_or_partial_evidence_rejects`, `test_repeated_verification_is_deterministic` — exact already-bound C2a `AgentAcceptanceReceipt` values each verified against an exact C2b `COMMITTED` publication, ordered by the persisted INTENT evidence order | No legacy receipt JSON is read or used as fallback; the verifier's authority expressly does not prove the bound receipts equal a global expected judge/spawn set (#260 explicitly not consumed per the module contract); no COLLECT INTENT / sequence-5 event is claimed as a production or runtime fact; isolated V3-04V3b2b completion fixtures (`tests/test_v3_sidecar_collect_completion.py`) persist and observe one only in hermetic isolated stores |
| #615 — stable event time | Event ordering/freshness dependent on a stabilized event-time notion | `tests/test_v3_sidecar_prepare_spawn_audit.py`: `test_the_registration_timestamp_is_metadata_not_a_trust_anchor`, `test_an_inconsistent_registration_timestamp_is_corruption`, `test_a_noncanonical_registration_timestamp_is_corruption`, `test_a_skipped_checkpoint_sequence_is_typed_corruption`, `test_a_tampered_checkpoint_semantic_is_typed_corruption`, `test_modules_declare_no_loop_retry_or_clock`; `tests/test_v3_sidecar_spawn_effect_proof.py`: `test_exact_replay_mints_the_same_semantic_proof`; `tests/test_v3_sidecar_collect_effect_proof.py`: `test_receipt_recorded_after_intent_rejects`, `test_publication_committed_before_intent_rejects` (a receipt recorded after, or a publication committed before, the persisted COLLECT INTENT rejects) — order and identity are typed durable facts: replay and ordering are validated from persisted semantic event timestamps and the checkpoint/ordinal sequence (checkpoints, ordinals, fingerprints), not filesystem mtime or a fresh wall-clock reading | No cross-host or cross-process clock-synchronization or event-time-stability guarantee; V3 enforces typed canonical form and checkpoint/ordinal order only |
| #620 — mtime drift | Filesystem mtime drift corrupting ordering/freshness decisions | `tests/test_v3_sidecar_prepare_spawn_audit.py`: `test_the_anchored_root_identity_is_reobserved_around_each_unit`, `test_a_real_root_swap_between_units_is_a_fixed_root_rejection`, `test_a_filesystem_change_between_units_breaks_the_batch`, `test_a_db_commit_during_the_batch_is_a_separate_observation`, `test_no_partial_positive_after_a_later_unit_failure`, `test_full_batch_root_and_publication_adversaries_fail_closed` — filesystem mtime is not a V3 truth source; publication proof is identity/digest based with the root re-anchored around each unit | Durable-DB and publication-file observations remain sequential, cross-storage, non-atomic (the tests state this honestly); no atomic cross-storage snapshot, no mtime-based ordering or repair, no concurrent-writer or journal-transition guarantee (06U records the same bound) |
| #621 — malformed receipt | Malformed receipt artifacts defeating legacy readers | `tests/test_v3_sidecar_collect_effect_proof.py`: `test_receipt_fact_rejects_inexact_values_and_foreign_bindings`, `test_publication_fact_rejects_inexact_values`, `test_request_rejects_inexact_field_values`; `tests/test_v3_sidecar_prepare_spawn_audit.py`: `test_a_present_corrupt_manifest_row_is_corruption`, `test_a_damaged_manifest_length_is_typed_corruption`, `test_an_oversized_manifest_length_is_typed_corruption`, `test_a_multibyte_provider_payload_is_rejected_by_the_byte_preflight`, `test_doctored_scene_values_normalize_to_the_corrupt_observation`, `test_a_hostile_port_failure_raises_one_fixed_typed_error` — inexact/malformed typed evidence fails closed with fixed value-free typed rejections, never a partial positive | The legacy receipt-JSON schema and its specific malformed-file handling are not ported; V3 rejects only its own typed evidence shapes |
| #610 / #611 — OpenClaw sqlite transcript source | V2/OpenClaw storage-source compatibility adapter (`session_nodes` / `session_windows` / `transcript_events`, zstd) with jsonl fallback | None. 06T/06U/06V and their tests prove isolated synthetic V3 SQLite state only, never an OpenClaw `agent.sqlite`; no V3 source adapter or test at this base justifies any compatibility claim | **DEFERRED — V2-only dependency.** Revisit only if V3 explicitly selects a versioned supported backend storage interface and a future slice adds fake isolated compatibility fixtures under its own ADR |
| #594 — post-suppression READY budget (ledger assessment, below) | READY budget behavior after suppression | Prepare-side fail-closed classification only: `tests/test_v3_sidecar_prepare_spawn_audit.py`: `test_a_valid_prepare_intent_with_absent_manifest_is_missing_plan`, `test_a_manifest_only_prefix_is_expected_spawn_missing`, `test_the_genuine_prefix_three_is_expected_spawn_missing`, `test_zero_observed_spawn_units_is_still_missing_evidence`, `test_partial_observed_spawn_units_stay_missing_evidence`; `tests/test_v3_sidecar_spawn_effect_proof.py`: `test_unknown_without_terminal_truth_never_mints`, `test_absent_durable_rows_fail_closed_distinctly` | **Not established.** No V3 test claims post-suppression READY budget behavior or full budget governance |
| #592 — prepare fail-closed (ledger assessment, below) | Prepare fails closed; legacy JSON writer preserved the prior file on failure | Semantic analogue only: `tests/test_v3_sidecar_prepare_spawn_audit.py`: `test_a_partial_batch_is_corruption_never_absence`, `test_a_missing_provider_batch_at_head_four_is_corruption`, `test_an_exact_valid_spawn_completed_boundary_verifies_the_inventory_pair`, `test_an_unresolved_unknown_outcome_never_upgrades_to_a_pair` | The legacy JSON writer's prior-file-preservation behavior has no V3 analogue, test, or claim; V3 durability is typed SQLite transactions plus staged publication with fail-closed rejection |

## Ledger assessment: #594 / #592 against #181

- #181 L-001 already records deterministic prepare→cognition→finalize
  semantics and typed immutable task/evidence contracts, and is being
  incrementally consumed by the V3-06 slices (the 06A–06K
  prepare/spawn proofs and the E1 audit above are that consumption).
  It does **not** specifically establish #594's post-suppression READY
  budget behavior or full budget governance. L-002 records
  dense-cohort deadline/capacity semantics; it likewise does not
  establish it. Disposition for #594: not established — the nearest
  V3 evidence proves fail-closed missing-evidence versus corruption
  classification, not budget semantics; any READY-budget port needs an
  explicit owner-scoped V3 slice and new tests, and none exists at
  this base.
- #592 has a semantic analogue in V3's strict manifest validation and
  typed corruption rejection — corruption is never reclassified as
  absence (`test_a_partial_batch_is_corruption_never_absence`), absence
  stays a distinct fail-closed outcome
  (`test_absent_durable_rows_fail_closed_distinctly`), and an
  unresolved unknown never upgrades to a positive pair
  (`test_an_unresolved_unknown_outcome_never_upgrades_to_a_pair`). The
  legacy JSON writer's prior-file-preservation behavior is a separate
  mechanical guarantee with no V3 counterpart claimed. Disposition:
  partial semantic analogue only; the preservation behavior is not
  ported, tested, or claimed.

## Hard boundaries

- No legacy receipt-JSON reader or fallback; no filesystem-mtime
  fallback or truth source; no OpenClaw `agent.sqlite` reader or
  compatibility claim; no real provider, Agent, gateway, or backend
  outputs; no live/V2 data, credentials, scheduling, dispatch,
  strategy, risk, research, approval, or trading behavior.
- No global expected-set claim: the collect verifier proves only its
  narrow effect contract; it expressly does not prove the receipt set
  is the globally expected judge/spawn set (#260 explicitly not
  consumed).
- No COLLECT INTENT / sequence-5 event is invented here or asserted
  as a newly observed production fact. Isolated V3 hermetic fixtures
  do construct, persist, and observe a sequence-5 COLLECT INTENT: the
  frozen contract fixtures bind the exact sequence-5 intent in
  strict-value scenes (see
  `tests/test_v3_sidecar_collect_effect_proof.py::test_absence_of_collect_intent_at_fixed_sequence_rejects`),
  and the isolated V3-04V3b2b completion fixtures in
  `tests/test_v3_sidecar_collect_completion.py` persist and observe it
  through the real V3 append/completion seams in isolated stores
  under `tmp_path`. No production run, runtime, or live-store
  evidence and no global expected judge-set proof is claimed here.
- 06V proves a synthetic V3 DomainJob SQLite state after controlled
  interruption and a fresh strict read-only audit — not Prefect
  runtime recovery; 06T/06U prove isolated synthetic V3 SQLite state
  only.
- D2 genuine dispatch trusted-source selection remains owner-undecided
  and out of scope; no decision is recorded or implied here.
- This disposition changes no production implementation or execution
  authority; later validation, review, or merge evidence is recorded
  in the PR and issue handoffs; the implementer does not
  self-approve.

## Authorship and review record

- Documentation author: Claude Code, using the operator-configured
  model, in the working tree at the exact base above on
  `codex/v3-06w-judge-evidence-semantic-port`; this ADR is the sole
  changed path.
- Review and validation outcomes are recorded externally in the PR
  and the #143/#181 handoffs; neither a pending nor a passed review
  is claimed here.
