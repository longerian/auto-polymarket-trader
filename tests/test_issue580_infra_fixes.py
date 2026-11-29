"""Issue #580 regression tests (infra ② + ③).

②  v1s-shadow envelope 50KB truncation (issues #576/#580 ②): the
    delegation envelope embedded the FULL saturated PIT snapshot
    inline; past the sessions_spawn task length cap the specialist
    received only a truncated candidate block. Fix = pointer-based
    delivery (path + sha256 + size_bytes; fail-closed verification).

③  ledger_p95 429/timeout poisoning (issues #577/#580 ③): rate-limit
    and timeout terminal rows carry quota-wait wall clock (fake
    401min durations), poisoning ledger_p95 so the budget guard
    judged overload with only 2 candidates. Fix = latency-sample
    exemption for rate-limit/timeout-class terminal rows.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trader.delegation import (
    DelegationRecord,
    DelegationStatus,
    FallbackReason,
    append_delegation_record,
)
from trader.k3_dispatch import (
    build_t24_envelope_v2,
    t24_capacity_estimate,
    t24_delegation_latency_samples,
)
from trader.market_blind import assert_market_blind
from trader.snapshot_pointer import (
    SnapshotPointerError,
    read_snapshot_file,
    write_snapshot_file,
)


# ---------------------------------------------------------------------------
# ② Pointer-based snapshot delivery
# ---------------------------------------------------------------------------

def _candidate():
    from types import SimpleNamespace

    return SimpleNamespace(
        candidate_key="epl-ars-che",
        competition="epl",
        home_team="Arsenal",
        away_team="Chelsea",
        kickoff_utc=datetime(2026, 8, 30, 15, 0, tzinfo=UTC),
        question="Arsenal vs Chelsea: who wins?",
        market_id="m-001",
        rules="90 minute result",
    )


_BIG_SNAPSHOT = {
    "schema": "pit_saturated/1",
    "fixture": "fx-1",
    "as_of": "2026-11-28T18:30:00+00:00",
    "kickoff": "2026-11-29T18:30:00+00:00",
    "home": {
        "name": "Everton",
        "team_id": "everton",
        "elo": 1650.0,
        "standing": {"rank": 11, "Pts": 15},
        "recent": [{"result": "D", "goals_for": 1, "goals_against": 1}] * 5,
    },
    "away": {
        "name": "Liverpool",
        "team_id": "liverpool",
        "elo": 1900.0,
        "standing": {"rank": 1, "Pts": 28},
        "recent": [{"result": "W", "goals_for": 2, "goals_against": 0}] * 5,
    },
    "h2h_last5": [
        {"home_team": "Everton", "goals_for": 0, "goals_against": 2}
    ] * 5,
    "injuries": "unavailable",
    "suspensions": "unavailable",
    "expected_lineups": "unavailable",
    # bulk so the inline shape is demonstrably large (the production
    # request.json measured 17784 characters with the real payload)
    "_bulk": ["x" * 64] * 200,
}


def _wiring(payload):
    import hashlib

    return {
        "status": "ok",
        "regime": "B",
        "input_ref": {
            "type": "football_pit_saturated_v1",
            "fixture_id": payload["fixture"],
            "as_of": payload["as_of"],
            "payload_hash": "sha256:"
            + hashlib.sha256(
                json.dumps(
                    payload, sort_keys=True, ensure_ascii=False
                ).encode("utf-8")
            ).hexdigest(),
        },
        "feature_snapshot": payload,
        "note": "saturated PIT block (test)",
    }


def test_snapshot_pointer_roundtrip_and_tamper(tmp_path: Path) -> None:
    """write → read round-trip; tampered/missing/size-corrupt all refuse."""
    payload = dict(_BIG_SNAPSHOT)
    pointer = write_snapshot_file(payload, tmp_path / "snap.json")

    assert set(pointer) == {"path", "sha256", "size_bytes"}
    blob = Path(pointer["path"]).read_bytes()
    assert len(blob) == pointer["size_bytes"]
    assert read_snapshot_file(pointer) == payload

    # missing file
    Path(pointer["path"]).unlink()
    try:
        read_snapshot_file(pointer)
        raise AssertionError("missing file must fail closed")
    except SnapshotPointerError:
        pass

    # tampered content (sha mismatch)
    pointer = write_snapshot_file(payload, tmp_path / "snap.json")
    Path(pointer["path"]).write_bytes(blob + b"tampered")
    try:
        read_snapshot_file(pointer)
        raise AssertionError("sha mismatch must fail closed")
    except SnapshotPointerError:
        pass

    # wrong declared size
    pointer["size_bytes"] = pointer["size_bytes"] + 1
    try:
        read_snapshot_file(pointer)
        raise AssertionError("size mismatch must fail closed")
    except SnapshotPointerError:
        pass

    # malformed pointer block
    for bad in (None, {}, {"path": "x"}):
        try:
            read_snapshot_file(bad)
            raise AssertionError("malformed pointer must fail closed")
        except SnapshotPointerError:
            pass


def test_v2_arm_envelope_carries_pointer_not_inline(tmp_path: Path) -> None:
    """arm + snapshot → pointer envelope, no inline payload, market-blind."""
    wiring = _wiring(_BIG_SNAPSHOT)
    snapshot_file = tmp_path / "snap.json"
    pointer = write_snapshot_file(
        wiring["feature_snapshot"], snapshot_file
    )

    _, msg_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        feature_snapshot=wiring,
        experiment_arm="v1s-shadow",
        snapshot_pointer=pointer,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    # pointer mode: no inline payload, verified pointer instead
    assert envelope["feature_snapshot"] is None
    assert envelope["feature_snapshot_pointer"]["path"] == str(
        snapshot_file.resolve()
    )
    resolved = read_snapshot_file(
        envelope["feature_snapshot_pointer"]
    )
    assert resolved == wiring["feature_snapshot"]
    # the honesty note now embeds the fail-closed pointer contract
    assert "sha256" in envelope["feature_snapshot_note"]
    # input_ref identity semantics unchanged
    assert (
        envelope["input_refs"][0]["type"] == "football_pit_saturated_v1"
    )
    # market-blind contract still enforced on the whole envelope
    assert_market_blind(envelope)


def test_v2_live_envelope_without_arm_stays_inline(tmp_path: Path) -> None:
    """arm=None (live v1.1.1) keeps the historical inline shape."""
    wiring = _wiring(_BIG_SNAPSHOT)
    _, msg_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        time_budget_seconds=300,
        feature_snapshot=wiring,
    )
    envelope = json.loads(
        msg_path.read_text(encoding="utf-8").split("\n", 1)[1]
    )
    assert envelope["feature_snapshot"] == wiring["feature_snapshot"]
    assert "feature_snapshot_pointer" not in envelope


def test_v2_envelope_pointer_mode_shrinks_message(tmp_path: Path) -> None:
    """The pointer envelope is dramatically smaller than inline mode."""
    wiring = _wiring(_BIG_SNAPSHOT)

    _, inline_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research-inline",
        time_budget_seconds=300,
        feature_snapshot=wiring,
        experiment_arm="v1s-shadow",
    )
    pointer = write_snapshot_file(
        wiring["feature_snapshot"], tmp_path / "snap.json"
    )
    _, pointer_path = build_t24_envelope_v2(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research-pointer",
        time_budget_seconds=300,
        feature_snapshot=wiring,
        experiment_arm="v1s-shadow",
        snapshot_pointer=pointer,
    )
    inline_size = inline_path.stat().st_size
    pointer_size = pointer_path.stat().st_size
    payload_indented = len(
        json.dumps(_BIG_SNAPSHOT, indent=2, sort_keys=True)
    )
    # pointer mode removes the payload from the message text: the
    # inline envelope contains the whole indented payload (plus the
    # rest of the contract) while the pointer envelope replaces it
    # with ~200 bytes of path+sha+size — the production payload
    # measured 17784 characters of the 50KB-capped task text.
    assert inline_size > payload_indented
    assert pointer_size < inline_size - payload_indented * 0.8
    assert inline_size - pointer_size > payload_indented * 0.8


def test_v1s_delegation_uses_pointer_for_arm(tmp_path: Path) -> None:
    """Full delegate lifecycle: arm+v2 dispatches a pointer envelope."""
    import sys

    tests_dir = Path(__file__).resolve().parent
    if str(tests_dir) not in sys.path:
        sys.path.insert(0, str(tests_dir))
    from conftest import _WritingSpawn  # noqa: E402

    from trader.k3_dispatch import delegate_t24_candidate  # noqa: E402

    spawn = _WritingSpawn()
    record = delegate_t24_candidate(
        run_id="run-1",
        workflow_id="wf-1",
        candidate=_candidate(),
        research_dir=tmp_path / "research",
        runs_dir=tmp_path / "runs",
        spawn=spawn,
        research_contract="v2",
        feature_snapshot_provider=lambda: _wiring(_BIG_SNAPSHOT),
        experiment_arm="v1s-shadow",
        model_ref="kimi/kimi-for-coding",
    )
    assert record.status.value == "completed_valid", record.error_class
    envelope = spawn.messages[0]
    assert envelope["feature_snapshot"] is None
    pointer = envelope["feature_snapshot_pointer"]
    assert read_snapshot_file(pointer) == _BIG_SNAPSHOT
    # the snapshot file lives next to the staging artifact
    assert (
        Path(pointer["path"]).parent
        == (tmp_path / "research" / ".staging").resolve()
    )


def test_v1s_snapshot_pairs_resolves_pointer(tmp_path: Path) -> None:
    """The distiller feed resolves pointer envelopes fail-closed."""
    from trader.lessons.v1s_snapshot_pairs import (
        load_v1s_feature_cases,
    )

    runs = tmp_path / "runs" / "run-1" / "research-v1s-shadow" / ".staging"
    runs.mkdir(parents=True)
    snapshot = dict(_BIG_SNAPSHOT)
    wiring = _wiring(snapshot)
    pointer = write_snapshot_file(
        snapshot, runs / "m001.feature-snapshot.json"
    )
    payload_inline = wiring.copy()
    payload_inline["feature_snapshot"] = None
    envelope = {
        **payload_inline,
        "feature_snapshot_pointer": pointer,
        "input_refs": [wiring["input_ref"]],
        "feature_snapshot_status": "ok",
    }
    (runs / "m001.v2.envelope.0123456789abcdef.attempt-1.json").write_text(
        "PREAMBLE LINE\n" + json.dumps(envelope), encoding="utf-8"
    )
    sample = {
        "schema": "v1s_sample/1",
        "arm": "v1s-shadow",
        "candidate_key": "m001",
        "market_id": "5590007",
        "saturation_status": "ok",
        "status": "completed_valid",
    }
    (tmp_path / "runs" / "run-1" / "v1s-samples.jsonl").write_text(
        json.dumps(sample) + "\n", encoding="utf-8"
    )
    import sqlite3

    trader_db = tmp_path / "trader.db"
    conn = sqlite3.connect(trader_db)
    conn.execute(
        """CREATE TABLE market_resolutions (
               market_id TEXT PRIMARY KEY, winning_outcome TEXT)"""
    )
    conn.execute(
        "INSERT INTO market_resolutions VALUES ('5590007', 'home')"
    )
    conn.commit()
    conn.close()

    cases = load_v1s_feature_cases(tmp_path / "runs", trader_db)
    assert len(cases) == 1
    case = cases[0]
    assert case.fixture_id == "fx-1"
    assert case.features["home"]["elo"] == snapshot["home"]["elo"]
    assert case.features["elo_gap"] == (
        snapshot["home"]["elo"] - snapshot["away"]["elo"]
    )
    assert case.snapshot_payload_hash == wiring["input_ref"]["payload_hash"]

    # tampered snapshot file → fail-closed skip (never fabricated)
    Path(pointer["path"]).write_text("tampered", encoding="utf-8")
    assert load_v1s_feature_cases(tmp_path / "runs", trader_db) == []


# ---------------------------------------------------------------------------
# ③ ledger_p95 rate-limit/timeout exemption
# ---------------------------------------------------------------------------

BASE = datetime(2026, 11, 28, 20, 0, tzinfo=UTC)


def _ledger(tmp_path: Path, *, run: str = "run1") -> Path:
    runs_dir = tmp_path / "runs"
    ledger = runs_dir / run / "delegations.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    return ledger


def _append(
    ledger: Path,
    *,
    key: str,
    status: DelegationStatus,
    run: str = "run1",
    duration: float,
    error_class: str | None = None,
    fallback_reason: FallbackReason | None = None,
    validation_result: str | None = None,
) -> None:
    append_delegation_record(
        DelegationRecord(
            task_id=f"{run}-t24-{key}",
            phase="t24_research",
            subject_id=key,
            run_id=run,
            status=DelegationStatus.SPAWNED,
            dispatch_id=f"d-{key}",
            attempt=1,
            requested_model="kimi/kimi-for-coding",
            effective_model="kimi/kimi-for-coding",
            started_at=BASE.isoformat(),
        ),
        ledger,
    )
    append_delegation_record(
        DelegationRecord(
            task_id=f"{run}-t24-{key}",
            phase="t24_research",
            subject_id=key,
            run_id=run,
            status=status,
            dispatch_id=f"d-{key}",
            attempt=1,
            requested_model="kimi/kimi-for-coding",
            effective_model="kimi/kimi-for-coding",
            started_at=BASE.isoformat(),
            finished_at=(
                BASE + timedelta(seconds=duration)
            ).isoformat(),
            error_class=error_class,
            fallback_reason=fallback_reason,
            validation_result=validation_result,
        ),
        ledger,
    )


def test_rate_limit_and_timeout_rows_excluded_from_p95(tmp_path: Path):
    """429/timeout terminal rows must not poison the latency history.

    Reproduces the 2026-11-28 incident shape: two ordinary samples plus
    a 401-minute (429 quota-wait) timeout row and a rate_limit
    failed_provider row; p95 must reflect ONLY the ordinary samples.
    """
    ledger = _ledger(tmp_path)
    _append(
        ledger,
        key="ok1",
        status=DelegationStatus.COMPLETED_VALID,
        duration=180.0,
        validation_result="valid",
    )
    _append(
        ledger,
        key="ok2",
        status=DelegationStatus.COMPLETED_VALID,
        duration=240.0,
        validation_result="valid",
    )
    # the poison: 401-minute 429 timeout (observed production shape)
    _append(
        ledger,
        key="rl1",
        status=DelegationStatus.TIMED_OUT,
        duration=401 * 60.0,
        error_class="spawn_timeout",
    )
    # a rate-limit terminal row (fallback_reason bucket)
    _append(
        ledger,
        key="rl2",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=3600.0 * 3,
        error_class="spawn_nonzero",
        fallback_reason=FallbackReason.RATE_LIMIT,
    )

    samples = t24_delegation_latency_samples(tmp_path / "runs", "run1")
    assert samples == [180.0, 240.0]

    per_delegation, source = t24_capacity_estimate(
        tmp_path / "runs", "run1"
    )
    assert source == "ledger_p95"
    # nearest-rank p95 of the two clean samples → max (240s), NOT
    # 24060s/14400s quota-wait wall clock
    assert per_delegation == 240.0


def test_all_poison_rows_excluded_still_falls_back_to_default(
    tmp_path: Path,
):
    """When every sample is rate-limit/timeout class the ledger p95
    yields no samples → conservative default estimate, never the
    poisoned duration."""
    from trader.k3_dispatch import DEFAULT_T24_DELEGATION_SECONDS

    ledger = _ledger(tmp_path)
    _append(
        ledger,
        key="rl1",
        status=DelegationStatus.TIMED_OUT,
        duration=401 * 60.0,
        error_class="spawn_timeout",
        fallback_reason=FallbackReason.TIMEOUT,
    )
    _append(
        ledger,
        key="rl2",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=18000.0,
        error_class="spawn_rate_limited_429",
    )

    assert t24_delegation_latency_samples(tmp_path / "runs", "run1") == []
    per_delegation, source = t24_capacity_estimate(
        tmp_path / "runs", "run1"
    )
    assert source == "default"
    assert per_delegation == DEFAULT_T24_DELEGATION_SECONDS


def test_normal_failure_and_reconciled_exemptions_unchanged(
    tmp_path: Path,
):
    """Ordinary completed rows still count; the pre-existing #532
    reconciled_* exemption and plain non-limiter failures keep their
    historical behavior."""
    ledger = _ledger(tmp_path)
    _append(
        ledger,
        key="ok1",
        status=DelegationStatus.COMPLETED_VALID,
        duration=100.0,
        validation_result="valid",
    )
    # a plain provider failure (no limiter/timeout markers) is REAL
    # wall-clock work and still counts (historical behavior)
    _append(
        ledger,
        key="fail1",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=200.0,
        error_class="spawn_nonzero",
        fallback_reason=FallbackReason.PROVIDER,
    )
    # #532 exemption preserved
    _append(
        ledger,
        key="rec1",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=24061.0,
        error_class="reconciled_schema_invalid",
    )

    samples = t24_delegation_latency_samples(tmp_path / "runs", "run1")
    assert samples == [100.0, 200.0]


# ---------------------------------------------------------------------------
# PR #582 review follow-ups
# ---------------------------------------------------------------------------

def test_write_snapshot_file_refuses_market_blind_leak(tmp_path):
    """PR #582 review P1-1: pointer mode cannot bypass market blindness.

    A snapshot payload carrying a forbidden market key (price/mid/…)
    must be refused by write_snapshot_file itself — the envelope only
    carries the pointer afterwards, so this is the last defense line.
    """
    from trader.market_blind import MarketBlindnessViolation

    bad = dict(_BIG_SNAPSHOT)
    bad["mid"] = 0.55
    try:
        write_snapshot_file(bad, tmp_path / "leak.json")
        raise AssertionError("market-blind leak must fail closed")
    except MarketBlindnessViolation:
        pass
    # fail-closed: nothing was persisted (no file, no .tmp residue)
    assert not (tmp_path / "leak.json").exists()
    assert not (tmp_path / "leak.json.tmp").exists()

    bad2 = dict(_BIG_SNAPSHOT)
    bad2["standing"] = {"rank": 1, "Pts": 28, "price": 2.5}
    try:
        write_snapshot_file(bad2, tmp_path / "leak2.json")
        raise AssertionError("nested market-blind leak must fail closed")
    except MarketBlindnessViolation:
        pass

    # clean payload still round-trips (guard is not over-broad)
    pointer = write_snapshot_file(_BIG_SNAPSHOT, tmp_path / "ok.json")
    assert read_snapshot_file(pointer) == _BIG_SNAPSHOT


def test_sha256_check_falsified_same_length_tamper(tmp_path):
    """PR #582 review P2-1: sha check works with NO size difference.

    A permutation like {"a":1,"b":2} -> {"b":1,"a":2} has identical
    byte length (canonical bytes differ) — the sha check must catch
    it independently of the size check.
    """
    import hashlib

    payload = {"a": 1, "b": 2, "schema": "x/1"}
    pointer = write_snapshot_file(payload, tmp_path / "same.json")
    blob = Path(pointer["path"]).read_bytes()
    tampered = b'{"a": 2, "b": 1, "schema": "x/1"}'
    assert len(tampered) == len(blob)  # same byte length: size check blind
    assert hashlib.sha256(tampered).hexdigest() != pointer["sha256"]
    Path(pointer["path"]).write_bytes(tampered)
    try:
        read_snapshot_file(pointer)
        raise AssertionError("sha-only mismatch must fail closed")
    except SnapshotPointerError:
        pass


def test_read_snapshot_pointer_containment(tmp_path):
    """PR #582 review P2-3: out-of-root and symlink pointers refused."""
    staging = tmp_path / "runs" / "r1" / ".staging"
    staging.mkdir(parents=True)
    pointer = write_snapshot_file({"schema": "x/1"}, staging / "ok.json")
    # inside root resolves fine
    assert read_snapshot_file(pointer, allowed_root=staging) == {
        "schema": "x/1"
    }
    # path outside the allowed root refused even when intact
    try:
        read_snapshot_file(pointer, allowed_root=tmp_path / "other")
        raise AssertionError("out-of-root pointer must fail closed")
    except SnapshotPointerError:
        pass
    # symlink final component refused even inside the root
    link = staging / "link.json"
    link.symlink_to(staging / "ok.json")
    sym_pointer = {**pointer, "path": str(link)}
    try:
        read_snapshot_file(sym_pointer, allowed_root=staging)
        raise AssertionError("symlink pointer must fail closed")
    except SnapshotPointerError:
        pass


