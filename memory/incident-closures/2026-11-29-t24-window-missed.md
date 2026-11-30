# 2026-11-29 20:00 大轮次 missed 收口（额度挤占事故）

## 事实
- 20:00 周日大轮次未执行：GLM 5 小时 token 额度耗尽（429）叠加 data-api 429，系统窗口内无法派发研究
- runs/ 当日零新 run；无资金风险（fail-closed 纪律生效，无错误下单）
- 21:30 额度恢复后人工核验：网关存活正常，「卡死」系 429 期间无响应

## 处置
- 补跑：scan 正常识别 17 个 eligible markets（扫描链路验证正常）；旧 workflow（20261127T120025Z）推进至 awaiting_trade_approval 无待派 T-24 候选，当晚已过 T-24 窗口场次按 fail-closed 纪律不回补
- 本批 missed 场次按 2026-11-28 先例批量收口：不进胜率统计（系统停摆所致 missed，非预测失败）
- 与 11/28 GLM 额度挤占、11/1 T-2 调度额度耗尽同属「模型配额容量事故族」

## 遗留观察
- capacity_prediction 仍显示 per_delegation_seconds=39465s（p95 被旧 429 假耗时投毒），PR #582 合并部署后复验应回落
- 隐性约束再确认：代码开发与交易系统共用 zai/glm 额度需避让大轮次时段
