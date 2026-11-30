"""Issue #551: dashboard judge aggregation tests (tmp fixtures).

Covers the read-only /api/judge endpoint plus the defensive parsing of
the dual-judge corpus (judges/ review/ attributions) with intentionally
malformed files. The dashboard red lines hold: GET-only, no writes.
"""

import http.client
import json
import threading
from pathlib import Path

import pytest

from trader.dashboard_judge import load_judge_page
from trader.dashboard_server import create_dashboard_server
from trader.storage import Storage

NOW_ISO = "2026-11-29T10:00:00+00:00"


def _judge_fixture(tmp_path: Path) -> Path:
    bench = tmp_path / "data" / "research-bench"
    judges = bench / "judges"
    review = bench / "review"
    judges.mkdir(parents=True)
    review.mkdir(parents=True)

    # case-a: consistent CLEAR/CLEAR on market-m1
    (judges / "case-a_judge-a_v1.json").write_text(json.dumps({
        "case_id": "case-a",
        "judge_id": "polymarket-judge-a",
        "label": "CLEAR",
        "confidence": 0.88,
        "rationale": "multi-source corroborated",
    }), encoding="utf-8")
    (judges / "case-a_judge-b_v1.json").write_text(json.dumps({
        "case_id": "case-a",
        "judge_id": "polymarket-judge-b",
        "label": "CLEAR",
        "confidence": 0.82,
    }), encoding="utf-8")

    # case-b: disagreement on market-m2 (variant-suffixed case id)
    (judges / "case-b-t2-abcdef123456_judge-a_v1.json").write_text(
        json.dumps({
            "case_id": "case-b-t2-abcdef123456",
            "judge_id": "judge-a",
            "label": "CLEAR",
            "confidence": 0.78,
            "rationale": "x",
        }),
        encoding="utf-8",
    )
    (judges / "case-b-t2-abcdef123456_judge-b_v1.json").write_text(
        json.dumps({
            "case_id": "case-b-t2-abcdef123456",
            "judge_id": "judge-b",
            "label": "WATCH",
            "confidence": 0.6,
        }),
        encoding="utf-8",
    )

    # case-c: single judge only, unjoinable (no market) → skipped
    (judges / "case-c_judge-a_v1.json").write_text(json.dumps({
        "case_id": "case-c",
        "judge_id": "judge-a",
        "label": "CLEAR",
        "confidence": 0.9,
    }), encoding="utf-8")

    # bad JSON in judges dir (defensive skip + warning)
    (judges / "case-d_judge-a_v1.json").write_text("{not json", encoding="utf-8")
    # invalid label
    (judges / "case-e_judge-a_v1.json").write_text(json.dumps({
        "case_id": "case-e", "judge_id": "judge-a",
        "label": "MAYBE", "confidence": 0.5,
    }), encoding="utf-8")

    # review: case-a adjudicated; case-b pending human review
    (review / "case-a_v1.json").write_text(json.dumps([{
        "case_id": "case-a",
        "judges": [
            {"judge_id": "judge-a", "label": "CLEAR", "confidence": 0.88},
            {"judge_id": "judge-b", "label": "CLEAR", "confidence": 0.82},
        ],
        "reason": "low_confidence",
        "adjudication": {
            "adjudicated_by": "human",
            "final_label": "CLEAR",
            "note": "低置信但双判一致，代裁通过",
        },
    }]), encoding="utf-8")
    (review / "case-b-t2-abcdef123456_v1.json").write_text(json.dumps([{
        "case_id": "case-b-t2-abcdef123456",
        "judges": [
            {"judge_id": "judge-a", "label": "CLEAR", "confidence": 0.78},
            {"judge_id": "judge-b", "label": "WATCH", "confidence": 0.6},
        ],
        "reason": "label_disagreement",
    }]), encoding="utf-8")
    # malformed review file
    (review / "case-z_v1.json").write_text("[broken", encoding="utf-8")

    # registry maps case ids to market ids
    (bench / "case-identity-registry.json").write_text(json.dumps({
        "k1": {"case_id": "case-a", "market_id": "m1"},
        "k2": {"case_id": "case-b-t2-abcdef123456", "market_id": "m2"},
        "k3": 7,  # malformed entry → skipped
    }), encoding="utf-8")

    # attributions dir with one good, one bad file
    attrib = tmp_path / "data" / "hindsight-gaps" / "attributions"
    attrib.mkdir(parents=True)
    (attrib / "m1.json").write_text(json.dumps({
        "market_id": "m1",
        "attribution_class": "match_variance",
        "attribution_completed_at": "2026-09-15T10:00:00Z",
    }), encoding="utf-8")
    (attrib / "m2.json").write_text("{oops", encoding="utf-8")
    return bench


