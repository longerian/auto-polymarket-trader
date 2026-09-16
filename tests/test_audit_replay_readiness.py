# Hermetic tests for scripts/audit_replay_readiness.py (issue #236 PR-A §四,
# PR #237 review P1-3/P1-4 negative coverage).
#
# Everything runs against a tmp_path repository skeleton: fixture
# ledgers/trader DBs, runs/ evidence and a throwaway git repo holding
# the prompt template at a known revision. No live DB is ever opened.

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import audit_replay_readiness as audit_mod  # noqa: E402

TEMPLATE_REL = "openclaw/prompts/specialist-delegation.md"
TEMPLATE_BYTES = b"# specialist delegation template v1\n"

CF_COLUMNS = (
    "lineage_key, market_id, decision_ts, snapshot_ts, snapshot_id, outcome,"
    " q_mid, best_bid, best_ask, entry_cost, p_raw, p_trade, forecast_edge,"
    " net_edge, counterfactual_size, counterfactual_stake"
)


def _make_ledgers(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE forecast_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lineage_key TEXT UNIQUE, market_id TEXT, decision_ts TEXT,
            snapshot_ts TEXT, snapshot_id INTEGER,
            p_raw TEXT, p_calibrated TEXT, calibration_version TEXT,
            provenance TEXT, q_mid TEXT, best_bid TEXT, best_ask TEXT,
            spread TEXT
        );
        CREATE TABLE counterfactual_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lineage_key TEXT UNIQUE, market_id TEXT, decision_ts TEXT,
            snapshot_ts TEXT, snapshot_id INTEGER, outcome TEXT,
            q_mid TEXT, best_bid TEXT, best_ask TEXT, entry_cost TEXT,
            p_raw TEXT, p_trade TEXT, forecast_edge TEXT, net_edge TEXT,
            counterfactual_size TEXT, counterfactual_stake TEXT
        );
        """
    )
    return conn


def _snapshot_payload(market_id="m1", bid="0.38", ask="0.42"):
    return json.dumps(
        {
            "market_id": market_id,
            "question": "test market",
            "quotes": [
                {"outcome": o, "best_bid": bid, "best_ask": ask}
                for o in ("home", "draw", "away")
            ],
        }
    )


def _make_trader(path, snapshots):
    """snapshots: list of (id, market_id, captured_at, payload_json)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE market_snapshots (id INTEGER PRIMARY KEY,"
        " market_id TEXT, captured_at TEXT, payload_json TEXT)"
    )
    conn.executemany(
        "INSERT INTO market_snapshots VALUES (?,?,?,?)", snapshots
    )
    conn.commit()
    conn.close()


def _git_repo_with_template(root: Path) -> str:
    """Init a git repo, commit the template, return (sha, sha256)."""
    (root / TEMPLATE_REL).parent.mkdir(parents=True, exist_ok=True)
    (root / TEMPLATE_REL).write_bytes(TEMPLATE_BYTES)
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    subprocess.run(["git", "add", TEMPLATE_REL], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", "tpl"], cwd=root, check=True)
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True,
        text=True, check=True,
    ).stdout.strip()
    return sha


def _prov(repo_sha, dispatch="d" * 32,
          prompt_hash=None, config_revision="sha256:" + "9" * 64):
    return json.dumps(
        {
            "code_revision": repo_sha,
            "config_revision": config_revision,
            "model": "zai/glm-5.2",
            "requested_model": "kimi/k3",
            "dispatch_id": dispatch,
            "prompt_hash": prompt_hash
            or hashlib.sha256(TEMPLATE_BYTES).hexdigest(),
            "research_schema_version": 2,
            "calibration_version": "identity-v0",
            "attempt": 1,
            "fallback_used": False,
        }
    )


def _envelope_bytes(
    market_id="m1",
    feature_status="ok",
    feature_payload=None,
):
    body = {
        "candidate": {"market_id": market_id, "question": "test market"},
        "feature_snapshot_status": feature_status,
    }
    if feature_payload is not None:
        body["feature_snapshot"] = feature_payload
    return b"POLYMARKET DELEGATION HEADER\n" + json.dumps(
        body, indent=2
    ).encode()


def _feature_payload(fixture_id="fx1", decision_at="2026-09-15T00:00:00+00:00"):
    payload = {
        "schema_version": 1,
        "fixture_id": fixture_id,
        "decision_at": decision_at,
        "home": {"elo": 1500},
        "away": {"elo": 1450},
        "injuries": [],
        "lineups": {},
        "kickoff_at": "2026-09-16T19:30:00Z",
        "payload_hash": None,
    }
    digest = audit_mod._feature_snapshot_hash(payload)
    payload["payload_hash"] = f"sha256:{digest}"
    return payload


