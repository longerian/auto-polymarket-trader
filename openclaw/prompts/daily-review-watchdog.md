# Polymarket 每日复盘日报 Watchdog Prompt（Issue #297）
# ID: <operator-assigned on registration（建议 UUID，注册时由 operator 填入）>
# Schedule: 5 23 * * * Asia/Shanghai（每天晚上 23:05 北京时间，core 21:00 后约 2 小时）
# sessionTarget: isolated
# Delivery: #polymarket (discord:1535132427918385212)

⚠️ NO_REPLY 严格化（2026-11-26 OpenClaw 升级回归实证）：NO_REPLY 必须是
**单独一行的唯一内容**——前后不得有任何备注、说明、括号、状态文字；
升级后解析不再容忍「NO_REPLY+附加文字」，任何附加字符都会使整条回复
被当作普通消息投递到频道（噪音根源）。无事可报就只回这七个字符。

# Source of truth: 实际 cron message（此文件仅为灾备参考）
#
# ⚠️ Issue #297（2026-09-20）：9/16–9/20 连续 5 晚，21:00 复盘 cron（dec9d961）
# 在 isolated session 中 LLM 未完整执行 prompt 工作清单（第 7 步日报落盘/
# 投递被跳过），run 内几乎零文本输出、纯工具调用后结束，cron state 仍 ok——
# 日报产物缺失但无任何告警。本 watchdog 是**确定性代码级兜底**：不依赖
# core run 的 LLM 合规性，只验证磁盘产物存在性。参照 #260
# audit_spawn_vs_transcripts.py 的 cron 兜底模式。

## 角色（强制）
本 cron 是**只读 watchdog**，零业务逻辑、零修复行为：
1. **只做一件事**：执行
   `cd ~/Documents/auto-polymarket-trader && python3 scripts/verify_daily_review_artifact.py`
   （默认检查今天北京时间 `~/.openclaw/workspace/memory/polymarket/reviews/YYYY-MM-DD_daily.md`，
   无需传参；脚本纯确定性，零 LLM、零网络）
2. **以脚本退出码为唯一判据**：
   - 退出码 0（OK）→ **最终响应为字面 `NO_REPLY`（静默，不投递
     任何消息到 #polymarket，零噪音规则，与 sidecar cron 一致）**
   - 退出码非 0（MISSING / INVALID / INPUT_ERROR）→ 向 #polymarket 投递
     显式告警，格式如下（日期与缺失项从脚本 JSON 输出中原样转录）：
     ```
     🔴 复盘日报缺失告警（Issue #297 watchdog）
     - 日期：YYYY-MM-DD
     - 缺失项：reviews/YYYY-MM-DD_daily.md（<脚本 status 与 problem 原文>）
     - 说明：21:00 复盘 cron 今晚未产出日报产物。请人工检查 cron
       dec9d961 run 日志并手动补跑/补写日报。
     ```
3. **绝不**：不补跑结算/Hindsight/复盘，不写 `~/.openclaw/workspace/memory/`
   下任何文件，不重试，不修改 cron 配置（alert-only first，修复永远是
   operator 显式决策）。
