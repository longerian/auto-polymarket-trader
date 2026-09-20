"""Issue #110 Phase C: calibration provenance + conservative blending.

- ``ForecastProvenance``: complete, explicit provenance block for every
  v2 forecast (model / prompt_hash / config_revision / research schema
  version / calibration_version). Absent calibration is recorded as an
  explicit identity version — never silently faked.
- ``IdentityCalibrator``: the day-0 calibrator (p_calibrated == p_raw)
  with an explicit, auditable version string.
- ``blend_p_trade``: early-stage conservative blend
  ``p_trade = λ * p_calibrated + (1 - λ) * q_mid`` — λ is deterministic
  config/promotion parameter (validated unit fraction), never
  model-decided. p_raw / p_calibrated are always preserved untouched
  so independent-alpha measurement is never lost.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

NonEmptyString = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1)
]
UnitFraction = Decimal


class ForecastProvenance(BaseModel):
    """Complete forecast provenance (issue #110 §3.1).

    R4 (PR #118 P0-3): provenance must be TRUTHFUL. ``model`` is the
    EFFECTIVE producer (a K3→GLM fallback is recorded as GLM, never
    relabeled K3); ``prompt_hash`` is the real versioned prompt
    template hash; ``config_revision`` is the real repo/git revision —
    schema hash/version must never stand in for any of these. The
    optional dispatch-lineage and snapshot-identity fields thread the
    durable receipt + exact persisted market snapshot so every sample
    is replayable.
    """

    model_config = ConfigDict(extra="forbid")

    model: NonEmptyString
    prompt_hash: NonEmptyString
    config_revision: NonEmptyString
    research_schema_version: int = Field(ge=1)
    calibration_version: NonEmptyString
    # requested (routed) model vs effective producer — a GLM fallback
    # keeps requested_model=kimi/kimi-for-coding while model=zai/glm-5.2
    requested_model: str | None = None
    # durable delegation lineage (runs/<id>/delegations.jsonl)
    dispatch_id: str | None = None
    attempt: int | None = None
    fallback_used: bool = False
    # #236 P2-3: TRUTHFUL research regime from the delegation receipt
    # ("B" = feature-snapshot wired at dispatch time, "A" otherwise).
    # None = lineage unavailable; consumers must NOT guess a regime.
    research_regime: str | None = None
    # EXACT persisted market snapshot row the quotes came from (R4
    # snapshot identity: quotes + ts + id from ONE row)
    market_snapshot_id: int | None = None
    # R5 (PR #118 P1-4): the repo CODE revision is kept as its own
    # field — ``config_revision`` above is the canonical identity of
    # the decision-affecting configuration (strategy_v2 hash), so the
    # same git SHA with different knobs never collapses two fitness
    # identities.
    code_revision: str | None = None

    def to_payload(self) -> dict:
        return self.model_dump()


class IdentityCalibrator:
    """Day-0 calibrator: p_calibrated = p_raw, explicitly versioned.

    ``calibration_version`` never lies: until a real versioned
    calibrator exists, every forecast carries ``identity-v0`` so
    downstream sizing knows it is consuming uncalibrated LLM
    probabilities (which therefore must never drive full Kelly).
    """

    version = "identity-v0"
    description = (
        "identity calibration (no versioned calimator yet): "
        "p_calibrated == p_raw; sizing must stay blended/conservative"
    )

    def calibrate(
        self, p_raw: Mapping[str, Decimal]
    ) -> dict[str, Decimal]:
        return dict(p_raw)


def blend_p_trade(
    p_calibrated: Decimal,
    q_mid: Decimal,
    lam: Decimal,
) -> Decimal:
    """Conservative blend toward the market midpoint.

    λ must be a deterministic config value in [0, 1] (validated here
    fail-closed). With λ=0 the trade probability IS the market prior
    (no independent alpha claimed); λ is only raised after measured
    forecast skill justifies it.
    """
    if not (Decimal(0) <= lam <= Decimal(1)):
        raise ValueError(
            f"blend lambda must be a deterministic config in [0,1], got {lam}"
        )
    return lam * p_calibrated + (1 - lam) * q_mid
