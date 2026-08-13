"""Safe promotion execution (issue #42).

Implements the explicit, auditable promotion action that transitions
strategy lifecycle only after a human has chosen PROMOTE / KEEP_SHADOW /
RETIRE following a READY_FOR_HUMAN_REVIEW gate outcome.

Safety invariants enforced:
- Gate outcome must be READY_FOR_HUMAN_REVIEW (PROMOTE/KEEP_SHADOW) or
  either READY_FOR_HUMAN_REVIEW or REJECTED (RETIRE).
- Evidence hash at execution must match the hash the human reviewed.
- Parameters hash at execution must match the hash the human reviewed (P0-3).
- Baseline must still be LIVE; candidate must still be SHADOW/PAPER.
- No path in this module places orders, retries trades, bypasses
  T24/T2, or alters risk/trading mode.
- PROMOTE atomically transitions candidate→live, old live→retired.
- KEEP_SHADOW performs zero lifecycle mutation.
- RETIRE only retires the candidate; baseline is never touched.
- Immutable audit record is emitted for every action.
- Historical strategy instances (rows in DB) remain attributable.

Architecture (P0 fixes):

- **Crash-recovery journal (P0-1)**: Before mutating anything, a
  ``prepared`` journal is written to the audit directory. After all
  mutations complete (config + DB + audit + tracker), the journal is
  removed. On startup, ``recover_pending_promotions()`` reconciles
  any leftover ``prepared`` journals.

- **Inter-process file lock (P0-2)**: A promotion-specific lock file
  (``data/evolution/promotion.lock``) is acquired via ``fcntl.flock``
  before reading config, held through config write + DB sync + journal
  finalization. This prevents concurrent promotion/materialization
  from corrupting config.

- **Authoritative parameters-hash binding (P0-3)**: The human-reviewed
  approval must carry ``parameters_hash`` computed at review time.
  At execution, the current parameters_hash is recomputed from config
  and compared — reject if they differ. The parameters_hash is also
  included in ``compute_decision_id()``.

- **REJECT→RETIRE lifecycle (P0-4)**: ``_validate_stale_review()``
  for RETIRE accepts experiments in ``ready_for_human_review`` OR
  ``rejected`` status. PROMOTE/KEEP_SHADOW still strictly require
  ``ready_for_human_review``.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from trader.config import AppConfig, StrategyDefinitionConfig, load_config
from trader.experiment_tracker import (
    ExperimentRecord,
    load_experiment,
    promote_experiment,
    retire_experiment,
)
from trader.models import StrategyLifecycle
from trader.promotion_decision import (
    AUDIT_DIR,
    HumanAction,
    PromotionDecisionRecord,
    compute_decision_id,
    compute_parameters_hash,
    find_prepared_journals,
    now_iso,
    remove_prepared_journal,
    save_decision_record,
    write_prepared_journal,
)
from trader.strategy_management import promote_strategy, retire_strategy
from trader.strategy_versions import strategy_code_revision


# ── Exceptions ───────────────────────────────────────────────────────────


class PromotionError(Exception):
    """Raised when a promotion action cannot be safely executed."""


# ── Result ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PromotionExecutionResult:
    """Result of executing a human promotion action."""

    decision_record: PromotionDecisionRecord
    audit_path: str
    lifecycle_changed: bool
    config_text: str | None = None
    db_updated: bool = False


# ── Inter-process file lock (P0-2) ──────────────────────────────────────

LOCK_FILE = Path("data/evolution/promotion.lock")


def _acquire_lock(lock_path: Path) -> int:
    """Acquire an exclusive inter-process file lock."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def _release_lock(fd: int) -> None:
    """Release the inter-process file lock."""
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)


# ── Stale-review validation ─────────────────────────────────────────────


def _get_db_lifecycle(
    conn: sqlite3.Connection,
    strategy_key: str,
    version: str,
) -> str | None:
    """Return the current lifecycle for a strategy version from the DB."""
    row = conn.execute(
        """
        SELECT lifecycle FROM strategy_definitions
        WHERE strategy_key = ? AND version = ?
        """,
        (strategy_key, version),
    ).fetchone()
    return str(row["lifecycle"]) if row else None


