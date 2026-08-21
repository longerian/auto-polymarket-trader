# OpenClaw Control Plane — Restore Guide

本目录包含 Polymarket 交易机器人的 OpenClaw 控制面配置（secret-free）。
用于在新机器上重建相同的 Agent 行为。

## 目录结构

```
openclaw/
├── README-restore.md          ← 本文件
├── heartbeat.md               ← 心跳检查配置（持仓监控）
├── agents-workspace.md        ← workspace AGENTS.md（工作规范）
├── env.example                ← 环境变量模板（无秘密）
├── cron/
│   └── cron-manifest.yaml     ← 所有 cron 任务清单 + 触发规则
├── prompts/
│   ├── scan-12h.md             ← 12小时（08:00/20:00）基础扫描任务 prompt
│   ├── daily-review.md        ← 每日复盘任务 prompt（含 evolution review 集成）
│   ├── evolution-review.md     ← 进化复盘 prompt（evidence 收集 + proposal 提交）
│   ├── promotion-trigger.md   ← 晋升评估触发 prompt（版本绑定 Eval + 报告同步）
│   ├── experiment-tracking.md ← 实验追踪 prompt（使用 sync adapter）
│   ├── proposal-generation.md ← 提案生成 prompt（质量合约）
│   └── t2-confirm.md          ← T-2 二次确认模板
└── skills/                     ← 相关 skill 文件（如有）
```

## 重建步骤

### 1. 安装 OpenClaw

```bash
npm install -g openclaw
openclaw init
```

### 2. 恢复 Workspace 文件

```bash
cp openclaw/heartbeat.md ~/.openclaw/workspace/HEARTBEAT.md
cp openclaw/agents-workspace.md ~/.openclaw/workspace/AGENTS.md
# 编辑 SOUL.md, USER.md, IDENTITY.md 等 persona 文件
```

### 3. 恢复 Cron 任务

参照 `cron/cron-manifest.yaml`，逐个创建 cron 任务。
T-2 任务是一次性的，按比赛周期动态创建。

### 4. 恢复交易内核

```bash
cd ~/Documents/auto-polymarket-trader
git clone git@github.com:longerian/auto-polymarket-trader.git .
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp openclaw/env.example .env  # 填入真实 secrets
```

### 5. 恢复数据库和记忆

从备份仓库恢复：
- `data/trader.db` — 交易数据库
- `memory/` — 决策日志、复盘报告、经验教训

### 6. 恢复 Discord 配置

确保 OpenClaw Discord bot token 已配置。
频道 ID 在 `env.example` 中列出。

## 不包含的内容

- ❌ API keys / private keys / tokens
- ❌ Session history / runtime cache
- ❌ Logs
- ❌ node_modules / venv
- ❌ OpenClaw 完整运行时目录

这些应通过独立的 disaster recovery snapshot 恢复。

## 版本

- Exported: 2026-08-11
- OpenClaw config version: current as of export date
- Strategy: football_1x2_bounded_loss/1.1.1
- Trading mode: paper_trading=true