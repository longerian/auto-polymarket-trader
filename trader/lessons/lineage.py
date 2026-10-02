"""Intervention lineage: Lesson → Proposal → Experiment → Outcome
(追加裁定 §3 / §5).

This store is deliberately SEPARATE from the lesson event log: the
lesson registry records *experience truth* (#215 lesson validation),
while this module records *intervention effectiveness* (experiment +
#135 promotion evaluation). The two gates answer different questions
(追加裁定 §1):

- 经验真实性 (#215): does the lesson itself have data support?
- intervention 有效性 (experiment + #135): does a strategy change
  built on the lesson actually beat the baseline?

A SUPPORTED lesson NEVER modifies live parameters through this
store; it only earns "may be cited as proposal evidence" eligibility.
Actual strategy changes still flow through proposal → budget
validator → shadow → paired forward evaluation → statistical
promotion gate → human approval.

Negative-outcome discipline (追加裁定 §5): when an experiment built
on a supported lesson fails, the lesson is NOT auto-refuted (the
intervention may simply have been wrong). The failure is recorded as
independent negative intervention evidence, linked to lesson +
proposal, and is queryable so the same/near-same intervention is not
endlessly re-explored. Only new validation evidence targeting the
lesson hypothesis itself can change ``support_status``.

Persistence: append-only, hash-chained JSONL under the registry root
(``lineage.jsonl``), mirroring the lesson event-log discipline.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

LINEAGE_FILE = "lineage.jsonl"

OUTCOMES = frozenset({"promoted", "rejected", "inconclusive"})


class LineageError(RuntimeError):
    """Raised on lineage contract violations (fail-closed)."""


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _record_hash(record: dict[str, Any]) -> str:
    payload = {k: record[k] for k in sorted(record) if k != "record_hash"}
    return "sha256:" + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def _validate_ref_shape(ref: dict[str, Any]) -> None:
    """Issue #353: a citation ref is either *validated* (the #215
    canonical shape: lesson_id + validation_id + validation_hash,
    dereferenceable against the lesson registry) or *observational*
    (citation_kind="observational": lesson_id + source + source_hash,
    pointing at a human-reviewed observational record, e.g. the
    numbered entries in memory/patterns/lessons-learned.md).

    Observational citations exist ONLY so already-run experiments can
    record what their hypothesis actually relied on (backfill truth,
    #353); they are NOT produced by the submission firewall —
    submit_proposal.py still requires validated typed refs and the
    budget validator still fail-closes on anything the #215 registry
    cannot dereference.
    """
    if ref.get("citation_kind", "validated") == "observational":
        required = {"lesson_id", "source", "source_hash"}
    else:
        required = {"lesson_id", "validation_id", "validation_hash"}
    if not required <= set(ref):
        raise LineageError(f"incomplete lesson ref {ref!r}")


class LineageStore:
    """Append-only Lesson→Proposal→Experiment→Outcome lineage."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.path = self.root / LINEAGE_FILE

    def _load(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        prev_hash = None
        for lineno, line in enumerate(
            self.path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise LineageError(f"line {lineno}: unparseable record") from exc
            if record.get("record_hash") != _record_hash(record):
                raise LineageError(f"line {lineno}: record hash mismatch")
            if prev_hash is not None and record.get("prev_record_hash") != prev_hash:
                raise LineageError(f"line {lineno}: hash chain broken")
            prev_hash = record["record_hash"]
            records.append(record)
        return records

    def _append(self, record: dict[str, Any]) -> dict[str, Any]:
        records = self._load()
        record = dict(record)
        record["prev_record_hash"] = records[-1]["record_hash"] if records else None
        record["record_hash"] = _record_hash(record)
        self.root.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(_canonical(record) + "\n")
        return record

    # -- Lesson L → supports → Proposal P --------------------------------

    def record_proposal(
        self,
        proposal_id: str,
        *,
        lesson_refs: list[dict[str, str]],
        at: str,
    ) -> dict[str, Any]:
        """Record that a (budget-validated) proposal cites lessons.

        Fail-closed: this method MUST only be called for a proposal
        whose typed lesson refs already passed the deterministic
        budget-validator dereference. The refs are frozen into the
        lineage so later validation changes cannot retroactively
        rewrite which evidence the proposal relied on.

        P1-2 (final review): idempotent on retry — replaying the same
        submission (same proposal_id + same frozen refs) never emits
        a duplicate event.
        """
        if not proposal_id or not lesson_refs:
            raise LineageError("proposal_id and lesson_refs are required")
        for ref in lesson_refs:
            _validate_ref_shape(ref)
        for record in self._load():
            if (
                record["record_type"] == "proposal_cited_lessons"
                and record["proposal_id"] == proposal_id
            ):
                if record["lesson_refs"] == [dict(r) for r in lesson_refs]:
                    return record
                raise LineageError(
                    f"proposal {proposal_id!r} already cited different "
                    "lesson refs (append-only: citations are immutable)"
                )
        return self._append(
            {
                "record_type": "proposal_cited_lessons",
                "proposal_id": proposal_id,
                "lesson_refs": [dict(ref) for ref in lesson_refs],
                "at": at,
            }
        )

    def record_budget_rejection(
        self,
        proposal_id: str,
        *,
        reason: str,
        at: str,
    ) -> dict[str, Any]:
        """Record a proposal rejected by the deterministic budget gate.

        Kept separate from cited-lesson records so the funnel can
        distinguish generated vs valid proposals; a rejected proposal
        never enters the experiment chain.

        Idempotent on retry: the same (proposal_id, reason) rejection
        is recorded exactly once.
        """
        for record in self._load():
            if (
                record["record_type"] == "proposal_budget_rejected"
                and record["proposal_id"] == proposal_id
                and record["reason"] == reason
            ):
                return record
        return self._append(
            {
                "record_type": "proposal_budget_rejected",
                "proposal_id": proposal_id,
                "reason": reason,
                "at": at,
            }
        )

    # -- Proposal P → creates → Experiment E ------------------------------

    def record_experiment(
        self,
        proposal_id: str,
        *,
        experiment_id: str,
        at: str,
    ) -> dict[str, Any]:
        existing = next(
            (
                r for r in self._load()
                if r["record_type"] == "experiment_created"
                and r["experiment_id"] == experiment_id
            ),
            None,
        )
        if existing is not None:
            if existing["proposal_id"] != proposal_id:
                raise LineageError(
                    f"experiment {experiment_id!r} already descends from "
                    f"a different proposal (immutable lineage)"
                )
            # P1-2 (final review): idempotent retry (replay of the same
            # experiment creation never duplicates the event).
            return existing
        records = self._load()
        if not any(
            r["record_type"] == "proposal_cited_lessons"
            and r["proposal_id"] == proposal_id
            for r in records
        ):
            raise LineageError(
                f"proposal {proposal_id!r} has no cited-lessons record; "
                "an experiment can only descend from a budget-validated "
                "proposal (fail-closed)"
            )
        return self._append(
            {
                "record_type": "experiment_created",
                "proposal_id": proposal_id,
                "experiment_id": experiment_id,
                "at": at,
            }
        )

    # -- Experiment E → outcome -------------------------------------------

    def record_outcome(
        self,
        experiment_id: str,
        *,
        outcome: str,
        statistically_positive: bool,
        evidence: dict[str, Any] | None = None,
        at: str,
    ) -> dict[str, Any]:
        """Record the terminal outcome of an experiment.

        ``outcome`` ∈ {promoted, rejected, inconclusive}. A
        non-positive outcome is stored as NEGATIVE INTERVENTION
        evidence (追加裁定 §5): it is linked to every lesson the
        proposal cited, is permanently queryable, and NEVER changes
        the lesson's ``support_status`` — lesson truth and
        intervention effectiveness are orthogonal.
        """
        if outcome not in OUTCOMES:
            raise LineageError(f"unknown outcome {outcome!r}")
        records = self._load()
        exp = next(
            (
                r for r in records
                if r["record_type"] == "experiment_created"
                and r["experiment_id"] == experiment_id
            ),
            None,
        )
        if exp is None:
            raise LineageError(f"experiment {experiment_id!r} not found (fail-closed)")
        if any(
            r["record_type"] == "experiment_outcome"
            and r["experiment_id"] == experiment_id
            for r in records
        ):
            prior = next(
                r for r in records
                if r["record_type"] == "experiment_outcome"
                and r["experiment_id"] == experiment_id
            )
            # P1-2 (final review): retry with the IDENTICAL terminal
            # outcome is an idempotent no-op; a DIFFERENT outcome on
            # an already-recorded experiment remains fail-closed.
            if (
                prior["outcome"] == outcome
                and prior["statistically_positive"]
                == bool(statistically_positive)
            ):
                return prior
            raise LineageError(
                f"experiment {experiment_id!r} already has an outcome "
                "(append-only: outcomes are immutable)"
            )
        proposal_id = exp["proposal_id"]
        # collect refs from ALL citation records of this proposal
        refs: list[dict[str, str]] = []
        for r in records:
            if (
                r["record_type"] == "proposal_cited_lessons"
                and r["proposal_id"] == proposal_id
            ):
                refs.extend(r["lesson_refs"])
        return self._append(
            {
                "record_type": "experiment_outcome",
                "experiment_id": experiment_id,
                "proposal_id": proposal_id,
                "outcome": outcome,
                "statistically_positive": bool(statistically_positive),
                "lesson_refs": refs,
                "evidence": dict(evidence or {}),
                "at": at,
            }
        )

    # -- queries -----------------------------------------------------------

    def all_records(self) -> list[dict[str, Any]]:
        return self._load()

    def lineage_for_lesson(self, lesson_id: str) -> dict[str, Any]:
        """Full lineage: which proposals/experiments/outcomes cite this lesson."""
        records = self._load()
        proposals: dict[str, dict[str, Any]] = {}
        experiments: dict[str, dict[str, Any]] = {}
        ref_seen: set[tuple[str, str, str]] = set()
        for record in records:
            rt = record["record_type"]
            if rt == "proposal_cited_lessons":
                for ref in record["lesson_refs"]:
                    if ref["lesson_id"] == lesson_id:
                        ref_seen.add(
                            (record["proposal_id"],
                             ref.get("validation_id", ref.get("source", "")),
                             ref.get("validation_hash", ref.get("source_hash", "")))
                        )
                        proposals.setdefault(
                            record["proposal_id"],
                            {"proposal_id": record["proposal_id"],
                             "validated_refs": [], "experiments": []},
                        )["validated_refs"].append(ref)
            elif rt == "experiment_created":
                if record["proposal_id"] in proposals:
                    entry = {
                        "experiment_id": record["experiment_id"],
                        "outcome": None,
                        "statistically_positive": None,
                        "evidence": None,
                    }
                    experiments[record["experiment_id"]] = entry
                    proposals[record["proposal_id"]]["experiments"].append(entry)
            elif rt == "experiment_outcome":
                entry = experiments.get(record["experiment_id"])
                if entry is not None:
                    entry["outcome"] = record["outcome"]
                    entry["statistically_positive"] = record["statistically_positive"]
                    entry["evidence"] = record.get("evidence")
        return {
            "lesson_id": lesson_id,
            "cited_by_proposals": sorted(proposals.values(),
                                         key=lambda p: p["proposal_id"]),
            # P3-5 (PR #355 review): the field NAME says "validated" but the
            # count INCLUDES observational (backfill) refs — every distinct
            # (proposal, source, source_hash) triple counts too. Kept as-is
            # for production-consumer compatibility; do not rely on this
            # being registry-validated citations only.
            "distinct_validated_refs": len(ref_seen),
        }

    def negative_interventions(
        self, lesson_id: str | None = None
    ) -> list[dict[str, Any]]:
        """All negative intervention outcomes (追加裁定 §5).

        Returned in append order; optionally filtered to one lesson.
        Proposal generation consults this so a failed intervention is
        visible (and not endlessly re-explored) while the lesson
        itself keeps its own support status.
        """
        out: list[dict[str, Any]] = []
        for record in self._load():
            if record["record_type"] != "experiment_outcome":
                continue
            if record["statistically_positive"] or record["outcome"] == "promoted":
                continue
            for ref in record["lesson_refs"]:
                if lesson_id is None or ref["lesson_id"] == lesson_id:
                    out.append(
                        {
                            "lesson_id": ref["lesson_id"],
                            # P3-6 (PR #355 review): validation_id is None
                            # for observational (backfill) citations — they
                            # cite a human-reviewed source section (source
                            # + source_hash), not a #215 validation.
                            # Downstream consumers must tolerate None.
                            "validation_id": ref.get("validation_id"),
                            "citation_kind": ref.get(
                                "citation_kind", "validated"
                            ),
                            "proposal_id": record["proposal_id"],
                            "experiment_id": record["experiment_id"],
                            "outcome": record["outcome"],
                            "statistically_positive": record[
                                "statistically_positive"
                            ],
                            "evidence": record.get("evidence"),
                            "recorded_at": record["at"],
                        }
                    )
                    break
        return out
