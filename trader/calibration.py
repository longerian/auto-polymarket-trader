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
    """Complete forecast provenance (issue #110 §3.1)."""

    model_config = ConfigDict(extra="forbid")

    model: NonEmptyString
    prompt_hash: NonEmptyString
    config_revision: NonEmptyString
    research_schema_version: int = Field(ge=1)
    calibration_version: NonEmptyString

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
