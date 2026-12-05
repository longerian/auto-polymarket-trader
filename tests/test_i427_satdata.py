"""#427 satdata productization regression tests.

Hermetic, deterministic — no network, no provider keys, no live DB.

Contract under test:

1. **alias 实体修复** — token-fuzzy + 16-entry MANUAL_OVERRIDES port:
   every override resolves; tricky decoys stay distinct (Espanol≠
   Barcelona, Ath Bilbao≠Ath Madrid, Inter≠Milan, Man City≠Man
   United); miss ⇒ LookupError, tie ⇒ ValueError (fail-closed); the
   production resolver falls through tiers 1-2 into 3-4.
2. **PIT 快照构建器 + 泄漏 fail-closed 扫描** — saturated block
   builds as-of T-24; the three violation classes (time out-of-bounds,
   target-fixture duplication, standings recount mismatch) each trip
   the scan; the builder refuses to return a leaky payload; the
   preflight script exits non-zero on unresolved candidates.
3. **V1S shadow 臂（干跑）** — v2 market-blind envelope carries the
   saturated block + ``experiment_arm=v1s-shadow``; dry-run spawn
   consumes no model quota; forecast-ledger-caliber samples land in
   ``v1s-samples.jsonl`` with ``orders: none``.
4. **额度门控三态** — kimi direct / GLM full degradation (spawn
   pinned to the repo GLM fallback ref) / daily NO_RUN (non-fault,
   remaining candidates skipped).
5. **V1/V1L 无干扰** — arm=None envelopes stay byte-identical (no
   arm key, no saturated block); ``[v1s_shadow]`` never participates
   in ``strategy_v2_config_revision``.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from trader.config import (  # noqa: E402
    AppConfig,
    RiskConfig,
    TradingConfig,
    strategy_v2_config_revision,
)
from trader.delegation import FallbackLayer, FallbackReason  # noqa: E402
from trader.football.alias_fuzzy import (  # noqa: E402
    MANUAL_OVERRIDES,
    market_competition_id,
    resolve_team_fuzzy,
)
from trader.football.pit_saturated import (  # noqa: E402
    AS_OF_HOURS,
    PIT_SATURATED_INPUT_REF_TYPE,
    PitLeakageViolation,
    build_pit_saturated_snapshot,
    leak_scan_snapshot,
)
from trader.football.research_wiring import (  # noqa: E402
    build_candidate_feature_snapshot,
    resolve_fixture_for_candidate,
)
from trader.k3_dispatch import delegate_t24_candidate  # noqa: E402
from trader.market_blind import build_t24_envelope_v2  # noqa: E402
from trader.satdata import (  # noqa: E402
    QUOTA_GLM,
    QUOTA_KIMI,
    QUOTA_NO_RUN,
    V1S_ARM_ID,
    classify_delegation,
    load_quota_state,
    quota_state_path,
    save_quota_state,
)
from trader.snapshot_pointer import (  # noqa: E402
    SnapshotPointerError,
    read_snapshot_file,
)

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from conftest import NOW, _candidate, _WritingSpawn  # noqa: E402

# ── warehouse fixture ─────────────────────────────────────────────────────

TEAM_NAMES = [
    # esp.1
    "Celta", "Barcelona", "Espanol", "Ath Bilbao", "Ath Madrid",
    "Inter" if False else "Vallecano",  # esp.1 has Vallecano, not Inter
    # eng.1
    "Man City", "Man United", "Brighton",
    # ger.1 / ita.1 / fra.1 / por.1 decoys for the overrides
    "Dortmund", "M'gladbach", "Inter", "Milan", "Rennes", "Strasbourg",
    "Paris SG", "Santander", "La Coruna",
    # 9cb092b (m016 UEL): "Sport Lisboa e Benfica" -> "Benfica"
    "Benfica",
]


def _slug(name: str) -> str:
    return name.lower().replace(" ", "-").replace("'", "")


def _make_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE teams (canonical_team_id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE competitions (
            canonical_competition_id TEXT PRIMARY KEY, name TEXT);
        CREATE TABLE fixtures (
            canonical_fixture_id TEXT PRIMARY KEY,
            competition_id TEXT, season TEXT, kickoff_at TEXT,
            home_team_id TEXT, away_team_id TEXT,
            occurrence_key TEXT, kickoff_precision TEXT);
        CREATE TABLE feature_observations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type TEXT, entity_id TEXT, feature_key TEXT,
            observed_at TEXT, provider TEXT, provider_entity_id TEXT,
            fetched_at TEXT, provider_updated_at TEXT,
            source_status TEXT, raw_payload_hash TEXT, value_json TEXT);
        """
    )
    for comp in ("esp.1", "eng.1", "ger.1", "ita.1", "fra.1"):
        conn.execute(
            "INSERT INTO competitions VALUES (?, ?)", (comp, comp)
        )
    for name in TEAM_NAMES:
        conn.execute(
            "INSERT INTO teams VALUES (?, ?)", (_slug(name), name)
        )
    return conn


