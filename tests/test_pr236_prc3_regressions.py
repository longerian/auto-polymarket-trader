"""#236 PR-C3 regressions — post-gate exact builder + retrieval capture.

Deterministic coverage (negative paths included):

* ``extract_retrieval_events`` — pairs toolCall/toolResult by id from
  a dispatch-scoped session event stream; non-retrieval tools are
  never extraction candidates.
* ``persist_retrieval_capture`` — happy path freezes the exact
  retrieval bytes content-addressed into the attempt sidecar; an
  unresolvable session fails OPEN with a journaled
  ``retrieval_capture_failed``; an oversize blob is skipped with a
  journaled ``retrieval_capture_degraded`` (never silently kept).
* ``begin_v2_decision_capture`` / ``finalize_v2_decision_capture`` —
  the deferred-finalize split: begin assembles but does NOT publish;
  finalize with the gate-consumed state upgrades one-way to
  ``capture_level=exact`` (readiness FULL); finalize WITHOUT the
  evidence honestly stays ``assembled_partial`` (never a fake FULL).
* contract leg — an ``exact`` manifest without ``inputs/gate-state.json``
  fails validation; ``validate_gate_state_payload`` flags every
  malformed gate-state shape.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from trader.replay.contract import (
    validate_gate_state_payload,
)
from trader.replay.pipeline_hooks import (
    extract_retrieval_events,
    finalize_v2_decision_capture,
    persist_retrieval_capture,
    read_capture_failures,
)
from trader.replay.readiness import ReadinessLevel

REPO_SHA = "b" * 40

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_replay_capture import _full_capture, _store  # noqa: E402

GATE_STATE = {
    "schema_version": 1,
    "stage": "post_gate",
    "gate_consumed": True,
    "commitment_recovery": False,
    "orders_today": 0,
    "circuit_breaker": {"ok": True, "generation": "edge_sized_v2"},
    "risk_caps": {
        "per_market_cap_usd": "10",
        "daily_originated_cap_usd": "50",
        "unresolved_cap_usd": "100",
    },
    "risk_decision": {"ok": True, "reasons": []},
    "risk_exposure": {
        "market_used": "0",
        "daily_used": "0",
        "unresolved_used": "0",
    },
}

#: #236 PR-C3 review P1-2: a breaker fail-closed serializes the
#: honest no-verdict shape (risk never ran — replayable block).
BREAKER_GATE_STATE = {
    "schema_version": 1,
    "stage": "breaker_blocked",
    "gate_consumed": True,
    "commitment_recovery": False,
    "orders_today": 250,
    "circuit_breaker": {
        "ok": False,
        "reason": "order circuit breaker tripped",
        "generation": "edge_sized_v2",
    },
    "risk_caps": {
        "per_market_cap_usd": "10",
        "daily_originated_cap_usd": "50",
        "unresolved_cap_usd": "100",
    },
    "risk_not_run_due_to_breaker": True,
    "selected_outcome": "home",
    "net_edge": "0.02",
    "equity": "1000",
    "sized_order": {
        "size": "10",
        "max_loss": "4",
        "p_trade": "0.55",
        "entry_cost": "0.45",
    },
}


# -- extract_retrieval_events ------------------------------------------------


def _session_line(payload: dict) -> str:
    return json.dumps(payload)


def test_extract_retrieval_events_pairs_call_and_result(tmp_path: Path):
    sf = tmp_path / "s1.jsonl"
    sf.write_text(
        "\n".join(
            [
                _session_line(
                    {
                        "type": "message",
                        "timestamp": "2026-09-18T01:00:00Z",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "id": "call-1",
                                    "name": "web_search",
                                    "arguments": {"query": "team news"},
                                }
                            ],
                        },
                    }
                ),
                _session_line(
                    {
                        "type": "message",
                        "timestamp": "2026-09-18T01:00:05Z",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": "call-1",
                            "toolName": "web_search",
                            "content": [
                                {"type": "text", "text": "RESULT-A"},
                                {"type": "text", "text": "RESULT-B"},
                            ],
                        },
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    events = extract_retrieval_events(sf)
    assert len(events) == 1
    ev = events[0]
    assert ev["tool"] == "web_search"
    assert ev["query"] == "team news"
    assert ev["fetched_at"] == "2026-09-18T01:00:05Z"  # the toolResult event ts
    assert ev["content"] == b"RESULT-A\nRESULT-B"


def test_extract_retrieval_events_ignores_non_retrieval_tools(
    tmp_path: Path,
):
    sf = tmp_path / "s1.jsonl"
    sf.write_text(
        "\n".join(
            [
                _session_line(
                    {
                        "type": "message",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "id": "c-exec",
                                    "name": "exec",
                                    "arguments": {"command": "ls"},
                                },
                                {
                                    "type": "toolCall",
                                    "id": "c-fetch",
                                    "name": "web_fetch",
                                    "arguments": {"url": "https://x.example"},
                                },
                            ],
                        },
                    }
                ),
                _session_line(
                    {
                        "type": "message",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": "c-exec",
                            "toolName": "exec",
                            "content": [{"type": "text", "text": "file list"}],
                        },
                    }
                ),
                _session_line(
                    {
                        "type": "message",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": "c-fetch",
                            "toolName": "web_fetch",
                            "content": [{"type": "text", "text": "PAGE"}],
                        },
                    }
                ),
            ]
        ),
        encoding="utf-8",
    )
    events = extract_retrieval_events(sf)
    # exec is NOT retrieval evidence — only the web_fetch result is kept
    assert [e["content"] for e in events] == [b"PAGE"]
    assert events[0]["url"] == "https://x.example"


# -- persist_retrieval_capture ----------------------------------------------


def _fake_sessions_root(tmp_path: Path, key: str, body: bytes) -> Path:
    root = tmp_path / "sessions"
    root.mkdir()
    (root / "sess-1.jsonl").write_bytes(body)
    (root / "sessions.json").write_text(
        json.dumps({key: {"sessionId": "sess-1"}}), encoding="utf-8"
    )
    return root


def _seed_attempt_dir(runs: Path) -> Path:
    d = (
        runs
        / "capture"
        / "run-1"
        / "task-1"
        / "d-1"
        / "attempt-1"
    )
    d.mkdir(parents=True)
    return d


class TestPersistRetrievalCapture:
    def test_happy_path_freezes_exact_bytes(self, tmp_path: Path):
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        content = b"EXACT RETRIEVAL BYTES"
        body = (
            json.dumps(
                {
                    "type": "message",
                    "timestamp": "2026-09-18T01:00:00Z",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "toolCall",
                                "id": "c1",
                                "name": "tavily_search",
                                "arguments": {"query": "k3 news"},
                            }
                        ],
                    },
                }
            )
            + "\n"
            + json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "toolResult",
                        "toolCallId": "c1",
                        "toolName": "tavily_search",
                        "content": [{"type": "text", "text": "x"}],
                    },
                }
            ).replace('"text": "x"', '"text": "EXACT RETRIEVAL BYTES"')
            + "\n"
        ).encode()
        root = _fake_sessions_root(tmp_path, "sk-1", body)
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        assert blobs and len(blobs) == 1
        digest = hashlib.sha256(content).hexdigest()
        ret_dir = sidecar / "retrieval" / digest
        assert (ret_dir / f"{digest}.bin").read_bytes() == content
        meta = json.loads((ret_dir / f"{digest}.json").read_bytes())
        assert meta["tool"] == "tavily_search"
        assert meta["query"] == "k3 news"
        assert meta["dispatch_id"] == "d-1"
        assert meta["attempt"] == 1

    def test_unresolvable_session_fails_open_with_journal(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        root = tmp_path / "empty-sessions"
        root.mkdir()  # no sessions.json → unresolvable
        assert (
            persist_retrieval_capture(
                runs_dir=runs,
                run_id="run-1",
                task_id="task-1",
                dispatch_id="d-1",
                attempt=1,
                session_key="missing",
                sessions_root=root,
            )
            is None
        )
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "retrieval_capture_failed" for f in failures
        )

    def test_oversize_blob_skipped_and_journaled(self, tmp_path: Path):
        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        big = "B" * (512 * 1024 + 1)
        body = (
            json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "toolCall",
                                "id": "c1",
                                "name": "web_search",
                                "arguments": {"query": "q"},
                            }
                        ],
                    },
                }
            )
            + "\n"
            + json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "toolResult",
                        "toolCallId": "c1",
                        "toolName": "web_search",
                        "content": [{"type": "text", "text": big}],
                    },
                }
            )
            + "\n"
        ).encode()
        root = _fake_sessions_root(tmp_path, "sk-1", body)
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        # skipped blob → nothing frozen, degradation journaled (fail-open)
        assert not blobs
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "retrieval_capture_degraded"
            for f in failures
        )


def _session_body(*pairs: tuple[str, str, str]) -> bytes:
    """Build a session event stream of retrieval toolCall/toolResult
    pairs: ``(call_id, tool, text)``."""
    lines = []
    for cid, tool, text in pairs:
        lines.append(
            json.dumps(
                {
                    "type": "message",
                    "timestamp": "2026-09-18T01:00:00Z",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {
                                "type": "toolCall",
                                "id": cid,
                                "name": tool,
                                "arguments": {"query": f"q-{cid}"},
                            }
                        ],
                    },
                }
            )
        )
        lines.append(
            json.dumps(
                {
                    "type": "message",
                    "message": {
                        "role": "toolResult",
                        "toolCallId": cid,
                        "toolName": tool,
                        "content": [{"type": "text", "text": text}],
                    },
                }
            )
        )
    return ("\n".join(lines) + "\n").encode()


class TestPersistRetrievalCaptureMultiBlob:
    """#236 PR-C3 review P1-1: the shared-directory whole-dir rename
    silently lost every retrieval blob after the first. Per-digest
    exclusive subdirectories must land ALL blobs byte-exactly."""

    def test_two_distinct_blobs_both_persist_byte_exact(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        first, second = b"FIRST RETRIEVAL BYTES", b"SECOND OTHER BYTES"
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", first.decode()),
                ("c2", "web_fetch", second.decode()),
            ),
        )
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        # BOTH blobs frozen — the pre-fix second rename failure is gone
        assert blobs is not None and len(blobs) == 2
        frozen = {}
        for content in (first, second):
            digest = hashlib.sha256(content).hexdigest()
            blob_dir = sidecar / "retrieval" / digest
            assert (blob_dir / f"{digest}.bin").read_bytes() == content
            meta = json.loads((blob_dir / f"{digest}.json").read_bytes())
            frozen[digest] = meta
        assert len(frozen) == 2  # mutually distinct digests

    def test_rerun_same_session_is_idempotent(self, tmp_path: Path):
        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", "AAA"),
                ("c2", "web_fetch", "BBB"),
            ),
        )
        kwargs = dict(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        first = persist_retrieval_capture(**kwargs)
        second = persist_retrieval_capture(**kwargs)
        assert first is not None and second is not None
        assert [p.name for p in first] == [p.name for p in second]
        for p in first:
            assert p.is_file() and p.read_bytes() == p.read_bytes()

    def test_tampered_third_blob_poisoned_and_journaled(
        self, tmp_path: Path
    ):
        """A pre-tampered digest subdirectory (different bytes at the
        content address) must poison that scope with a DURABLE journal
        — and the other two blobs still land."""
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        third = b"THIRD TAMPER-INTENDED BYTES"
        digest3 = hashlib.sha256(third).hexdigest()
        # adversary pre-writes DIFFERENT bytes at the same address
        poisoned = sidecar / "retrieval" / digest3
        poisoned.mkdir(parents=True)
        (poisoned / f"{digest3}.bin").write_bytes(b"EVIL SWAPPED BYTES")
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", "FIRST"),
                ("c2", "web_fetch", "SECOND"),
                ("c3", "web_fetch", third.decode()),
            ),
        )
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        # honest scope rejection: the tampered digest is refused…
        assert blobs is not None and len(blobs) == 2
        assert (
            sidecar / "retrieval" / digest3 / f"{digest3}.bin"
        ).read_bytes() == b"EVIL SWAPPED BYTES"  # write-once, not overwritten
        # …with a durable journal, never a silent drop
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "dispatch_capture_conflict"
            for f in failures
        )

    def test_publish_failure_journaled_not_swallowed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        """An unexpected publish error on ONE blob leaves a durable
        journal record and does not lose the others (fail-open)."""
        import trader.replay.pipeline_hooks as hooks

        runs = tmp_path / "runs"
        _seed_attempt_dir(runs)
        root = _fake_sessions_root(
            tmp_path,
            "sk-1",
            _session_body(
                ("c1", "tavily_search", "FIRST"),
                ("c2", "web_fetch", "SECOND"),
            ),
        )
        real = hooks._write_once_conflict_poisoned
        calls = {"n": 0}

        def _flaky(**kwargs):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("disk simulated failure")
            return real(**kwargs)

        monkeypatch.setattr(hooks, "_write_once_conflict_poisoned", _flaky)
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        assert blobs is not None and len(blobs) == 1  # survivor kept
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "retrieval_capture_failed"
            and "publish failed" in str(f.get("detail", ""))
            for f in failures
        )

    def test_same_content_different_metadata_poisons_deterministically(
        self, tmp_path: Path
    ):
        """Identical bytes under a DIFFERENT call metadata (query) hit
        the same content address with different meta → deterministic
        write-once conflict (poison + journal), never an overwrite."""
        runs = tmp_path / "runs"
        sidecar = _seed_attempt_dir(runs)
        content = b"SAME CONTENT TWO CALLS"
        lines = []
        for cid, query in (("c1", "q-one"), ("c2", "q-two")):
            lines.append(
                json.dumps(
                    {
                        "type": "message",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "toolCall",
                                    "id": cid,
                                    "name": "tavily_search",
                                    "arguments": {"query": query},
                                }
                            ],
                        },
                    }
                )
            )
            lines.append(
                json.dumps(
                    {
                        "type": "message",
                        "message": {
                            "role": "toolResult",
                            "toolCallId": cid,
                            "toolName": "tavily_search",
                            "content": [
                                {"type": "text", "text": content.decode()}
                            ],
                        },
                    }
                )
            )
        root = _fake_sessions_root(
            tmp_path, "sk-1", ("\n".join(lines) + "\n").encode()
        )
        blobs = persist_retrieval_capture(
            runs_dir=runs,
            run_id="run-1",
            task_id="task-1",
            dispatch_id="d-1",
            attempt=1,
            session_key="sk-1",
            sessions_root=root,
        )
        digest = hashlib.sha256(content).hexdigest()
        assert blobs is not None and len(blobs) == 1  # first publish wins
        meta = json.loads(
            (sidecar / "retrieval" / digest / f"{digest}.json").read_bytes()
        )
        assert meta["query"] == "q-one"  # never overwritten
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "dispatch_capture_conflict" for f in failures
        )


# -- begin/finalize split (post-gate exact builder) --------------------------


class TestDeferredFinalizeExact:
    def test_begin_does_not_publish(self, tmp_path: Path):
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        # a begun capture is NOT finalized/published yet — no bundle dir
        assert not (store.root / "replay-bundles" / cap.bundle_id).exists()

    def test_finalize_with_gate_state_upgrades_exact(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=GATE_STATE,
        )
        assert ok
        cls = store.readiness(cap.bundle_id)
        assert cls.level is ReadinessLevel.FULL_RESEARCH_REPLAY
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "exact"
        gs = json.loads(
            (
                store.root / "replay-bundles" / cap.bundle_id
                / "inputs"
                / "gate-state.json"
            ).read_bytes()
        )
        assert gs["gate_consumed"] is True

    def test_finalize_without_evidence_stays_partial_and_journals(
        self, tmp_path: Path
    ):
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        # empty gate-state bytes → the exact upgrade is refused
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=b"",
        )
        assert ok  # the bundle still publishes (fail-open)
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "assembled_partial"  # honest
        assert "FULL" not in store.readiness(cap.bundle_id).level.value
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "gate_state_missing_for_exact"
            for f in failures
        )

    def test_finalize_none_capture_is_noop(self, tmp_path: Path):
        assert (
            finalize_v2_decision_capture(
                None,
                runs_dir=tmp_path / "runs",
                research_run_id="run-1",
                lineage_key="k",
                market_id="m",
                gate_state=GATE_STATE,
            )
            is False
        )


# -- contract leg ------------------------------------------------------------


class TestGateStateContract:
    def test_valid_payload_passes(self):
        assert validate_gate_state_payload(
            json.dumps(GATE_STATE).encode()
        ) == []

    @pytest.mark.parametrize(
        "payload,marker",
        [
            (None, "requires inputs/gate-state.json"),
            (b"not-json", "not valid JSON"),
            (b"[]", "not a JSON object"),
            (b"{}", "gate_consumed"),
            (b'{"gate_consumed":true}', "commitment_recovery"),
            (
                b'{"gate_consumed":true,"commitment_recovery":false}',
                "orders_today",
            ),
            (
                b'{"gate_consumed":true,"commitment_recovery":false,'
                b'"orders_today":0}',
                "risk_caps",
            ),
            (
                b'{"gate_consumed":true,"commitment_recovery":false,'
                b'"orders_today":0,"risk_caps":{"per_market_cap_usd":"1"}}',
                "risk_caps",
            ),
            (
                b'{"gate_consumed":true,"commitment_recovery":false,'
                b'"orders_today":0,"risk_caps":{'
                b'"per_market_cap_usd":"1","daily_originated_cap_usd":"2",'
                b'"unresolved_cap_usd":"3"}}',
                "risk_decision",
            ),
        ],
    )
    def test_malformed_payloads_flagged(self, payload, marker):
        problems = validate_gate_state_payload(payload)
        assert problems and marker in problems[0]

    @pytest.mark.parametrize(
        "payload,marker",
        [
            # #236 PR-C3 review P1-2: a verdict WITHOUT the exposures
            # the gate consumed can never support an exact/FULL claim
            (
                json.dumps(
                    {
                        k: v
                        for k, v in GATE_STATE.items()
                        if k != "risk_exposure"
                    }
                ).encode(),
                "risk_exposure",
            ),
            (
                json.dumps(
                    {
                        **GATE_STATE,
                        "risk_exposure": {
                            "market_used": "0",
                            "daily_used": "0",
                        },
                    }
                ).encode(),
                "risk_exposure",
            ),
            (
                json.dumps(
                    {
                        **GATE_STATE,
                        "risk_exposure": {
                            "market_used": "-1",
                            "daily_used": "0",
                            "unresolved_used": "0",
                        },
                    }
                ).encode(),
                "non-negative",
            ),
            (
                json.dumps(
                    {
                        **GATE_STATE,
                        "risk_exposure": {
                            "market_used": "NaN",
                            "daily_used": "0",
                            "unresolved_used": "0",
                        },
                    }
                ).encode(),
                "finite",
            ),
            # breaker-blocked shape: honest no-verdict replay
            (
                json.dumps(
                    {**BREAKER_GATE_STATE, "stage": "post_gate"}
                ).encode(),
                "breaker_blocked",
            ),
            (
                json.dumps(
                    {
                        **BREAKER_GATE_STATE,
                        "circuit_breaker": {"ok": True},
                    }
                ).encode(),
                "failing circuit_breaker",
            ),
            (
                json.dumps(
                    {
                        **BREAKER_GATE_STATE,
                        "risk_decision": {"ok": True, "reasons": []},
                    }
                ).encode(),
                "fabricate",
            ),
        ],
    )
    def test_exposure_and_breaker_semantics_flagged(self, payload, marker):
        problems = validate_gate_state_payload(payload)
        assert problems and marker in " ".join(problems)

    def test_breaker_blocked_payload_is_valid(self):
        assert (
            validate_gate_state_payload(
                json.dumps(BREAKER_GATE_STATE).encode()
            )
            == []
        )

    def test_finalize_missing_exposure_degrades_partial_and_journals(
        self, tmp_path: Path
    ):
        """P1-2 end-to-end: a gate-state WITHOUT exposures must
        degrade to assembled_partial + journal — never FULL."""
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        stripped = {
            k: v for k, v in GATE_STATE.items() if k != "risk_exposure"
        }
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=stripped,
        )
        assert ok  # published
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "assembled_partial"  # honest
        assert "FULL" not in store.readiness(cap.bundle_id).level.value
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "gate_state_missing_for_exact"
            for f in failures
        )

    def test_finalize_malformed_gate_state_publishes_partial(
        self, tmp_path: Path
    ):
        """P2 end-to-end: a NON-EMPTY but structurally wrong gate-state
        must not sink the bundle — validate-before-upgrade degrades to
        a normally published assembled_partial + journal."""
        runs = tmp_path / "runs"
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=runs,
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state={"stage": "post_gate", "junk": True},
        )
        assert ok  # the bundle still publishes (never crashes)
        manifest = store.verify_bundle(cap.bundle_id)
        assert manifest.capture_level == "assembled_partial"
        assert "FULL" not in store.readiness(cap.bundle_id).level.value
        # nothing was written for the refused state
        assert not (
            store.root / "replay-bundles" / cap.bundle_id
            / "inputs"
            / "gate-state.json"
        ).exists()
        failures = read_capture_failures(runs, "run-1")
        assert any(
            f["reason_code"] == "gate_state_missing_for_exact"
            for f in failures
        )

    def test_exact_manifest_without_gate_state_file_rejected(
        self, tmp_path: Path
    ):
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        finalize_v2_decision_capture(
            cap,
            runs_dir=tmp_path / "runs",
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=GATE_STATE,
        )
        # surgically drop the gate-state file + manifest entry → the
        # contract must refuse the now-fake exact claim
        bdir = store.root / "replay-bundles" / cap.bundle_id
        gs = bdir / "inputs" / "gate-state.json"
        manifest_p = bdir / "manifest.json"
        manifest = json.loads(manifest_p.read_bytes())
        manifest["files"] = [
            f for f in manifest["files"] if f["path"] != "inputs/gate-state.json"
        ]
        gs.unlink()
        manifest_p.write_bytes(json.dumps(manifest, sort_keys=True).encode())
        with pytest.raises(Exception) as ei:
            store.verify_bundle(cap.bundle_id)
        assert "gate-state" in str(ei.value) or "exact" in str(ei.value)


# -- #236 PR-C3 review P3 regressions ---------------------------------------


class TestGateStateRuntimeBreaker:
    """P3-1: the gate-state circuit_breaker fields must come from the
    runtime consumption point (breaker_ok/breaker_reason/actual
    generation), never a hardcoded constant."""

    def test_breaker_values_from_runtime_not_constant(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import test_issue110_r1_pipeline as r1

        import trader.replay.pipeline_hooks as hooks
        import trader.risk_v2 as risk_v2_mod
        from trader.strategy_versions import (
            ImplementationGeneration,
        )

        captured: dict = {}
        monkeypatch.setattr(
            hooks,
            "begin_v2_decision_capture",
            lambda **_kwargs: object(),  # non-None sentinel cap
        )

        def _fake_finalize(_cap, **kwargs) -> None:
            captured["gate_state"] = kwargs.get("gate_state")

        monkeypatch.setattr(
            hooks, "finalize_v2_decision_capture", _fake_finalize
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "generation_order_count",
            lambda *_a, **_k: 137,
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "check_order_circuit_breaker",
            lambda *_a, **_k: (True, "runtime-observed-ok"),
        )

        decision = r1._run(tmp_path)
        assert decision.status == "paper_order"
        state = captured["gate_state"]
        assert state is not None
        assert state["orders_today"] == 137
        cb = state["circuit_breaker"]
        # every breaker field traces to the runtime observation, not
        # the pre-fix hardcoded {"ok": True, "generation":
        # "edge_sized_v2"} triple
        assert cb["ok"] is True
        assert cb["reason"] == "runtime-observed-ok"
        assert cb["generation"] == (
            ImplementationGeneration.EDGE_SIZED_V2.value
        )


class TestGateStateRuntimeExposure:
    """P1-2: the serialized risk_exposure must be the values the risk
    gate actually computed and consumed at the consumption point."""

    def test_exposure_from_runtime_risk_authority(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import test_issue110_r1_pipeline as r1

        import trader.pipeline_v2 as p2
        import trader.replay.pipeline_hooks as hooks

        captured: dict = {}
        monkeypatch.setattr(
            hooks, "begin_v2_decision_capture", lambda **_k: object()
        )
        monkeypatch.setattr(
            hooks,
            "finalize_v2_decision_capture",
            lambda _cap, **kwargs: captured.update(
                gate_state=kwargs.get("gate_state")
            ),
        )
        real_eval = p2.evaluate_risk_v2

        def _spy(*args, **kwargs):
            decision = real_eval(*args, **kwargs)
            captured["returned"] = decision
            return decision

        monkeypatch.setattr(p2, "evaluate_risk_v2", _spy)

        decision = r1._run(tmp_path)
        assert decision.status == "paper_order"
        state = captured["gate_state"]
        assert state is not None
        # the serialized bytes ARE the verdict the authority returned
        ret = captured["returned"]
        assert state["risk_exposure"] == {
            "market_used": str(ret.market_used),
            "daily_used": str(ret.daily_used),
            "unresolved_used": str(ret.unresolved_used),
        }
        assert validate_gate_state_payload(
            json.dumps(state).encode()
        ) == []


class TestBreakerBlockedHonestGateState:
    """P1-2: a breaker fail-closed serializes the honest
    risk_not_run_due_to_breaker state — replayable block, not a
    fabricated verdict and not an opaque partial."""

    def test_breaker_block_finalizes_honest_state(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import test_issue110_r1_pipeline as r1

        import trader.replay.pipeline_hooks as hooks
        import trader.risk_v2 as risk_v2_mod
        from trader.pipeline_v2 import V2PipelineError

        captured: dict = {}
        monkeypatch.setattr(
            hooks, "begin_v2_decision_capture", lambda **_k: object()
        )
        monkeypatch.setattr(
            hooks,
            "finalize_v2_decision_capture",
            lambda _cap, **kwargs: captured.update(
                gate_state=kwargs.get("gate_state")
            ),
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "generation_order_count",
            lambda *_a, **_k: 999,
        )
        monkeypatch.setattr(
            risk_v2_mod,
            "check_order_circuit_breaker",
            lambda *_a, **_k: (False, "order circuit breaker tripped"),
        )

        with pytest.raises(V2PipelineError):
            r1._run(tmp_path)

        state = captured["gate_state"]
        assert state is not None
        assert state["stage"] == "breaker_blocked"
        assert state["risk_not_run_due_to_breaker"] is True
        assert state["circuit_breaker"]["ok"] is False
        assert "risk_decision" not in state
        assert "risk_exposure" not in state
        # the honest shape is contract-valid and upgrades exact
        assert (
            validate_gate_state_payload(json.dumps(state).encode()) == []
        )
        store = _store(tmp_path)
        cap = _full_capture(store, capture_level="assembled_partial")
        ok = finalize_v2_decision_capture(
            cap,
            runs_dir=tmp_path / "runs",
            research_run_id="run-1",
            lineage_key="m002-T24-a1",
            market_id="4192785",
            gate_state=state,
        )
        assert ok
        assert (
            store.verify_bundle(cap.bundle_id).capture_level == "exact"
        )


class TestPersistRetrievalCaptureMissingSidecar:
    """P3-2: a missing pre-spawn attempt sidecar journals a durable
    capture failure (same discipline as an unresolvable session)
    instead of silently returning None."""

    def test_missing_attempt_sidecar_journaled(self, tmp_path: Path):
        runs = tmp_path / "runs"
        runs.mkdir()  # NO attempt sidecar seeded
        root = _fake_sessions_root(
            tmp_path, "sk-1", b""
        )  # resolvable but empty stream
        assert (
            persist_retrieval_capture(
                runs_dir=runs,
                run_id="run-1",
                task_id="task-1",
                dispatch_id="d-1",
                attempt=1,
                session_key="sk-1",
                sessions_root=root,
            )
            is None
        )
        failures = read_capture_failures(runs, "run-1")
        recs = [
            f
            for f in failures
            if f["reason_code"] == "retrieval_capture_failed"
            and "attempt sidecar" in str(f.get("detail", ""))
        ]
        assert recs, (
            "missing pre-spawn sidecar must journal a durable "
            f"retrieval_capture_failed record, got {failures}"
        )
