# Model-Task Mapping — Polymarket Bot

| 任务 | 模型 | Thinking | 说明 |
|---|---|---|---|
| 6小时扫描 | zai/glm-5.2 (inherited) | off | 主力扫描+研究 |
| 每日复盘 | zai/glm-5.2 (inherited) | off | 结算+调优 |
| T-2 确认 | zai/glm-5.2 (inherited) | off | 快速确认 |
| Heartbeat | zai/glm-5.2 (inherited) | off | 持仓监控 |
| Specialist 委派（T-24 研究/Hindsight/Evolution 等） | kimi/kimi-for-coding | - | polymarket-specialist primary；K2.8 Preview、Coding Plan 基础档、1M 上下文。2026-09-20 由 kimi/k3 切换（Issue #287）。ref 元数据由 config `[k3_specialists].model_ref` 决定；native fallback → zai/glm-5.2（见 specialist-delegation.md） |

# Fallback chain: zai/glm-5.2 → zai/glm-4.7
