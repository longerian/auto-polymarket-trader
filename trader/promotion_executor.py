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

import hashlib
import json
import os
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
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
from trader.lifecycle_lock import acquire_lifecycle_lock, release_lifecycle_lock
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


# ── P1: DB evidence watermark (freshness-to-commit race guard) ──────────


def _get_db_evidence_watermark(conn: sqlite3.Connection) -> str:
    """Compute a deterministic evidence watermark from the DB.

    Uses content digests of evidence rows, not just COUNT/MAX(rowid),
    so that in-place UPDATEs (e.g., settlement corrections via
    INSERT ... ON CONFLICT DO UPDATE) are also detected.

    R8 P1: Changed from COUNT+MAX(rowid) to content hash that covers
    the actual column values of evidence consumed by the paired evaluator.
    R8 final: Introspects available columns to handle varying schemas.
    """
    parts: list[str] = []
    for table in ("strategies", "strategy_results", "market_resolutions"):
        try:
            # Get all columns for this table (robust to schema variations)
            pragma = conn.execute(f"PRAGMA table_info({table})").fetchall()
            if not pragma:
                parts.append(f"{table}:-")
                continue
            col_names = [row[1] for row in pragma]
            cols_csv = ", ".join(col_names)
            rows = conn.execute(
                f"SELECT {cols_csv} FROM {table} ORDER BY rowid"
            ).fetchall()
            content = json.dumps(
                [tuple(str(v) for v in row) for row in rows],
                separators=(",", ":"),
            )
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
            parts.append(f"{table}:{len(rows)}:{digest}")
        except sqlite3.OperationalError:
            parts.append(f"{table}:-")
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _compute_rb_manifest(rb_metrics: dict[str, Any]) -> str:
    """Compute a deterministic manifest hash from RB metrics.

    R8 P1: Covers ALL material RB state — silver items, review items,
    and pending-judge content — so filesystem changes are detected.
    """
    if not rb_metrics:
        return hashlib.sha256(b"empty").hexdigest()[:32]
    parts: list[str] = []
    # Silver items
    silver_items = rb_metrics.get("silver_items", [])
    if isinstance(silver_items, list):
        silver_hashes = sorted(
            str(item.get("content_hash", ""))
            for item in silver_items
            if isinstance(item, dict)
        )
        parts.append("silver:" + "|".join(silver_hashes))
    # Review items (R8 P0: now fingerprinted)
    review_items = rb_metrics.get("review_items", [])
    if isinstance(review_items, list):
        review_hashes = sorted(
            str(item.get("content_hash", ""))
            for item in review_items
            if isinstance(item, dict)
        )
        parts.append("review:" + "|".join(review_hashes))
    # Pending content hash (R8 P0: now fingerprinted)
    pending_hash = rb_metrics.get("pending_content_hash", "")
    if pending_hash:
        parts.append(f"pending:{pending_hash}")
    raw = "|".join(parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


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

    This binds the exact candidate definition (key + version + parameters
    + implementation_generation + code_revision) into the audit record
    (P0-3/P0-4).
    """
    from trader.strategy_versions import resolve_implementation_generation

    for definition in config.strategies:
        if definition.key == strategy_key and definition.version == version:
            gen = resolve_implementation_generation(definition)
            try:
                code_rev = strategy_code_revision(definition)
            except LookupError:
                code_rev = f"config:{definition.version}"
            return compute_parameters_hash(
                strategy_key,
                version,
                dict(definition.parameters),
                implementation_generation=gen.value,
                code_revision=code_rev,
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
    *,
    config_path: str | Path | None = None,
    db_path: str | Path | None = None,
    audit_dir: Path | None = None,
    tracker_dir: Path | None = None,
    rationale: str | None = None,
    code_revision: str | None = None,
    before_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the data dict for a prepared journal entry.

    The journal must carry enough info to deterministically finish or
    compensate the operation during recovery (P0-1).
    """
    return {
        "action": action.value,
        "strategy_key": strategy_key,
        "baseline_version": base_version,
        "candidate_version": shadow_version,
        "experiment_id": experiment.experiment_id,
        "proposal_id": experiment.proposal_id,
        "evidence_hash": evidence_hash,
        "actor": actor,
        "rationale": rationale,
        "parameters_hash": parameters_hash,
        "code_revision": code_revision,
        "config_path": str(config_path) if config_path else None,
        "db_path": str(db_path) if db_path else None,
        "audit_dir": str(audit_dir) if audit_dir else None,
        "tracker_dir": str(tracker_dir) if tracker_dir else None,
        "before_snapshot": before_snapshot or {},
        "timestamp": now_iso(),
    }


def recover_pending_promotions(
    audit_dir: Path | None = None,
    tracker_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Reconcile any ``prepared`` journal entries found on startup.

    This function should be called once before accepting new promotion
    actions (P0-2: wired into ``execute_promotion_action()`` and
    ``scripts/apply_promotion.py``).

    For each ``prepared`` journal, recovery reconciles BOTH config AND
    DB state (P0-1), then writes any missing durable state:

    1. Check if the final audit decision record already exists
       (the process completed but crashed before removing the journal).
       → Remove the journal.

    2. Read config.toml — check if the lifecycle transition already
       happened in config.

    3. Read DB — check if the lifecycle transition happened in DB.

    4. If config=already-promoted BUT DB=not-promoted: DB sync will
       fix this on restart (Storage.initialize). Must write the final
       audit record NOW.

    5. If config=not-promoted AND DB=not-promoted: mutation never
       started or fully failed. Safe to remove journal.

    6. If config=promoted AND DB=promoted: check if final audit exists.
       If yes, remove journal. If no, write it.

    7. For KEEP_SHADOW: write the final audit record if missing (human
       decisions must be recorded per #42).

    Recovery actually writes ``PromotionDecisionRecord`` and updates
    the experiment tracker (P0-2).

    Returns a list of recovery summaries for logging.
    """
    journals = find_prepared_journals(audit_dir)
    results: list[dict[str, Any]] = []

    for journal in journals:
        decision_id = journal.get("decision_id", "")
        action_str = journal.get("action", "")
        strategy_key = journal.get("strategy_key", "")
        candidate_version = journal.get("candidate_version", "")
        baseline_version = journal.get("baseline_version", "")
        experiment_id = journal.get("experiment_id", "")
        evidence_hash = journal.get("evidence_hash", "")
        actor = journal.get("actor", "")
        rationale = journal.get("rationale")
        parameters_hash = journal.get("parameters_hash", "")
        code_revision = journal.get("code_revision")
        config_path_str = journal.get("config_path")
        db_path_str = journal.get("db_path")
        tracker_dir_str = journal.get("tracker_dir")
        before_snapshot = journal.get("before_snapshot", {})

        recovery: dict[str, Any] = {
            "decision_id": decision_id,
            "action": action_str,
            "status": "unknown",
        }

        effective_tracker_dir = (
            Path(tracker_dir_str) if tracker_dir_str else tracker_dir
        )

        # Check if final audit record already exists
        from trader.promotion_decision import load_decision_record
        final_record = load_decision_record(decision_id, audit_dir)
        if final_record is not None:
            # Audit was written before crash. But tracker may not have been
            # updated (P0-2). Check and finalize tracker if needed.
            if effective_tracker_dir is not None:
                exp = load_experiment(experiment_id, effective_tracker_dir)
                if exp is not None and exp.status in (
                    "collecting",
                    "hold",
                    "ready_for_human_review",
                    "rejected",
                ):
                    # Tracker not yet terminal — finalize it
                    if action_str == "promote":
                        promote_experiment(experiment_id, effective_tracker_dir)
                    elif action_str == "retire":
                        retire_experiment(experiment_id, effective_tracker_dir)
            remove_prepared_journal(decision_id, audit_dir)
            recovery["status"] = "already_finalized"
            results.append(recovery)
            continue

        # ── KEEP_SHADOW: no lifecycle mutation, just write audit ──
        if action_str == "keep_shadow":
            # KEEP_SHADOW must still be recorded per #42
            _finalize_journal_audit(
                journal_data=journal,
                decision_id=decision_id,
                action=HumanAction.KEEP_SHADOW,
                audit_dir=audit_dir,
                tracker_dir=effective_tracker_dir,
                lifecycle_changed=False,
                after_snapshot=before_snapshot,
                config_hash=None,
            )
            remove_prepared_journal(decision_id, audit_dir)
            recovery["status"] = "recovered_keep_shadow"
            results.append(recovery)
            continue

        # ── Determine mutation state from config AND DB ────────
        config_promoted = False
        db_promoted = False
        db_retired = False

        # Check config
        if config_path_str and Path(config_path_str).exists():
            try:
                config = load_config_from_text_wrapper(
                    Path(config_path_str).read_text(encoding="utf-8")
                )
                for definition in config.strategies:
                    if (
                        definition.key == strategy_key
                        and definition.version == candidate_version
                    ):
                        lc = definition.lifecycle.value
                        if action_str == "promote" and lc == "live":
                            config_promoted = True
                        elif action_str == "retire" and lc == "retired":
                            config_promoted = True
            except Exception:
                pass  # Can't read config; rely on DB

        # Check DB
        if db_path_str and Path(db_path_str).exists():
            conn = sqlite3.connect(db_path_str)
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
                        db_promoted = True
                    elif action_str == "retire" and lc == "retired":
                        db_retired = True
            finally:
                conn.close()

        mutation_completed = (
            (action_str == "promote" and (config_promoted or db_promoted))
            or (action_str == "retire" and (config_promoted or db_retired))
        )

        if mutation_completed:
            # P0-3: Recovery must actually converge config AND DB before
            # finalizing. If only one source is promoted, sync the other.

            # Determine target lifecycle for candidate and baseline
            if action_str == "promote":
                candidate_target = "live"
                baseline_target = "retired"
            elif action_str == "retire":
                candidate_target = "retired"
                baseline_target = "live"  # baseline untouched
            else:
                candidate_target = None
                baseline_target = None

            # Case: config=promoted, DB=not-promoted
            # Storage.initialize will sync DB from config on restart.
            # Perform the actual sync now.
            if config_promoted and not db_promoted and not db_retired:
                # Sync DB from config using the canonical path
                if config_path_str and Path(config_path_str).exists():
                    try:
                        from trader.storage import Storage
                        from trader.strategy_versions import (
                            LEGACY_STRATEGY_DEFINITION,
                        )
                        synced_config = load_config_from_text_wrapper(
                            Path(config_path_str).read_text(encoding="utf-8")
                        )
                        definitions = (
                            LEGACY_STRATEGY_DEFINITION,
                            *synced_config.strategies,
                        )
                        storage = Storage.open(Path(db_path_str))
                        storage.initialize(definitions)
                        storage.close()
                    except Exception:
                        pass  # If sync fails, keep journal for manual recovery

            # Case: DB=promoted, config=not-promoted
            # Config write failed. Retry the config write.
            if not config_promoted and (db_promoted or db_retired):
                if config_path_str and Path(config_path_str).exists():
                    try:
                        current_text = Path(config_path_str).read_text(
                            encoding="utf-8"
                        )
                        current_config = load_config_from_text_wrapper(current_text)
                        # Find and fix the candidate lifecycle in config
                        new_text = current_text
                        for definition in current_config.strategies:
                            if (
                                definition.key == strategy_key
                                and definition.version == candidate_version
                                and definition.lifecycle.value != candidate_target
                            ):
                                # Apply the lifecycle transformation
                                if action_str == "promote":
                                    new_text = promote_strategy(
                                        new_text,
                                        strategy_key,
                                        candidate_version,
                                    )
                                elif action_str == "retire":
                                    new_text = retire_strategy(
                                        new_text,
                                        strategy_key,
                                        candidate_version,
                                    )
                                break
                        # Validate the new config
                        load_config_from_text_wrapper(new_text)
                        _atomic_write_config(Path(config_path_str), new_text)
                    except Exception:
                        pass  # If config write fails, keep journal

            # ── Verify convergence: both config AND DB must agree ──
            config_converged = False
            db_converged = False

            if config_path_str and Path(config_path_str).exists():
                try:
                    config = load_config_from_text_wrapper(
                        Path(config_path_str).read_text(encoding="utf-8")
                    )
                    for definition in config.strategies:
                        if (
                            definition.key == strategy_key
                            and definition.version == candidate_version
                            and definition.lifecycle.value == candidate_target
                        ):
                            config_converged = True
                except Exception:
                    pass

            if db_path_str and Path(db_path_str).exists():
                conn = sqlite3.connect(db_path_str)
                conn.row_factory = sqlite3.Row
                try:
                    row = conn.execute(
                        "SELECT lifecycle FROM strategy_definitions "
                        "WHERE strategy_key = ? AND version = ?",
                        (strategy_key, candidate_version),
                    ).fetchone()
                    if row and row["lifecycle"] == candidate_target:
                        db_converged = True
                finally:
                    conn.close()

            if not (config_converged and db_converged):
                # Did not converge — keep journal for manual recovery
                recovery["status"] = "convergence_failed"
                results.append(recovery)
                continue

            # ── Both sources agree: write audit + update tracker + remove journal ──
            after_snapshot = dict(before_snapshot)
            if action_str == "promote":
                after_snapshot[candidate_version] = "live"
                after_snapshot[baseline_version] = "retired"
            elif action_str == "retire":
                after_snapshot[candidate_version] = "retired"

            # Compute config hash if possible
            config_hash = None
            if config_path_str and Path(config_path_str).exists():
                try:
                    config_hash = _compute_config_hash(
                        Path(config_path_str).read_text(encoding="utf-8")
                    )
                except Exception:
                    pass

            _finalize_journal_audit(
                journal_data=journal,
                decision_id=decision_id,
                action=HumanAction(action_str),
                audit_dir=audit_dir,
                tracker_dir=effective_tracker_dir,
                lifecycle_changed=True,
                after_snapshot=after_snapshot,
                config_hash=config_hash,
            )
            remove_prepared_journal(decision_id, audit_dir)
            if action_str == "promote":
                recovery["status"] = "recovered_promoted"
            else:
                recovery["status"] = "recovered_retired"
        else:
            # Mutation never started or fully failed — safe to remove journal
            remove_prepared_journal(decision_id, audit_dir)
            recovery["status"] = "mutation_incomplete"

        results.append(recovery)

    return results


def _finalize_journal_audit(
    *,
    journal_data: dict[str, Any],
    decision_id: str,
    action: HumanAction,
    audit_dir: Path | None,
    tracker_dir: Path | None,
    lifecycle_changed: bool,
    after_snapshot: dict[str, Any],
    config_hash: str | None,
) -> None:
    """Write the final PromotionDecisionRecord and update tracker (P0-2).

    This is used by recovery to finalize missing durable state.
    """
    strategy_key = journal_data.get("strategy_key", "")
    baseline_version = journal_data.get("baseline_version", "")
    candidate_version = journal_data.get("candidate_version", "")
    experiment_id = journal_data.get("experiment_id", "")
    evidence_hash = journal_data.get("evidence_hash", "")
    actor = journal_data.get("actor", "")
    rationale = journal_data.get("rationale")
    parameters_hash = journal_data.get("parameters_hash")
    code_revision = journal_data.get("code_revision")
    proposal_id = journal_data.get("proposal_id", "")
    before_snapshot = journal_data.get("before_snapshot", {})

    # Load experiment to get gate_outcome
    experiment = load_experiment(experiment_id, tracker_dir)
    gate_outcome = "READY_FOR_HUMAN_REVIEW"
    if experiment is not None:
        gate_outcome = (
            "READY_FOR_HUMAN_REVIEW"
            if experiment.status == "ready_for_human_review"
            else experiment.status.upper()
        )

    record = PromotionDecisionRecord(
        decision_id=decision_id,
        strategy_key=strategy_key,
        baseline_version=baseline_version,
        candidate_version=candidate_version,
        experiment_id=experiment_id,
        proposal_id=proposal_id,
        promotion_evidence_bundle_hash=evidence_hash,
        gate_outcome=gate_outcome,
        human_action=action,
        actor=actor,
        timestamp=now_iso(),
        rationale=rationale,
        before_after_lifecycle_snapshot={
            "before": before_snapshot,
            "after": after_snapshot,
        },
        resulting_config_hash=config_hash,
        code_revision=code_revision,
        parameters_hash=parameters_hash,
    )

    # Write audit record (idempotent: save_decision_record fails if exists)
    save_decision_record(record, audit_dir)

    # Update tracker to terminal state
    if action is HumanAction.PROMOTE:
        promote_experiment(experiment_id, tracker_dir)
    elif action is HumanAction.RETIRE:
        retire_experiment(experiment_id, tracker_dir)
    # KEEP_SHADOW: no tracker update needed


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
    expected_parameters_hash: str | None = None,
    lock_dir: Path | None = None,
    paired_eval_path: str | Path | None = None,
) -> PromotionExecutionResult:
    """Execute a human-approved promotion action.

    This is the single entry point for all lifecycle mutations arising from
    the evolution pipeline.  It validates stale-review protection, performs
    the lifecycle transition, syncs the experiment tracker, and emits an
    immutable audit record.

    Crash-recovery journal protocol (P0-1):

    1. **Recover pending journals** (P0-2): reconcile any leftover
       prepared journals from prior crashes before proceeding.
    2. **Acquire shared lifecycle lock** (P0-3).
    3. **Load** experiment and config from disk (R7 P0-3: always read).
    4. **Verify authoritative evidence** (P0-5): if paired_eval_path is
       provided, load the canonical paired-eval artifact, verify its
       hash, and re-run the deterministic gate.
    5. **Write prepared journal** to audit dir (crash sentinel).
    6. **BEGIN IMMEDIATE** on DB — stale-review validation inside the
       transaction closes the TOCTOU window.
    7. **Pre-validate** everything: stale checks, config transform,
       config validation — all before any mutation.
    8. **Write config.toml** atomically to disk (config is source of truth).
    9. **Update DB lifecycle** within the same transaction.
    10. **COMMIT** the transaction.
    11. **Write final audit record** (append-only).
    12. **Update experiment tracker** to terminal state.
    13. **Remove prepared journal** — all steps succeeded.

    Args:
        action: PROMOTE, KEEP_SHADOW, or RETIRE.
        db_path: Path to the SQLite database.
        config_path: Path to config.toml (always written for PROMOTE/RETIRE).
        experiment_id: Experiment tracker ID.
        expected_evidence_hash: Evidence hash the human reviewed.
        actor: Identity of the decision-maker.
        rationale: Optional rationale text.
        audit_dir: Override for audit directory.
        tracker_dir: Override for experiment tracker directory.
        expected_parameters_hash: Parameters hash the human reviewed (P0-3).
            **Mandatory for PROMOTE** (P0-4).  For KEEP_SHADOW/RETIRE,
            verified when provided.
        lock_dir: Override directory for the lock file.
        paired_eval_path: Path to canonical paired-eval-latest.json (P0-5).
            When provided, the executor verifies the evidence artifact
            is still authoritative and the deterministic gate still
            returns READY_FOR_HUMAN_REVIEW.

    Returns:
        PromotionExecutionResult with decision record and paths.

    Raises:
        PromotionError: if any safety check fails.
    """
    effective_audit_dir = audit_dir or AUDIT_DIR

    # P0-4: PROMOTE requires expected_parameters_hash
    if action is HumanAction.PROMOTE and expected_parameters_hash is None:
        raise PromotionError(
            "reviewed parameters hash is required for PROMOTE; "
            "use --parameters-hash with the value from the review bundle"
        )

    # P0-1: PROMOTE requires paired_eval_path (authoritative evidence)
    if action is HumanAction.PROMOTE and paired_eval_path is None:
        raise PromotionError(
            "paired-eval-path is required for PROMOTE; "
            "provide the canonical paired-eval-latest.json path"
        )

    # ── P0-3: Acquire shared lifecycle lock ─────────────────────────
    lock_fd = acquire_lifecycle_lock(lock_dir)
    try:
        # P0-4: Recover pending journals INSIDE the lifecycle lock
        recover_pending_promotions(effective_audit_dir, tracker_dir)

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
            config_text=None,  # R7 P0-3: always read from disk
            expected_parameters_hash=expected_parameters_hash,
            paired_eval_path=paired_eval_path,
        )
    finally:
        release_lifecycle_lock(lock_fd)


def _execute_promotion_with_in_memory_config(
    action: HumanAction,
    *,
    db_path: str | Path,
    config_path: str | Path,
    experiment_id: str,
    expected_evidence_hash: str,
    actor: str,
    config_text: str,
    rationale: str | None = None,
    audit_dir: Path | None = None,
    tracker_dir: Path | None = None,
    expected_parameters_hash: str | None = None,
    lock_dir: Path | None = None,
    paired_eval_path: str | Path | None = None,
) -> PromotionExecutionResult:
    """Test-only helper: execute promotion with in-memory config.

    This private helper accepts config_text to avoid file I/O during
    unit tests. Production callers MUST use execute_promotion_action()
    which always reads and writes canonical config.toml.

    R7 P0-3: This function is private (underscore prefix) and test-only.
    All existing tests using config_text= should use this wrapper.

    Raises:
        PromotionError: if any safety check fails.
    """
    effective_audit_dir = audit_dir or AUDIT_DIR

    # P0-4: PROMOTE requires expected_parameters_hash
    if action is HumanAction.PROMOTE and expected_parameters_hash is None:
        raise PromotionError(
            "reviewed parameters hash is required for PROMOTE; "
            "use --parameters-hash with the value from the review bundle"
        )

    # P0-1: PROMOTE requires paired_eval_path (authoritative evidence)
    if action is HumanAction.PROMOTE and paired_eval_path is None:
        raise PromotionError(
            "paired-eval-path is required for PROMOTE; "
            "provide the canonical paired-eval-latest.json path"
        )

    # ── P0-3: Acquire shared lifecycle lock ─────────────────────────
    lock_fd = acquire_lifecycle_lock(lock_dir)
    try:
        # P0-4: Recover pending journals INSIDE the lifecycle lock
        recover_pending_promotions(effective_audit_dir, tracker_dir)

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
            config_text=config_text,  # Test-only: use in-memory config
            expected_parameters_hash=expected_parameters_hash,
            paired_eval_path=paired_eval_path,
        )
    finally:
        release_lifecycle_lock(lock_fd)


# ── P0-5: Authoritative evidence verification ─────────────────────


def _run_fresh_canonical_evaluation(
    db_path: str | Path,
    config_path: str | Path,
    strategy_key: str,
    baseline_version: str,
    candidate_version: str,
) -> dict:
    """Run the full canonical pipeline against current DB/config.

    Uses the shared canonical report producer (R7 P0-1) so the freshness
    check and the human-review pipeline produce identical reports.

    This is the authoritative freshness check: it uses the same pipeline
    that produced the reviewed report, so any DB/config drift is detected.
    """
    from trader.paired_evaluator import produce_canonical_paired_report  # noqa: E402

    return produce_canonical_paired_report(
        db_path,
        config_path,
        strategy_key,
        baseline_version,
        candidate_version,
    )


def _verify_authoritative_evidence(
    *,
    paired_eval_path: str | Path,
    experiment: ExperimentRecord,
    expected_evidence_hash: str,
    db_path: str | Path,
    config_path: str | Path,
) -> None:
    """Verify the current #40 paired-eval state is still authoritative.

    R6 P0: The executor must not rely on a caller-supplied snapshot.
    It re-runs the canonical #40 evaluation against the **current** DB
    to produce a fresh paired-eval result, then compares its normalized
    hash to ``expected_evidence_hash`` and requires the current gate
    outcome to remain ``READY_FOR_HUMAN_REVIEW``.

    Verifies:

    1. The canonical paired-eval artifact on disk matches the
       reviewed snapshot (hash comparison).
    2. A fresh evaluation against current DB produces the same
       normalized evidence hash.
    3. The fresh gate outcome is still ``READY_FOR_HUMAN_REVIEW``.

    Raises:
        PromotionError: if any check fails.
    """
    from scripts.sync_experiment_report import (
        _build_tracker_evaluation,
        _compute_evidence_hash as _compute_normalized_evidence_hash,
    )
    from trader.experiment_tracker import sample_tier

    # ── 1. Verify the on-disk artifact matches reviewed snapshot ──
    path = Path(paired_eval_path)
    if not path.exists():
        raise PromotionError(
            f"paired-eval artifact not found: {path}"
        )
    try:
        raw_report = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise PromotionError(
            f"cannot read paired-eval artifact: {exc}"
        ) from exc

    gate = raw_report.get("promotion_gate", {})
    bundle = raw_report.get("evidence_bundle", {})
    paired_metrics = bundle.get("paired_metrics", {})

    # Identity checks
    sk = (
        paired_metrics.get("strategy_key")
        or gate.get("paired_evaluation", {}).get("strategy_key")
    )
    bv = bundle.get("baseline_strategy_version")
    cv = bundle.get("candidate_strategy_version")
    if sk != experiment.strategy_key:
        raise PromotionError(
            f"paired-eval strategy_key mismatch: expected "
            f"{experiment.strategy_key}, got {sk}"
        )
    if bv != experiment.base_version:
        raise PromotionError(
            f"paired-eval baseline_version mismatch: expected "
            f"{experiment.base_version}, got {bv}"
        )
    if cv != experiment.shadow_version:
        raise PromotionError(
            f"paired-eval candidate_version mismatch: expected "
            f"{experiment.shadow_version}, got {cv}"
        )

    # Normalize and compare hash
    gate_outcome_disk = gate.get("outcome", "HOLD")
    pair_count_disk = int(
        gate.get("paired_evaluation", {}).get("pair_count", 0)
        or bundle.get("pair_count", 0)
    )
    tier_disk = sample_tier(pair_count_disk)
    normalized_disk = _build_tracker_evaluation(
        gate_outcome_disk, pair_count_disk, tier_disk,
        paired_metrics, gate, bundle,
    )
    disk_hash = _compute_normalized_evidence_hash(normalized_disk)
    if disk_hash != expected_evidence_hash:
        raise PromotionError(
            f"paired-eval evidence hash mismatch: expected "
            f"{expected_evidence_hash[:16]}… but on-disk artifact yields "
            f"{disk_hash[:16]}…. "
            f"Evidence changed since human review."
        )

    # ── 2. Re-evaluate against current DB (R6 P0: freshness) ──
    fresh_report = _run_fresh_canonical_evaluation(
        db_path,
        config_path,
        experiment.strategy_key,
        experiment.base_version,
        experiment.shadow_version,
    )

    fresh_bundle_dict = fresh_report["evidence_bundle"]
    fresh_gate_dict = fresh_report["promotion_gate"]
    fresh_paired_metrics = fresh_bundle_dict.get("paired_metrics", {})

    fresh_gate_outcome = fresh_gate_dict.get("outcome", "HOLD")
    fresh_pair_count = int(
        fresh_gate_dict.get("paired_evaluation", {}).get("pair_count", 0)
        or fresh_bundle_dict.get("pair_count", 0)
    )
    fresh_tier = sample_tier(fresh_pair_count)

    normalized_fresh = _build_tracker_evaluation(
        fresh_gate_outcome, fresh_pair_count, fresh_tier,
        fresh_paired_metrics, fresh_gate_dict, fresh_bundle_dict,
    )
    fresh_hash = _compute_normalized_evidence_hash(normalized_fresh)

    if fresh_hash != expected_evidence_hash:
        raise PromotionError(
            f"current DB evidence hash mismatch: reviewed snapshot yields "
            f"{expected_evidence_hash[:16]}… but fresh evaluation yields "
            f"{fresh_hash[:16]}…. "
            f"Authoritative evidence changed since human review — "
            f"PROMOTE denied. Re-run evaluation and obtain new approval."
        )

    # ── 3. Gate must still be READY ──
    if fresh_gate_outcome != "READY_FOR_HUMAN_REVIEW":
        raise PromotionError(
            f"current promotion gate outcome is {fresh_gate_outcome}, "
            f"not READY_FOR_HUMAN_REVIEW. "
            f"Gate regressed since human review — PROMOTE denied."
        )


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
    paired_eval_path: str | Path | None = None,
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

    # ── Compute parameters_hash for audit binding (P0-3/P0-4) ─────
    parameters_hash = _get_candidate_parameters_hash(
        config, experiment.strategy_key, experiment.shadow_version
    )

    # ── P0-3/P0-4: Verify parameters_hash against expected ────────
    if expected_parameters_hash is not None:
        if parameters_hash != expected_parameters_hash:
            raise PromotionError(
                f"parameters hash mismatch: expected "
                f"{expected_parameters_hash[:16]}… but current is "
                f"{parameters_hash[:16]}…. "
                f"Candidate definition changed since human review."
            )

    # ── P1: Capture DB watermark + RB manifest BEFORE fresh eval ──
    # R9 P0: The first fingerprint sample must occur before the fresh
    # canonical evaluation reads DB/RB state, so that any change between
    # the evaluator's read and the first sample is detected.
    pre_eval_watermark_conn = sqlite3.connect(Path(db_path))
    pre_eval_watermark_conn.row_factory = sqlite3.Row
    try:
        fresh_watermark = _get_db_evidence_watermark(pre_eval_watermark_conn)
    finally:
        pre_eval_watermark_conn.close()

    from trader.evolution_evidence import _collect_research_bench
    fresh_rb_manifest = _compute_rb_manifest(_collect_research_bench())

    # ── P0-5: Verify authoritative evidence ──────────────────────
    if paired_eval_path is not None:
        _verify_authoritative_evidence(
            paired_eval_path=paired_eval_path,
            experiment=experiment,
            expected_evidence_hash=expected_evidence_hash,
            db_path=db_path,
            config_path=config_path,
        )

    # R9 P0: Post-eval re-sample — detect changes during fresh evaluation
    post_eval_watermark_conn = sqlite3.connect(Path(db_path))
    post_eval_watermark_conn.row_factory = sqlite3.Row
    try:
        post_eval_watermark = _get_db_evidence_watermark(post_eval_watermark_conn)
    finally:
        post_eval_watermark_conn.close()
    post_eval_rb_manifest = _compute_rb_manifest(_collect_research_bench())

    if post_eval_watermark != fresh_watermark:
        raise PromotionError(
            f"DB evidence changed during fresh canonical evaluation "
            f"(pre-eval watermark != post-eval watermark). "
            f"PROMOTE denied — evidence snapshot is inconsistent."
        )
    if post_eval_rb_manifest != fresh_rb_manifest:
        raise PromotionError(
            f"ResearchBench filesystem changed during fresh canonical "
            f"evaluation. PROMOTE denied — RB snapshot is inconsistent."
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
        config_path=config_path,
        db_path=db_path,
        audit_dir=audit_dir,
        tracker_dir=tracker_dir,
        rationale=rationale,
        code_revision=_compute_code_revision(
            config, experiment.strategy_key, experiment.shadow_version
        ),
    )
    write_prepared_journal(decision_id, journal_data, audit_dir)

    # ── Connect to DB ────────────────────────────────────────────
    conn = sqlite3.connect(Path(db_path))
    conn.row_factory = sqlite3.Row
    try:
        # Begin transaction: stale-review + lifecycle mutation are atomic
        conn.execute("BEGIN IMMEDIATE")

        # P1: Verify DB hasn't changed since fresh evaluation
        current_watermark = _get_db_evidence_watermark(conn)
        if current_watermark != fresh_watermark:
            conn.execute("ROLLBACK")
            raise PromotionError(
                f"DB evidence changed between fresh evaluation and "
                f"lifecycle commit (watermark mismatch). "
                f"This indicates a concurrent write occurred. "
                f"PROMOTE denied to ensure evidence freshness."
            )

        # P1: Verify ResearchBench filesystem hasn't changed either
        from trader.evolution_evidence import _collect_research_bench
        rb_now = _collect_research_bench()
        rb_fingerprint_now = _compute_rb_manifest(rb_now)
        if rb_fingerprint_now != fresh_rb_manifest:
            conn.execute("ROLLBACK")
            raise PromotionError(
                f"ResearchBench filesystem changed between fresh "
                f"evaluation and lifecycle commit. "
                f"PROMOTE denied to ensure RB evidence freshness."
            )

        # Stale-review validation inside transaction (closes TOCTOU window)
        before_snapshot = _validate_stale_review(
            conn,
            experiment,
            config,
            expected_evidence_hash,
            action,
            expected_parameters_hash=expected_parameters_hash,
        )

        # Update journal with before_snapshot for recovery (P0-1)
        journal_data["before_snapshot"] = before_snapshot["before"]
        write_prepared_journal(decision_id, journal_data, audit_dir)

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