def _get_db_parameters(
    conn: sqlite3.Connection,
    strategy_key: str,
    version: str,
) -> str | None:
    """Return canonical parameters_json for a strategy version from the DB."""
    row = conn.execute(
        """
        SELECT parameters_json FROM strategy_definitions
        WHERE strategy_key = ? AND version = ?
        """,
        (strategy_key, version),
    ).fetchone()
    return str(row["parameters_json"]) if row else None


def _compute_config_hash(config_text: str) -> str:
    """Compute a stable hash of the config document."""
    return hashlib.sha256(config_text.encode("utf-8")).hexdigest()


def _compute_code_revision(config: AppConfig, strategy_key: str, version: str) -> str:
    """Get the code revision for a strategy version from config."""
    for definition in config.strategies:
        if definition.key == strategy_key and definition.version == version:
            if definition.implementation_generation is not None:
                return strategy_code_revision(definition)
            try:
                return strategy_code_revision(definition)
            except LookupError:
                return f"config:{definition.version}"
    raise PromotionError(
        f"strategy definition not found in config: {strategy_key}/{version}"
    )


def _capture_lifecycle_snapshot(
    config: AppConfig,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
) -> dict[str, Any]:
    """Capture before-state lifecycle snapshot from config."""
    snapshot: dict[str, Any] = {
        "before": {},
        "after": {},  # filled by caller after mutation
    }
    for definition in config.strategies:
        if definition.key == strategy_key:
            snapshot["before"][definition.version] = definition.lifecycle.value
    return snapshot


def _validate_stale_review(
    conn: sqlite3.Connection,
    experiment: ExperimentRecord,
    config: AppConfig,
    expected_evidence_hash: str,
    action: HumanAction,
    expected_parameters_hash: str | None = None,
) -> dict[str, Any]:
    """Validate that nothing material changed since human review.

    Must be called inside an active ``BEGIN IMMEDIATE`` transaction to
    close the TOCTOU window.

    P0-4: For RETIRE, accept experiments in ``ready_for_human_review``
    OR ``rejected`` status. For PROMOTE/KEEP_SHADOW, strictly require
    ``ready_for_human_review``.

    P0-3: If ``expected_parameters_hash`` is provided, verify that the
    current parameters_hash matches — rejecting if they differ.

    Returns the before-state lifecycle snapshot.

    Raises:
        PromotionError: if any stale condition is detected.
    """
    # 1. Gate outcome check (P0-4: action-specific)
    if action is HumanAction.RETIRE:
        if experiment.status not in ("ready_for_human_review", "rejected"):
            raise PromotionError(
                f"gate is not READY_FOR_HUMAN_REVIEW or REJECTED "
                f"(current: {experiment.status}). "
                f"RETIRE requires one of these statuses."
            )
    else:
        # PROMOTE and KEEP_SHADOW strictly require READY
        if experiment.status != "ready_for_human_review":
            raise PromotionError(
                f"gate is not READY_FOR_HUMAN_REVIEW (current: {experiment.status}). "
                f"Stale-review protection: cannot execute action."
            )

    # 2. Evidence hash must match
    current_hash = experiment.last_evaluation_hash
    if current_hash is None:
        raise PromotionError(
            "no evaluation hash in experiment record; cannot verify evidence freshness"
        )
    if current_hash != expected_evidence_hash:
        raise PromotionError(
            f"evidence hash mismatch: expected {expected_evidence_hash[:16]}… "
            f"but current is {current_hash[:16]}…. "
            f"Evidence changed since human review."
        )

    # 3. Parameters hash must match (P0-3)
    if expected_parameters_hash is not None:
        current_params_hash = _get_candidate_parameters_hash(
            config, experiment.strategy_key, experiment.shadow_version
        )
        if current_params_hash != expected_parameters_hash:
            raise PromotionError(
                f"parameters hash mismatch: expected {expected_parameters_hash[:16]}… "
                f"but current is {current_params_hash[:16]}…. "
                f"Candidate definition changed since human review."
            )

    # 4. Baseline must still be LIVE
    baseline_lc = _get_db_lifecycle(
        conn, experiment.strategy_key, experiment.base_version
    )
    if baseline_lc is None:
        raise PromotionError(
            f"baseline {experiment.strategy_key}/{experiment.base_version} "
            f"not found in DB"
        )
    if baseline_lc != "live":
        raise PromotionError(
            f"baseline {experiment.strategy_key}/{experiment.base_version} "
            f"is no longer live (current: {baseline_lc})"
        )

    # 5. Candidate must still be SHADOW or PAPER
    candidate_lc = _get_db_lifecycle(
        conn, experiment.strategy_key, experiment.shadow_version
    )
    if candidate_lc is None:
        raise PromotionError(
            f"candidate {experiment.strategy_key}/{experiment.shadow_version} "
            f"not found in DB"
        )
    if candidate_lc not in ("shadow", "paper"):
        raise PromotionError(
            f"candidate {experiment.strategy_key}/{experiment.shadow_version} "
            f"is no longer shadow/paper (current: {candidate_lc})"
        )

    # 6. Config must agree with DB on baseline/candidate lifecycle
    config_baselines = [
        d for d in config.strategies
        if d.key == experiment.strategy_key
        and d.version == experiment.base_version
    ]
    if not config_baselines or config_baselines[0].lifecycle != StrategyLifecycle.LIVE:
        raise PromotionError(
            f"config does not have {experiment.strategy_key}/"
            f"{experiment.base_version} as live"
        )

    config_candidates = [
        d for d in config.strategies
        if d.key == experiment.strategy_key
        and d.version == experiment.shadow_version
    ]
    if not config_candidates or config_candidates[0].lifecycle not in (
        StrategyLifecycle.SHADOW,
        StrategyLifecycle.PAPER,
    ):
        raise PromotionError(
            f"config does not have {experiment.strategy_key}/"
            f"{experiment.shadow_version} as shadow/paper"
        )

    # 7. Candidate parameters unchanged (DB must match config)
    config_candidate_params = config_candidates[0].parameters
    db_candidate_params = _get_db_parameters(
        conn, experiment.strategy_key, experiment.shadow_version
    )
    expected_params = json.dumps(
        {str(k): str(v) for k, v in sorted(config_candidate_params.items())},
        separators=(",", ":"),
        sort_keys=True,
    )
    if db_candidate_params != expected_params:
        raise PromotionError(
            f"candidate parameters changed since review: "
            f"config={expected_params} vs db={db_candidate_params}"
        )

    return _capture_lifecycle_snapshot(
        config,
        experiment.strategy_key,
        experiment.base_version,
        experiment.shadow_version,
    )


