"""#270 Phase A: lesson treatment provenance + segmented retro scaffold.

Hermetic, deterministic — no network, no provider keys, no live DB.

Contract under test:

1. Provenance stamping on the delegation ledger (flag OFF AND ON):
   - flag OFF (provider absent): every row carries
     lesson_context_status="unavailable", reason="wiring_off" — the
     durable control-group ground truth — plus canonical league and
     empty exclusion counters; the envelope stays untouched.
   - flag ON with an ok wiring: status="ok", injected count, frozen
     exclusion counters; envelope carries the lesson block as before.
   - provider raising: status="unavailable", reason="provider_error".
2. Provenance metadata is injection-side ONLY (no market-price keys
   anywhere in the stamped fields).
3. Segmented retro report: treatment / league / scenario segmentation
   with zero-sample segments cleanly "not_evaluated_n0", no
   significance assertions, pre-wiring cohort kept separate.
4. CLI scaffolding: zero ledgers → clean zero report; mixed ledgers
   parsed and grouped.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.run_lesson_retro_segments import main as segments_main
from trader.delegation import DelegationStatus, FallbackLayer, parse_ledger
from trader.k3_dispatch import (
    K3_MODEL_REF,
    default_ledger_path,
    delegate_t24_candidate,
)
from trader.lessons.injection import (
    MARKET_BLIND_LESSON_FIELDS,
    lesson_ledger_provenance,
)
from trader.lessons.retro_segments import (
    PHASE_A_POLICY,
    RETRO_SEGMENTS_SCHEMA,
    TREATMENT_LESSON_OFF,
    TREATMENT_LESSON_ON,
    TREATMENT_PRE_WIRING,
    UNMAPPED_LEAGUE,
    build_segmented_retro_report,
    treatment_of,
)

KICKOFF = "2027-08-27T12:00:00+00:00"


# -- helpers ---------------------------------------------------------------


def _candidate(key: str = "epl-alpha-beta", competition: str = "EPL"):
    from trader.daily import DailyCandidate

    kickoff = datetime(2027, 8, 27, 12, 0, tzinfo=UTC)
    return DailyCandidate(
        candidate_key=key,
        market_id="market-1",
        event_id="event-1",
        question="Will Alpha win?",
        competition=competition,
        home_team="Alpha",
        away_team="Beta",
        kickoff_utc=kickoff,
        kickoff_beijing=kickoff,
        rules="90 minutes",
        rules_verified=True,
        quotes=(),
    )


class _WritingSpawn:
    """Records envelope messages; writes a valid v2 research payload."""

    def __init__(self):
        self.messages: list[dict] = []

    def __call__(self, task_id, message_path, timeout_seconds=None, *,
                 model_override=None, attempt=1, dispatch_id=None):
        header, payload = Path(message_path).read_text(
            encoding="utf-8"
        ).split("\n", 1)
        envelope = json.loads(payload)
        self.messages.append(envelope)
        out = Path(envelope["output_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(
                {
                    "market_id": envelope["output_constraints"][
                        "expected_market_id"
                    ],
                    "researched_at": "2027-08-26T00:00:00+00:00",
                    "forecast_probabilities": {
                        "home": 0.5, "draw": 0.3, "away": 0.2
                    },
                    "confidence": "medium",
                    "veto_reasons": [],
                    "limitations": [],
                    "evidence": [
                        {
                            "claim": "x",
                            "source_url": "https://example.com/x",
                            "source_name": "example",
                            "published_at": "2027-08-25T00:00:00+00:00",
                        }
                    ],
                    "contrary_case": "c",
                    "summary": "s",
                }
            ),
            encoding="utf-8",
        )
        return SimpleNamespace(
            returncode=0,
            effective_model=K3_MODEL_REF,
            fallback_used=False,
            fallback_layer=FallbackLayer.NONE,
            fallback_reason=None,
            raw_trace={"winnerProvider": K3_MODEL_REF.split("/")[0]},
        )


def _delegate(tmp_path, *, provider, research_contract="v2", spawn=None):
    spawn = spawn or _WritingSpawn()
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        research_contract=research_contract,
        lesson_context_provider=provider,
    )
    ledger = parse_ledger(default_ledger_path(tmp_path / "runs", "run-1"))
    return record, ledger, spawn


def _ok_wiring(league_canonical="eng.1"):
    return {
        "status": "ok",
        "league_query": "EPL",
        "league_canonical": league_canonical,
        "lessons": [
            {
                "lesson_id": f"L{i}",
                "statement": f"neutral statement {i}",
                "support_status": "supported",
            }
            for i in range(3)
        ],
        "excluded": {
            "refuted": 1,
            "market_content": 2,
            "league": 4,
            "superseded": 5,
        },
    }


# -- 1. provenance stamping -------------------------------------------------


def test_flag_off_stamps_unavailable_wiring_off_on_every_row(tmp_path):
    """Flag OFF is the control-group ground truth: status unavailable
    is STILL recorded on the ledger (while the envelope stays
    byte-identical to the pre-#253 shape)."""
    record, ledger, spawn = _delegate(tmp_path, provider=None)
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.lesson_context_status == "unavailable"
    assert record.lesson_context_reason == "wiring_off"
    assert record.lesson_injected_count == 0
    assert record.lesson_league_canonical == "eng.1"
    assert record.lesson_excluded == {}
    assert len(ledger) >= 2
    for row in ledger:
        assert row.lesson_context_status == "unavailable"
        assert row.lesson_context_reason == "wiring_off"
        assert row.lesson_league_canonical == "eng.1"
    # envelope untouched (flag OFF → zero prompt change, #253 contract)
    env = spawn.messages[0]
    assert "lesson_context" not in env
    assert "lesson_context_status" not in env


def test_flag_on_ok_wiring_stamps_status_counts_and_exclusions(tmp_path):
    record, ledger, spawn = _delegate(
        tmp_path, provider=lambda: _ok_wiring()
    )
    assert record.lesson_context_status == "ok"
    assert record.lesson_context_reason is None
    assert record.lesson_injected_count == 3
    assert record.lesson_league_canonical == "eng.1"
    assert record.lesson_excluded == {
        "refuted": 1,
        "market_content": 2,
        "league": 4,
        "superseded": 5,
    }
    for row in ledger:
        assert row.lesson_context_status == "ok"
        assert row.lesson_injected_count == 3
    # envelope carries the lesson block exactly as #253 defined it
    env = spawn.messages[0]
    assert env["lesson_context_status"] == "ok"
    assert len(env["lesson_context"]["lessons"]) == 3


def test_provider_exception_stamps_unavailable_provider_error(tmp_path):
    def boom():
        raise RuntimeError("registry exploded")

    record, ledger, _ = _delegate(tmp_path, provider=boom)
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.lesson_context_status == "unavailable"
    assert record.lesson_context_reason == "provider_error"
    assert record.lesson_injected_count == 0
    for row in ledger:
        assert row.lesson_context_reason == "provider_error"


def test_budget_deferred_row_stamps_provenance(tmp_path):
    """The budget-deferred early return carries provenance too — the
    delegation never reached the wiring stage, so the reason is the
    explicit "budget_deferred" (flag state irrelevant; the row is
    still lesson_off via status="unavailable")."""
    spawn = _WritingSpawn()
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        research_contract="v2",
        lesson_context_provider=lambda: _ok_wiring(),
        budget_probe=lambda: None,  # anchor missing → fail closed
    )
    assert record.status is DelegationStatus.DEFERRED_BUDGET
    assert record.lesson_context_status == "unavailable"
    assert record.lesson_context_reason == "budget_deferred"
    assert record.lesson_league_canonical == "eng.1"
    assert treatment_of(record) == TREATMENT_LESSON_OFF


