# Lesson Stats — 每日活账本（不参与 lineage 钉住）

> **本文件是每日统计的活账本（issue #425 方案 B）**：最近更新行、累计统计表、分联赛要点、每日结算明细、三门目标差距、以及被钉小节（lessons-learned.md #2/#8/#12）的**每日证据 feed** 全部写在这里。
> **本文件永不参与 lineage pin**：`scripts/backfill_lineage_citations.py` 只钉 `lessons-learned.md` 的 #2/#8/#12 小节（已裁定、低频的经验结论），每日复盘可以自由更新本文件而不触发钉住漂移（10-13 / 10-15 两次 CI 红的根因）。
> 统计数据来源：performance-summary CLI canonical projection（trader/performance_query.py），非 AI 估算。

> 最近更新：2026-12-04 22:15 北京时间（21:00 run：当日窗口 2 行新 resolved（1 distinct 市场：7356802 Tottenham-Fulham ❌ draw 1-1，paper -2.9755）；canonical 515 市场/314 命中 61.0%，paper 404 笔 +80.50 USD；Hindsight backlog 清零——7356802 当日 K3 全链闭环（首次 promote 因 source_type 枚举 exit 4，一次修正重试成功，归因 execution_of_known_risk，无新增 missing signal）；12-03 run 已完成 6757504/7325479/7325485 三场迁移；T-2 容量 verdict lanes_sufficient（0/3 判据）；lane_guard 5/5 enabled（#548 停摆恢复）；evolution active_shadow_exists_no_new_proposal；超额 +0.2pp）- 2026-11-13 注记：空窗日，无新证据；周五晚批集中落地 11-14/11-15 窗口，届时重点复核 draw miss
- 2026-11-14 注记：连续第三日空窗，无新证据；周五晚批仍未落 resolved，与周六跨日批合并预计集中落地 11-15/11-16 窗口，届时重点复核 draw miss
- 2026-11-15 注记：连续第四日空窗，无新证据；周五晚批+周六跨日批仍未落 resolved，超出预估窗口——下次批结算落地时重点复核 draw miss，若 11-16 仍空窗建议人工核查结算管道是否有积压
- 2026-11-16 注记：连续第五日空窗，无新证据；paper_settle dry-run 确认无未结算纸盘订单——空窗非 resolver 积压所致；下次批结算落地时重点复核 draw miss，若 11-17 晚批仍空窗建议人工核查下单→结算全链路
- 2026-11-17 注记：连续第六日空窗，无新证据；paper_settle dry-run 连续第二日无未结算纸盘订单——空窗确认为「无新增下单+无在途」，11-16 建议升级：人工核查近一周 scan/下单侧是否停滞
- 2026-11-18 注记：连续第七日空窗，无新证据；paper_settle dry-run 连续第三日无未结算纸盘订单——维持「无新增下单+无在途」结论与人工核查 scan/下单侧建议
- 2026-11-21 注记：连续第八日空窗；T-2 任务调度恢复但 0 执行（详见当日复盘 T-2 小节），维持人工核查建议并升级为优先核查 dispatcher/worker 存活性
- 2026-11-22 注记：连续第九日空窗；T-2 scheduled 积压持续（19 条、0 执行），维持 dispatcher/worker 人工核查最高优先级建议
- 2026-11-23 注记：连续第十日空窗；T-2 当日窗口内调度显著缩量（3 条 scheduled、0 执行，昨窗口 19 条积压已移出本日窗口且未见 completed 证据），dispatcher/worker 执行停滞进入第三日，人工核查建议维持最高优先级
- 2026-11-24 注记：连续第十一日空窗；T-2 窗口 3 slot/5 条 scheduled、0 执行（11-23 两滞留 slot age ~19.3h + 11-24T15:45Z 新 slot 0 执行），dispatcher/worker 执行停滞进入第四日，人工核查建议维持最高优先级
- 2026-11-30 注记：结算流动恢复（11-28/11-29 各 2/4 条 resolved + 本次补结 3 笔纸盘），空窗结论解除；K3 hindsight 委派 3/3 在 180s 有界等待内未产出 staging（与 #545 无界膨胀教训同方向），3 场留 pending 待下次 run 续跑；T-2 容量判据 0/3 命中 lanes_sufficient，但 lane 3/4 last_run_status=error 值得人工留意
- 2026-12-03 注记：大批结算日（13 行 resolved、7/7 纸盘落账，5 中 2 错）；K3 drain 3/3 全链成功（6757504/7325479/7325485）；missing-signals +2；L007 candidate 注册
- 2026-12-04 注记：小批 1 市场（Tottenham-Fulham ❌ draw 1-1，execution_of_known_risk：contrary_case 已定价 draw 路径，Maddison 轮休致 xG 0.44 本季最低）；feature snapshot fixture_ambiguous 连续两日致研究退化纯定性——观察项；Hindsight pending 清零
