#!/bin/bash
# Polymarket 记忆数据自动备份
# 同步 OpenClaw workspace 的记忆到项目仓库（auto-polymarket-trader）

set -e

PROJECT_REPO="$HOME/Documents/auto-polymarket-trader"
SOURCE_DIR="$HOME/.openclaw/workspace/memory/polymarket"

if [ ! -d "$PROJECT_REPO/.git" ]; then
    echo "ERROR: Project repo not found at $PROJECT_REPO"
    exit 1
fi

if [ ! -d "$SOURCE_DIR" ]; then
    echo "ERROR: Source directory not found at $SOURCE_DIR"
    exit 1
fi

# 同步记忆文件到项目 memory/ 目录
rsync -av --delete --exclude='.git' --exclude='backup_memory.sh' \
    "$SOURCE_DIR/" "$PROJECT_REPO/memory/"

# 数据库快照：只走本地 backups/（14 天滚动），不进 git
# （95MB 全量上传会耗尽 GitHub LFS 免费配额；2026-08-29 老板裁定 db 移出 git、仅本地备份，
#  仓库已刪除 memory/db/ 且 .gitignore 防回流）

# 同步研究/标注数据资产（进化用原始语料，2026-08-27 老板要求纳入备份）
# - data/research-bench/：dual-judge 裁定、silver 样本、judge 原始输出、adjudication-state
# - runs/：全部研究产物与证据链（T-24/T-2、delegations ledger）
# - data/lesson-registry/：#215 经验置信度 registry（append-only event log SSOT +
#   lessons.json 投影 + validations/ 验证工件含 hash 链，2026-09-13 老板要求纳入备份）
for ASSET in "data/research-bench" "data/hindsight-gaps" "data/lesson-registry" "runs"; do
    if [ -d "$PROJECT_REPO/$ASSET" ]; then
        mkdir -p "$PROJECT_REPO/memory/data-assets/"
        rsync -a --delete --exclude='.staging' --delete-excluded \
            "$PROJECT_REPO/$ASSET" "$PROJECT_REPO/memory/data-assets/"
    fi
done

# 提交并推送
cd "$PROJECT_REPO"

# P2-2（#425 follow-up）：钉住小节一致性检查（fail-soft，绝不阻断备份）
# rsync 之后、commit 之前：若 workspace 翻转未执行（见 runbook「合并后翻转」），
# rsync 会把 stale 的 lessons-learned.md 回打到仓库，此处打 WARN 可见。
PY="$(command -v python3.12 || true)"
[ -z "$PY" ] && [ -x "$HOME/.local/bin/python3.12" ] && PY="$HOME/.local/bin/python3.12"
# 最后兜底 python3 仅 ≥3.11 可用（StrEnum）；3.10 会崩，被下方 || 捕获为 CRASH WARN
[ -z "$PY" ] && PY=python3
"$PY" scripts/backfill_lineage_citations.py \
    --proposal-id evo-20261001-001 --verify-pins \
  || echo "WARN: VERIFY-PINS: CRASH; see docs/evolution/self-evolution-runbook.md"


# ── Ledger truncation guard (#492-baseline follow-up) ─────────────
# Root cause chain (2026-11-16 incident, 737800e): an upstream daily-review
# writer REWROTE memory/patterns/lesson-stats.md keeping only the header +
# 最近更新 line (-48 lines, all structural blocks lost); rsync --delete then
# faithfully mirrored the truncated file into master and CI i425 stayed red
# for a month. The source of truth (workspace) is agent-editable, so the
# backup MUST fail-closed when a tracked markdown ledger sheds committed
# structure. Same layer as VERIFY-PINS above, but fail-closed: a truncation
# is never an acceptable backup.
GUARD_FILES=(memory/patterns/lesson-stats.md memory/patterns/missing-signals.md memory/patterns/lessons-learned.md memory/patterns/AUTO_TUNING_RULES.md)
GUARD_FAILED=0
for F in "${GUARD_FILES[@]}"; do
    if [ ! -f "$F" ]; then
        continue
    fi
    OLD_LINES=$(git show "HEAD:$F" 2>/dev/null | wc -l)
    NEW_LINES=$(wc -l < "$F")
    if [ "${OLD_LINES:-0}" -gt 0 ] && [ "$NEW_LINES" -lt $((OLD_LINES * 7 / 10)) ]; then
        echo "GUARD-FAIL: $F shrank ${OLD_LINES} -> ${NEW_LINES} lines (>30% loss)"
        GUARD_FAILED=1
    fi
    MISSING=$(comm -23 \
        <(git show "HEAD:$F" 2>/dev/null | grep -E "^#{2,3} " | sort -u) \
        <(grep -E "^#{2,3} " "$F" | sort -u))
    if [ -n "$MISSING" ]; then
        echo "GUARD-FAIL: $F dropped committed heading blocks:"
        echo "$MISSING" | sed "s/^/    /"
        GUARD_FAILED=1
    fi
done
if [ "$GUARD_FAILED" -ne 0 ]; then
    echo "ERROR: ledger truncation guard failed — refusing to commit."
    echo "Fix the SOURCE copy at ~/.openclaw/workspace/memory/polymarket/ (restore the dropped blocks), then rerun."
    git reset -q 2>/dev/null || true
    exit 1
fi

git add memory/
# 2026-11-28 老板拍板：data/ 运行时数据（策略测试依赖）纳入每日归档
# evolution 快照/实验、football 原始采集、lesson validations、labels
git add data/evolution/ data/football/raw/ data/lesson-registry/ data/.labels/ 2>/dev/null || true

if git diff --staged --quiet; then
    echo "No changes to backup."
    exit 0
fi

TIMESTAMP=$(date '+%Y-%m-%d %H:%M:%S')
git commit -m "auto-backup: memory + db sync ($TIMESTAMP)"
git push

echo "Backup completed: $TIMESTAMP"
