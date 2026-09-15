# Hermetic tests for scripts/audit_replay_readiness.py (issue #236 PR-A §四).
#
# Everything runs against a tmp_path repository skeleton: fixture
# ledgers/trader DBs and runs/ evidence. No live DB is ever opened.

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import audit_replay_readiness as audit_mod  # noqa: E402


def _make_ledgers(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE forecast_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lineage_key TEXT UNIQUE, market_id TEXT, decision_ts TEXT,
            snapshot_ts TEXT, snapshot_id INTEGER,
            p_raw TEXT, p_calibrated TEXT, calibration_version TEXT,
            provenance TEXT, q_mid TEXT, best_bid TEXT, best_ask TEXT,
            spread TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE counterfactual_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lineage_key TEXT UNIQUE, market_id TEXT, decision_ts TEXT,
            snapshot_ts TEXT, snapshot_id INTEGER, outcome TEXT
        )
        """
    )
    for row in rows:
        conn.execute(
            "INSERT INTO forecast_ledger (lineage_key, market_id, decision_ts,"
            " snapshot_ts, snapshot_id, p_raw, p_calibrated,"
            " calibration_version, provenance, q_mid, best_bid, best_ask,"
            " spread) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            row,
        )
    for market in {"m1", "m2", "m3"}:
        conn.execute(
            "INSERT INTO counterfactual_ledger (lineage_key, market_id,"
            " decision_ts, snapshot_ts, snapshot_id, outcome)"
            " VALUES (?,?,?,?,?,?)",
            (f"{market}-cf", market, "t", "t", 1, "home"),
        )
    conn.commit()
    conn.close()


def _make_trader(path, snapshot_ids):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE market_snapshots (id INTEGER PRIMARY KEY)")
    for sid in snapshot_ids:
        conn.execute("INSERT INTO market_snapshots VALUES (?)", (sid,))
    conn.commit()
    conn.close()


def _prov(dispatch="d" * 32, prompt_hash="p" * 64):
    return json.dumps(
        {
            "code_revision": "a" * 40,
            "model": "zai/glm-5.2",
            "requested_model": "kimi/k3",
            "dispatch_id": dispatch,
            "prompt_hash": prompt_hash,
        }
    )


def _setup_repo(tmp_path, *, envelope_bytes=b"ENVELOPE", with_envelope=True,
                 recorded_sha=None):
    run_dir = tmp_path / "runs" / "20260915T000150Z"
    staging = run_dir / "research" / ".staging"
    staging.mkdir(parents=True)
    envelope_path = staging / f"m1.v2.envelope.{'d'*32}.attempt-1.json"
    envelope_path.write_bytes(envelope_bytes)
    attempts = run_dir / "delegation-attempts"
    attempts.mkdir()
    attempt_path = attempts / f"run-t24-m1.{'d'*32}.attempt1.json"
    attempt_path.write_text(
        json.dumps(
            {
                "dispatch_id": "d" * 32,
                "message_sha256": recorded_sha
                or hashlib.sha256(envelope_bytes).hexdigest(),
            }
        )
    )
    if not with_envelope:
        envelope_path.unlink()

    rows = [
        # m1: strategy-complete lineage with envelope/prompt bytes
        ("r1|m1", "m1", "2026-09-15T00:00:00+00:00", "t", 10,
         "0.5", "0.5", "identity-v0", _prov(), "0.4", "0.38", "0.42", "0.04"),
        # m2: market snapshot missing in trader.db
        ("r2|m2", "m2", "2026-09-15T00:00:00+00:00", "t", 11,
         "0.5", "0.5", "identity-v0", _prov("e" * 32), "0.4", "0.38", "0.42", "0.04"),
        # m3: pre-#104 style provenance gap
        ("r3|m3", "m3", "2026-09-14T00:00:00+00:00", "t", 10,
         "0.5", "0.5", "identity-v0", "{}", "0.4", "0.38", "0.42", "0.04"),
    ]
    _make_ledgers(tmp_path / "data" / "strategy-v2" / "ledgers.db", rows)
    _make_trader(tmp_path / "data" / "trader.db", [10])
    return tmp_path


def test_audit_classifications(tmp_path):
    root = _setup_repo(tmp_path)
    report = audit_mod.audit(root)
    by_market = {r["market_id"]: r for r in report["records"]}

    # m1: full strategy inputs + envelope + prompt bytes, but no frozen
    # retrieval content / feature snapshot -> FULL_STRATEGY_REPLAY
    assert by_market["m1"]["readiness"] == "FULL_STRATEGY_REPLAY"
    assert "missing_retrieval_content" in by_market["m1"]["reasons"]
    assert "missing_prompt_bytes" not in by_market["m1"]["reasons"]

    # m2: snapshot id absent from trader.db -> NON_REPLAYABLE
    assert by_market["m2"]["readiness"] == "NON_REPLAYABLE"
    assert "missing_market_snapshot" in by_market["m2"]["reasons"]

    # m3: empty provenance -> pre-#104 gap
    assert by_market["m3"]["readiness"] == "NON_REPLAYABLE"
    assert "pre_issue104_lineage_gap" in by_market["m3"]["reasons"]

    assert report["totals"]["lineages"] == 3
    assert report["totals"]["by_level"]["FULL_STRATEGY_REPLAY"] == 1
    assert report["totals"]["by_level"]["NON_REPLAYABLE"] == 2


def test_audit_detects_hash_mismatch(tmp_path):
    root = _setup_repo(
        tmp_path,
        envelope_bytes=b"TAMPERED ENVELOPE",
        with_envelope=True,
        recorded_sha=hashlib.sha256(b"ENVELOPE").hexdigest(),
    )
    report = audit_mod.audit(root)
    (m1,) = [r for r in report["records"] if r["market_id"] == "m1"]
    assert "hash_mismatch" in m1["reasons"]
    assert m1["readiness"] == "NON_REPLAYABLE"


def test_audit_missing_envelope_downgrades(tmp_path):
    root = _setup_repo(tmp_path, with_envelope=False)
    report = audit_mod.audit(root)
    (m1,) = [r for r in report["records"] if r["market_id"] == "m1"]
    assert "missing_prompt_bytes" in m1["reasons"]
    assert "missing_envelope" not in m1["reasons"]  # attempt record exists
    assert m1["readiness"] == "FULL_STRATEGY_REPLAY"


def test_audit_is_read_only(tmp_path):
    root = _setup_repo(tmp_path)
    ledgers = root / "data" / "strategy-v2" / "ledgers.db"
    trader = root / "data" / "trader.db"
    before = (ledgers.read_bytes(), trader.read_bytes())
    audit_mod.audit(root)
    assert (ledgers.read_bytes(), trader.read_bytes()) == before


def test_cli_refuses_to_write_inside_data_tree(tmp_path, capsys):
    root = _setup_repo(tmp_path)
    out = root / "data" / "report.json"
    rc = 0
    try:
        rc = audit_mod.main(["--repo-root", str(root), "--json", "--out", str(out)])
    except SystemExit as exc:  # argparse error path
        rc = int(exc.code or 1)
    assert rc != 0
    assert not out.exists()


def test_cli_writes_isolated_report(tmp_path):
    root = _setup_repo(tmp_path)
    out = tmp_path / "iso" / "report.json"
    rc = audit_mod.main(["--repo-root", str(root), "--out", str(out)])
    assert rc == 0
    report = json.loads(out.read_text())
    assert report["totals"]["lineages"] == 3
    assert report["read_only"] is True
