"""#420 V1L settlement-side backfill: idempotency, fail-soft, G1/G2/G3.

Fixture caliber (hand-computed, all numbers asserted exactly):

- Market ``mkt-1`` resolves ``home``.
- Decision snapshot quotes (bid/ask):
    home 0.54/0.56, draw 0.24/0.26, away 0.19/0.21
  ⇒ mids 0.55/0.25/0.20, normalized market-implied = 0.55/0.25/0.20.
- Closing (pre-kickoff) snapshot mids: home 0.65, draw 0.25, away 0.20.
- Live research probs  = home 0.60, draw 0.25, away 0.15  → chosen home
- V1L  research probs  = home 0.50, draw 0.30, away 0.20  → chosen home

G1 (outcome home):
  brier_live  = (0.6-1)^2 + 0.25^2 + 0.15^2 = 0.16+0.0625+0.0225 = 0.245
  brier_v1l   = 0.5^2 + 0.3^2 + 0.2^2       = 0.25+0.09+0.04  = 0.38
  brier_market= 0.55^2+0.25^2+0.2^2 = 0.2025+0.0625+0.04 = 0.305
  logloss_live  = -ln(0.6); logloss_v1l = -ln(0.5)
G2 (both arms choose home, entry = ask 0.56, close = mid 0.65):
  clv = (0.65 - 0.56) / 0.56 = 0.160714...
G3 (1 share at ask 0.56, winner home, zero-fee default):
  gross_roi = (1 - 0.56)/0.56 = 0.785714...; net same (fee 0)
  excess = 0 (both arms chose the same side here)
"""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

import pytest

from trader.cli import main
from trader.v1l_eval import (
    backfill_v1l_eval,
    find_pair_logs,
    market_implied_probs,
    v1l_eval_summary,
)
from trader.v1l_records import (
    paired_decision_record,
    summarize_v1l_eval,
    append_paired_decision,
)


# ── fixture builders ────────────────────────────────────────────────────


def _quote(outcome: str, bid: str, ask: str) -> dict:
    return {
        "outcome": outcome,
        "token_id": f"tok-{outcome}",
        "best_bid": bid,
        "best_ask": ask,
    }


def _market_payload(mid: str, quotes: list[dict], kickoff: str) -> str:
    return json.dumps(
        {
            "market_id": mid,
            "event_id": "ev-1",
            "question": f"who wins {mid}?",
            "competition": "Test League",
            "home_team": "A",
            "away_team": "B",
            "kickoff_at": kickoff,
            "rules": "1x2",
            "rules_verified": True,
            "quotes": quotes,
        }
    )


DECISION_QUOTES = [
    _quote("home", "0.54", "0.56"),
    _quote("draw", "0.24", "0.26"),
    _quote("away", "0.19", "0.21"),
]
CLOSE_QUOTES = [
    _quote("home", "0.64", "0.66"),
    _quote("draw", "0.24", "0.26"),
    _quote("away", "0.19", "0.21"),
]

DECIDED_AT = "2026-10-15T10:00:00+00:00"
KICKOFF = "2026-10-16T18:00:00+00:00"