# -- 2. provenance is injection-side metadata ONLY --------------------------


def test_provenance_carries_no_market_price_material():
    wiring = _ok_wiring()
    provenance = lesson_ledger_provenance(
        wiring, competition="EPL", provider_present=True
    )
    allowed = {
        "lesson_context_status",
        "lesson_context_reason",
        "lesson_injected_count",
        "lesson_league_canonical",
        "lesson_excluded",
        "lesson_refs",
    }
    assert set(provenance) == allowed
    # the market-blind whitelist fields are the ceiling: provenance
    # keys are a strict subset of metadata kinds, and no serialized
    # value mentions market-price vocabulary
    from trader.lessons.injection import statement_is_market_blind

    blob = json.dumps(provenance)
    assert statement_is_market_blind(blob)
    # lesson CONTENT (statements) never reaches the ledger provenance
    assert "neutral statement" not in blob
    assert MARKET_BLIND_LESSON_FIELDS  # import sanity (whitelist intact)


# -- 3. segmented retro report ----------------------------------------------


def _row(status, reason, league, subject="s1"):
    return {
        "subject_id": subject,
        "lesson_context_status": status,
        "lesson_context_reason": reason,
        "lesson_injected_count": 1 if status == "ok" else 0,
        "lesson_league_canonical": league,
        "lesson_excluded": {},
    }