def _write_attempt(root, run, dispatch, envelope_bytes, sha=None):
    att_dir = root / "runs" / run / "delegation-attempts"
    att_dir.mkdir(parents=True, exist_ok=True)
    att = att_dir / f"{run}-t24-m1.{dispatch}.attempt1.json"
    record = {
        "dispatch_id": dispatch,
        "task_id": f"{run}-t24-m1",
        "session_key": f"agent:x:{run}-t24-m1:{dispatch}:a1",
    }
    if sha is not None:
        record["message_sha256"] = sha
    att.write_text(json.dumps(record))
    return att


def _write_envelope(root, run, dispatch, envelope_bytes):
    staging = root / "runs" / run / "research" / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    path = staging / f"m1.v2.envelope.{dispatch}.attempt-1.json"
    path.write_bytes(envelope_bytes)
    return path


def _add_cf(conn, lineage, market, snapshot_id, outcomes=("home", "draw", "away"),
            decision_ts="2026-09-15T00:00:00+00:00", complete=True):
    for outcome in outcomes:
        row = [
            f"{lineage}:{outcome}",
            market,
            decision_ts,
            "2026-09-15T00:00:00Z",
            snapshot_id,
            outcome,
            '{"home": "0.4"}',
            '{"home": "0.38"}',
            '{"home": "0.42"}',
            "0.42",
            "0.5",
            "0.5",
            "0.08",
            "0.06",
            "10",
            "4.2",
        ]
        if not complete:
            row[-1] = None  # counterfactual_stake missing
        conn.execute(
            f"INSERT INTO counterfactual_ledger ({CF_COLUMNS}) "
            f"VALUES ({','.join('?' * 16)})",
            row,
        )


class Repo:
    """Builder for the fixture repo under tmp_path."""

    def __init__(self, tmp_path: Path):
        self.root = tmp_path
        self.repo_sha = _git_repo_with_template(tmp_path)
        self.ledgers = _make_ledgers(tmp_path / "data" / "strategy-v2" / "ledgers.db")
        self.dispatch = "d" * 32

    def snapshot(self, sid=10, market_id="m1", payload=None,
                 captured="2026-09-15T00:00:00Z", bid="0.38", ask="0.42"):
        _make_trader(
            self.root / "data" / "trader.db",
            [(sid, market_id, captured,
              payload or _snapshot_payload(market_id, bid=bid, ask=ask))],
        )
        return self

    def forecast(self, lineage="L1", market="m1", sid=10, prov=None,
                 snapshot_ts="2026-09-15T00:00:00+00:00", p_raw=None,
                 p_calibrated=None, spread=None, q_mid=None, best_bid=None):
        self.ledgers.execute(
            "INSERT INTO forecast_ledger (lineage_key, market_id, decision_ts,"
            " snapshot_ts, snapshot_id, p_raw, p_calibrated, calibration_version,"
            " provenance, q_mid, best_bid, best_ask, spread)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                lineage, market, "2026-09-15T00:00:00+00:00", snapshot_ts, sid,
                p_raw or '{"home": "0.4", "draw": "0.3", "away": "0.3"}',
                p_calibrated or '{"home": "0.4", "draw": "0.3", "away": "0.3"}',
                "identity-v0",
                prov or _prov(self.repo_sha, self.dispatch),
                q_mid or '{"home": "0.4", "draw": "0.4", "away": "0.4"}',
                '{"home": "0.38", "draw": "0.38", "away": "0.38"}'
                if best_bid is None
                else best_bid,
                '{"home": "0.42", "draw": "0.42", "away": "0.42"}',
                spread or '{"home": "0.04", "draw": "0.04", "away": "0.04"}',
            ),
        )
        return self

    def cf(self, lineage="L1", market="m1", sid=10, **kw):
        _add_cf(self.ledgers, lineage, market, sid, **kw)
        return self

    def evidence(self, envelope_bytes=None, dispatch=None, sha="__auto__",
                 with_envelope=True, with_attempt=True):
        dispatch = dispatch or self.dispatch
        env = envelope_bytes or _envelope_bytes(feature_payload=_feature_payload())
        if with_envelope:
            _write_envelope(self.root, "20260915T000150Z", dispatch, env)
        if with_attempt:
            if sha == "__auto__":
                sha = hashlib.sha256(env).hexdigest()
            _write_attempt(
                self.root, "20260915T000150Z", dispatch, env, sha=sha
            )
        return self

    def warehouse(self, rows):
        db = self.root / "data" / "football" / "football.db"
        db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db)
        conn.execute(
            "CREATE TABLE football_feature_snapshots (fixture_id TEXT,"
            " decision_at TEXT, payload_hash TEXT, payload_json TEXT,"
            " created_at TEXT, PRIMARY KEY (fixture_id, decision_at))"
        )
        conn.executemany(
            "INSERT INTO football_feature_snapshots VALUES (?,?,?,?,?)",
            rows,
        )
        conn.commit()
        conn.close()
        return self

    def build(self):
        self.ledgers.commit()
        self.ledgers.close()
        return audit_mod.audit(self.root)