def test_p95_quota_fallback_reason_exempt(tmp_path):
    """PR #582 review P2-2: QUOTA-bucket rows must be exempt like
    rate_limit/timeout (classify_provider_failure buckets a 429 whose
    text mentions quota into QUOTA before the 429 branch ever runs).
    """
    ledger = _ledger(tmp_path)
    _append(
        ledger,
        key="ok1",
        status=DelegationStatus.COMPLETED_VALID,
        duration=180.0,
        validation_result="valid",
    )
    # quota-wait wall clock in the QUOTA bucket, no rate-limit text
    _append(
        ledger,
        key="q1",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=401 * 60.0,
        error_class="spawn_nonzero",
        fallback_reason=FallbackReason.QUOTA,
    )
    samples = t24_delegation_latency_samples(tmp_path / "runs", "run1")
    assert samples == [180.0]


def test_p95_exemption_clauses_individually_falsifiable(tmp_path):
    """PR #582 review P3-1: each exemption clause independently blocks
    a poison row (rate_limit text / 429 text / quota bucket / plain
    timeout bucket), and a rate-limit-clean row still counts.
    """
    # clause: error_class mentioning rate_limit
    ledger = _ledger(tmp_path, run="c1")
    _append(
        ledger,
        key="ok",
        run="c1",
        status=DelegationStatus.COMPLETED_VALID,
        duration=100.0,
        validation_result="valid",
    )
    _append(
        ledger,
        key="rl_ec",
        run="c1",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=99999.0,
        error_class="provider_rate_limit_hit",
    )
    assert t24_delegation_latency_samples(tmp_path / "runs", "c1") == [
        100.0
    ]

    # clause: error_class mentioning 429
    ledger = _ledger(tmp_path, run="c2")
    _append(
        ledger,
        key="ok",
        run="c2",
        status=DelegationStatus.COMPLETED_VALID,
        duration=100.0,
        validation_result="valid",
    )
    _append(
        ledger,
        key="e429",
        run="c2",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=99999.0,
        error_class="http_429",
    )
    assert t24_delegation_latency_samples(tmp_path / "runs", "c2") == [
        100.0
    ]

    # clause: fallback_reason rate_limit bucket alone (no ec marker)
    ledger = _ledger(tmp_path, run="c3")
    _append(
        ledger,
        key="ok",
        run="c3",
        status=DelegationStatus.COMPLETED_VALID,
        duration=100.0,
        validation_result="valid",
    )
    _append(
        ledger,
        key="fr_rl",
        run="c3",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=99999.0,
        error_class="spawn_nonzero",
        fallback_reason=FallbackReason.RATE_LIMIT,
    )
    assert t24_delegation_latency_samples(tmp_path / "runs", "c3") == [
        100.0
    ]

    # clause: fallback_reason timeout bucket alone
    ledger = _ledger(tmp_path, run="c4")
    _append(
        ledger,
        key="ok",
        run="c4",
        status=DelegationStatus.COMPLETED_VALID,
        duration=100.0,
        validation_result="valid",
    )
    _append(
        ledger,
        key="fr_to",
        run="c4",
        status=DelegationStatus.FAILED_PROVIDER,
        duration=99999.0,
        error_class="spawn_nonzero",
        fallback_reason=FallbackReason.TIMEOUT,
    )
    assert t24_delegation_latency_samples(tmp_path / "runs", "c4") == [
        100.0
    ]


def test_pointer_payload_hash_invariant(tmp_path):
    """PR #582 review P3-3: pointer.sha256 equals the canonical payload
    hash (input_ref.payload_hash, sha256: prefixed) — one snapshot,
    one identity, enforced on the read side.
    """
    wiring = _wiring(_BIG_SNAPSHOT)
    pointer = write_snapshot_file(
        wiring["feature_snapshot"], tmp_path / "snap.json"
    )
    # write side: the pointer block's sha agrees with input_ref hash
    assert (
        "sha256:" + pointer["sha256"]
        == wiring["input_ref"]["payload_hash"]
    )
    # read side invariant: recomputing the canonical hash over the
    # resolved payload reproduces the pointer sha (documented as the
    # canonical identity check for pointer-mode envelopes)
    import hashlib

    payload = read_snapshot_file(pointer)
    recomputed = hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest()
    assert recomputed == pointer["sha256"]
