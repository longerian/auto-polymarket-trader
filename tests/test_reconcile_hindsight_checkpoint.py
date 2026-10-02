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


def test_failed_redelegation_does_not_revoke_consumed(tmp_path: Path) -> None:
    """#354 P2-3：工件在即消费——最新 delegation 为 failed 的 re-delegation
    不撤销已成立的消费事实（最新一条 completed_valid 为准）。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4019529", "match": "A vs B", "date": "2026-09-30"}],
    )
    # 先 completed_valid + 工件落盘，后（时间序）re-delegation failed
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4019529", "completed_valid"
    )
    _write_attribution(data_dir, "4019529", "match_variance")
    _write_delegation(
        data_dir, "delegations-2026-10-01.jsonl", "4019529", "failed",
        with_artifact=False,
    )

    proc = _run(data_dir, "--apply")
    assert proc.returncode == EXIT_OK, proc.stderr
    state = json.loads((data_dir / "state.json").read_text(encoding="utf-8"))
    assert state["pending"] == []
    assert [a["market_id"] for a in state["analyzed"]] == ["4019529"]
    assert state["analyzed"][0]["class"] == "match_variance"


def test_corrupt_jsonl_lines_warned_in_report(tmp_path: Path) -> None:
    """#354 P1-1：损坏 jsonl 行不得静默——报告显著告警，默认退出码仍 0。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4019529", "match": "A vs B", "date": "2026-09-30"}],
    )
    jsonl = data_dir / "delegations-2026-09-30.jsonl"
    good = json.dumps(
        {
            "task_id": "2026-09-30-hindsight-4019529-a1",
            "phase": "hindsight_attribution",
            "subject_id": "4019529",
            "status": "completed_valid",
            "output_artifact": (
                "data/hindsight-gaps/attributions/4019529.json"
            ),
        }
    )
    # 第 2、4 行损坏，有效记录夹在中间
    jsonl.write_text(
        good + "\n{corrupt line!!\n" + good + "\n[broken\n",
        encoding="utf-8",
    )
    _write_attribution(data_dir, "4019529", "match_variance")

    proc = _run(data_dir)  # 默认（非 strict）：告警但 exit 0
    assert proc.returncode == EXIT_OK, proc.stderr
    assert "损坏行" in proc.stdout
    assert "delegations-2026-09-30.jsonl:2" in proc.stdout
    assert "delegations-2026-09-30.jsonl:4" in proc.stdout
    assert "漏迁风险" in proc.stdout
    # 损坏行之外的正常迁移仍有效
    assert "4019529" in proc.stdout


def test_strict_mode_fails_closed_on_corrupt_lines(tmp_path: Path) -> None:
    """#354 P1-1：--strict 下损坏行 → 退出码 2 fail-closed，不写文件。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4019529", "match": "A vs B", "date": "2026-09-30"}],
    )
    (data_dir / "delegations-2026-09-30.jsonl").write_text(
        "{not valid json!!\n", encoding="utf-8"
    )

    before = (data_dir / "state.json").read_text(encoding="utf-8")
    proc = _run(data_dir, "--apply", "--strict")
    assert proc.returncode == EXIT_STATE_ERROR
    assert "损坏行" in proc.stdout
    assert (data_dir / "state.json").read_text(encoding="utf-8") == before


def test_strict_apply_with_candidates_refuses_write(tmp_path: Path) -> None:
    """R2 P3：--apply --strict 且既有合法 candidates 又有损坏行 →
    拒绝写盘（fail-closed-before-write），state.json 原样。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4019529", "match": "A vs B", "date": "2026-09-30"}],
    )
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4019529", "completed_valid"
    )
    _write_attribution(data_dir, "4019529", "match_variance")
    # 同文件追加一行损坏行：既有可迁移 candidate，又有损坏行
    jsonl = data_dir / "delegations-2026-09-30.jsonl"
    jsonl.write_text(
        jsonl.read_text(encoding="utf-8") + "{corrupt!!\n", encoding="utf-8"
    )

    before = (data_dir / "state.json").read_text(encoding="utf-8")
    proc = _run(data_dir, "--apply", "--strict")
    assert proc.returncode == EXIT_STATE_ERROR
    assert "拒绝写盘" in proc.stdout
    assert (data_dir / "state.json").read_text(encoding="utf-8") == before


def test_no_corrupt_lines_no_warning(tmp_path: Path) -> None:
    """无损坏行时报告不含告警（钉住告警条件，避免误报噪声）。"""
    data_dir = tmp_path / "hindsight-gaps"
    _write_state(
        data_dir,
        pending=[{"market_id": "4019529", "match": "A vs B", "date": "2026-09-30"}],
    )
    _write_delegation(
        data_dir, "delegations-2026-09-30.jsonl", "4019529", "completed_valid"
    )
    _write_attribution(data_dir, "4019529", "match_variance")

    proc = _run(data_dir, "--apply", "--strict")
    assert proc.returncode == EXIT_OK, proc.stderr
    assert "损坏行" not in proc.stdout


def test_atomic_write_text_cleans_tmp_on_failure(
    tmp_path: Path, monkeypatch
) -> None:
    """#354 P2-2/P3-6：写失败清理 tmp 不残留；tmp 名含随机后缀防并发互踩。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("reconcile_mod", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    target = tmp_path / "state.json"
    target.write_text("original", encoding="utf-8")

    def boom(*_a: object) -> None:
        raise OSError("disk full simulated")

    monkeypatch.setattr(mod.os, "replace", boom)
    try:
        mod._atomic_write_text(target, "new content")
    except OSError:
        pass
    # 目标文件保持原样，目录中无残留 tmp
    assert target.read_text(encoding="utf-8") == "original"
    leftovers = [p.name for p in tmp_path.iterdir() if p.name != "state.json"]
    assert leftovers == [], leftovers

    # 成功路径：tmp 使用随机唯一名（mkstemp），写后 replace 到位
    monkeypatch.undo()
    mod._atomic_write_text(target, "new content")
    assert target.read_text(encoding="utf-8") == "new content"
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]
