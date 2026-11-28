"""Read-only projections of evolution experiments, eval reports and the
lesson registry (Issue #556 module 4 + module 5).

All sources live under data/:

- data/evolution/experiments/tracker/*.json - experiment lifecycle state
- data/evolution/receipts/*.json - experiment receipts (parameters, status)
- data/evolution/proposals/*.json - evolution proposals (kept for context)
- data/eval-reports/*.json - eval report cards (pass_rate, cases)
- data/lesson-registry/lessons.json - lesson registry with hypothesis params
- config.toml - strategy parameter snapshot (single source of truth)

Everything is parsed defensively: missing files, malformed JSON or partial
records degrade to skipped entries in the view instead of failing the
endpoint. No file is ever written.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ExperimentRow:
    experiment_id: str
    proposal_id: str | None
    status: str
    created_at: str | None
    closed_at: str | None
    base_version: str | None
    shadow_version: str | None
    summary: str
    conclusion: str | None
    parameter_diff: dict[str, dict[str, str]]
    resolved_parameters: dict[str, str]
    checks: dict[str, bool]


@dataclass(frozen=True)
class ExperimentPage:
    experiments: tuple[ExperimentRow, ...]
    proposals: tuple[dict[str, Any], ...]
    skipped_sources: tuple[str, ...]


@dataclass(frozen=True)
class EvalReportCard:
    report_id: str
    passed: bool | None
    pass_rate: float | None
    case_count: int
    failed_case_count: int
    # P2 fix: trajectory reports use a different schema (trace_count /
    # supported_count / unsupported_count, no per-case 'cases' array), so
    # keep those fields for the frontend to render honestly instead of a
    # misleading "0 cases, all failed" card.
    trace_count: int | None = None
    supported_count: int | None = None
    unsupported_count: int | None = None


@dataclass(frozen=True)
class FailedCaseSummary:
    case_id: str
    category: str | None
    reason: str | None


@dataclass(frozen=True)
class EvalPage:
    reports: tuple[EvalReportCard, ...]
    production_failed_cases: tuple[FailedCaseSummary, ...]
    production_report_id: str | None
    skipped_sources: tuple[str, ...]


@dataclass(frozen=True)
class LessonRow:
    lesson_id: str
    statement: str
    lesson_type: str | None
    origin: str | None
    metric: str | None
    direction: str | None
    min_effect: float | None
    n_min: int | None
    population_league: str | None
    probability_bucket: tuple[float, ...] | None
    revalidate_every_days: int | None
    fingerprint: str | None
    freshness_status: str | None
    created_at: str | None
    expired: bool
    last_validation_gate: str | None
    last_validation_at: str | None
    inconclusive_attempt_streak: int | None
    next_retry_at: str | None
    usable_as_evolution_evidence: bool | None


@dataclass(frozen=True)
class LessonsPage:
    lessons: tuple[LessonRow, ...]
    total: int
    event_count: int
    event_malformed_count: int
    validations: tuple[dict[str, Any], ...]
    snapshot_keys: tuple[str, ...]
    parameter_snapshot: dict[str, str]
    snapshot_source: str
    snapshot_note: str


_MAX_JSON_BYTES = 8 * 1024 * 1024
_EVAL_REPORT_FILES = (
    "baseline-1.1.1.json",
    "candidate-1.3.0.json",
    "candidate-1.4.0.json",
    "production-latest.json",
    "trajectory-latest.json",
)
_PARAM_SNAPSHOT_KEYS = (
    "per_match_fraction",
    "per_match_cap_usd",
    "daily_fraction",
    "daily_cap_usd",
    "unresolved_fraction",
    "unresolved_cap_usd",
    "paper_trading",
    "strategy_mode",
    "active_strategy_key",
    "minimum_top_probability",
    "minimum_top_gap",
    "max_loss_fraction",
    "minimum_evidence_sources",
    "standard_risk_multiplier",
    "strong_risk_multiplier",
    "strong_top_probability",
    "strong_top_gap",
)


def _load_json(path: Path) -> dict[str, Any] | list[Any] | None:
    """Parse a JSON document defensively; return None on any failure."""
    try:
        if not path.is_file() or path.stat().st_size > _MAX_JSON_BYTES:
            return None
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _optional_str(value: Any) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _optional_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _summarize(text: str | None, limit: int = 160) -> str:
    if not text:
        return ""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1] + "…"


def _experiment_status(tracker: dict[str, Any], receipt: dict[str, Any]) -> str:
    # Semantic note (P1 fix): the tracker's closed_at is the authoritative
    # retirement signal and intentionally overrides whatever status the
    # receipt still carries (receipts keep their creation-time status such
    # as 'active_shadow' even after retirement). Only an open experiment
    # defers to the receipt status.
    closed_at = _optional_str(tracker.get("closed_at"))
    if closed_at:
        return "retired"
    receipt_status = _optional_str(receipt.get("status"))
    if receipt_status:
        return receipt_status
    return "active"


def _shadow_version(receipt: dict[str, Any]) -> str | None:
    shadow = _as_dict(receipt.get("shadow_strategy"))
    return _optional_str(shadow.get("version"))


def _base_version(tracker: dict[str, Any], receipt: dict[str, Any]) -> str | None:
    version = _optional_str(tracker.get("base_version"))
    if version:
        return version
    base = _as_dict(receipt.get("base_strategy"))
    return _optional_str(base.get("version"))


def _experiment_row(
    experiment_id: str,
    tracker: dict[str, Any],
    receipt: dict[str, Any],
    proposal_id: str | None,
) -> ExperimentRow:
    diff_raw = _as_dict(receipt.get("parameter_diff"))
    parameter_diff = {
        str(key): {
            "from": str(_as_dict(value).get("from", "")),
            "to": str(_as_dict(value).get("to", "")),
        }
        for key, value in diff_raw.items()
        if isinstance(value, dict)
    }
    resolved_raw = _as_dict(receipt.get("resolved_parameters"))
    resolved_parameters = {
        str(key): str(value) for key, value in resolved_raw.items()
    }
    last_eval = _as_dict(tracker.get("last_evaluation"))
    checks = {
        str(key): bool(value)
        for key, value in _as_dict(last_eval.get("checks")).items()
    }
    created_at = _optional_str(tracker.get("created_at")) or _optional_str(
        receipt.get("created_at")
    )
    hypothesis = _optional_str(tracker.get("hypothesis"))
    falsification = _optional_str(tracker.get("falsification"))
    parts = []
    if hypothesis:
        parts.append(f"假设：{_summarize(hypothesis, 120)}")
    if falsification:
        parts.append(f"证伪条件：{_summarize(falsification, 60)}")
    if not parts:
        parts.append("(tracker 未记录假设文本)")
    return ExperimentRow(
        experiment_id=experiment_id,
        proposal_id=proposal_id,
        status=_experiment_status(tracker, receipt),
        created_at=created_at,
        closed_at=_optional_str(tracker.get("closed_at")),
        base_version=_base_version(tracker, receipt),
        shadow_version=_shadow_version(receipt),
        summary=" / ".join(parts),
        conclusion=_optional_str(tracker.get("conclusion")),
        parameter_diff=parameter_diff,
        resolved_parameters=resolved_parameters,
        checks=checks,
    )


def load_experiments(data_root: Path) -> ExperimentPage:
    """Aggregate experiment tracker state + receipts, read-only."""
    evolution = data_root / "evolution"
    tracker_dir = evolution / "experiments" / "tracker"
    receipts_dir = evolution / "receipts"
    proposals_dir = evolution / "proposals"

    skipped: list[str] = []
    receipts_by_fingerprint: dict[str, dict[str, Any]] = {}
    if receipts_dir.is_dir():
        for path in sorted(receipts_dir.glob("*.json")):
            doc = _load_json(path)
            if not isinstance(doc, dict):
                skipped.append(f"malformed receipt: {path.name}")
                continue
            fingerprint = _optional_str(doc.get("fingerprint"))
            if fingerprint:
                receipts_by_fingerprint[fingerprint] = doc

    rows: list[ExperimentRow] = []
    if tracker_dir.is_dir():
        for path in sorted(tracker_dir.glob("*.json")):
            doc = _load_json(path)
            if not isinstance(doc, dict):
                skipped.append(f"malformed tracker: {path.name}")
                continue
            experiment_id = _optional_str(doc.get("experiment_id"))
            if not experiment_id:
                skipped.append(f"tracker missing experiment_id: {path.name}")
                continue
            # P1 fix: receipt 'fingerprint' is the full 64-char sha256, and
            # the tracker carries that same full fingerprint in its
            # 'proposal_fingerprint' field. The legacy 16-char
            # removeprefix('exp-') fallback only matches hand-made
            # fixtures, not real receipts, so prefer the full fingerprint
            # and fall back to the short form for older/fixture data.
            fingerprint = _optional_str(doc.get("proposal_fingerprint")) or (
                experiment_id.removeprefix("exp-")
            )
            receipt = receipts_by_fingerprint.get(fingerprint, {})
            if not receipt and fingerprint not in receipts_by_fingerprint:
                skipped.append(f"no receipt for experiment: {experiment_id}")
            proposal_id = _optional_str(doc.get("proposal_id")) or _optional_str(
                receipt.get("proposal_id")
            )
            rows.append(_experiment_row(experiment_id, doc, receipt, proposal_id))
    else:
        skipped.append(f"experiments tracker dir not found: {tracker_dir}")

    proposals: list[dict[str, Any]] = []
    if proposals_dir.is_dir():
        for path in sorted(proposals_dir.glob("*.json")):
            doc = _load_json(path)
            if not isinstance(doc, dict):
                skipped.append(f"malformed proposal: {path.name}")
                continue
            proposals.append(
                {
                    "proposal_id": _optional_str(doc.get("proposal_id"))
                    or path.stem,
                    "created_at": _optional_str(doc.get("created_at")),
                    "status": _optional_str(doc.get("status")),
                    "title": _summarize(
                        _optional_str(doc.get("title"))
                        or _optional_str(doc.get("summary"))
                        or _optional_str(doc.get("hypothesis")),
                        120,
                    ),
                }
            )

    rows.sort(
        key=lambda row: (row.created_at or ""),
        reverse=True,
    )
    return ExperimentPage(
        experiments=tuple(rows),
        proposals=tuple(proposals),
        skipped_sources=tuple(skipped),
    )


def _eval_card(report_id: str, doc: dict[str, Any]) -> EvalReportCard:
    pass_rate = _optional_number(doc.get("pass_rate"))
    cases = _as_list(doc.get("cases"))
    failed = 0
    for case in cases:
        if isinstance(case, dict) and case.get("passed") is False:
            failed += 1

    def _count(field: str) -> int | None:
        value = doc.get(field)
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    return EvalReportCard(
        report_id=report_id,
        passed=doc.get("passed") if isinstance(doc.get("passed"), bool) else None,
        pass_rate=pass_rate,
        case_count=len(cases),
        failed_case_count=failed,
        trace_count=_count("trace_count"),
        supported_count=_count("supported_count"),
        unsupported_count=_count("unsupported_count"),
    )


def load_eval_reports(data_root: Path) -> EvalPage:
    """Aggregate eval report cards under data/eval-reports (and the legacy
    apol-data-bak location), read-only."""
    roots = [data_root / "eval-reports", data_root / "apol-data-bak" / "eval-reports"]
    existing = [root for root in roots if root.is_dir()]
    if not existing:
        return EvalPage(
            reports=(),
            production_failed_cases=(),
            production_report_id=None,
            skipped_sources=(f"no eval-reports directory under {data_root}",),
        )
    skipped: list[str] = []
    cards: dict[str, EvalReportCard] = {}
    production_doc: dict[str, Any] | None = None
    production_report_id: str | None = None
    # P3 fix: dedupe by report file name (stem), not by full Path. The two
    # roots (data/eval-reports and data/apol-data-bak/eval-reports) are
    # different absolute paths, so a Path-based 'seen' set never matched
    # anything; the report id is the stem, so the first-seen copy of each
    # report name wins (documented "同名取先见者" behavior).
    seen: set[str] = set()
    for root in existing:
        for path in sorted(root.glob("*.json")):
            if path.stem in seen:
                continue
            seen.add(path.stem)
            doc = _load_json(path)
            if not isinstance(doc, dict):
                skipped.append(f"malformed eval report: {path.name}")
                continue
            report_id = path.stem
            cards[report_id] = _eval_card(report_id, doc)
            if report_id == "production-latest":
                production_doc = doc
                production_report_id = report_id
    failed_cases: list[FailedCaseSummary] = []
    if production_doc is not None:
        for case in _as_list(production_doc.get("cases")):
            case_doc = _as_dict(case)
            if case_doc.get("passed") is not False:
                continue
            reason = None
            for check in _as_list(case_doc.get("checks")):
                check_doc = _as_dict(check)
                if check_doc.get("passed") is False and check_doc.get("required"):
                    message = _optional_str(check_doc.get("message"))
                    name = _optional_str(check_doc.get("name"))
                    if name and message:
                        reason = f"{name}: {message}"
                    else:
                        reason = name or message
                    break
            failed_cases.append(
                FailedCaseSummary(
                    case_id=_optional_str(case_doc.get("case_id")) or "(未记录)",
                    category=_optional_str(case_doc.get("category")),
                    reason=_summarize(reason, 200),
                )
            )
    order = {name: index for index, name in enumerate(_EVAL_REPORT_FILES)}
    ordered = sorted(
        cards.values(),
        key=lambda card: (
            order.get(card.report_id, len(order)),
            card.report_id,
        ),
    )
    return EvalPage(
        reports=tuple(ordered),
        production_failed_cases=tuple(failed_cases),
        production_report_id=production_report_id,
        skipped_sources=tuple(skipped),
    )


def _population_league(hypothesis: dict[str, Any]) -> str | None:
    population = _as_dict(hypothesis.get("population"))
    league = _optional_str(population.get("league"))
    peers = [
        str(item) for item in _as_list(population.get("peer_leagues")) if item
    ]
    if league and peers:
        return f"{league}（对照 {'/'.join(peers[:5])}）"
    return league or (f"对照 {'/'.join(peers[:5])}" if peers else None)


def _probability_bucket(hypothesis: dict[str, Any]) -> tuple[float, ...] | None:
    population = _as_dict(hypothesis.get("population"))
    bucket = population.get("probability_bucket")
    if isinstance(bucket, list) and bucket:
        values = [_optional_number(item) for item in bucket]
        if any(value is not None for value in values):
            return tuple(value if value is not None else 0.0 for value in values)
    return None


def _lesson_row(doc: dict[str, Any]) -> LessonRow:
    hypothesis = _as_dict(doc.get("hypothesis"))
    last_validation = _as_dict(doc.get("last_validation"))
    streak = doc.get("inconclusive_attempt_streak")
    return LessonRow(
        lesson_id=_optional_str(doc.get("lesson_id")) or "(未编号)",
        statement=_summarize(_optional_str(doc.get("statement")), 140),
        lesson_type=_optional_str(doc.get("lesson_type")),
        origin=_optional_str(doc.get("origin")),
        metric=_optional_str(hypothesis.get("metric")),
        direction=_optional_str(hypothesis.get("direction")),
        min_effect=_optional_number(hypothesis.get("min_effect")),
        n_min=(
            hypothesis["n_min"]
            if isinstance(hypothesis.get("n_min"), int)
            else None
        ),
        population_league=_population_league(hypothesis),
        probability_bucket=_probability_bucket(hypothesis),
        revalidate_every_days=(
            hypothesis.get("revalidate_every_days")
            if isinstance(hypothesis.get("revalidate_every_days"), int)
            else None
        ),
        fingerprint=_optional_str(doc.get("hypothesis_fingerprint")),
        freshness_status=_optional_str(doc.get("freshness_status")),
        created_at=_optional_str(doc.get("created_at")),
        expired=doc.get("expired") is True,
        last_validation_gate=_optional_str(last_validation.get("gate")),
        last_validation_at=_optional_str(last_validation.get("completed_at")),
        inconclusive_attempt_streak=(
            streak if isinstance(streak, int) else None
        ),
        next_retry_at=_optional_str(doc.get("next_retry_at")),
        usable_as_evolution_evidence=doc.get("usable_as_evolution_evidence")
        if isinstance(doc.get("usable_as_evolution_evidence"), bool)
        else None,
    )


def _load_validations(
    registry: Path, lessons: list[dict[str, Any]]
) -> tuple[dict[str, Any], ...]:
    """Latest validation outcome per lesson from the validations/ tree."""
    validations_dir = registry / "validations"
    # P3 fix: dedupe by lesson_id across directories — top-level L001/
    # and batch groups (v2cal-*) can both hold records for the same lesson,
    # and per-directory 'found' dicts previously let duplicates leak through
    # when the same lesson appeared in more than one directory.
    collected: dict[str, dict[str, Any]] = {}
    if not validations_dir.is_dir():
        return tuple(collected.values())
    lesson_ids = {doc.get("lesson_id") for doc in lessons if isinstance(doc, dict)}
    for path in sorted(validations_dir.glob("*")):
        if not path.is_dir():
            continue
        # Directories are either lesson ids or batch groups (v2cal-*) holding
        # nested per-lesson files; collect the newest JSON per lesson id.
        for json_path in sorted(path.rglob("*.json")):
            doc = _load_json(json_path)
            if not isinstance(doc, dict):
                continue
            lesson_id = _optional_str(doc.get("lesson_id"))
            if not lesson_id or lesson_id not in lesson_ids:
                continue
            completed_at = _optional_str(doc.get("completed_at")) or ""
            latest = collected.get(lesson_id)
            if latest is None or completed_at > latest["completed_at"]:
                collected[lesson_id] = {
                    "lesson_id": lesson_id,
                    "completed_at": completed_at,
                    "gate": _optional_str(doc.get("gate")),
                    "batch_id": _optional_str(doc.get("batch_id")),
                }
    results = sorted(collected.values(), key=lambda item: item["lesson_id"])
    return tuple(results)


@dataclass(frozen=True)
class JsonlCount:
    """P3 fix: event counting now validates each line as JSON. Malformed
    lines are excluded from the event count and surfaced separately so a
    corrupt tail does not silently inflate the total."""

    events: int
    malformed: int


def _count_jsonl(path: Path) -> JsonlCount:
    events = 0
    malformed = 0
    try:
        if not path.is_file() or path.stat().st_size > _MAX_JSON_BYTES:
            return JsonlCount(events=0, malformed=0)
        with path.open("rb") as handle:
            for raw in handle:
                text = raw.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    json.loads(text)
                except ValueError:
                    malformed += 1
                else:
                    events += 1
    except OSError:
        return JsonlCount(events=0, malformed=0)
    return JsonlCount(events=events, malformed=malformed)


def load_parameter_snapshot(repo_root: Path) -> dict[str, str]:
    """Read the strategy parameter snapshot from config.toml (only source)."""
    path = repo_root / "config.toml"
    try:
        raw = path.read_text(encoding="utf-8")
        doc = tomllib.loads(raw)
    except (OSError, ValueError):
        return {}
    flat: dict[str, Any] = {}
    strategy_parameters: dict[str, Any] = {}
    for section, values in doc.items():
        if isinstance(values, dict):
            for key, value in values.items():
                if isinstance(value, (str, int, float, bool)):
                    flat[str(key)] = value
                    flat[f"{section}.{key}"] = value
        elif isinstance(values, list):
            # P2 fix: [[strategies]] is an array of inline tables; the
            # single-level flatten above never reached inside them, which
            # is why 8 of the 17 snapshot keys (minimum_top_probability
            # etc., all strategy parameters) were missing.
            for entry in values:
                if not isinstance(entry, dict):
                    continue
                parameters = entry.get("parameters")
                if not isinstance(parameters, dict):
                    continue
                if entry.get("lifecycle") == "live":
                    strategy_parameters.update(parameters)
        elif isinstance(values, (str, int, float, bool)):
            flat[str(section)] = values
    if strategy_parameters:
        # Late-bind the live strategy parameters so they take precedence
        # over any identically-named top-level key: the active strategy's
        # own table is the authoritative source for those 8 keys.
        flat.update(strategy_parameters)
    snapshot: dict[str, str] = {}
    for key in _PARAM_SNAPSHOT_KEYS:
        value = flat.get(key)
        if value is None:
            continue
        if isinstance(value, bool):
            snapshot[key] = "true" if value else "false"
        else:
            snapshot[key] = str(value)
    return snapshot


def load_lessons(data_root: Path, repo_root: Path) -> LessonsPage:
    """Aggregate the lesson registry + strategy parameter snapshot."""
    registry = data_root / "lesson-registry"
    skipped_note = ""
    lessons_raw: list[dict[str, Any]] = []
    if registry.is_dir():
        doc = _load_json(registry / "lessons.json")
        if isinstance(doc, dict):
            lessons_raw = [
                item
                for item in _as_list(doc.get("lessons"))
                if isinstance(item, dict)
            ]
        elif isinstance(doc, list):
            lessons_raw = [item for item in doc if isinstance(item, dict)]
        else:
            skipped_note = "lessons.json missing or malformed"
    else:
        skipped_note = f"lesson-registry not found under {data_root}"
    rows = tuple(_lesson_row(doc) for doc in lessons_raw)
    validations = _load_validations(registry, lessons_raw)
    jsonl = _count_jsonl(registry / "lesson-events.jsonl")
    event_count = jsonl.events
    event_malformed = jsonl.malformed
    snapshot = load_parameter_snapshot(repo_root)
    if snapshot:
        source = "config.toml"
        note = "config.toml 为唯一真源，快照仅作展示，不参与任何写回。"
    else:
        source = "unavailable"
        note = f"config.toml 不可读（{repo_root}）；策略参数快照暂不可用。"
    if skipped_note:
        note = f"{skipped_note}；{note}"
    if event_malformed:
        malformed_note = (
            f"lesson-events.jsonl 有 {event_malformed} 行损坏 JSON"
            "（未计入事件数）；"
        )
        note = f"{malformed_note}{note}"
    return LessonsPage(
        lessons=rows,
        total=len(rows),
        event_count=event_count,
        event_malformed_count=event_malformed,
        validations=validations,
        snapshot_keys=tuple(_PARAM_SNAPSHOT_KEYS),
        parameter_snapshot=snapshot,
        snapshot_source=source,
        snapshot_note=note,
    )


def now_utc() -> datetime:
    return datetime.now(UTC)
