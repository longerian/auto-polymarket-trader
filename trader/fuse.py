"""Issue #63 P1-1 (R2 / review 4967409331 P0-1): league fuse policy.

The SINGLE authoritative fuse state is the review-cron-maintained
``AUTO_TUNING_RULES.md`` fuse table (league / 状态 / 熔断到期). This
module derives the currently-fused competition-code set from that file
— with effective/expiry semantics — so the T-2 dispatcher policy always
reflects the authority directly, with no second hand-maintained copy:

- a league is fused only while ``状态`` says 熔断 AND the wall clock
  (Beijing) is on or before the row's 熔断到期 date (inclusive);
- after the expiry date the league is automatically tradeable again —
  no manual config edit, no redeploy;
- a future fuse/unfuse edit by the review cron is observed on the next
  dispatcher invocation (the file is re-read every call);
- a missing/unparseable rules file yields an empty set (no fuse
  knowledge — identical to pre-#63 behaviour, never a hard failure).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

BEIJING = timezone(timedelta(hours=8))

DEFAULT_FUSE_RULES_PATH = Path("memory/patterns/AUTO_TUNING_RULES.md")

# Fuse-table league labels (AUTO_TUNING_RULES uses Chinese league names)
# mapped to the competition codes carried by workflow candidates.
_LEAGUE_ALIASES: Mapping[str, str] = {
    "英超": "epl",
    "西甲": "la_liga",
    "德甲": "bundesliga",
    "意甲": "serie_a",
    "法甲": "ligue_1",
    "欧冠": "ucl",
    "欧联": "uel",
    "世俱杯": "fifa",
    "世界杯": "fifa",
    "美职联": "mls",
    "墨西哥联赛": "mex",
    "巴甲": "bra",
    "k联赛": "kor",
}

_FUSE_SECTION_MARKERS = ("联赛熔断",)
_DATE_CELL = re.compile(r"\d{4}-\d{2}-\d{2}")


def load_fused_competitions(
    path: str | Path | None = None,
    *,
    now: datetime | None = None,
) -> frozenset[str]:
    """Return competition codes currently fused per AUTO_TUNING_RULES.

    ``now`` defaults to the real UTC clock (converted to Beijing for
    the inclusive end-of-expiry-day comparison). Missing file or any
    parse trouble yields ``frozenset()`` — fail-open to "no fuse
    knowledge", exactly the pre-#63 dispatcher behaviour.
    """
    resolved = Path(path) if path is not None else DEFAULT_FUSE_RULES_PATH
    if now is None:
        now = datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    try:
        text = resolved.read_text(encoding="utf-8")
    except OSError:
        return frozenset()

    today = now.astimezone(BEIJING).date()
    fused: set[str] = set()
    in_fuse_section = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            in_fuse_section = any(
                marker in stripped for marker in _FUSE_SECTION_MARKERS
            )
            continue
        if not in_fuse_section or not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) < 4 or cells[0] in {"联赛", ""}:
            continue  # header row / separator / malformed
        league_label = cells[0].lower()
        status = cells[1]
        expiry_cell = cells[3]
        if "熔断" not in status:
            continue
        code = _LEAGUE_ALIASES.get(league_label)
        if code is None:
            # Not a known Chinese label: accept only if it already IS a
            # competition code (plain lowercase ascii); otherwise the row
            # cannot be classified to a code and is ignored.
            if not re.fullmatch(r"[a-z][a-z0-9_]*", league_label):
                continue
            code = league_label
        match = _DATE_CELL.search(expiry_cell)
        if match is None:
            continue
        expiry = datetime.strptime(match.group(0), "%Y-%m-%d").date()
        if today <= expiry:
            fused.add(code)
    return frozenset(fused)