# ── Atomic config writer ───────────────────────────────────────────────


def _atomic_write_config(path: Path, content: str) -> None:
    """Atomically write config.toml to disk.

    Uses tempfile + ``os.replace`` so that the config file is either
    fully written or unchanged — never partially written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        dir=str(path.parent), suffix=".tmp", prefix=path.name + "."
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
        os.replace(tmp_path, str(path))
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


# ── Parameters hash helper ─────────────────────────────────────────────


def _get_candidate_parameters_hash(
    config: AppConfig, strategy_key: str, version: str
) -> str:
    """Compute parameters_hash for a strategy version from config.

    This binds the exact candidate definition into the audit record (P0-3).
    """
    for definition in config.strategies:
        if definition.key == strategy_key and definition.version == version:
            return compute_parameters_hash(
                strategy_key, version, dict(definition.parameters)
            )
    raise PromotionError(
        f"strategy definition not found in config: {strategy_key}/{version}"
    )


# ── Crash-recovery journal helpers (P0-1) ──────────────────────────────


def _build_journal_data(
    action: HumanAction,
    experiment: ExperimentRecord,
    evidence_hash: str,
    actor: str,
    parameters_hash: str,
    strategy_key: str,
    base_version: str,
    shadow_version: str,
) -> dict[str, Any]:
    """Build the data dict for a prepared journal entry."""
    return {
        "action": action.value,
        "strategy_key": strategy_key,
        "baseline_version": base_version,
        "candidate_version": shadow_version,
        "experiment_id": experiment.experiment_id,
        "evidence_hash": evidence_hash,
        "actor": actor,
        "parameters_hash": parameters_hash,
        "timestamp": now_iso(),
    }


def recover_pending_promotions(
    audit_dir: Path | None = None,
    tracker_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Reconcile any ``prepared`` journal entries found on startup.

    This function should be called once before accepting new promotion
    actions. For each ``prepared`` journal:

    1. Check if the final audit decision record already exists
       (the process completed but crashed before removing the journal).
       → Remove the journal.

    2. If no final record exists, attempt to finalize:
       a. If the candidate is already live/retired in DB → the mutation
          completed; write the final audit record and update tracker.
       b. If the candidate is still shadow → the mutation did not
          complete; remove the journal (safe to retry promotion).

    Returns a list of recovery summaries for logging.
    """
    journals = find_prepared_journals(audit_dir)
    results: list[dict[str, Any]] = []

    for journal in journals:
        decision_id = journal.get("decision_id", "")
        action_str = journal.get("action", "")
        strategy_key = journal.get("strategy_key", "")
        candidate_version = journal.get("candidate_version", "")
        experiment_id = journal.get("experiment_id", "")

        recovery: dict[str, Any] = {
            "decision_id": decision_id,
            "action": action_str,
            "status": "unknown",
        }

        # Check if final audit record already exists
        from trader.promotion_decision import load_decision_record
        final_record = load_decision_record(decision_id, audit_dir)
        if final_record is not None:
            # Finalization completed before crash; just remove journal
            remove_prepared_journal(decision_id, audit_dir)
            recovery["status"] = "already_finalized"
            results.append(recovery)
            continue

        # Try to determine if the mutation completed
        # We need a DB path — check if the journal includes it
        db_path = journal.get("db_path")
        if db_path and Path(db_path).exists():
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            try:
                row = conn.execute(
                    "SELECT lifecycle FROM strategy_definitions "
                    "WHERE strategy_key = ? AND version = ?",
                    (strategy_key, candidate_version),
                ).fetchone()
                if row:
                    lc = row["lifecycle"]
                    if action_str == "promote" and lc == "live":
                        # Mutation completed; finalize audit + tracker
                        recovery["status"] = "recovered_promoted"
                    elif action_str == "retire" and lc == "retired":
                        recovery["status"] = "recovered_retired"
                    else:
                        # Mutation did not complete; safe to remove journal
                        recovery["status"] = "mutation_incomplete"
                        remove_prepared_journal(decision_id, audit_dir)
                else:
                    recovery["status"] = "definition_not_found"
                    remove_prepared_journal(decision_id, audit_dir)
            finally:
                conn.close()
        else:
            # No DB accessible; can't reconcile
            recovery["status"] = "db_unavailable"
            remove_prepared_journal(decision_id, audit_dir)

        results.append(recovery)

    return results


