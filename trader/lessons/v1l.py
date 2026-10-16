"""#420 V1L: hypothesis-carrier shadow-arm declarations (SSOT).

The V1L experiment charter (issue #420, pre-registered) runs a
SHADOW arm ``v1l-shadow`` = the v1.1.1 live research pipeline with
exactly ONE variable: market-blind lesson-context injection, restricted
to a USER-APPROVED whitelist of hypothesis-carrier lessons.

Key facts (see issue #420 + its approval comment):

- The production flag ``strategy_v2.lesson_context_in_research`` stays
  OFF — flipping it would change the LIVE v1.1.1 research prompts.
  The V1L arm is enabled through the ISOLATED ``[v1l_shadow]`` config
  section instead (never part of ``strategy_v2_config_revision``, so
  the baseline decision identity hash is untouched).
- The carriers are *hypothesis-carriers* per the #420 Regime C 门修订:
  the V1L paired cohort itself is their validation set. Their
  ``support_status`` (currently ``inconclusive``) is exactly what the
  carrier path waives — the readiness checklist exception reads this
  module, not ad-hoc registry state.
- User approval: issue #420 comment issuecomment-6209217864 (AI-selected
  carriers L003 + L006, 2026-10-16).

This module is declaration ONLY — no behavior. The wiring lives in
``trader.lessons.injection`` (whitelist filter), ``trader.k3_dispatch``
/ ``trader.market_blind`` (arm stamping) and ``trader.cli`` (shadow
delegation dispatch).
"""

from __future__ import annotations

#: Canonical arm identity stamped on V1L envelope + ledger rows
#: (distinct from every v1.1.1 live identity — decision fingerprints
#: must never mix the two cohorts).
V1L_ARM_ID = "v1l-shadow"

#: Issue that pre-registers the experiment (charter + decision rule).
V1L_ISSUE = 420

#: The user approval comment that authorized the carrier whitelist.
V1L_CARRIER_APPROVAL = "issuecomment-6209217864"

#: User-approved hypothesis-carrier whitelist (lesson-registry IDs).
#: L003: 中带过度自信校准 (model_calibration, p_trade 0.40–0.50
#: systematically over-forecast) — acts on G1 (Brier/calibration).
#: L006: 高平局场景上浮 (conditional_rate, both teams' prior-season
#: draw rate >30% → draw rate above league baseline, eng.1) — acts on
#: G1+G3.
V1L_HYPOTHESIS_CARRIERS: tuple[str, ...] = ("L003", "L006")

#: Approval citation rendered into readiness-check output / provenance.
V1L_CITATION = (
    f"#{V1L_ISSUE} hypothesis-carrier 路径（用户批准："
    f"{V1L_CARRIER_APPROVAL}）"
)

__all__ = [
    "V1L_ARM_ID",
    "V1L_CARRIER_APPROVAL",
    "V1L_CITATION",
    "V1L_HYPOTHESIS_CARRIERS",
    "V1L_ISSUE",
]