def test_full_binding_lineage_is_partial_with_actionable_reasons(tmp_path):
    """Best historical lineage: everything binds, but retrieval content
    and per-decision sizing/risk identity are not persisted → PARTIAL."""
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence()
        .warehouse(
            [("fx1", "2026-09-15T00:00:00+00:00",
              f"sha256:{audit_mod._feature_snapshot_hash(_feature_payload())}",
              "{}", "2026-09-15T00:01:00Z")]
        )
        .build()
    )
    (rec,) = report["records"]
    assert rec["readiness"] == "PARTIAL"
    assert set(rec["reasons"]) == {
        "missing_retrieval_content",
        "missing_sizing_risk_identity",
    }
    assert rec["evidence"]["counterfactual_bound"] is True
    assert rec["evidence"]["prompt_hash_verified"] is True
    assert rec["evidence"]["feature_snapshot"]["warehouse_matched"] is True
    assert rec["evidence"]["snapshot_problems"] == []


def test_cross_lineage_counterfactual_pollution_not_counted(tmp_path):
    """Counterfactual rows for the same market under a *different*
    lineage must not satisfy this lineage (PR #237 review P1-3)."""
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(lineage="L1")
        .cf(lineage="OTHER", market="m1")  # same market, wrong lineage
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert rec["evidence"]["counterfactual_bound"] is False
    assert "missing_counterfactual_rows" in rec["reasons"]
    assert rec["readiness"] == "PARTIAL"


