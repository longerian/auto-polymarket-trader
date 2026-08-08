# 决策日志模板

每次 T-24 推荐 READY 时，复制此模板填写。

## 文件命名
`memory/polymarket/decisions/YYYY-MM-DD_mXX_<home>-vs-<away>.md`

## 模板

```markdown
# <home> vs <away> (<联赛>)

## 基本信息
- **candidate_key**: mXXX
- **开赛时间**: 北京时间 YYYY-MM-DD HH:MM
- **市场 ID**: xxx
- **策略**: daily-<RUN_ID>-mXXX-1_1_1-conservative

## 市场数据（T-24 时刻）
- **主胜价格**: 0.XX
- **平局价格**: 0.XX
- **客胜价格**: 0.XX
- **领先概率**: 0.XX
- **领先差距**: 0.XX
- **市场强度**: strong / standard

## 研究判断
- **排名**: 主胜 > 平 > 客胜
- **置信度**: high / medium / low
- **市场一致性**: aligned / conflict
- **信息源数量**: X

## 关键依据（决策理由）
1. ...
2. ...
3. ...

## 风险因素（为什么不 veto）
- ...

## 下注参数
- **目标股数**: XX.XX
- **买入价格**: 0.XX
- **最大亏损**: $X.XX
- **预期利润**: $X.XX

## T-2 状态
- **触发时间**: 北京时间 YYYY-MM-DD HH:MM
- **结果**: READY / NO_TRADE
- **变化**: 无 / [描述变化]

## 比赛结果（赛后填写）
- **实际结果**: 主胜 / 平局 / 客胜
- **是否命中**: ✅ / ❌
- **比分**: X-X

## 复盘（赛后填写）
- **判断正确的原因**: ...
- **判断错误的原因**: ...
- **教训**: ...
- **标签**: #home-win #strong-favorite #upset #等等
```
