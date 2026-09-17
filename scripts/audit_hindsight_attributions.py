#!/usr/bin/env python3
"""Issue #250: deterministic health audit for hindsight attributions.

Replaces ad-hoc/eyeball field inspection in the ``audit-90-step2-hindsight``
cron with a single read-only script that drives every artifact through the
authoritative ``trader.delegation.validate_hindsight_attribution`` contract:

- ``attributions/`` is the valid-only authoritative zone: every file MUST
  pass validation. A single failure makes the audit exit non-zero
  (fail-closed) so promoted-zone corruption cannot be narrated away;
- ``.staging/`` files are *expected* to fail sometimes (that is why they
  are staged); each file's first failure reason is reported verbatim so
  the cron brief can quote deterministic evidence instead of guessing
  field names;
- attribution_class distribution is counted from the parsed payloads.

Strictly read-only: no file under ``data/`` is ever written or moved.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from trader.delegation import (  # noqa: E402
    HindsightValidationError,
    hindsight_gaps_root,
    validate_hindsight_attribution,
)


def _market_id_of(path: Path) -> str:
    return path.stem


def audit(data_dir: str | Path) -> dict[str, object]:
    root = hindsight_gaps_root(data_dir)
    promoted_dir = root / "attributions"
    staging_dir = root / ".staging"

    promoted: list[dict[str, str]] = []
    promoted_failures: list[dict[str, str]] = []
    staging_results: list[dict[str, str]] = []
    class_distribution: Counter[str] = Counter()

    for path in sorted(promoted_dir.glob("*.json")):
        market_id = _market_id_of(path)
        try:
            payload = validate_hindsight_attribution(path, market_id)
        except (HindsightValidationError, OSError) as exc:
            promoted_failures.append(
                {"market_id": market_id, "reason": str(exc)}
            )
            continue
        promoted.append({"market_id": market_id})
        attribution_class = payload.get("attribution_class")
        if isinstance(attribution_class, str):
            class_distribution[attribution_class] += 1

    for path in sorted(staging_dir.glob("*.json")):
        market_id = _market_id_of(path)
        try:
            validate_hindsight_attribution(path, market_id)
            staging_results.append(
                {"market_id": market_id, "status": "pass", "reason": ""}
            )
        except (HindsightValidationError, OSError) as exc:
            staging_results.append(
                {"market_id": market_id, "status": "fail", "reason": str(exc)}
            )

    return {
        "promoted_total": len(promoted) + len(promoted_failures),
        "promoted_pass": len(promoted),
        "promoted_failures": promoted_failures,
        "staging": staging_results,
        "attribution_class_distribution": dict(class_distribution),
        "promoted_zone_clean": not promoted_failures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        default=str(PROJECT_ROOT / "data"),
        help="data dir containing hindsight-gaps/ (default: repo data/)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit machine-readable JSON instead of human summary",
    )
    args = parser.parse_args()

    report = audit(args.data_dir)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
    else:
        print(f"promoted: {report['promoted_pass']}/{report['promoted_total']} pass")
        for failure in report["promoted_failures"]:
            print(f"  FAIL {failure['market_id']}: {failure['reason']}")
        for item in report["staging"]:
            status = item["status"].upper()
            reason = f" — {item['reason']}" if item["reason"] else ""
            print(f"  staging {item['market_id']}: {status}{reason}")
        dist = report["attribution_class_distribution"]
        if dist:
            print("class distribution: " + ", ".join(
                f"{k}×{v}" for k, v in sorted(dist.items())
            ))

    # Fail-closed: any promoted-zone corruption fails the audit.
    if not report["promoted_zone_clean"]:
        print(
            "AUDIT FAIL: authoritative attributions/ zone has invalid files",
            file=sys.stderr,
        )
        return 1
    print("promoted zone clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