def test_report_zero_records_all_segments_not_evaluated():
    report = build_segmented_retro_report([])
    assert report["schema"] == RETRO_SEGMENTS_SCHEMA
    assert report["policy"]["significance_assertions"] is False
    assert report["provenance"]["records_total"] == 0
    for treatment in report["dimensions"]["treatment"].values():
        assert treatment["n_records"] == 0
        assert treatment["n_samples"] == 0
        assert treatment["evaluation"] == "not_evaluated_n0"
    assert report["dimensions"]["league"] == {}
    assert report["dimensions"]["scenario"] == {}


def test_report_segments_treatment_league_and_scenario():
    records = [
        _row("ok", None, "eng.1", subject="a"),
        _row("ok", None, "eng.1", subject="b"),
        _row("unavailable", "wiring_off", "eng.1", subject="c"),
        _row("unavailable", "wiring_off", "ger.1", subject="d"),
        _row("unavailable", "no_injectable_lessons", "ger.1", subject="e"),
        _row(None, None, None, subject="f"),  # pre-#270 row
    ]
    report = build_segmented_retro_report(records)
    assert report["provenance"]["treatment_counts"] == {
        TREATMENT_LESSON_ON: 2,
        TREATMENT_LESSON_OFF: 3,
        TREATMENT_PRE_WIRING: 1,
    }
    leagues = report["dimensions"]["league"]
    assert leagues["eng.1"]["n_records"] == 3
    assert leagues["ger.1"]["n_records"] == 2
    assert leagues[UNMAPPED_LEAGUE]["n_records"] == 1
    scenarios = report["dimensions"]["scenario"]
    assert scenarios[f"{TREATMENT_LESSON_ON}|eng.1"]["n_records"] == 2
    assert scenarios[f"{TREATMENT_LESSON_OFF}|ger.1"]["n_records"] == 2
    assert scenarios[f"{TREATMENT_PRE_WIRING}|{UNMAPPED_LEAGUE}"][
        "n_records"
    ] == 1
    # reason breakdown keeps flag-off control vs degraded apart
    assert report["dimensions"]["treatment_reasons"][TREATMENT_LESSON_OFF] == {
        "no_injectable_lessons": 1,
        "wiring_off": 2,
    }
    # no segment claims evaluation without samples
    for seg in (*scenarios.values(), *leagues.values()):
        assert seg["evaluation"] == "not_evaluated_n0"


def test_report_with_samples_descriptive_only_never_significant():
    def _sample(hit: bool):
        return {
            "selected_outcome": "home",
            "outcome": "home" if hit else "away",
            "brier_score": "0.10" if hit else "0.60",
            "p_calibrated": {"home": 0.7, "draw": 0.2, "away": 0.1},
            "decision_ts": "2027-08-26T00:00:00+00:00",
        }

    records = [
        _row("ok", None, "eng.1", subject="a"),
        _row("unavailable", "wiring_off", "eng.1", subject="b"),
    ]
    samples = {"a": [_sample(True), _sample(False)], "b": [_sample(True)]}
    report = build_segmented_retro_report(
        records, samples_by_subject=samples
    )
    on = report["dimensions"]["treatment"][TREATMENT_LESSON_ON]
    off = report["dimensions"]["treatment"][TREATMENT_LESSON_OFF]
    assert on["n_samples"] == 2
    assert on["stats"]["n"] == 2
    assert on["evaluation"] == "descriptive_only_pending_phase_b"
    assert off["n_samples"] == 1
    # NO significance vocabulary anywhere in the report
    blob = json.dumps(report)
    for banned in ("p_value", "significant", "confidence_interval"):
        assert banned not in blob
    assert report["policy"] == PHASE_A_POLICY


