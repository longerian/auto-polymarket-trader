"""Issue #207 regression: agent-browser proxy resolution/format.

Observed in the wild (2026-09-13): agent-browser 0.37.1 inherited the
GNOME manual proxy and passed Chromium a URL-form
``--proxy-server=http://127.0.0.1:7897/`` — Chromium only accepts the
bare ``host:port`` (or scheme://host:port for socks) form and failed
every Understat navigation with ``net::ERR_NO_SUPPORTED_PROXIES``,
while the very same proxy worked fine via curl.

Ruling (2026-09-13): Understat is reachable DIRECTLY, so the default
is no proxy — the provider injects ``--proxy-bypass *`` to
deterministically override any inherited system proxy. An explicit
``AGENT_BROWSER_PROXY`` / ``https_proxy`` / ``http_proxy`` env var
opts into a proxied launch with a Chromium-safe normalized value.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from trader.football.providers.understat import (  # noqa: E402
    _normalize_proxy_value,
    _resolve_browser_proxy,
)


_ALL_PROXY_ENV_KEYS = (
    "AGENT_BROWSER_PROXY",
    "https_proxy",
    "HTTPS_PROXY",
    "http_proxy",
    "HTTP_PROXY",
    "ALL_PROXY",
    "all_proxy",
)


def _clear_proxy_env(monkeypatch):
    """Issue #213: ambient proxy vars leak into resolver tests — clear
    every recognized key so assertions are environment-independent."""
    for key in _ALL_PROXY_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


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


def test_normalize_case_and_socks5h_and_shape():
    # review P3-1: scheme is case-insensitive
    assert _normalize_proxy_value("SOCKS5://h:1080") == "socks5://h:1080"
    # review P3-2: socks5h maps to socks5 (closest Chromium-supported)
    assert _normalize_proxy_value("socks5h://h:1080") == "socks5://h:1080"
    # review P3-3: whitespace / bad ports rejected in-resolver; a bare
    # hostname stays a valid Chromium --proxy-server value
    assert _normalize_proxy_value("not a proxy") is None
    assert _normalize_proxy_value("host:notaport") is None
    assert _normalize_proxy_value("localhost") == "localhost"


def test_resolve_env_priority(monkeypatch):
    _clear_proxy_env(monkeypatch)
    monkeypatch.setenv("AGENT_BROWSER_PROXY", "http://10.0.0.1:8080/")
    monkeypatch.setenv("https_proxy", "http://10.0.0.2:8080")
    assert _resolve_browser_proxy() == "http://10.0.0.1:8080"
    monkeypatch.delenv("AGENT_BROWSER_PROXY")
    assert _resolve_browser_proxy() == "http://10.0.0.2:8080"


def test_resolve_lowercase_wins_over_uppercase_and_http_fallback(monkeypatch):
    _clear_proxy_env(monkeypatch)
    # review P2-1: uppercase forms recognized; lowercase preferred
    monkeypatch.setenv("HTTPS_PROXY", "http://10.0.0.3:8080")
    monkeypatch.setenv("HTTP_PROXY", "http://10.0.0.4:8080")
    assert _resolve_browser_proxy() == "http://10.0.0.3:8080"
    monkeypatch.delenv("HTTPS_PROXY")
    # https beats http when both present
    monkeypatch.setenv("https_proxy", "http://10.0.0.5:8080")
    assert _resolve_browser_proxy() == "http://10.0.0.5:8080"
    monkeypatch.delenv("https_proxy")
    # http_proxy alone is the last env fallback
    assert _resolve_browser_proxy() == "http://10.0.0.4:8080"


def test_no_gsettings_fallback_direct_by_default(monkeypatch):
    """Issue #207 ruling: no gsettings fallback — direct by default."""
    import trader.football.providers.understat as mod

    assert not hasattr(mod, "_gsettings_manual_proxy")
    _clear_proxy_env(monkeypatch)
    assert _resolve_browser_proxy() is None


def _fake_runner_env(monkeypatch):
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
    # isolate from the host's real NO_PROXY (gateway env carries a huge
    # list) so bypass-passthrough assertions are deterministic
    for key in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(key, raising=False)
    return mod, captured


