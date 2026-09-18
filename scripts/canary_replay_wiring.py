#!/usr/bin/env python
"""Replay-wiring canary recipe, productized (issue #263).

固化 #249/#259 两次生产合成 canary 的执行配方：真实生产 wiring
（直接调用 ``trader.replay.pipeline_hooks`` 的生产挂载点函数）+
合成 canary 身份（全量标识落在 ``--prefix`` 命名空间内）。

五个挂载点全部打穿：
  MP1  T2 dispatch capture        (persist_t2_dispatch_capture)
  MP2  strategy plan sidecar      (persist_strategy_plan_capture，双 plan
                                   + write-once 幂等 + 字节冲突毒化演示)
  MP3  feature snapshot 决策时精确字节
       (receipt→envelope input_ref→warehouse 行内 payload_json+payload_hash，
        附「错 hash → journal 拒绝」篡改演示)
  MP4  context_manifest 独立证据  (inputs/context-manifest/，不计 retrieval_refs)
  MP5  retrieval content 语义     (生产同构检索字节入包，retrieval_refs 非空；
                                   references-only context_manifest 仍不翻转
                                   has_retrieval_content)

外加：settlement label 追加 + 哈希链验证 + bundle 字节不变断言。

PR-C3 扩展位（已随 #236 PR-C3 接线）：retrieval 生产端字节捕获
（``capture_retrieval`` 挂载点，生产端 ``persist_retrieval_capture``）
——见 :func:`_capture_retrieval_extension_point`。canary 预写生产同构
sidecar 检索 blob，把 readiness 语义检查从「空 manifest 不翻转」升级为
「捕获字节入包 + manifest.retrieval_refs 非空 + 不再报告缺检索内容」。

安全护栏（fail-closed）：
  * 所有写入路径必须落在 ``<prefix>`` 命名空间内（runs/<prefix>-*/，
    runs/capture/<prefix>-*/，data/replay-bundles/T24-<prefix>-*，
    data/.labels/<prefix>-*，warehouse 中 fixture_id/comp/team 均带前缀）；
  * 只写 runs/capture、data/replay-bundles、data/.labels 与 warehouse 的
    canary 合成 fixture 行，绝不触碰真实市场数据；
  * guard_write 是白名单断言检查（非沙箱）：replay-bundles/.labels 整目录
    根内限 prefix 派生 bundle_id，strategy-plans 根内限 run_id 派生目录；
  * 本脚本依赖完整 monorepo checkout（复用 tests/test_replay_capture 构造器）；
  * ``--dry-run`` 只打印将要写入的路径与动作，零写入。

用法（生产 canary，默认前缀 ``canary``）::

    python scripts/canary_replay_wiring.py

隔离命名空间 + 自定义落点::

    python scripts/canary_replay_wiring.py --prefix canary-prXXX \
        --repo-sha "$(git rev-parse HEAD)"

干跑（零写入）::

    python scripts/canary_replay_wiring.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT / "tests"))  # 复用 test_replay_capture 构造器

DECISION_AT = "2026-09-18T01:00:00Z"


def _default_repo_sha() -> str:
    """默认取当前 checkout 的 HEAD sha（bundle 要求 40-hex git sha）。"""
    import subprocess

    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        return out.stdout.strip()
    except Exception:  # noqa: BLE001 — 无 git 环境时回退全零占位
        return "0" * 40


REPO_SHA_DEFAULT: str | None = None  # None → 运行时 git rev-parse HEAD


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    evidence: list[str] = field(default_factory=list)


class CanaryNamespaceError(RuntimeError):
    """写入路径逃逸出 canary 命名空间 — fail-closed 拒绝。"""


def _capture_retrieval_extension_point(
    self: CanaryWiring, sidecar_dir: Path
) -> Path | None:
    """PR-C3 retrieval 生产端字节捕获扩展位（issue #263 / #236）.

    ``capture_retrieval`` 挂载点已随 #236 PR-C3 入库（生产端
    :func:`persist_retrieval_capture` 在 dispatch 返回时冻结专家
    session 的检索字节，bundle 端在 begin_v2_decision_capture 里把
    sidecar ``retrieval/`` 下的内容寻址 blob 绑定为
    ``inputs/context/`` + ``retrieval_refs``）。canary 在此补验：
    按**生产同构布局**预写一个合成检索 blob（每 digest 独占子目录
    ``retrieval/<sha>/<sha>.bin`` + 同目录 ``<sha>.json`` meta，
    #236 PR-C3 review P1-1 的多 blob 布局），随后真实走
    capture_v2_decision_bundle
    解析链，验证 retrieval_refs 非空、hash 绑定、readiness 不再因
    缺检索内容降级（见 MP4/MP5 检查）。

    护栏语义不放松：references-only 的 context_manifest 仍不计入
    retrieval_refs（见 MP4 检查）——只有真实捕获字节才能翻转
    has_retrieval_content。
    """
    import hashlib

    content = f"canary-retrieval-bytes-{self.prefix}".encode()
    digest = hashlib.sha256(content).hexdigest()
    ret_dir = sidecar_dir / "retrieval" / digest
    self.guard_write(ret_dir)
    if self.dry_run:
        self.planned.extend(
            [("write", ret_dir / f"{digest}.bin"),
             ("write", ret_dir / f"{digest}.json")]
        )
        return None
    ret_dir.mkdir(parents=True, exist_ok=True)
    (ret_dir / f"{digest}.bin").write_bytes(content)
    (ret_dir / f"{digest}.json").write_text(
        json.dumps(
            {
                "tool": "web_search",
                "query": f"{self.prefix} synthetic retrieval",
                "url": None,
                "fetched_at": DECISION_AT,
                "dispatch_id": self.dispatch,
                "attempt": 1,
                "sha256": digest,
                "bytes": len(content),
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    return ret_dir / f"{digest}.bin"


class CanaryWiring:
    """一次 canary 合成运行的完整配方（可参数化、可干跑）。"""

    def __init__(
        self,
        *,
        prefix: str = "canary",
        runs_dir: Path | None = None,
        data_dir: Path | None = None,
        db_path: Path | None = None,
        repo_sha: str | None = None,
        dry_run: bool = False,
    ) -> None:
        if not prefix or not prefix.replace("-", "").replace("_", "").isalnum():
            raise CanaryNamespaceError(
                f"非法 canary 前缀 {prefix!r}：须为字母数字/-/_ 且非空"
            )
        self.prefix = prefix
        self.dry_run = dry_run
        self.repo_sha = repo_sha or _default_repo_sha()
        # 全部合成标识统一由前缀派生（#249/#259 配方）
        self.run_id = f"{prefix}-wiring"
        self.mkt = f"{prefix}-wiring-canary-mkt"
        self.mkt2 = f"{prefix}-wiring-canary-mkt2"
        self.lineage = f"{self.run_id}:canary-mkt"
        self.lineage2 = f"{self.run_id}:canary-mkt2"
        self.cand = "candA"
        self.task = f"{self.run_id}-t24-{self.cand}"
        self.dispatch = f"d-{prefix}"
        self.dispatch_bad = f"d-{prefix}-bad"
        self.fixture = f"{prefix}-wiring-fx1"
        self.comp = f"{prefix}-wiring-comp"
        self.home = f"{prefix}-wiring-home"
        self.away = f"{prefix}-wiring-away"
        self.bundle_id = f"T24-{self.mkt}-{self.lineage.replace(':', '-')}-a1".replace(
            ":", "-"
        )
        self.bundle_id2 = f"T24-{self.mkt2}-{self.lineage2.replace(':', '-')}-a1"
        self.results: list[CheckResult] = []
        self.planned: list[tuple[str, Path]] = []

        from trader.football.warehouse import resolve_football_db_path

        self.runs_dir = (runs_dir or (_REPO_ROOT / "runs")).resolve()
        self.data_dir = (data_dir or (_REPO_ROOT / "data")).resolve()
        self.db_path = (db_path or resolve_football_db_path(None)).resolve()

    # ---------- 安全护栏 ----------

    def _allowed_roots(self) -> list[Path]:
        # 白名单根（见 guard_write 的边界说明）：
        #   * runs/<run_id>、runs/capture/<run_id>          — 前缀派生命名空间
        #   * runs/capture/strategy-plans/<phase>-<slug>   — MP2 生产 hook 真实落点
        #     （slug 由 plan 在 runs 树内的相对路径派生 → 必含 run_id/prefix，
        #      guard_write 对该根加目录名前缀断言）
        #   * data/replay-bundles、data/.labels            — 整目录根，但
        #     guard_write 断言一级子路径必须是 prefix 派生的 bundle_id
        #   * warehouse db — 只允许 canary fixture 行（id 白名单见 guard_namespace）
        return [
            (self.runs_dir / self.run_id).resolve(),
            (self.runs_dir / "capture" / self.run_id).resolve(),
            (self.runs_dir / "capture" / "strategy-plans").resolve(),
            (self.data_dir / "replay-bundles").resolve(),
            (self.data_dir / ".labels").resolve(),
            # warehouse：只允许 canary fixture 行（upsert/record 按 id 白名单，
            # DB 文件本身必须是显式传入或生产默认路径）
            self.db_path,
        ]

    def _assert_root_scope(self, root: Path, resolved: Path) -> None:
        """对匹配到的允许根做根内 id 收窄断言（P2-1）."""
        rel = resolved.relative_to(root).parts
        if root.name in ("replay-bundles", ".labels"):
            # replay-bundles / .labels 允许的是整目录根：断言一级子路径
            # 必须以 prefix 派生的 bundle_id 开头，任何其他 bundle id 拒绝
            allowed_ids = {self.bundle_id, self.bundle_id2}
            if rel and rel[0] not in allowed_ids:
                raise CanaryNamespaceError(
                    f"canary 写入 {resolved} 的 bundle id {rel[0]!r} 非 prefix "
                    f"{self.prefix!r} 派生（允许 {sorted(allowed_ids)}）"
                )
        elif root.name == "strategy-plans":
            # MP2 sidecar 目录名 <phase>-<slug>，slug 派生自 runs 树内 plan
            # 路径 → 必含 run_id（即含 prefix），否则拒绝
            if rel and self.run_id not in rel[0]:
                raise CanaryNamespaceError(
                    f"canary 写入 {resolved} 的 strategy-plan 目录 {rel[0]!r} "
                    f"未落在 run_id {self.run_id!r} 派生命名空间内"
                )

    def guard_write(self, path: Path) -> None:
        """断言写入路径在 canary 命名空间允许的根之内，否则 fail-closed。

        边界说明（review P2-1）：guard 是**白名单断言检查**（caller 在写
        前显式过 guard），不是沙箱——它不能拦截绕过本函数的写入。其覆盖
        边界：本脚本自身的全部写入（含 mkdir，见 ``_guard_mkdir``）必须
        先过 guard；生产 hook 在 guard 之后的自身落盘由 pipeline_hooks 的
        write-once fence（conflict poison）保护，不在本 guard 的职责内。
        """
        if self.dry_run:
            self.planned.append(("write", path))
            return
        resolved = path.resolve()
        roots = self._allowed_roots()
        for root in roots:
            if resolved == root or root in resolved.parents:
                self._assert_root_scope(root, resolved)
                return
        raise CanaryNamespaceError(
            f"canary 写入路径逃逸 {resolved} 不在允许根 {[str(r) for r in roots]}"
        )

    def _guard_mkdir(self, d: Path) -> None:
        """mkdir 前的等效 guard（P3-1）：目录必须是允许根本身或其祖先。"""
        resolved = d.resolve()
        for root in self._allowed_roots():
            if resolved == root or resolved in root.parents:
                return
        raise CanaryNamespaceError(
            f"canary mkdir 路径逃逸 {resolved}：不是任何允许根或其祖先"
        )

    def guard_namespace(self) -> None:
        """全部合成标识必须携带 canary 前缀；warehouse fixture 行同理。"""
        ids = [
            self.run_id,
            self.mkt,
            self.mkt2,
            self.lineage,
            self.lineage2,
            self.task,
            self.fixture,
            self.comp,
            self.home,
            self.away,
            self.bundle_id,
            self.bundle_id2,
        ]
        bad = [i for i in ids if self.prefix not in i]
        if bad:
            raise CanaryNamespaceError(f"合成标识未带前缀 {self.prefix!r}: {bad}")
        # 绝不触碰 canary-pr249 / canary-pr259 既有证据与真实数据命名空间：
        # 派生标识只允许出现在 <prefix>-* 树内（由 guard_write 路径断言兜底）。

    def check(
        self, name: str, ok: bool, detail: str = "", evidence: list[str] | None = None
    ) -> None:
        self.results.append(CheckResult(name, bool(ok), detail, evidence or []))
        print(
            f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else "")
        )

    # ---------- 配方 ----------

    def dry_run_plan(self) -> list[CheckResult]:
        """--dry-run：只打印将要写入的路径与动作，零写入。"""
        roots = self._allowed_roots()
        print(f"dry-run: prefix={self.prefix} repo_sha={self.repo_sha}")
        for root in roots:
            print(f"  [would-write-under] {root}")
        planned = [
            ("write-once sidecar", self.runs_dir / self.run_id / "strategy"),
            ("write-once sidecar (T2)", self.runs_dir / self.run_id / "strategy"),
            (
                "write-once sidecar",
                self.runs_dir
                / "capture"
                / self.run_id
                / "t2-dispatch"
                / self.mkt
                / "attempt-1",
            ),
            ("canary fixture 行", self.db_path),
            (
                "dispatch sidecar",
                self.runs_dir / "capture" / self.run_id / "t24-dispatch",
            ),
            ("bundle 发布", self.data_dir / "replay-bundles" / self.bundle_id),
            (
                "bundle 发布（错 hash 演示）",
                self.data_dir / "replay-bundles" / self.bundle_id2,
            ),
            ("settlement labels 追加", self.data_dir / ".labels" / self.bundle_id),
        ]
        for action, path in planned:
            print(f"  [would-do] {action}: {path}")
        print("dry-run: 零写入，未调用任何生产挂载点。")
        return [
            CheckResult(
                "dry-run 零写入",
                True,
                "只打印路径，未写入",
                [str(p) for _, p in planned],
            )
        ]

    def run(self) -> list[CheckResult]:
        self.guard_namespace()
        if self.dry_run:
            return self.dry_run_plan()

        # 生产挂载点（真实 wiring）。
        # P3-2 monorepo 依赖边界：canary 脚本不是独立产物——它直接复用
        # 仓库 tests/ 目录下 test_replay_capture.py 的合成载荷构造器
        # （sys.path 注入 tests/），因此运行前提是完整 monorepo checkout
        # （tests 目录必须存在）。import 失败时给出清晰提示而非裸 ImportError。
        try:
            from test_replay_capture import (
                _counterfactual_bytes,
                _forecast_bytes,
                _snapshot_bytes,
            )
        except ImportError as exc:  # pragma: no cover — 防御性提示
            raise RuntimeError(
                "canary 依赖 monorepo 的 tests/test_replay_capture.py 合成载荷"
                "构造器（tests/ 目录必须随仓库存在）；import 失败说明当前不是"
                f"完整 checkout 或 sys.path 异常: {exc}"
            ) from exc

        from trader.delegation import (
            DelegationRecord,
            DelegationStatus,
            append_delegation_record,
        )
        from trader.football.features import feature_snapshot_hash
        from trader.football.timeutil import canonical_utc
        from trader.football.warehouse import (
            FOOTBALL_DB_ENV,
            FootballWarehouse,
            guard_live_football_db,
        )
        from trader.replay.capture import verify_settlement_labels
        from trader.replay.contract import BundleStore
        from trader.replay.pipeline_hooks import (
            capture_settlement_label,
            capture_v2_decision_bundle,
            persist_dispatch_capture,
            persist_raw_producer_response,
            persist_strategy_plan_capture,
            persist_t2_dispatch_capture,
            read_capture_failures,
        )

        # P3-3：pipeline_hooks 的只读 evidence 查询走 env 解析 db 路径，
        # 且生产 hook **不支持 env/db_path 传参**（内部 resolve_football_db_path(None)
        # 只读 os.environ）——因此这里必须临时改写全局 env，但把窗口缩到
        # 最小（仅包住 _run_body）并在 finally 中恢复原值/删除。
        prior_env = os.environ.get(FOOTBALL_DB_ENV)
        if prior_env != str(self.db_path):
            os.environ[FOOTBALL_DB_ENV] = str(self.db_path)
        try:
            return self._run_body(
                append_delegation_record=append_delegation_record,
                DelegationRecord=DelegationRecord,
                DelegationStatus=DelegationStatus,
                verify_settlement_labels=verify_settlement_labels,
                BundleStore=BundleStore,
                capture_settlement_label=capture_settlement_label,
                capture_v2_decision_bundle=capture_v2_decision_bundle,
                persist_dispatch_capture=persist_dispatch_capture,
                persist_raw_producer_response=persist_raw_producer_response,
                persist_strategy_plan_capture=persist_strategy_plan_capture,
                persist_t2_dispatch_capture=persist_t2_dispatch_capture,
                read_capture_failures=read_capture_failures,
                feature_snapshot_hash=feature_snapshot_hash,
                canonical_utc=canonical_utc,
                FootballWarehouse=FootballWarehouse,
                guard_live_football_db=guard_live_football_db,
                forecast_bytes=_forecast_bytes,
                counterfactual_bytes=_counterfactual_bytes,
                snapshot_bytes=_snapshot_bytes,
            )
        finally:
            if prior_env is None:
                os.environ.pop(FOOTBALL_DB_ENV, None)
            else:
                os.environ[FOOTBALL_DB_ENV] = prior_env

    def _run_body(self, **fn) -> list[CheckResult]:
        def _align(obj, lineage: str):
            """把测试构造器里圆化的 lineage/decision_at 改写成 canary 命名空间。"""
            if isinstance(obj, dict):
                return {
                    k: (
                        lineage
                        if k == "lineage_key" and v == "m002-T24-a1"
                        else DECISION_AT
                        if k == "decision_at" and v == "2026-09-16T09:00:00Z"
                        else _align(v, lineage)
                    )
                    for k, v in obj.items()
                }
            if isinstance(obj, list):
                return [_align(x, lineage) for x in obj]
            return obj

        def _aligned(obj, lineage: str):
            """_align + fail-loud 断言（P2-2）：替换未生效即抛错。

            _align 依赖 tests/test_replay_capture 构造器中的字面量
            （"m002-T24-a1" / "2026-09-16T09:00:00Z"）；fixture 一旦变更，
            字面量替换会静默失效 → bundle 身份错乱。这里在改写后断言
            产物确含 canary lineage 与决策时刻，杜绝静默耦合。
            """
            out = _align(obj, lineage)
            blob = json.dumps(out)
            if lineage not in blob or DECISION_AT not in blob:
                raise CanaryNamespaceError(
                    f"_align 未生效：构造器产物不含 canary lineage "
                    f"{lineage!r} 或决策时刻 {DECISION_AT!r}（tests/"
                    "test_replay_capture 构造器字面量已变更？）"
                )
            return out

        def _fc(mkt: str, sid: int, lineage: str) -> bytes:
            return json.dumps(
                _aligned(json.loads(fn["forecast_bytes"](mkt, sid)), lineage)
            ).encode()

        def _cf(mkt: str, sid: int, lineage: str):
            return _aligned(json.loads(fn["counterfactual_bytes"](mkt, sid)), lineage)[
                "rows"
            ]

        def _sn(mkt: str, sid: int):
            return json.loads(fn["snapshot_bytes"](mkt, sid))

        runs, data = self.runs_dir, self.data_dir
        # P3-1：根目录 mkdir 同样过等效 guard（不允许任何写入绕过护栏）
        self._guard_mkdir(runs)
        self._guard_mkdir(data)
        runs.mkdir(parents=True, exist_ok=True)
        data.mkdir(parents=True, exist_ok=True)

        # ===== MP2: strategy plan sidecar（双 plan + 毒化演示）=====
        plan_a = runs / self.run_id / "strategy" / "plan-a.json"
        plan_b = runs / self.run_id / "strategy" / "plan-b.json"
        plan_c = runs / self.run_id / "strategy" / "plan-c.json"
        self.guard_write(plan_a)
        self.guard_write(plan_b)
        plan_a.parent.mkdir(parents=True, exist_ok=True)
        plan_a.write_text(
            json.dumps({"canary": self.prefix, "plan": "A", "stake": "0.01"}, indent=2)
        )
        plan_b.write_text(
            json.dumps({"canary": self.prefix, "plan": "B", "stake": "0.02"}, indent=2)
        )
        sa = fn["persist_strategy_plan_capture"](
            runs_dir=runs, phase="T24", plan_path=plan_a
        )
        sb = fn["persist_strategy_plan_capture"](
            runs_dir=runs, phase="T2", plan_path=plan_b
        )
        self.check(
            "MP2 plan sidecar 路径独立",
            sa
            and sb
            and sa != sb
            and sa.parent.name.startswith("t24-")
            and sb.parent.name.startswith("t2-"),
            f"{sa} | {sb}",
            [str(sa), str(sb)],
        )
        self.check(
            "MP2 planA 字节精确回读",
            bool(sa and sa.read_bytes() == plan_a.read_bytes()),
        )
        self.check(
            "MP2 planB 字节精确回读",
            bool(sb and sb.read_bytes() == plan_b.read_bytes()),
        )
        sa2 = fn["persist_strategy_plan_capture"](
            runs_dir=runs, phase="T24", plan_path=plan_a
        )
        self.check("MP2 write-once 幂等(同字节 no-op)", sa2 == sa)
        # 冲突围栏演示：同 plan 改字节 → poison + 异常
        self.guard_write(plan_c)
        plan_c.write_text('{"canary":"' + self.prefix + '","plan":"C1"}')
        sc = fn["persist_strategy_plan_capture"](
            runs_dir=runs, phase="T24", plan_path=plan_c
        )
        plan_c.write_text('{"canary":"' + self.prefix + '","plan":"C2-CONFLICT"}')
        poisoned = False
        try:
            fn["persist_strategy_plan_capture"](
                runs_dir=runs, phase="T24", plan_path=plan_c
            )
        except Exception:  # noqa: BLE001 — 演示围栏抛错
            poisoned = True
        self.check(
            "MP2 冲突围栏(不同字节→poison+拒绝)",
            poisoned and (sc.parent / "conflict.json").is_file(),
            evidence=[str(sc.parent / "conflict.json")],
        )

        # ===== MP1: T2 dispatch capture =====
        self.guard_write(
            runs / "capture" / self.run_id / "t2-dispatch" / self.mkt / "attempt-1"
        )
        t2dir = fn["persist_t2_dispatch_capture"](
            runs_dir=runs,
            run_id=self.run_id,
            workflow_id=self.run_id,
            market_id=self.mkt,
            attempt=1,
            prompt=f"canary-t2-claim-prompt-{self.prefix}: escalate research for candA",
            command=f"python trader.py daily-execute --run {self.run_id}",
            scheduled_for="2026-09-18T02:00:00+00:00",
            lease_expires_at="2026-09-18T02:15:00+00:00",
        )
        ident = json.loads((t2dir / "identity.json").read_bytes())
        self.check(
            "MP1 t2-dispatch 落点+identity",
            t2dir
            and t2dir.resolve()
            == (
                runs / "capture" / self.run_id / "t2-dispatch" / self.mkt / "attempt-1"
            ).resolve()
            and (t2dir / "prompt-message.bin").read_bytes()
            == (
                f"canary-t2-claim-prompt-{self.prefix}: escalate research for candA"
            ).encode()
            and ident["kind"] == "t2_dispatch_claim"
            and ident["run_id"] == self.run_id
            and ident["attempt"] == 1
            and ident["market_id"] == self.mkt,
            str(t2dir),
            [str(t2dir / "identity.json")],
        )

        # ===== MP3 前置: 生产 warehouse 写入 canary 合成行 =====
        self.guard_write(self.db_path)
        db = fn["guard_live_football_db"](self.db_path)
        wh = fn["FootballWarehouse"].open(db)
        wh.upsert_competition(
            self.comp,
            f"{self.prefix} Canary League",
            kind="league",
            country="Canary",
            tier=9,
            now="2026-09-17T12:00:00+00:00",
        )
        for t in (self.home, self.away):
            wh.upsert_team(t, t.title(), "Canary", now="2026-09-17T12:00:00+00:00")
        wh.upsert_fixture(
            self.fixture,
            self.comp,
            "2026-09-20T19:00:00+00:00",
            self.home,
            self.away,
            provider="canary",
            provider_fixture_id=self.fixture,
            provider_observed_at="2026-09-17T12:00:00+00:00",
            now="2026-09-17T12:00:00+00:00",
            season="2026-27",
            occurrence_key=f"{self.prefix}-wiring",
        )
        cutoff = fn["canonical_utc"](DECISION_AT)
        payload = {
            "schema_version": 1,
            "fixture_id": self.fixture,
            "decision_at": cutoff,
            "kickoff_at": "2026-09-20T19:00:00+00:00",
            "home": {"team_id": self.home, "elo": None, "recent_form": None},
            "away": {"team_id": self.away, "elo": None, "recent_form": None},
            "injuries": None,
            "lineups": None,
            "canary_note": f"synthetic {self.prefix} decision-time exact bytes",
        }
        payload["payload_hash"] = fn["feature_snapshot_hash"](payload)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        wh.record_feature_snapshot(
            fixture_id=self.fixture,
            decision_at=cutoff,
            payload_hash=payload["payload_hash"],
            payload_json=canonical,
            now=cutoff,  # 幂等重放安全
        )
        wh.close()
        self.check("MP3 前置 warehouse canary 行", db.is_file(), str(db), [str(db)])

        # ===== T24 dispatch sidecar（input_refs + context_manifest）=====
        deleg_path = runs / self.run_id / "delegations.jsonl"
        self.guard_write(deleg_path)
        fn["append_delegation_record"](
            fn["DelegationRecord"](
                task_id=self.task,
                phase="t24_research",
                subject_id=self.cand,
                run_id=self.run_id,
                workflow_id=self.run_id,
                dispatch_id=self.dispatch,
                attempt=1,
                requested_model="kimi/k3",
                effective_model="kimi/k3",
                status=fn["DelegationStatus"].COMPLETED_VALID,
                validation_result="valid",
                research_regime="B",
                feature_snapshot_status="ok",
            ),
            deleg_path,
        )
        envelope_body = {
            "task_id": self.task,
            "input_refs": [
                {
                    "type": "football_feature_snapshot_v1",
                    "fixture_id": self.fixture,
                    "decision_at": cutoff,
                    "payload_hash": payload["payload_hash"],
                }
            ],
            "context_manifest": {
                "queries": [],
                "tools": [f"{self.prefix}-refs-only"],
                "refs": [],
            },
            "canary": f"{self.prefix}-merge",
        }
        env_path = runs / self.run_id / f"env-{self.dispatch}.json"
        msg_path = runs / self.run_id / f"msg-{self.dispatch}.bin"
        self.guard_write(env_path)
        self.guard_write(msg_path)
        env_path.parent.mkdir(parents=True, exist_ok=True)
        env_path.write_bytes(
            (
                "# delegation envelope (canary)\n"
                + json.dumps(envelope_body, indent=2, sort_keys=True)
            ).encode()
        )
        msg_path.write_bytes(f"canary-prompt-bytes-{self.prefix}".encode())
        d1 = fn["persist_dispatch_capture"](
            runs_dir=runs,
            run_id=self.run_id,
            task_id=self.task,
            envelope_path=env_path,
            message_path=msg_path,
            requested_model="kimi/k3",
            effective_model="kimi/k3",
            fallback_used=False,
            attempt=1,
            dispatch_id=self.dispatch,
        )
        rr = fn["persist_raw_producer_response"](
            runs_dir=runs,
            run_id=self.run_id,
            task_id=self.task,
            dispatch_id=self.dispatch,
            attempt=1,
            raw=json.dumps(
                {"canary": self.prefix, "producer": "synthetic-k3", "stdout": "exact"}
            ).encode(),
        )
        self.check(
            "T24 sidecar + raw producer response",
            d1.is_dir()
            and rr is not None
            and (d1 / "raw-producer-response.bin").is_file(),
            str(d1),
            [str(d1)],
        )
        # PR-C3 扩展位接线：生产同构的合成检索 blob，随 sidecar 进入
        # capture_v2_decision_bundle 的 retrieval 解析链（见 MP5）。
        _ret_blob = _capture_retrieval_extension_point(self, d1)

        # ===== MP3+MP4+MP5: capture_v2_decision_bundle 走真实解析链 =====
        bundle_root = data / "replay-bundles" / self.bundle_id
        self.guard_write(bundle_root)
        ok = fn["capture_v2_decision_bundle"](
            runs_dir=runs,
            store_root=data,
            research_run_id=self.run_id,
            market_id=self.mkt,
            lineage_key=self.lineage,
            decision_at=DECISION_AT,
            decision_cutoff="2026-09-20T18:30:00+00:00",
            research_regime="B",
            repo_sha=self.repo_sha,
            workflow_id=self.run_id,
            candidate_key=self.cand,
            dispatch_id=self.dispatch,
            attempt=1,
            research_json=b'{"forecast_probabilities":{}}',
            forecast_payload=_fc(self.mkt, 4259, self.lineage),
            counterfactual_rows=_cf(self.mkt, 4259, self.lineage),
            market_snapshot=_sn(self.mkt, 4259),
            snapshot_id=4259,
            config_bytes=b'{"kelly_discount":"0.25"}',
            strategy_bytes=b'{"strategy":"football_1x2"}',
            sizing_bytes=b'{"tick_size":"0.01"}',
            risk_snapshot_bytes=b'{"equity":"1000"}',
            calibration_version=f"{self.prefix}-wiring",
            research_schema_bytes=b'{"type":"object","required":["forecast_probabilities"]}',
        )
        self.check(
            "bundle 发布于 data/replay-bundles",
            ok and bundle_root.is_dir(),
            self.bundle_id,
            [str(bundle_root)],
        )
        store = fn["BundleStore"](data)
        manifest = store.verify_bundle(self.bundle_id)  # 字节级验证

        # MP3: feature snapshot = 决策时行内精确字节
        fs_path = bundle_root / "inputs" / "football-feature-snapshot.json"
        self.check(
            "MP3 feature snapshot 行内精确字节+自校验 hash",
            fs_path.is_file()
            and fs_path.read_bytes() == canonical.encode()
            and manifest.feature_snapshot is not None
            and manifest.feature_snapshot.build_status == "ok"
            and json.loads(fs_path.read_bytes())["payload_hash"]
            == payload["payload_hash"],
            evidence=[str(fs_path)],
        )

        # MP4: context_manifest 独立证据，不计 retrieval_refs（护栏不
        # 放松：references-only manifest 永不翻转 has_retrieval_content）
        cm_files = [
            f for f in manifest.files if f.path.startswith("inputs/context-manifest/")
        ]
        self.check(
            "MP4 context_manifest 独立证据落 inputs/context-manifest/",
            len(cm_files) == 1,
            cm_files[0].path if cm_files else "none",
            [str(bundle_root / cm_files[0].path)] if cm_files else [],
        )
        self.check(
            "MP4 manifest.retrieval_refs 不含 context-manifest (references-only 不计入)",  # noqa: E501
            all(
                "context-manifest" not in (r.path or "")
                for r in manifest.retrieval_refs
            ),
            f"retrieval_refs={len(manifest.retrieval_refs)}",
        )

        # delegation receipt + raw response 入包
        files_p = [f.path for f in manifest.files]
        self.check(
            "MP-extra delegation receipt 入包",
            "outputs/delegation-receipt.json" in files_p,
        )
        self.check(
            "MP-extra raw producer response 入包",
            "outputs/raw-producer-response.bin" in files_p,
        )

        # MP5: retrieval 语义（PR-C3 扩展位已接线：生产同构检索字节入包）
        ctx_files = [
            f for f in manifest.files if f.path.startswith("inputs/context/")
        ]
        self.check(
            "MP5 检索字节入包 inputs/context/ + retrieval_refs 非空",
            len(manifest.retrieval_refs) >= 1
            and len(ctx_files) >= 2,  # blob + 描述 json
            f"retrieval_refs={len(manifest.retrieval_refs)} ctx_files={len(ctx_files)}",
            [str(bundle_root / f.path) for f in ctx_files[:2]],
        )
        cls = store.readiness(self.bundle_id)
        self.check(
            "MP5 readiness assembled_partial 不达 FULL",
            "FULL" not in cls.level.value,
            f"level={cls.level.value}",
        )
        self.check(
            "MP5 捕获字节后不再报告缺检索内容",
            not any(
                "missing_retrieval_content" in str(r)
                for r in getattr(cls, "reasons", ()) or ()
            ),
            str(cls),
        )

        # ===== MP3 篡改演示（只读）：错 payload_hash → journal + 拒绝 =====
        bad_env = runs / self.run_id / f"env-{self.dispatch_bad}.json"
        bad_msg = runs / self.run_id / f"msg-{self.dispatch_bad}.bin"
        self.guard_write(bad_env)
        self.guard_write(bad_msg)
        fn["append_delegation_record"](
            fn["DelegationRecord"](
                task_id=self.task,
                phase="t24_research",
                subject_id=self.cand,
                run_id=self.run_id,
                workflow_id=self.run_id,
                dispatch_id=self.dispatch_bad,
                attempt=1,
                requested_model="kimi/k3",
                effective_model="kimi/k3",
                status=fn["DelegationStatus"].COMPLETED_VALID,
                validation_result="valid",
                research_regime="B",
                feature_snapshot_status="ok",
            ),
            deleg_path,
        )
        bad_body = dict(envelope_body)
        bad_body["task_id"] = self.task
        bad_body["input_refs"] = [
            dict(envelope_body["input_refs"][0], payload_hash="0" * 64)
        ]
        bad_env.write_bytes(
            (
                "# delegation envelope (canary bad)\n"
                + json.dumps(bad_body, indent=2, sort_keys=True)
            ).encode()
        )
        bad_msg.write_bytes(f"canary-prompt-bytes-{self.prefix}-bad".encode())
        fn["persist_dispatch_capture"](
            runs_dir=runs,
            run_id=self.run_id,
            task_id=self.task,
            envelope_path=bad_env,
            message_path=bad_msg,
            requested_model="kimi/k3",
            effective_model="kimi/k3",
            fallback_used=False,
            attempt=1,
            dispatch_id=self.dispatch_bad,
        )
        bundle_root2 = data / "replay-bundles" / self.bundle_id2
        self.guard_write(bundle_root2)
        ok2 = fn["capture_v2_decision_bundle"](
            runs_dir=runs,
            store_root=data,
            research_run_id=self.run_id,
            market_id=self.mkt2,
            lineage_key=self.lineage2,
            decision_at=DECISION_AT,
            decision_cutoff="2026-09-20T18:30:00+00:00",
            research_regime="B",
            repo_sha=self.repo_sha,
            workflow_id=self.run_id,
            candidate_key=self.cand,
            dispatch_id=self.dispatch_bad,
            attempt=1,
            research_json=b'{"forecast_probabilities":{}}',
            forecast_payload=_fc(self.mkt2, 4260, self.lineage2),
            counterfactual_rows=_cf(self.mkt2, 4260, self.lineage2),
            market_snapshot=_sn(self.mkt2, 4260),
            snapshot_id=4260,
            config_bytes=b'{"kelly_discount":"0.25"}',
            strategy_bytes=b'{"strategy":"football_1x2"}',
            sizing_bytes=b'{"tick_size":"0.01"}',
            risk_snapshot_bytes=b'{"equity":"1000"}',
            calibration_version=f"{self.prefix}-wiring",
            research_schema_bytes=b'{"type":"object","required":["forecast_probabilities"]}',
        )
        m2 = store.verify_bundle(self.bundle_id2)
        jrn = fn["read_capture_failures"](runs, self.run_id)
        hash_disagree = [
            r
            for r in jrn
            if r["reason_code"] == "feature_snapshot_evidence_unresolved"
            and "disagrees" in r["detail"]
        ]
        self.check(
            "MP3 篡改演示: hash 不符 → journal 拒绝且 bundle 不绑快照",
            ok2 and m2.feature_snapshot is None and len(hash_disagree) >= 1,
            hash_disagree[-1]["detail"][:120] if hash_disagree else "no journal record",
            [str(runs / "capture" / self.run_id / "failures.jsonl")],
        )

        # ===== settlement label: 追加 + 哈希链 + bundle 字节不变 =====
        def bundle_digest(bid: str) -> str:
            import hashlib

            h = hashlib.sha256()
            for p in sorted((data / "replay-bundles" / bid).rglob("*")):
                if p.is_file():
                    h.update(str(p.relative_to(data)).encode())
                    h.update(p.read_bytes())
            return h.hexdigest()

        before = bundle_digest(self.bundle_id)
        label_root = data / ".labels" / self.bundle_id
        self.guard_write(label_root)
        fn["capture_settlement_label"](
            store_root=data,
            bundle_id=self.bundle_id,
            label={
                "canary": True,
                "result": "draw",
                "settled_ids": [f"{self.prefix}-1"],
            },
            idempotent=True,
        )
        fn["capture_settlement_label"](
            store_root=data,
            bundle_id=self.bundle_id,
            label={
                "canary": True,
                "result": "home",
                "settled_ids": [f"{self.prefix}-1", f"{self.prefix}-2"],
            },
            idempotent=True,
        )
        labels = fn["verify_settlement_labels"](data, self.bundle_id)
        after = bundle_digest(self.bundle_id)
        self.check(
            "settlement label 追加+哈希链验证通过",
            len(labels) == 2
            and labels[0]["previous_label_sha256"] is None
            and labels[1]["previous_label_sha256"] is not None,
            evidence=[str(label_root)],
        )
        self.check("label 追加后 bundle 字节不变", before == after)

        return self.results


def run_canary(**kwargs) -> list[CheckResult]:
    """构造并执行一次 canary（模块入口，供测试/CLI 复用）。"""
    return CanaryWiring(**kwargs).run()


def _summary(results: list[CheckResult]) -> int:
    print("\n===== SUMMARY =====")
    for r in results:
        print(
            f"{'✅' if r.ok else '❌'} {r.name}"
            + (f"  evidence: {r.evidence}" if r.evidence else "")
        )
    fails = [r.name for r in results if not r.ok]
    print(f"\n{len(results) - len(fails)}/{len(results)} passed")
    if fails:
        print("FAILED:", fails)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="replay-wiring canary 配方（issue #263）")
    ap.add_argument(
        "--prefix", default="canary", help="canary 命名空间前缀（默认 canary）"
    )
    ap.add_argument(
        "--dry-run", action="store_true", help="只打印将要写入的路径，零写入"
    )
    ap.add_argument(
        "--runs-dir", type=Path, default=None, help="runs 根目录（默认 <repo>/runs）"
    )
    ap.add_argument(
        "--data-dir", type=Path, default=None, help="data 根目录（默认 <repo>/data）"
    )
    ap.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="football warehouse db（默认生产解析路径）",
    )
    ap.add_argument(
        "--repo-sha",
        default=None,
        help="记录进 bundle 的 repo sha（默认 git rev-parse HEAD）",
    )
    args = ap.parse_args(argv)
    try:
        results = run_canary(
            prefix=args.prefix,
            runs_dir=args.runs_dir,
            data_dir=args.data_dir,
            db_path=args.db_path,
            repo_sha=args.repo_sha,
            dry_run=args.dry_run,
        )
    except CanaryNamespaceError as exc:
        print(f"[FAIL] 命名空间护栏拒绝: {exc}")
        return 2
    return _summary(results)


if __name__ == "__main__":
    sys.exit(main())
