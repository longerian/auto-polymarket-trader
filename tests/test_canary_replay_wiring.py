"""Issue #263 — canary_replay_wiring 回归.

覆盖：
  * --dry-run 零写入（tmp 目录不出现任何文件）
  * 命名空间隔离（全部产物落 canary 前缀命名空间，不碰真实 market；
    写入路径逃逸被护栏 fail-closed 拒绝）
  * strategy plan 双 plan 成功 + 字节冲突毒化拒绝
  * feature snapshot 错 hash input_ref → journal 拒绝且 bundle 不绑快照
  * settlement label 追加 + 哈希链 + bundle 字节不变
全部使用 tmp_path，不写生产目录。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.canary_replay_wiring import (
    CanaryNamespaceError,
    CanaryWiring,
    main,
)


@pytest.fixture(scope="module")
def full_run(tmp_path_factory):
    """一次完整 canary 运行（module 级复用，全部落 tmp_path）。"""
    root = tmp_path_factory.mktemp("canary")
    runs_dir = root / "runs"
    data_dir = root / "data"
    db_path = root / "football" / "football.db"
    db_path.parent.mkdir(parents=True)
    wiring = CanaryWiring(
        prefix="canary-t263",
        runs_dir=runs_dir,
        data_dir=data_dir,
        db_path=db_path,
        repo_sha="e" * 40,
    )
    results = wiring.run()
    return wiring, results, runs_dir, data_dir, db_path


def _by_name(results, name: str):
    return next(r for r in results if r.name == name)


def test_dry_run_zero_writes(tmp_path):
    runs_dir = tmp_path / "runs"
    data_dir = tmp_path / "data"
    db_path = tmp_path / "football.db"
    wiring = CanaryWiring(
        prefix="canary-t263",
        runs_dir=runs_dir,
        data_dir=data_dir,
        db_path=db_path,
        dry_run=True,
    )
    results = wiring.run()
    assert results and all(r.ok for r in results)
    # 零写入：三个根都不存在任何文件
    assert not runs_dir.exists()
    assert not data_dir.exists()
    assert not db_path.exists()


def test_dry_run_cli_zero_writes(tmp_path, capsys):
    rc = main(
        [
            "--dry-run",
            "--runs-dir",
            str(tmp_path / "runs"),
            "--data-dir",
            str(tmp_path / "data"),
            "--db-path",
            str(tmp_path / "football.db"),
        ]
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "零写入" in out
    assert not any(tmp_path.rglob("*"))


def test_all_checks_pass(full_run):
    wiring, results, *_ = full_run
    fails = [r.name for r in results if not r.ok]
    assert not fails, f"canary 检查失败: {fails}"


def test_namespace_isolation(full_run):
    wiring, results, runs_dir, data_dir, db_path = full_run
    prefix = wiring.prefix
    # runs 树：只有 canary run 目录 + capture/<run>
    top = sorted(p.name for p in runs_dir.iterdir())
    assert top == sorted({wiring.run_id, "capture"})
    cap_top = sorted(p.name for p in (runs_dir / "capture").iterdir())
    assert set(cap_top) == {wiring.run_id, "strategy-plans"}
    sp = sorted(p.name for p in (runs_dir / "capture" / "strategy-plans").iterdir())
    assert sp and all(prefix in d for d in sp), sp
    # bundle：T24-<mkt>-… 全部带前缀；不存在其他真实 market bundle
    bundles = sorted(p.name for p in (data_dir / "replay-bundles").iterdir())
    assert bundles and all(prefix in b for b in bundles), bundles
    assert set(bundles) == {wiring.bundle_id, wiring.bundle_id2}
    # labels 同理
    labels = sorted(p.name for p in (data_dir / ".labels").iterdir())
    assert labels == [wiring.bundle_id]
    # warehouse 只含 canary fixture 行
    import sqlite3

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT canonical_fixture_id FROM fixtures").fetchall()
    finally:
        conn.close()
    assert rows and all(prefix in r[0] for r in rows), rows


def test_guard_write_rejects_escape(tmp_path):
    wiring = CanaryWiring(
        prefix="canary-t263",
        runs_dir=tmp_path / "runs",
        data_dir=tmp_path / "data",
        db_path=tmp_path / "football.db",
    )
    with pytest.raises(CanaryNamespaceError):
        wiring.guard_write(tmp_path / "elsewhere" / "evil.json")
    # 生产真实路径同样被拒
    with pytest.raises(CanaryNamespaceError):
        wiring.guard_write(Path("/etc/passwd"))


def test_guard_namespace_rejects_derived_ids_without_prefix(tmp_path):
    wiring = CanaryWiring(
        prefix="canary-t263",
        runs_dir=tmp_path / "runs",
        data_dir=tmp_path / "data",
        db_path=tmp_path / "football.db",
    )
    wiring.mkt = "real-market-id"  # 模拟派生标识漏前缀
    with pytest.raises(CanaryNamespaceError):
        wiring.guard_namespace()


def test_strategy_plan_dual_plan_and_poison(full_run):
    wiring, results, runs_dir, *_ = full_run
    assert _by_name(results, "MP2 plan sidecar 路径独立").ok
    assert _by_name(results, "MP2 planA 字节精确回读").ok
    assert _by_name(results, "MP2 planB 字节精确回读").ok
    assert _by_name(results, "MP2 write-once 幂等(同字节 no-op)").ok
    assert _by_name(results, "MP2 冲突围栏(不同字节→poison+拒绝)").ok
    # 双 plan sidecar 实际存在且分属 t24-/t2- 目录
    sidecars = sorted(
        p.name for p in (runs_dir / "capture" / "strategy-plans").iterdir()
    )
    assert len(sidecars) >= 3  # A/B + 毒化前的 C
    conflict = list((runs_dir / "capture" / "strategy-plans").rglob("conflict.json"))
    assert conflict


def test_feature_snapshot_wrong_hash_journal_reject(full_run):
    wiring, results, runs_dir, *_ = full_run
    r = _by_name(results, "MP3 篡改演示: hash 不符 → journal 拒绝且 bundle 不绑快照")
    assert r.ok
    journal = runs_dir / "capture" / wiring.run_id / "failures.jsonl"
    assert journal.is_file()
    recs = [
        json.loads(line) for line in journal.read_text().splitlines() if line.strip()
    ]
    assert any(
        rec.get("reason_code") == "feature_snapshot_evidence_unresolved"
        and "disagrees" in rec.get("detail", "")
        for rec in recs
    )


def test_feature_snapshot_inline_exact_bytes(full_run):
    wiring, results, runs_dir, data_dir, *_ = full_run
    assert _by_name(results, "MP3 feature snapshot 行内精确字节+自校验 hash").ok
    fs = (
        data_dir
        / "replay-bundles"
        / wiring.bundle_id
        / "inputs"
        / "football-feature-snapshot.json"
    )
    body = json.loads(fs.read_bytes())
    assert body["fixture_id"] == wiring.fixture
    assert body["payload_hash"]


def test_settlement_label_hash_chain_and_bundle_immutable(full_run):
    wiring, results, runs_dir, data_dir, *_ = full_run
    assert _by_name(results, "settlement label 追加+哈希链验证通过").ok
    assert _by_name(results, "label 追加后 bundle 字节不变").ok
    label_dir = data_dir / ".labels" / wiring.bundle_id
    assert label_dir.is_dir()


def test_retrieval_semantics_preserved(full_run):
    _, results, *_ = full_run
    assert _by_name(
        results, "MP4 context_manifest 独立证据落 inputs/context-manifest/"
    ).ok
    assert _by_name(
        results,
        "MP4 manifest.retrieval_refs 不含 context-manifest (空 manifest 不翻转)",
    ).ok
    assert _by_name(results, "MP5 readiness assembled_partial 不达 FULL").ok
    assert _by_name(results, "MP5 缺检索内容仍被如实报告").ok
