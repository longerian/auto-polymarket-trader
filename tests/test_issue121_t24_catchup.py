"""Issue #121 regressions: T-24 catch-up at T-2 must go through the
sanctioned single-candidate K3 producer.

Contract under test (ChatGPT triage, comment 5466413870):

- the T-2 dispatcher's ``required_action=research_t24`` branch has a
  deterministic code path: ``k3-dispatch --workflow <wf>
  --candidate-key <key>`` routes through the SAME
  ``delegate_t24_candidate()`` envelope → staging → validation →
  atomic promote producer as the batch dispatch;
- a dispatcher/session direct authoritative write stays quarantined
  (#112/#114 fail-closed behavior is NOT weakened);
- producer failure (timeout / invalid artifact / insufficient budget)
  promotes nothing, never terminalizes the candidate as success, and
  leaves it pending for the next occurrence.
"""

import contextlib
import io
import json
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import trader.k3_dispatch as k3mod
from trader.automation import dispatch_due_t2_work
from trader.cli import CodexTraderApp, main
from trader.operations import DailyOperationsService
from trader.operations_storage import OperationsStorage

from test_k3_dispatch_cli_e2e import (  # noqa: F401
    _ModuleSpawn,
    _k3_trader_config,
)
from test_operations import HardenedFakeActions

NOW = datetime(2026, 8, 25, 12, tzinfo=UTC)


class _Cap:
    """Minimal capsys stand-in for non-fixture helper flows."""

    def __init__(self):
        self._buf = io.StringIO()

    def readouterr(self):
        value = self._buf.getvalue()
        self._buf.seek(0)
        self._buf.truncate(0)
        return SimpleNamespace(out=value)


def _i121_env(tmp_path, *, candidates=None):
    """k3-on app + prepared workflow + one CLAIMED T-2 occurrence for
    market-1 whose T-24 research is deliberately missing — the exact
    production pre-state of the #121 catch-up branch."""
    app = CodexTraderApp(
        config_path=_k3_trader_config(tmp_path, enabled=True),
        db_path=tmp_path / "trader.db",
        runs_dir=tmp_path / "runs",
        wall_clock=lambda: NOW,
    )
    actions = HardenedFakeActions(
        tmp_path / "runs",
        candidates=candidates
        or (
            ("m001", "market-1", NOW + timedelta(hours=7)),
            ("m002", "market-2", NOW + timedelta(hours=8)),
        ),
    )
    service = DailyOperationsService(
        OperationsStorage(app.storage), actions, horizon_hours=48
    )
    app._operations_builder = lambda app, hours: service

    cap = _Cap()
    with contextlib.redirect_stdout(cap._buf):
        assert (
            main(["daily-run", "--source", "automation", "--json"], app=app) == 0
        )
    wf = json.loads(cap.readouterr().out)["workflow_id"]

    # The T-2 window opens at kickoff − 2h; the dispatcher tick claims
    # the due occurrence exactly like production.
    t2_due = NOW + timedelta(hours=5)
    tick = dispatch_due_t2_work(service.operations, now=t2_due)
    assert [job.market_id for job in tick.claimed] == ["market-1"]
    job = tick.claimed[0]
    row = service.operations.conn.execute(
        "SELECT claimed_at FROM automation_runs WHERE id = ?", (job.run_id,)
    ).fetchone()
    token = f"{job.run_id}:{row['claimed_at']}"
    return app, actions, service, wf, t2_due, token


def _scoped_run(app, *, wf, token, at, market="market-1"):
    app._wall_clock = lambda: at
    cap = _Cap()
    with contextlib.redirect_stdout(cap._buf):
        rc = main(
            [
                "daily-run",
                "--workflow",
                wf,
                "--market",
                market,
                "--source",
                "automation",
                "--json",
                "--claim-token",
                token,
            ],
            app=app,
        )
    assert rc == 0
    return json.loads(cap.readouterr().out)


def _k3_dispatch(app, *, wf, candidate_key, at, epoch=None):
    app._wall_clock = lambda: at
    cap = _Cap()
    with contextlib.redirect_stdout(cap._buf):
        rc = main(
            [
                "k3-dispatch",
                "--workflow",
                wf,
                "--candidate-key",
                candidate_key,
                "--run-started-at-epoch",
                str((epoch if epoch is not None else at).timestamp()),
                "--json",
            ],
            app=app,
        )
    assert rc == 0
    return json.loads(cap.readouterr().out)


