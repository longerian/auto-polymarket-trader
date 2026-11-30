"""Issue #503: deterministic code-mode bridge drain tests.

Contract under test (scripts/bridge_drain.py):
- build_spawn_params mechanically maps request.json -> sessions_spawn
  parameters (verbatim task text, timeout+60, model only when present)
- generate_drain_snippet embeds pending requests as JSON literals so
  envelope bytes round-trip verbatim (no LLM paraphrase surface)
- write_response_file: atomic write, write-once, success responses
  REQUIRE a non-empty sessionKey (#489/#500), orphan responses refused
- the emitted snippet's responses still pass the untouched #500
  dispatcher-side identity gate
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from bridge_drain import (  # noqa: E402
    build_spawn_params,
    generate_drain_snippet,
    write_response_file,
)
from trader.spawn_proxy import (  # noqa: E402
    list_pending_bridge_requests,
    read_bridge_response,
    spawn_outcome_from_bridge_response,
    write_bridge_request,)


def _make_request(root, dispatch_id="d-1", attempt=1, **overrides):
    kwargs = dict(
        dispatch_id=dispatch_id,
        attempt=attempt,
        task_id="cand-A",
        session_key=f"agent:agent:cand-A:{dispatch_id}:a{attempt}",
        message="plain envelope",
        timeout_seconds=600,
    )
    kwargs.update(overrides)
    return write_bridge_request(root, **kwargs)


class TestBuildSpawnParams:
    def test_mechanical_mapping_without_model(self):
        req = {
            "task_id": "cand-A",
            "message": "envelope text",
            "timeout_seconds": 900,
        }
        params = build_spawn_params(req)
        assert params["agentId"] == "polymarket-specialist"
        assert params["task"] == "envelope text"
        assert params["runTimeoutSeconds"] == 960  # +60 grace
        assert params["collect"] is True
        assert params["label"] == "cand-A"
        assert "model" not in params  # null override -> omit

    def test_mechanical_mapping_with_model(self):
        req = {
            "task_id": "cand-B",
            "message": "envelope",
            "timeout_seconds": 60,
            "model_override": "kimi/kimi-for-coding",
        }
        params = build_spawn_params(req)
        assert params["model"] == "kimi/kimi-for-coding"


class TestGenerateDrainSnippet:
    def test_envelope_bytes_embedded_verbatim(self, tmp_path):
        envelope = "line1\nline2 with 'quotes' and \"double\" plus 中文"
        _make_request(tmp_path, message=envelope)
        pending = list_pending_bridge_requests(tmp_path)
        snippet = generate_drain_snippet(
            pending, root=str(tmp_path), repo_root="/repo"
        )
        # the exact JSON literal of the envelope appears in the snippet,
        # so executing it passes the verbatim bytes to sessions_spawn
        assert json.dumps(envelope, ensure_ascii=False) in snippet

    def test_snippet_uses_session_tools_and_write_response(self, tmp_path):
        _make_request(tmp_path)
        pending = list_pending_bridge_requests(tmp_path)
        snippet = generate_drain_snippet(
            pending, root=str(tmp_path), repo_root="/repo"
        )
        assert "sessions_spawn" in snippet
        assert "agents_wait" in snippet
        assert "write-response" in snippet
        assert "childSessionKey" in snippet  # raw key copied verbatim
        assert "fallbackReason" in snippet
        assert "BRIDGE-DRAIN-FAILED" in snippet  # fail-loud path present

    def test_emit_spawns_cli_skips_answered_and_reports_empty(self, tmp_path):
        _make_request(tmp_path, dispatch_id="d-answered")
        (tmp_path / "d-answered/a1/response.json").write_text(
            json.dumps({"returncode": 0, "sessionKey": "k",
                        "resolvedProvider": "kimi",
                        "resolvedModel": "kimi-for-coding"}),
            encoding="utf-8",
        )
        _make_request(tmp_path, dispatch_id="d-live")
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "bridge_drain.py"),
             "emit-spawns", "--root", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        assert "d-live" in result.stdout
        assert "d-answered" not in result.stdout
        # second run after answering: zero pending notice
        (tmp_path / "d-live/a1/response.json").write_text(
            json.dumps({"returncode": 1, "error": "x"}), encoding="utf-8"
        )
        result2 = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "bridge_drain.py"),
             "emit-spawns", "--root", str(tmp_path)],
            capture_output=True, text=True,
        )
        assert result2.returncode == 0
        assert "0 pending" in result2.stdout
        assert "sessions_spawn" not in result2.stdout


class TestWriteResponseFile:
    def test_success_response_round_trip(self, tmp_path):
        _make_request(tmp_path)
        payload = {
            "returncode": 0,
            "sessionKey": "agent:main:subagent:33f7d68c-c38b-4caf-9297-b7b7bd6de529",
            "resolvedProvider": "kimi",
            "resolvedModel": "kimi-for-coding",
            "fallbackUsed": False,
            "result": "research text",
            "sessionKeyEcho": "agent:agent:cand-A:d-1:a1",
        }
        path = write_response_file(
            tmp_path, dispatch_id="d-1", attempt=1, payload=payload
        )
        stored = json.loads(path.read_text(encoding="utf-8"))
        assert stored["sessionKey"] == payload["sessionKey"]
        assert stored["requestSessionKey"] == "agent:agent:cand-A:d-1:a1"
        assert "sessionKeyEcho" not in stored

    def test_success_without_session_key_rejected(self, tmp_path):
        _make_request(tmp_path)
        payload = {
            "returncode": 0,
            "resolvedProvider": "kimi",
            "resolvedModel": "kimi-for-coding",
        }
        with pytest.raises(ValueError, match="sessionKey"):
            write_response_file(
                tmp_path, dispatch_id="d-1", attempt=1, payload=payload
            )

    def test_write_once_never_rewritten(self, tmp_path):
        _make_request(tmp_path)
        payload = {"returncode": 1, "error": "boom"}
        write_response_file(tmp_path, dispatch_id="d-1", attempt=1,
                            payload=payload)
        with pytest.raises(FileExistsError):
            write_response_file(tmp_path, dispatch_id="d-1", attempt=1,
                                payload=payload)

    def test_orphan_response_refused(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            write_response_file(
                tmp_path, dispatch_id="ghost", attempt=1,
                payload={"returncode": 1, "error": "x"},
            )

    def test_write_response_cli_b64_round_trip(self, tmp_path):
        _make_request(tmp_path, dispatch_id="d-2")
        payload = {
            "returncode": 0,
            "sessionKey": "agent:main:subagent:0a1b2c3d-0000-4000-8000-abcdefabcdef",
            "resolvedProvider": "kimi",
            "resolvedModel": "kimi-for-coding",
            "fallbackUsed": False,
            "result": "text with 中文 and quotes",
            "sessionKeyEcho": "agent:agent:cand-A:d-2:a1",
        }
        b64 = base64.b64encode(
            json.dumps(payload, ensure_ascii=False).encode("utf-8")
        ).decode("ascii")
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "bridge_drain.py"),
             "write-response", "--root", str(tmp_path),
             "--dispatch-id", "d-2", "--attempt", "1", "--b64", b64],
            capture_output=True, text=True,
        )
        assert result.returncode == 0, result.stderr
        written = json.loads(
            (tmp_path / "d-2/a1/response.json").read_text(encoding="utf-8")
        )
        assert written["sessionKey"] == payload["sessionKey"]
        assert written["result"] == payload["result"]  # unicode survives b64
        assert written["requestSessionKey"] == "agent:agent:cand-A:d-2:a1"


class TestJsB64Utf8Safety:
    """#585: the emitted snippet's _jsB64 must encode UTF-8 bytes, not
    raw code points — CJK/emoji payloads previously corrupted."""

    def _extract_encoder(self):
        snippet = generate_drain_snippet([], root="/tmp/x", repo_root="/tmp/r")
        m = re.search(
            r"(function _jsB64\(str\) \{.*?\n  \})\n", snippet, re.S
        )
        assert m, "_jsB64 not found in emitted snippet"
        fn_src = m.group(1)
        src = ("const _b64tab = \"ABCDEFGHIJKLMNOPQRSTUVWXYZ"
               "abcdefghijklmnopqrstuvwxyz0123456789+/\";\n")
        return src + fn_src

    def test_roundtrip_multibyte_vs_python(self):
        encoder_src = self._extract_encoder()
        payloads = [
            "中文回执：结果正常 ✅",
            "emoji 🚀🎉 & surrogate-safe 𝕏𝕐",
            "plain ascii only",
            "混合 mixed 中文 emoji 😀 and \"quotes\\\" and newlines\n",
            "",
        ]
        for text in payloads:
            r = subprocess.run(
                ["node", "-e",
                 f"const s = {json.dumps(text)};"
                 + encoder_src
                 + "process.stdout.write(_jsB64(s))"],
                capture_output=True, text=True,
            )
            assert r.returncode == 0, r.stderr
            decoded = base64.b64decode(r.stdout, validate=True)
            # standard base64 of the UTF-8 bytes, verified against python
            assert decoded.decode("utf-8") == text
            assert r.stdout == base64.b64encode(
                text.encode("utf-8")
            ).decode("ascii")


class TestDispatcherStillAcceptsWrittenResponses:
    """#500 validation untouched: responses written by the drain flow
    pass the dispatcher-side identity gate."""

    def test_written_success_response_is_trusted(self, tmp_path):
        _make_request(tmp_path)
        session_key = "agent:agent:cand-A:d-1:a1"
        # REAL native subagent key shape (2026-11-01 m006 production pair):
        # agent:<agentId>:subagent:<uuid> - no task/dispatch/attempt label.
        payload = {
            "returncode": 0,
            "sessionKey": "agent:polymarket-specialist:subagent:33f7d68c-c38b-4caf-9297-b7b7bd6de529",
            "resolvedProvider": "kimi",
            "resolvedModel": "kimi-for-coding",
            "fallbackUsed": False,
            "result": "research",
            "sessionKeyEcho": session_key,
        }
        write_response_file(tmp_path, dispatch_id="d-1", attempt=1,
                             payload=payload)
        stored = read_bridge_response(tmp_path, "d-1", 1)
        outcome = spawn_outcome_from_bridge_response(
            stored, request_session_key=session_key
        )
        assert outcome.returncode == 0
        assert outcome.effective_model == "kimi/kimi-for-coding"


def test_emit_spans_snippet_is_valid_javascript(tmp_path):
    """#542 review P2: rendered snippet must be syntactically valid JS."""
    import shutil
    import subprocess

    _make_request(tmp_path, dispatch_id="d-syntax")
    result = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "bridge_drain.py"),
         "emit-spawns", "--root", str(tmp_path)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not available for JS syntax check")
    # The output opens with shell-style "#" contract header lines (not
    # JS); only the body after them is JavaScript. Strip "#" lines and
    # syntax-check the remaining JS payload.
    js_body = "\n".join(
        ln for ln in result.stdout.splitlines() if not ln.startswith("#")
    )
    # The snippet targets a code-mode exec CELL (function-body context):
    # top-level return/await are legal there but illegal in any standalone
    # JS file. Wrap in an async IIFE to reproduce the target grammar.
    snippet = tmp_path / "snippet.mjs"
    snippet.write_text("(async () => {\n" + js_body + "\n})();", encoding="utf-8")
    check = subprocess.run(
        [node, "--check", str(snippet)],
        capture_output=True, text=True,
    )
    assert check.returncode == 0, f"rendered JS is not valid: {check.stderr[:400]}"
