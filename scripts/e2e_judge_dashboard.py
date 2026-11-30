#!/usr/bin/env python3
"""Issue #551: headless-Chrome E2E for the judge dashboard UI.

Boots the dashboard server on an ephemeral loopback port against a tmp
fixture (same generator as tests/test_dashboard_judge.py), then drives
headless Chrome via the DevTools-less screenshot + DOM-dump approach:
--dump-dom after JS settles is enough to verify rendered lamp states and
the judge detail block, and to prove XSS safety (all text via
textContent, no script injection escapes).

Run: uv run python scripts/e2e_judge_dashboard.py
"""

from __future__ import annotations

import http.server
import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from trader.dashboard_server import create_dashboard_server  # noqa: E402
from trader.storage import Storage  # noqa: E402

CHROME = "/usr/bin/google-chrome"


def build_fixture(tmp: Path) -> Path:
    bench = tmp / "data" / "research-bench"
    judges = bench / "judges"
    review = bench / "review"
    judges.mkdir(parents=True)
    review.mkdir(parents=True)

    # XSS payload embedded in judge rationale/labels paths
    xss = '<script>window.__xss=1</script><img src=x onerror="window.__xss2=1">'
    # consistent case on market m1 (adjudicated)
    (judges / "case-a_judge-a_v1.json").write_text(json.dumps({
        "case_id": "case-a", "judge_id": "judge-a",
        "label": "CLEAR", "confidence": 0.88,
        "rationale": "clean " + xss,
    }), encoding="utf-8")
    (judges / "case-a_judge-b_v1.json").write_text(json.dumps({
        "case_id": "case-a", "judge_id": "judge-b",
        "label": "CLEAR", "confidence": 0.82,
    }), encoding="utf-8")
    # disagreement case on market m2, pending human review
    (judges / "case-b_judge-a_v1.json").write_text(json.dumps({
        "case_id": "case-b", "judge_id": "judge-a",
        "label": "CLEAR", "confidence": 0.78,
    }), encoding="utf-8")
    (judges / "case-b_judge-b_v1.json").write_text(json.dumps({
        "case_id": "case-b", "judge_id": "judge-b",
        "label": "WATCH", "confidence": 0.6,
        "rationale": xss,
    }), encoding="utf-8")
    (review / "case-b_v1.json").write_text(json.dumps([{
        "case_id": "case-b",
        "judges": [
            {"judge_id": "judge-a", "label": "CLEAR", "confidence": 0.78},
            {"judge_id": "judge-b", "label": "WATCH", "confidence": 0.6},
        ],
        "reason": "label_disagreement",
    }]), encoding="utf-8")
    (review / "case-a_v1.json").write_text(json.dumps([{
        "case_id": "case-a",
        "judges": [
            {"judge_id": "judge-a", "label": "CLEAR", "confidence": 0.88},
            {"judge_id": "judge-b", "label": "CLEAR", "confidence": 0.82},
        ],
        "reason": "low_confidence",
        "adjudication": {"final_label": "CLEAR", "note": "ok"},
    }]), encoding="utf-8")

    db = tmp / "trader.db"
    storage = Storage.open(db)
    storage.initialize()
    with storage.transaction() as conn:
        conn.executescript(
            "INSERT INTO markets(market_id, event_id, league, title, starts_at,"
            " rules, rules_verified, neg_risk, payload_json) VALUES"
            " ('m1','e1','test','A vs B','2026-07-20T12:00:00Z','r',1,0,'{}'),"
            " ('m2','e2','test','C vs D','2026-07-21T12:00:00Z','r',1,0,'{}'),"
            " ('m3','e3','test','E vs F','2026-07-22T12:00:00Z','r',1,0,'{}');"
            " INSERT INTO research_runs(id, market_id, phase, created_at,"
            " assessment_json) VALUES"
            " ('case-a','m1','T24','2026-07-19T07:00:00Z','{}'),"
            " ('case-b','m2','T2','2026-07-19T08:00:00Z','{}'),"
            " ('case-c','m3','T24','2026-07-19T09:00:00Z','{}');"
        )
    storage.close()
    return db


def dump_dom(url: str, virtual_time: int = 8000) -> str:
    cmd = [
        CHROME,
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        f"--virtual-time-budget={virtual_time}",
        "--dump-dom",
        url,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return out.stdout


def main() -> int:
    failures: list[str] = []
    runner = Path(__file__).with_name("e2e_judge_dashboard.cjs")
    with tempfile.TemporaryDirectory(prefix="i551-e2e-") as raw:
        tmp = Path(raw)
        db = build_fixture(tmp)
        server = create_dashboard_server(db)
        server.dashboard_store.delegation_data_root = tmp / "data"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        try:
            # ---- list page: row-level judge lamps ----
            dom = dump_dom(f"{base}/#/research")
            lamps = dom.count('data-judge=')
            consistent = 'data-judge="consistent"' in dom
            disagreement = 'data-judge="disagreement"' in dom
            unjudged = 'data-judge="none"' in dom
            print(f"list page: lamp-attrs={lamps} consistent={consistent} "
                  f"disagreement={disagreement} unjudged={unjudged}")
            if not (consistent and disagreement and unjudged):
                failures.append("list page judge lamps missing states")
            if "裁判" not in dom:
                failures.append("list page missing 裁判 column header")

            # ---- detail page (consistent + adjudicated): m1 ----
            dom1 = dump_dom(f"{base}/#/research/m1")
            if "裁判评判" not in dom1:
                failures.append("detail m1 missing judge block")
            if "双判一致" not in dom1:
                failures.append("detail m1 missing consistent summary")
            if "人工裁决" not in dom1:
                failures.append("detail m1 missing adjudication note")

            # ---- detail page (disagreement + pending): m2 ----
            dom2 = dump_dom(f"{base}/#/research/m2")
            if "裁判评判" not in dom2:
                failures.append("detail m2 missing judge block")
            if "双判分歧" not in dom2:
                failures.append("detail m2 missing disagreement summary")
            if "待人工裁决" not in dom2:
                failures.append("detail m2 missing pending human-review note")
            if "judge-b" not in dom2:
                failures.append("detail m2 missing judge-b verdict line")

            # ---- XSS: payloads must be text, not executed/markup ----
            for name, domx in (("m1", dom1), ("m2", dom2), ("list", dom)):
                if "<script>window.__xss" in domx:
                    failures.append(f"XSS script tag survived in {name}")
                if "onerror=" in domx and '<img src=x onerror' in domx:
                    failures.append(f"XSS img onerror survived as markup in {name}")
            # ---- CDP-driven full render (fragment routing works via WS) ----
            import subprocess as sp

            node = sp.run(
                ["node", str(runner), base],
                capture_output=True,
                text=True,
                timeout=300,
            )
            print(node.stdout.strip())
            if node.returncode != 0:
                failures.append("CDP E2E driver failed: " + node.stderr.strip()[:400])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    if failures:
        print("E2E FAILED:")
        for item in failures:
            print("  -", item)
        return 1
    print("E2E PASSED: list lamps (consistent/disagreement/unjudged), "
          "detail judge blocks (consistent+adjudicated, "
          "disagreement+pending), XSS contained via textContent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
