"""Issue #581: T-24 receipt identity rejection root fix + timeout
misclassification + stranded-staging backfill.

Contract under test:

P1 (identity):
- ``_recover_bridge_execution_identity``: a dangling SPAWNED occurrence
  whose sidecar has NO execution identity but whose dispatch-scoped
  spawn-bridge response.json EXISTS (written later by the
  deterministic drain loop) gets the response-derived identity merged
  into the sidecar — through the SAME #489/#500 linkage authority
  (request session_key receipt), never a fabricated one.
- A sidecar the live dispatcher already stamped is never overwritten.
- An unlinked/malformed bridge response never becomes a trusted
  identity (fail-closed untrusted outcome).
- ``reconcile_terminal_accounting`` end-to-end: the late-response
  crash pattern (dispatcher timed out / killed before the drain wrote
  response.json; staging artifact valid) reconciles to COMPLETED_VALID
  with the truthful effective model instead of
  reconciled_identity_untrusted.

P2 (timeout window):
- ``BRIDGE_GRACE_SECONDS`` covers the drain snippet's collector margin
  (bridge_drain.WAIT_MARGIN_SECONDS) so the dispatcher's wait window
  never expires inside the sanctioned collection window.
- ``bridge_drain.WAIT_MARGIN_SECONDS`` is derived from the dispatcher
  grace, never a drifting literal.

P3 (backfill):
- ``scripts/t24_staging_backfill.py``: dry-run writes nothing; the
  plan is deterministic (same disk + db -> same plan); --apply is
  idempotent (second run = all no-op) and never overwrites an existing
  row with different content (fail-closed).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from test_k3_dispatch import _candidate, _spawned_row  # noqa: E402

from trader.delegation import (  # noqa: E402
    K3_MODEL_REF,
    DelegationStatus,
    append_delegation_record,
    default_ledger_path,
)
from trader.k3_dispatch import (  # noqa: E402
    _load_spawn_identity,
    _merge_execution_identity,
    _persist_pre_spawn_provenance,
    _recover_bridge_execution_identity,
    reconcile_terminal_accounting,
    t24_session_key,
    t24_task_id,
)

V2_PAYLOAD = {
    "market_id": "market-1",
    "researched_at": "2026-11-28T00:00:00+00:00",
    "forecast_probabilities": {"home": "0.45", "draw": "0.30", "away": "0.25"},
    "confidence": "medium",
    "evidence": [
        {
            "claim": "home side favored",
            "source_url": "https://example.com/x",
            "source_name": "example",
            "published_at": "2026-11-27T00:00:00+00:00",
        }
    ],
    "veto_reasons": [],
    "limitations": [],
    "contrary_case": "away side may steal a point",
    "summary": "home favored on form",
}


def _write_bridge_request(root: Path, dispatch_id: str, task_id: str,
                          attempt: int = 1, session_key: str | None = None,
                          model_override: str | None = None) -> Path:
    attempt_dir = root / dispatch_id / f"a{attempt}"
    attempt_dir.mkdir(parents=True, exist_ok=True)
    key = session_key or t24_session_key(task_id, dispatch_id, attempt)
    request = {
        "task_id": task_id,
        "session_key": key,
        "message": "envelope",
        "timeout_seconds": 600,
    }
    if model_override is not None:
        request["model_override"] = model_override
    path = attempt_dir / "request.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    return attempt_dir


def _write_bridge_response(attempt_dir: Path, payload: dict) -> None:
    (attempt_dir / "response.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def _ok_response(session_key: str, provider: str = "zai",
                 model: str = "glm-5.3") -> dict:
    return {
        "returncode": 0,
        "sessionKey": session_key,
        "resolvedProvider": provider,
        "resolvedModel": model,
        "fallbackUsed": False,
        "result": "done",
    }


def _arm_reconcile(tmp_path: Path, dispatch_id: str):
    """Spawn row + sidecar (pre-spawn provenance only) for run-1/epl-a-b."""
    runs_dir = tmp_path / "runs"
    run_id = "run-1"
    task_id = t24_task_id(run_id, "epl-a-b")
    append_delegation_record(
        _spawned_row(
            task_id, "2026-11-27T12:12:08+00:00",
            dispatch_id=dispatch_id, attempt=1,
        ),
        default_ledger_path(runs_dir, run_id),
    )
    _persist_pre_spawn_provenance(
        runs_dir=runs_dir, run_id=run_id, task_id=task_id,
        authoritative_absent=True, authoritative_stat=None, attempt=1,
        dispatch_id=dispatch_id,
        session_key=t24_session_key(task_id, dispatch_id, 1),
    )
    return runs_dir, run_id, task_id


# --- P1: bridge identity recovery -----------------------------------------


class TestBridgeIdentityRecovery:
    def test_late_response_identity_merged_into_sidecar(self, tmp_path):
        runs_dir = tmp_path / "runs"
        run_id = "run-1"
        task_id = t24_task_id(run_id, "epl-a-b")
        dispatch_id = "d0123456789abcdef"
        _persist_pre_spawn_provenance(
            runs_dir=runs_dir, run_id=run_id, task_id=task_id,
            authoritative_absent=True, authoritative_stat=None,
            attempt=1, dispatch_id=dispatch_id,
            session_key=t24_session_key(task_id, dispatch_id, 1),
        )
        attempt_dir = _write_bridge_request(
            runs_dir / run_id / "spawn-bridge", dispatch_id, task_id
        )
        _write_bridge_response(
            attempt_dir,
            _ok_response(t24_session_key(task_id, dispatch_id, 1)),
        )
        # sidecar has provenance but NO execution identity (dispatcher
        # crashed before _merge_execution_identity)
        identity = _load_spawn_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert identity is not None
        assert identity.get("effective_model") is None

        changed = _recover_bridge_execution_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert changed is True
        identity = _load_spawn_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert identity["effective_model"] == "zai/glm-5.3"
        # provenance fields survive the merge (R2 P0-3b contract)
        assert identity.get("session_key") == t24_session_key(
            task_id, dispatch_id, 1
        )
        assert identity["pre_spawn_authoritative_absent"] is True

    def test_live_dispatcher_sidecar_never_overwritten(self, tmp_path):
        runs_dir = tmp_path / "runs"
        run_id = "run-1"
        task_id = t24_task_id(run_id, "epl-a-b")
        dispatch_id = "d0123456789abcdef"
        _persist_pre_spawn_provenance(
            runs_dir=runs_dir, run_id=run_id, task_id=task_id,
            authoritative_absent=True, authoritative_stat=None,
            attempt=1, dispatch_id=dispatch_id,
        )
        _merge_execution_identity(
            runs_dir=runs_dir, run_id=run_id, task_id=task_id,
            outcome=SimpleNamespace(
                returncode=0, effective_model=K3_MODEL_REF,
                fallback_used=False, fallback_layer="none",
                fallback_reason=None, raw_trace={},
            ),
            attempt=1, dispatch_id=dispatch_id,
        )
        attempt_dir = _write_bridge_request(
            runs_dir / run_id / "spawn-bridge", dispatch_id, task_id
        )
        _write_bridge_response(
            attempt_dir,
            _ok_response(
                t24_session_key(task_id, dispatch_id, 1),
                provider="zai", model="glm-5.3",
            ),
        )
        changed = _recover_bridge_execution_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert changed is False
        identity = _load_spawn_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert identity["effective_model"] == K3_MODEL_REF

    def test_unlinked_response_is_never_trusted(self, tmp_path):
        runs_dir = tmp_path / "runs"
        run_id = "run-1"
        task_id = t24_task_id(run_id, "epl-a-b")
        dispatch_id = "d0123456789abcdef"
        _persist_pre_spawn_provenance(
            runs_dir=runs_dir, run_id=run_id, task_id=task_id,
            authoritative_absent=True, authoritative_stat=None,
            attempt=1, dispatch_id=dispatch_id,
        )
        attempt_dir = _write_bridge_request(
            runs_dir / run_id / "spawn-bridge", dispatch_id, task_id
        )
        # a FOREIGN session key: another child's receipt
        _write_bridge_response(
            attempt_dir, _ok_response("agent:polymarket-specialist:OTHER:a1")
        )
        changed = _recover_bridge_execution_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert changed is True  # merged, but as the UNTRUSTED outcome
        identity = _load_spawn_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert identity["effective_model"] == ""
        assert identity["returncode"] == 0

    def test_missing_response_is_a_noop(self, tmp_path):
        runs_dir = tmp_path / "runs"
        run_id = "run-1"
        task_id = t24_task_id(run_id, "epl-a-b")
        dispatch_id = "d0123456789abcdef"
        _persist_pre_spawn_provenance(
            runs_dir=runs_dir, run_id=run_id, task_id=task_id,
            authoritative_absent=True, authoritative_stat=None,
            attempt=1, dispatch_id=dispatch_id,
        )
        # bridge request exists but no response ever landed
        _write_bridge_request(
            runs_dir / run_id / "spawn-bridge", dispatch_id, task_id
        )
        changed = _recover_bridge_execution_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=dispatch_id
        )
        assert changed is False

    def test_no_dispatch_id_never_guesses(self, tmp_path):
        runs_dir = tmp_path / "runs"
        run_id = "run-1"
        task_id = t24_task_id(run_id, "epl-a-b")
        changed = _recover_bridge_execution_identity(
            runs_dir, run_id, task_id, attempt=1, dispatch_id=None
        )
        assert changed is False


class TestReconcileLateResponseEndToEnd:
    def test_late_valid_response_promotes_staging(self, tmp_path):
        """The exact 2026-11-27/28 crash pattern: dispatcher timed out
        waiting; the drain loop wrote a valid receipt-linked response
        later; the specialist's staging artifact is valid. Reconcile
        must recover COMPLETED_VALID, not identity-untrusted."""
        dispatch_id = "d0123456789abcdef"
        runs_dir, run_id, task_id = _arm_reconcile(tmp_path, dispatch_id)
        research_dir = tmp_path / "research"
        staging = research_dir / ".staging" / "epl-a-b.json"
        staging.parent.mkdir(parents=True)
        staging.write_text(json.dumps(V2_PAYLOAD), encoding="utf-8")

        attempt_dir = _write_bridge_request(
            runs_dir / run_id / "spawn-bridge", dispatch_id, task_id
        )
        _write_bridge_response(
            attempt_dir,
            _ok_response(t24_session_key(task_id, dispatch_id, 1)),
        )

        record = reconcile_terminal_accounting(
            run_id=run_id,
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=research_dir,
            runs_dir=runs_dir,
            now=None,
            research_contract="v2",
        )
        assert record.status is DelegationStatus.COMPLETED_VALID
        assert record.error_class == "reconciled_promoted"
        assert record.effective_model == "zai/glm-5.3"
        # the staging artifact was promoted to the authoritative path
        final = research_dir / "epl-a-b.json"
        assert final.is_file()
        assert not staging.exists()

    def test_late_foreign_response_stays_fail_closed(self, tmp_path):
        """Negative test: a receipt-UNlinked late response must keep
        the fail-closed identity-untrusted outcome — the recovery
        never launders another child's response into a success."""
        dispatch_id = "d0123456789abcdef"
        runs_dir, run_id, task_id = _arm_reconcile(tmp_path, dispatch_id)
        research_dir = tmp_path / "research"
        staging = research_dir / ".staging" / "epl-a-b.json"
        staging.parent.mkdir(parents=True)
        staging.write_text(json.dumps(V2_PAYLOAD), encoding="utf-8")

        attempt_dir = _write_bridge_request(
            runs_dir / run_id / "spawn-bridge", dispatch_id, task_id
        )
        _write_bridge_response(
            attempt_dir, _ok_response("agent:other:child:a1")
        )

        record = reconcile_terminal_accounting(
            run_id=run_id,
            workflow_id="wf-1",
            candidate=_candidate(),
            research_dir=research_dir,
            runs_dir=runs_dir,
            now=None,
            research_contract="v2",
        )
        assert record.status is DelegationStatus.FAILED_PROVIDER
        assert record.error_class == "reconciled_identity_untrusted"
        # fail-closed: nothing promoted
        assert not (research_dir / "epl-a-b.json").exists()