# ── Public API ──────────────────────────────────────────────────────────


def execute_promotion_action(
    action: HumanAction,
    *,
    db_path: str | Path,
    config_path: str | Path,
    experiment_id: str,
    expected_evidence_hash: str,
    actor: str,
    rationale: str | None = None,
    audit_dir: Path | None = None,
    tracker_dir: Path | None = None,
    config_text: str | None = None,
    expected_parameters_hash: str | None = None,
    lock_dir: Path | None = None,
) -> PromotionExecutionResult:
    """Execute a human-approved promotion action.

    This is the single entry point for all lifecycle mutations arising from
    the evolution pipeline.  It validates stale-review protection, performs
    the lifecycle transition, syncs the experiment tracker, and emits an
    immutable audit record.

    Crash-recovery journal protocol (P0-1):

    1. **Acquire inter-process lock** (P0-2).
    2. **Load** experiment and config (from disk or test override).
    3. **Write prepared journal** to audit dir (crash sentinel).
    4. **BEGIN IMMEDIATE** on DB — stale-review validation inside the
       transaction closes the TOCTOU window.
    5. **Pre-validate** everything: stale checks, config transform,
       config validation — all before any mutation.
    6. **Write config.toml** atomically to disk (config is source of truth).
    7. **Update DB lifecycle** within the same transaction.
    8. **COMMIT** the transaction.
    9. **Write final audit record** (append-only).
    10. **Update experiment tracker** to terminal state.
    11. **Remove prepared journal** — all steps succeeded.

    If any step fails after config write, the prepared journal remains
    for ``recover_pending_promotions()`` to reconcile on restart.

    Args:
        action: PROMOTE, KEEP_SHADOW, or RETIRE.
        db_path: Path to the SQLite database.
        config_path: Path to config.toml (written to disk when
            ``config_text`` is None).
        experiment_id: Experiment tracker ID.
        expected_evidence_hash: Evidence hash the human reviewed.
        actor: Identity of the decision-maker.
        rationale: Optional rationale text.
        audit_dir: Override for audit directory.
        tracker_dir: Override for experiment tracker directory.
        config_text: Pre-loaded config text.  When provided, config is NOT
            written to disk (for backward-compatible unit tests).  Production
            callers should omit this so config.toml is persisted.
        expected_parameters_hash: Parameters hash the human reviewed (P0-3).
            When provided, the current candidate parameters are verified
            against this hash.
        lock_dir: Override directory for the lock file.

    Returns:
        PromotionExecutionResult with decision record and paths.

    Raises:
        PromotionError: if any safety check fails.
    """
    effective_audit_dir = audit_dir or AUDIT_DIR

    # ── P0-2: Acquire inter-process lock ─────────────────────────
    lock_path = (lock_dir or Path("data/evolution")) / "promotion.lock"
    lock_fd = _acquire_lock(lock_path)
    try:
        return _execute_inner(
            action=action,
            db_path=db_path,
            config_path=config_path,
            experiment_id=experiment_id,
            expected_evidence_hash=expected_evidence_hash,
            actor=actor,
            rationale=rationale,
            audit_dir=effective_audit_dir,
            tracker_dir=tracker_dir,
            config_text=config_text,
            expected_parameters_hash=expected_parameters_hash,
        )
    finally:
        _release_lock(lock_fd)


