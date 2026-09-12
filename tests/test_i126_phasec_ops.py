"""Issue #126 Phase C ops: decoupled injuries/lineups scheduling tests.

Hermetic — NO network, NO real key, NO real .env.local: every
transport is an injected fake; CI stays green with zero quota spend.

Locks the ops contract (user-approved plan):

- tier budget split: injuries <= 10 req/day, lineups <= 8 req/day —
  a layer over budget SKIPS remaining fixtures (counted, no error)
  and never affects the other layer's same-day execution;
- script-enforced daily hard cap of 80 req across both layers:
  at/over the cap the WHOLE layer is skipped;
- lineups single-fixture dedup: a fresh lineups observation for the
  UTC day means no quota is spent again (unpublished 'unavailable'
  observations deliberately retry);
- target selection: kickoff window (36h injuries / 90min lineups),
  big-five competition scope, no-alias fixtures skipped and counted;
- degradation contract: all-fail / missing-key paths exit CLEAN
  (exit 0, observable status, never a traceback, never exit 1).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import api_football_ops as ops  # noqa: E402

from trader.football.providers.base import (  # noqa: E402
    ProviderFetchError,
    raw_payload_hash,
)
from trader.football.snapshot import canonical_json  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402

NOW = "2026-09-12T10:30:00+00:00"  # a UTC fixture-day
FAKE_KEY = "test-only-key-never-real"  # hermetic; never a live secret


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    monkeypatch.delenv("API_FOOTBALL_KEY", raising=False)
    # never bridge a stray .env.local from any checkout
    monkeypatch.setattr(ops, "_load_env_local_key", lambda: None)


@pytest.fixture()
def wh(tmp_path: Path) -> FootballWarehouse:
    warehouse = FootballWarehouse.open(tmp_path / "football.db")
    warehouse.upsert_competition(
        "eng.1", "Premier League", kind="league", country="eng",
        tier=1, now=NOW,
    )
    warehouse.upsert_competition(
        "esp.1", "La Liga", kind="league", country="esp",
        tier=1, now=NOW,
    )
    warehouse.upsert_competition(
        "eng.2", "Championship", kind="league", country="eng",
        tier=2, now=NOW,
    )
    yield warehouse
    warehouse.close()


def _add_fixture(
    wh, fid: str, comp: str, kickoff: str, *, now: str = NOW
) -> None:
    home, away = fid.split("-vs-")
    wh.upsert_fixture(
        fid,
        comp,
        kickoff,
        f"team-{home}",
        f"team-{away}",
        provider="football-data",
        provider_fixture_id=None,
        provider_observed_at=now,
        now=now,
        season="2025-26",
        occurrence_key="md-1",
    )


def _add_alias(wh, provider_fid: str, canonical_fid: str) -> None:
    wh.alias_fixture("api-football", provider_fid, canonical_fid)


def _ledger(tmp_path: Path, *, used: int = 0, now: str = NOW):
    from trader.football.providers.api_football import QuotaLedger

    path = tmp_path / "quota.json"
    if used:
        day = ops.utc_today(now)
        path.write_text(
            json.dumps({"version": 1, "days": {day: used}}),
            encoding="utf-8",
        )
    return QuotaLedger(path, now=now)


def _payload(provider_fid: str, kind: str, *, empty: bool = False) -> str:
    if kind == "injuries":
        return json.dumps(
            {
                "get": "injuries",
                "parameters": {"fixture": provider_fid},
                "errors": [],
                "results": 0 if empty else 1,
                "response": []
                if empty
                else [
                    {
                        "player": {"id": 1, "name": "P",
                                   "type": "Missing Feature",
                                   "reason": "Knee"},
                        "team": {"id": 42, "name": "Arsenal"},
                        "fixture": {"id": int(provider_fid)},
                    }
                ],
            }
        )
    side = {
        "team": {"id": 42, "name": "Arsenal"},
        "formation": "4-3-3",
        "startXI": [
            {
                "player": {"id": i, "name": f"P{i}"},
                "number": i,
                "pos": "GK" if i == 0 else "MF",
            }
            for i in range(11)
        ],
    }
    return json.dumps(
        {
            "get": "lineups",
            "parameters": {"fixture": provider_fid},
            "errors": [],
            "results": 0 if empty else 2,
            "response": [] if empty else [side, dict(side)],
        }
    )


class FakeFetch:
    """Hermetic transport: canned payloads, records every call."""

    def __init__(self, payloads: dict[str, str] | None = None):
        self.payloads = payloads or {}
        self.calls: list[str] = []

    def __call__(self, url: str, headers: dict) -> str:
        self.calls.append(url)
        if url not in self.payloads:
            raise ProviderFetchError(f"GET {url} failed: test outage")
        return self.payloads[url]


def _seed_standard_world(wh) -> None:
    """Six fixtures around NOW with mixed scope/alias/window state."""
    # A: eng.1, +2h — injuries window only, aliased
    _add_fixture(
        wh, "fx-eng-1-2025-26-aaa-vs-bbb-md-1", "eng.1",
        "2026-09-12T12:30:00+00:00",
    )
    _add_alias(wh, "1001", "fx-eng-1-2025-26-aaa-vs-bbb-md-1")
    # B: eng.1, +45min — both windows, NO alias
    _add_fixture(
        wh, "fx-eng-1-2025-26-ccc-vs-ddd-md-1", "eng.1",
        "2026-09-12T11:15:00+00:00",
    )
    # C: eng.1, +2min — lineups window, aliased
    _add_fixture(
        wh, "fx-eng-1-2025-26-eee-vs-fff-md-1", "eng.1",
        "2026-09-12T10:32:00+00:00",
    )
    _add_alias(wh, "1003", "fx-eng-1-2025-26-eee-vs-fff-md-1")
    # D: esp.1, +40min — in scope, aliased (big-five non-eng check)
    _add_fixture(
        wh, "fx-esp-1-2025-26-ggg-vs-hhh-md-1", "esp.1",
        "2026-09-12T11:10:00+00:00",
    )
    _add_alias(wh, "1004", "fx-esp-1-2025-26-ggg-vs-hhh-md-1")
    # E: eng.2 (tier 2 — OUT of scope), +40min, aliased
    _add_fixture(
        wh, "fx-eng-2-2025-26-iii-vs-jjj-md-1", "eng.2",
        "2026-09-12T11:10:00+00:00",
    )
    _add_alias(wh, "1005", "fx-eng-2-2025-26-iii-vs-jjj-md-1")
    # F: eng.1, +50h — outside both windows, aliased
    _add_fixture(
        wh, "fx-eng-1-2025-26-kkk-vs-lll-md-1", "eng.1",
        "2026-09-14T12:30:00+00:00",
    )
    _add_alias(wh, "1006", "fx-eng-1-2025-26-kkk-vs-lll-md-1")


# -- target selection: window / scope / alias -------------------------------


def test_time_window_scope_and_alias_selection(wh, tmp_path):
    import trader.football.providers.api_football as af

    _seed_standard_world(wh)
    fetch = FakeFetch(
        {
            af.injuries_url(pid): _payload(pid, "injuries")
            for pid in ("1001", "1003", "1004")
        }
    )
    fetch.payloads.update(
        {
            af.lineups_url(pid): _payload(pid, "lineups")
            for pid in ("1003", "1004")
        }
    )
    ledger = _ledger(tmp_path)

    inj = ops.run_layer(
        wh, layer="injuries", now=NOW, api_key=FAKE_KEY,
        ledger=ledger, fetch=fetch,
    )
    # window 36h: A (+2h) and B (+45min) qualify; C/D kickoff after
    # is also within 36h! Everything eng.1/esp.1 inside 36h is a
    # target — the 90-min lineups window is the narrow one.
    # Targets: B(no alias), C, D, A  ->  3 aliased, 1 skipped_no_alias
    assert inj.skipped_no_alias == 1
    assert inj.attempted == 3
    assert inj.successful == 3
    assert inj.skipped_budget == 0
    assert inj.failed == 0
    # tier budget: 3 <= default 10
    assert inj.tier_spent == 3
    # only injuries URLs were fetched — never lineups in this layer
    assert sorted(fetch.calls) == sorted(
        [af.injuries_url(pid) for pid in ("1003", "1004", "1001")]
    )

    fetch.calls.clear()
    lin = ops.run_layer(
        wh, layer="lineups", now=NOW, api_key=FAKE_KEY,
        ledger=ledger, fetch=fetch,
    )
    # 90-min window targets: B(+45min, no alias), C(+2min), D(+40min)
    assert lin.skipped_no_alias == 1
    assert lin.attempted == 2
    assert lin.successful == 2
    # E (eng.2) and F (+50h) never appear in either layer, and A
    # (+2h) is outside the lineups window: exactly 2 lineups fetches
    assert sorted(fetch.calls) == sorted(
        [af.lineups_url("1003"), af.lineups_url("1004")]
    )


def test_explicit_fixture_map_overrides_and_aliases(wh, tmp_path):
    import trader.football.providers.api_football as af

    fid = "fx-eng-1-2025-26-eee-vs-fff-md-1"
    _add_fixture(wh, fid, "eng.1", "2026-09-12T10:32:00+00:00")
    # NO pre-existing alias; the explicit mapping bootstraps it
    fetch = FakeFetch(
        {af.injuries_url("777"): _payload("777", "injuries")}
    )
    inj = ops.run_layer(
        wh, layer="injuries", now=NOW, api_key=FAKE_KEY,
        ledger=_ledger(tmp_path), fetch=fetch,
        explicit_fixture_map=[("777", fid)],
    )
    assert inj.attempted == 1 and inj.successful == 1
    assert wh.resolve_fixture("api-football", "777") == fid


# -- tier budgets & hard cap -------------------------------------------------


def test_injuries_tier_budget_skip_does_not_affect_lineups(wh, tmp_path):
    import trader.football.providers.api_football as af

    # five aliased eng.1 fixtures inside both windows
    for i in range(5):
        fid = f"fx-eng-1-2025-26-t{i}-vs-u{i}-md-1"
        _add_fixture(
            wh, fid, "eng.1",
            f"2026-09-12T11:{i:02d}:00+00:00",
        )
        _add_alias(wh, str(2000 + i), fid)
    payloads = {}
    for i in range(5):
        pid = str(2000 + i)
        payloads[af.injuries_url(pid)] = _payload(pid, "injuries")
        payloads[af.lineups_url(pid)] = _payload(pid, "lineups")
    fetch = FakeFetch(payloads)
    ledger = _ledger(tmp_path)

    inj = ops.run_layer(
        wh, layer="injuries", now=NOW, api_key=FAKE_KEY,
        ledger=ledger, fetch=fetch, tier_limit=2,
    )
    assert inj.attempted == 2 and inj.successful == 2
    assert inj.skipped_budget == 3
    assert inj.status == "ok"

    # SAME day, SAME ledger: lineups layer still executes — the
    # injuries over-budget skip cannot touch it
    fetch.calls.clear()
    lin = ops.run_layer(
        wh, layer="lineups", now=NOW, api_key=FAKE_KEY,
        ledger=ledger, fetch=fetch, tier_limit=8,
    )
    assert lin.attempted == 5 and lin.successful == 5
    assert lin.skipped_budget == 0
    assert ledger.used_today() == 7  # 2 injuries + 5 lineups


def test_daily_hard_cap_skips_whole_layer(wh, tmp_path):

    fid = "fx-eng-1-2025-26-eee-vs-fff-md-1"
    _add_fixture(wh, fid, "eng.1", "2026-09-12T10:32:00+00:00")
    _add_alias(wh, "1003", fid)
    fetch = FakeFetch({})
    ledger = _ledger(tmp_path, used=ops.DAILY_HARD_CAP)

    inj = ops.run_layer(
        wh, layer="injuries", now=NOW, api_key=FAKE_KEY,
        ledger=ledger, fetch=fetch,
    )
    assert inj.status == "skipped:daily-hard-cap"
    assert inj.attempted == 0 and inj.skipped_budget == 1
    assert fetch.calls == []  # zero network, zero quota
    assert ledger.used_today() == ops.DAILY_HARD_CAP

    lin = ops.run_layer(
        wh, layer="lineups", now=NOW, api_key=FAKE_KEY,
        ledger=ledger, fetch=fetch,
    )
    assert lin.status == "skipped:daily-hard-cap"
    assert lin.attempted == 0
    assert fetch.calls == []


# -- lineups dedup ------------------------------------------------------------


def _record_lineups_obs(
    wh, fid: str, *, status: str, fetched_at: str = NOW
) -> None:
    wh.record_observation(
        entity_type="fixture",
        entity_id=fid,
        feature_key="lineups",
        observed_at=fetched_at,
        provider="api-football",
        provider_entity_id="1003",
        fetched_at=fetched_at,
        provider_updated_at=None,
        source_status=status,
        raw_payload_hash=raw_payload_hash(
            canonical_json({"fixture": fid, "status": status})
        ),
        value_json=None,
    )


def test_lineups_dedup_fresh_today_saves_quota(wh, tmp_path):
    import trader.football.providers.api_football as af

    fresh_fid = "fx-eng-1-2025-26-eee-vs-fff-md-1"
    pending_fid = "fx-eng-1-2025-26-ccc-vs-ddd-md-1"
    _add_fixture(wh, fresh_fid, "eng.1", "2026-09-12T10:32:00+00:00")
    _add_alias(wh, "1003", fresh_fid)
    _add_fixture(wh, pending_fid, "eng.1", "2026-09-12T10:32:00+00:00")
    _add_alias(wh, "1002", pending_fid)
    # fresh observation earlier TODAY -> dedup
    _record_lineups_obs(wh, fresh_fid, status="fresh")
    # unavailable observation (not yet published) earlier TODAY ->
    # deliberately NOT a dedup: the window retries until publication
    _record_lineups_obs(wh, pending_fid, status="unavailable")

    fetch = FakeFetch({af.lineups_url("1002"): _payload("1002", "lineups")})
    lin = ops.run_layer(
        wh, layer="lineups", now=NOW, api_key=FAKE_KEY,
        ledger=_ledger(tmp_path), fetch=fetch,
    )
    assert lin.skipped_dedup == 1
    assert lin.attempted == 1 and lin.successful == 1
    assert fetch.calls == [af.lineups_url("1002")]

    # a fresh lineups observation from YESTERDAY does NOT dedup today
    _add_fixture(
        wh, "fx-eng-1-2025-26-mmm-vs-nnn-md-1", "eng.1",
        "2026-09-12T10:40:00+00:00",
    )
    _add_alias(wh, "1007", "fx-eng-1-2025-26-mmm-vs-nnn-md-1")
    _record_lineups_obs(
        wh,
        "fx-eng-1-2025-26-mmm-vs-nnn-md-1",
        status="fresh",
        fetched_at="2026-09-11T10:00:00+00:00",
    )
    fetch.payloads[af.lineups_url("1007")] = _payload("1007", "lineups")
    lin2 = ops.run_layer(
        wh, layer="lineups", now=NOW, api_key=FAKE_KEY,
        ledger=_ledger(tmp_path, used=1), fetch=fetch,
    )
    assert lin2.attempted == 1  # 1007 retried; 1003 deduped again


# -- degradation contract ------------------------------------------------------


def test_all_fetch_failures_never_raise(wh, tmp_path):
    fid = "fx-eng-1-2025-26-eee-vs-fff-md-1"
    _add_fixture(wh, fid, "eng.1", "2026-09-12T10:32:00+00:00")
    _add_alias(wh, "1003", fid)
    # total outage: transport fails for every URL
    inj = ops.run_layer(
        wh, layer="injuries", now=NOW, api_key=FAKE_KEY,
        ledger=_ledger(tmp_path), fetch=FakeFetch({}),
    )
    assert inj.attempted == 1 and inj.failed == 1
    assert inj.successful == 0 and inj.status == "ok"
    # the provider layer returns fetch_failed per-source without
    # aborting; the spent quota and the failure stay in the summary
    assert inj.summary_line().startswith("injuries:")


def test_cli_all_fail_path_exits_zero(capsys, monkeypatch, tmp_path):
    db = tmp_path / "football.db"
    wh = FootballWarehouse.open(db)
    fid = "fx-eng-1-2025-26-eee-vs-fff-md-1"
    _add_fixture(wh, fid, "eng.1", "2026-09-12T10:32:00+00:00")
    _add_alias(wh, "1003", fid)
    wh.close()

    monkeypatch.setenv("API_FOOTBALL_KEY", FAKE_KEY)
    monkeypatch.setattr(
        ops, "resolve_api_key", lambda: FAKE_KEY, raising=False
    )
    # force every provider call to blow up unexpectedly — per-source
    # containment keeps the CLI at exit 0 with a summary line and NO
    # traceback
    def _boom(*a, **k):
        raise RuntimeError("simulated catastrophic layer failure")

    monkeypatch.setattr(ops, "fetch_and_ingest", _boom)
    code = ops.main(
        [
            "injuries-daily",
            "--db", str(db),
            "--quota-ledger-path", str(tmp_path / "q.json"),
            "--now", NOW,
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "failed=1" in out
    assert "Traceback" not in out


def test_cli_missing_key_clean_exit(capsys, monkeypatch, tmp_path):
    db = tmp_path / "football.db"
    wh = FootballWarehouse.open(db)
    fid = "fx-eng-1-2025-26-eee-vs-fff-md-1"
    _add_fixture(wh, fid, "eng.1", "2026-09-12T10:32:00+00:00")
    _add_alias(wh, "1003", fid)
    wh.close()

    import trader.football.providers.api_football as af

    calls: list[str] = []

    def _spy_fetch(url, headers):
        calls.append(url)
        raise AssertionError("no request may fire without a key")

    monkeypatch.setattr(af, "_http_fetch", _spy_fetch)
    code = ops.main(
        [
            "injuries-daily",
            "--db", str(db),
            "--quota-ledger-path", str(tmp_path / "q.json"),
            "--now", NOW,
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "api-key-missing" in out
    assert calls == []
    # the skip is observable in the warehouse (unavailable row)
    wh2 = FootballWarehouse.open(db)
    rows = wh2.conn.execute(
        "SELECT source_status FROM feature_observations "
        "WHERE feature_key = 'injuries'"
    ).fetchall()
    wh2.close()
    assert rows and all(r[0] == "unavailable" for r in rows)