def _add_match(
    conn,
    fx: str,
    comp: str,
    season: str,
    kickoff: datetime,
    home: str,
    away: str,
    hg: int,
    ag: int,
    *,
    shots: bool = True,
):
    conn.execute(
        "INSERT INTO fixtures VALUES (?, ?, ?, ?, ?, ?, '1', 'day')",
        (fx, comp, season, kickoff.isoformat(), _slug(home), _slug(away)),
    )
    value = {
        "home_goals": hg,
        "away_goals": ag,
        "result": "H" if hg > ag else ("A" if hg < ag else "D"),
    }
    if shots:
        value.update({"hs": 12, "as": 8, "hst": 5, "ast": 3})
    conn.execute(
        "INSERT INTO feature_observations "
        "(entity_type, entity_id, feature_key, observed_at, provider, "
        " fetched_at, value_json) "
        "VALUES ('fixture', ?, 'final_score', ?, 'fd', ?, ?)",
        (
            fx,
            kickoff.isoformat(),
            (kickoff + timedelta(hours=1)).isoformat(),
            json.dumps(value),
        ),
    )


class StubWarehouse:
    def __init__(self, conn):
        self.conn = conn

    def kickoff_as_of(self, fixture_id, _ts):
        row = self.conn.execute(
            "SELECT kickoff_at FROM fixtures WHERE canonical_fixture_id = ?",
            (fixture_id,),
        ).fetchone()
        return row[0] if row else None

    def get_fixture(self, fixture_id):
        return self.conn.execute(
            "SELECT canonical_fixture_id, competition_id, kickoff_at, "
            "home_team_id, away_team_id, season, occurrence_key, "
            "kickoff_precision FROM fixtures "
            "WHERE canonical_fixture_id = ?",
            (fixture_id,),
        ).fetchone()

    def close(self):
        pass


# ── 1. alias 实体修复 ─────────────────────────────────────────────────────


def test_all_16_manual_overrides_resolve():
    teams = [(_slug(n), n) for n in TEAM_NAMES]
    for display, target in MANUAL_OVERRIDES.items():
        team_id, name, method = resolve_team_fuzzy(display, teams)
        assert name == target, (display, name, target)
        assert team_id == _slug(target)
        assert method in ("manual", "exact", "token_fuzzy")


def test_fuzzy_distinct_decoys_never_cross_match():
    teams = [(_slug(n), n) for n in TEAM_NAMES]
    # display names that must NOT cross-match onto a different club
    cases = {
        "RCD Espanyol de Barcelona": "Espanol",  # ≠ Barcelona
        "Athletic Club": "Ath Bilbao",  # ≠ Ath Madrid
        "FC Internazionale Milano": "Inter",  # ≠ Milan
        "AC Milan": "Milan",  # ≠ Inter
        "Manchester City FC": "Man City",  # ≠ Man United
        "Manchester United FC": "Man United",  # ≠ Man City
        "RC Celta de Vigo": "Celta",
        "BV Borussia 09 Dortmund": "Dortmund",
        "Borussia Mönchengladbach": "M'gladbach",  # ≠ Dortmund
    }
    for display, expected in cases.items():
        _, name, _ = resolve_team_fuzzy(display, teams)
        assert name == expected, (display, name, expected)


def test_fuzzy_fail_closed_miss_and_ambiguity():
    teams = [(_slug(n), n) for n in TEAM_NAMES]
    with pytest.raises(LookupError):
        resolve_team_fuzzy("Totally Unknown XYZ FC", teams)
    # two near-identical warehouse names tie inside the margin
    tied = [("a", "Sporting Clube Dev1"), ("b", "Sporting Clube Dev2")]
    with pytest.raises(ValueError):
        resolve_team_fuzzy("Sporting Clube Dev", tied)


def test_market_competition_id_mapping():
    assert market_competition_id("epl") == "eng.1"
    assert market_competition_id("LAL") == "esp.1"
    assert market_competition_id("bun") == "ger.1"
    assert market_competition_id("sea") == "ita.1"
    assert market_competition_id("fl1") == "fra.1"
    assert market_competition_id(None) is None
    # #443: UCL/UEL now map (euro-cup warehouse 补源); a genuinely
    # unmapped competition still resolves to None
    assert market_competition_id("ucl") == "ucl"
    assert market_competition_id("uel") == "uel"
    assert market_competition_id("mls") is None


def test_production_resolver_falls_through_to_override_tier(tmp_path):
    conn = _make_db(tmp_path / "wh.db")
    kickoff = datetime(2026, 10, 30, 18, 0, tzinfo=UTC)
    _add_match(conn, "fx-t", "esp.1", "2026-27", kickoff, "Celta", "Barcelona", 0, 0)
    conn.commit()
    wh = StubWarehouse(conn)
    candidate = SimpleNamespace(
        home_team="RC Celta de Vigo",
        away_team="FC Barcelona",
        competition="lal",
        kickoff_utc=kickoff,
    )
    # pre-#427 this raised fixture_unresolved (display names unmatched)
    fixture_id = resolve_fixture_for_candidate(wh, candidate)
    assert fixture_id == "fx-t"
    conn.close()


