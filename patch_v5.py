# -*- coding: utf-8 -*-
p = 'docs/reviews/2026-10-13-strategy-quality-audit-pr-a.md'
s = open(p).read()

def rep(old, new):
    global s
    assert old in s, 'NOT FOUND: ' + old[:70]
    s = s.replace(old, new)

# cleanup 1: data-gap bullet
rep(
"- 数据缺口（Phase B 需要）：paired 之外被过滤样本的评估、日报 +$30.30 与 DB 的对账、GEPA 10/12 原时点 Polymarket 报价与独立信号证据。",
"- 数据缺口（Phase B 需要）：paired 之外被过滤样本的评估、10/12 原时点严格快照复算（当前不可用，日终证据归档需加强）、GEPA 10/12 原时点 Polymarket 报价与独立信号证据。"
)

# cleanup 3: GEPA forward ROI wording
rep(
"- **forward ROI = −1/1 注（1 注 0 中）；若按 Issue 口径以"可执行 Polymarket 报价的下注"计，则 forward 可执行下注 = 0，ROI = N/A。**",
"- **forward 口径：上述 1 次 shadow pick 的事后代理损益为 −1 unit（非可执行 ROI）；真实可执行（有 Polymarket 报价的）交易数 = 0，可执行 ROI = N/A。**"
)
# fallback wording variant (curly quotes version)
if "forward ROI = −1/1" in s:
    import re
    s = re.sub(r"- \*\*forward ROI = −1/1 注（1 注 0 中）；[^\n]*", "- **forward 口径：1 次 shadow pick 的事后代理损益 −1 unit（非可执行 ROI）；真实可执行交易数 0 / ROI N/A。**", s)

# summary table row 6 wording
rep(
"| 6 | GEPA forward 表现 | ✅ 1 注 0 中（−1 单位）；可执行报价口径下注数 0，ROI=N/A；不得引用回测 +44.8% |",
"| 6 | GEPA forward 表现 | ✅ 1 次 shadow pick（博彩代理）事后 −1 unit，非可执行 ROI；可执行交易 0 / ROI=N/A；不得引用回测 +44.8% |"
)

open(p,'w').write(s)
print('report v5 cleanup OK')