def _database_with_research(tmp_path: Path) -> Path:
    path = tmp_path / "trader.db"
    storage = Storage.open(path)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            """
            INSERT INTO markets(
                market_id, event_id, league, title, starts_at, rules,
                rules_verified, neg_risk, payload_json
            ) VALUES
                ('m1', 'e1', 'test', 'A vs B', '2026-07-20T12:00:00Z',
                 '90-minute result', 1, 0, '{}'),
                ('m2', 'e2', 'test', 'C vs D', '2026-07-21T12:00:00Z',
                 '90-minute result', 1, 0, '{}');
            INSERT INTO research_runs(
                id, market_id, phase, created_at, assessment_json
            ) VALUES
                ('case-a', 'm1', 'T24', '2026-07-19T07:00:00Z', '{}'),
                ('case-b-t2-abcdef123456', 'm2', 'T2',
                 '2026-07-19T08:00:00Z', '{}');
            """
        )
    storage.close()
    return path


def test_judge_page_aggregates_consistency_and_flags(tmp_path):
    bench = _judge_fixture(tmp_path)
    page = load_judge_page(
        bench,
        attributions_dir=bench.parent / "hindsight-gaps" / "attributions",
        now_iso=NOW_ISO,
    )
    by_market = {row.market_id: row for row in page.rows}
    assert set(by_market) == {"m1", "m2"}  # case-c/d/e unjoinable/skipped

    m1 = by_market["m1"]
    assert m1.status == "consistent"
    assert m1.label == "CLEAR"
    assert m1.judge_a.label == "CLEAR"
    assert m1.judge_a.confidence == 0.88
    assert m1.human_review is True
    assert m1.adjudicated is True
    assert m1.attribution_class == "match_variance"
    assert m1.attributed_at == "2026-09-15T10:00:00Z"

    m2 = by_market["m2"]
    assert m2.status == "disagreement"
    assert m2.judge_a.label == "CLEAR"
    assert m2.judge_b.label == "WATCH"
    assert m2.human_review is True
    assert m2.adjudicated is False

    assert page.consistent_count == 1
    assert page.disagreement_count == 1
    assert page.unadjudicated_human_review_count == 1


def test_judge_page_warns_on_bad_json(tmp_path):
    bench = _judge_fixture(tmp_path)
    page = load_judge_page(bench, attributions_dir=None, now_iso=NOW_ISO)
    warnings = " ".join(page.warnings)
    assert "judges: malformed JSON" in warnings
    assert "judges: invalid label" in warnings
    assert "review: malformed JSON" in warnings
    assert "attributions" not in warnings  # attributions not requested


def test_judge_page_db_join_overrides_registry(tmp_path):
    bench = _judge_fixture(tmp_path)
    db_path = _database_with_research(tmp_path)
    import sqlite3

    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        page = load_judge_page(
            bench, conn=conn, attributions_dir=None, now_iso=NOW_ISO
        )
    finally:
        conn.close()
    assert {row.market_id for row in page.rows} == {"m1", "m2"}


def _request(server, method, path):
    connection = http.client.HTTPConnection(
        server.server_address[0], server.server_address[1], timeout=5
    )
    connection.request(method, path)
    response = connection.getresponse()
    body = response.read().decode("utf-8")
    connection.close()
    return response.status, body


@pytest.fixture
def running_judge_dashboard(tmp_path):
    _judge_fixture(tmp_path)
    db_path = _database_with_research(tmp_path)
    server = create_dashboard_server(db_path)
    # point the store data root at the tmp fixture tree
    from pathlib import Path as _P

    server.dashboard_store.delegation_data_root = _P(tmp_path / "data")
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_judge_endpoint_returns_market_index(running_judge_dashboard):
    status, body = _request(running_judge_dashboard, "GET", "/api/judge")
    assert status == 200
    data = json.loads(body)
    assert data["total_markets"] == 2
    assert data["consistent_count"] == 1
    assert data["disagreement_count"] == 1
    assert data["unadjudicated_human_review_count"] == 1
    markets = {row["market_id"]: row for row in data["markets"]}
    assert markets["m1"]["status"] == "consistent"
    assert markets["m1"]["judge_a"]["label"] == "CLEAR"
    assert markets["m1"]["adjudicated"] is True
    assert markets["m2"]["status"] == "disagreement"
    assert markets["m2"]["human_review"] is True
    assert markets["m2"]["adjudicated"] is False
    # attribution join present for m1, absent (bad JSON) for m2
    assert markets["m1"]["attribution_class"] == "match_variance"
    assert markets["m2"]["attribution_class"] is None
    assert any("malformed JSON" in w for w in data["warnings"])


def test_judge_endpoint_rejects_write_methods(running_judge_dashboard):
    status, body = _request(running_judge_dashboard, "POST", "/api/judge")
    assert status == 405
    assert json.loads(body)["error"] == "method_not_allowed"


def test_judge_endpoint_no_judge_data_is_empty_not_500(tmp_path):
    db_path = _database_with_research(tmp_path)
    server = create_dashboard_server(db_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        status, body = _request(server, "GET", "/api/judge")
        assert status == 200
        data = json.loads(body)
        assert data["total_markets"] == 0
        assert data["markets"] == []
        assert any("not found" in w for w in data["warnings"])
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