def test_runner_injects_proxy_after_subcommand(monkeypatch):
    mod, captured = _fake_runner_env(monkeypatch)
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
    assert "--proxy-bypass" not in cmd  # proxy set, no NO_PROXY -> no bypass


def test_runner_passes_no_proxy_through_with_injected_proxy(monkeypatch):
    """Review P2-2: NO_PROXY must not be silently dropped when a proxy
    is injected from env (http_proxy + NO_PROXY=understat.com)."""
    mod, captured = _fake_runner_env(monkeypatch)
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:7897")
    monkeypatch.setenv("NO_PROXY", "understat.com,localhost")
    mod.default_browser_runner(["open", "https://understat.com/"])
    cmd = captured["cmd"]
    assert cmd[2:6] == [
        "--proxy",
        "http://127.0.0.1:7897",
        "--proxy-bypass",
        "understat.com,localhost",
    ]


def test_runner_no_injection_for_bare_argv(monkeypatch):
    """Review P3-4: argv without a subcommand has no injection point —
    degenerate call passes through untouched instead of crashing."""
    mod, captured = _fake_runner_env(monkeypatch)
    mod.default_browser_runner([])
    assert captured["cmd"] == ["/usr/local/bin/agent-browser"]


def test_runner_forces_direct_when_no_proxy_resolvable(monkeypatch):
    """Issue #207 ruling: default is DIRECT — inject --proxy-bypass * to
    deterministically override the inherited GNOME manual proxy."""
    mod, captured = _fake_runner_env(monkeypatch)
    _clear_proxy_env(monkeypatch)
    mod.default_browser_runner(["open", "https://understat.com/"])
    cmd = captured["cmd"]
    assert cmd[2:5] == ["--proxy-bypass", "*", "https://understat.com/"]


def test_runner_never_duplicates_or_double_bypass(monkeypatch):
    mod, captured = _fake_runner_env(monkeypatch)
    # caller-supplied --proxy is never duplicated, no bypass injected
    mod.default_browser_runner(
        ["open", "--proxy", "http://1.2.3.4:1", "https://understat.com/"]
    )
    assert captured["cmd"].count("--proxy") == 1
    assert "--proxy-bypass" not in captured["cmd"]
    # caller-supplied --proxy-bypass is never duplicated
    _clear_proxy_env(monkeypatch)
    mod.default_browser_runner(
        ["open", "--proxy-bypass", "internal", "https://understat.com/"]
    )
    assert captured["cmd"].count("--proxy-bypass") == 1


def test_fetch_understat_waits_for_dates_data_and_fails_closed(monkeypatch):
    """Issue #213: open->eval races the page JS that defines datesData
    (3-5s render delay observed). The fetch must retry the stringify
    eval until the variable is defined, and fail closed when never."""
    import json

    import pytest

    import trader.football.providers.understat as mod
    from trader.football.providers.base import ProviderFetchError

    calls = []

    def fake_runner(argv):
        calls.append(list(argv))
        if argv[0] == "open":
            return "ok"
        # stringify eval: undefined for the first 2 attempts, then payload
        attempt = sum(1 for c in calls if c[:2] == ["eval", "JSON.stringify(window.datesData)"])
        if attempt <= 2:
            return "undefined"
        return json.dumps(
            [{"id": "1", "h": {"title": "A"}, "a": {"title": "B"},
              "datetime": "2026-09-13 12:00:00", "isResult": False}]
        )

    monkeypatch.setattr(mod, "DATES_DATA_POLL_INTERVAL_S", 0.0)
    payload = mod.fetch_understat_dates_data("EPL", 2026, runner=fake_runner)
    assert json.loads(payload)[0]["id"] == "1"
    # retried: at least 3 stringify attempts happened
    assert sum(1 for c in calls if c[:2] == ["eval", "JSON.stringify(window.datesData)"]) >= 3

    # never defined -> fail closed after bounded wait
    def never_runner(argv):
        if argv[0] == "open":
            return "ok"
        return "undefined"

    monkeypatch.setattr(mod, "DATES_DATA_WAIT_TIMEOUT_S", 0.0)
    with pytest.raises(ProviderFetchError, match="missing/undefined"):
        mod.fetch_understat_dates_data("EPL", 2026, runner=never_runner)
