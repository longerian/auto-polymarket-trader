# V3-09A6 typed strategy config contract

**Disposition:** `FOUNDATION`; a synthetic in-memory contract module in the V3-09A milestone row (L-014). It does not complete V3-09A, execute a strategy, or read any workflow state.

## Scope and rollback

Three new files on this slice branch: `trader/application/candidate_strategy_config_contract.py`, `tests/test_v3_candidate_strategy_config_contract.py`, and this note. No existing-file changes; no V2 imports, store writes, capture, migration, config, CI, workflow, or `data/` changes (rollback = delete the three files). In memory only.

## Design

One typed `StrategyConfig` pins the config schema version (v1), requires a non-empty identifier-grammar `strategy_id`, carries the pinned lifecycle vocabulary (ACTIVE/SHADOW/RETIRED -- RETIRED is first-class per issue #650: a retired strategy is a recorded terminal member, reported by the verdict, never silently dropped and never selectable for execution), and holds exactly the closed parameter field set. The canonical JSON rendering is one deterministic sorted-key compact UTF-8 document; decode is strict at the byte trust boundary: non-UTF-8, duplicate JSON keys at any nesting, unpaired surrogate identities, drifted schema versions, and any field outside the closed sets are all fixed-text `ValueError` rejections that echo no bytes or inputs. The compatibility verdict (`assess_strategy_config_compatibility`) is derived from the config document alone -- never from workflow or candidate state, never from a store: a drifted schema version or a RETIRED lifecycle yields one typed incompatible verdict with fixed-text reasons; a valid ACTIVE or SHADOW config is compatible. Frozen-slots dataclasses reject contradictory shapes in `__post_init__` before any use.

## Trust limits

The contract authenticates nothing about a producer; any bytes that decode under the closed v1 document contract are accepted as the evidence. The verdict is stable under replay of the same bytes because it depends only on the config. A compatible verdict says nothing about execution fitness, market conditions, or workflow state; RETIRED exclusion from `SELECTABLE_LIFECYCLES` is a vocabulary fact, not an enforcement mechanism -- nothing here executes or gates execution.

## Gaps

Execution and shadow-evaluation paths that would consume a compatible config; workflow-state-aware compatibility (deliberately out of scope); persistence or capture of config documents through the evidence store; parameter semantics beyond non-negative integers; per-parameter range pins; a v2 schema migration path. Harness^2 (H2) remains PLANNED/HOLD.
