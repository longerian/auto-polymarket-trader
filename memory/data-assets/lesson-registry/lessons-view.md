# Lessons Learned — auto-rendered view (issue #215)

> SSOT: data/lesson-registry/lesson-events.jsonl + validations/.
> This file is a projection; never hand-edit as evidence.

### L001 K联赛平局率显著高于欧洲五大联赛基准
- 验证: 📝 RAW (2026-09-13, gate=INCONCLUSIVE, validation=V001)
- usable_as_evolution_evidence: False

### L002 巴甲平局率显著高于欧洲五大联赛基准
- 验证: 📝 RAW (2026-09-13, gate=INCONCLUSIVE, validation=V001)
- usable_as_evolution_evidence: False

### L003 p_trade 0.40–0.50 区间预测系统性高估（realized 低于 forecast）
- 验证: ❓ INCONCLUSIVE (2026-09-13, gate=INCONCLUSIVE, validation=V001)
- usable_as_evolution_evidence: False

### L004 0.60–0.75 概率区间预测未系统性高估（realized 不低于 forecast + 2pp，校准误差方向 greater）
- 验证: ❓ INCONCLUSIVE (2026-09-13, gate=INCONCLUSIVE, validation=V001)
- usable_as_evolution_evidence: False

### L005 football warehouse final_score 观测满足 PIT provenance 契约（observed_at <= fetched_at）
- 验证: ✅ SUPPORTED (2026-09-13, gate=SUPPORTED, validation=V001)
- usable_as_evolution_evidence: True

### L006 双方上一赛季平局率均 >30% 时，比赛平局率高于联赛 baseline（同联赛非条件对照，仓库覆盖域：eng.1）
- 验证: ❓ INCONCLUSIVE (2026-09-13, gate=INCONCLUSIVE, validation=V001)
- usable_as_evolution_evidence: False
