# Q2a — 决策前 PIT 影子盘口采集（设计 + 验收）

- **Issue**: #394 Q2a · **性质**: observation-only shadow 采集，零生产决策/订单改动
- **目标**: 在生产决策时点（T24/T2）**之前**可信地采集完整盘口（全深度，非仅顶档），为 Q3 成交模拟提供 PIT 证据
- **方案文档即验收基线**：ChatGPT 复审通过后部署 cron，积累 ≥3 个采集窗口进入 Q3

## 契约

1. **同源**：与生产完全相同的 `PublicPolymarket`（Gamma events + CLOB `request_books`），独立进程影子运行，绝不回写 `market_snapshots` 或任何生产表
2. **全深度捕获**：`request_books` 原始返回全量 bids/asks 数组（Q3 需要深度），canonical JSON + sha256 逐份存证
3. **时间戳契约**：`capture_started_at` / `capture_completed_at` 真实墙钟 UTC；`kickoff_passed_before_completion` 硬拒——开赛后取回的盘口绝不入有效样本
4. **窗口契约**：T24 = 开赛前 24h±4h；T2 = 开赛前 2h±45m；`plan_window` 只选窗口内且该窗口未 captured 的市场
5. **重试契约**：复用 issue #35 网络层有界重试（429/5xx/瞬态），捕获层最多 3 次 ×2s 退避；耗尽 → `data_unavailable` 行 + failure_reason——**绝不代理博彩价、绝不事后回填**
6. **幂等/write-once**：`(market_id, window_kind, capture-day)` 首行有效，captured 行绝不覆盖；重复 cron 零重复行
7. **新鲜度可审计**：report 输出每窗口 coverage、lead-time 分布（capture_completed → kickoff 小时数）

## 表

`pit_book_snapshots`（migration `_create_pit_capture_table`，IF NOT EXISTS）：market_id / event_id / window_kind / kickoff_at / capture_started_at / capture_completed_at / status(captured|data_unavailable) / failure_reason / books_json / books_sha256 / attempts。

## CLI 与调度

- `python -m trader.pit_capture capture --db data/trader.db --window T24|T2`
- `python -m trader.pit_capture report --db data/trader.db`
- 部署：openclaw cron（T24 窗口每日一次、T2 窗口高频扫描，复用 Q1 observe 的节奏）；调度属部署配置，代码不含定时器

## 边界（与 Q1 一致）

不读生产决策、不影响 freeze 契约、不发交易、不改策略参数。Q2b（生产用价接线）需用户单独批准，与本 PR 无关。

## 测试

`tests/test_pit_capture.py`：窗口选择边界、成功行证据完整性、有界重试后 data_unavailable（不伪造）、瞬态失败预算内恢复、write-once 幂等、report 形状。
