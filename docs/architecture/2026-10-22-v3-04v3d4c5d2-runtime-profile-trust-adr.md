# V3-04V3d4c5d2 runtime profile trust source decision record

- Status: **FROZEN CODEX ADR — decision options record; no trust source chosen or implemented in this slice**
- Date: 2026-10-22
- Parent / semantic ledger: [#143](https://github.com/longerian/auto-polymarket-trader/issues/143) / [#181](https://github.com/longerian/auto-polymarket-trader/issues/181)
- Base and sole merge target: `v3` at `d56654653de7154722e630b67c40ef40a15ba5c1` (PR #453)
- Prerequisite: [d4c5d1 agent dispatch intent foundation](2026-10-22-v3-04v3d4c5d1-agent-dispatch-intent-foundation-adr.md) (blocked on exactly the trust source this record decides)
- Plan, module/safety boundaries, acceptance, and review: Codex
- Concrete file/code implementation and revisions: operator-configured local Claude Code CLI

## Decision requested

The d4c5d1 durable first-dispatch `INTENT` requires, at the intent
transaction boundary, "the runtime profile id and authenticated current
profile evidence fingerprint/source proof, independently validated
against the current route/profile policy" from a trusted source that is
independently re-readable without caller override. No such trust anchor
exists today. **The owner must choose one**: (1) an authenticated
gateway read-only snapshot anchor, (2) a protected operator-issued
signed proof anchor, or (3) retain fail-closed (no trusted source, no
durable INTENT). This slice records the options, their required proofs
and operational obligations, and adds characterization tests for what
the current code already establishes; it implements nothing and chooses
nothing. Either anchor additionally requires explicit owner/operator
authorization for key custody and lifecycle before any implementation
slice is even drafted. For option 2 that authorization must
additionally fix the **signer isolation mechanism and threat model**
(below): account-level file protection alone bounds only other OS
users, not callers running as the same OS identity.

## Two properties that must not be conflated

- **Storage integrity/ownership** — the ability to detect or limit
  unauthorized mutation of stored bytes and to identify the owner of a
  private store. This is a property of files and permissions. It says
  nothing about whether the stored bytes describe the live runtime.
- **Runtime authenticity/currentness** — authenticated evidence that
  the exact current live OpenClaw runtime configuration (primary model,
  ordered native fallbacks, ordered tool policy, for the exact profile)
  is what the route snapshot says, at the moment the intent boundary
  reads it. This is a property of the binding between evidence and a
  running process/configuration generation.

Hashes, nonces, directory privacy, and path ownership provide only the
first. The d4b2b1 private root (POSIX uid/mode/device/inode protected;
Windows writer unsupported; trusts same-effective-UID processes) proves
store ownership/isolation and a tamper boundary against other users
under that model — it proves neither that stored bytes came from a live
OpenClaw process/config nor that they still match it, and it is
explicitly insufficient against a same-UID writer. A fingerprint over
attacker-supplied content is content integrity, never authenticity.

## Facts verified at the base (characterized, not solved)

1. `OpenClawRuntimeProfileEvidence`
   (`trader.agents.backends.openclaw_route`) is a strict frozen value:
   profile id, primary `ModelIdentity`, ordered native fallbacks,
   ordered `ToolPolicy`, exact UTC `observed_at`/`valid_until`,
   `source_proof` `ArtifactRef`, and a deterministic domain-separated
   SHA-256 `evidence_fingerprint` over every other field. The
   constructor recomputes and enforces the digest, so a *corrupt*
   digest is unrepresentable — but the digest is an **unkeyed, publicly
   reproducible content hash**: any party able to construct the public
   value can recompute it for arbitrary self-chosen content, and no
   issuer, credential, or key participates anywhere in the covered
   payload. Shape/content self-consistency is the only thing proven;
   the source-proof `ArtifactRef` is a declaration whose construction
   checks are exactly non-authenticating shape checks (a bounded
   canonical ref token, a lowercase SHA-256 digest string) — nothing
   at this level resolves, reads, or validates it against any
   external bytes.
2. `OpenClawRuntimeProfileEvidenceSource.read(profile_id)` and
   `OpenClawRuntimeProfileEvidenceVerifier.verify(evidence)` are
   runtime-checkable Protocol ports with **no concrete production
   implementation** in the module (its docstrings say so; the module's
   pinned public surface exposes none). `RouteAwareOpenClawFacade`
   receives them as caller-injected fields. The facade proves exact
   route/profile field equality, one trusted clock read, the validity
   window, and then requires the exact boolean `True` from the injected
   verifier — so authenticity is, today, exactly the injected
   verifier's verdict, and an arbitrary caller that can inject a fake
   source/verifier can mint and "authenticate" its own evidence
   (`test_permissive_verifier_cannot_make_mismatched_evidence_eligible`
   and `test_source_proof_authentication_belongs_to_the_verifier` in
   `tests/test_v3_openclaw_route_binding.py` pin the split: the facade
   owns equality/freshness, the verifier owns source authentication).
3. No repo-verified authenticated read-only profile snapshot or
   attestation interface exists in this repository. The inspected
   reference surface is only: `openclaw/env.example` (a commented
   gateway URL/token template), `openclaw/README-restore.md` (the
   complete OpenClaw runtime directory is not included), and
   `openclaw/model-task-mapping.md` (a static intended mapping, not
   live state). This claims nothing about whether such an API exists
   anywhere outside this repository, and this record does not invent
   one; option 1 below is a future option whose interface must be
   specified and verified before any implementation.
4. The d4c5d1 ADR and its boundary module already fail closed on this
   exact gap: no trusted, independently re-readable runtime profile
   evidence source means no durable INTENT write capability exists.

## Option 1 — authenticated gateway read-only snapshot (future option)

Require, before any intent boundary, a freshly read snapshot of the
live runtime profile that is **authenticated by the gateway/service
itself**. The proof must cover: an authenticated issuer/service
identity; the profile id; the runtime instance and/or live
configuration generation; the complete exact ordered configuration
fields (primary model, ordered native fallbacks, ordered tool policy);
and issued/expiry times. A nonce/challenge adds freshness only when the
nonce is itself covered by the authentication — an unauthenticated
nonce proves nothing.

- **Refresh/expiry/config-change invalidation:** re-read the snapshot
  at every intent boundary (no caching across boundaries); short
  expiry; any live config generation/hash change invalidates all
  earlier snapshots for that instance.
- **Trust and lifecycle:** key/service identity trust anchors, key
  rotation and revocation, and a verifier usable cross-process.
- **Anti-forgery:** the intent boundary must accept **no
  caller-supplied source or verifier at all** — a trusted composition
  root that merely hides construction is not authentication against a
  caller able to inject a fake port. The boundary itself holds a
  pinned gateway authenticator that cryptographically verifies the
  service-authenticated snapshot (pinned service identity/keys), so
  an arbitrary caller cannot forge evidence even though the evidence
  *value* remains publicly constructible. No specific gateway
  API/mechanism is assumed or verified here.
- **Windows/Linux adaptation:** the transport and its authentication
  must behave identically on both platforms (same service identity
  verification, same verification code path); no platform may
  degrade to an unauthenticated read.
- Clearly labeled future option: **no such API is assumed or specified
  here**; adopting it requires first verifying the actual gateway
  interface and a separately authorized implementation slice.

## Option 2 — protected operator-issued/private-root proof

The operator explicitly authorizes a signer and **attests a specific
observed running profile** — the signer must have observed the live
runtime configuration, not merely hashed a template file. The record
must bind the runtime instance, profile id, configuration generation,
and the exact ordered fields, with signed issuance/expiry times and an
explicit revocation/rotation policy.

- **Key/permission boundaries:** the signing key lives **outside** the
  evidence root, and the verifier holds a pinned trust root (public
  verification material only). Ordinary POSIX owner-only file modes
  and Windows user-scoped DPAPI/ACL protection are **account-level**
  protection: they isolate the key from *other* OS users, not from
  arbitrary or malicious processes running **as the same OS
  identity**. Isolation against same-principal callers is a separate
  owner decision — for example a dedicated broker/service identity, a
  hardware-backed non-exportable signing key with enforceable caller
  authorization, or an equivalent boundary — and no specific OS
  API/mechanism is claimed verified or available here. The evidence
  store may use the d4b2b1-style private root for
  confidentiality/integrity, but the private root alone is **not**
  proof of runtime truth, is insufficient against a same-UID writer,
  and does not prove the signer observed the live process.
- **Refresh/expiry/config-change invalidation:** signed expiry is
  short; any current-config change requires a fresh attestation; a
  restart or any cross-process consumer re-verifies the signature and
  the expiry/revocation state from the pinned trust root — never
  trusting the stored bytes merely because the store is private.
- **Anti-forgery:** producing a valid record requires the signing key
  and the operator's explicit attestation act — but that bounds only
  callers **outside the signing principal**. Whether a caller running
  as the **same OS identity** can read or use the key is exactly the
  signer-isolation question above: with only same-user file
  permissions or DPAPI/ACL, anti-forgery against same-identity
  callers is **not established**, and this option remains unavailable
  until the owner selects and accepts a defined isolation boundary
  and threat model.
- **Recovery across process restart:** verification is fully offline
  against the pinned trust root; no live gateway is required at
  verification time (only at attestation issuance time).
- **Authorization needed:** explicit owner/operator decision on signer
  authorization, key custody, the **signer isolation mechanism and
  threat model** (other-user isolation is not same-principal
  isolation), and the operational lifecycle (issuance, rotation,
  revocation, re-attestation cadence). Absent that decision this
  option is unavailable.

## Option 3 — preserve fail-closed (current state)

No trusted evidence source exists, so no durable INTENT is written;
the d4c5d1 boundary keeps reporting the exact missing binding and the
system stays paused at that seam. No authorization is needed to stay
here, and this PR's ADR/tests change no runtime behavior. Owner
authorization is required before adopting either trust anchor or
adding any runtime read, signing, or key custody.

## Options/tradeoffs summary

| | Option 1 gateway snapshot | Option 2 operator attestation | Option 3 fail-closed |
|---|---|---|---|
| Runtime truth source | the live gateway itself | an operator-observed attestation | none |
| Needs live network at boundary | yes (read per boundary) | no (offline verify) | n/a |
| New trust anchor | gateway service identity + rotation/revocation | signing key + pinned trust root + custody + signer-isolation decision | none |
| Windows/Linux parity risk | transport/auth on both platforms | account-level key protection differs (DPAPI/ACL vs modes); the same-principal isolation mechanism must be defined for both | none |
| Operational burden | gateway-side interface verification | attestation lifecycle discipline | INTENT stays blocked |
| Anti-forgery vs arbitrary caller | boundary accepts no caller-supplied ports; pinned gateway authenticator cryptographically verifies the snapshot | key bounds other-principal callers only; same-identity anti-forgery NOT established by account-level protection — needs an owner-defined isolation boundary | nothing to forge; nothing runs |

## Recommendation / blocked status

**Retain fail-closed (option 3) now, pending owner choice.** Both
anchors are implementable in principle but each requires explicit
owner authorization — option 1 for the gateway interface verification
and service-identity trust lifecycle, option 2 for signer
authorization, key custody, attestation operations, **and an accepted
signer-isolation boundary with threat model** (without which
anti-forgery against same-identity callers is not established and the
option stays unavailable). This slice implements no source, no
verifier, no runtime read, no signing, and no key custody; the durable
INTENT remains blocked exactly as d4c5d1 recorded.

## Characterization evidence

New suite `tests/test_v3_runtime_profile_trust_characterization.py`
(pytest marker `v3_characterization`, CI group `v3-characterization`)
adds only the not-yet-pinned facts, fully store-free and fake-values
only:

- the evidence fingerprint is publicly reproducible from the public
  field values alone with no secret/credential anywhere in the digest
  derivation, and arbitrary attacker-chosen content (different
  profile id, models, tools, window, fabricated source proof) mints a
  self-consistent valid value — the constructor's digest proof is
  content integrity, not authenticity;
- equal-content values constructed independently are indistinguishable
  (equal value, equal hash, equal fingerprint) and carry no provenance
  marker, so nothing at the value level separates a forged from a
  genuine source proof;
- no concrete production profile-evidence source/verifier is defined
  in the module: the only one-argument `read`/`verify` definitions
  there are the two Protocol stubs themselves (the only other
  `verify` is the route-proof decorator's unrelated four-argument
  gateway execution-evidence contract).

Facts already pinned by the existing suite and intentionally **not**
duplicated here (`tests/test_v3_openclaw_route_binding.py`):
`test_evidence_fingerprint_matches_the_documented_oracle` (digest
correctness oracle and profile-dependence),
`test_evidence_fingerprint_covers_every_field_in_order` (coverage and
ordering), `test_evidence_rejects_non_exact_fields_and_shapes`
(fail-closed shapes and corrupt-digest rejection),
`test_evidence_constructs_frozen_slotted_and_hashable`,
`test_source_and_verifier_protocols_are_structural` (structural
injection with fakes), `test_facade_fields_are_injected_ports_only`,
`test_profile_evidence_matrix_fails_closed_before_transport`
(missing/conflicting/stale/wrong-type/verifier-non-True fail closed),
`test_permissive_verifier_cannot_make_mismatched_evidence_eligible`
(the facade owns equality/freshness),
`test_source_proof_authentication_belongs_to_the_verifier` (source
authentication is the injected verifier's authority), and
`test_route_module_public_surface_is_exact` (exact public surface).
The d4c5d1 fail-closed boundary itself is pinned by
`tests/test_v3_sidecar_child_dispatch_intent_boundary.py`.

## Stop line

This slice adds exactly one ADR and one characterization test file.
No production module, schema, store, call site, prompt, cron, runtime,
credential, gateway call, network access, or data change; no durable
INTENT, no profile-evidence publication, no `V2b.run` change, and no
Agent/provider/gateway invocation. No test may touch anything beyond
fake values and `tmp_path` (this suite needs neither filesystem nor
environment). Because no Agent behavior/prompt/eval/orchestration
changes, no live eval is required under the run-polymarket-daily eval
policy; any fixture smoke run is harness wiring evidence only, never a
production trajectory claim. Exact PR-head Linux `focused-tests`,
`v3-characterization`, and `full-suite` must be green before merge;
Codex adversarially reviews the exact head and explicitly records
PASS; the implementer does not self-approve. Merge only to `v3`.

## Non-goals

No trust-source selection, no implementation of either anchor, no new
production surface of any kind, no weakening of any predecessor
proof/fence/guard, no master/V2 merge, and no movement on V3-10
cutover or issue #229.