def _research(mid: str, probs: dict) -> dict:
    return {
        "market_id": mid,
        "researched_at": DECIDED_AT,
        "forecast_probabilities": probs,
        "confidence": "medium",
        "evidence": [
            {
                "claim": "test claim",
                "source_url": "https://example.com/x",
                "source_name": "Example",
                "published_at": "2026-10-14T00:00:00Z",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "nothing",
        "summary": "test research",
    }


EARLY_DECIDED = "2026-10-14T00:00:00Z"  # before any snapshot


def _build_db(path: Path, market_id: str = "mkt-1") -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE markets("
        "market_id TEXT PRIMARY KEY, event_id, league, title,"
        "starts_at, rules, rules_verified, neg_risk, payload_json)"
    )
    conn.execute(
        "CREATE TABLE market_snapshots("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, market_id, captured_at,"
        "payload_json)"
    )
    conn.execute(
        "CREATE TABLE market_resolutions("
        "market_id TEXT PRIMARY KEY, resolved_at, winning_outcome,"
        "source, payload_json)"
    )
    conn.execute(
        "INSERT INTO markets VALUES (?,?,?,?,?,?,?,?,?)",
        (market_id, "ev-1", "Test League", "t", KICKOFF, "1x2", 1, 0, "{}"),
    )
    # decision snapshot (before decided_at) then closing snapshot (before kickoff)
    conn.execute(
        "INSERT INTO market_snapshots(market_id, captured_at, payload_json)"
        " VALUES (?,?,?)",
        (market_id, "2026-10-15T09:00:00Z", _market_payload(market_id, DECISION_QUOTES, KICKOFF)),
    )
    conn.execute(
        "INSERT INTO market_snapshots(market_id, captured_at, payload_json)"
        " VALUES (?,?,?)",
        (market_id, "2026-10-16T17:00:00Z", _market_payload(market_id, CLOSE_QUOTES, KICKOFF)),
    )
    conn.execute(
        "INSERT INTO market_resolutions VALUES (?,?,?,?,?)",
        (market_id, "2026-10-16T22:00:00Z", "home", "gamma", "{}"),
    )
    conn.commit()
    conn.close()


def _build_pair(tmp_path: Path, run_id: str = "run-1") -> Path:
    """One settled-market pair with both research artifacts on disk."""
    run_dir = tmp_path / "runs" / run_id
    live_dir = run_dir / "research"
    shadow_dir = run_dir / "research-v1l-shadow"
    live_dir.mkdir(parents=True)
    shadow_dir.mkdir(parents=True)
    key = "k1"
    (live_dir / f"{key}.json").write_text(
        json.dumps(_research("mkt-1", {"home": "0.60", "draw": "0.25", "away": "0.15"})),
        encoding="utf-8",
    )
    (shadow_dir / f"{key}.json").write_text(
        json.dumps(_research("mkt-1", {"home": "0.50", "draw": "0.30", "away": "0.20"})),
        encoding="utf-8",
    )
    record = paired_decision_record(
        run_id=run_id,
        candidate_key=key,
        market_id="mkt-1",
        phase="T24",
        decided_at=DECIDED_AT,
        live={
            "task_id": "t-live",
            "status": "completed",
            "research_path": f"runs/{run_id}/research/{key}.json",
        },
        shadow={
            "task_id": "t-shadow",
            "status": "completed",
            "research_path": f"runs/{run_id}/research-v1l-shadow/{key}.json",
        },
    )
    log = run_dir / "v1l-pairs.jsonl"
    assert append_paired_decision(log, record) == "appended"
    return tmp_path / "runs"


@pytest.fixture()
def repo(tmp_path: Path):
    _build_db(tmp_path / "trader.db")
    runs = _build_pair(tmp_path)
    return tmp_path, runs


def _conn(db: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def _eval_row(runs: Path) -> dict:
    log = runs / "run-1" / "v1l-pairs.jsonl"
    return json.loads(log.read_text().splitlines()[0])["eval"]


# ── G1/G2/G3 exactness ──────────────────────────────────────────────────


def test_market_implied_probs_normalized(tmp_path):
    from trader.models import FootballMarket

    market = FootballMarket.model_validate_json(
        _market_payload("mkt-1", DECISION_QUOTES, KICKOFF)
    )
    probs = market_implied_probs(market)
    assert probs == pytest.approx({"home": 0.55, "draw": 0.25, "away": 0.20})
    assert sum(probs.values()) == pytest.approx(1.0)


def test_backfill_fills_g1_g2_g3_exactly(repo):
    tmp_path, runs = repo
    conn = _conn(tmp_path / "trader.db")
    report = backfill_v1l_eval(runs_dir=runs, conn=conn, repo_root=tmp_path)
    conn.close()
    assert report.filled == 1
    assert report.skipped == 0
    ev = _eval_row(runs)
    assert ev["settled"] is True
    assert ev["outcome"] == "home"
    # G1
    assert ev["g1"]["brier_live"] == pytest.approx(0.245)
    assert ev["g1"]["brier_v1l"] == pytest.approx(0.38)
    assert ev["g1"]["brier_market"] == pytest.approx(0.305)
    assert ev["g1"]["logloss_live"] == pytest.approx(-math.log(0.60))
    assert ev["g1"]["logloss_v1l"] == pytest.approx(-math.log(0.50))
    # G2 — both arms chose home: entry 0.56, close 0.65
    assert ev["g2"]["decision_side_live"] == "home"
    assert ev["g2"]["decision_side_v1l"] == "home"
    assert ev["g2"]["decision_price_live"] == pytest.approx(0.56)
    assert ev["g2"]["pre_kickoff_close_price_v1l"] == pytest.approx(0.65)
    assert ev["g2"]["clv_live"] == pytest.approx((0.65 - 0.56) / 0.56)
    assert ev["g2"]["clv_v1l"] == pytest.approx((0.65 - 0.56) / 0.56)
    # G3 — winner hit, zero-fee default caliber
    assert ev["g3"]["gross_roi_live"] == pytest.approx((1 - 0.56) / 0.56)
    assert ev["g3"]["net_roi_live"] == pytest.approx((1 - 0.56) / 0.56)
    assert ev["g3"]["net_roi_excess"] == pytest.approx(0.0)


def test_g3_losing_side_and_differing_sides(tmp_path):
    # v1l chooses draw (probs draw-heavy), live chooses home; home wins
    _build_db(tmp_path / "trader.db")
    run_dir = tmp_path / "runs" / "run-x"
    live_dir = run_dir / "research"
    shadow_dir = run_dir / "research-v1l-shadow"
    live_dir.mkdir(parents=True)
    shadow_dir.mkdir(parents=True)
    (live_dir / "k.json").write_text(
        json.dumps(_research("mkt-1", {"home": "0.6", "draw": "0.2", "away": "0.2"})),
        encoding="utf-8",
    )
    (shadow_dir / "k.json").write_text(
        json.dumps(_research("mkt-1", {"home": "0.2", "draw": "0.6", "away": "0.2"})),
        encoding="utf-8",
    )
    record = paired_decision_record(
        run_id="run-x",
        candidate_key="k",
        market_id="mkt-1",
        phase="T24",
        decided_at=DECIDED_AT,
        live={"research_path": str(live_dir / "k.json")},
        shadow={"research_path": str(shadow_dir / "k.json")},
    )
    log = run_dir / "v1l-pairs.jsonl"
    append_paired_decision(log, record)
    conn = _conn(tmp_path / "trader.db")
    report = backfill_v1l_eval(runs_dir=tmp_path / "runs", conn=conn)
    conn.close()
    assert report.filled == 1
    ev = json.loads(log.read_text().splitlines()[0])["eval"]
    # live hit (entry 0.56 → +0.7857), v1l missed draw (entry 0.26 → -1)
    assert ev["g3"]["net_roi_live"] == pytest.approx((1 - 0.56) / 0.56)
    assert ev["g3"]["net_roi_v1l"] == pytest.approx(-1.0)
    assert ev["g3"]["net_roi_excess"] == pytest.approx(-1.0 - (1 - 0.56) / 0.56)
    assert ev["g2"]["decision_side_v1l"] == "draw"
    assert ev["g2"]["decision_price_v1l"] == pytest.approx(0.26)
    assert ev["g2"]["clv_v1l"] == pytest.approx((0.25 - 0.26) / 0.26)


# ── idempotency + fail-soft ─────────────────────────────────────────────


def test_backfill_idempotent(repo):
    tmp_path, runs = repo
    conn = _conn(tmp_path / "trader.db")
    first = backfill_v1l_eval(runs_dir=runs, conn=conn, repo_root=tmp_path)
    snapshot = (runs / "run-1" / "v1l-pairs.jsonl").read_text()
    second = backfill_v1l_eval(runs_dir=runs, conn=conn, repo_root=tmp_path)
    conn.close()
    assert first.filled == 1 and second.filled == 0
    assert second.already_settled == 1
    assert (runs / "run-1" / "v1l-pairs.jsonl").read_text() == snapshot


def test_backfill_failsoft_missing_resolution(repo):
    tmp_path, runs = repo
    # a second pair on an unresolved market
    record = paired_decision_record(
        run_id="run-1",
        candidate_key="k2",
        market_id="mkt-2",
        phase="T24",
        decided_at=DECIDED_AT,
        live={"research_path": "nowhere.json"},
        shadow={"research_path": "nowhere.json"},
    )
    append_paired_decision(runs / "run-1" / "v1l-pairs.jsonl", record)
    conn = _conn(tmp_path / "trader.db")
    report = backfill_v1l_eval(runs_dir=runs, conn=conn, repo_root=tmp_path)
    conn.close()
    assert report.filled == 1
    assert report.skipped == 1
    assert report.skip_reasons["unresolved_market"] == 1
    rows = [
        json.loads(line)
        for line in (runs / "run-1" / "v1l-pairs.jsonl").read_text().splitlines()
    ]
    by_key = {r["pair_key"]: r for r in rows}
    assert by_key["mkt-2:T24:v1l-shadow"]["eval"]["skip_reason"] == (
        "unresolved_market"
    )
    assert by_key["mkt-1:T24:v1l-shadow"]["eval"]["settled"] is True


@pytest.mark.parametrize(
    ("reason", "shadow_mode", "decided_at"),
    [
        ("research_artifact_missing", "absent", DECIDED_AT),
        ("research_probs_unavailable", "corrupt", DECIDED_AT),
        ("decision_snapshot_missing", "ok", EARLY_DECIDED),
    ],
)
def test_backfill_skip_reasons(tmp_path, reason, shadow_mode, decided_at):
    _build_db(tmp_path / "trader.db")
    run_dir = tmp_path / "runs" / "run-s"
    live_dir = run_dir / "research"
    shadow_dir = run_dir / "research-v1l-shadow"
    live_dir.mkdir(parents=True)
    (live_dir / "k.json").write_text(
        json.dumps(_research("mkt-1", {"home": "0.6", "draw": "0.2", "away": "0.2"})),
        encoding="utf-8",
    )
    shadow_path = shadow_dir / "k.json"
    if shadow_mode == "absent":
        pass  # never written → research_artifact_missing
    elif shadow_mode == "corrupt":
        shadow_dir.mkdir(parents=True)
        shadow_path.write_text("{not json", encoding="utf-8")
    else:
        shadow_dir.mkdir(parents=True)
        shadow_path.write_text(
            json.dumps(_research("mkt-1", {"home": "0.6", "draw": "0.2", "away": "0.2"})),
            encoding="utf-8",
        )
    record = paired_decision_record(
        run_id="run-s",
        candidate_key="k",
        market_id="mkt-1",
        phase="T24",
        decided_at=decided_at,
        live={"research_path": str(live_dir / "k.json")},
        shadow={"research_path": str(shadow_path)},
    )
    log = run_dir / "v1l-pairs.jsonl"
    append_paired_decision(log, record)
    conn = _conn(tmp_path / "trader.db")
    report = backfill_v1l_eval(runs_dir=tmp_path / "runs", conn=conn)
    conn.close()
    assert report.filled == 0
    assert report.skipped == 1
    assert report.skip_reasons.get(reason) == 1
    ev = json.loads(log.read_text().splitlines()[0])["eval"]
    assert ev["skip_reason"] == reason
    assert ev["settled"] is False


def test_dry_run_leaves_log_untouched(repo):
    tmp_path, runs = repo
    before = (runs / "run-1" / "v1l-pairs.jsonl").read_text()
    conn = _conn(tmp_path / "trader.db")
    report = backfill_v1l_eval(
        runs_dir=runs, conn=conn, repo_root=tmp_path, dry_run=True
    )
    conn.close()
    assert report.filled == 1
    assert (runs / "run-1" / "v1l-pairs.jsonl").read_text() == before


# ── summary + stage machine ─────────────────────────────────────────────


def _settled_row(net_v1l: float, net_live: float, brier_v1l: float, brier_live: float):
    return {
        "settled": True,
        "g1": {"brier_v1l": brier_v1l, "brier_live": brier_live, "brier_market": None},
        "g2": {"clv_v1l": 0.1, "clv_live": 0.05},
        "g3": {
            "net_roi_v1l": net_v1l,
            "net_roi_live": net_live,
            "net_roi_excess": net_v1l - net_live,
        },
    }


def test_summary_aggregates_and_stage_machine(repo):
    tmp_path, runs = repo
    conn = _conn(tmp_path / "trader.db")
    backfill_v1l_eval(runs_dir=runs, conn=conn, repo_root=tmp_path)
    conn.close()
    summary = v1l_eval_summary(runs)
    assert summary["n_paired_total"] == 1
    assert summary["n_settled"] == 1
    assert summary["adjudication"]["stage"] == "collecting"
    assert summary["g1_brier"]["mean_v1l"] == pytest.approx(0.38)
    assert summary["g1_brier"]["mean_live"] == pytest.approx(0.245)
    assert summary["g2_clv"]["mean_v1l"] == pytest.approx((0.65 - 0.56) / 0.56)
    assert summary["g3_net_roi"]["mean_v1l"] == pytest.approx((1 - 0.56) / 0.56)


def test_stage_boundaries():
    rows40 = [_settled_row(0.1, 0.0, 0.2, 0.3) for _ in range(40)]
    rows80 = rows40 + [_settled_row(0.1, 0.0, 0.2, 0.3) for _ in range(40)]
    s39 = summarize_v1l_eval(rows40[:39])
    s40 = summarize_v1l_eval(rows40)
    s80 = summarize_v1l_eval(rows80)
    assert s39["adjudication"]["stage"] == "collecting"
    assert s40["adjudication"]["stage"] == "first_adjudication_ready"
    assert s80["adjudication"]["stage"] == "forced_final"
    assert "warning" in s80["adjudication"]
    assert "warning" not in s40["adjudication"]


def test_top2_concentration_gate():
    # two winners dominate → concentration fails the pre-registered <50%
    rows = [_settled_row(v, 0.0, 0.2, 0.3) for v in (10.0, 10.0, 0.1, 0.1, 0.1)]
    s = summarize_v1l_eval(rows)
    assert s["g3_net_roi"]["top2_gross_profit_share_v1l"] == pytest.approx(
        20.0 / 20.3
    )
    assert s["g3_net_roi"]["concentration_passes"] is False


# ── CLI ─────────────────────────────────────────────────────────────────


def test_cli_v1l_eval_exit0_and_json(repo, capsys, monkeypatch):
    tmp_path, runs = repo
    monkeypatch.chdir(tmp_path)
    code = main(
        [
            "v1l-eval",
            "--runs-dir",
            str(runs),
            "--db",
            str(tmp_path / "trader.db"),
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["backfill"]["filled"] == 1
    assert payload["progress"]["n_settled"] == 1
    assert payload["progress"]["adjudication"]["stage"] == "collecting"
    # rerun: idempotent through the CLI too
    code = main(
        [
            "v1l-eval",
            "--runs-dir",
            str(runs),
            "--db",
            str(tmp_path / "trader.db"),
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["backfill"]["filled"] == 0
    assert payload["backfill"]["already_settled"] == 1


def test_cli_v1l_eval_bad_paths_exit2(tmp_path, capsys):
    assert main(["v1l-eval", "--runs-dir", str(tmp_path / "nope")]) == 2
    assert main(["v1l-eval", "--db", str(tmp_path / "nope.db")]) == 2