def test_treatment_of_classifies_three_cohorts():
    assert treatment_of(_row("ok", None, "eng.1")) == TREATMENT_LESSON_ON
    assert (
        treatment_of(_row("unavailable", "wiring_off", "eng.1"))
        == TREATMENT_LESSON_OFF
    )
    assert treatment_of({"subject_id": "x"}) == TREATMENT_PRE_WIRING


# -- 4. CLI scaffolding ------------------------------------------------------


def test_cli_zero_ledgers_clean_zero_report(tmp_path, capsys):
    rc = segments_main(["--runs-dir", str(tmp_path / "runs")])
    assert rc == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema"] == RETRO_SEGMENTS_SCHEMA
    assert report["provenance"]["records_total"] == 0
    assert report["dimensions"]["treatment"][TREATMENT_LESSON_ON][
        "evaluation"
    ] == "not_evaluated_n0"


def test_cli_scans_run_ledgers_and_writes_output(tmp_path, capsys):
    runs = tmp_path / "runs"
    for run_id, row in (
        ("run-1", _row("ok", None, "eng.1", subject="a")),
        ("run-2", _row("unavailable", "wiring_off", "ger.1", subject="b")),
        ("run-2", {"subject_id": "legacy"}),  # pre-#270 row
    ):
        ledger = runs / run_id / "delegations.jsonl"
        ledger.parent.mkdir(parents=True, exist_ok=True)
        with ledger.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    out = tmp_path / "report.json"
    rc = segments_main(
        ["--runs-dir", str(runs), "--output", str(out)]
    )
    assert rc == 0
    capsys.readouterr()
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["provenance"]["records_total"] == 3
    assert report["provenance"]["treatment_counts"] == {
        TREATMENT_LESSON_ON: 1,
        TREATMENT_LESSON_OFF: 1,
        TREATMENT_PRE_WIRING: 1,
    }


@pytest.mark.parametrize(
    "provider_factory",
    [lambda: None, lambda: _ok_wiring()],
)
def test_ledger_rows_roundtrip_through_report(tmp_path, provider_factory):
    """End-to-end: a real delegation's ledger rows feed the report
    directly (records-as-dicts path used by the CLI)."""
    _delegate(tmp_path, provider=provider_factory)
    rows = [
        json.loads(line)
        for line in (
            default_ledger_path(tmp_path / "runs", "run-1")
            .read_text(encoding="utf-8")
            .splitlines()
        )
        if line.strip()
    ]
    report = build_segmented_retro_report(rows)
    assert report["provenance"]["records_total"] == len(rows)
    assert report["provenance"]["treatment_counts"][TREATMENT_PRE_WIRING] == 0


# -- 5. PR #283 review fixes -------------------------------------------------


def _valid_v1_research_payload(market_id: str) -> dict[str, object]:
    return {
        "market_id": market_id,
        "researched_at": "2027-08-26T00:00:00Z",
        "ranking": ["home", "draw", "away"],
        "confidence": "medium",
        "market_consistency": "aligned",
        "evidence": [
            {
                "claim": "home side favored",
                "source_url": "https://example.com/x",
                "source_name": "example",
                "published_at": "2027-08-25T00:00:00Z",
            }
        ],
        "veto_reasons": [],
        "limitations": [],
        "contrary_case": "away side may steal a point",
        "summary": "home favored on form",
    }