# --- P2: timeout window alignment ------------------------------------------


class TestTimeoutWindowAlignment:
    def test_dispatcher_grace_covers_drain_collector_margin(self):
        from trader.spawn_proxy import BRIDGE_GRACE_SECONDS

        assert BRIDGE_GRACE_SECONDS >= 90

    def test_drain_margin_follows_dispatcher_grace(self):
        import bridge_drain

        assert (
            bridge_drain.WAIT_MARGIN_SECONDS >= 90
        )
        from trader.spawn_proxy import BRIDGE_GRACE_SECONDS

        # the drain snippet must never give up BEFORE the dispatcher
        assert (
            bridge_drain.WAIT_MARGIN_SECONDS
            <= BRIDGE_GRACE_SECONDS
        )


# --- P3: backfill script ----------------------------------------------------


def _make_run(runs_dir: Path, run_id: str, keys: dict[str, dict]) -> None:
    """keys: candidate_key -> {'market_id':..., 'staging': bool,
    'authoritative': bool, 'payload': dict}"""
    run_dir = runs_dir / run_id
    (run_dir / "research" / ".staging").mkdir(parents=True, exist_ok=True)
    manifest = {
        "run_id": run_id,
        "created_at": "2026-11-01T00:00:00Z",
        "horizon_hours": 48,
        "candidates": [
            {
                "candidate_key": key,
                "market_id": spec["market_id"],
            }
            for key, spec in keys.items()
        ],
    }
    (run_dir / "candidates.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    for key, spec in keys.items():
        payload = dict(V2_PAYLOAD)
        payload["market_id"] = spec["market_id"]
        if spec.get("authoritative"):
            (run_dir / "research" / f"{key}.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )
        if spec.get("staging"):
            (run_dir / "research" / ".staging" / f"{key}.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )


def _make_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE markets(
            market_id TEXT PRIMARY KEY, event_id TEXT, league TEXT,
            title TEXT, starts_at TEXT, rules TEXT, rules_verified INTEGER,
            neg_risk INTEGER, payload_json TEXT);
        CREATE TABLE research_runs(
            id TEXT PRIMARY KEY,
            market_id TEXT NOT NULL REFERENCES markets(market_id),
            phase TEXT NOT NULL CHECK(phase IN ('T24','T2')),
            created_at TEXT NOT NULL,
            assessment_json TEXT NOT NULL);
        """
    )
    conn.commit()
    conn.close()


class TestBackfillScript:
    def test_dry_run_writes_nothing(self, tmp_path, capsys):
        import t24_staging_backfill as bf

        runs_dir = tmp_path / "runs"
        _make_run(runs_dir, "20261101T000000Z", {
            "m001": {"market_id": "111", "authoritative": True},
            "m002": {"market_id": "222", "staging": True},
        })
        db_path = tmp_path / "trader.db"
        _make_db(db_path)
        rc = bf.main([
            "--runs-dir", str(runs_dir), "--db", str(db_path),
            "--since", "20261016",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "dry-run: nothing written" in out
        assert "missing (would insert): 1" in out
        assert "staging promotions" in out
        # nothing changed on disk
        assert (runs_dir / "20261101T000000Z" / "research" / ".staging"
                / "m002.json").is_file()
        assert not (runs_dir / "20261101T000000Z" / "research"
                    / "m002.json").exists()
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        assert conn.execute(
            "SELECT count(*) FROM research_runs"
        ).fetchone()[0] == 0
        conn.close()

    def test_apply_is_idempotent_and_deterministic(self, tmp_path, capsys):
        import t24_staging_backfill as bf

        runs_dir = tmp_path / "runs"
        _make_run(runs_dir, "20261101T000000Z", {
            "m001": {"market_id": "111", "authoritative": True},
            "m002": {"market_id": "222", "staging": True},
            "m003": {"market_id": "333", "staging": True,
                     "authoritative": True},  # conflict: kept as evidence
        })
        db_path = tmp_path / "trader.db"
        _make_db(db_path)
        # seed markets so the FK holds
        conn = sqlite3.connect(str(db_path))
        for mid in ("111", "222", "333"):
            conn.execute(
                "INSERT INTO markets VALUES (?,?,?,?,?,?,?,?,?)",
                (mid, "e", "l", "t", "2026-11-02T00:00:00Z", "r", 1, 0,
                 "{}"),
            )
        conn.commit()
        conn.close()

        rc = bf.main([
            "--runs-dir", str(runs_dir), "--db", str(db_path),
            "--since", "20261016", "--apply",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "applied staging promotions: 1" in out
        assert "applied research_runs inserts: 3" in out  # m001 + m003 + promoted m002
        assert "idempotency check: missing now 0" in out
        # m003: staging kept as evidence, authoritative untouched
        assert (runs_dir / "20261101T000000Z" / "research" / ".staging"
                / "m003.json").is_file()
        # m002 promoted
        assert (runs_dir / "20261101T000000Z" / "research"
                / "m002.json").is_file()

        # SECOND apply run: everything no-op, exit 0
        rc2 = bf.main([
            "--runs-dir", str(runs_dir), "--db", str(db_path),
            "--since", "20261016", "--apply",
        ])
        assert rc2 == 0
        out2 = capsys.readouterr().out
        assert "applied research_runs inserts: 0" in out2
        assert "applied staging promotions: 0" in out2

        # third: dry-run must report a fully clean state
        rc3 = bf.main([
            "--runs-dir", str(runs_dir), "--db", str(db_path),
            "--since", "20261016",
        ])
        assert rc3 == 0
        out3 = capsys.readouterr().out
        assert "missing (would insert): 0" in out3

    def test_existing_row_content_mismatch_fails_closed(
        self, tmp_path, capsys,
    ):
        import t24_staging_backfill as bf

        runs_dir = tmp_path / "runs"
        _make_run(runs_dir, "20261101T000000Z", {
            "m001": {"market_id": "111", "authoritative": True},
        })
        db_path = tmp_path / "trader.db"
        _make_db(db_path)
        conn = sqlite3.connect(str(db_path))
        conn.execute(
            "INSERT INTO markets VALUES (?,?,?,?,?,?,?,?,?)",
            ("111", "e", "l", "t", "2026-11-02T00:00:00Z", "r", 1, 0,
             "{}"),
        )
        conn.execute(
            "INSERT INTO research_runs VALUES (?,?,?,?,?)",
            ("edge-sized-v2:20261101T000000Z:111", "111", "T24",
             "2026-11-01T00:00:00Z", '{"different":"content"}'),
        )
        conn.commit()
        conn.close()
        rc = bf.main([
            "--runs-dir", str(runs_dir), "--db", str(db_path),
            "--since", "20261016", "--apply",
        ])
        assert rc == 2
        err = capsys.readouterr().err
        assert "CONTENT MISMATCH" in err or "BACKFILL-FAILED" in err
        # original row untouched
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        row = conn.execute(
            "SELECT assessment_json FROM research_runs WHERE id=?",
            ("edge-sized-v2:20261101T000000Z:111",),
        ).fetchone()
        assert json.loads(row[0]) == {"different": "content"}
        conn.close()

    def test_invalid_artifact_fail_closed_skipped(self, tmp_path, capsys):
        import t24_staging_backfill as bf

        runs_dir = tmp_path / "runs"
        run_dir = runs_dir / "20261101T000000Z"
        _make_run(runs_dir, "20261101T000000Z", {"m001": {"market_id": "111"}})
        bad = dict(V2_PAYLOAD)
        bad["forecast_probabilities"] = {
            "home": "0.9", "draw": "0.9", "away": "0.9",  # sum != 1
        }
        (run_dir / "research" / ".staging" / "m001.json").write_text(
            json.dumps(bad), encoding="utf-8"
        )
        db_path = tmp_path / "trader.db"
        _make_db(db_path)
        rc = bf.main([
            "--runs-dir", str(runs_dir), "--db", str(db_path),
            "--since", "20261016",
        ])
        assert rc == 0
        out = capsys.readouterr().out
        assert "invalid artifacts (fail-closed, skipped): 1" in out
        assert "missing (would insert): 0" in out
