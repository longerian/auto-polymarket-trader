# Lessons Learned — auto-rendered view (issue #215)

> SSOT: data/lesson-registry/lesson-events.jsonl + validations/.
> This file is a projection; never hand-edit as evidence.

### L001 K联赛平局率显著高于欧洲五大联赛基准
- 验证: 📝 RAW (2026-10-04, gate=INCONCLUSIVE, validation=V003)
- usable_as_evolution_evidence: False

### L002 巴甲平局率显著高于欧洲五大联赛基准
- 验证: 📝 RAW (2026-10-04, gate=INCONCLUSIVE, validation=V003)
- usable_as_evolution_evidence: False

### L003 p_trade 0.40–0.50 区间预测系统性高估（realized 低于 forecast）
- 验证: ❓ INCONCLUSIVE (2026-10-04, gate=INCONCLUSIVE, validation=V003)
- usable_as_evolution_evidence: False

### L004 0.60–0.75 概率区间预测未系统性高估（realized 不低于 forecast + 2pp，校准误差方向 greater）
- 验证: ❓ INCONCLUSIVE (2026-10-04, gate=INCONCLUSIVE, validation=V003)
- usable_as_evolution_evidence: False

### L005 football warehouse final_score 观测满足 PIT provenance 契约（observed_at <= fetched_at）
- 验证: ✅ SUPPORTED (2026-09-13, gate=SUPPORTED, validation=V001)
- usable_as_evolution_evidence: True

### L006 双方上一赛季平局率均 >30% 时，比赛平局率高于联赛 baseline（同联赛非条件对照，仓库覆盖域：eng.1）
- 验证: ❓ INCONCLUSIVE (2026-10-04, gate=INCONCLUSIVE, validation=V003)
- usable_as_evolution_evidence: False

### v2cal-31e3dba8c886 V2 shadow retrospective (research regime B) over 57 settled forecast-ledger samples: model hit rate on its frozen selected_outcome was 0.439 vs mean own-forecast probability 0.469 — the model was overconfident by 0.031 (mean model Brier 0.543; market benchmarks excluded by the market-blind lesson contract, #253).
- 验证: ❓ INCONCLUSIVE (2026-10-11, gate=INCONCLUSIVE, validation=V001)
- usable_as_evolution_evidence: False

### v2cal-3b5b1ad45518 V2 shadow retrospective (research regime A) over 55 settled forecast-ledger samples: model hit rate on its frozen selected_outcome was 0.545 vs mean own-forecast probability 0.512 — the model was underconfident by 0.033 (mean model Brier 0.543; market benchmarks excluded by the market-blind lesson contract, #253).
- 验证: ❓ INCONCLUSIVE (2026-10-18, gate=INCONCLUSIVE, validation=V002)
- usable_as_evolution_evidence: False

### v2cal-6b73f4e92d2d V2 shadow retrospective over 90 settled forecast-ledger samples: model hit rate on its frozen selected_outcome was 0.533 vs mean own-forecast probability 0.492 — the model was underconfident by 0.041 (mean model Brier 0.514; market benchmarks excluded by the market-blind lesson contract, #253).
- 验证: ❓ INCONCLUSIVE (2026-10-10, gate=INCONCLUSIVE, validation=V003)
- usable_as_evolution_evidence: False

### v2cal-73e7aaf92d15 V2 shadow retrospective (research regime B) over 87 settled forecast-ledger samples: model hit rate on its frozen selected_outcome was 0.529 vs mean own-forecast probability 0.494 — the model was underconfident by 0.035 (mean model Brier 0.507; market benchmarks excluded by the market-blind lesson contract, #253).
- 验证: ❓ INCONCLUSIVE (2026-10-15, gate=INCONCLUSIVE, validation=V001)
- usable_as_evolution_evidence: False
