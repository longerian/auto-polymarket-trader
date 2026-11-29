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
    bridge_session_key_matches,
    bridge_transport_active,
    list_pending_bridge_requests,
    normalize_bridge_identity,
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
        assert outcome.returncode == 1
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
                        "resolvedModel": "kimi-for-coding",
                        "sessionKey": "agent:polymarket-specialist:RUN-t24-KEY:d1:a1"}),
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
                        "sessionKey": "agent:polymarket-specialist:RUN-t24-KEY:dx:a1",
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

# --- Issue #489: response identity trust + failure classification ---

REQ_KEY = "agent:polymarket-specialist:RUN-t24-KEY:d1:a1"


class TestIssue489SessionKeyReceipt:
    def test_linked_receipt_passes(self):
        outcome = spawn_outcome_from_bridge_response(
            {
                "returncode": 0,
                "resolvedProvider": "kimi",
                "resolvedModel": "kimi-for-coding",
                "sessionKey": REQ_KEY,
            },
            request_session_key=REQ_KEY,
        )
        assert outcome.returncode == 0
        assert outcome.effective_model == "kimi/kimi-for-coding"

    def test_native_subagent_key_embeds_scope_suffix(self):
        # native sessions_spawn child keys have their own shape but
        # embed the label; the attempt-scope suffix links them
        outcome = spawn_outcome_from_bridge_response(
            {
                "returncode": 0,
                "resolvedProvider": "kimi",
                "resolvedModel": "kimi-for-coding",
                "sessionKey": "agent:main:subagent:8f2c:RUN-t24-KEY:d1:a1",
            },
            request_session_key=REQ_KEY,
        )
        assert outcome.returncode == 0

    def test_foreign_session_key_rejected(self):
        outcome = spawn_outcome_from_bridge_response(
            {
                "returncode": 0,
                "resolvedProvider": "kimi",
                "resolvedModel": "kimi-for-coding",
                "sessionKey": "agent:polymarket-specialist:OTHER-task:dz:a1",
            },
            request_session_key=REQ_KEY,
        )
        # #500 review P2-2: rc=0 + empty effective_model replicates the CLI
        # rc=0-without-trace semantics so the dispatcher reaches the
        # spawn_identity_untrusted branch (not spawn_nonzero).
        assert outcome.returncode == 0
        assert outcome.effective_model == ""
        assert outcome.effective_model == ""
        assert "sessionKey mismatch" in outcome.raw_trace[
            "spawnIdentityUntrusted"
        ]

    def test_legacy_response_without_session_key_fail_closed(self):
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 0, "resolvedProvider": "kimi",
             "resolvedModel": "kimi-for-coding"},
            request_session_key=REQ_KEY,
        )
        # #500 review P2-2: rc=0 + empty effective_model replicates the CLI
        # rc=0-without-trace semantics so the dispatcher reaches the
        # spawn_identity_untrusted branch (not spawn_nonzero).
        assert outcome.returncode == 0
        assert outcome.effective_model == ""
        assert outcome.effective_model == ""
        assert "missing required sessionKey" in outcome.raw_trace[
            "spawnIdentityUntrusted"
        ]

    def test_linkage_off_keeps_old_contract(self):
        # direct mapping without request linkage (internal callers)
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 0, "resolvedProvider": "kimi",
             "resolvedModel": "kimi-for-coding"}
        )
        assert outcome.returncode == 0


