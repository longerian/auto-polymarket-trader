"""P3 (issue #556 modules 4+5): experiments/eval/lessons read-only endpoints.

Fixture pattern mirrors the P1/P2 tests: a system dashboard database plus a
tmp data tree holding hand-written evolution/eval/lesson-registry samples.
"""

import http.client
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

from trader.dashboard_server import create_dashboard_server
from trader.storage import Storage

NOW = datetime(2026, 7, 19, 8, 0, tzinfo=UTC)


def _database(tmp_path: Path) -> Path:
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    storage.close()
    return path


def _system_database(tmp_path: Path) -> Path:
    # Same minimal system database the P2 tests rely on: empty schema is
    # enough for the /api/experiments, /api/eval, /api/lessons endpoints.
    return _database(tmp_path)


@contextmanager
def _running(db_path: Path) -> Iterator[object]:
    server = create_dashboard_server(db_path)
    server.dashboard_clock = lambda: NOW
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _request(server, method: str, path: str):
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_address[1], timeout=2
    )
    connection.request(method, path)
    response = connection.getresponse()
    body = response.read().decode("utf-8")
    headers = dict(response.getheaders())
    connection.close()
    return response.status, headers, body


@pytest.fixture
def evolution_data_root(tmp_path: Path) -> Path:
    data_root = tmp_path / "data"
    tracker_dir = data_root / "evolution" / "experiments" / "tracker"
    receipts_dir = data_root / "evolution" / "receipts"
    proposals_dir = data_root / "evolution" / "proposals"
    eval_dir = data_root / "eval-reports"
    registry_dir = data_root / "lesson-registry"
    for directory in (
        tracker_dir,
        receipts_dir,
        proposals_dir,
        eval_dir,
        registry_dir,
    ):
        directory.mkdir(parents=True)

    # Real-shape fixtures (P1 fix): receipts carry the full 64-char sha256
    # fingerprint and trackers mirror it in 'proposal_fingerprint'.
    (tracker_dir / "exp-aaa111.json").write_text(
        json.dumps(
            {
                "experiment_id": "exp-aaa111",
                "proposal_id": "evo-test-001",
                "proposal_fingerprint": (
                    "aaa111" + "0123456789abcdef" * 3 + "5a" * 2
                ),
                "base_version": "1.1.1",
                "created_at": "2026-09-12T14:04:26Z",
                "hypothesis": "raise minimum entry probability to 0.45",
                "falsification": "reject if hit rate regresses",
            }
        ),
        encoding="utf-8",
    )
    (tracker_dir / "exp-bbb222.json").write_text(
        json.dumps(
            {
                "experiment_id": "exp-bbb222",
                "proposal_id": "evo-test-002",
                "proposal_fingerprint": (
                    "bbb222" + "0123456789abcdef" * 3 + "5b" * 2
                ),
                "base_version": "1.1.1",
                "created_at": "2026-10-01T13:08:02Z",
                "closed_at": "2026-11-04T01:30:00Z",
                "hypothesis": "raise minimum_top_gap to 0.12",
                "conclusion": "RETIRED_BY_USER: inert parameter",
            }
        ),
        encoding="utf-8",
    )
    (receipts_dir / "aaa111_receipt.json").write_text(
        json.dumps(
            {
                "fingerprint": "aaa111" + "0123456789abcdef" * 3 + "5a" * 2,
                "proposal_id": "evo-test-001",
                "created_at": "2026-09-12T14:04:26Z",
                "status": "active_shadow",
                "base_strategy": {"version": "1.1.1"},
                "shadow_strategy": {"version": "1.2.0"},
                "parameter_diff": {
                    "minimum_top_probability": {"from": "0.42", "to": "0.45"}
                },
                "resolved_parameters": {"minimum_top_probability": "0.45"},
            }
        ),
        encoding="utf-8",
    )
    (receipts_dir / "bbb222_receipt.json").write_text(
        json.dumps(
            {
                "fingerprint": "bbb222" + "0123456789abcdef" * 3 + "5b" * 2,
                "proposal_id": "evo-test-002",
                "created_at": "2026-10-01T13:08:02Z",
                "status": "retired",
                "base_strategy": {"version": "1.1.1"},
                "shadow_strategy": {"version": "1.3.0"},
                "parameter_diff": {"minimum_top_gap": {"from": "0.10", "to": "0.12"}},
                "resolved_parameters": {},
            }
        ),
        encoding="utf-8",
    )
    (proposals_dir / "evo-test-001.json").write_text(
        json.dumps(
            {
                "proposal_id": "evo-test-001",
                "created_at": "2026-09-12T14:04:26Z",
                "status": "accepted",
                "title": "raise entry probability floor",
            }
        ),
        encoding="utf-8",
    )

    (eval_dir / "baseline-1.1.1.json").write_text(
        json.dumps(
            {
                "passed": True,
                "pass_rate": 1.0,
                "cases": [
                    {"case_id": "c-1", "category": "production", "passed": True},
                    {"case_id": "c-2", "category": "production", "passed": True},
                ],
            }
        ),
        encoding="utf-8",
    )
    (eval_dir / "production-latest.json").write_text(
        json.dumps(
            {
                "passed": False,
                "pass_rate": 0.5,
                "cases": [
                    {"case_id": "ok-case", "category": "production", "passed": True},
                    {
                        "case_id": "fail-case",
                        "category": "production",
                        "passed": False,
                        "checks": [
                            {
                                "name": "fact:execution.failed",
                                "passed": False,
                                "required": True,
                                "message": "actual=2; expected={'eq': 0}",
                            }
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    (registry_dir / "lessons.json").write_text(
        json.dumps(
            {
                "lessons": [
                    {
                        "lesson_id": "L001",
                        "statement": "K league draw rate is high",
                        "lesson_type": "rate_comparison",
                        "origin": "lessons-learned.md",
                        "created_at": "2026-09-13T13:03:27Z",
                        "expired": False,
                        "freshness_status": "stale",
                        "hypothesis_fingerprint": "sha256:abc",
                        "inconclusive_attempt_streak": 3,
                        "usable_as_evolution_evidence": False,
                        "hypothesis": {
                            "metric": "draw_rate",
                            "direction": "greater",
                            "min_effect": 0.03,
                            "n_min": 30,
                            "population": {
                                "league": "kor.1",
                                "peer_leagues": ["eng.1", "ger.1"],
                            },
                            "revalidate_every_days": 365,
                        },
                        "last_validation": {
                            "gate": "INCONCLUSIVE",
                            "completed_at": "2026-10-04T13:06:10Z",
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (registry_dir / "lesson-events.jsonl").write_text(
        json.dumps({"event_id": 1, "event_type": "lesson_created"})
        + "\n"
        + json.dumps({"event_id": 2, "event_type": "lesson_created"})
        + "\n",
        encoding="utf-8",
    )
    validations_dir = registry_dir / "validations" / "L001"
    validations_dir.mkdir(parents=True)
    (validations_dir / "v1.json").write_text(
        json.dumps(
            {
                "lesson_id": "L001",
                "gate": "INCONCLUSIVE",
                "completed_at": "2026-10-04T13:06:10Z",
                "batch_id": "batch-1",
            }
        ),
        encoding="utf-8",
    )
    return data_root


def test_experiments_page_lifecycle(evolution_data_root, tmp_path):
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        status, _, body = _request(server, "GET", "/api/experiments")
    data = json.loads(body)
    assert status == 200
    rows = {row["experiment_id"]: row for row in data["experiments"]}
    assert set(rows) == {"exp-aaa111", "exp-bbb222"}
    assert rows["exp-aaa111"]["status"] == "active_shadow"
    assert rows["exp-aaa111"]["shadow_version"] == "1.2.0"
    assert (
        rows["exp-aaa111"]["parameter_diff"]["minimum_top_probability"]["to"]
        == "0.45"
    )
    assert rows["exp-bbb222"]["status"] == "retired"
    assert "RETIRED_BY_USER" in rows["exp-bbb222"]["conclusion"]
    # newest first
    assert data["experiments"][0]["experiment_id"] == "exp-bbb222"
    assert data["proposals"][0]["proposal_id"] == "evo-test-001"


def test_eval_page_aggregates_and_failed_cases(evolution_data_root, tmp_path):
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        status, _, body = _request(server, "GET", "/api/eval")
    data = json.loads(body)
    assert status == 200
    cards = {card["report_id"]: card for card in data["reports"]}
    assert cards["baseline-1.1.1"]["pass_rate"] == 1.0
    assert cards["baseline-1.1.1"]["passed"] is True
    assert cards["production-latest"]["failed_case_count"] == 1
    assert data["production_report_id"] == "production-latest"
    failed = data["production_failed_cases"]
    assert len(failed) == 1
    assert failed[0]["case_id"] == "fail-case"
    assert "execution.failed" in failed[0]["reason"]


def test_lessons_page_hypothesis_and_snapshot(evolution_data_root, tmp_path):
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        status, _, body = _request(server, "GET", "/api/lessons")
    data = json.loads(body)
    assert status == 200
    assert data["total"] == 1
    lesson = data["lessons"][0]
    assert lesson["lesson_id"] == "L001"
    assert lesson["hypothesis"]["metric"] == "draw_rate"
    assert lesson["hypothesis"]["n_min"] == 30
    assert lesson["last_validation_gate"] == "INCONCLUSIVE"
    assert lesson["fingerprint"] == "sha256:abc"
    assert data["event_count"] == 2
    assert data["validations"][0]["lesson_id"] == "L001"
    # config.toml snapshot comes from the repo checkout (read-only)
    assert data["snapshot_source"] in {"config.toml", "unavailable"}
    if data["snapshot_source"] == "config.toml":
        assert "per_match_fraction" in data["parameter_snapshot"]


def test_experiments_missing_data_reports_gap(tmp_path):
    db_path = _system_database(tmp_path)
    empty_root = tmp_path / "empty"
    empty_root.mkdir()
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = empty_root
        status, _, body = _request(server, "GET", "/api/experiments")
        status_eval, _, body_eval = _request(server, "GET", "/api/eval")
        status_lessons, _, body_lessons = _request(server, "GET", "/api/lessons")
    data = json.loads(body)
    assert status == 200
    assert data["experiments"] == []
    assert data["skipped_sources"]
    eval_data = json.loads(body_eval)
    assert status_eval == 200
    assert eval_data["reports"] == []
    assert eval_data["skipped_sources"]
    lessons_data = json.loads(body_lessons)
    assert status_lessons == 200
    assert lessons_data["lessons"] == []


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH"])
def test_new_endpoints_still_get_only(evolution_data_root, tmp_path, method):
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        for endpoint in ("/api/experiments", "/api/eval", "/api/lessons"):
            status, _, body = _request(server, method, endpoint)
            assert status == 405
            assert json.loads(body)["error"] == "method_not_allowed"


def test_legacy_short_fingerprint_fallback(tmp_path):
    """P1 regression: a tracker without proposal_fingerprint still matches a
    legacy receipt whose fingerprint is only the 16-char short hash."""
    db_path = _system_database(tmp_path)
    data_root = tmp_path / "legacy"
    tracker_dir = data_root / "evolution" / "experiments" / "tracker"
    receipts_dir = data_root / "evolution" / "receipts"
    tracker_dir.mkdir(parents=True)
    receipts_dir.mkdir(parents=True)
    (tracker_dir / "exp-abc123.json").write_text(
        json.dumps(
            {
                "experiment_id": "exp-abc123",
                "created_at": "2026-09-12T14:04:26Z",
                "hypothesis": "legacy short-hash fixture",
            }
        ),
        encoding="utf-8",
    )
    (receipts_dir / "abc123.json").write_text(
        json.dumps(
            {
                "fingerprint": "abc123",
                "status": "active_shadow",
                "base_strategy": {"version": "1.1.1"},
                "shadow_strategy": {"version": "1.2.0"},
                "parameter_diff": {"minimum_top_gap": {"from": "0.10", "to": "0.12"}},
            }
        ),
        encoding="utf-8",
    )
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = data_root
        status, _, body = _request(server, "GET", "/api/experiments")
    data = json.loads(body)
    assert status == 200
    assert data["skipped_sources"] == []
    row = data["experiments"][0]
    assert row["status"] == "active_shadow"
    assert row["shadow_version"] == "1.2.0"
    assert row["parameter_diff"]["minimum_top_gap"]["to"] == "0.12"


def test_retired_tracker_overrides_active_receipt(tmp_path):
    """P1 semantics: tracker closed_at (retired) wins over a receipt that
    still says 'active_shadow' — receipts never flip their status back."""
    db_path = _system_database(tmp_path)
    data_root = tmp_path / "retired"
    tracker_dir = data_root / "evolution" / "experiments" / "tracker"
    receipts_dir = data_root / "evolution" / "receipts"
    tracker_dir.mkdir(parents=True)
    receipts_dir.mkdir(parents=True)
    (tracker_dir / "exp-c1.json").write_text(
        json.dumps(
            {
                "experiment_id": "exp-c1",
                "proposal_fingerprint": "c1" * 32,
                "created_at": "2026-10-01T13:08:02Z",
                "closed_at": "2026-11-04T01:30:00Z",
                "conclusion": "RETIRED_BY_USER",
            }
        ),
        encoding="utf-8",
    )
    (receipts_dir / "c1.json").write_text(
        json.dumps(
            {
                "fingerprint": "c1" * 32,
                "status": "active_shadow",
                "base_strategy": {"version": "1.1.1"},
            }
        ),
        encoding="utf-8",
    )
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = data_root
        status, _, body = _request(server, "GET", "/api/experiments")
    data = json.loads(body)
    assert status == 200
    assert data["experiments"][0]["status"] == "retired"


def test_parameter_snapshot_includes_live_strategy_keys(tmp_path):
    """P2 regression: the 8 strategy-parameter keys come from the
    [[strategies]] entry with lifecycle == 'live'."""
    from trader.dashboard_evolution import load_parameter_snapshot

    config = """
[risk]
per_match_fraction = "0.008"

[trading]
paper_trading = true
active_strategy_key = "football_1x2_bounded_loss"

[[strategies]]
key = "football_1x2_bounded_loss"
version = "1.1.1"
lifecycle = "live"
[strategies.parameters]
max_loss_fraction = "0.20"
minimum_top_probability = "0.42"
minimum_top_gap = "0.10"
strong_top_probability = "0.55"
strong_top_gap = "0.15"
standard_risk_multiplier = "0.50"
strong_risk_multiplier = "1.00"
minimum_evidence_sources = "2"

[[strategies]]
key = "football_1x2_bounded_loss"
version = "1.2.0"
lifecycle = "retired"
[retired_params]
minimum_top_probability = "0.45"
"""
    (tmp_path / "config.toml").write_text(config, encoding="utf-8")
    snapshot = load_parameter_snapshot(tmp_path)
    # 8 live-strategy keys present with the live values (0.42, not 0.45)
    assert snapshot["minimum_top_probability"] == "0.42"
    assert snapshot["minimum_top_gap"] == "0.10"
    assert snapshot["max_loss_fraction"] == "0.20"
    assert snapshot["strong_top_probability"] == "0.55"
    assert snapshot["strong_top_gap"] == "0.15"
    assert snapshot["standard_risk_multiplier"] == "0.50"
    assert snapshot["strong_risk_multiplier"] == "1.00"
    assert snapshot["minimum_evidence_sources"] == "2"
    # top-level keys still resolved
    assert snapshot["per_match_fraction"] == "0.008"
    assert snapshot["paper_trading"] == "true"


def test_eval_trajectory_report_schema(tmp_path):
    """P2 regression: trajectory reports (trace_count/supported_count, no
    cases array) are exposed with their real fields, not 0-cases failures."""
    db_path = _system_database(tmp_path)
    data_root = tmp_path / "traj"
    eval_dir = data_root / "eval-reports"
    eval_dir.mkdir(parents=True)
    (eval_dir / "trajectory-latest.json").write_text(
        json.dumps(
            {
                "trace_count": 47,
                "supported_count": 15,
                "unsupported_count": 32,
                "passed": 7,
                "failed": 8,
            }
        ),
        encoding="utf-8",
    )
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = data_root
        status, _, body = _request(server, "GET", "/api/eval")
    data = json.loads(body)
    assert status == 200
    card = {c["report_id"]: c for c in data["reports"]}["trajectory-latest"]
    assert card["trace_count"] == 47
    assert card["supported_count"] == 15
    assert card["unsupported_count"] == 32


def test_lesson_events_malformed_lines_excluded(evolution_data_root, tmp_path):
    """P3 regression: malformed jsonl lines count into event_malformed_count,
    not into event_count."""
    registry = evolution_data_root / "lesson-registry"
    with (registry / "lesson-events.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("{not valid json\n")
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        status, _, body = _request(server, "GET", "/api/lessons")
    data = json.loads(body)
    assert status == 200
    assert data["event_count"] == 2
    assert data["event_malformed_count"] == 1


def test_validations_dedupe_across_directories(evolution_data_root, tmp_path):
    """P3 regression: the same lesson validated in both a top-level dir and
    a v2cal-* batch dir yields exactly one (newest) validation row."""
    registry = evolution_data_root / "lesson-registry"
    batch_dir = registry / "validations" / "v2cal-xyz"
    batch_dir.mkdir(parents=True)
    (batch_dir / "L001.json").write_text(
        json.dumps(
            {
                "lesson_id": "L001",
                "gate": "REJECTED",
                "completed_at": "2026-11-20T10:00:00Z",
                "batch_id": "v2cal-xyz",
            }
        ),
        encoding="utf-8",
    )
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        status, _, body = _request(server, "GET", "/api/lessons")
    data = json.loads(body)
    assert status == 200
    rows = [v for v in data["validations"] if v["lesson_id"] == "L001"]
    assert len(rows) == 1
    assert rows[0]["gate"] == "REJECTED"
    assert rows[0]["completed_at"] == "2026-11-20T10:00:00Z"


def test_eval_reports_dedupe_by_name_across_roots(tmp_path):
    """P3 regression: same report name in both roots yields one card
    (first-seen copy wins)."""
    db_path = _system_database(tmp_path)
    data_root = tmp_path / "dupes"
    primary = data_root / "eval-reports"
    legacy = data_root / "apol-data-bak" / "eval-reports"
    primary.mkdir(parents=True)
    legacy.mkdir(parents=True)
    (primary / "production-latest.json").write_text(
        json.dumps({"passed": True, "pass_rate": 1.0, "cases": []}),
        encoding="utf-8",
    )
    (legacy / "production-latest.json").write_text(
        json.dumps({"passed": False, "pass_rate": 0.1, "cases": []}),
        encoding="utf-8",
    )
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = data_root
        status, _, body = _request(server, "GET", "/api/eval")
    data = json.loads(body)
    assert status == 200
    production = [c for c in data["reports"] if c["report_id"] == "production-latest"]
    assert len(production) == 1
    assert production[0]["pass_rate"] == 1.0


def test_generated_at_uses_dashboard_clock(evolution_data_root, tmp_path):
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        _, _, body = _request(server, "GET", "/api/experiments")
    data = json.loads(body)
    assert data["generated_at"].startswith("2026-07-19T08:00:00")


def test_dashboard_clock_fixture_is_frozen():
    assert NOW.year == 2026