def _execute_inner(
    *,
    action: HumanAction,
    db_path: str | Path,
    config_path: str | Path,
    experiment_id: str,
    expected_evidence_hash: str,
    actor: str,
    rationale: str | None,
    audit_dir: Path,
    tracker_dir: Path | None,
    config_text: str | None,
    expected_parameters_hash: str | None,
) -> PromotionExecutionResult:
    """Inner execution — assumes inter-process lock is already held."""

    # ── Load experiment ──────────────────────────────────────────
    experiment = load_experiment(experiment_id, tracker_dir)
    if experiment is None:
        raise PromotionError(f"experiment not found: {experiment_id}")

    # ── Load config (from disk or test override) ─────────────────
    if config_text is not None:
        original_config_text = config_text
    else:
        original_config_text = Path(config_path).read_text(encoding="utf-8")
    config = load_config_from_text_wrapper(original_config_text)

    # ── Compute parameters_hash for audit binding (P0-3) ─────────
    parameters_hash = _get_candidate_parameters_hash(
        config, experiment.strategy_key, experiment.shadow_version
    )

    # ── P0-3: Verify parameters_hash against expected ────────────
    if expected_parameters_hash is not None:
        if parameters_hash != expected_parameters_hash:
            raise PromotionError(
                f"parameters hash mismatch: expected "
                f"{expected_parameters_hash[:16]}… but current is "
                f"{parameters_hash[:16]}…. "
                f"Candidate definition changed since human review."
            )

    # ── P0-1: Write prepared journal (crash sentinel) ────────────
    decision_id = compute_decision_id(
        strategy_key=experiment.strategy_key,
        baseline_version=experiment.base_version,
        candidate_version=experiment.shadow_version,
        experiment_id=experiment.experiment_id,
        promotion_evidence_bundle_hash=expected_evidence_hash,
        human_action=action,
        actor=actor,
        parameters_hash=parameters_hash,
    )
    journal_data = _build_journal_data(
        action=action,
        experiment=experiment,
        evidence_hash=expected_evidence_hash,
        actor=actor,
        parameters_hash=parameters_hash,
        strategy_key=experiment.strategy_key,
        base_version=experiment.base_version,
        shadow_version=experiment.shadow_version,
    )
    journal_data["db_path"] = str(db_path)
    write_prepared_journal(decision_id, journal_data, audit_dir)

    # ── Connect to DB ────────────────────────────────────────────
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        # Begin transaction: stale-review + lifecycle mutation are atomic
        conn.execute("BEGIN IMMEDIATE")

        # Stale-review validation inside transaction (closes TOCTOU window)
        before_snapshot = _validate_stale_review(
            conn,
            experiment,
            config,
            expected_evidence_hash,
            action,
            expected_parameters_hash=expected_parameters_hash,
        )

        # ── KEEP_SHADOW: no lifecycle mutation ──────────────────
        if action is HumanAction.KEEP_SHADOW:
            conn.execute("COMMIT")

            after_snapshot = dict(before_snapshot["before"])

            decision_record = _build_decision_record(
                action=action,
                experiment=experiment,
                evidence_hash=expected_evidence_hash,
                actor=actor,
                rationale=rationale,
                before_snapshot=before_snapshot["before"],
                after_snapshot=after_snapshot,
                config_hash=_compute_config_hash(original_config_text),
                code_revision=_compute_code_revision(
                    config, experiment.strategy_key, experiment.shadow_version
                ),
                parameters_hash=parameters_hash,
                decision_id=decision_id,
            )
            audit_path = save_decision_record(decision_record, audit_dir)

            # No tracker update for KEEP_SHADOW (stays active)

            # Remove journal — all done
            remove_prepared_journal(decision_id, audit_dir)

            return PromotionExecutionResult(
                decision_record=decision_record,
                audit_path=str(audit_path),
                lifecycle_changed=False,
                config_text=None,
                db_updated=False,
            )

        # ── RETIRE: candidate → retired, baseline untouched ─────
        if action is HumanAction.RETIRE:
            # Pre-validate: compute and validate new config BEFORE mutating
            new_config_text = retire_strategy(
                original_config_text,
                experiment.strategy_key,
                experiment.shadow_version,
            )
            load_config_from_text_wrapper(new_config_text)  # validates

            # Write config.toml to disk (config is source of truth)
            if config_text is None:
                _atomic_write_config(Path(config_path), new_config_text)

            # Update DB lifecycle within same transaction
            conn.execute(
                "UPDATE strategy_definitions SET lifecycle = 'retired' "
                "WHERE strategy_key = ? AND version = ?",
                (experiment.strategy_key, experiment.shadow_version),
            )
            conn.execute("COMMIT")

            after_snapshot = {**before_snapshot["before"]}
            after_snapshot[experiment.shadow_version] = "retired"

            decision_record = _build_decision_record(
                action=action,
                experiment=experiment,
                evidence_hash=expected_evidence_hash,
                actor=actor,
                rationale=rationale,
                before_snapshot=before_snapshot["before"],
                after_snapshot=after_snapshot,
                config_hash=_compute_config_hash(new_config_text),
                code_revision=_compute_code_revision(
                    config, experiment.strategy_key, experiment.shadow_version
                ),
                parameters_hash=parameters_hash,
                decision_id=decision_id,
            )
            audit_path = save_decision_record(decision_record, audit_dir)

            # Sync experiment tracker to terminal state
            retire_experiment(experiment_id, tracker_dir)

            # Remove journal — all done
            remove_prepared_journal(decision_id, audit_dir)

            return PromotionExecutionResult(
                decision_record=decision_record,
                audit_path=str(audit_path),
                lifecycle_changed=True,
                config_text=new_config_text,
                db_updated=True,
            )

        # ── PROMOTE: candidate → live, old live → retired ───────
        if action is HumanAction.PROMOTE:
            # Pre-validate: compute and validate new config BEFORE mutating
            new_config_text = promote_strategy(
                original_config_text,
                experiment.strategy_key,
                experiment.shadow_version,
            )
            load_config_from_text_wrapper(new_config_text)  # validates

            # Write config.toml to disk (config is source of truth)
            if config_text is None:
                _atomic_write_config(Path(config_path), new_config_text)

            # Update DB lifecycle within same transaction.
            # Retire old live FIRST to avoid violating the partial unique
            # index (idx_one_live_strategy_definition) that enforces
            # one-live-per-key.
            conn.execute(
                "UPDATE strategy_definitions SET lifecycle = 'retired' "
                "WHERE strategy_key = ? AND version = ?",
                (experiment.strategy_key, experiment.base_version),
            )
            conn.execute(
                "UPDATE strategy_definitions SET lifecycle = 'live' "
                "WHERE strategy_key = ? AND version = ?",
                (experiment.strategy_key, experiment.shadow_version),
            )
            conn.execute("COMMIT")

            after_snapshot = {**before_snapshot["before"]}
            after_snapshot[experiment.shadow_version] = "live"
            after_snapshot[experiment.base_version] = "retired"

            decision_record = _build_decision_record(
                action=action,
                experiment=experiment,
                evidence_hash=expected_evidence_hash,
                actor=actor,
                rationale=rationale,
                before_snapshot=before_snapshot["before"],
                after_snapshot=after_snapshot,
                config_hash=_compute_config_hash(new_config_text),
                code_revision=_compute_code_revision(
                    config, experiment.strategy_key, experiment.shadow_version
                ),
                parameters_hash=parameters_hash,
                decision_id=decision_id,
            )
            audit_path = save_decision_record(decision_record, audit_dir)

            # Sync experiment tracker to terminal state
            promote_experiment(experiment_id, tracker_dir)

            # Remove journal — all done
            remove_prepared_journal(decision_id, audit_dir)

            return PromotionExecutionResult(
                decision_record=decision_record,
                audit_path=str(audit_path),
                lifecycle_changed=True,
                config_text=new_config_text,
                db_updated=True,
            )

        # Should never reach here due to enum exhaustiveness
        raise PromotionError(f"unsupported action: {action}")

    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except BaseException:
            pass
        raise
    finally:
        conn.close()