class TestIssue496TraceModelNormalization:
    """Issue #496: gateway executionTrace winnerModel may already be
    fully qualified (contains "/"). _trace_model must not double-prefix."""

    def test_fully_qualified_winner_model_not_double_prefixed(self):
        from trader.k3_dispatch import _trace_model
        effective, fallback_used, layer = _trace_model({
            "winnerProvider": "kimi",
            "winnerModel": "kimi/kimi-for-coding",
            "fallbackUsed": True,
        })
        assert effective == "kimi/kimi-for-coding"
        assert fallback_used is True
        assert layer is FallbackLayer.NATIVE_PROVIDER

    def test_fully_qualified_glm_winner_model(self):
        from trader.k3_dispatch import _trace_model
        effective, _, _ = _trace_model({
            "winnerProvider": "zai",
            "winnerModel": "zai/glm-5.2",
            "fallbackUsed": True,
        })
        assert effective == "zai/glm-5.2"

    def test_bare_winner_model_keeps_provider_prefix(self):
        from trader.k3_dispatch import _trace_model
        effective, fallback_used, layer = _trace_model({
            "winnerProvider": "kimi",
            "winnerModel": "kimi-for-coding",
            "fallbackUsed": False,
        })
        assert effective == "kimi/kimi-for-coding"
        assert fallback_used is False
        assert layer is FallbackLayer.NONE

    def test_qualified_winner_passes_identity_check(self):
        # End-to-end regression for the production crash: the normalized
        # effective_model must now be sanctioned, not triple-segment.
        from trader.k3_dispatch import SpawnOutcome as SO
        from trader.k3_dispatch import _trace_model, _trustworthy_identity
        effective, fallback_used, layer = _trace_model({
            "winnerProvider": "kimi",
            "winnerModel": "kimi/kimi-for-coding",
            "fallbackUsed": True,
        })
        outcome = SO(
            returncode=0, effective_model=effective,
            fallback_used=fallback_used, fallback_layer=layer,
            fallback_reason=None, raw_trace=None,
        )
        assert _trustworthy_identity(outcome)

    def test_missing_provider_uses_model_as_is(self):
        from trader.k3_dispatch import _trace_model
        effective, _, _ = _trace_model({
            "winnerProvider": "",
            "winnerModel": "kimi/kimi-for-coding",
        })
        assert effective == "kimi/kimi-for-coding"

    def test_non_dict_trace_returns_empty(self):
        from trader.k3_dispatch import _trace_model
        effective, fallback_used, layer = _trace_model(None)
        assert effective == ""
        assert fallback_used is False
        assert layer is FallbackLayer.NONE

    def test_provider_only_bare_provider_fails_closed(self):
        from trader.k3_dispatch import SpawnOutcome as SO
        from trader.k3_dispatch import _trace_model, _trustworthy_identity
        effective, _, _ = _trace_model({
            "winnerProvider": "kimi",
            "winnerModel": "",
        })
        assert effective == "kimi"
        outcome = SO(
            returncode=0, effective_model=effective,
            fallback_used=False, fallback_layer=FallbackLayer.NONE,
            fallback_reason=None, raw_trace=None,
        )
        assert not _trustworthy_identity(outcome)

    def test_provider_disagrees_with_qualified_model_uses_model_as_is(self):
        from trader.k3_dispatch import SpawnOutcome as SO
        from trader.k3_dispatch import _trace_model, _trustworthy_identity
        effective, _, _ = _trace_model({
            "winnerProvider": "zai",
            "winnerModel": "kimi/kimi-for-coding",
        })
        assert effective == "kimi/kimi-for-coding"
        outcome = SO(
            returncode=0, effective_model=effective,
            fallback_used=False, fallback_layer=FallbackLayer.NONE,
            fallback_reason=None, raw_trace=None,
        )
        assert _trustworthy_identity(outcome)


class TestIssue489IdentityNormalization:
    def test_bare_model_gets_provider_prefix(self):
        assert normalize_bridge_identity("", "kimi-for-coding") == (
            "kimi", "kimi-for-coding"
        )

    def test_slash_ref_in_model_field(self):
        assert normalize_bridge_identity("", "kimi/kimi-for-coding") == (
            "kimi", "kimi-for-coding"
        )

    def test_glm_variant_normalized(self):
        assert normalize_bridge_identity("", "glm-5.2") == ("zai", "glm-5.2")

    def test_unknown_identity_passthrough_not_sanctioned(self):
        # Issue #561 (2026-11-27): the GLM default tier drifted to
        # glm-5.3 in production, so glm-5.3 is now a SANCTIONED family
        # fallback member, not an unknown identity. The passthrough
        # (no rewriting) is unchanged; trust flips to True. A genuinely
        # foreign family member still fails closed (fake provider).
        assert normalize_bridge_identity("zai", "glm-5.3") == ("zai", "glm-5.3")
        from trader.k3_dispatch import _trustworthy_identity, SpawnOutcome as SO
        outcome = SO(
            returncode=0, effective_model="zai/glm-5.3", fallback_used=False,
            fallback_layer=FallbackLayer.NONE, fallback_reason=None,
            raw_trace=None,
        )
        assert _trustworthy_identity(outcome)
        fake = SO(
            returncode=0, effective_model="fake/glm-5.4", fallback_used=False,
            fallback_layer=FallbackLayer.NONE, fallback_reason=None,
            raw_trace=None,
        )
        assert not _trustworthy_identity(fake)

    def test_normalized_variant_maps_to_sanctioned(self):
        from trader.k3_dispatch import _trustworthy_identity, SpawnOutcome as SO
        outcome = spawn_outcome_from_bridge_response(
            {
                "returncode": 0,
                "resolvedProvider": "",
                "resolvedModel": "kimi-for-coding",
                "sessionKey": REQ_KEY,
            },
            request_session_key=REQ_KEY,
        )
        assert outcome.effective_model == "kimi/kimi-for-coding"
        assert _trustworthy_identity(outcome)


