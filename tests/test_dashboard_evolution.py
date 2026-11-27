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

    (tracker_dir / "exp-aaa111.json").write_text(
        json.dumps(
            {
                "experiment_id": "exp-aaa111",
                "proposal_id": "evo-test-001",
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
                "fingerprint": "aaa111",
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
                "fingerprint": "bbb222",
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


def test_generated_at_uses_dashboard_clock(evolution_data_root, tmp_path):
    db_path = _system_database(tmp_path)
    with _running(db_path) as server:
        server.dashboard_store.delegation_data_root = evolution_data_root
        _, _, body = _request(server, "GET", "/api/experiments")
    data = json.loads(body)
    assert data["generated_at"].startswith("2026-07-19T08:00:00")


def test_dashboard_clock_fixture_is_frozen():
    assert NOW.year == 2026
