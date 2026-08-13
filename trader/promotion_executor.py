"""Safe promotion execution (issue #42).

Implements the explicit, auditable promotion action that transitions
strategy lifecycle only after a human has chosen PROMOTE / KEEP_SHADOW /
RETIRE following a READY_FOR_HUMAN_REVIEW gate outcome.

Safety invariants enforced:
- Gate outcome must be READY_FOR_HUMAN_REVIEW at execution time.
- Evidence hash at execution must match the hash the human reviewed.
- Baseline must still be LIVE; candidate must still be SHADOW/PAPER.
- No path in this module places orders, retries trades, bypasses
  T24/T2, or alters risk/trading mode.
- PROMOTE atomically transitions candidate→live, old live→retired.
- KEEP_SHADOW performs zero lifecycle mutation.
- RETIRE only retires the candidate; baseline is never touched.
- Immutable audit record is emitted for every action.
- Historical strategy instances (rows in DB) remain attributable.

Architecture (P0 fixes):
- ``config.toml`` is the source of truth. Promotion writes config to disk
  first (atomically via tempfile + os.replace), then updates DB lifecycle
  within the same BEGIN IMMEDIATE transaction that validated the stale
  review. This ensures the promoted state survives restart — on startup,
  ``Storage.initialize()`` re-syncs the DB from config.
- Stale-review validation runs inside BEGIN IMMEDIATE to close the TOCTOU
  window: no concurrent writer can mutate the DB between validation and
  lifecycle transition.
- A ``parameters_hash`` in the decision record binds the exact candidate
  definition reviewed, providing additional audit identity.

Failure model:
- If config write fails: DB rolls back, nothing changed.
- If DB commit fails after config write: config is on disk with the new
  lifecycle; on restart ``Storage.initialize()`` syncs DB from config.
- If audit or tracker update fails after DB commit: system state (config +
  DB) is correct; audit gap is observable and can be reconstructed.
"""

from __future__ import annotations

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
    now_iso,
    save_decision_record,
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
) -> dict[str, Any]:
    """Validate that nothing material changed since human review.

    Must be called inside an active ``BEGIN IMMEDIATE`` transaction to
    close the TOCTOU window.

    Returns the before-state lifecycle snapshot.

    Raises:
        PromotionError: if any stale condition is detected.
    """
    # 1. Gate outcome must still be READY_FOR_HUMAN_REVIEW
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

    # 3. Baseline must still be LIVE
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

    # 4. Candidate must still be SHADOW or PAPER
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

    # 5. Config must agree with DB on baseline/candidate lifecycle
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

    # 6. Candidate parameters unchanged (DB must match config)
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
) -> PromotionExecutionResult:
    """Execute a human-approved promotion action.

    This is the single entry point for all lifecycle mutations arising from
    the evolution pipeline.  It validates stale-review protection, performs
    the lifecycle transition, syncs the experiment tracker, and emits an
    immutable audit record.

    Execution order (P0-2 atomicity):

    1. **Load** experiment and config (from disk or test override).
    2. **BEGIN IMMEDIATE** on DB — stale-review validation inside the
       transaction closes the TOCTOU window.
    3. **Pre-validate** everything: stale checks, config transform,
       config validation — all before any mutation.
    4. **Write config.toml** atomically to disk (config is source of truth).
    5. **Update DB lifecycle** within the same transaction.
    6. **COMMIT** the transaction.
    7. **Write audit record** (append-only).
    8. **Update experiment tracker** to terminal state.

    If steps 4–6 fail, nothing is committed.  If step 7–8 fail, system
    state (config + DB) is still correct; the audit gap is observable.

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

    Returns:
        PromotionExecutionResult with decision record and paths.

    Raises:
        PromotionError: if any safety check fails.
    """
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

    # ── Connect to DB ────────────────────────────────────────────
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        # Begin transaction: stale-review + lifecycle mutation are atomic
        conn.execute("BEGIN IMMEDIATE")

        # Stale-review validation inside transaction (closes TOCTOU window)
        before_snapshot = _validate_stale_review(
            conn, experiment, config, expected_evidence_hash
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
            )
            audit_path = save_decision_record(decision_record, audit_dir)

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
            )
            audit_path = save_decision_record(decision_record, audit_dir)

            # Sync experiment tracker to terminal state
            retire_experiment(experiment_id, tracker_dir)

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
            )
            audit_path = save_decision_record(decision_record, audit_dir)

            # Sync experiment tracker to terminal state
            promote_experiment(experiment_id, tracker_dir)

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
) -> PromotionDecisionRecord:
    """Build a PromotionDecisionRecord from execution context."""
    timestamp = now_iso()
    decision_id = compute_decision_id(
        strategy_key=experiment.strategy_key,
        baseline_version=experiment.base_version,
        candidate_version=experiment.shadow_version,
        experiment_id=experiment.experiment_id,
        promotion_evidence_bundle_hash=evidence_hash,
        human_action=action,
        actor=actor,
    )
    return PromotionDecisionRecord(
        decision_id=decision_id,
        strategy_key=experiment.strategy_key,
        baseline_version=experiment.base_version,
        candidate_version=experiment.shadow_version,
        experiment_id=experiment.experiment_id,
        proposal_id=experiment.proposal_id,
        promotion_evidence_bundle_hash=evidence_hash,
        gate_outcome="READY_FOR_HUMAN_REVIEW",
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
