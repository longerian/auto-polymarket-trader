"""#270 Phase A: segmented retro scaffolding for the lesson treatment.

The #253 lesson injection is a TREATMENT on the T-24 research
delegations, but the retro statistics are pooled over everything —
there is no way to see whether "lessons help" holds only in specific
leagues / scenarios. This module is the **Phase A scaffolding ONLY**:

- it groups delegation ledger records (which since #270 carry the
  treatment provenance: ``lesson_context_status`` /
  ``lesson_context_reason`` / ``lesson_injected_count`` /
  ``lesson_league_canonical`` / ``lesson_excluded``) into segments —
  lesson-on vs lesson-off, canonical league, and scenario
  (treatment × league) cells;
- it counts records and — when the caller supplies settled samples
  keyed by delegation subject — basic settled-sample statistics per
  segment, reusing the #269 regime-stats shape;
- it makes NO significance or effectiveness assertions whatsoever
  (``policy.significance_assertions = False``); Phase B does the
  evidence analysis once the flag opens and samples accumulate.

Empty segments / zero-sample segments are reported cleanly as
``evaluation = "not_evaluated_n0"`` — never silently dropped, never
fabricated stats.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

#: Report schema id (additive versioning; consumers fail-closed on
#: unknown schema ids).
RETRO_SEGMENTS_SCHEMA = "lesson_retro_segments/1"

#: Treatment groups. ``lesson_off`` deliberately INCLUDES both the
#: flag-off control group (reason "wiring_off") and the flag-on-but-
#: unavailable degradations (missing registry / zero injectable) —
#: the per-segment ``reasons`` breakdown keeps them distinguishable
#: without fragmenting the top-level comparison the issue asked for.
TREATMENT_LESSON_ON = "lesson_on"
TREATMENT_LESSON_OFF = "lesson_off"
TREATMENT_PRE_WIRING = "pre_wiring"
TREATMENTS = (TREATMENT_LESSON_ON, TREATMENT_LESSON_OFF, TREATMENT_PRE_WIRING)

#: League bucket for records whose competition did not canonicalize.
UNMAPPED_LEAGUE = "unmapped"

_STATUS_OK = "ok"

#: Phase A policy note — rendered into every report so downstream
#: readers cannot mistake scaffolding for conclusions.
PHASE_A_POLICY = {
    "phase": "A_scaffolding",
    "significance_assertions": False,
    "empty_segment_rule": "n=0 不评估 (not_evaluated_n0)",
    "zero_sample_segment_rule": "n_samples=0 不评估 (not_evaluated_n0)",
    "nonzero_sample_note": (
        "descriptive counts only — no effect claims; evidence "
        "analysis is Phase B (issue #270), after the flag opens and "
        "samples accumulate"
    ),
}


def _field(record: Any, name: str) -> Any:
    """Read one provenance field from a DelegationRecord or a dict."""
    if isinstance(record, Mapping):
        return record.get(name)
    return getattr(record, name, None)


def treatment_of(record: Any) -> str:
    """Treatment group for one delegation ledger record.

    - ``lesson_context_status == "ok"`` → lesson_on (the lesson block
      was actually injected into the research prompt);
    - any other non-None status (unavailable / unknown) → lesson_off;
    - ``None`` → pre_wiring (rows that predate the #270 provenance
      stamping — kept as their own cohort, never mixed in).
    """
    status = _field(record, "lesson_context_status")
    if status is None:
        return TREATMENT_PRE_WIRING
    if status == _STATUS_OK:
        return TREATMENT_LESSON_ON
    return TREATMENT_LESSON_OFF


def league_of(record: Any) -> str:
    """Canonical league bucket for one record (or ``unmapped``)."""
    league = _field(record, "lesson_league_canonical")
    return league if league else UNMAPPED_LEAGUE


def scenario_key(record: Any) -> str:
    """Scenario cell = treatment × canonical league."""
    return f"{treatment_of(record)}|{league_of(record)}"


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds")


def _subject_of(record: Any) -> Any:
    return _field(record, "subject_id")


def _authoritative_records(
    records: list[Any],
) -> dict[Any, Any]:
    """One authoritative record per subject — the dedup + cohort
    attribution rule for sample statistics (PR #283 review P2).

    A delegation subject typically has MULTIPLE ledger rows (the
    intent SPAWNED row + the terminal row). Sample attribution:

    - the TERMINAL row (any non-SPAWNED status) decides which
      segment the subject's settled samples belong to — the intent
      row never double-counts the same subject in the same or any
      other segment;
    - a subject with no terminal row (dangling spawn / legacy
      intent) keeps its last-seen row as authoritative.
    """
    authoritative: dict[Any, Any] = {}
    for record in records:
        subject = _subject_of(record)
        if subject is None:
            continue
        status = _field(record, "status")
        is_terminal = status is not None and str(status) != "SPAWNED"
        if subject not in authoritative or is_terminal:
            authoritative[subject] = record
    return authoritative


def _segment_value(
    records: list[Any],
    samples_by_subject: Mapping[Any, list[dict[str, Any]]] | None,
    authoritative: Mapping[Any, Any],
) -> dict[str, Any]:
    """One segment's descriptive value — counts, optional stats, NEVER
    an effect/significance claim.

    Sample stats are counted once per DISTINCT subject, and only via
    the subject's authoritative (terminal) record — a subject's
    intent + terminal rows never double-count its samples, and a
    subject whose intent and terminal rows fall in different
    segments is attributed to the terminal row's segment.
    """
    samples: list[dict[str, Any]] = []
    if samples_by_subject:
        seen_subjects: set[Any] = set()
        for record in records:
            subject = _subject_of(record)
            if subject is None or subject in seen_subjects:
                continue
            if authoritative.get(subject) is not record:
                continue  # intent row: the terminal row carries samples
            seen_subjects.add(subject)
            samples.extend(samples_by_subject.get(subject, []))
    value: dict[str, Any] = {
        "n_records": len(records),
        "n_samples": len(samples),
        "stats": None,
        "evaluation": "not_evaluated_n0",
    }
    if not samples:
        return value
    from trader.lessons.hindsight_v2 import _regime_stats

    value["stats"] = _regime_stats(samples)
    value["evaluation"] = "descriptive_only_pending_phase_b"
    return value


def _reasons_breakdown(records: list[Any]) -> dict[str, int]:
    breakdown: dict[str, int] = {}
    for record in records:
        reason = _field(record, "lesson_context_reason") or "unknown"
        breakdown[str(reason)] = breakdown.get(str(reason), 0) + 1
    return dict(sorted(breakdown.items()))


def build_segmented_retro_report(
    records: Iterable[Any],
    *,
    samples_by_subject: Mapping[Any, list[dict[str, Any]]] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Build the #270 Phase A segmented retro report (pure).

    ``records``: parsed delegation ledger rows (DelegationRecord or
    plain dict). ``samples_by_subject`` (optional, Phase B join):
    settled forecast samples keyed by delegation ``subject_id`` —
    each sample dict carries the settled-row shape consumed by the
    #269 regime stats (selected_outcome / outcome / brier_score /
    p_calibrated). Samples are counted ONCE per distinct subject and
    attributed by the subject's TERMINAL row (see
    ``_authoritative_records``) — intent + terminal rows of the same
    subject never double-count.
    """
    materialized = list(records)
    authoritative = _authoritative_records(materialized)
    by_treatment: dict[str, list[Any]] = {t: [] for t in TREATMENTS}
    by_league: dict[str, list[Any]] = {}
    by_scenario: dict[str, list[Any]] = {}
    for record in materialized:
        treatment = treatment_of(record)
        league = league_of(record)
        by_treatment[treatment].append(record)
        by_league.setdefault(league, []).append(record)
        by_scenario.setdefault(f"{treatment}|{league}", []).append(record)

    dimensions: dict[str, Any] = {
        "treatment": {
            treatment: _segment_value(rows, samples_by_subject, authoritative)
            for treatment, rows in by_treatment.items()
        },
        "league": {
            league: _segment_value(rows, samples_by_subject, authoritative)
            for league, rows in sorted(by_league.items())
        },
        "scenario": {
            key: _segment_value(rows, samples_by_subject, authoritative)
            for key, rows in sorted(by_scenario.items())
        },
    }
    # Per-treatment reason breakdown keeps flag-off (control) and
    # degraded-unavailable distinguishable inside lesson_off.
    dimensions["treatment_reasons"] = {
        treatment: _reasons_breakdown(rows)
        for treatment, rows in by_treatment.items()
        if rows
    }
    return {
        "schema": RETRO_SEGMENTS_SCHEMA,
        "generated_at": generated_at or _now_iso(),
        "policy": dict(PHASE_A_POLICY),
        "provenance": {
            "records_total": len(materialized),
            "treatment_counts": {
                treatment: len(rows)
                for treatment, rows in by_treatment.items()
            },
            "samples_total": (
                sum(len(v) for v in samples_by_subject.values())
                if samples_by_subject
                else 0
            ),
        },
        "dimensions": dimensions,
    }


__all__ = [
    "PHASE_A_POLICY",
    "RETRO_SEGMENTS_SCHEMA",
    "TREATMENT_LESSON_OFF",
    "TREATMENT_LESSON_ON",
    "TREATMENT_PRE_WIRING",
    "TREATMENTS",
    "UNMAPPED_LEAGUE",
    "build_segmented_retro_report",
    "league_of",
    "scenario_key",
    "treatment_of",
]