class TestIssue489FallbackReason:
    def test_declared_timeout_wins_over_text(self):
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 1, "error": "quota exceeded",
             "fallbackReason": "timeout"}
        )
        assert outcome.fallback_reason is FallbackReason.TIMEOUT

    def test_declared_killed_maps_timeout(self):
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 1, "error": "child aborted",
             "fallbackReason": "killed"}
        )
        assert outcome.fallback_reason is FallbackReason.TIMEOUT

    def test_declared_provider_error(self):
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 1, "error": "weird text no signal",
             "fallbackReason": "provider_error"}
        )
        assert outcome.fallback_reason is FallbackReason.PROVIDER

    def test_declared_provider_error_does_not_mask_quota_text(self):
        # #500 review P2-3: an explicit quota signal in the error text
        # must NOT be overridden by a generic provider_error enum (the
        # #434 V1S quota gate keys on the text classification).
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 1, "error": "weird text with quota word",
             "fallbackReason": "provider_error"}
        )
        assert outcome.fallback_reason is FallbackReason.QUOTA

    def test_unknown_declared_value_falls_back_to_text(self):
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 1, "error": "429 too many requests",
             "fallbackReason": "something-new"}
        )
        assert outcome.fallback_reason is FallbackReason.RATE_LIMIT

    def test_absent_declared_value_keeps_current_behavior(self):
        outcome = spawn_outcome_from_bridge_response(
            {"returncode": 1, "error": "403 quota exceeded"}
        )
        assert outcome.fallback_reason is FallbackReason.QUOTA


class TestIssue489WaitLinkage:
    def test_wait_rejects_foreign_receipt(self, bridge_root):
        _write_request(bridge_root)  # session_key REQ_KEY for d1/a1
        resp = bridge_response_path(bridge_root, "d1", 1)
        resp.parent.mkdir(parents=True, exist_ok=True)
        resp.write_text(
            json.dumps({
                "returncode": 0, "resolvedProvider": "kimi",
                "resolvedModel": "kimi-for-coding",
                "sessionKey": "agent:polymarket-specialist:OTHER:d2:a1",
            }),
            encoding="utf-8",
        )
        outcome = wait_for_bridge_response(
            bridge_root, dispatch_id="d1", attempt=1,
            timeout_seconds=5, sleeper=lambda _: None,
        )
        # #500 review P2-2: rc=0 + empty effective_model replicates the CLI
        # rc=0-without-trace semantics so the dispatcher reaches the
        # spawn_identity_untrusted branch (not spawn_nonzero).
        assert outcome.returncode == 0
        assert outcome.effective_model == ""
        assert outcome.effective_model == ""

    def test_wait_accepts_matching_receipt(self, bridge_root):
        _write_request(bridge_root)
        resp = bridge_response_path(bridge_root, "d1", 1)
        resp.parent.mkdir(parents=True, exist_ok=True)
        resp.write_text(
            json.dumps({
                "returncode": 0, "resolvedProvider": "kimi",
                "resolvedModel": "kimi-for-coding",
                "sessionKey": REQ_KEY,
            }),
            encoding="utf-8",
        )
        outcome = wait_for_bridge_response(
            bridge_root, dispatch_id="d1", attempt=1,
            timeout_seconds=5, sleeper=lambda _: None,
        )
        assert outcome.returncode == 0
        assert outcome.effective_model == "kimi/kimi-for-coding"


