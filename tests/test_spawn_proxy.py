"""Issue #487: attributed spawn-bridge transport tests.

Contract under test:
- write_bridge_request / read round-trip; write-once guard
- list_pending_bridge_requests (answered vs pending, ordering)
- spawn_outcome_from_bridge_response identity semantics identical to
  the CLI path (_trace_model parity, provider-failure classification,
  timeout mapping rc=124)
- wait_for_bridge_response timeout fail-closed mapping
- bridge_transport_active selection matrix (test injections and
  explicit cli pin keep the subprocess path)
- spawn_specialist bridge integration: armed env routes through the
  queue; CLI argv path untouched when not armed
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from trader.k3_dispatch import (
    FallbackLayer,
    FallbackReason,
    spawn_specialist,
)
from trader.spawn_proxy import (
    BRIDGE_ROOT_ENV,
    bridge_request_path,
    bridge_response_path,
    bridge_transport_active,
    list_pending_bridge_requests,
    read_bridge_response,
    spawn_outcome_from_bridge_response,
    wait_for_bridge_response,
    write_bridge_request,
)


@pytest.fixture()
def bridge_root(tmp_path: Path) -> Path:
    root = tmp_path / "spawn-bridge"
    root.mkdir()
    return root


def _write_request(root, dispatch_id="d1", attempt=1, **overrides):
    payload = dict(
        dispatch_id=dispatch_id,
        attempt=attempt,
        task_id="RUN-t24-KEY",
        session_key="agent:polymarket-specialist:RUN-t24-KEY:d1:a1",
        message="ENVELOPE TEXT",
        timeout_seconds=60,
        model_override=None,
    )
    payload.update(overrides)
    return write_bridge_request(root, **payload)


class TestRequestQueue:
    def test_round_trip(self, bridge_root):
        path = _write_request(bridge_root, model_override="zai/glm-5.2")
        assert path == bridge_request_path(bridge_root, "d1", 1)
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["message"] == "ENVELOPE TEXT"
        assert data["model_override"] == "zai/glm-5.2"
        assert data["timeout_seconds"] == 60

    def test_write_once_guard(self, bridge_root):
        _write_request(bridge_root)
        with pytest.raises(FileExistsError):
            _write_request(bridge_root)

    def test_list_pending_excludes_answered(self, bridge_root):
        _write_request(bridge_root, dispatch_id="d1")
        _write_request(bridge_root, dispatch_id="d2")
        # answer d1
        resp = bridge_response_path(bridge_root, "d1", 1)
        resp.parent.mkdir(parents=True, exist_ok=True)
        resp.write_text(
            json.dumps({"returncode": 0, "resolvedProvider": "kimi",
                        "resolvedModel": "kimi-for-coding"}),
            encoding="utf-8",
        )
        pending = list_pending_bridge_requests(bridge_root)
        assert [p["dispatch_id"] for p in pending] == ["d2"]
        assert pending[0]["message"] == "ENVELOPE TEXT"

    def test_list_pending_missing_root(self, tmp_path):
        assert list_pending_bridge_requests(tmp_path / "nope") == []


class TestResponseMapping:
    def test_success_identity_parity_with_cli_trace(self):
        outcome = spawn_outcome_from_bridge_response(
            {
                "returncode": 0,
                "resolvedProvider": "kimi",
                "resolvedModel": "kimi-for-coding",
                "fallbackUsed": False,
                "result": "done",
            }
        )
        assert outcome.returncode == 0
        assert outcome.effective_model == "kimi/kimi-for-coding"
        assert not outcome.fallback_used
        assert outcome.fallback_layer is FallbackLayer.NONE
        assert outcome.raw_trace["winnerModel"] == "kimi-for-coding"
        assert outcome.raw_response == b"done"

    def test_fallback_identity(self):
        outcome = spawn_outcome_from_bridge_response(
            {
                "returncode": 0,
                "resolvedProvider": "zai",
                "resolvedModel": "glm-5.2",
                "fallbackUsed": True,
            }
        )
        assert outcome.effective_model == "zai/glm-5.2"
        assert outcome.fallback_used
        assert outcome.fallback_layer is FallbackLayer.NATIVE_PROVIDER
        assert outcome.fallback_reason is FallbackReason.PROVIDER

    def test_error_classified_like_cli(self):
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 1, "error": "403 quota exceeded on kimi"}
        )
        assert outcome.returncode != 0
        assert outcome.effective_model == ""
        assert outcome.fallback_reason is FallbackReason.QUOTA

    def test_read_bridge_response_unanswered(self, bridge_root):
        _write_request(bridge_root)
        assert read_bridge_response(bridge_root, "d1", 1) is None


class TestWaitTimeout:
    def test_timeout_maps_rc124(self, bridge_root, monkeypatch):
        _write_request(bridge_root)
        # zero deadline: immediate timeout without sleeping
        outcome = wait_for_bridge_response(
            bridge_root,
            dispatch_id="d1",
            attempt=1,
            timeout_seconds=0,
            deadline=0.0,
            sleeper=lambda _: None,
        )
        assert outcome.returncode == 124
        assert outcome.fallback_reason is FallbackReason.TIMEOUT

    def test_answers_when_response_appears(self, bridge_root):
        _write_request(bridge_root)
        resp = bridge_response_path(bridge_root, "d1", 1)
        resp.parent.mkdir(parents=True, exist_ok=True)
        resp.write_text(
            json.dumps({"returncode": 0, "resolvedProvider": "kimi",
                        "resolvedModel": "kimi-for-coding"}),
            encoding="utf-8",
        )
        outcome = wait_for_bridge_response(
            bridge_root,
            dispatch_id="d1",
            attempt=1,
            timeout_seconds=5,
            sleeper=lambda _: None,
        )
        assert outcome.returncode == 0
        assert outcome.effective_model == "kimi/kimi-for-coding"


class TestTransportSelection:
    def test_armed_env_activates_bridge(self, tmp_path, monkeypatch):
        monkeypatch.setenv(BRIDGE_ROOT_ENV, str(tmp_path))
        assert bridge_transport_active(env=None)

    def test_unarmed_env_keeps_cli(self, monkeypatch):
        monkeypatch.delenv(BRIDGE_ROOT_ENV, raising=False)
        assert not bridge_transport_active()

    def test_cli_argv_injection_keeps_cli(self, tmp_path, monkeypatch):
        monkeypatch.setenv(BRIDGE_ROOT_ENV, str(tmp_path))
        assert not bridge_transport_active(cli_argv=["/bin/false"])

    def test_runner_injection_keeps_cli(self, tmp_path, monkeypatch):
        monkeypatch.setenv(BRIDGE_ROOT_ENV, str(tmp_path))
        assert not bridge_transport_active(runner=lambda *a, **k: None)

    def test_explicit_cli_pin(self, tmp_path, monkeypatch):
        monkeypatch.setenv(BRIDGE_ROOT_ENV, str(tmp_path))
        assert not bridge_transport_active(transport="cli")


class TestSpawnSpecialistBridge:
    def test_armed_spawn_routes_through_queue(
        self, bridge_root, monkeypatch, tmp_path
    ):
        message = tmp_path / "envelope.md"
        message.write_text("MARKET-BLIND ENVELOPE", encoding="utf-8")
        monkeypatch.setenv(BRIDGE_ROOT_ENV, str(bridge_root))
        # answer immediately via a fake sleeper that writes the
        # response before the first poll sleep returns
        resp = bridge_response_path(bridge_root, "dx", 1)

        def fake_sleeper(_seconds):
            resp.parent.mkdir(parents=True, exist_ok=True)
            resp.write_text(
                json.dumps(
                    {
                        "returncode": 0,
                        "resolvedProvider": "kimi",
                        "resolvedModel": "kimi-for-coding",
                        "fallbackUsed": False,
                    }
                ),
                encoding="utf-8",
            )

        from trader import spawn_proxy

        monkeypatch.setattr(
            spawn_proxy, "wait_for_bridge_response",
            lambda root, **kw: _fake_wait(root, **{**kw, "sleeper": fake_sleeper}),
        )
        outcome = spawn_specialist(
            task_id="RUN-t24-KEY",
            message_path=message,
            timeout_seconds=30,
            dispatch_id="dx",
            attempt=1,
        )
        assert outcome.returncode == 0
        assert outcome.effective_model == "kimi/kimi-for-coding"
        req = json.loads(
            bridge_request_path(bridge_root, "dx", 1).read_text(
                encoding="utf-8"
            )
        )
        assert req["message"] == "MARKET-BLIND ENVELOPE"

    def test_unarmed_spawn_keeps_cli_path(self, monkeypatch, tmp_path):
        monkeypatch.delenv(BRIDGE_ROOT_ENV, raising=False)

        calls = {}

        def fake_runner(cmd, **kwargs):
            calls["cmd"] = cmd
            class C:
                returncode = 0
                stdout = json.dumps(
                    {
                        "executionTrace": {
                            "winnerProvider": "kimi",
                            "winnerModel": "kimi-for-coding",
                            "fallbackUsed": False,
                        }
                    }
                )
                stderr = ""
            return C()

        message = tmp_path / "envelope.md"
        message.write_text("x", encoding="utf-8")
        outcome = spawn_specialist(
            task_id="T",
            message_path=message,
            timeout_seconds=5,
            runner=fake_runner,
            dispatch_id="dd",
        )
        assert outcome.returncode == 0
        assert calls["cmd"][1] == "agent"


def _fake_wait(root, *, dispatch_id, attempt, timeout_seconds, sleeper=None):
    sleeper(0)
    from trader.spawn_proxy import read_bridge_response, spawn_outcome_from_bridge_response

    payload = read_bridge_response(root, dispatch_id, attempt)
    assert payload is not None
    return spawn_outcome_from_bridge_response(payload)
