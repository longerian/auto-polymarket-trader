#!/usr/bin/env python3
"""i551 E2E: 无头 Chrome 检查模拟盘 Tab 渲染 + 截图存证。

独立端口（非生产 8765），tmp sqlite fixture，只读。
"""

import json
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

from test_dashboard_server import (  # noqa: E402
    _paper_database,
)

from trader.dashboard_server import create_dashboard_server  # noqa: E402

PORT = 18799
OUT = Path(__file__).resolve().parent.parent / "artifacts" / "i551-e2e"


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        # 混合 fixture：基础 + 模拟盘行
        from trader.storage import Storage

        db = _paper_database(tmp_path)
        storage = Storage.open(db)
        storage.initialize()
        with storage.transaction() as conn:
            conn.execute(
                "INSERT INTO workflow_runs(id, source, status, stage,"
                " daily_run_id, run_dir, pending_action,"
                " consecutive_failures, last_error, created_at, updated_at)"
                " VALUES ('wf-p', 'interactive', 'waiting',"
                " 'awaiting_trade_approval', 'run-p', 'runs/run-p',"
                " 'approve', 0, NULL, '2026-07-23T07:00:00Z',"
                " '2026-07-23T07:59:00Z')"
            )
        storage.close()

        server = create_dashboard_server(db, port=PORT)
        server.dashboard_clock = lambda: __import__("datetime").datetime(
            2026, 7, 24, 8, 0, tzinfo=__import__("datetime").UTC
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            time.sleep(0.5)
            url = f"http://127.0.0.1:{PORT}/#/performance"
            checks = []
            # 1) 模拟盘 Tab 渲染策略表 + 曲线 SVG + 双 Tab 切换
            # JS 断言改用 --dump-dom + ?tab= 深链（无 CDP 依赖）
            print("API check:", end=" ")
            api_body = subprocess.run(
                ["curl", "-s", f"http://127.0.0.1:{PORT}/api/performance/paper"],
                capture_output=True,
                text=True,
                check=True,
            ).stdout
            api = json.loads(api_body)
            print(
                "strategies=" + str(len(api["strategies"])),
                "gates=" + str(len(api["gates"])),
                "baseline=" + str(len(api["baseline_points"])),
            )
            checks.append(("api_strategies", len(api["strategies"]) >= 2))
            checks.append(("api_gates", len(api["gates"]) == 3))
            # screenshots
            for shot, tab in (("live-tab.png", "live"), ("paper-tab.png", "paper")):
                target = f"{url}?tab={tab}"
                subprocess.run(
                    [
                        "google-chrome",
                        "--headless=new",
                        "--no-sandbox",
                        "--disable-gpu",
                        "--window-size=1440,2400",
                        "--virtual-time-budget=20000",
                        "--run-all-compositor-stages-before-draw",
                        f"--screenshot={OUT / shot}",
                        target,
                    ],
                    capture_output=True,
                    check=False,
                    timeout=120,
                )
            # DOM dump for paper tab textual assertions
            dom = subprocess.run(
                [
                    "google-chrome",
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--virtual-time-budget=20000",
                    "--dump-dom",
                    f"{url}?tab=paper",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            ).stdout
            checks.append(("paper_panel", 'id="paper-panel"' in dom))
            checks.append(("paper_table", "paper-panel" in dom and "data-table" in dom))
            checks.append(("paper_svg", 'class="chart-plot' in dom or "chart-plot" in dom))  # noqa: E501
            checks.append(("caliber_a", "名义投入口径" in dom))
            checks.append(("caliber_b", "已结算 PnL" in dom))
            checks.append(("caliber_ab", "口径 A" in dom and "口径 B" in dom))
            checks.append(("gate_na", "数据不足" in dom))
            checks.append(("baseline_legend", "市场热门基准" in dom))
            checks.append(("tabstrip", 'id="paper-tab"' in dom and 'id="live-tab"' in dom))  # noqa: E501
            # live dump
            dom_live = subprocess.run(
                [
                    "google-chrome",
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--virtual-time-budget=20000",
                    "--dump-dom",
                    f"{url}?tab=live",
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            ).stdout
            checks.append(("live_panel", 'id="live-panel"' in dom_live))
            checks.append(("live_kept", "账户真实结果" in dom_live))
            # tab switch check: both tabs exist in every render
            checks.append(("both_tabs_rendered", 'id="live-tab"' in dom and 'id="live-tab"' in dom_live))  # noqa: E501
        finally:
            server.shutdown()
            server.server_close()
    failed = [name for name, ok in checks if not ok]
    for name, ok in checks:
        print(("PASS " if ok else "FAIL ") + name)
    print("screenshots:", sorted(p.name for p in OUT.glob("*.png")))
    if failed:
        print("FAILED:", failed)
        return 1
    print("E2E OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