def test_missing_hda_direction_blocks_counterfactual(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf(outcomes=("home", "draw"))  # away missing
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert rec["evidence"]["counterfactual_bound"] is False
    assert "missing_counterfactual_rows" in rec["reasons"]


def test_counterfactual_with_incomplete_fields_not_counted(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf(complete=False)  # counterfactual_stake is NULL
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert rec["evidence"]["counterfactual_bound"] is False


def test_counterfactual_snapshot_id_mismatch_not_counted(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(sid=10)
        .cf(sid=11)
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert rec["evidence"]["counterfactual_bound"] is False


def test_wrong_market_snapshot_is_non_replayable(tmp_path):
    """Snapshot id exists globally but belongs to another market."""
    report = (
        Repo(tmp_path)
        .snapshot(sid=10, market_id="m2")  # different market!
        .forecast(market="m1", sid=10)
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert rec["readiness"] == "NON_REPLAYABLE"
    assert "market_snapshot_mismatch" in rec["reasons"]


def test_snapshot_quote_mismatch_is_non_replayable(tmp_path):
    """Snapshot quotes must reproduce the frozen forecast quotes."""
    report = (
        Repo(tmp_path)
        .snapshot(sid=10, market_id="m1", bid="0.10", ask="0.90")
        .forecast(market="m1", sid=10)
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert rec["readiness"] == "NON_REPLAYABLE"
    assert "market_snapshot_mismatch" in rec["reasons"]


def test_missing_message_sha256_fails_closed(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence(sha="not-a-hash")
        .build()
    )
    (rec,) = report["records"]
    assert "hash_mismatch" in rec["reasons"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_missing_message_sha256_field_fails_closed(tmp_path):
    repo = Repo(tmp_path)
    report = (
        repo.snapshot()
        .forecast()
        .cf()
        .evidence(sha=None)  # JSON null / missing digest
        .build()
    )
    (rec,) = report["records"]
    assert "hash_mismatch" in rec["reasons"]


def test_envelope_market_mismatch_fails_binding(tmp_path):
    env = _envelope_bytes(
        market_id="m999", feature_payload=_feature_payload()
    )
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence(envelope_bytes=env)
        .build()
    )
    (rec,) = report["records"]
    assert "evidence_binding_failed" in rec["reasons"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_prompt_hash_mismatch_fails_closed(tmp_path):
    repo = Repo(tmp_path)
    report = (
        repo.snapshot()
        .forecast(prov=_prov(repo.repo_sha, prompt_hash="0" * 64))
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "hash_mismatch" in rec["reasons"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_prompt_hash_malformed_fails_closed(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(prov=_prov("f" * 40, prompt_hash="short"))
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "hash_mismatch" in rec["reasons"]


def test_incomplete_provenance_strategy_identity(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(prov=_prov("f" * 40, config_revision=None))
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "missing_strategy_identity" in rec["reasons"]
    assert rec["readiness"] == "PARTIAL"


def test_pre_issue104_gap_is_non_replayable(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(prov="{}")
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "pre_issue104_lineage_gap" in rec["reasons"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_feature_snapshot_build_failed_distinguished(tmp_path):
    env = _envelope_bytes(feature_status="build_failed:fixture_unresolved")
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence(envelope_bytes=env)
        .build()
    )
    (rec,) = report["records"]
    assert "feature_snapshot_build_failed" in rec["reasons"]
    assert "missing_feature_snapshot" not in rec["reasons"]
    assert rec["evidence"]["feature_snapshot_status"] == (
        "build_failed:fixture_unresolved"
    )


def test_feature_snapshot_missing_when_status_absent(tmp_path):
    """Regime A envelope without any feature snapshot status."""
    env = b"HEADER\n" + json.dumps(
        {"candidate": {"market_id": "m1"}}
    ).encode()
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence(envelope_bytes=env)
        .build()
    )
    (rec,) = report["records"]
    assert "missing_feature_snapshot" in rec["reasons"]
    assert "feature_snapshot_build_failed" not in rec["reasons"]


def test_feature_snapshot_inline_hash_mismatch_fails_closed(tmp_path):
    payload = _feature_payload()
    payload["home"]["elo"] = 9999  # tamper after hashing
    env = _envelope_bytes(feature_payload=payload)
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence(envelope_bytes=env)
        .build()
    )
    (rec,) = report["records"]
    assert "hash_mismatch" in rec["reasons"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_feature_snapshot_warehouse_conflict_fails_closed(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence()
        .warehouse(
            [("fx1", "2026-09-15T00:00:00+00:00",
              "sha256:" + "0" * 64, "{}", "2026-09-15T00:01:00Z")]
        )
        .build()
    )
    (rec,) = report["records"]
    assert "hash_mismatch" in rec["reasons"]


def test_report_paths_are_repo_relative_no_host_leak(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert report["repo_root"] == "."
    for key in ("envelope_path", "attempt_path"):
        value = rec["evidence"][key]
        assert value is not None and not value.startswith("/")
        assert str(tmp_path) not in json.dumps(report)


def test_audit_is_read_only(tmp_path):
    repo = Repo(tmp_path)
    (
        repo.snapshot()
        .forecast()
        .cf()
        .evidence()
        .build()
    )
    ledgers = tmp_path / "data" / "strategy-v2" / "ledgers.db"
    trader = tmp_path / "data" / "trader.db"
    before = (ledgers.read_bytes(), trader.read_bytes())
    audit_mod.audit(tmp_path)
    assert (ledgers.read_bytes(), trader.read_bytes()) == before


def test_cli_refuses_to_write_inside_data_tree(tmp_path):
    Repo(tmp_path).snapshot().forecast().cf().evidence().build()
    out = tmp_path / "data" / "report.json"
    rc = 0
    try:
        rc = audit_mod.main(
            ["--repo-root", str(tmp_path), "--json", "--out", str(out)]
        )
    except SystemExit as exc:  # argparse error path
        rc = int(exc.code or 1)
    assert rc != 0
    assert not out.exists()


def test_cli_writes_isolated_report(tmp_path):
    Repo(tmp_path).snapshot().forecast().cf().evidence().build()
    out = tmp_path / "iso" / "report.json"
    rc = audit_mod.main(["--repo-root", str(tmp_path), "--out", str(out)])
    assert rc == 0
    report = json.loads(out.read_text())
    assert report["totals"]["lineages"] == 1
    assert report["read_only"] is True


# ---------------------------------------------------------------------------
# PR #237 third-round re-review P1/P2: frozen forecast fields actually
# validated; warehouse-missing feature snapshots are unverifiable.
# ---------------------------------------------------------------------------


def test_forecast_missing_direction_is_non_replayable(tmp_path):
    """p_raw covering only one outcome cannot count as a replayable
    frozen forecast row."""
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(p_raw='{"home": "0.5"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert rec["readiness"] == "NON_REPLAYABLE"
    assert "missing_v2_ledger" in rec["reasons"]
    assert "p_raw_not_full_hda_map" in rec["evidence"]["forecast_problems"]


def test_forecast_probabilities_must_sum_to_one(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(p_raw='{"home": "0.7", "draw": "0.3", "away": "0.3"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "p_raw_sum_not_one" in rec["evidence"]["forecast_problems"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_forecast_out_of_range_probability_rejected(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(p_calibrated='{"home": "1.4", "draw": "0.3", "away": "-0.7"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "p_calibrated_out_of_range" in rec["evidence"]["forecast_problems"]


def test_forecast_spread_must_equal_ask_minus_bid(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(spread='{"home": "0.10", "draw": "0.04", "away": "0.04"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "spread_mismatch_home" in rec["evidence"]["forecast_problems"]


# ---------------------------------------------------------------------------
# Fourth-round review P2: finiteness/range declarations match the code
# ---------------------------------------------------------------------------


def test_forecast_nan_field_is_problem_not_crash(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(q_mid='{"home": "NaN", "draw": "0.4", "away": "0.4"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "q_mid_home_not_finite" in rec["evidence"]["forecast_problems"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_forecast_infinity_field_is_problem(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(p_raw='{"home": "Infinity", "draw": "0.3", "away": "0.3"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "p_raw_home_not_finite" in rec["evidence"]["forecast_problems"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_negative_bid_out_of_range(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(best_bid='{"home": "-0.38", "draw": "0.38", "away": "0.38"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "best_bid_out_of_range" in rec["evidence"]["forecast_problems"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_negative_spread_rejected(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(spread='{"home": "-0.04", "draw": "0.04", "away": "0.04"}')
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "spread_negative" in rec["evidence"]["forecast_problems"]


def test_snapshot_duplicate_outcome_fails_closed(tmp_path):
    dup_payload = json.dumps(
        {
            "market_id": "m1",
            "quotes": [
                {"outcome": "home", "best_bid": "0.38", "best_ask": "0.42"},
                {"outcome": "home", "best_bid": "0.38", "best_ask": "0.42"},
                {"outcome": "draw", "best_bid": "0.38", "best_ask": "0.42"},
                {"outcome": "away", "best_bid": "0.38", "best_ask": "0.42"},
            ],
        }
    )
    report = (
        Repo(tmp_path)
        .snapshot(payload=dup_payload)
        .forecast()
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "snapshot_duplicate_outcome:home" in rec["evidence"]["snapshot_problems"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_snapshot_validation_requires_full_hda_frozen_maps(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast(best_bid='{"home": "0.38"}')  # draw/away missing
        .cf()
        .evidence()
        .build()
    )
    (rec,) = report["records"]
    assert "frozen_best_bid_not_full_hda_map" in rec["evidence"]["snapshot_problems"]
    assert rec["readiness"] == "NON_REPLAYABLE"


def test_full_binding_lineage_reports_validated_fields(tmp_path):
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence()
        .warehouse(
            [("fx1", "2026-09-15T00:00:00+00:00",
              f"sha256:{audit_mod._feature_snapshot_hash(_feature_payload())}",
              "{}", "2026-09-15T00:01:00Z")]
        )
        .build()
    )
    (rec,) = report["records"]
    assert rec["evidence"]["forecast_problems"] == []
    assert rec["evidence"]["snapshot_problems"] == []


def test_feature_snapshot_unverifiable_when_warehouse_row_missing(tmp_path):
    """Inline hash verified but no warehouse row: explicit
    unverifiable state, never counted as bound."""
    report = (
        Repo(tmp_path)
        .snapshot()
        .forecast()
        .cf()
        .evidence()
        .build()  # no warehouse()
    )
    (rec,) = report["records"]
    assert "feature_snapshot_unverifiable" in rec["reasons"]
    assert "missing_feature_snapshot" not in rec["reasons"]
    assert rec["evidence"]["feature_snapshot"]["warehouse_matched"] is None
    assert rec["readiness"] == "PARTIAL"
