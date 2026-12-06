# V3-09A1 decision evidence envelope (pure binding foundation)

**Disposition:** `FOUNDATION` for the V3-09A milestone table row in the
[V3 implementation plan](2026-09-02-v3-implementation-plan.md), section
4.7 (L-014 decision evidence and replay target architecture). This
sub-slice is the first V3-09A step only; it does not complete V3-09A,
L-014, or any readiness/replay capability.

## Frozen scope (implemented exactly)

Four files are touched: the new pure module
`trader/decision_evidence.py`, its synthetic test
`tests/test_v3_decision_evidence.py`, this ADR, and one narrow edit to
`tests/test_v3_agent_contracts.py` — only an explicit
`V3_STANDALONE_MODULES = {"decision_evidence.py"}` registration and
its existence assertion in the V2 import-boundary guard, exempting
exactly that root-level file name from the no-`trader.agents` scan;
every other root module remains scanned. Beyond that nothing else
changes: no caller, `__init__` export, pyproject, CI, config,
strategy, runtime, DB/data, storage, or cron file is touched, and no
V2 behavior changes. The module imports only the standard library
(`base64`, `hashlib`, `hmac`, `json`, `dataclasses`, `datetime`,
`enum`, `typing`) plus the exact frozen `ArtifactRef` from
`trader.agents.contracts`; it deliberately does not import
`trader.persistence.serialization`, which drags in domain types and is
not a pure dependency. A static AST import-boundary test pins this.

The module defines contract version 1 with frozen/slots exact-type
records mirroring the V3-03A contract discipline (central fixed-text
`ValueError` rejections with suppressed chaining; no rejected value is
ever rendered):

- `DecisionEvidenceRole` — exactly `configuration`, `prompt`,
  `schema`, `producer_output`. No hindsight, settlement, or other
  label exists in the vocabulary, and raw strings are never coerced.
- `DecisionIdentity` — stable `decision_id`, lowercase 40- or
  64-character hex `code_revision`, exact-UTC `consumed_at`.
- `DecisionEvidenceItem` — exact enum role, exact-UTC `observed_at`,
  exact `ArtifactRef`, exact `bytes` content, validated at
  construction so `sha256(content) == artifact.sha256` always holds;
  `bytearray`/`memoryview`/`str`/subclasses are rejected.
- `DecisionEvidenceEnvelope` — `contract_version == 1`, identity,
  non-empty tuple of items with unique roles, declared SHA-256
  `digest` (format-checked only, so a mismatch stays representable
  and detectable), and the derived observable `missing_roles`
  projection. Every `observed_at <= identity.consumed_at` (later
  observation is hindsight and is rejected). There is no readiness
  field and no producer success bit.
- `seal_decision_evidence(identity, items)` — pure, deterministic;
  `recompute_decision_evidence_digest(envelope)` — never reads the
  declared digest; `verify_decision_evidence(envelope)` — constant-
  time comparison of the independently recomputed digest against the
  declared one, `False` for any stale or altered identity/items/
  digest.

The digest is SHA-256 over one canonical UTF-8 JSON rendering (sorted
keys, compact separators) of the complete versioned payload: contract
version, identity (decision id, code revision, consumed instant), and
each item — sorted by role, so equivalent orderings seal identically —
role, observed instant, artifact ref and digest, and the raw bytes as
base64. Exact bytes are the evidence: byte-different but
JSON-semantically equal inputs seal differently.

## Partial-evidence semantics

Any non-empty subset of the four known roles is a valid envelope; the
empty subset is rejected. Completeness is never claimed or required
here: known missing evidence stays observable through `missing_roles`,
which reports exactly the unbound known roles and asserts nothing
about replayability. This is deliberately weaker than the L-014
verifier-derived FULL/PARTIAL/NON_REPLAYABLE readiness vocabulary —
that classification belongs to a later independent verifier, not to
the binding envelope and not to any producer self-report.

## Validation evidence (exact, after implementation)

Implementation and validation environment: the isolated clone at
branch `codex/v3-09a-evidence-envelope` (base commit
`ea18c9dc8a271889dd51231a0bd0a37828554975`, also the synthetic test
revision constant). Tests and compilation ran on Linux (WSL Ubuntu
24.04, Python 3.12) against the external D-drive checkout, with
pycache writing and the pytest cache provider disabled; Ruff ran on
Windows (Ruff 0.15.21). Commands actually run and their outcomes:

- `python -m pytest tests/test_v3_agent_contracts.py
  tests/test_v3_decision_evidence.py -q -p no:cacheprovider` (Linux)
  — **1399 passed**. This is the targeted two-file slice run only;
  the full suite has not been run.
- `ruff check trader/decision_evidence.py
  tests/test_v3_decision_evidence.py tests/test_v3_agent_contracts.py`
  (Windows, Ruff 0.15.21) — passed.
- `ruff format --check trader/decision_evidence.py
  tests/test_v3_decision_evidence.py` (Windows, Ruff 0.15.21) — 2
  files already formatted.
- `python3 -m py_compile trader/decision_evidence.py
  tests/test_v3_decision_evidence.py` (Linux) — passed.
- `git diff --check` plus an explicit trailing-whitespace/tab scan of
  all four touched files — passed.

Honest scope of this evidence: it is local and slice-scoped. The full
test suite has not been run and Linux CI has not run; the three
required Linux CI workflows (`focused-tests`, `v3-characterization`,
`full-suite`) remain merge gates on the exact PR head. No CI result
and no Codex review PASS is claimed here.

V2/V3 boundary resolution (replacing the earlier flagged conflict):
`tests/test_v3_agent_contracts.py::
test_no_v2_production_module_imports_agents` now registers an explicit
exact root-level standalone V3 module exception,
`V3_STANDALONE_MODULES = {"decision_evidence.py"}`, so the
plan-mandated root-level module with its plan-mandated
`from trader.agents.contracts import ArtifactRef` import no longer
trips the V2 scan. The exception is narrow by construction: only that
exact root-level file name leaves the scan, every registered name is
asserted to exist on disk (a rename or deletion cannot silently widen
the skip), and a same-named module nested deeper inside a package —
like every other root module — remains scanned. The module's own
static import test still permits only the standard library plus
`trader.agents.contracts` (`ArtifactRef`), never
`trader.persistence.serialization` or any other trader module.

## Limits

Everything here is in-memory and synthetic: the tests use fixed UTC
instants (2026-12-06), synthetic bytes, and the known synthetic repo
revision; no producer, artifact store, file, DB, network, subprocess,
or replay execution participates. The envelope binds bytes, it judges
nothing: no authenticity, completeness, freshness beyond
`observed_at <= consumed_at`, business validity, or trading authority
is established. Digest verification proves only agreement between the
declared digest and the recomputed canonical digest of the payload
carried in the same object — it is not a trust anchor against a
producer that seals altered bytes coherently. Python reflective
bypasses (`object.__setattr__`) are out of scope, as in V3-03A. L-014
is not complete.

## Next dependencies (all later work)

Write-once, content-addressed evidence storage with conflict poisoning
and exact lineage binding; producer capture at each consumption point
(model/fallback/session/market/feature/retrieval evidence); replay
execution, verifier-derived readiness (FULL/PARTIAL/NON_REPLAYABLE),
and replay-backed evaluation; backup acceptance, retention, and
migration drills. Each remains a separate reviewed slice.