def test_catchup_end_to_end_through_sanctioned_producer(tmp_path, monkeypatch):
    """Full production path: a claimed T-2 tick returns
    research_t24 → the single-candidate k3-dispatch producer promotes
    the artifact through envelope/staging (nothing in
    .routing-violations/) → the rerun no longer returns research_t24
    and proceeds into the normal T-2 ladder (research_t2)."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    research_dir = actions.run_dir / "research"

    # 1. The T-2 tick: m001's T-24 research is missing.
    first = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=30))
    assert first["required_action"] == "research_t24"

    # 2. Catch-up through the sanctioned single-candidate producer.
    out = _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=40)
    )
    assert out["command"] == "k3-dispatch"
    assert out["candidate_key"] == "m001"
    assert out["batch_keys"] == ["m001"]
    assert len(stub.calls) == 1, "single-candidate mode spawns exactly once"
    assert [r["candidate_key"] for r in out["results"]] == ["m001"]
    assert out["results"][0]["status"] == "completed_valid"
    assert out["results"][0]["effective_model"] == "kimi/k3"

    # 3. The artifact was promoted through staging — no quarantine.
    final = research_dir / "m001.json"
    assert final.is_file()
    violations = research_dir / ".routing-violations"
    assert not violations.exists() or not list(violations.glob("m001-*.json"))

    # 4. Rerun the same scoped daily-run: research_t24 is gone; the
    # candidate proceeds into the normal T-2 ladder.
    rerun = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=60))
    assert rerun["required_action"] == "research_t2"


def test_single_candidate_mode_never_touches_siblings(tmp_path, monkeypatch):
    """--candidate-key dispatches ONLY that candidate; siblings stay
    pending (no batch side effects)."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    out = _k3_dispatch(
        app, wf=wf, candidate_key="m002", at=t2_due + timedelta(seconds=40)
    )
    assert out["batch_keys"] == ["m002"]
    assert stub.calls, "the requested candidate was dispatched"
    research_dir = actions.run_dir / "research"
    assert (research_dir / "m002.json").is_file()
    assert not (research_dir / "m001.json").exists()


def test_unknown_candidate_key_fails_closed(tmp_path):
    """A candidate key outside the prepared manifest is a hard error —
    never a guess, never a spawn."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    app._wall_clock = lambda: t2_due
    cap = _Cap()
    with contextlib.redirect_stdout(cap._buf):
        rc = main(
            [
                "k3-dispatch",
                "--workflow",
                wf,
                "--candidate-key",
                "not-a-candidate",
                "--json",
            ],
            app=app,
        )
    # the CLI safety net converts the LookupError into a nonzero exit
    assert rc != 0
    research_dir = actions.run_dir / "research"
    assert not (research_dir / "not-a-candidate.json").exists()


def test_already_completed_candidate_is_a_no_op(tmp_path, monkeypatch):
    """A candidate already promoted (receipt + artifact) is never
    re-researched in catch-up mode."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    first = _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=40)
    )
    assert first["results"], "first catch-up dispatched"
    stub.calls.clear()
    second = _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=50)
    )
    assert second["already_completed"] is True
    assert second["results"] == []
    assert not stub.calls


def test_dispatcher_direct_authoritative_write_stays_quarantined(
    tmp_path, monkeypatch
):
    """Counter-case (#112/#114 not weakened): even on the catch-up path,
    a dispatcher/session that writes research/<candidate>.json directly
    while k3-on is quarantined into .routing-violations/ and the
    candidate returns to the sanctioned specialist."""
    from test_k3_dispatch_cli_e2e import _valid_research_payload

    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    research_dir = actions.run_dir / "research"
    research_dir.mkdir(parents=True, exist_ok=True)
    # The session "helpfully" researched m001 itself and wrote the
    # authoritative file directly — exactly what the OLD prompt told it
    # to do and what #121 forbids.
    (research_dir / "m001.json").write_text(
        json.dumps(_valid_research_payload("market-1")), encoding="utf-8"
    )

    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    out = _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=40)
    )
    assert any(
        q["candidate_key"] == "m001"
        and q["reason"] == "no_valid_k3_delegation_receipt"
        for q in out["quarantined"]
    )
    violations = list((research_dir / ".routing-violations").glob("m001-*.json"))
    assert violations, "the direct write must be preserved for audit"
    # the candidate was re-produced through the sanctioned specialist
    assert [r["candidate_key"] for r in out["results"]] == ["m001"]
    assert out["results"][0]["status"] == "completed_valid"
    assert stub.calls


