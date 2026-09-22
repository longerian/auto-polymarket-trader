"""Canonical football snapshot contract tests (#126 Phase A, per #138 Stage 2).

Merged from the per-issue file ``test_i126_phasea_football_snapshot.py``
(all scenarios preserved).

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
    SnapshotArtifactConflictError,
    TeamFeatures,
    build_snapshot_from_warehouse,
    canonical_json,
    current_football_snapshot_json_schema,
    finalize_snapshot,
    football_schema_hash,
    football_snapshot_hash,
    football_snapshot_path,
    load_football_snapshot,
    validate_no_market_leakage,
    write_snapshot_artifact,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-03-14T12:00:00+00:00"
CUTOFF = "2026-03-15T12:00:00+00:00"
KICKOFF = "2026-03-16T15:00:00+00:00"
FX = canonical_fixture_id(
    "eng.1", "arsenal", "chelsea", season="2026-27",
    occurrence_key="md-29",
)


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
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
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
        season="2026-27",
        occurrence_key="md-29",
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


# --- PR #140 review regressions (P0-1 / P0-2 / P1) -------------------------


def test_fetched_after_cutoff_rejected_at_model_level() -> None:
    """P0-1: acquisition boundary enforced by the Pydantic contract.

    observed_at before the cutoff, fetched_at after it — the snapshot
    validator must refuse the artifact even if the warehouse filter
    were bypassed.
    """
    late_fetch = _prov(
        observed_at="2026-03-15T06:00:00+00:00",
        fetched_at="2026-03-15T13:00:00+00:00",  # > cutoff 12:00
    )
    bad = FeatureValue(value=21, status="fresh", provenance=late_fetch)
    with pytest.raises(ValidationError, match="fetched_at"):
        _snapshot(weather=bad)


def test_provider_stamp_cannot_substitute_for_acquisition() -> None:
    """P0-1: provider_updated_at is provenance only.

    A pre-cutoff provider stamp cannot legitimize a post-cutoff fetch.
    """
    sneaky = Provenance(
        provider="clubelo",
        provider_entity_id="ARS",
        observed_at="2026-03-15T06:00:00+00:00",
        fetched_at="2026-03-15T13:00:00+00:00",
        provider_updated_at="2026-03-15T06:00:00+00:00",  # early stamp
        source_status="fresh",
        raw_payload_hash="sha256:" + "a" * 64,
    )
    bad = FeatureValue(value=21, status="fresh", provenance=sneaky)
    with pytest.raises(ValidationError, match="fetched_at"):
        _snapshot(weather=bad)


def test_timestamps_normalized_to_canonical_utc() -> None:
    """P0-1: nonzero offsets are canonicalized on the model itself."""
    offset_prov = _prov(
        observed_at="2026-03-15T14:00:00+03:00",  # = 11:00 UTC
        fetched_at="2026-03-15T14:00:10+03:00",
    )
    assert offset_prov.observed_at == "2026-03-15T11:00:00+00:00"
    assert offset_prov.fetched_at == "2026-03-15T11:00:10+00:00"
    with pytest.raises(ValidationError):
        _prov(observed_at="2026-03-15T06:00:00", fetched_at="2026-03-15T06:00:05")


def test_fetched_after_cutoff_hidden_in_snapshot_rebuild(tmp_path) -> None:
    """P0-1: warehouse-level boundary flows into the snapshot."""
    wh = _seeded_warehouse(tmp_path)
    wh.record_observation(
        entity_type="team",
        entity_id="chelsea",
        feature_key="elo",
        observed_at="2026-03-15T06:00:00+00:00",
        provider="clubelo",
        provider_entity_id="CHE",
        fetched_at="2026-03-15T13:00:00+00:00",  # acquired after cutoff
        provider_updated_at=None,
        source_status="fresh",
        raw_payload_hash="sha256:" + "7" * 64,
        value_json="1775",
    )
    snap = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    assert snap.away.elo is None  # hindsight value invisible
    wh.close()


def test_schema_version_locked_to_v1() -> None:
    """P0-2: a v1 model can never carry schema_version=2."""
    payload = finalize_snapshot(_snapshot()).model_dump(mode="json")
    payload["schema_version"] = 2
    with pytest.raises(ValidationError):
        FootballFeatureSnapshotV1.model_validate(payload)


def test_tampered_snapshot_hash_rejected() -> None:
    """P0-2: keep the old hash after editing the payload -> fail closed."""
    finalized = finalize_snapshot(_snapshot())
    payload = finalized.model_dump(mode="json")
    payload["home"]["team_id"] = "tottenham"  # tamper, hash untouched
    with pytest.raises(ValidationError, match="mismatch"):
        FootballFeatureSnapshotV1.model_validate(payload)


def test_load_snapshot_tamper_fail_closed(tmp_path: Path) -> None:
    """P0-2: the canonical loader refuses tampered artifacts and
    unfinalized (hash-less) payloads alike."""
    finalized = finalize_snapshot(_snapshot())
    path = write_snapshot_artifact(
        finalized, runs_dir=tmp_path / "runs", run_id="r1",
        candidate_key="k",
    )
    loaded = load_football_snapshot(path)
    assert loaded.snapshot_hash == finalized.snapshot_hash
    # tamper the artifact bytes, keep the recorded hash
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["home"]["team_id"] = "tottenham"
    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(ValidationError, match="mismatch"):
        load_football_snapshot(tampered)
    # unfinalized payload (snapshot_hash=None) is not loadable evidence
    with pytest.raises(ValueError, match="snapshot_hash"):
        load_football_snapshot(_snapshot().model_dump(mode="json"))


def test_artifact_writer_immutable_and_idempotent(tmp_path: Path) -> None:
    """P0-2: same bytes -> NOOP; different bytes -> refuse overwrite."""
    finalized = finalize_snapshot(_snapshot())
    kwargs = dict(runs_dir=tmp_path / "runs", run_id="r1", candidate_key="k")
    p1 = write_snapshot_artifact(finalized, **kwargs)
    first_stat = p1.stat()
    p2 = write_snapshot_artifact(finalized, **kwargs)  # idempotent NOOP
    assert p1 == p2 and p1.read_bytes() == p2.read_bytes()
    assert p1.stat().st_mtime_ns == first_stat.st_mtime_ns  # untouched
    # a different snapshot (different cutoff) must NOT overwrite it
    other = finalize_snapshot(
        _snapshot(
            as_of="2026-03-15T12:30:00+00:00",
            decision_cutoff_at="2026-03-15T12:30:00+00:00",
        )
    )
    with pytest.raises(SnapshotArtifactConflictError):
        write_snapshot_artifact(other, **kwargs)
    # original evidence intact
    assert load_football_snapshot(p1).snapshot_hash == finalized.snapshot_hash


def test_status_must_match_provenance_source_status() -> None:
    """P1-1: fresh-looking value on fetch_failed provenance -> rejected."""
    with pytest.raises(ValidationError, match="source_status"):
        FeatureValue(
            value=1842,
            status="fresh",
            provenance=_prov(status="fetch_failed"),
        )
    # the mirrored direction is rejected too
    with pytest.raises(ValidationError, match="source_status"):
        FeatureValue(
            value=None,
            status="fetch_failed",
            provenance=_prov(status="fresh"),
        )


@pytest.mark.parametrize("bad_hash", ["md5:abcd", "sha256:xyz", "", "a" * 72])
def test_hash_format_locked(bad_hash: str) -> None:
    """P1-2: raw_payload_hash / snapshot_hash are sha256:<64 hex>."""
    with pytest.raises(ValidationError):
        Provenance(
            provider="clubelo",
            provider_entity_id="ARS",
            observed_at="2026-03-15T06:00:00+00:00",
            fetched_at="2026-03-15T06:00:05+00:00",
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash=bad_hash,
        )
    payload = finalize_snapshot(_snapshot()).model_dump(mode="json")
    payload["snapshot_hash"] = bad_hash
    with pytest.raises(ValidationError):
        FootballFeatureSnapshotV1.model_validate(payload)


def test_snapshot_rebuild_uses_kickoff_known_at_cutoff(tmp_path: Path) -> None:
    """P0-3: historical rebuild pins the kickoff visible at the cutoff,
    not today's latest value (hermetic across a cross-day reschedule)."""
    wh = _seeded_warehouse(tmp_path)
    old = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    assert old.kickoff_at == KICKOFF
    RESCHEDULE_SEEN_AT = "2026-03-15T13:00:00+00:00"
    NEW_KICKOFF = "2026-03-18T15:00:00+00:00"
    wh.upsert_fixture(
        FX,
        "eng.1",
        NEW_KICKOFF,
        "arsenal",
        "chelsea",
        provider="football-data",
        provider_fixture_id="2026-03-16-ARS-CHE",
        provider_observed_at=RESCHEDULE_SEEN_AT,
        now=RESCHEDULE_SEEN_AT,
        season="2026-27",
        occurrence_key="md-29",
    )
    # same canonical fixture id, pre-reschedule cutoff -> OLD kickoff
    old_again = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    assert old_again.kickoff_at == KICKOFF
    assert old_again.snapshot_hash == old.snapshot_hash  # byte-identical
    # post-reschedule cutoff -> NEW kickoff, different hash
    new = build_snapshot_from_warehouse(
        wh, FX, "2026-03-16T12:00:00+00:00"
    )
    assert new.kickoff_at == NEW_KICKOFF
    assert new.snapshot_hash != old.snapshot_hash
    wh.close()


