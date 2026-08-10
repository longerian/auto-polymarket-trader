from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


@dataclass(frozen=True)
class CandidateRegressionCase:
    id: str
    fingerprint: str
    source_hash: str
    source_case_id: str
    category: str
    workflow_id: str | None
    failure_check: str
    evidence_message: str
    observed_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "id": self.id,
            "tier": "candidate",
            "status": "needs_review",
            "fingerprint": self.fingerprint,
            "source": {
                "type": "eval_failure",
                "case_id": self.source_case_id,
                "category": self.category,
                "workflow_id": self.workflow_id,
                "source_hash": self.source_hash,
                "observed_at": self.observed_at,
            },
            "failure": {
                "check": self.failure_check,
                "message": self.evidence_message,
            },
            "proposed_expectation": {
                "check": self.failure_check,
                "should_pass": True,
                "review_required": True,
            },
            "governance": {
                "may_auto_promote_to_gold": False,
                "may_modify_live_state": False,
            },
        }


def load_report(path: str | Path) -> dict[str, Any]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("eval report must be a JSON object")
    return raw


def mine_failed_eval_candidates(
    report: dict[str, Any], *, observed_at: str | None = None
) -> tuple[CandidateRegressionCase, ...]:
    cases = report.get("cases")
    if not isinstance(cases, list):
        raise ValueError("eval report must contain a cases list")
    timestamp = observed_at or datetime.now(timezone.utc).isoformat()
    output: list[CandidateRegressionCase] = []
    for case in cases:
        if not isinstance(case, dict) or bool(case.get("passed")):
            continue
        case_id = str(case.get("case_id", "unknown"))
        category = str(case.get("category", "unknown"))
        workflow_id = _workflow_id(case_id)
        checks = case.get("checks")
        if not isinstance(checks, list):
            continue
        source_hash = _sha256(case)
        for check in checks:
            if not isinstance(check, dict):
                continue
            if bool(check.get("passed")):
                continue
            if check.get("required") is False:
                continue
            check_name = str(check.get("name", "unknown"))
            message = str(check.get("message", ""))
            identity = {
                "source_case_id": case_id,
                "category": category,
                "workflow_id": workflow_id,
                "failure_check": check_name,
                "source_hash": source_hash,
            }
            fingerprint = _sha256(identity)
            output.append(
                CandidateRegressionCase(
                    id=f"candidate-{fingerprint[:16]}",
                    fingerprint=fingerprint,
                    source_hash=source_hash,
                    source_case_id=case_id,
                    category=category,
                    workflow_id=workflow_id,
                    failure_check=check_name,
                    evidence_message=message,
                    observed_at=timestamp,
                )
            )
    return tuple(output)


def persist_candidates(
    candidates: Iterable[CandidateRegressionCase], out_dir: str | Path
) -> dict[str, Any]:
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []
    for candidate in candidates:
        path = root / f"{candidate.fingerprint}.json"
        payload = candidate.to_dict()
        if path.exists():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if (
                not isinstance(existing, dict)
                or existing.get("fingerprint") != candidate.fingerprint
            ):
                raise ValueError(f"candidate collision at {path}")
            skipped.append(str(path))
            continue
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        created.append(str(path))
    return {"created": created, "skipped_existing": skipped}


def candidate_preview(
    candidates: Iterable[CandidateRegressionCase],
) -> list[dict[str, Any]]:
    return [candidate.to_dict() for candidate in candidates]


def _workflow_id(case_id: str) -> str | None:
    prefix = "production:"
    return case_id[len(prefix) :] if case_id.startswith(prefix) else None


def _sha256(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