def test_producer_timeout_leaves_candidate_pending(tmp_path, monkeypatch):
    """Producer timeout: terminal TIMED_OUT row, no promote, and the
    scoped T-2 tick still returns research_t24 (retry next occurrence).
    """
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)

    def raising_spawn(**kwargs):
        raise subprocess.TimeoutExpired(cmd=["openclaw"], timeout=10)

    monkeypatch.setattr(k3mod, "spawn_specialist", raising_spawn)
    out = _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=40)
    )
    assert out["results"][0]["status"] == "timed_out"
    research_dir = actions.run_dir / "research"
    assert not (research_dir / "m001.json").is_file()
    # the candidate is NOT terminalized as success: the T-2 tick still
    # demands T-24 research
    scoped = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=60))
    assert scoped["required_action"] == "research_t24"


def test_producer_invalid_artifact_leaves_candidate_pending(
    tmp_path, monkeypatch
):
    """Producer returns an invalid artifact: quarantined, no promote,
    candidate stays pending."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    stub.payload_by_market = {"market-1": "not valid json{"}
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    out = _k3_dispatch(
        app, wf=wf, candidate_key="m001", at=t2_due + timedelta(seconds=40)
    )
    status = out["results"][0]["status"]
    assert status in ("completed_invalid", "failed_provider")
    research_dir = actions.run_dir / "research"
    assert not (research_dir / "m001.json").is_file(), "nothing promoted"
    scoped = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=60))
    assert scoped["required_action"] == "research_t24"


def test_producer_insufficient_budget_leaves_candidate_pending(
    tmp_path, monkeypatch
):
    """Insufficient whole-run budget: no spawn at all, no promote,
    candidate stays pending for the next occurrence."""
    app, actions, service, wf, t2_due, token = _i121_env(tmp_path)
    stub = _ModuleSpawn({})
    monkeypatch.setattr(k3mod, "spawn_specialist", stub)
    # anchor the run start so the whole-run budget is long exhausted
    at = t2_due + timedelta(seconds=40)
    out = _k3_dispatch(
        app,
        wf=wf,
        candidate_key="m001",
        at=at,
        epoch=at - timedelta(seconds=10_000),
    )
    assert out["results"] == []
    assert out["budget_guard"]["stopped_reason"] in (
        "remaining_below_threshold",
        "budget_unavailable_fail_closed",
    )
    assert not stub.calls, "no spawn under an exhausted budget"
    research_dir = actions.run_dir / "research"
    assert not (research_dir / "m001.json").is_file()
    scoped = _scoped_run(app, wf=wf, token=token, at=t2_due + timedelta(seconds=60))
    assert scoped["required_action"] == "research_t24"


def test_t2_directive_prompt_routes_catchup_through_producer():
    """The dispatcher prompt contract no longer instructs a direct
    authoritative write; it names the sanctioned producer and the
    quarantine consequence."""
    from trader.automation import build_t2_directive

    directive = build_t2_directive(
        "wf-1", "market-1", datetime(2026, 8, 30, 19, 0, tzinfo=UTC)
    )
    prompt = directive.prompt
    assert "k3-dispatch" in prompt
    assert "--candidate-key" in prompt
    assert "NEVER" in prompt and "research/<candidate>.json" in prompt
    assert "quarantined" in prompt
    assert "finalize_t24 covers" in prompt
    # the direct-write instruction is gone
    assert "write its" not in prompt


def test_prompt_and_reference_carry_sanctioned_producer_contract():
    """The t2-dispatch prompt and the automation reference carry the
    sanctioned-producer contract instead of the direct write."""
    from conftest import PROJECT_ROOT

    t2_prompt = (
        PROJECT_ROOT / "openclaw" / "prompts" / "t2-dispatch.md"
    ).read_text(encoding="utf-8")
    ref = (
        PROJECT_ROOT
        / ".agents"
        / "skills"
        / "run-polymarket-daily"
        / "references"
        / "automation.md"
    ).read_text(encoding="utf-8")
    for text in (t2_prompt, ref):
        assert "k3-dispatch" in text
        assert "--candidate-key" in text
        assert ".routing-violations" in text
    # the retired direct-write instructions are gone
    assert "把该候选的 T-24 研究写入" not in t2_prompt
    assert "write\nits `research/<candidate>.json`" not in ref
    assert "write its `research/<candidate>.json`" not in ref
