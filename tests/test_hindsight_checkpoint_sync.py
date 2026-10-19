"""hindsight checkpoint 登记同步脚本回归测试（issue #436）。

覆盖场景：
- 漏登记：结算 DB 当日有 decision miss、state.json 未登记 → ``--apply``
  后注册进 pending、字段结构与既有条目一致；
- 漏迁移：attribution 工件（completed_valid + 工件落盘）已存在但仍在
  pending → 迁移 analyzed；
- 幂等：重复 ``--apply`` 第二次零变更（文件不重写）；
- fail-closed：state.json 损坏 → 退出码 2、零写入；delegations jsonl
  损坏行 → 跳过 + 报告显著告警，``--strict`` 下退出码 2 拒绝写盘；
- dry-run 不写文件。

fixture 写法参考 tests/test_reconcile_hindsight_checkpoint.py /
tests/test_daily_review_pipeline.py：全部走子进程入口，tmp_path 隔离。
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "hindsight_checkpoint_sync.py"

REVIEW_DATE = "2026-10-11"
# 北京 2026-10-11 == UTC [10-10T16:00Z, 10-11T16:00Z)
IN_WINDOW_AT = "2026-10-11T08:30:00Z"

EXIT_OK = 0
EXIT_STATE_ERROR = 2


def _write_state(data_dir: Path, pending: list, analyzed: list | None = None) -> str:
    data_dir.mkdir(parents=True, exist_ok=True)
    text = (
        json.dumps(
            {
                "updated_at": "2026-10-10T00:00:00Z",
                "note": "test fixture",
                "analyzed": analyzed or [],
                "pending": pending,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    (data_dir / "state.json").write_text(text, encoding="utf-8")
    return text


def _read_state(data_dir: Path) -> dict:
    return json.loads((data_dir / "state.json").read_text(encoding="utf-8"))


def _seed_db(db_path: Path) -> None:
    """最小结算 DB：仅 sync 查询所需的 strategy_results + markets 表。"""
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE markets(market_id TEXT PRIMARY KEY, title TEXT)"
    )
    conn.execute(
        "CREATE TABLE strategy_results(strategy_id TEXT, market_id TEXT,"
        " resolved_at TEXT, winning_outcome TEXT, decision_hit INTEGER,"
        " execution_status TEXT, realized_pnl TEXT, payload_json TEXT)"
    )
    conn.executemany(
        "INSERT INTO markets VALUES (?, ?)",
        [("m-miss", "Arsenal vs Chelsea"), ("m-hit", "Roma vs Lazio")],
    )
    conn.executemany(
        "INSERT INTO strategy_results VALUES (?, ?, ?, ?, ?, ?, ?, '{}')",
        [
            ("s-1", "m-miss", IN_WINDOW_AT, "away", 0, "paper_settled", "-1.00"),
            ("s-2", "m-hit", IN_WINDOW_AT, "home", 1, "paper_settled", "5.10"),
        ],
    )
    conn.commit()
    conn.close()


def _write_consumed(data_dir: Path, subject_id: str) -> None:
    """构造已消费事实源：delegation completed_valid + attribution 工件。"""
    (data_dir / "delegations-2026-10-11.jsonl").write_text(
        json.dumps(
            {
                "task_id": f"2026-10-11-hindsight-{subject_id}-a1",
                "phase": "hindsight_attribution",
                "subject_id": subject_id,
                "status": "completed_valid",
                "output_artifact": (
                    f"data/hindsight-gaps/attributions/{subject_id}.json"
                ),
            }
        )
        + "\n",
        encoding="utf-8",
    )
    art_dir = data_dir / "attributions"
    art_dir.mkdir(parents=True, exist_ok=True)
    (art_dir / f"{subject_id}.json").write_text(
        json.dumps(
            {
                "market_id": subject_id,
                "match": "Test Match",
                "attribution_class": "execution_of_known_risk",
            }
        ),
        encoding="utf-8",
    )


def _run(data_dir: Path, db: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--data-dir",
            str(data_dir),
            "--db",
            str(db),
            "--date",
            REVIEW_DATE,
            *extra,
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_apply_registers_missing_error_market(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    _write_state(data_dir, pending=[])
    _seed_db(db)

    proc = _run(data_dir, db, "--apply")
    assert proc.returncode == EXIT_OK, proc.stderr

    state = _read_state(data_dir)
    entries = [e for e in state["pending"] if e["market_id"] == "m-miss"]
    assert len(entries) == 1
    entry = entries[0]
    # 字段结构与既有手工条目一致（market_id/match/date/note）
    assert entry["match"] == "Arsenal vs Chelsea"
    assert entry["date"] == REVIEW_DATE  # 北京结算日
    assert "decision miss" in entry["note"] and "m-miss" not in entry["note"]
    # 命中市场不注册
    assert not [e for e in state["pending"] if e["market_id"] == "m-hit"]
    assert state["updated_at"] != "2026-10-10T00:00:00Z"


def test_apply_migrates_consumed_pending(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    _write_state(
        data_dir,
        pending=[
            {
                "market_id": "4019528",
                "match": "Old Drift",
                "date": "2026-09-20",
                "note": "awaiting drain",
            }
        ],
    )
    _seed_db(db)
    _write_consumed(data_dir, "4019528")

    proc = _run(data_dir, db, "--apply")
    assert proc.returncode == EXIT_OK, proc.stderr
    assert "迁移 1 场" in proc.stdout

    state = _read_state(data_dir)
    assert state["pending"] == [] or all(
        e["market_id"] != "4019528" for e in state["pending"]
    )
    analyzed = [e for e in state["analyzed"] if e["market_id"] == "4019528"]
    assert len(analyzed) == 1
    assert analyzed[0]["class"] == "execution_of_known_risk"


def test_idempotent_second_apply_zero_changes(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    _write_state(data_dir, pending=[])
    _seed_db(db)

    first = _run(data_dir, db, "--apply")
    assert first.returncode == EXIT_OK, first.stderr
    assert "新登记 1 场" in first.stdout
    snapshot = (data_dir / "state.json").read_text(encoding="utf-8")

    second = _run(data_dir, db, "--apply")
    assert second.returncode == EXIT_OK, second.stderr
    assert "新登记 0 场" in second.stdout
    assert "迁移 0 场" in second.stdout
    # 零变更 → 文件不重写（mtime 之外以内容为准，updated_at 不推进）
    assert (data_dir / "state.json").read_text(encoding="utf-8") == snapshot


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    original = _write_state(data_dir, pending=[])
    _seed_db(db)

    proc = _run(data_dir, db)  # 默认 dry-run
    assert proc.returncode == EXIT_OK, proc.stderr
    assert "新登记 1 场" in proc.stdout  # 预览可见
    assert (data_dir / "state.json").read_text(encoding="utf-8") == original


def test_fail_closed_on_corrupt_state(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    data_dir.mkdir(parents=True, exist_ok=True)
    corrupt = "{not valid json"
    (data_dir / "state.json").write_text(corrupt, encoding="utf-8")
    _seed_db(db)

    proc = _run(data_dir, db, "--apply")
    assert proc.returncode == EXIT_STATE_ERROR
    assert "fail-closed" in proc.stdout
    # 零写入
    assert (data_dir / "state.json").read_text(encoding="utf-8") == corrupt


def test_missing_state_fail_closed_zero_write(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    data_dir.mkdir(parents=True, exist_ok=True)
    _seed_db(db)

    proc = _run(data_dir, db, "--apply")
    assert proc.returncode == EXIT_STATE_ERROR
    assert not (data_dir / "state.json").exists()


def test_corrupt_jsonl_skipped_with_warning(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    _write_state(data_dir, pending=[])
    _seed_db(db)
    (data_dir / "delegations-2026-10-10.jsonl").write_text(
        "{broken json line\n", encoding="utf-8"
    )

    proc = _run(data_dir, db, "--apply")
    assert proc.returncode == EXIT_OK
    assert "损坏行" in proc.stdout
    assert "delegations-2026-10-10.jsonl:1" in proc.stdout
    # 损坏行不影响注册主路径
    state = _read_state(data_dir)
    assert any(e["market_id"] == "m-miss" for e in state["pending"])


def test_strict_mode_corrupt_jsonl_exit_2_refuses_write(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    db = tmp_path / "trader.db"
    original = _write_state(data_dir, pending=[])
    _seed_db(db)
    (data_dir / "delegations-2026-10-10.jsonl").write_text(
        "{broken json line\n", encoding="utf-8"
    )

    proc = _run(data_dir, db, "--apply", "--strict")
    assert proc.returncode == EXIT_STATE_ERROR
    assert "拒绝写盘" in proc.stdout
    # strict 拒绝写盘 → 零写入
    assert (data_dir / "state.json").read_text(encoding="utf-8") == original


def test_missing_db_fail_closed(tmp_path: Path) -> None:
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(data_dir, pending=[])
    proc = _run(data_dir, tmp_path / "nope.db", "--apply")
    assert proc.returncode != EXIT_OK
    assert "DB" in proc.stderr or "DB" in proc.stdout