def test_build_candidate_feature_snapshot_entity_root_cause(tmp_path):
    """The #427 root cause: build_failed:fixture_unresolved on market
    display names — now resolves through tiers 3-4."""
    conn = _make_db(tmp_path / "wh.db")
    kickoff = datetime(2026, 10, 30, 18, 0, tzinfo=UTC)
    _add_match(conn, "fx-t", "eng.1", "2026-27", kickoff, "Man City", "Brighton", 2, 1)
    conn.commit()
    wh = StubWarehouse(conn)
    candidate = SimpleNamespace(
        home_team="Manchester City FC",
        away_team="Brighton & Hove Albion FC",
        competition="epl",
        kickoff_utc=kickoff,
    )
    wiring = build_candidate_feature_snapshot(wh, candidate, now=datetime.now(tz=UTC))
    # entity resolution no longer fails; downstream snapshot build may
    # still fail-closed on OTHER (non-entity) reasons — but never
    # fixture_unresolved
    assert not str(wiring["status"]).startswith("build_failed:fixture_unresolved")
    conn.close()


def test_manual_override_tier_outranks_slug_and_alias(tmp_path):
    """#429 P3-2: the curated MANUAL_OVERRIDES correction is checked
    BEFORE the slug/alias tiers — a lucky slug collision on the raw
    display name must never shadow the human-verified target."""
    conn = sqlite3.connect(tmp_path / "wh.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        "CREATE TABLE teams (canonical_team_id TEXT PRIMARY KEY, name TEXT);"
    )
    # trap: "AC Milan" slugs to 'ac-milan', a WRONG warehouse id;
    # the override must land on the real 'milan' row instead
    conn.executemany(
        "INSERT INTO teams VALUES (?, ?)",
        [("ac-milan", "Trap Team"), ("milan", "Milan")],
    )
    kickoff = datetime(2026, 10, 30, 18, 0, tzinfo=UTC)
    conn.execute(
        "CREATE TABLE fixtures (canonical_fixture_id TEXT PRIMARY KEY, "
        "competition_id TEXT, season TEXT, kickoff_at TEXT, "
        "home_team_id TEXT, away_team_id TEXT, occurrence_key TEXT, "
        "kickoff_precision TEXT)"
    )
    conn.execute(
        "INSERT INTO fixtures VALUES ('fx-m', 'ita.1', '2026-27', ?, "
        "'milan', 'inter', '1', 'day')",
        (kickoff.isoformat(),),
    )
    conn.commit()
    wh = StubWarehouse(conn)
    from trader.football.research_wiring import _resolve_canonical_team_id

    assert _resolve_canonical_team_id(wh, "AC Milan") == "milan"
    conn.close()


def test_fuzzy_ambiguity_margin_is_separation_based():
    """#429 P3-1: ambiguity fires on best-minus-second full-string
    separation < margin — no token-ratio equality precondition."""
    # near-tie with DIFFERENT token ratios (the old equality guard
    # would let it through; the separation rule must refuse)
    teams = [
        ("a", "Sporting Clube Dev One Two"),
        ("b", "Sporting Clube Dev One Two U"),
    ]
    with pytest.raises(ValueError):
        resolve_team_fuzzy("Sporting Clube Dev One Two", teams)


# ── 2. PIT 快照构建器 + 泄漏扫描 ─────────────────────────────────────────


def _pit_db(tmp_path: Path):
    conn = _make_db(tmp_path / "pit.db")
    target_kick = datetime(2026, 10, 30, 18, 0, tzinfo=UTC)
    # a visible esp.1 season history before as_of = kickoff - 24h
    for i in range(6):
        _add_match(
            conn,
            f"fx-h{i}",
            "esp.1",
            "2026-27",
            target_kick - timedelta(days=10 + i),
            "Celta" if i % 2 else "Barcelona",
            "Barcelona" if i % 2 else "Celta",
            1 + i % 3,
            i % 2,
        )
    # target fixture: NO final_score yet (future match)
    conn.execute(
        "INSERT INTO fixtures VALUES ('fx-target', 'esp.1', '2026-27', "
        "'2026-10-30T18:00:00+00:00', 'celta', 'barcelona', '1', 'day')"
    )
    conn.commit()
    return conn, target_kick


def _build(conn, target_kick):
    return build_pit_saturated_snapshot(
        conn,
        fixture_id="fx-target",
        competition_id="esp.1",
        season="2026-27",
        kickoff=target_kick,
        home_team_id="celta",
        away_team_id="barcelona",
    )


def test_pit_saturated_snapshot_builds_as_of_t24(tmp_path):
    conn, target_kick = _pit_db(tmp_path)
    snap = _build(conn, target_kick)
    as_of = target_kick - timedelta(hours=AS_OF_HOURS)
    assert snap["as_of"] == as_of.isoformat()
    assert snap["fixture"] == "fx-target"
    assert snap["injuries"] == "unavailable"
    assert snap["suspensions"] == "unavailable"
    assert snap["expected_lineups"] == "unavailable"
    for side in ("home", "away"):
        assert isinstance(snap[side]["elo"], float)
        assert snap[side]["standing"] is not None
        assert len(snap[side]["recent"]) <= 10
    assert isinstance(snap["h2h_last5"], list)
    assert snap["standings_window"], "standings window around the anchor"
    # determinism
    again = _build(conn, target_kick)
    assert json.dumps(snap, sort_keys=True) == json.dumps(again, sort_keys=True)
    conn.close()


def _index_for(conn):
    from trader.football.pit_saturated import _MatchIndex

    names = {
        str(r["canonical_team_id"]): str(r["name"])
        for r in conn.execute("SELECT canonical_team_id, name FROM teams")
    }
    return _MatchIndex(conn, names)