def _reconcile_with_spawned_row(
    tmp_path, *, spawned_extra: dict | None
):
    """Simulate a hard crash after the SPAWNED intent row (with the
    given #270 provenance fields) was persisted but before the
    terminal row; reconciliation then completes the task from a
    staged artifact + durable sidecar identity."""
    from datetime import timedelta
    from types import SimpleNamespace

    from trader.delegation import (
        DelegationRecord,
        append_delegation_record,
        research_staging_path,
    )
    from trader.k3_dispatch import (
        _persist_spawn_identity,
        reconcile_terminal_accounting,
        t24_task_id,
    )

    runs_dir = tmp_path / "runs"
    research_dir = tmp_path / "research"
    ledger = default_ledger_path(runs_dir, "run-1")
    append_delegation_record(
        DelegationRecord(
            task_id=t24_task_id("run-1", "epl-alpha-beta"),
            phase="t24_research",
            subject_id="epl-alpha-beta",
            run_id="run-1",
            workflow_id="wf-1",
            requested_model=K3_MODEL_REF,
            effective_model=K3_MODEL_REF,
            status=DelegationStatus.SPAWNED,
            started_at="2027-08-26T00:00:00+00:00",
            **(spawned_extra or {}),
        ),
        ledger,
    )
    staging = research_staging_path(research_dir, "epl-alpha-beta")
    staging.parent.mkdir(parents=True, exist_ok=True)
    staging.write_text(
        json.dumps(_valid_v1_research_payload("market-1")), encoding="utf-8"
    )
    _persist_spawn_identity(
        runs_dir=runs_dir,
        run_id="run-1",
        task_id=t24_task_id("run-1", "epl-alpha-beta"),
        outcome=SimpleNamespace(
            returncode=0,
            effective_model=K3_MODEL_REF,
            fallback_used=False,
            fallback_layer="none",
            fallback_reason=None,
            raw_trace={},
        ),
    )
    record = reconcile_terminal_accounting(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(key="epl-alpha-beta"),
        research_dir=research_dir,
        runs_dir=runs_dir,
        now=datetime(2027, 8, 26, 0, 0, tzinfo=UTC) + timedelta(hours=1),
    )
    rows = parse_ledger(ledger)
    return record, rows


def test_reconcile_terminal_row_inherits_spawned_lesson_provenance(tmp_path):
    """PR #283 review P1 regression: a crash-recovered terminal row
    inherits the dangling SPAWNED row's REAL wiring state — never a
    bare None that treatment_of() would misfile as pre_wiring."""
    record, rows = _reconcile_with_spawned_row(
        tmp_path,
        spawned_extra={
            "lesson_context_status": "unavailable",
            "lesson_context_reason": "wiring_off",
            "lesson_injected_count": 0,
            "lesson_league_canonical": "eng.1",
            "lesson_excluded": {},
        },
    )
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.lesson_context_status == "unavailable"
    assert record.lesson_context_reason == "wiring_off"
    assert record.lesson_league_canonical == "eng.1"
    assert treatment_of(record) == TREATMENT_LESSON_OFF
    for row in rows:
        assert row.lesson_context_status is not None


def test_reconcile_terminal_row_pre270_spawn_falls_back_to_control_group(
    tmp_path,
):
    """PR #283 review P1 regression: a pre-#270 SPAWNED row carries no
    provenance to inherit; the reconciled terminal row — written by
    the current build in the flag-OFF era — falls back to the
    lesson_off control group (unavailable / wiring_off), NEVER None
    (which would be misclassified as pre_wiring)."""
    record, rows = _reconcile_with_spawned_row(tmp_path, spawned_extra=None)
    assert record.status is DelegationStatus.COMPLETED_VALID
    assert record.lesson_context_status == "unavailable"
    assert record.lesson_context_reason == "wiring_off"
    assert treatment_of(record) == TREATMENT_LESSON_OFF
    terminal_rows = [
        r for r in rows if r.status is not DelegationStatus.SPAWNED
    ]
    assert all(
        r.lesson_context_status == "unavailable" for r in terminal_rows
    )


