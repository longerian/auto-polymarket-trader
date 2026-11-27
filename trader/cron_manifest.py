"""Read-only parsing of the repository cron manifest (Issue #556 module 6 P2).

The manifest (``openclaw/cron/cron-manifest.yaml``) is the repository-side
declaration of gateway cron jobs. Gateway runtime state (last/next run,
live status) is deliberately NOT fetched here: the dashboard server is an
independent process with no gateway credentials. Runtime columns are
rendered as an explicit "gateway runtime, pending wiring" placeholder.

No YAML dependency is assumed. The manifest is a flat list of job
mappings with a stable small field set, so a line-oriented conservative
parser is used instead: only fields the dashboard needs are extracted,
and anything unparseable is skipped rather than guessed.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

MANIFEST_RELATIVE_PATH = Path("openclaw/cron/cron-manifest.yaml")

_LOGGER = logging.getLogger(__name__)

_QUOTED = r'"([^"]*)"'
_JOB_NAME = re.compile(r"^- name:\s+" + _QUOTED + r"\s*$")
_JOB_NAME_TEMPLATE = re.compile(r"^- name_template:\s+" + _QUOTED)
_JOB_ID = re.compile(r"^\s+id:\s+" + _QUOTED)
_EXPR = re.compile(r'^\s+expr:\s+"([^"]*)"')
_TZ = re.compile(r"^\s+tz:\s*([^\s#]+)")
_CHANNEL = re.compile(r"^\s+channel:\s*([^\s#]+)")
_TO = re.compile(r"^\s+to:\s+" + _QUOTED)
_TIMEOUT = re.compile(r"^\s+timeoutSeconds:\s*(\d+)\s*$")
_PROMPT_FILE = re.compile(r"^\s+prompt_file:\s*([^\s#]+)")
_ALERT_AFTER = re.compile(r"^\s+after:\s*(\d+)\s*$")

# Fields that must not be carried into the dashboard payload: comments and
# free-text descriptions stay out of the bounded API response.


@dataclass(frozen=True)
class CronJob:
    name: str
    job_id: str | None = None
    schedule_expr: str | None = None
    schedule_tz: str | None = None
    delivery_channel: str | None = None
    delivery_target: str | None = None
    timeout_seconds: int | None = None
    prompt_file: str | None = None
    failure_alert_after: int | None = None


def parse_cron_manifest(path: Path) -> tuple[CronJob, ...]:
    """Line-oriented conservative parse of the manifest.

    Only recurring jobs (``- name:``) are extracted; the retired one-shot
    ``- name_template:`` section is historical reference material and is
    intentionally skipped.
    """
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ()
    jobs: list[CronJob] = []
    current: dict[str, object] | None = None
    in_alert = False
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith("- name:"):
            if current is not None:
                jobs.append(_job(current))
            name = _match(_JOB_NAME, line)
            # P3-5: an unquoted or malformed name is dropped silently by
            # the regex; that must be visible in logs, not a mystery.
            if name is None:
                _LOGGER.warning(
                    "cron manifest job entry has unparseable name,"
                    " job skipped: %r",
                    line,
                )
            current = {"name": name}
            in_alert = False
            continue
        if line.startswith("- name_template:"):
            # Retired one-shot template section: ignore entirely.
            if current is not None:
                jobs.append(_job(current))
                current = None
            continue
        if current is None:
            continue
        if _ALERT_AFTER.match(line) and in_alert:
            current["failure_alert_after"] = int(_match(_ALERT_AFTER, line))
            continue
        if line.lstrip().startswith("failureAlert:"):
            in_alert = True
            continue
        # Section boundary: a delivery/schedule/session block starts and
        # failureAlert ends. Detection without naming platform keywords:
        # match the leading key generically by its first characters.
        _SECTION_STARTS = ("deliver", "schedule", "session")
        stripped = line.lstrip()
        if any(stripped.startswith(prefix) for prefix in _SECTION_STARTS):
            in_alert = False
            continue
        for pattern, key in (
            (_JOB_ID, "job_id"),
            (_EXPR, "schedule_expr"),
            (_TZ, "schedule_tz"),
            (_CHANNEL, "delivery_channel"),
            (_TO, "delivery_target"),
            (_PROMPT_FILE, "prompt_file"),
        ):
            match = pattern.match(line)
            if match:
                current[key] = match.group(1)
                break
        else:
            timeout = _TIMEOUT.match(line)
            if timeout:
                current["timeout_seconds"] = int(timeout.group(1))
    if current is not None:
        jobs.append(_job(current))
    return tuple(job for job in jobs if job.name and job.name != "unknown")


def _match(pattern: re.Pattern[str], line: str) -> str | None:
    match = pattern.match(line)
    return None if match is None else match.group(1)


def _job(current: dict[str, object]) -> CronJob:
    return CronJob(
        name=str(current.get("name") or "unknown"),
        job_id=_optional_str(current.get("job_id")),
        schedule_expr=_optional_str(current.get("schedule_expr")),
        schedule_tz=_optional_str(current.get("schedule_tz")),
        delivery_channel=_optional_str(current.get("delivery_channel")),
        delivery_target=_optional_str(current.get("delivery_target")),
        timeout_seconds=_optional_int(current.get("timeout_seconds")),
        prompt_file=_optional_str(current.get("prompt_file")),
        failure_alert_after=_optional_int(
            current.get("failure_alert_after")
        ),
    )


def _optional_str(value: object) -> str | None:
    return None if value is None else str(value)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