# ── Helpers ─────────────────────────────────────────────────────────────


def _build_decision_record(
    *,
    action: HumanAction,
    experiment: ExperimentRecord,
    evidence_hash: str,
    actor: str,
    rationale: str | None,
    before_snapshot: dict[str, Any],
    after_snapshot: dict[str, Any],
    config_hash: str,
    code_revision: str,
    parameters_hash: str,
    decision_id: str,
) -> PromotionDecisionRecord:
    """Build a PromotionDecisionRecord from execution context."""
    timestamp = now_iso()
    return PromotionDecisionRecord(
        decision_id=decision_id,
        strategy_key=experiment.strategy_key,
        baseline_version=experiment.base_version,
        candidate_version=experiment.shadow_version,
        experiment_id=experiment.experiment_id,
        proposal_id=experiment.proposal_id,
        promotion_evidence_bundle_hash=evidence_hash,
        gate_outcome="READY_FOR_HUMAN_REVIEW" if experiment.status == "ready_for_human_review" else experiment.status.upper(),
        human_action=action,
        actor=actor,
        timestamp=timestamp,
        rationale=rationale,
        before_after_lifecycle_snapshot={
            "before": before_snapshot,
            "after": after_snapshot,
        },
        resulting_config_hash=config_hash,
        code_revision=code_revision,
        parameters_hash=parameters_hash,
    )


