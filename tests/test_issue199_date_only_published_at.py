"""Issue #199: date-only / naive published_at must not block finalize.

Root cause (run 20260912T120522Z, m009): the research model submitted
``published_at: "2026-09-12"`` (date-only). Pydantic parsed it as a
naive datetime, and ``storage._assessment_json`` → ``_utc_datetime``
raised ``ValueError("timestamp must be timezone-aware")`` during
finalize_t24 — one bad candidate blocked the ENTIRE run (14 candidates).

Fix contract (two layers):
- 治本 (write side): ``load_research_v2`` / ``load_research_v2_payload``
  reject naive ``researched_at`` / ``evidence[].published_at``
  fail-closed as ``ResearchV2Error`` (→ schema_invalid in k3_dispatch),
  and the v2 JSON schema declares the constraint
  (``x-runtime-constraints`` + description, #118 pattern).
- 止血 (read side): ``storage._assessment_json`` normalizes naive
  timestamps to UTC with a loud warning instead of raising, so
  historical artifacts can still finalize. All other ``_utc_datetime``
  call sites keep strict fail-closed semantics.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime

import pytest

from trader.research_v2 import (
    ResearchV2Error,
    current_research_v2_json_schema,
    load_research_v2_payload,
)
from trader.storage import _assessment_json
from trader.models import Evidence, ResearchAssessment

VALID_PAYLOAD: dict = {
    "market_id": "m-001",
    "researched_at": "2026-08-29T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.5", "draw": "0.3", "away": "0.2"},
    "confidence": "medium",
    "evidence": [
        {
            "claim": "home side has full squad",
            "source_url": "https://example.com/news",
            "source_name": "Example",
        }
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away counterattack risk",
    "summary": "home favorite",
}


def _payload(**changes) -> dict:
    payload = copy.deepcopy(VALID_PAYLOAD)
    payload["evidence"][0]["published_at"] = "2026-09-12T10:00:00+00:00"
    for key, value in changes.items():
        payload[key] = value
    return payload


# --- write side: fail-closed at the v2 load boundary ----------------------


def test_date_only_published_at_rejected() -> None:
    payload = _payload()
    payload["evidence"][0]["published_at"] = "2026-09-12"
    with pytest.raises(ResearchV2Error, match=r"timezone-aware"):
        load_research_v2_payload(payload)


def test_naive_datetime_published_at_rejected() -> None:
    payload = _payload()
    payload["evidence"][0]["published_at"] = "2026-09-12T10:00:00"
    with pytest.raises(ResearchV2Error, match=r"published_at"):
        load_research_v2_payload(payload)


def test_naive_researched_at_rejected() -> None:
    payload = _payload(researched_at="2026-09-12T10:00:00")
    with pytest.raises(ResearchV2Error, match=r"researched_at"):
        load_research_v2_payload(payload)


def test_timezone_aware_published_at_accepted() -> None:
    assessment = load_research_v2_payload(_payload())
    assert assessment.evidence[0].published_at is not None
    assert assessment.evidence[0].published_at.utcoffset() is not None


def test_none_published_at_rejected() -> None:
    # Issue #195: null published_at is now rejected at the boundary —
    # discovery-side pre-cutoff filtering fail-closes on missing
    # values (UNJUDGEABLE_NO_PRE_CUTOFF_EVIDENCE), so accepting null
    # here would silently produce permanently unjudgeable cases
    # (2026-09-12 T24 cohort: 15 cases lost this way).
    payload = _payload()
    payload["evidence"][0].pop("published_at", None)
    with pytest.raises(ResearchV2Error, match=r"published_at is required"):
        load_research_v2_payload(payload)


# --- schema declares the constraint (#118 x-runtime-constraints pattern) --


def test_schema_declares_timezone_aware_constraint() -> None:
    schema = current_research_v2_json_schema()
    researched_at = schema["properties"]["researched_at"]
    published_at = schema["properties"]["evidence"]["items"]["properties"][
        "published_at"
    ]
    for node in (researched_at, published_at):
        assert node["x-runtime-constraints"] == {
            "required": "non-null",
            "timezone-aware": "required",
        }
        assert "timezone-aware" in node["description"]
        assert "x-runtime-constraints" in node["description"]


# --- read side: stopgap normalization in _assessment_json -----------------


def _assessment(published_at: datetime | None) -> ResearchAssessment:
    return ResearchAssessment(
        market_id="m-001",
        researched_at=datetime(2026, 9, 12, 12, 0, 0),  # deliberately naive
        ranking=("home", "draw", "away"),
        confidence="medium",
        market_consistency="aligned",
        evidence=(
            Evidence(
                claim="claim",
                source_url="https://example.com",
                source_name="Example",
                published_at=published_at,
            ),
        ),
        contrary_case="risk",
        summary="summary",
    )


def test_assessment_json_normalizes_naive_timestamps(caplog) -> None:
    with caplog.at_level("WARNING"):
        payload = json.loads(
            _assessment_json(_assessment(datetime(2026, 9, 12, 0, 0, 0)))
        )
    # naive published_at no longer raises; normalized to UTC midnight
    assert payload["evidence"][0]["published_at"] == "2026-09-12T00:00:00Z"
    assert payload["researched_at"] == "2026-09-12T12:00:00Z"
    # not silent: a warning was logged
    assert "#199" in caplog.text
    assert "published_at" in caplog.text


def test_assessment_json_keeps_aware_timestamps() -> None:
    payload = json.loads(
        _assessment_json(
            _assessment(datetime(2026, 9, 12, 10, 0, 0, tzinfo=UTC))
        )
    )
    assert payload["evidence"][0]["published_at"] == "2026-09-12T10:00:00Z"


def test_assessment_json_handles_none_published_at() -> None:
    payload = json.loads(_assessment_json(_assessment(None)))
    assert payload["evidence"][0]["published_at"] is None
