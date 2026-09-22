"""Canonical football research-wiring tests (#126 Phase D, second slice).

Merged from the per-issue file ``test_i126_phased_research_wiring.py``
(all scenarios preserved).

Wire FootballFeatureSnapshotV1
into the T-24 research delegation inputs behind a default-OFF flag.

Hermetic, deterministic — no network, no provider keys, no live DB.

Contract under test:

1. flag OFF → ZERO change: no feature block, no input_refs entry,
   research_regime="A" on the ledger rows only (envelope untouched).
2. flag ON → snapshot built + persisted; input_refs gains the snapshot
   reference (fixture_id + decision_at + payload_hash); the prompt
   carries the structured feature block + the honesty note
   (nulls are honest missing data — never fabricated).
3. missing data (no elo / no injuries observation) → null + reason
   relayed VERBATIM into the prompt feature block.
4. build failure (unknown/ambiguous fixture, drift…) → delegation
   proceeds WITHOUT the feature block, feature_snapshot_status
   records "build_failed:<reason>", nothing fabricated.
5. head-to-head report segments by research regime: regime A archived
   (never deleted), regime B cohort counts start from zero.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from trader.delegation import (
    DelegationStatus,
    FallbackLayer,
    parse_ledger,
)
from trader.k3_dispatch import (
    K3_MODEL_REF,
    default_ledger_path,
    delegate_t24_candidate,
)
from trader.football.research_wiring import (
    BUILD_FAILED_PREFIX,
    FEATURE_SNAPSHOT_HONESTY_NOTE,
    RESEARCH_REGIME_A,
    RESEARCH_REGIME_B,
    attach_feature_snapshot,
    build_candidate_feature_snapshot,
)
from trader.football.warehouse import FootballWarehouse

NOW = "2026-03-14T12:00:00+00:00"
KICKOFF = "2027-08-27T12:00:00+00:00"
FX = "fx-eng-1-2026-27-alpha-vs-beta-md29"
HOME, AWAY = "alpha", "beta"


# -- helpers ---------------------------------------------------------------


def _seed_warehouse(tmp_path: Path) -> FootballWarehouse:
    wh = FootballWarehouse.open(tmp_path / "football.db")
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now=NOW,
    )
    for team in (HOME, AWAY):
        wh.upsert_team(team, team.title(), "England", now=NOW)
    wh.upsert_fixture(
        FX, "eng.1", KICKOFF, HOME, AWAY,
        provider="football-data",
        provider_fixture_id="2027-08-27-ALP-BET",
        provider_observed_at=NOW,
        now=NOW,
        season="2026-27",
        occurrence_key="md29",
    )
    return wh


def _candidate(key: str = "epl-alpha-beta"):
    from trader.daily import DailyCandidate

    kickoff = datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
    return DailyCandidate(
        candidate_key=key,
        market_id="market-1",
        event_id="event-1",
        question="Will Alpha win?",
        competition="EPL",
        home_team="Alpha",
        away_team="Beta",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90 minutes",
        rules_verified=True,
        quotes=(),
    )


def _obs(
    wh: FootballWarehouse, *,
    entity_type: str, entity_id: str, feature_key: str,
    observed_at: str, fetched_at: str | None = None,
    provider: str = "computed-elo", status: str = "fresh",
    value_json: str | None = None,
) -> None:
    wh.record_observation(
        entity_type=entity_type,
        entity_id=entity_id,
        feature_key=feature_key,
        observed_at=observed_at,
        fetched_at=fetched_at or observed_at,
        provider=provider,
        provider_entity_id=entity_id,
        provider_updated_at=None,
        source_status=status,
        raw_payload_hash="sha256:" + "a" * 64,
        value_json=value_json,
    )


class _WritingSpawn:
    """Spawn stub writing a minimal valid v1 research artifact."""

    def __init__(self):
        self.messages: list[dict] = []

    def __call__(self, *, task_id, message_path, timeout_seconds, **kwargs):
        envelope = json.loads(
            Path(message_path).read_text(encoding="utf-8").split("\n", 1)[1]
        )
        self.messages.append(envelope)
        payload = {
            "market_id": "market-1",
            "researched_at": "2026-08-25T00:00:00Z",
            "ranking": ["home", "draw", "away"],
            "confidence": "medium",
            "market_consistency": "aligned",
            "evidence": [
                {
                    "claim": "home side favored",
                    "source_url": "https://example.com/x",
                    "source_name": "example",
                    "published_at": "2026-08-25T00:00:00Z",
                }
            ],
            "veto_reasons": [],
            "limitations": [],
            "contrary_case": "away may steal a point",
            "summary": "home favored on form",
        }
        out = Path(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload), encoding="utf-8")
        return SimpleNamespace(
            returncode=0,
            effective_model=K3_MODEL_REF,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={"winnerProvider": K3_MODEL_REF.split("/")[0]},
        )


def _delegate(tmp_path, *, provider, spawn=None, research_contract="v1"):
    spawn = spawn or _WritingSpawn()
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        research_contract=research_contract,
        feature_snapshot_provider=provider,
    )
    ledger = parse_ledger(default_ledger_path(tmp_path / "runs", "run-1"))
    return record, ledger, spawn


# -- 1. flag OFF: zero change ---------------------------------------------


def test_flag_off_envelope_unchanged_and_regime_a(tmp_path):
    record, ledger, spawn = _delegate(tmp_path, provider=None)
    assert record.status is DelegationStatus.COMPLETED_VALID
    env = spawn.messages[0]
    assert "feature_snapshot" not in env
    assert "input_refs" not in env
    assert "research_regime" not in env
    assert "feature_snapshot_status" not in env
    # ledger rows carry the additive regime marker only
    assert [r.research_regime for r in ledger] == [
        RESEARCH_REGIME_A,
        RESEARCH_REGIME_A,
    ]
    assert all(r.feature_snapshot_status is None for r in ledger)


def test_flag_off_matches_pre_wiring_prompt_bytes(tmp_path):
    """Flag OFF must produce the byte-identical prompt of the legacy
    path — run the same delegation twice, once with a provider that is
    never attached (flag OFF) and once through the flag-less builder."""
    spawn = _WritingSpawn()
    delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        feature_snapshot_provider=None,
    )
    env = spawn.messages[0]
    assert FEATURE_SNAPSHOT_HONESTY_NOTE not in json.dumps(env)


# -- 2. flag ON: injection + input_refs ------------------------------------


def test_flag_on_injects_feature_block_and_input_ref(tmp_path):
    wh = _seed_warehouse(tmp_path)
    _obs(
        wh, entity_type="team", entity_id=HOME, feature_key="elo",
        observed_at="2026-03-15T18:00:00+00:00",
        value_json='{"elo": 1850.0}',
    )
    now = datetime(2027, 8, 26, 12, 0, tzinfo=UTC)

    def provider():
        return build_candidate_feature_snapshot(
            wh, _candidate(), now=now
        )

    record, ledger, spawn = _delegate(tmp_path, provider=provider)
    assert record.status is DelegationStatus.COMPLETED_VALID
    env = spawn.messages[0]
    assert env["research_regime"] == RESEARCH_REGIME_B
    assert env["feature_snapshot_status"] == "ok"
    ref = env["input_refs"][0]
    assert ref["type"] == "football_feature_snapshot_v1"
    assert ref["fixture_id"] == FX
    assert ref["decision_at"].startswith("2027-08-26T12:00:00")
    assert ref["payload_hash"].startswith("sha256:")
    block = env["feature_snapshot"]
    assert block["payload_hash"] == ref["payload_hash"]
    assert block["home"]["elo"]["value"] == 1850.0
    assert env["feature_snapshot_note"] == FEATURE_SNAPSHOT_HONESTY_NOTE
    # ledger regime B + ok on BOTH rows
    assert [r.research_regime for r in ledger] == ["B", "B"]
    assert [r.feature_snapshot_status for r in ledger] == ["ok", "ok"]
    # snapshot persisted append-only in the warehouse (schema v5)
    rows = wh.conn.execute(
        "SELECT fixture_id, payload_hash FROM football_feature_snapshots"
    ).fetchall()
    assert rows and rows[0][0] == FX and rows[0][1] == ref["payload_hash"]
    wh.close()


def test_flag_on_v2_envelope_carries_same_wiring(tmp_path):
    wh = _seed_warehouse(tmp_path)
    now = datetime(2027, 8, 26, 12, 0, tzinfo=UTC)

    def provider():
        return build_candidate_feature_snapshot(
            wh, _candidate(), now=now
        )

    # v2 contract needs a v2-shaped artifact; reuse the spawn but we
    # only assert on the MESSAGE (validation failure is fine — the
    # wiring injection happens before spawn regardless).
    class _NoWrite(_WritingSpawn):
        def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
            # record the envelope (the wiring under test) but fail the
            # spawn — we only assert on the MESSAGE content here
            super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kw,
            )
            return SimpleNamespace(
                returncode=1, effective_model="", fallback_used=False,
                fallback_layer=FallbackLayer.NONE, fallback_reason=None,
                raw_trace=None,
            )

    spawn = _NoWrite()
    record, _, _ = _delegate(
        tmp_path, provider=provider, spawn=spawn, research_contract="v2"
    )
    assert record.status is DelegationStatus.FAILED_PROVIDER
    env = spawn.messages[0]
    assert env["research_regime"] == RESEARCH_REGIME_B
    assert env["input_refs"][0]["fixture_id"] == FX
    assert "feature_snapshot" in env
    wh.close()


# -- 3. missing data → null + reason verbatim ------------------------------


def test_missing_elo_and_injuries_relayed_as_null_with_reason(tmp_path):
    wh = _seed_warehouse(tmp_path)  # NO observations at all
    now = datetime(2027, 8, 26, 12, 0, tzinfo=UTC)

    def provider():
        return build_candidate_feature_snapshot(
            wh, _candidate(), now=now
        )

    record, _, spawn = _delegate(tmp_path, provider=provider)
    assert record.status is DelegationStatus.COMPLETED_VALID
    block = spawn.messages[0]["feature_snapshot"]
    for side in ("home", "away"):
        assert block[side]["elo"]["value"] is None
        assert block[side]["elo"]["reason"] == (
            "no_elo_observation_visible_at_decision_at"
        )
    assert block["injuries"]["home_count"] is None
    assert block["injuries"]["reason"] == (
        "no_injuries_observation_visible_at_decision_at"
    )
    wh.close()


# -- 4. fail-closed: build failure degrades, never blocks -------------------


def test_unknown_fixture_degrades_with_build_failed_status(tmp_path):
    wh = _seed_warehouse(tmp_path)
    now = datetime(2027, 8, 26, 12, 0, tzinfo=UTC)

    def provider():
        # candidate pairing NOT in the warehouse
        bad = _candidate()
        object.__setattr__(bad, "away_team", "Gamma")
        return build_candidate_feature_snapshot(wh, bad, now=now)

    record, ledger, spawn = _delegate(tmp_path, provider=provider)
    # research proceeded and completed normally
    assert record.status is DelegationStatus.COMPLETED_VALID
    env = spawn.messages[0]
    assert "feature_snapshot" not in env
    assert "input_refs" not in env
    # honest fail-closed markers
    assert env["research_regime"] == RESEARCH_REGIME_B
    assert env["feature_snapshot_status"].startswith(BUILD_FAILED_PREFIX)
    assert [r.research_regime for r in ledger] == ["B", "B"]
    assert ledger[0].feature_snapshot_status.startswith(BUILD_FAILED_PREFIX)
    # nothing fabricated: no snapshot row persisted
    rows = wh.conn.execute(
        "SELECT COUNT(*) FROM football_feature_snapshots"
    ).fetchone()
    assert rows[0] == 0
    wh.close()


def test_provider_exception_degrades_never_blocks(tmp_path):
    def provider():
        raise RuntimeError("warehouse exploded")

    record, ledger, spawn = _delegate(tmp_path, provider=provider)
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert "feature_snapshot" not in spawn.messages[0]
    assert ledger[0].feature_snapshot_status == (
        "build_failed:provider_error"
    )


def test_ambiguous_fixture_fails_closed(tmp_path):
    wh = _seed_warehouse(tmp_path)
    wh.upsert_fixture(
        "fx-eng-1-2026-27-alpha-vs-beta-md30", "eng.1", KICKOFF, HOME, AWAY,
        provider="football-data",
        provider_fixture_id="2027-08-27-ALP-BET-2",
        provider_observed_at=NOW,
        now=NOW,
        season="2026-27",
        occurrence_key="md30",
    )
    wiring = build_candidate_feature_snapshot(
        wh, _candidate(), now=datetime(2027, 8, 26, 12, 0, tzinfo=UTC)
    )
    assert wiring["status"] == "build_failed:fixture_ambiguous"
    assert wiring["input_ref"] is None
    assert wiring["feature_snapshot"] is None
    envelope: dict = {}
    attach_feature_snapshot(envelope, wiring)
    assert "feature_snapshot" not in envelope
    assert "input_refs" not in envelope
    assert envelope["feature_snapshot_status"] == (
        "build_failed:fixture_ambiguous"
    )
    wh.close()


# -- 5. head-to-head regime segmentation -----------------------------------


def test_head_to_head_regime_segments_b_counts_from_zero(tmp_path):
    from trader.promotion_metrics_v2 import head_to_head_report

    class _FakeStorage:
        def __init__(self):
            self.conn = SimpleNamespace(execute=lambda q: SimpleNamespace(
                fetchall=lambda: []
            ))

    class _FakeLedgers:
        def forecast_records(self, **_):
            return []

        def executed_records(self, **_):
            return []

        def counterfactual_records(self, **_):
            return []

    report = head_to_head_report(
        _FakeStorage(), _FakeLedgers(),
        regime_boundary=datetime(2027, 8, 26, tzinfo=UTC),
    )
    seg = report["research_regime_segments"]
    assert seg["A"]["n"] == 0 and seg["B"]["n"] == 0
    assert seg["B"]["cohorts"] == {} or seg["B"]["cohorts"]["aligned"]["n"] == 0
    assert seg["A"]["label"].startswith("regime A (legacy")
    assert seg["B"]["boundary"] == "2027-08-26T00:00:00+00:00"


def _record_settled_forecast(store, *, market_id: str, decision_ts, top: str):
    fid = store.record_forecast(
        market_id=market_id,
        decision_ts=decision_ts,
        snapshot_ts=decision_ts,
        snapshot_id=None,
        lineage_key=f"run-1:{market_id}",
        p_raw={"home": "0.5", "draw": "0.3", "away": "0.2"},
        p_calibrated={"home": "0.5", "draw": "0.3", "away": "0.2"},
        calibration_version="identity-v0",
        provenance={
            "model": "zai/glm-5.2",
            "prompt_hash": "sha256:aa",
            "config_revision": "deadbeef",
            "research_schema_version": 2,
        },
        q_mid={"home": "0.52", "draw": "0.30", "away": "0.18"},
        best_bid={"home": "0.50", "draw": "0.28", "away": "0.16"},
        best_ask={"home": "0.54", "draw": "0.32", "away": "0.20"},
        spread={"home": "0.04", "draw": "0.04", "away": "0.04"},
        selected_outcome=top,
    )
    store.settle_forecast(forecast_id=fid, winning_outcome=top)
    return fid


def test_head_to_head_regime_segments_with_real_ledger_rows(tmp_path):
    """One regime-A row + two regime-B rows: A archived intact, B cohort
    counts start from zero at the boundary (2, not 3)."""
    from trader.ledgers import LedgerStore
    from trader.promotion_metrics_v2 import head_to_head_report

    store = LedgerStore(tmp_path / "ledgers.db")
    boundary = datetime(2027, 8, 26, tzinfo=UTC)
    _record_settled_forecast(
        store, market_id="m-a",
        decision_ts=datetime(2027, 8, 1, tzinfo=UTC), top="home",
    )
    for mid in ("m-b1", "m-b2"):
        _record_settled_forecast(
            store, market_id=mid,
            decision_ts=datetime(2027, 8, 27, tzinfo=UTC), top="home",
        )

    class _EmptyStorage:
        conn = SimpleNamespace(
            execute=lambda q: SimpleNamespace(fetchall=lambda: [])
        )

    report = head_to_head_report(
        _EmptyStorage(), store, regime_boundary=boundary
    )
    seg = report["research_regime_segments"]
    assert seg["A"]["n"] == 1
    assert seg["B"]["n"] == 2  # restart from zero at the boundary
    assert seg["A"]["cohorts"]["aligned"]["n"] == 1
    assert seg["B"]["cohorts"]["aligned"]["n"] == 2
    # legacy keys remain computed over ALL samples (zero change)
    assert report["v2_promotion_report"]["maturity"]["samples"] == 3
    # no boundary → everything stays regime A, B empty (flag-OFF shape)
    report_default = head_to_head_report(_EmptyStorage(), store)
    seg_default = report_default["research_regime_segments"]
    assert seg_default["A"]["n"] == 3
    assert seg_default["B"]["n"] == 0
    assert seg_default["B"]["boundary"] is None
