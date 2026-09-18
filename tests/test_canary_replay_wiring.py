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
    wiring, results, runs_dir, data_dir, _db = full_run
    assert _by_name(
        results, "MP4 context_manifest 独立证据落 inputs/context-manifest/"
    ).ok
    assert _by_name(
        results,
        "MP4 manifest.retrieval_refs 不含 context-manifest (references-only 不计入)",
    ).ok
    # #236 PR-C3：canary 携带生产同构检索字节 → retrieval_refs 非空、
    # inputs/context/ 绑定、readiness 不再报告缺检索内容；
    # assembled_partial 仍不达 FULL（诚实降级语义不放松）。
    assert _by_name(
        results, "MP5 检索字节入包 inputs/context/ + retrieval_refs 非空"
    ).ok
    assert _by_name(results, "MP5 readiness assembled_partial 不达 FULL").ok
    assert _by_name(results, "MP5 捕获字节后不再报告缺检索内容").ok
    bundle_ctx = (
        data_dir / "replay-bundles" / wiring.bundle_id / "inputs" / "context"
    )
    assert any(bundle_ctx.rglob("*.bin")), "检索 blob 应入包"


# ---------- P2-1: guard_write 白名单收窄 ----------


def _wiring(tmp_path):
    return CanaryWiring(
        prefix="canary-t263",
        runs_dir=tmp_path / "runs",
        data_dir=tmp_path / "data",
        db_path=tmp_path / "football.db",
    )


def test_guard_write_allows_strategy_plans_scoped_to_run_id(tmp_path):
    """P2-1：strategy-plans 允许根内，目录名必须含 run_id（prefix 派生）。"""
    w = _wiring(tmp_path)
    good = (
        tmp_path
        / "runs"
        / "capture"
        / "strategy-plans"
        / f"t24-{w.run_id}-strategy-plan-a"
    )
    w.guard_write(good / "strategy-plan.json")  # 不抛
    # 他人（非 canary run 派生）的 sidecar 目录被拒
    with pytest.raises(CanaryNamespaceError, match="strategy-plan"):
        w.guard_write(
            tmp_path / "runs" / "capture" / "strategy-plans" / "t24-real-run-x"
        )


def test_guard_write_bundles_and_labels_scoped_to_derived_ids(tmp_path):
    """P2-1：replay-bundles/.labels 整目录根内限 prefix 派生 bundle_id。"""
    w = _wiring(tmp_path)
    for root in ("replay-bundles", ".labels"):
        # 派生 bundle_id 允许
        w.guard_write(tmp_path / "data" / root / w.bundle_id / "manifest.json")
        w.guard_write(tmp_path / "data" / root / w.bundle_id2 / "label-0001.json")
        # 任意其他 bundle id 被拒（fail-closed）
        with pytest.raises(CanaryNamespaceError, match="bundle id"):
            w.guard_write(tmp_path / "data" / root / "T24-real-market-x-a1" / "m")


# ---------- P3-1: mkdir 等效 guard ----------


def test_guard_mkdir_rejects_escape(tmp_path):
    """P3-1：根目录 mkdir 必须过等效 guard，逃逸拒绝。"""
    w = _wiring(tmp_path)
    w._guard_mkdir(w.runs_dir)  # 允许根本身的祖先，不抛
    w._guard_mkdir(w.data_dir)
    with pytest.raises(CanaryNamespaceError, match="mkdir"):
        w._guard_mkdir(tmp_path / "elsewhere")


# ---------- P2-2: _align fail-loud ----------


def test_align_fails_loud_when_constructor_literals_change(tmp_path, monkeypatch):
    """P2-2：tests 构造器字面量变更时 _align 必须报错，不得静默失效。"""
    import test_replay_capture

    original = test_replay_capture._forecast_bytes

    def mutated(market_id: str, snapshot_id: int) -> bytes:
        blob = json.loads(original(market_id, snapshot_id))
        blob["lineage_key"] = "m003-T24-b9"  # 模拟 fixture 变更后旧字面量失配
        return json.dumps(blob).encode()

    monkeypatch.setattr(test_replay_capture, "_forecast_bytes", mutated)
    w = _wiring(tmp_path)
    with pytest.raises(CanaryNamespaceError, match="_align 未生效"):
        w.run()


# ---------- P3-4: check FAIL → exit 1 ----------


def test_main_returns_1_when_any_check_fails(tmp_path, capsys, monkeypatch):
    """P3-4：任一 check FAIL 时报告 FAIL 且退出码 1。

    直接篡改 bundle 字节会触发上游 verify 的硬异常（write-once/哈希链
    fence 的设计行为），因此这里以确定性方式注入一个失败 check，回归
    「报告 FAIL → _summary → exit 1」这条通路本身。
    """
    import scripts.canary_replay_wiring as crw

    monkeypatch.setattr(
        crw,
        "run_canary",
        lambda **kw: [crw.CheckResult("注入的失败检查", False, "tampered")],
    )
    rc = crw.main(["--prefix", "canary-t263"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "❌ 注入的失败检查" in out
    assert "FAILED: ['注入的失败检查']" in out