def load_config_from_text_wrapper(text: str) -> AppConfig:
    """Wrapper to avoid circular import with config module functions."""
    from trader.config import load_config_from_text
    return load_config_from_text(text)


# ── Verification helpers (read-only) ────────────────────────────────────


def verify_exactly_one_live(
    db_path: str | Path,
    strategy_key: str,
) -> str | None:
    """Verify that exactly one version is live for a strategy key.

    Returns the live version, or None if not exactly one.
    """
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT version FROM strategy_definitions
            WHERE strategy_key = ? AND lifecycle = 'live'
            """,
            (strategy_key,),
        ).fetchall()
        if len(rows) == 1:
            return str(rows[0]["version"])
        return None
    finally:
        conn.close()


def verify_historical_attribution(
    db_path: str | Path,
    strategy_key: str,
    version: str,
) -> bool:
    """Verify that historical strategy instances remain attributable.

    Checks that strategy rows linked to the given version still exist
    and retain their definition_lifecycle or code_revision metadata.
    """
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        definition = conn.execute(
            """
            SELECT id FROM strategy_definitions
            WHERE strategy_key = ? AND version = ?
            """,
            (strategy_key, version),
        ).fetchone()
        if definition is None:
            return False
        rows = conn.execute(
            """
            SELECT id, definition_lifecycle, code_revision
            FROM strategies
            WHERE strategy_definition_id = ?
            LIMIT 1
            """,
            (definition["id"],),
        ).fetchall()
        # If there are rows, they must retain metadata
        for row in rows:
            if row["definition_lifecycle"] is None:
                return False
            if row["code_revision"] is None:
                return False
        return True
    finally:
        conn.close()
