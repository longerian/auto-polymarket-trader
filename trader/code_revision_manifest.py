"""Single source of truth for ``code_revision`` hash file coverage (#294).

Incident family #254 / #268 / #291: PRs edited files that feed the
v2-engine ``code_revision`` content hash without bumping
``EDGE_SIZED_V2_VERSION``, tripping the strategy-definition
immutability gate and crashing both dispatchers at startup.

The #274 bump-guard hardcoded its own copy of the hash-input file
list; #291 proved that copies drift. This module is the *only* place
that names the hashed files:

* ``trader/strategy_versions.py::_code_revision_for_generation``
  computes its digests from the constants below;
* ``scripts/check_edge_sized_bump.py`` imports the same constants to
  decide which PR changes require a version bump;
* ``tests/test_bump_guard.py`` enforces the two stay in lockstep.

Deliberately stdlib-only so the guard script (and CI) can import it
without the project's third-party dependencies.
"""

from __future__ import annotations

from pathlib import Path

#: Repo-relative files hashed into the EDGE_SIZED_V2 ``code_revision``
#: (research/join → edge → sizing → risk → pipeline wiring → calibration).
EDGE_SIZED_V2_HASH_INPUTS: tuple[str, ...] = (
    "trader/edge_engine.py",
    "trader/sizing_v2.py",
    "trader/risk_v2.py",
    "trader/pipeline_v2.py",
    "trader/calibration.py",
)

#: Repo-relative files hashed into the MARKET_CONSENSUS_V1_1
#: ``code_revision``.
MARKET_CONSENSUS_V1_1_HASH_INPUTS: tuple[str, ...] = (
    "trader/bounded_loss_strategy.py",
    "trader/bounded_loss_strategy_v1_1.py",
)

#: Every file that feeds *some* generation's content hash.
ALL_HASH_INPUTS: tuple[str, ...] = (
    *EDGE_SIZED_V2_HASH_INPUTS,
    *MARKET_CONSENSUS_V1_1_HASH_INPUTS,
)


def hash_input_paths(repo_relative: tuple[str, ...]) -> tuple[Path, ...]:
    """Map repo-relative manifest entries to concrete file Paths.

    Entries must live inside ``trader/``; the returned paths are
    anchored next to this module (same resolution the legacy inline
    ``Path(__file__).with_name(...)`` tuples used, so digests are
    byte-for-byte unchanged).
    """
    paths: list[Path] = []
    for entry in repo_relative:
        parts = entry.split("/", 1)
        if len(parts) != 2 or parts[0] != "trader" or not parts[1]:
            raise ValueError(
                f"hash-input manifest entry must be 'trader/<file>', got {entry!r}"
            )
        paths.append(Path(__file__).with_name(parts[1]))
    return tuple(paths)
