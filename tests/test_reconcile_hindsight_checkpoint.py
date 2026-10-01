"""hindsight state.json 对账脚本回归测试（issue #352）。

覆盖场景：
- 已消费（completed_valid + attribution 工件存在）但仍在 pending →
  ``--apply`` 后迁入 analyzed、pending 移除；
- 已一致 → 无变化（幂等：重复 --apply 无副作用）；
- dry-run 不写文件；
- state.json 缺失 / 损坏 → fail-closed 报错不崩（退出码 2，无 traceback）。

fixture 写法参考 tests/test_daily_review_pipeline.py：全部走子进程
入口（cron 实际调用方式），tmp_path 隔离。
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "reconcile_hindsight_checkpoint.py"

EXIT_OK = 0
EXIT_STATE_ERROR = 2


def _write_state(data_dir: Path, pending: list, analyzed: list | None = None) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "state.json").write_text(
        json.dumps(
            {
                "updated_at": "2026-09-30T00:00:00Z",
                "note": "test fixture",
                "analyzed": analyzed or [],
                "pending": pending,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_delegation(
    data_dir: Path,
    jsonl_name: str,
    subject_id: str,
    status: str,
    with_artifact: bool = True,
) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    artifact = None
    if with_artifact and status == "completed_valid":
        artifact = f"data/hindsight-gaps/attributions/{subject_id}.json"
    (data_dir / jsonl_name).write_text(
        json.dumps(
            {
                "task_id": f"2026-09-30-hindsight-{subject_id}-a1",
                "phase": "hindsight_attribution",
                "subject_id": subject_id,
                "status": status,
                "output_artifact": artifact,
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _write_attribution(data_dir: Path, subject_id: str, cls: str) -> None:
    art_dir = data_dir / "attributions"
    art_dir.mkdir(parents=True, exist_ok=True)
    (art_dir / f"{subject_id}.json").write_text(
        json.dumps(
            {
                "market_id": subject_id,
                "match": "Test Match",
                "attribution_class": cls,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _run(data_dir: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--data-dir", str(data_dir), *extra],
        capture_output=True,
        text=True,
    )


def test_apply_migrates_consumed_pending(tmp_path: Path) -> None:
    """已消费未迁移 → --apply 后迁入 analyzed、pending 移除。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[
            {"market_id": "4019529", "match": "A vs B", "date": "2026-09-30"},
            {"market_id": "4312322", "match": "C vs D", "date": "2026-09-20"},
        ],
    )
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4019529", "completed_valid"
    )
    _write_attribution(data_dir, "4019529", "match_variance")

    proc = _run(data_dir, "--apply")
    assert proc.returncode == EXIT_OK, proc.stderr
    state = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    assert [p["market_id"] for p in state["pending"]] == ["4312322"]
    assert len(state["analyzed"]) == 1
    migrated = state["analyzed"][0]
    assert migrated["market_id"] == "4019529"
    assert migrated["class"] == "match_variance"  # class 来自 attribution 工件
    # 对账明细输出（market、来源、动作）
    assert "4019529" in proc.stdout
    assert "delegations-2026-09-30.jsonl" in proc.stdout
    assert "pending→analyzed" in proc.stdout


def test_idempotent_when_consistent(tmp_path: Path) -> None:
    """已一致 → 无变化（重复 --apply 幂等）。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4312322", "match": "C vs D", "date": "2026-09-20"}],
        analyzed=[
            {"market_id": "4019529", "match": "A vs B", "date": "2026-09-30",
             "class": "match_variance"}
        ],
    )
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4019529", "completed_valid"
    )
    _write_attribution(data_dir, "4019529", "match_variance")

    before = (data_dir / "state.json").read_text(encoding="utf-8")
    for _ in range(2):  # 跑两遍 --apply 验证幂等
        proc = _run(data_dir, "--apply")
        assert proc.returncode == EXIT_OK, proc.stderr
    after = (data_dir / "state.json").read_text(encoding="utf-8")
    state = json.loads(after)
    assert state["pending"] == [
        {"market_id": "4312322", "match": "C vs D", "date": "2026-09-20"}
    ]
    assert len(state["analyzed"]) == 1
    assert "待迁移 0 场" in proc.stdout
    # updated_at 之外不应有任何差异（无候选即不重写）
    assert before == after


def test_dry_run_writes_nothing(tmp_path: Path) -> None:
    """dry-run（默认）只报告，不写文件。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4019529", "match": "A vs B", "date": "2026-09-30"}],
    )
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4019529", "completed_valid"
    )
    _write_attribution(data_dir, "4019529", "match_variance")

    before = (data_dir / "state.json").read_text(encoding="utf-8")
    proc = _run(data_dir)  # 不带 --apply
    assert proc.returncode == EXIT_OK, proc.stderr
    assert (data_dir / "state.json").read_text(encoding="utf-8") == before
    assert "4019529" in proc.stdout  # 差异仍然打印
    assert "实际迁移 0" in proc.stdout


def test_fail_closed_on_missing_state(tmp_path: Path) -> None:
    """state.json 缺失 → fail-closed：退出码 2、无 traceback、不写文件。"""
    data_dir = tmp_path / "hindsight-gaps"
    data_dir.mkdir(parents=True)
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4019529", "completed_valid"
    )

    proc = _run(data_dir, "--apply")
    assert proc.returncode == EXIT_STATE_ERROR
    assert "state.json not found" in proc.stdout
    assert "Traceback" not in proc.stderr
    assert not (data_dir / "state.json").exists()


def test_fail_closed_on_corrupt_state(tmp_path: Path) -> None:
    """state.json 损坏 → fail-closed：退出码 2、无 traceback、原文件保持。"""
    data_dir = tmp_path / "hindsight-gaps"
    data_dir.mkdir(parents=True)
    corrupt = "{not valid json!!"
    (data_dir / "state.json").write_text(corrupt, encoding="utf-8")

    proc = _run(data_dir, "--apply")
    assert proc.returncode == EXIT_STATE_ERROR
    assert "failed to read state.json" in proc.stdout
    assert "Traceback" not in proc.stderr
    assert (data_dir / "state.json").read_text(encoding="utf-8") == corrupt


def test_completed_invalid_not_consumed(tmp_path: Path) -> None:
    """completed_invalid（无工件）不构成消费事实，不迁移。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4016640", "match": "E vs F", "date": "2026-09-30"}],
    )
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4016640", "completed_invalid",
        with_artifact=False,
    )

    proc = _run(data_dir, "--apply")
    assert proc.returncode == EXIT_OK
    state = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    assert [p["market_id"] for p in state["pending"]] == ["4016640"]
    assert state["analyzed"] == []
