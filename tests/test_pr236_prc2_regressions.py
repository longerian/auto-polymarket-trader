"""#236 PR-C2 Gate-0 wiring regressions.

Mount points exercised (see the PR body scope statement):

1. raw producer response — ``persist_raw_producer_response``: full
   capture, size-cap excerpt degrade (+ durable journal), secret
   refusal (bytes never persisted), idempotent re-publish, conflict
   poison; ``spawn_specialist`` propagates ``raw_response``.
2. delegation receipt — the winning (dispatch_id, attempt)
   COMPLETED_VALID ledger record is bound into the bundle manifest;
   a miss is journaled (``delegation_receipt_not_found``) without
   blocking the bundle.
3. feature snapshot into ``run_v2_decision`` bundles — durable
   evidence chain (receipt status + envelope input_ref + READ-ONLY
   hash-verified warehouse row); build_failed honest marker; hash
   mismatch journaled and refused.
4. retrieval references — the envelope ``context_manifest`` frozen
   as its own references-only evidence artifact (NOT counted as
   retrieval content, #259 P1-4).
5. strategy-plan + T2-dispatch sidecars — write-once at the real
   production write points, idempotent, conflict-poisoned, and the
   live-runs test-mode guard.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.delegation import (
    DelegationRecord,
    DelegationStatus,
    append_delegation_record,
)
from trader.replay.pipeline_hooks import (
    RAW_EXCERPT_BYTES,
    RAW_RESPONSE_MAX_BYTES,
    DispatchCaptureConflictError,
    capture_v2_decision_bundle,
    persist_dispatch_capture,
    persist_raw_producer_response,
    persist_strategy_plan_capture,
    persist_t2_dispatch_capture,
    read_capture_failures,
)
from trader.replay.readiness import (
    ALL_REASON_CODES,
    DELEGATION_RECEIPT_NOT_FOUND,
    FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED,
    RAW_PRODUCER_RESPONSE_DEGRADED,
)

REPO_SHA = "a" * 40
RUN_ID = "run-x"
CAND = "candA"
TASK_ID = f"{RUN_ID}-t24-{CAND}"


# -- shared builders ---------------------------------------------------------


def _sidecar(
    runs: Path,
    dispatch_id: str,
    *,
    attempt: int = 1,
    envelope_body: dict | None = None,
) -> Path:
    body = envelope_body if envelope_body is not None else {"task_id": TASK_ID}
    msg = (
        "# header\n" + json.dumps(body, indent=2, sort_keys=True)
    ).encode()
    msg_path = runs / f"msg-{dispatch_id}.a{attempt}.json"
    msg_path.parent.mkdir(parents=True, exist_ok=True)
    msg_path.write_bytes(msg)
    return persist_dispatch_capture(
        runs_dir=runs,
        run_id=RUN_ID,
        task_id=TASK_ID,
        envelope_path=msg_path,
        message_path=msg_path,
        requested_model="kimi/k3",
        effective_model="kimi/k3",
        fallback_used=False,
        attempt=attempt,
        dispatch_id=dispatch_id,
    )


def _receipt(
    runs: Path,
    dispatch_id: str,
    *,
    attempt: int = 1,
    feature_snapshot_status: str | None = None,
) -> None:
    append_delegation_record(
        DelegationRecord(
            task_id=TASK_ID,
            phase="t24_research",
            subject_id=CAND,
            run_id=RUN_ID,
            dispatch_id=dispatch_id,
            attempt=attempt,
            requested_model="kimi/k3",
            effective_model="kimi/k3",
            status=DelegationStatus.COMPLETED_VALID,
            validation_result="valid",
            research_regime="B" if feature_snapshot_status else None,
            feature_snapshot_status=feature_snapshot_status,
        ),
        runs / RUN_ID / "delegations.jsonl",
    )


def _warehouse_with_snapshot(
    tmp_path: Path, monkeypatch, fixture_id: str, decision_at: str
) -> tuple[str, str]:
    from trader.football.features import feature_snapshot_hash
    from trader.football.timeutil import canonical_utc
    from trader.football.warehouse import FootballWarehouse

    db = tmp_path / "football.db"
    monkeypatch.setenv("AUTO_POLYMARKET_FOOTBALL_DB_PATH", str(db))
    wh = FootballWarehouse.open(db)
    wh.upsert_competition(
        "eng.1", "Premier League", kind="league",
        country="England", tier=1, now="2026-09-15T12:00:00+00:00",
    )
    for team in ("alpha", "beta"):
        wh.upsert_team(
            team, team.title(), "England", now="2026-09-15T12:00:00+00:00"
        )
    wh.upsert_fixture(
        fixture_id,
        "eng.1",
        "2026-09-17T19:00:00+00:00",
        "alpha",
        "beta",
        provider="football-data",
        provider_fixture_id="2026-09-17-ALPHA-BETA",
        provider_observed_at="2026-09-15T12:00:00+00:00",
        now="2026-09-15T12:00:00+00:00",
        season="2026-27",
        occurrence_key="md-1",
    )
    cutoff = canonical_utc(decision_at)
    payload = {
        "schema_version": 1,
        "fixture_id": fixture_id,
        "decision_at": cutoff,
        "kickoff_at": "2026-09-17T19:00:00+00:00",
        "home": {"team_id": "alpha", "elo": None, "recent_form": None},
        "away": {"team_id": "beta", "elo": None, "recent_form": None},
        "injuries": None,
        "lineups": None,
    }
    payload["payload_hash"] = feature_snapshot_hash(payload)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    wh.record_feature_snapshot(
        fixture_id=fixture_id,
        decision_at=cutoff,
        payload_hash=payload["payload_hash"],
        payload_json=canonical,
        now=cutoff,
    )
    wh.close()
    return payload["payload_hash"], canonical


def _bundle(
    runs: Path,
    data_root: Path,
    dispatch_id: str,
    *,
    attempt: int = 1,
) -> bool:
    data_root.mkdir(parents=True, exist_ok=True)
    from test_replay_capture import (
        _counterfactual_bytes,
        _forecast_bytes,
        _snapshot_bytes,
    )

    return capture_v2_decision_bundle(
        store_root=data_root,
        runs_dir=runs,
        research_run_id=RUN_ID,
        market_id="m002",
        lineage_key="m002-T24-a1",
        decision_at="2026-09-16T09:00:00+00:00",
        decision_cutoff="2026-09-17T18:30:00+00:00",
        research_regime="B",
        repo_sha=REPO_SHA,
        candidate_key=CAND,
        dispatch_id=dispatch_id,
        attempt=attempt,
        research_json=b'{"forecast_probabilities":{}}',
        forecast_payload=_forecast_bytes("m002", 42),
        counterfactual_rows=json.loads(
            _counterfactual_bytes("m002", 42)
        )["rows"],
        market_snapshot=json.loads(_snapshot_bytes("m002", 42)),
        snapshot_id=42,
        config_bytes=b'{"kelly_discount":"0.25"}',
        strategy_bytes=b'{"strategy":"football_1x2"}',
        sizing_bytes=b'{"tick_size":"0.01"}',
        risk_snapshot_bytes=b'{"equity":"1000"}',
        calibration_version="cal-2026-08",
        research_schema_bytes=b'{"type":"object","required":["forecast_probabilities"]}',
    )


def _bundle_files(data_root: Path, bundle_id: str) -> list[str]:
    manifest = json.loads(
        (
            data_root / "replay-bundles" / bundle_id / "manifest.json"
        ).read_bytes()
    )
    return [e["path"] for e in manifest["files"]]


# ---------------------------------------------------------------------------
# 1. raw producer response
# ---------------------------------------------------------------------------


class TestRawProducerResponse:
    def test_full_capture_then_idempotent(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d1")
        raw = b'{"executionTrace":{"winnerProvider":"kimi"}}'
        p = persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d1",
            attempt=1,
            raw=raw,
        )
        assert p is not None and p.read_bytes() == raw
        meta = json.loads((d / "raw-producer-response.meta.json").read_bytes())
        assert meta["capture_level"] == "full"
        # identical re-publish is an idempotent no-op
        persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d1",
            attempt=1,
            raw=raw,
        )
        assert p.read_bytes() == raw
        assert read_capture_failures(runs, RUN_ID) == []

    def test_oversize_degrades_to_excerpt_and_journals(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d2")
        raw = b"x" * (RAW_RESPONSE_MAX_BYTES + 1)
        p = persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d2",
            attempt=1,
            raw=raw,
        )
        assert len(p.read_bytes()) == RAW_EXCERPT_BYTES
        meta = json.loads((d / "raw-producer-response.meta.json").read_bytes())
        assert meta["capture_level"] == "excerpt"
        assert meta["bytes_total"] == len(raw)
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == RAW_PRODUCER_RESPONSE_DEGRADED
            for f in failures
        )

    def test_secret_hit_refuses_bytes(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d3")
        raw = b'{"note":"sk-abcdefghijklmnopqrst"}'
        p = persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d3",
            attempt=1,
            raw=raw,
        )
        assert p is None  # bytes NEVER persisted
        assert not (d / "raw-producer-response.bin").is_file()
        meta = json.loads((d / "raw-producer-response.meta.json").read_bytes())
        assert meta["capture_level"] == "refused_secret"
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == RAW_PRODUCER_RESPONSE_DEGRADED
            for f in failures
        )

    def test_conflicting_bytes_poison_scope(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        d = _sidecar(runs, "d4")
        persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d4",
            attempt=1,
            raw=b"first",
        )
        with pytest.raises(DispatchCaptureConflictError):
            persist_raw_producer_response(
                runs_dir=runs,
                run_id=RUN_ID,
                task_id=TASK_ID,
                dispatch_id="d4",
                attempt=1,
                raw=b"DIFFERENT",
            )
        assert (d / "conflict.json").is_file()

    def test_no_sidecar_is_silent_noop(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        assert (
            persist_raw_producer_response(
                runs_dir=runs,
                run_id=RUN_ID,
                task_id=TASK_ID,
                dispatch_id="missing",
                attempt=1,
                raw=b"{}",
            )
            is None
        )

    def test_spawn_specialist_propagates_raw_response(
        self, tmp_path: Path
    ) -> None:
        from trader.k3_dispatch import spawn_specialist

        stdout = json.dumps(
            {"executionTrace": {"winnerProvider": "kimi", "winnerModel": "k3"}}
        )

        import types

        outcome = spawn_specialist(
            task_id="t",
            message_path=tmp_path / "m.json",
            timeout_seconds=10,
            runner=lambda *a, **k: types.SimpleNamespace(
                returncode=0, stdout=stdout
            ),
            dispatch_id="dd",
            attempt=1,
        )
        assert outcome.raw_response == stdout.encode()
        assert outcome.effective_model == "kimi/k3"


# ---------------------------------------------------------------------------
# 2+3+4. bundle binding: receipt / feature snapshot / retrieval refs
# ---------------------------------------------------------------------------


class TestBundleGate0Bindings:
    def test_receipt_raw_response_feature_and_retrieval_bound(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        payload_hash, payload_json = _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-2026-09-16-eng-1", "2026-09-16T08:00:00Z"
        )
        envelope = {
            "task_id": TASK_ID,
            "context_manifest": {
                "memory_entry_ids": [],
                "retrieval_queries": ["eng-premier-form"],
                "tools": [],
            },
            "input_refs": [
                {
                    "type": "football_feature_snapshot_v1",
                    "fixture_id": "f-2026-09-16-eng-1",
                    "decision_at": "2026-09-16T08:00:00Z",
                    "payload_hash": payload_hash,
                }
            ],
        }
        _sidecar(runs, "d10", envelope_body=envelope)
        persist_raw_producer_response(
            runs_dir=runs,
            run_id=RUN_ID,
            task_id=TASK_ID,
            dispatch_id="d10",
            attempt=1,
            raw=b'{"ok":true}',
        )
        _receipt(
            runs,
            "d10",
            feature_snapshot_status="ok",
        )
        assert _bundle(runs, data, "d10")
        files = _bundle_files(data, "T24-m002-m002-T24-a1-a1")
        assert "outputs/delegation-receipt.json" in files
        assert "outputs/raw-producer-response.bin" in files
        assert "inputs/football-feature-snapshot.json" in files
        # #259 P1-4: the context manifest is frozen as references-only
        # evidence under inputs/context-manifest/ — it must NOT appear
        # as retrieval content under inputs/context/ (readiness's
        # has_retrieval_content must reflect REAL retrieval bytes).
        manifest_evidence = [
            p for p in files if p.startswith("inputs/context-manifest/")
        ]
        assert manifest_evidence, "context manifest must be frozen"
        assert not [p for p in files if p.startswith("inputs/context/")]
        from trader.replay.contract import BundleStore

        manifest = BundleStore(data).load_manifest(
            "T24-m002-m002-T24-a1-a1"
        )
        assert manifest.retrieval_refs == []
        classification = BundleStore(data).readiness(
            "T24-m002-m002-T24-a1-a1"
        )
        assert "missing_retrieval_content" in classification.reasons
        # #259 P1-3: the bound feature snapshot is the EXACT inline
        # decision-time payload (hash-verified warehouse row bytes),
        # not a rebuilt representation.
        snap_bytes = (
            data
            / "replay-bundles"
            / "T24-m002-m002-T24-a1-a1"
            / "inputs"
            / "football-feature-snapshot.json"
        ).read_bytes()
        assert snap_bytes == payload_json.encode()

    def test_missing_receipt_journals_not_blocks(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        _sidecar(runs, "d11")
        # no ledger receipt at all
        assert _bundle(runs, data, "d11")
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == DELEGATION_RECEIPT_NOT_FOUND
            for f in failures
        )

    def test_feature_snapshot_hash_mismatch_refused(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-2", "2026-09-16T08:00:00Z"
        )
        envelope = {
            "task_id": TASK_ID,
            "input_refs": [
                {
                    "type": "football_feature_snapshot_v1",
                    "fixture_id": "f-2",
                    "decision_at": "2026-09-16T08:00:00Z",
                    "payload_hash": "0" * 64,  # WRONG hash
                }
            ],
        }
        _sidecar(runs, "d12", envelope_body=envelope)
        _receipt(runs, "d12", feature_snapshot_status="ok")
        assert _bundle(runs, data, "d12")
        files = _bundle_files(data, "T24-m002-m002-T24-a1-a1")
        assert "inputs/football-feature-snapshot.json" not in files
        failures = read_capture_failures(runs, RUN_ID)
        assert any(
            f["reason_code"] == FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED
            for f in failures
        )

    def test_build_failed_status_captured_honestly(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        data = tmp_path / "data"
        _sidecar(runs, "d13")
        _receipt(
            runs, "d13", feature_snapshot_status="build_failed:unknown_fixture"
        )
        assert _bundle(runs, data, "d13")
        manifest = json.loads(
            (
                data / "replay-bundles" / "T24-m002-m002-T24-a1-a1" / "manifest.json"
            ).read_bytes()
        )
        assert manifest["feature_snapshot"]["build_status"] == "build_failed"


# ---------------------------------------------------------------------------
# 5. strategy-plan + T2-dispatch sidecars
# ---------------------------------------------------------------------------


class TestPlanAndT2DispatchSidecars:
    def test_plan_capture_write_once_idempotent(self, tmp_path: Path) -> None:
        runs = tmp_path / "runs"
        plan = runs / RUN_ID / "strategy-plan.json"
        plan.parent.mkdir(parents=True)
        plan.write_bytes(b'{"plan":1}')
        target = persist_strategy_plan_capture(
            runs_dir=runs, phase="T24", plan_path=plan
        )
        assert target is not None and target.read_bytes() == b'{"plan":1}'
        persist_strategy_plan_capture(
            runs_dir=runs, phase="T24", plan_path=plan
        )  # idempotent
        plan.write_bytes(b'{"plan":2}')
        with pytest.raises(DispatchCaptureConflictError):
            persist_strategy_plan_capture(
                runs_dir=runs, phase="T24", plan_path=plan
            )
        assert target.read_bytes() == b'{"plan":1}'  # never overwritten

    def test_t2_dispatch_capture_scoped_by_claim(
        self, tmp_path: Path
    ) -> None:
        runs = tmp_path / "runs"
        d = persist_t2_dispatch_capture(
            runs_dir=runs,
            run_id="auto-occ-1",
            workflow_id="wf-1",
            market_id="mkt-9",
            attempt=1,
            prompt="do the T-2 ladder read-only",
            command="python trader.py daily-run ...",
            scheduled_for="2026-09-17T10:00:00+00:00",
            lease_expires_at="2026-09-17T11:00:00+00:00",
        )
        assert (d / "prompt-message.bin").read_bytes() == (
            b"do the T-2 ladder read-only"
        )
        ident = json.loads((d / "identity.json").read_bytes())
        assert ident["kind"] == "t2_dispatch_claim"
        assert ident["market_id"] == "mkt-9"
        # same claim again: idempotent; different prompt: poisoned
        persist_t2_dispatch_capture(
            runs_dir=runs,
            run_id="auto-occ-1",
            workflow_id="wf-1",
            market_id="mkt-9",
            attempt=1,
            prompt="do the T-2 ladder read-only",
            command="python trader.py daily-run ...",
            scheduled_for="2026-09-17T10:00:00+00:00",
            lease_expires_at="2026-09-17T11:00:00+00:00",
        )
        with pytest.raises(DispatchCaptureConflictError):
            persist_t2_dispatch_capture(
                runs_dir=runs,
                run_id="auto-occ-1",
                workflow_id="wf-1",
                market_id="mkt-9",
                attempt=1,
                prompt="DIFFERENT PROMPT",
                command="python trader.py daily-run ...",
                scheduled_for="2026-09-17T10:00:00+00:00",
                lease_expires_at="2026-09-17T11:00:00+00:00",
            )
        assert (d / "conflict.json").is_file()

    def test_new_journal_codes_registered(self) -> None:
        assert RAW_PRODUCER_RESPONSE_DEGRADED in ALL_REASON_CODES
        assert DELEGATION_RECEIPT_NOT_FOUND in ALL_REASON_CODES
        assert FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED in ALL_REASON_CODES


# ---------------------------------------------------------------------------
# PR #259 final review fixes: 4×P1 + 1×P2
# ---------------------------------------------------------------------------


class TestPR259FinalReviewFixes:
    def test_repo_root_resolves_to_repo_layout(self) -> None:
        """P1-1: ``_REPO_ROOT`` must be the REPO root (parent of
        ``trader/``), never ``<repo>/trader`` — the default
        ``data``/``runs`` roots must land inside the PR-B backup-
        covered repository tree."""
        import trader.replay.pipeline_hooks as ph
        from trader.dbpaths import repo_root

        assert ph._REPO_ROOT == repo_root()
        assert ph._REPO_ROOT == Path(ph.__file__).resolve().parents[2]
        assert ph._REPO_ROOT != Path(ph.__file__).resolve().parents[1]
        # the repo-root layout (committed data/ tree) exists there
        assert (ph._REPO_ROOT / "data").is_dir()
        # the buggy resolution's tree must not exist / be used
        assert not (ph._REPO_ROOT / "trader" / "data").exists()
        assert not (ph._REPO_ROOT / "trader" / "runs").exists()

    def test_two_different_plans_publish_independently(
        self, tmp_path: Path
    ) -> None:
        """P1-2 counter-example: after plan A is published, a
        DIFFERENT plan B must still publish successfully — B lands,
        A's bytes stay unchanged, nothing raises, nothing journals
        (the old shared-directory rename structurally killed every
        plan after the first)."""
        runs = tmp_path / "runs"
        plan_a = runs / RUN_ID / "strategy-plan.json"
        plan_a.parent.mkdir(parents=True)
        plan_a.write_bytes(b'{"plan":"A"}')
        target_a = persist_strategy_plan_capture(
            runs_dir=runs, phase="T24", plan_path=plan_a
        )
        assert target_a is not None
        assert target_a.read_bytes() == b'{"plan":"A"}'

        plan_b = (
            runs / RUN_ID / "t2" / "attempt-1" / "t2-strategy-plan.json"
        )
        plan_b.parent.mkdir(parents=True)
        plan_b.write_bytes(b'{"plan":"B","markets":["m1","m2"]}')
        target_b = persist_strategy_plan_capture(  # must NOT raise
            runs_dir=runs, phase="T2", plan_path=plan_b
        )
        assert target_b is not None
        assert (
            target_b.read_bytes() == b'{"plan":"B","markets":["m1","m2"]}'
        )
        assert target_a.read_bytes() == b'{"plan":"A"}'  # untouched
        assert target_a != target_b  # per-plan exclusive sidecar dirs
        assert read_capture_failures(runs, RUN_ID) == []

    def test_feature_snapshot_binds_exact_decision_time_bytes(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """P1-3: the bound bytes must be the INLINE hash-verified
        warehouse-row payload — never a rebuild from the current
        warehouse (post-decision backfill with observed_at ≤ cutoff
        could otherwise silently drift the "bound" snapshot away
        from what the producer actually consumed)."""
        payload_hash, payload_json = _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-p13", "2026-09-16T08:00:00Z"
        )
        # guard: any regression to the rebuild path must fail loudly
        import trader.football.snapshot as snap_mod

        def _no_rebuild(*_a, **_k):
            raise AssertionError(
                "build_snapshot_from_warehouse must not be used to "
                "resolve the decision-time feature snapshot bytes"
            )

        monkeypatch.setattr(
            snap_mod, "build_snapshot_from_warehouse", _no_rebuild
        )
        from trader.replay.pipeline_hooks import _resolve_feature_snapshot

        resolved = _resolve_feature_snapshot(
            runs_dir=tmp_path / "runs",
            run_id=RUN_ID,
            lineage_key="lk",
            market_id="m",
            receipt={"feature_snapshot_status": "ok"},
            envelope={
                "input_refs": [
                    {
                        "type": "football_feature_snapshot_v1",
                        "fixture_id": "f-p13",
                        "decision_at": "2026-09-16T08:00:00Z",
                        "payload_hash": payload_hash,
                    }
                ]
            },
        )
        assert resolved is not None
        assert resolved[0] == payload_json.encode()  # EXACT inline bytes
        assert resolved[1] == "ok"

    def test_feature_snapshot_tampered_row_refused(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        """P1-3 defense in depth: a warehouse row whose inline payload
        does not hash to its own payload_hash column (tampered/corrupt)
        is journaled and refused — never bound as decision-time bytes."""
        import sqlite3

        _payload_hash, _payload_json = _warehouse_with_snapshot(
            tmp_path, monkeypatch, "f-p13t", "2026-09-16T08:00:00Z"
        )
        conn = sqlite3.connect(tmp_path / "football.db")
        conn.execute(
            "UPDATE football_feature_snapshots SET payload_json = ? "
            "WHERE fixture_id = 'f-p13t'",
            ('{"tampered":true}',),
        )
        conn.commit()
        conn.close()
        from trader.replay.pipeline_hooks import _resolve_feature_snapshot

        resolved = _resolve_feature_snapshot(
            runs_dir=tmp_path / "runs",
            run_id=RUN_ID,
            lineage_key="lk",
            market_id="m",
            receipt={"feature_snapshot_status": "ok"},
            envelope={
                "input_refs": [
                    {
                        "type": "football_feature_snapshot_v1",
                        "fixture_id": "f-p13t",
                        "decision_at": "2026-09-16T08:00:00Z",
                        "payload_hash": _payload_hash,
                    }
                ]
            },
        )
        assert resolved is None
        failures = read_capture_failures(tmp_path / "runs", RUN_ID)
        assert any(
            f["reason_code"] == FEATURE_SNAPSHOT_EVIDENCE_UNRESOLVED
            for f in failures
        )

    def test_empty_context_manifest_does_not_satisfy_retrieval(
        self, tmp_path: Path
    ) -> None:
        """P1-4: even an EMPTY reference manifest must not flip
        readiness's missing_retrieval_content — the classification is
        a pure function of LineageFacts and has_retrieval_content
        must stay False without real retrieval bytes."""
        from trader.replay.readiness import (
            LineageFacts,
            classify_lineage,
        )

        classification = classify_lineage(LineageFacts())
        assert "missing_retrieval_content" in classification.reasons
        assert (
            "missing_retrieval_content"
            in classify_lineage(
                LineageFacts(has_retrieval_content=False)
            ).reasons
        )


# ---------------------------------------------------------------------------
# production wiring smoke: delegate_t24_candidate persists raw response
# ---------------------------------------------------------------------------


class TestDelegateRawResponseWiring:
    def test_delegate_persists_raw_response_sidecar(
        self, tmp_path: Path
    ) -> None:
        from trader.daily import DailyCandidate
        from trader.delegation import FallbackLayer
        from trader.k3_dispatch import SpawnOutcome, delegate_t24_candidate

        now = datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
        candidate = DailyCandidate(
            candidate_key="ck-raw",
            market_id="mkt-raw",
            event_id="event-1",
            question="q?",
            competition="EPL",
            home_team="Alpha",
            away_team="Beta",
            kickoff_utc=now,
            kickoff_beijing=now,
            rules="90 minutes",
            rules_verified=True,
            quotes=(),
        )

        stdout = json.dumps(
            {"executionTrace": {"winnerProvider": "kimi", "winnerModel": "k3"}}
        )
        # force validation failure quickly: no staging artifact written
        def _spawn(**kwargs):
            return SpawnOutcome(
                returncode=0,
                effective_model="kimi/k3",
                fallback_used=False,
                fallback_layer=FallbackLayer.NONE,
                fallback_reason=None,
                raw_trace={"winnerProvider": "kimi", "winnerModel": "k3"},
                raw_response=stdout.encode(),
            )

        record = delegate_t24_candidate(
            run_id=RUN_ID,
            workflow_id="wf",
            candidate=candidate,
            research_dir=tmp_path / "research",
            runs_dir=tmp_path / "runs",
            time_budget_seconds=10,
            now=datetime.now(UTC),
            spawn=_spawn,
            budget_probe=None,
        )
        assert record.status is DelegationStatus.COMPLETED_INVALID
        sidecars = list((tmp_path / "runs" / "capture").rglob(
            "raw-producer-response.meta.json"
        ))
        assert sidecars, "raw response meta must be persisted per attempt"
        meta = json.loads(sidecars[0].read_bytes())
        assert meta["capture_level"] == "full"
        raw_file = sidecars[0].with_name("raw-producer-response.bin")
        assert raw_file.read_bytes() == stdout.encode()