# --- PR #140 R3 final review regressions (P0-6 / P1-3) ---------------------


def test_refetched_observation_never_rewrites_history(tmp_path: Path) -> None:
    """P0-6: append-only acquisitions keep (fixture, cutoff) rebuilds
    deterministic across a re-fetch that would have overwritten A.

    1. write pre-cutoff observation A, build snapshot/hash A;
    2. re-fetch the same provider fact (same observed_at, later
       fetched_at, different payload) -> appended as B, never an
       in-place update of A;
    3. rebuilding the OLD cutoff is byte-identical (same hash A);
    4. a later cutoff deterministically sees B;
    5. replaying the exact acquisition A is a NOOP (no drift).
    """
    wh = _seeded_warehouse(tmp_path)

    def _obs(**overrides):
        kwargs = dict(
            entity_type="fixture",
            entity_id=FX,
            feature_key="weather",
            observed_at="2026-03-15T08:00:00+00:00",
            provider="open-meteo",
            provider_entity_id=FX,
            fetched_at="2026-03-15T08:00:05+00:00",
            provider_updated_at=None,
            source_status="fresh",
            raw_payload_hash="sha256:" + "1" * 64,
            value_json=json.dumps({"temp_c": 11}),
        )
        kwargs.update(overrides)
        return kwargs

    # 1. pre-cutoff acquisition A
    wh.record_observation(**_obs())
    a = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    assert a.weather is not None and a.weather.value == {"temp_c": 11}

    # 2. re-fetch: same provider + same observed_at, later fetch, new
    # payload — must be a NEW acquisition row, not a rewrite of A
    wh.record_observation(**_obs(
        fetched_at="2026-03-15T13:00:00+00:00",
        raw_payload_hash="sha256:" + "2" * 64,
        value_json=json.dumps({"temp_c": 19}),
    ))
    rows = wh.conn.execute(
        "SELECT fetched_at FROM feature_observations "
        "WHERE entity_type='fixture' AND entity_id=? "
        "AND feature_key='weather' ORDER BY fetched_at",
        (FX,),
    ).fetchall()
    assert [r[0] for r in rows] == [
        "2026-03-15T08:00:05+00:00",
        "2026-03-15T13:00:00+00:00",
    ]

    # 3. old cutoff rebuild: byte-identical to pre-refetch hash A
    again = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    assert again.canonical_payload() == a.canonical_payload()
    assert again.snapshot_hash == a.snapshot_hash
    assert again.weather.value == {"temp_c": 11}

    # 4. later cutoff deterministically sees the re-fetched value B
    later = build_snapshot_from_warehouse(
        wh, FX, "2026-03-15T14:00:00+00:00"
    )
    assert later.weather is not None
    assert later.weather.value == {"temp_c": 19}
    assert later.snapshot_hash != a.snapshot_hash

    # 5. exact replay of acquisition A is an idempotent NOOP
    count = wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations"
    ).fetchone()[0]
    wh.record_observation(**_obs())
    assert wh.conn.execute(
        "SELECT COUNT(*) FROM feature_observations"
    ).fetchone()[0] == count
    final = build_snapshot_from_warehouse(wh, FX, CUTOFF)
    assert final.snapshot_hash == a.snapshot_hash
    wh.close()


def test_unfinalized_snapshot_rejected_by_writer(tmp_path: Path) -> None:
    """P1-3: snapshot_hash=None must never hit disk as evidence."""
    unfinalized = _snapshot()  # snapshot_hash is None
    assert unfinalized.snapshot_hash is None
    with pytest.raises(ValueError, match="snapshot_hash"):
        write_snapshot_artifact(
            unfinalized,
            runs_dir=tmp_path / "runs",
            run_id="r1",
            candidate_key="k",
        )
    # nothing was written
    assert not (tmp_path / "runs" / "r1").exists()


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
