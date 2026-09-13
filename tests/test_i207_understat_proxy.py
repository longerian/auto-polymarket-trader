"""Issue #207 regression: agent-browser proxy resolution/format.

Observed in the wild (2026-09-13): agent-browser 0.37.1 inherited the
GNOME manual proxy and passed Chromium a URL-form
``--proxy-server=http://127.0.0.1:7897/`` — Chromium only accepts the
bare ``host:port`` (or scheme://host:port for socks) form and failed
every Understat navigation with ``net::ERR_NO_SUPPORTED_PROXIES``,
while the very same proxy worked fine via curl. The provider now
resolves and injects an explicit, Chromium-safe ``--proxy`` itself.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football.providers.understat import (  # noqa: E402
    _gsettings_manual_proxy,
    _normalize_proxy_value,
    _resolve_browser_proxy,
)


def test_normalize_strips_url_form_and_trailing_slash():
    assert (
        _normalize_proxy_value("http://127.0.0.1:7897/")
        == "http://127.0.0.1:7897"
    )
    assert (
        _normalize_proxy_value("http://127.0.0.1:7897")
        == "http://127.0.0.1:7897"
    )


def test_normalize_keeps_bare_hostport_and_socks_schemes():
    assert _normalize_proxy_value("127.0.0.1:7897") == "127.0.0.1:7897"
    assert _normalize_proxy_value("socks5://h:1080/") == "socks5://h:1080"
    assert _normalize_proxy_value("socks://h:1080") == "http://h:1080"
    assert _normalize_proxy_value("") is None
    assert _normalize_proxy_value("http:///") is None


def test_resolve_env_priority(monkeypatch):
    monkeypatch.setenv("AGENT_BROWSER_PROXY", "http://10.0.0.1:8080/")
    monkeypatch.setenv("https_proxy", "http://10.0.0.2:8080")
    assert _resolve_browser_proxy() == "http://10.0.0.1:8080"
    monkeypatch.delenv("AGENT_BROWSER_PROXY")
    assert _resolve_browser_proxy() == "http://10.0.0.2:8080"


def test_gsettings_manual_proxy_fallback(monkeypatch):
    import subprocess as real_subprocess

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd[-1])
        key = cmd[-1]
        if key == "mode":
            out = "'manual'"
        elif key == "host":
            out = "'127.0.0.1'"
        else:
            out = "7897"
        import types

        return types.SimpleNamespace(stdout=out + "\n")

    # _gsettings_manual_proxy imports the subprocess singleton locally,
    # so patch the real module (not an understat attribute)
    monkeypatch.setattr(real_subprocess, "run", fake_run)
    monkeypatch.delenv("AGENT_BROWSER_PROXY", raising=False)
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.delenv("http_proxy", raising=False)
    assert _resolve_browser_proxy() == "http://127.0.0.1:7897"
    assert calls  # probe actually consulted gsettings


def test_gsettings_non_manual_returns_none(monkeypatch):
    import types

    def fake_run(cmd, **kwargs):
        key = cmd[-1]
        out = "'none'" if key == "mode" else "'127.0.0.1'"
        return types.SimpleNamespace(stdout=out + "\n")

    import subprocess as real_subprocess

    monkeypatch.setattr(real_subprocess, "run", fake_run)
    assert _gsettings_manual_proxy() is None


def test_runner_injects_proxy_after_subcommand(monkeypatch):
    import shutil as real_shutil
    import subprocess as real_subprocess
    import types

    import trader.football.providers.understat as mod

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = list(cmd)
        return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(real_subprocess, "run", fake_run)
    # default_browser_runner resolves the binary via shutil.which
    monkeypatch.setattr(
        real_shutil, "which", lambda name: "/usr/local/bin/agent-browser"
    )
    monkeypatch.setenv("AGENT_BROWSER_PROXY", "http://127.0.0.1:7897/")
    out = mod.default_browser_runner(["open", "https://understat.com/"])
    assert out == "ok"
    cmd = captured["cmd"]
    assert cmd[:4] == [
        "/usr/local/bin/agent-browser",
        "open",
        "--proxy",
        "http://127.0.0.1:7897",
    ]


def test_runner_never_duplicates_or_forces_proxy(monkeypatch):
    import shutil as real_shutil
    import subprocess as real_subprocess
    import types

    import trader.football.providers.understat as mod

    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = list(cmd)
        return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(real_subprocess, "run", fake_run)
    monkeypatch.setattr(
        real_shutil, "which", lambda name: "/usr/local/bin/agent-browser"
    )
    # caller-supplied --proxy is never duplicated
    mod.default_browser_runner(
        ["open", "--proxy", "http://1.2.3.4:1", "https://understat.com/"]
    )
    assert captured["cmd"].count("--proxy") == 1
    # nothing resolvable -> no injection (direct behavior preserved)
    monkeypatch.delenv("AGENT_BROWSER_PROXY", raising=False)
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.delenv("http_proxy", raising=False)
    monkeypatch.setattr(
        mod, "_gsettings_manual_proxy", lambda: None
    )
    mod.default_browser_runner(["open", "https://understat.com/"])
    assert "--proxy" not in captured["cmd"]