def test_segment_samples_counted_once_per_subject_by_terminal_row():
    """PR #283 review P2 regression: samples are deduplicated per
    SUBJECT (intent + terminal rows count once), and cohort
    attribution follows the TERMINAL row."""

    def _sample():
        return {
            "selected_outcome": "home",
            "outcome": "home",
            "brier_score": "0.10",
            "p_calibrated": {"home": 0.7, "draw": 0.2, "away": 0.1},
            "decision_ts": "2027-08-26T00:00:00+00:00",
        }

    def _ledger_row(subject, ledger_status, lesson_status):
        row = _row(lesson_status, None, "eng.1", subject=subject)
        row["status"] = ledger_status
        return row

    records = [
        # subject a: same-segment double count — intent + terminal
        # both lesson_on → samples counted ONCE
        _ledger_row("a", "SPAWNED", "ok"),
        _ledger_row("a", "COMPLETED_VALID", "ok"),
        # subject b: intent says ok, terminal says wiring_off → the
        # TERMINAL row decides (lesson_off), intent never double-counts
        _ledger_row("b", "SPAWNED", "ok"),
        _ledger_row("b", "COMPLETED_VALID", "unavailable"),
    ]
    samples = {"a": [_sample(), _sample()], "b": [_sample()]}
    report = build_segmented_retro_report(
        records, samples_by_subject=samples
    )
    on = report["dimensions"]["treatment"][TREATMENT_LESSON_ON]
    off = report["dimensions"]["treatment"][TREATMENT_LESSON_OFF]
    # records still count per row (row-level n) — subject b's ok
    # INTENT row counts as a record, but its samples stay with the
    # terminal row's segment (lesson_off)
    assert on["n_records"] == 3
    assert on["n_samples"] == 2  # NOT 4 — deduped to subject a only
    assert off["n_records"] == 1
    assert off["n_samples"] == 1  # subject b attributed by terminal row


def test_flag_off_envelope_bytes_contain_no_lesson_material(tmp_path):
    """PR #283 review P3: direct BYTE-level flag-OFF check — the
    on-disk delegation message contains no lesson bytes at all, and
    is byte-identical to a reference envelope built with
    lesson_context=None (the pre-#270 shape)."""
    from trader.k3_dispatch import build_t24_envelope_v2

    class _CapturingSpawn(_WritingSpawn):
        def __init__(self):
            super().__init__()
            self.raw: bytes = b""

        def __call__(self, task_id, message_path, timeout_seconds=None, *,
                     model_override=None, attempt=1, dispatch_id=None):
            self.raw = Path(message_path).read_bytes()
            return super().__call__(
                task_id,
                message_path,
                timeout_seconds=timeout_seconds,
                model_override=model_override,
                attempt=attempt,
                dispatch_id=dispatch_id,
            )

    fixed_now = datetime(2027, 8, 26, 1, 0, tzinfo=UTC)
    spawn = _CapturingSpawn()
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        research_contract="v2",
        lesson_context_provider=None,
        time_budget_seconds=600,
        now=fixed_now,
        spawn=spawn,
    )
    assert record.lesson_context_reason == "wiring_off"
    ledger = parse_ledger(default_ledger_path(tmp_path / "runs", "run-1"))
    spawned_row = next(r for r in ledger if r.dispatch_id)
    _, reference_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=600,
        now=fixed_now,
        dispatch_id=spawned_row.dispatch_id,
        lesson_context=None,
    )
    reference = reference_path.read_bytes()
    # byte-level: no lesson key/material anywhere in the artifact
    assert b"lesson" not in spawn.raw
    assert b"lesson" not in reference
    # byte-identical to the pre-#270 shape: identical EXCEPT the
    # wall-clock ``created_at`` (stamped at write time by the builder
    # regardless of ``now``) — canonical sorted-key byte comparison
    # with that one field masked
    def _payload(raw: bytes) -> dict:
        # message file = opaque header line + JSON payload
        return json.loads(raw.decode("utf-8").split("\n", 1)[1])

    got = _payload(spawn.raw)
    want = _payload(reference)
    got.pop("created_at")
    want.pop("created_at")
    assert set(got) == set(want)
    assert json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True)