def test_leak_scan_time_out_of_bounds(tmp_path):
    conn, target_kick = _pit_db(tmp_path)
    snap = _build(conn, target_kick)
    index = _index_for(conn)
    # tamper: a "recent" match whose 2h visibility window crosses as_of
    snap["home"]["recent"].append(
        {
            "played_at": (
                datetime.fromisoformat(snap["as_of"]) - timedelta(hours=1)
            ).isoformat(),
            "date": "2026-10-29",
            "competition": "esp.1",
            "opponent": "Barcelona",
            "venue": "H",
            "goals_for": 1,
            "goals_against": 1,
            "shots_for": 9,
            "shots_against": 9,
            "sot_for": 3,
            "sot_against": 3,
            "result": "D",
        }
    )
    violations = leak_scan_snapshot(snap, index, fixture_id="fx-target")
    assert any("not fully visible" in v for v in violations)
    conn.close()


def test_leak_scan_target_fixture_duplication(tmp_path):
    conn, target_kick = _pit_db(tmp_path)
    snap = _build(conn, target_kick)
    index = _index_for(conn)
    # tamper: the target fixture id smuggled into a data block
    snap["standings_window"][0]["team"] = "fx-target"
    violations = leak_scan_snapshot(snap, index, fixture_id="fx-target")
    assert any("more than once" in v for v in violations)
    conn.close()


def test_leak_scan_standings_recount_mismatch(tmp_path):
    conn, target_kick = _pit_db(tmp_path)
    snap = _build(conn, target_kick)
    index = _index_for(conn)
    # tamper: played count inconsistent with the visible-set recount
    snap["standings_window"][0]["P"] += 5
    violations = leak_scan_snapshot(snap, index, fixture_id="fx-target")
    assert any("standings P mismatch" in v for v in violations)
    conn.close()


def test_leak_scan_elo_inconsistency(tmp_path):
    """#429 P1-1: the scan recomputes Elo over the strictly-visible
    set — a tampered (or buffer-leaked) rating is a violation."""
    conn, target_kick = _pit_db(tmp_path)
    snap = _build(conn, target_kick)
    index = _index_for(conn)
    snap["home"]["elo"] = round(snap["home"]["elo"] + 37.5, 1)
    violations = leak_scan_snapshot(snap, index, fixture_id="fx-target")
    assert any("elo mismatch" in v for v in violations)
    conn.close()


def test_elo_excludes_inplay_match_inside_visibility_buffer(tmp_path):
    """#429 P1-1: a match kicked off 25h before kickoff is still IN
    PLAY at as_of = kickoff-24h (kickoff_m + 2h buffer > as_of) — its
    live score must NOT enter the Elo (the pre-fix bare-kickoff
    bisect included it)."""
    (tmp_path / "a").mkdir(parents=True, exist_ok=True)
    conn, target_kick = _pit_db(tmp_path / "a")
    baseline = _build(conn, target_kick)
    conn.close()

    (tmp_path / "b").mkdir(parents=True, exist_ok=True)
    conn2, target_kick2 = _pit_db(tmp_path / "b")
    # in-play-at-as_of match: kickoff 25h before the target kickoff
    # → kickoff < as_of but kickoff + 2h > as_of (not fully visible)
    _add_match(
        conn2, "fx-inplay", "esp.1", "2026-27",
        target_kick2 - timedelta(hours=25), "Celta", "Barcelona", 6, 0,
    )
    conn2.commit()
    with_inplay = _build(conn2, target_kick2)
    conn2.close()

    assert (
        with_inplay["home"]["elo"] == baseline["home"]["elo"]
        and with_inplay["away"]["elo"] == baseline["away"]["elo"]
    ), "in-play (not fully visible) score leaked into the Elo rating"

    # control: the same match 27h before kickoff IS fully visible at
    # as_of and must move the rating (guard against a vacuous pass)
    (tmp_path / "c").mkdir(parents=True, exist_ok=True)
    conn3, target_kick3 = _pit_db(tmp_path / "c")
    _add_match(
        conn3, "fx-visible", "esp.1", "2026-27",
        target_kick3 - timedelta(hours=27), "Celta", "Barcelona", 6, 0,
    )
    conn3.commit()
    visible_ctrl = _build(conn3, target_kick3)
    conn3.close()
    assert visible_ctrl["home"]["elo"] != baseline["home"]["elo"]


def test_builder_fails_closed_on_leak(tmp_path, monkeypatch):
    conn, target_kick = _pit_db(tmp_path)
    import trader.football.pit_saturated as mod

    real = mod.leak_scan_snapshot

    def leaky(snapshot, index, *, fixture_id):
        return ["synthetic leak"]

    monkeypatch.setattr(mod, "leak_scan_snapshot", leaky)
    with pytest.raises(PitLeakageViolation):
        _build(conn, target_kick)
    monkeypatch.setattr(mod, "leak_scan_snapshot", real)
    conn.close()


