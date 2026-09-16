#!/usr/bin/env python3
"""Fail-closed verification of football ingest per-source outcomes (#233).

The 2026-09-15 09:44 one-shot verify cron looked ONLY at exit code 0
plus a raw row count ("894 rows") and reported GREEN while 4 of 5
football-data league sources were actually ``fetch_failed`` — the
orchestrator's league-level failure isolation (by design, #138)
means a zero exit code is NOT evidence of a good run.

This script is the verification-methodology fix (orthogonal to
PR #232's ingest-side fixes): it parses the ingest diagnostic
output (or an equivalent report JSON) and fails CLOSED:

- any per-source outcome with status ``fetch_failed`` ⇒ NOT GREEN;
- unparsable input / zero outcomes ⇒ NOT GREEN (no evidence, no
  green — evidence-free green is exactly the #233 bug);
- every season-bearing source must match the expected season label
  (explicit ``--expected-season`` or derived from the current date
  with the same Aug-1 rollover rule as ``football_ingest.py`` #223);
- per-source volumes must not shrink more than
  ``--shrink-threshold`` (default 20%) against a ``--baseline``
  snapshot captured by ``--save-baseline`` from a known-good run;
  a source present in the baseline but absent (or zeroed) in the
  verified run ⇒ NOT GREEN;
  NOTE (#233 review): verification cron invocations SHOULD pass
  ``--baseline`` — without it an all-stale/zero-volume run can
  still be GREEN because staleness alone is not fetch failure;
- the emitted verification report ALWAYS carries the evidence: the
  verified run's timestamp, the FULL per-source outcome list, and a
  per-check verdict with its basis — GREEN included. A report
  missing those evidence sections is itself rejected (fail-closed
  on our own output, not just the input).

Input formats accepted (auto-detected):
  1. Diagnostic text as printed by
     ``FreeProviderIngestReport.summary()`` /
     ``ApiFootballIngestReport.summary()`` (the orchestrator does
     not serialize the report to JSON today; text is the real
     production artifact — verified against
     ``trader/football/providers/orchestrator.py``).
  2. Report JSON of shape
     ``{"fetched_at": "...", "outcomes": [{"provider", "source",
     "status", "fixtures_written", "teams_written",
     "observations_recorded", "error": ...}, ...]}`` (the dataclass
     field shape, for callers that dump it themselves).

Exit codes: 0 = GREEN (with full evidence), 1 = NOT GREEN, 2 = usage
or baseline I/O error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

#: Default per-source shrink tolerance vs the baseline snapshot.
DEFAULT_SHRINK_THRESHOLD = 0.20

#: Rolling-baseline window: number of distinct GREEN days kept
#: (review P2: a single-day snapshot either goes stale mid-season as
#: volumes legitimately grow, or must be manually refreshed; a rolling
#: window of recent GREEN days self-adapts on every GREEN run).
DEFAULT_BASELINE_WINDOW_DAYS = 7

_ALLOWED_STATUSES = ("fresh", "stale", "unavailable", "fetch_failed")

_HEADER_RE = re.compile(
    r"^(free-provider|api-football) ingest @ (?P<ts>.+?): "
    r"(?P<count>\d+) source outcomes$"
)
_OUTCOME_RE = re.compile(
    r"^\s*-\s+(?P<key>\S+?):\s+(?P<status>fresh|stale|unavailable|fetch_failed)"
    r"\s*\((?P<metrics>[^)]*)\)(?P<tail>.*)$"
)
_METRIC_RE = re.compile(r"(?P<name>fixtures|teams|observations)=(?P<value>\d+)")
_SEASON_RE = re.compile(r"/(?P<season>\d{4}-\d{2})$")


def current_season_label(now: datetime | None = None) -> str:
    """Derive the in-progress European season label (same rule as
    ``scripts/football_ingest.py`` ref #223): from August 1st the new
    season has started; before that the previous season is still
    in progress."""
    moment = now or datetime.now(timezone.utc)
    start_year = moment.year if moment.month >= 8 else moment.year - 1
    return f"{start_year}-{(start_year + 1) % 100:02d}"


@dataclass
class OutcomeRecord:
    """One parsed per-source outcome (from text or JSON)."""

    key: str  # "provider/source"
    status: str
    fixtures_written: int = 0
    teams_written: int = 0
    observations_recorded: int = 0
    error: str | None = None
    raw_tail: str = ""  # unparsed remainder (raw=..., error=...) for evidence

    @property
    def volume(self) -> int:
        return (
            self.fixtures_written
            + self.teams_written
            + self.observations_recorded
        )


@dataclass
class CheckResult:
    name: str
    passed: bool
    basis: str


@dataclass
class VerifyResult:
    green: bool
    fetched_at: str | None
    outcomes: list[OutcomeRecord] = field(default_factory=list)
    checks: list[CheckResult] = field(default_factory=list)
    parse_error: str | None = None

    def report(self) -> str:
        lines: list[str] = []
        lines.append("=" * 64)
        lines.append("INGEST OUTCOME VERIFICATION (issue #233)")
        lines.append(f"RUN TIMESTAMP: {self.fetched_at or '<MISSING>'}")
        lines.append(f"VERDICT: {'GREEN' if self.green else 'NOT GREEN'}")
        lines.append("=" * 64)
        lines.append("SOURCE OUTCOMES:")
        if self.outcomes:
            for o in self.outcomes:
                line = (
                    f"  - {o.key}: {o.status} "
                    f"(fixtures={o.fixtures_written}, "
                    f"teams={o.teams_written}, "
                    f"observations={o.observations_recorded})"
                )
                if o.error:
                    line += f" error={o.error!r}"
                elif o.raw_tail:
                    line += " " + o.raw_tail
                lines.append(line)
        else:
            lines.append("  <NONE PARSED>")
        lines.append("CHECKS:")
        for c in self.checks:
            lines.append(f"  CHECK: {c.name}: {'PASS' if c.passed else 'FAIL'}")
            lines.append(f"    BASIS: {c.basis}")
        return "\n".join(lines)


def _outcome_from_json(obj: object) -> OutcomeRecord:
    if not isinstance(obj, dict):
        raise ValueError(f"outcome element is not an object: {obj!r}")
    def _int(name: str) -> int:
        raw = obj.get(name, 0)
        # review P3-a: strict integer metrics — reject bool/float/str and
        # negative counts instead of silently coercing/truncating.
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            raise ValueError(
                f"outcome {obj.get('source', '?')} has invalid "
                f"{name}={raw!r} (must be a non-negative integer)"
            )
        return raw
    provider = obj.get("provider")
    source = obj.get("source")
    if not isinstance(provider, str) or not provider.strip() \
            or not isinstance(source, str) or not source.strip():
        raise ValueError(
            f"outcome missing provider/source: {obj!r}"
        )
    return OutcomeRecord(
        key=f"{provider}/{source}",
        status=str(obj.get("status", "")),
        fixtures_written=_int("fixtures_written"),
        teams_written=_int("teams_written"),
        observations_recorded=_int("observations_recorded"),
        error=obj.get("error"),
    )


def _outcome_from_match(m: re.Match) -> OutcomeRecord:
    metrics = {
        m2.group("name"): int(m2.group("value"))
        for m2 in _METRIC_RE.finditer(m.group("metrics"))
    }
    return OutcomeRecord(
        key=m.group("key"),
        status=m.group("status"),
        fixtures_written=metrics.get("fixtures", 0),
        teams_written=metrics.get("teams", 0),
        observations_recorded=metrics.get("observations", 0),
        raw_tail=m.group("tail").strip(),
    )


def parse_input(text: str) -> tuple[str | None, list[OutcomeRecord], str | None]:
    """Parse diagnostic text or report JSON.

    Returns ``(fetched_at, outcomes, error)``; ``error`` non-None
    means the input is unusable (fail-closed callers must NOT green).
    """
    stripped = text.strip()
    if not stripped:
        return None, [], "empty input"
    # JSON form?
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError as exc:
            return None, [], f"input looks like JSON but does not parse: {exc}"
        if not isinstance(data, dict) or "outcomes" not in data:
            return None, [], "report JSON lacks required 'outcomes' field"
        fetched_at = data.get("fetched_at")
        if not fetched_at or not isinstance(fetched_at, str):
            return None, [], "report JSON lacks a usable 'fetched_at'"
        outcomes: list[OutcomeRecord] = []
        try:
            outcomes = [_outcome_from_json(o) for o in data["outcomes"]]
        except ValueError as exc:
            return fetched_at, [], f"report JSON outcome malformed: {exc}"
        if not outcomes:
            return fetched_at, [], "report JSON contains zero outcomes"
        bad = [o for o in outcomes if not o.status]
        if bad:
            return fetched_at, outcomes, (
                f"{len(bad)} outcome(s) missing 'status'"
            )
        # P1 (#233 review): whitelist statuses exactly like the text
        # parser; any unknown status word must fail closed, never green.
        unknown = sorted({o.status for o in outcomes
                          if o.status not in _ALLOWED_STATUSES})
        if unknown:
            return fetched_at, outcomes, (
                f"report JSON has non-whitelisted status: {unknown}"
            )
        # P3: keys built from missing provider/source contain '?',
        # which silently skips the season check — reject them.
        anonymous = [o.key for o in outcomes if "?" in o.key]
        if anonymous:
            return fetched_at, outcomes, (
                f"report JSON outcome(s) missing provider/source: {anonymous}"
            )
        return fetched_at, outcomes, None
    # Diagnostic text form.
    fetched_at = None
    declared = None
    outcomes: list[OutcomeRecord] = []
    for line in stripped.splitlines():
        if not line.strip():
            continue
        hm = _HEADER_RE.match(line.strip())
        if hm:
            if fetched_at is not None:
                return None, [], "multiple header lines (ambiguous input)"
            fetched_at = hm.group("ts").strip()
            declared = int(hm.group("count"))
            continue
        om = _OUTCOME_RE.match(line)
        if om:
            outcomes.append(_outcome_from_match(om))
            continue
        return None, [], f"unparsable diagnostic line: {line.strip()!r}"
    if fetched_at is None:
        return None, [], "no '<kind> ingest @ <ts>: N source outcomes' header found"
    if declared is not None and declared != len(outcomes):
        return fetched_at, outcomes, (
            f"header declares {declared} outcomes but {len(outcomes)} parsed"
        )
    if not outcomes:
        return fetched_at, [], "zero source outcomes parsed"
    return fetched_at, outcomes, None


def baseline_snapshot(outcomes: list[OutcomeRecord], saved_at: str) -> dict:
    return {
        "saved_at": saved_at,
        "sources": {
            o.key: {
                "status": o.status,
                "fixtures_written": o.fixtures_written,
                "teams_written": o.teams_written,
                "observations_recorded": o.observations_recorded,
            }
            for o in outcomes
        },
    }


def _source_metrics(entry: object, key: str = "?") -> dict[str, int]:
    """Extract int metrics from one baseline entry.

    Raises ValueError on non-integer metrics (fail-closed with a
    specific basis, matching the pre-rolling behavior)."""
    if not isinstance(entry, dict):
        raise ValueError(f"baseline source {key} is not an object")
    try:
        return {
            "fixtures_written": int(entry.get("fixtures_written", 0) or 0),
            "teams_written": int(entry.get("teams_written", 0) or 0),
            "observations_recorded": int(entry.get("observations_recorded", 0) or 0),
        }
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"baseline source {key} has non-integer metric: {exc}"
        )


def baseline_reference(baseline: dict) -> dict[str, dict[str, int]]:
    """Conservative reference volumes for shrink comparison (review P2).

    A rolling baseline (``history`` of recent GREEN days) compares against
    the per-metric MAX across the window — the conservative direction:
    legitimate growth never loosens protection, and any day matching the
    window's best keeps it protected for the full window. A legacy
    single-snapshot baseline (only ``sources``) is read as a one-day
    window (backward compatible).
    """
    history = baseline.get("history")
    if isinstance(history, list) and history:
        ref: dict[str, dict[str, int]] = {}
        for entry in history:
            if not isinstance(entry, dict):
                continue
            sources = entry.get("sources")
            if not isinstance(sources, dict):
                continue
            for key, vals in sources.items():
                metrics = _source_metrics(vals, key)
                cur = ref.setdefault(key, {k: 0 for k in metrics})
                for name, val in metrics.items():
                    cur[name] = max(cur.get(name, 0), val)
        if ref:
            return ref
    sources = baseline.get("sources")
    if isinstance(sources, dict):
        ref = {}
        for key, vals in sources.items():
            ref[key] = _source_metrics(vals, key)
        if ref:
            return ref
    return {}


def roll_baseline(
    existing: dict | None,
    outcomes: list[OutcomeRecord],
    saved_at: str,
    max_days: int = DEFAULT_BASELINE_WINDOW_DAYS,
) -> dict:
    """Fold a GREEN run's volumes into the rolling baseline (review P2).

    - the run's day replaces (max-merged with) any same-day entry, so a
      same-day re-run can only strengthen, never weaken;
    - the window keeps the most recent ``max_days`` distinct GREEN days;
    - the emitted dict carries BOTH ``history`` (the rolling window) and
      ``sources`` (the conservative max reference), so legacy readers
      of the old single-snapshot shape keep working unchanged.

    Callers MUST only invoke this on GREEN runs — a NOT GREEN run must
    never influence the baseline.
    """
    today = saved_at[:10]
    history: list[dict] = []
    if isinstance(existing, dict):
        raw = existing.get("history")
        if isinstance(raw, list):
            history = [e for e in raw if isinstance(e, dict) and
                       isinstance(e.get("sources"), dict)]
        elif isinstance(existing.get("sources"), dict):
            # legacy single-snapshot baseline: seed the window with it
            history = [{
                "date": str(existing.get("saved_at", ""))[:10] or "unknown",
                "sources": existing["sources"],
            }]
    todays = {
        o.key: {
            "status": o.status,
            "fixtures_written": o.fixtures_written,
            "teams_written": o.teams_written,
            "observations_recorded": o.observations_recorded,
        }
        for o in outcomes
    }
    merged = False
    for entry in history:
        if entry.get("date") == today:
            src = entry["sources"]
            for key, vals in todays.items():
                if key in src:
                    for name in ("fixtures_written", "teams_written",
                                 "observations_recorded"):
                        try:
                            src[key][name] = max(
                                int(src[key].get(name, 0) or 0),
                                int(vals.get(name, 0) or 0),
                            )
                        except (TypeError, ValueError):
                            src[key] = vals
                else:
                    src[key] = vals
            merged = True
            break
    if not merged:
        history.append({"date": today, "sources": todays})
    history = history[-max_days:]
    reference = baseline_reference({"history": history})
    return {
        "saved_at": saved_at,
        "window_days": max_days,
        "history": history,
        "sources": reference,
    }


def check_season(
    outcomes: list[OutcomeRecord], expected_season: str
) -> CheckResult:
    mismatches = []
    checked = 0
    for o in outcomes:
        m = _SEASON_RE.search(o.key)
        if not m:
            continue  # non-season source (e.g. ratings/current): not in scope
        checked += 1
        if m.group("season") != expected_season:
            mismatches.append(f"{o.key} has {m.group('season')}")
    if mismatches:
        return CheckResult(
            "season",
            False,
            f"expected {expected_season}; mismatched: " + "; ".join(mismatches),
        )
    return CheckResult(
        "season",
        True,
        f"all {checked} season-bearing sources match {expected_season}",
    )


def check_fetch_failed(outcomes: list[OutcomeRecord]) -> CheckResult:
    failed = [o.key for o in outcomes if o.status == "fetch_failed"]
    if failed:
        return CheckResult(
            "fetch_failed",
            False,
            "fetch_failed sources: " + "; ".join(failed),
        )
    return CheckResult(
        "fetch_failed",
        True,
        f"no fetch_failed among {len(outcomes)} outcomes "
        f"(statuses: {sorted({o.status for o in outcomes})})",
    )


def check_baseline(
    outcomes: list[OutcomeRecord],
    baseline: dict | None,
    shrink_threshold: float,
) -> CheckResult:
    if baseline is None:
        return CheckResult("baseline", True, "no baseline supplied; skipped")
    if not isinstance(baseline, dict) or "sources" not in baseline:
        return CheckResult("baseline", False, "baseline JSON lacks 'sources'")
    try:
        base = baseline_reference(baseline)
    except ValueError as exc:
        return CheckResult("baseline", False, str(exc))
    if not base:
        return CheckResult("baseline", False, "baseline has no usable sources")
    current = {o.key: o for o in outcomes}
    problems = []
    for key, b in base.items():
        try:
            b_metrics = {
                "fixtures": int(b.get("fixtures_written", 0) or 0),
                "teams": int(b.get("teams_written", 0) or 0),
                "observations": int(b.get("observations_recorded", 0) or 0),
            }
        except (AttributeError, TypeError, ValueError) as exc:
            return CheckResult(
                "baseline", False,
                f"baseline source {key} has non-integer metric: {exc}",
            )
        b_total = sum(b_metrics.values())
        if b_total == 0:
            continue  # baseline source carried no volume; nothing to shrink
        o = current.get(key)
        if o is None:
            problems.append(f"{key}: present in baseline, ABSENT in run (zeroed)")
            continue
        if o.status == "fetch_failed":
            continue  # already reported by the fetch_failed check
        attr_for = {"fixtures": "fixtures_written", "teams": "teams_written",
                    "observations": "observations_recorded"}
        for name, bval in b_metrics.items():
            if bval <= 0:
                continue
            cur = getattr(o, attr_for[name], 0)
            if cur < bval * (1.0 - shrink_threshold):
                problems.append(
                    f"{key}: {name} {cur} < {bval}*(1-{shrink_threshold:.2f})"
                    f" (shrink beyond threshold)"
                )
        if o.volume == 0:
            problems.append(f"{key}: total volume 0 vs baseline {b_total}")
    new_sources = sorted(set(current) - set(base))
    note = (
        f"{len(base)} baseline sources vs {len(current)} current; "
        f"new sources (allowed): {new_sources or 'none'}"
    )
    if problems:
        return CheckResult("baseline", False, "; ".join(problems) + f"; {note}")
    return CheckResult("baseline", True, note)


def report_has_evidence(report_text: str) -> bool:
    """The verification report itself must carry evidence; a report
    missing these sections is rejected (issue #233: conclusions
    without evidence are worthless)."""
    return (
        "RUN TIMESTAMP:" in report_text
        and "RUN TIMESTAMP: <MISSING>" not in report_text
        and "SOURCE OUTCOMES:" in report_text
        and "<NONE PARSED>" not in report_text
        and report_text.count("CHECK:") >= 1
    )


def verify(
    text: str,
    *,
    expected_season: str | None = None,
    baseline: dict | None = None,
    shrink_threshold: float = DEFAULT_SHRINK_THRESHOLD,
    now: datetime | None = None,
) -> VerifyResult:
    expected = expected_season or current_season_label(now)
    fetched_at, outcomes, parse_error = parse_input(text)

    checks: list[CheckResult] = []
    if parse_error is not None:
        checks.append(
            CheckResult("parse", False, f"input unusable: {parse_error}")
        )
        result = VerifyResult(
            green=False, fetched_at=fetched_at, outcomes=outcomes,
            checks=checks, parse_error=parse_error,
        )
        return result
    checks.append(
        CheckResult(
            "parse",
            True,
            f"parsed {len(outcomes)} outcomes from run @ {fetched_at}",
        )
    )
    checks.append(check_fetch_failed(outcomes))
    checks.append(check_season(outcomes, expected))
    checks.append(check_baseline(outcomes, baseline, shrink_threshold))
    return VerifyResult(
        green=all(c.passed for c in checks),
        fetched_at=fetched_at,
        outcomes=outcomes,
        checks=checks,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "input",
        help="path to the ingest diagnostic text / report JSON file, "
        "or '-' for stdin",
    )
    parser.add_argument(
        "--expected-season",
        default=None,
        help="expected season label e.g. 2026-27 (default: derived from "
        "the current date, Aug-1 rollover per #223)",
    )
    parser.add_argument(
        "--baseline",
        default=None,
        help="baseline snapshot JSON (from --save-baseline) to compare "
        "per-source volumes against",
    )
    parser.add_argument(
        "--shrink-threshold",
        type=float,
        default=DEFAULT_SHRINK_THRESHOLD,
        help="allowed per-source shrink fraction vs baseline (default 0.20)",
    )
    parser.add_argument(
        "--save-baseline",
        default=None,
        help="write a baseline snapshot JSON from this run's parsed "
        "outcomes (for known-good runs)",
    )
    args = parser.parse_args(argv)

    if args.input == "-":
        text = sys.stdin.read()
    else:
        path = Path(args.input)
        if not path.is_file():
            print(f"ERROR: input file not found: {args.input}", file=sys.stderr)
            return 2
        text = path.read_text(encoding="utf-8")

    baseline = None
    if args.baseline:
        try:
            baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: cannot load baseline: {exc}", file=sys.stderr)
            return 2

    result = verify(
        text,
        expected_season=args.expected_season,
        baseline=baseline,
        shrink_threshold=args.shrink_threshold,
    )

    if args.save_baseline:
        if result.parse_error is not None:
            print(
                "ERROR: refusing to save a baseline from an unparsable run "
                f"({result.parse_error})",
                file=sys.stderr,
            )
            return 2
        if not result.green:
            # review P2: a NOT GREEN run must NEVER influence the
            # baseline — not even partially via --save-baseline.
            print(
                "ERROR: refusing to save/roll a baseline from a NOT GREEN "
                "run (fix the ingest first; the next GREEN run rolls it)",
                file=sys.stderr,
            )
            return 1
        existing = None
        save_path = Path(args.save_baseline)
        if save_path.is_file():
            try:
                existing = json.loads(
                    save_path.read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError) as exc:
                print(
                    f"ERROR: cannot load existing baseline to roll: {exc}",
                    file=sys.stderr,
                )
                return 2
        try:
            snap = roll_baseline(
                existing,
                result.outcomes,
                saved_at=datetime.now(timezone.utc).isoformat(),
            )
        except ValueError as exc:
            print(
                f"ERROR: cannot roll existing baseline: {exc}",
                file=sys.stderr,
            )
            return 2
        save_path.write_text(
            json.dumps(snap, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        result.checks.append(
            CheckResult(
                "save-baseline",
                True,
                f"rolling baseline ({len(snap['history'])}-day window) "
                f"written to {args.save_baseline} "
                f"({len(result.outcomes)} sources)",
            )
        )
        result.green = all(c.passed for c in result.checks)

    report = result.report()
    print(report)
    if not report_has_evidence(report):
        print(
            "FATAL: verification report lacks evidence sections; "
            "rejecting fail-closed",
            file=sys.stderr,
        )
        return 1
    return 0 if result.green else 1


if __name__ == "__main__":
    sys.exit(main())