class TestIssue489SessionKeyMatcher:
    def test_prefix_match(self):
        assert bridge_session_key_matches(REQ_KEY + ":extra", REQ_KEY)

    def test_suffix_embed_match(self):
        assert bridge_session_key_matches(
            "agent:main:subagent:abc:" + "RUN-t24-KEY:d1:a1", REQ_KEY
        )

    def test_different_attempt_rejected(self):
        assert not bridge_session_key_matches(
            "agent:polymarket-specialist:RUN-t24-KEY:d1:a2", REQ_KEY
        )

    def test_different_dispatch_rejected(self):
        assert not bridge_session_key_matches(
            "agent:polymarket-specialist:RUN-t24-KEY:d2:a1", REQ_KEY
        )

    def test_empty_and_non_string_rejected(self):
        assert not bridge_session_key_matches("", REQ_KEY)
        assert not bridge_session_key_matches(None, REQ_KEY)
        assert not bridge_session_key_matches(123, REQ_KEY)

    def test_legacy_two_part_request_key(self):
        # legacy direct calls: agent:agent:task_id (no attempt suffix)
        legacy = "agent:polymarket-specialist:TASK"
        assert bridge_session_key_matches(legacy, legacy)


def test_issue540_request_ref_sanctions_pinned_producer():
    """Issue #540: a pinned non-K3 producer (V1S deepseek arm) whose
    effective identity equals the request must pass the trustworthy
    gate; anything else still fails closed."""
    from trader.k3_dispatch import _trustworthy_identity
    from trader.spawn_proxy import SpawnOutcome

    ds_ref = "deepseek/deepseek-v4-pro"
    ds_out = SpawnOutcome(
        returncode=0,
        effective_model=ds_ref,
        fallback_used=False,
        fallback_layer=None,
        fallback_reason=None,
        raw_trace={},
        raw_response=None,
    )
    # exact request match -> trusted
    assert _trustworthy_identity(ds_out, request_model_ref=ds_ref)
    # without the ref (legacy callers) the pinned producer is NOT in
    # the static sanctioned set - unchanged fail-closed behavior
    assert not _trustworthy_identity(ds_out)
    # a different effective model on a ds request still fails closed
    assert not _trustworthy_identity(
        ds_out, request_model_ref="kimi/kimi-for-coding"
    )
    # empty identity always fails closed, ref or not
    empty = SpawnOutcome(
        returncode=0,
        effective_model="",
        fallback_used=False,
        fallback_layer=None,
        fallback_reason=None,
        raw_trace={},
        raw_response=None,
    )
    assert not _trustworthy_identity(empty, request_model_ref=ds_ref)


def test_issue561_glm53_family_sanctioned():
    """Issue #561: the GLM default tier drifted to glm-5.3; family
    members are trusted fallback producers, foreign providers not."""
    from trader.k3_dispatch import _trustworthy_identity
    from trader.spawn_proxy import SpawnOutcome, normalize_bridge_identity

    glm53 = SpawnOutcome(
        returncode=0,
        effective_model="zai/glm-5.3",
        fallback_used=False,
        fallback_layer=None,
        fallback_reason=None,
        raw_trace={},
        raw_response=None,
    )
    # family member trusted, with or without a request ref
    assert _trustworthy_identity(glm53)
    assert _trustworthy_identity(glm53, request_model_ref="kimi/kimi-for-coding")
    # format normalization covers both spellings
    assert normalize_bridge_identity("zai", "glm-5.3") == ("zai", "glm-5.3")
    assert normalize_bridge_identity("", "glm-5.3") == ("zai", "glm-5.3")
    # foreign provider on glm-5.3 stays untrusted (fail-closed)
    assert normalize_bridge_identity("fake", "glm-5.3") == ("fake", "glm-5.3")
    fake53 = SpawnOutcome(
        returncode=0,
        effective_model="fake/glm-5.3",
        fallback_used=False,
        fallback_layer=None,
        fallback_reason=None,
        raw_trace={},
        raw_response=None,
    )
    assert not _trustworthy_identity(fake53)