def test_preflight_script_exit_codes(tmp_path):
    # manifest with an unresolvable candidate → exit 2 (distinct from
    # leakage exit 1); a clean manifest → exit 0
    script = ROOT / "scripts" / "v1s_pit_preflight.py"
    manifest = tmp_path / "manifest.json"
    kickoff = datetime.now(tz=UTC) + timedelta(days=3)
    manifest.write_text(
        json.dumps(
            {
                "run_id": "run-test",
                "created_at": NOW,
                "horizon_hours": 48,
                "candidates": [
                    {
                        "candidate_key": "zz-unknown-x",
                        "market_id": "m1",
                        "event_id": "e1",
                        "question": "q?",
                        "competition": "epl",
                        "home_team": "Nowhere United",
                        "away_team": "Afk FC",
                        "kickoff_utc": kickoff.isoformat(),
                        "kickoff_beijing": kickoff.isoformat(),
                        "rules": "90 min",
                        "rules_verified": True,
                        "quotes": [],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [sys.executable, str(script), "--manifest", str(manifest),
         "--out", str(tmp_path / "out")],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
    )
    assert proc.returncode == 2, proc.stderr
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert summary["unresolved"]


# ── 3+4. V1S shadow 臂 + 额度门控 ────────────────────────────────────────


def _sat_wiring():
    return {
        "status": "ok",
        "regime": "B",
        "input_ref": {
            "type": PIT_SATURATED_INPUT_REF_TYPE,
            "fixture_id": "fx-target",
            "as_of": NOW,
            "payload_hash": "sha256:" + "0" * 64,
        },
        "feature_snapshot": {"fixture": "fx-target", "as_of": NOW},
        "note": "saturated PIT block (test)",
    }


def test_v1s_delegation_dry_run_envelope_and_sample(tmp_path):
    spawn = _WritingSpawn()
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        research_contract="v2",
        feature_snapshot_provider=_sat_wiring,
        experiment_arm=V1S_ARM_ID,
        model_ref="kimi/kimi-for-coding",
    )
    assert record.status.value == "completed_valid", record.error_class
    assert record.experiment_arm == V1S_ARM_ID
    envelope = spawn.messages[0]
    assert envelope["experiment_arm"] == V1S_ARM_ID
    # Issue #580 ②: the snapshot payload is NO LONGER inline (the
    # inline block pushed the v1s envelope past the sessions_spawn
    # task length cap). Pointer mode: a verified file pointer replaces
    # the embedded block; the specialist resolves it fail-closed.
    assert envelope["feature_snapshot"] is None
    pointer = envelope["feature_snapshot_pointer"]
    assert set(pointer) == {"path", "sha256", "size_bytes"}
    resolved = read_snapshot_file(pointer)
    assert resolved == {"fixture": "fx-target", "as_of": NOW}
    # tamper: a mutated file must fail the sha256 verification
    Path(pointer["path"]).write_text("tampered", encoding="utf-8")
    with pytest.raises(SnapshotPointerError):
        read_snapshot_file(pointer)
    assert envelope["input_refs"][0]["type"] == PIT_SATURATED_INPUT_REF_TYPE
    # market-blind: no forbidden key anywhere in the envelope
    blob = json.dumps(envelope).lower()
    for forbidden in ("q_mid", "best_bid", "best_ask", "market_price"):
        assert forbidden not in blob


def test_v1s_shadow_phase_dry_run_writes_samples(tmp_path, monkeypatch):
    from trader.cli import _v1s_shadow_phase
    from trader.football.warehouse import FootballWarehouse

    db_path = tmp_path / "wh.db"
    conn = _make_db(db_path)
    kickoff = datetime.now(tz=UTC) + timedelta(days=3)
    _add_match(conn, "fx-t", "esp.1", "2026-27", kickoff, "Celta", "Barcelona", 1, 1)
    conn.commit()
    stub = StubWarehouse(conn)
    monkeypatch.setattr(
        FootballWarehouse, "open", classmethod(lambda cls: stub)
    )
    budget_guard: dict = {}
    results: list[dict] = []
    runs_dir = tmp_path / "runs"
    now = datetime.now(tz=UTC)
    _v1s_shadow_phase(
        enabled=True,
        delegate=delegate_t24_candidate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-1",
        workflow_id="wf-1",
        ordered_keys=["lal-a-b"],
        by_key={"lal-a-b": _candidate(kickoff=kickoff)},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=runs_dir,
        time_budget_seconds=30,
        now=now,
        budget_probe=lambda: 600.0,
        promote_lock=None,
        wall_remaining=lambda: 600.0,
        budget_allows=lambda remaining: True,
        budget_guard=budget_guard,
        results_out=results,
        dry_run=True,
    )
    assert len(results) == 1
    assert results[0]["status"] == "completed_valid"
    assert results[0]["saturation_status"] == "ok"
    samples = [
        json.loads(line)
        for line in (
            runs_dir / "run-1" / "v1s-samples.jsonl"
        ).read_text(encoding="utf-8").splitlines()
    ]
    assert len(samples) == 1
    sample = samples[0]
    assert sample["arm"] == V1S_ARM_ID
    assert sample["orders"] == "none"
    assert sample["p_raw"] == {
        "home": "0.3333",
        "draw": "0.3334",
        "away": "0.3333",
    }  # dry-run stub: uniform, deliberately uninformative
    assert sample["quota_state"] == QUOTA_KIMI
    assert "v1s_no_run" not in budget_guard
    conn.close()


def test_v1s_provider_preserves_failure_reason(tmp_path, monkeypatch):
    """Reason fidelity (#427 follow-up, 2026-10-21 triage).

    Production 10/19-10/21 samples logged 24/26 saturation failures as
    ``build_failed:fixture_unresolved`` while the real cause was
    ``team_unresolved`` (warehouse has no UCL/UEL teams). The V1S
    provider must surface the resolver's true reason prefix, not
    collapse every LookupError to fixture_unresolved.
    """
    from trader.cli import _v1s_pit_saturated_provider
    from trader.football.warehouse import FootballWarehouse

    conn = _make_db(tmp_path / "wh.db")
    stub = StubWarehouse(conn)
    monkeypatch.setattr(
        FootballWarehouse, "open", classmethod(lambda cls: stub)
    )
    kickoff = datetime.now(tz=UTC) + timedelta(days=3)
    from types import SimpleNamespace

    unknown = SimpleNamespace(
        home_team="FK Shakhtar Donetsk",
        away_team="MH Hapoel Be'er Sheva",
        competition="ucl",
        kickoff_utc=kickoff,
    )
    # 1. team names absent from the warehouse → team_unresolved
    wiring = _v1s_pit_saturated_provider(unknown, at=lambda: None)()
    assert wiring["status"] == "build_failed:team_unresolved", wiring
    # 2. teams resolve (competition left None so the empty fixtures
    #    table does not empty the team set — before #443 "ucl" was
    #    the unmapped equivalent) but no fixture row for the pairing
    #    → fixture_unresolved
    known = SimpleNamespace(
        home_team="RC Celta de Vigo",
        away_team="FC Barcelona",
        competition=None,
        kickoff_utc=kickoff,
    )
    wiring2 = _v1s_pit_saturated_provider(known, at=lambda: None)()
    assert wiring2["status"] == "build_failed:fixture_unresolved", wiring2
    conn.close()


def test_quota_gate_three_states(tmp_path):
    # state 1: kimi direct — no transition
    ok_kimi = SimpleNamespace(
        status=SimpleNamespace(value="completed_valid"),
        effective_model="kimi/kimi-for-coding",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=None,
    )
    assert classify_delegation(ok_kimi) is None
    # state 2: kimi quota 403 → GLM native failover, still valid
    degraded = SimpleNamespace(
        status=SimpleNamespace(value="completed_valid"),
        effective_model="zai/glm-5.2",
        fallback_layer=FallbackLayer.NATIVE_PROVIDER,
        fallback_reason=FallbackReason.QUOTA,
    )
    assert classify_delegation(degraded) == QUOTA_GLM
    # state 3: the native chain (kimi AND glm) exhausted
    dead = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="zai/glm-5.2",
        fallback_layer=FallbackLayer.NATIVE_PROVIDER,
        fallback_reason=FallbackReason.PROVIDER,
    )
    assert classify_delegation(dead) == QUOTA_NO_RUN
    # daily state ledger round-trip
    path = quota_state_path(tmp_path / "runs", datetime(2026, 10, 16, tzinfo=UTC))
    save_quota_state(path, load_quota_state(path), now=datetime.now(tz=UTC))
    assert load_quota_state(path)["state"] == QUOTA_KIMI


def test_classify_delegation_transient_failure_retries_glm():
    """#429 P1-2: failed_provider with NO GLM-tried evidence (e.g. a
    nonzero spawn exit before any fallback engaged) must degrade to
    GLM for a retry — not close the whole day as NO_RUN."""
    transient = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="",  # spawn died before a winner was recorded
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.PROVIDER,
    )
    # day still on kimi → retry on GLM (next spawn pinned glm)
    assert classify_delegation(transient, state=QUOTA_KIMI) == QUOTA_GLM
    # day already degraded to glm and glm ALSO died → close the day
    assert classify_delegation(transient, state=QUOTA_GLM) == QUOTA_NO_RUN
    # effective model already glm-family → glm was tried → NO_RUN
    glm_died = SimpleNamespace(
        status=SimpleNamespace(value="failed_provider"),
        effective_model="zai/glm-5.2",
        fallback_layer=FallbackLayer.NONE,
        fallback_reason=FallbackReason.PROVIDER,
    )
    assert classify_delegation(glm_died, state=QUOTA_KIMI) == QUOTA_NO_RUN
    # no state supplied + no glm evidence → conservative GLM retry
    assert classify_delegation(transient) == QUOTA_GLM


def test_quota_gate_transient_spawn_nonzero_pins_glm_retry(tmp_path, monkeypatch):
    """#429 P1-2 end-to-end: a nonzero (transient) spawn exit on the
    first candidate degrades the day to GLM; the second candidate's
    spawn is pinned to the repo GLM fallback ref and the day does
    NOT close as NO_RUN."""
    import trader.k3_dispatch as k3
    from trader.cli import _v1s_shadow_phase

    class _FlakySpawn(_WritingSpawn):
        def __init__(self):
            super().__init__(effective_model="zai/glm-5.2")
            self.calls = 0

        def __call__(self, *, task_id, message_path, timeout_seconds, **kw):
            self.calls += 1
            if self.calls == 1:
                # transient provider death: nonzero exit, no winner
                return SimpleNamespace(
                    returncode=1,
                    effective_model="",
                    fallback_used=False,
                    fallback_layer=FallbackLayer.NONE,
                    fallback_reason=FallbackReason.PROVIDER,
                    raw_trace=None,
                )
            # GLM-pinned retry succeeds as a PROVEN native failover
            # (fallback_used=True — a bare GLM win without fallback
            # proof is a route mismatch, k3 fail-closed law)
            outcome = super().__call__(
                task_id=task_id,
                message_path=message_path,
                timeout_seconds=timeout_seconds,
                **kw,
            )
            outcome.fallback_used = True
            outcome.fallback_layer = FallbackLayer.NATIVE_PROVIDER
            outcome.fallback_reason = FallbackReason.QUOTA
            return outcome

    spawn = _FlakySpawn()
    monkeypatch.setattr(k3, "spawn_specialist", spawn)
    budget_guard: dict = {}
    results: list[dict] = []
    runs_dir = tmp_path / "runs"
    now = datetime.now(tz=UTC)
    _v1s_shadow_phase(
        enabled=True,
        delegate=delegate_t24_candidate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-1",
        workflow_id="wf-1",
        ordered_keys=["k1", "k2"],
        by_key={k: _candidate(key=k) for k in ("k1", "k2")},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=runs_dir,
        time_budget_seconds=30,
        now=now,
        budget_probe=lambda: 600.0,
        promote_lock=None,
        wall_remaining=lambda: 600.0,
        budget_allows=lambda remaining: True,
        budget_guard=budget_guard,
        results_out=results,
        # dry_run=False — spawn_specialist is monkeypatched, so zero
        # real model quota is consumed
    )
    # both candidates dispatched (day NOT closed on the transient fault)
    assert spawn.calls == 2
    assert len(results) == 2
    assert "v1s_no_run" not in budget_guard
    # candidate 1: kimi-primary spawn died nonzero (no override —
    # nothing recorded); candidate 2: pinned to the repo GLM fallback
    # ref, completed valid through a proven native failover
    assert spawn.model_overrides == ["zai/glm-5.2"]
    assert results[1]["status"] == "completed_valid"
    state = load_quota_state(quota_state_path(runs_dir, now))
    assert state["state"] == QUOTA_GLM


def test_load_quota_state_corrupt_json_returns_fresh(tmp_path):
    """#429 P2-1: a corrupt daily-state file must not crash the V1S
    finisher — fail-closed to the fresh kimi default."""
    from trader.satdata import V1S_QUOTA_STATE_SCHEMA

    path = quota_state_path(tmp_path / "runs", datetime(2026, 10, 16, tzinfo=UTC))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json at all", encoding="utf-8")
    state = load_quota_state(path)
    assert state == {
        "schema": V1S_QUOTA_STATE_SCHEMA,
        "state": QUOTA_KIMI,
        "updated_at": None,
        "evidence": [],
    }


def test_append_v1s_sample_lineage_dedup(tmp_path):
    """#429 P3-5: a repeated (run_id, market_id) sample never
    double-appends (crashed-and-rerun phase safety)."""
    from trader.satdata import append_v1s_sample

    path = tmp_path / "runs" / "run-1" / "v1s-samples.jsonl"
    rec = {"run_id": "run-1", "market_id": "m-1", "p_raw": {"home": "0.6"}}
    assert append_v1s_sample(path, rec) is True
    # same lineage, different content — still a no-op
    dup = dict(rec, p_raw={"home": "0.9"})
    assert append_v1s_sample(path, dup) is False
    # different market — appended
    other = dict(rec, market_id="m-2")
    assert append_v1s_sample(path, other) is True
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["p_raw"] == {"home": "0.6"}


def test_quota_gate_no_run_skips_remaining_candidates(tmp_path):
    from trader.cli import _v1s_shadow_phase

    calls: list[str] = []

    def _fake_delegate(**kwargs):
        calls.append(kwargs["candidate"].candidate_key)
        record = SimpleNamespace(
            task_id="t",
            status=SimpleNamespace(value="failed_provider"),
            effective_model="zai/glm-5.2",
            requested_model="kimi/kimi-for-coding",
            fallback_used=True,
            fallback_layer=FallbackLayer.NATIVE_PROVIDER,
            fallback_reason=FallbackReason.PROVIDER,
            feature_snapshot_status="ok",
            started_at=NOW,
            finished_at=NOW,
        )
        return record

    budget_guard: dict = {}
    results: list[dict] = []
    runs_dir = tmp_path / "runs"
    _v1s_shadow_phase(
        enabled=True,
        delegate=_fake_delegate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-1",
        workflow_id="wf-1",
        ordered_keys=["k1", "k2", "k3"],
        by_key={k: _candidate(key=k) for k in ("k1", "k2", "k3")},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=runs_dir,
        time_budget_seconds=30,
        now=datetime.now(tz=UTC),
        budget_probe=lambda: 600.0,
        promote_lock=None,
        wall_remaining=lambda: 600.0,
        budget_allows=lambda remaining: True,
        budget_guard=budget_guard,
        results_out=results,
    )
    # the chain died on the FIRST candidate — no_run closes the day
    assert calls == ["k1"]
    assert budget_guard["v1s_no_run"]["reason"] == "producer_chain_unavailable"
    state = load_quota_state(
        quota_state_path(runs_dir, datetime.now(tz=UTC))
    )
    assert state["state"] == QUOTA_NO_RUN

    # a later invocation the same day is a pure no-op (non-fault)
    budget_guard2: dict = {}
    _v1s_shadow_phase(
        enabled=True,
        delegate=_fake_delegate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-2",
        workflow_id="wf-1",
        ordered_keys=["k1"],
        by_key={"k1": _candidate(key="k1")},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=runs_dir,
        time_budget_seconds=30,
        now=datetime.now(tz=UTC),
        budget_probe=lambda: 600.0,
        promote_lock=None,
        wall_remaining=lambda: 600.0,
        budget_allows=lambda remaining: True,
        budget_guard=budget_guard2,
        results_out=[],
    )
    assert calls == ["k1"]  # nothing dispatched
    assert budget_guard2["v1s_no_run"]["reason"] == "daily_quota_state_no_run"


def test_quota_gate_glm_pinning_after_degradation(tmp_path, monkeypatch):
    """Once the daily state says glm, subsequent V1S spawns are pinned
    to the repo GLM fallback ref (full degradation, no ping-pong)."""
    import trader.k3_dispatch as k3
    from trader.cli import _v1s_shadow_phase

    path = quota_state_path(tmp_path / "runs", datetime.now(tz=UTC))
    state = load_quota_state(path)
    state["state"] = QUOTA_GLM
    save_quota_state(path, state)

    spawn = _WritingSpawn(effective_model="zai/glm-5.2", fallback=False)
    monkeypatch.setattr(k3, "spawn_specialist", spawn)
    _v1s_shadow_phase(
        enabled=True,
        delegate=delegate_t24_candidate,
        model_ref="kimi/kimi-for-coding",
        run_id="run-glm",
        workflow_id="wf-1",
        ordered_keys=["k1"],
        by_key={"k1": _candidate(key="k1")},
        live_research_dir=tmp_path / "research",
        shadow_research_dir=tmp_path / "research-v1s-shadow",
        runs_dir=tmp_path / "runs",
        time_budget_seconds=30,
        now=datetime.now(tz=UTC),
        budget_probe=lambda: 600.0,
        promote_lock=None,
        wall_remaining=lambda: 600.0,
        budget_allows=lambda remaining: True,
        budget_guard={},
        results_out=[],
        # NOTE: dry_run=False — the spawn is monkeypatched, so still
        # zero real model quota consumed
    )
    assert spawn.model_overrides == ["zai/glm-5.2"]


# ── 5. V1/V1L 无干扰 ─────────────────────────────────────────────────────


def test_live_arm_none_envelope_unchanged(tmp_path):
    from trader.football.research_wiring import attach_feature_snapshot

    _task, path = build_t24_envelope_v2(
        run_id="r",
        workflow_id="w",
        candidate=_candidate(key="epl-x-y"),
        research_dir=tmp_path / "research",
        time_budget_seconds=60,
    )
    envelope = json.loads(path.read_text(encoding="utf-8").split("\n", 1)[1])
    assert "experiment_arm" not in envelope
    assert "feature_snapshot" not in envelope
    # attaching a saturated wiring to a LIVE envelope is the caller's
    # decision; the default attach path keeps the #126 note when the
    # wiring carries none
    wiring = _sat_wiring()
    wiring.pop("note")
    attach_feature_snapshot(envelope, wiring)
    from trader.football.research_wiring import (
        FEATURE_SNAPSHOT_HONESTY_NOTE,
    )

    assert envelope["feature_snapshot_note"] == FEATURE_SNAPSHOT_HONESTY_NOTE


def test_v1l_arm_still_works_with_v1s_code_present(tmp_path):
    _task, path = build_t24_envelope_v2(
        run_id="r",
        workflow_id="w",
        candidate=_candidate(key="epl-x-y"),
        research_dir=tmp_path / "research",
        time_budget_seconds=60,
        feature_snapshot=_sat_wiring(),
        experiment_arm="v1l-shadow",
    )
    envelope = json.loads(path.read_text(encoding="utf-8").split("\n", 1)[1])
    assert envelope["experiment_arm"] == "v1l-shadow"
    assert envelope["feature_snapshot"] == {"fixture": "fx-target", "as_of": NOW}


def test_v1s_config_isolated_from_live_decision_identity():
    base = AppConfig(
        risk=RiskConfig(),
        trading=TradingConfig(),
        competitions={"codes": ("epl",)},  # type: ignore[arg-type]
        strategies=(
            {
                "key": "football_1x2_bounded_loss",
                "version": "1.0.0",
                "lifecycle": "live",
                "parameters": {},
            },
        ),
    )
    from trader.config import V1SShadowConfig

    enabled = base.model_copy(
        update={"v1s_shadow": V1SShadowConfig(enabled=True)}
    )
    assert strategy_v2_config_revision(base.strategy_v2) == (
        strategy_v2_config_revision(enabled.strategy_v2)
    )
    assert base.v1s_shadow.enabled is False
    assert enabled.v1s_shadow.enabled is True


def test_delegate_rejects_v1_contract_with_arm(tmp_path):
    with pytest.raises(ValueError):
        delegate_t24_candidate(
            run_id="r",
            workflow_id="w",
            candidate=_candidate(),
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            spawn=_WritingSpawn(),
            research_contract="v1",
            experiment_arm=V1S_ARM_ID,
        )
