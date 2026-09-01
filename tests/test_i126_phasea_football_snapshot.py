"""Issue #126 Phase A (per #138 Stage 2): snapshot contract tests.

Hermetic, deterministic — no network, no provider keys, no real data,
no live DB. Locks the #138 Stage 2 Done Gate:

- snapshot rebuildable deterministically from (fixture, cutoff);
- ``observed_at <= decision_cutoff_at`` enforced;
- unavailable/stale/fetch_failed are legal explicit states;
- Fundamental Lane free of current market/odds leakage;
- ``trader.db`` authority untouched (see separate warehouse tests).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from trader.football.identity import (
    canonical_competition_id,
    canonical_fixture_id,
    canonical_team_id,
)
from trader.football.snapshot import (
    FUNDAMENTAL_FEATURE_KEYS,
    FORBIDDEN_MARKET_KEYS,
    FOOTBALL_SNAPSHOT_HASHES,
    FootballFeatureSnapshotV1,
    Provenance,
    FeatureValue,
    TeamFeatures,
    build_snapshot_from_warehouse,
    canonical_json,
    current_football_snapshot_json_schema,
    finalize_snapshot,
    football_schema_hash,
    football_snapshot_hash,
    football_snapshot_path,
    validate_no_market_leakage,
    write_snapshot_artifact,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-03-14T12:00:00+00:00"
CUTOFF = "2026-03-15T12:00:00+00:00"
KICKOFF = "2026-03-16T15:00:00+00:00"
FX = canonical_fixture_id("eng.1", "2026-03-16", "arsenal", "chelsea")


def _prov(
    observed_at: str = "2026-03-15T06:00:00+00:00",
    fetched_at: str = "2026-03-15T06:00:05+00:00",
    status: str = "fresh",
) -> Provenance:
    return Provenance(
        provider="clubelo",
        provider_entity_id="ARS",
        observed_at=observed_at,
        fetched_at=fetched_at,
        provider_updated_at=None,
        source_status=status,  # type: ignore[arg-type]
        raw_payload_hash="sha256:" + "a" * 64,
    )


def _team(team_id: str, elo: int | None = 1842) -> TeamFeatures:
    return TeamFeatures(
        team_id=team_id,
        elo=FeatureValue(
            value=elo, status="fresh" if elo is not None else "unavailable",
            provenance=_prov(),
        ),
    )


def _snapshot(**overrides) -> FootballFeatureSnapshotV1:
    kwargs = dict(
        fixture_id=FX,
        competition="eng.1",
        kickoff_at=KICKOFF,
        as_of=CUTOFF,
        decision_cutoff_at=CUTOFF,
        home=_team("arsenal"),
        away=_team("chelsea", elo=1775),
    )
    kwargs.update(overrides)
    return FootballFeatureSnapshotV1(**kwargs)


# --- 1. deterministic rebuild from (fixture, cutoff) ----------------------


def _seeded_warehouse(tmp_path: Path) -> FootballWarehouse:
    wh = FootballWarehouse.open(tmp_path / "football.db")
    wh.upsert_competition(
        "eng.1", "Premier League", "England", 1, now=NOW
    )
    for team in ("arsenal", "chelsea"):
        wh.upsert_team(team, team.title(), "England", now=NOW)
    wh.alias_team("football-data", "33", "arsenal")
    wh.upsert_fixture(
        FX,
        "eng.1",
        KICKOFF,
        "arsenal",
        "chelsea",
        provider="football-data",
        provider_fixture_id="2026-03-16-ARS-CHE",
        provider_observed_at=NOW,
        now=NOW,
    )
    wh.record_observation(
        entity_type="team",
        entity_id="arsenal",
        feature_key="elo",
        observed_at="2026-03-15T06:00:00+00:00",
        provider="clubelo",
        provider_entity_id="ARS",
        fetched_at="2026-03-15T06:00:05+00:00",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "a" * 64,
        value_json="1842",
    )
    # A LATER observation that must stay invisible at the cutoff.
    wh.record_observation(
        entity_type="team",
        entity_id="arsenal",
        feature_key="elo",
        observed_at="2026-03-15T18:00:00+00:00",
        provider="clubelo",
        provider_entity_id="ARS",
        fetched_at="2026-03-15T18:00:05+00:00",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "b" * 64,
        value_json="1850",
    )
    # An EARLIER observation that the later one supersedes.
    wh.record_observation(
        entity_type="team",
        entity_id="arsenal",
        feature_key="elo",
        observed_at="2026-03-14T06:00:00+00:00",
        provider="clubelo",
        provider_entity_id="ARS",
        fetched_at="2026-03-14T06:00:05+00:00",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "c" * 64,
        value_json="1830",
    )
    return wh


def test_deterministic_rebuild_same_hash(tmp_path: Path) -> None:
    wh = _seeded_warehouse(tmp_path)
    s1 = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    s2 = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    assert s1.snapshot_hash == s2.snapshot_hash
    assert s1.canonical_payload() == s2.canonical_payload()
    # as_of pinned to the cutoff (not wall clock) — rebuild invariant.
    assert s1.as_of == CUTOFF
    # latest observation at-or-before cutoff wins; later one invisible.
    assert s1.home.elo is not None and s1.home.elo.value == 1842
    # missing features (chelsea) are explicit None, not fabricated.
    assert s2.away.elo is None
    wh.close()


def test_unknown_fixture_rejected(tmp_path: Path) -> None:
    wh = _seeded_warehouse(tmp_path)
    with pytest.raises(KeyError):
        build_snapshot_from_warehouse(wh, "fx-does-not-exist", CUTOFF)
    wh.close()


# --- 2. observed_at <= decision_cutoff_at enforced ------------------------


def test_hindsight_provenance_rejected() -> None:
    late = _prov(observed_at="2026-03-15T13:00:00+00:00")
    bad = FeatureValue(value=1, status="fresh", provenance=late)
    with pytest.raises(ValidationError, match="point-in-time"):
        _snapshot(home=TeamFeatures(team_id="arsenal", elo=bad))


def test_observed_after_fetched_rejected() -> None:
    weird = _prov(
        observed_at="2026-03-15T06:00:10+00:00",
        fetched_at="2026-03-15T06:00:05+00:00",
    )
    bad = FeatureValue(value=1, status="fresh", provenance=weird)
    with pytest.raises(ValidationError, match="fetched_at"):
        _snapshot(weather=bad)


def test_observed_exactly_at_cutoff_is_legal() -> None:
    exact = _prov(observed_at=CUTOFF, fetched_at=CUTOFF)
    ok = FeatureValue(value=21, status="fresh", provenance=exact)
    snap = _snapshot(weather=ok)
    assert snap.weather is not None


# --- 3. unavailable / stale / fetch_failed are legal explicit states ------


@pytest.mark.parametrize(
    "status,value",
    [
        ("unavailable", None),
        ("stale", 1842),
        ("fetch_failed", None),
        ("fresh", 1842),
    ],
)
def test_all_statuses_legal(status: str, value) -> None:
    fv = FeatureValue(
        value=value, status=status, provenance=_prov(status=status)  # type: ignore[arg-type]
    )
    snap = _snapshot(weather=fv)
    assert snap.weather is not None and snap.weather.status == status


@pytest.mark.parametrize("status", ["unavailable", "fetch_failed"])
def test_unknown_status_must_be_valueless(status: str) -> None:
    with pytest.raises(ValidationError, match="must carry value=null"):
        FeatureValue(
            value=0, status=status,  # type: ignore[arg-type]
            provenance=_prov(status=status),
        )


def test_schema_projection_carries_all_statuses() -> None:
    schema = current_football_snapshot_json_schema()
    enum = schema["$defs"]["FeatureValue"]["properties"]["status"]["enum"]
    assert enum == ["fresh", "stale", "unavailable", "fetch_failed"]


# --- 4. Fundamental Lane: no market/odds leakage --------------------------


def test_clean_snapshot_has_no_leakage() -> None:
    assert validate_no_market_leakage(_snapshot()) == []


@pytest.mark.parametrize(
    "leaky",
    [
        {"odds": 2.1},
        {"best_bid": 0.55},
        {"market_consistency": "consistent"},
        {"implied_probability": 0.48},
        {"closing_line": 1.95},
        {"nested": {"bookmaker": "pinnacle"}},
        [{"polymarket_q": 0.5}],
    ],
)
def test_leakage_detected(leaky) -> None:
    findings = validate_no_market_leakage(
        {"fixture": {"home": leaky}}
    )
    assert findings, f"leak {leaky!r} not detected"


def test_forbidden_keys_never_overlap_fundamental_features() -> None:
    # the allowlist itself must be leakage-free by construction
    for key in FUNDAMENTAL_FEATURE_KEYS:
        assert not any(
            banned in key for banned in FORBIDDEN_MARKET_KEYS
        ), key


def test_builder_refuses_leaky_warehouse_value(tmp_path: Path) -> None:
    wh = _seeded_warehouse(tmp_path)
    wh.record_observation(
        entity_type="fixture",
        entity_id=FX,
        feature_key="weather",
        observed_at="2026-03-15T07:00:00+00:00",
        provider="open-meteo",
        provider_entity_id=FX,
        fetched_at="2026-03-15T07:00:05+00:00",
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "d" * 64,
        value_json=json.dumps({"odds": 2.0}),  # leaked INSIDE the value
    )
    with pytest.raises(ValueError, match="market leakage"):
        build_snapshot_from_warehouse(wh, FX, CUTOFF)
    wh.close()


# --- 5. hash determinism / immutability ------------------------------------


def test_snapshot_hash_stable_and_order_independent() -> None:
    snap = _snapshot()
    finalized = finalize_snapshot(snap)
    assert finalized.snapshot_hash == football_snapshot_hash(snap)
    # nulling the hash inside the model does not change the basis
    assert finalized.snapshot_hash == football_snapshot_hash(finalized)
    # different cutoff => different hash (as_of changes with it)
    other = finalize_snapshot(
        _snapshot(
            as_of="2026-03-15T12:30:00+00:00",
            decision_cutoff_at="2026-03-15T12:30:00+00:00",
        )
    )
    assert other.snapshot_hash != finalized.snapshot_hash


def test_schema_snapshot_registered_and_matching() -> None:
    path = football_snapshot_path()
    assert path.is_file(), "missing generated schema snapshot"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["json_schema"] == current_football_snapshot_json_schema()
    assert on_disk["schema_hash"] == FOOTBALL_SNAPSHOT_HASHES[1]
    assert FOOTBALL_SNAPSHOT_HASHES[1] == football_schema_hash()


def test_runtime_constraints_declared_in_schema() -> None:
    schema = current_football_snapshot_json_schema()
    xr = schema.get("x-runtime-constraints", {})
    for name in (
        "point_in_time",
        "no_fake_values",
        "market_blind",
        "deterministic_hash",
    ):
        assert name in xr


# --- artifact writer --------------------------------------------------------


def test_write_snapshot_artifact(tmp_path: Path) -> None:
    snap = finalize_snapshot(_snapshot())
    path = write_snapshot_artifact(
        snap,
        runs_dir=tmp_path / "runs",
        run_id="run-42",
        candidate_key="epl-a-b",
    )
    assert path == (
        tmp_path
        / "runs"
        / "run-42"
        / "context"
        / "epl-a-b-football-v1.json"
    )
    raw = path.read_text(encoding="utf-8")
    # canonical encoding: sorted keys, no spaces
    assert raw == canonical_json(json.loads(raw)) + "\n"
    # round-trips through the validator
    loaded = FootballFeatureSnapshotV1.model_validate(json.loads(raw))
    assert loaded.snapshot_hash == snap.snapshot_hash


def test_extra_fields_forbidden() -> None:
    with pytest.raises(ValidationError):
        FootballFeatureSnapshotV1.model_validate(
            _snapshot().model_dump(mode="json") | {"surprise": 1}
        )
