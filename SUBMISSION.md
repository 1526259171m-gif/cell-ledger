# Cell Ledger 2.1 · 让每个科研汇总值都能回查到原表

## 好任务

一张已发表表格转成机器可读数据后，负号、单位前缀和科学计数法可能改变。相同记录的两次转录也可能只有一次通过质控。直接转浮点数再逐行去重，会混淆缺失、无效、低于检出限和真零。科研人员既需要下游可用的表，也需要知道每一格的出处、处理依据和未解决的歧义。

## 好作品

按 SKILL.md 读取真实字典和工作单。plan.py 将规则与表头对照，列出未知指标、单位和 QC 码。ledger.py 按指标清洗，保存单元格原文、规范化值、单位换算、初始状态、去重决策和最终去向。合格候选优先仅在有工单依据时启用。复核器从快照重读输入，另用分数运算核算数值，再核对重复组、质量表与可用子集。deliver.py 按本案字段映射核对结果和交付表，支持在新文件中重建有依据的字段。未映射的语义和特殊合同由 Agent 按原文核实。

使用 Python 3.10+ 标准库即可离线运行。下列为最小合成示例，配置说明见 references/contract.md。

```sh
python -B scripts/plan.py examples/mini.csv examples/dictionary.json examples/workorder.json demo/plan
python -B scripts/ledger.py examples/mini.csv demo/plan/rules.json demo/audit
python -B scripts/deliver.py examples/case.json demo/result.json demo/audit examples/map.json --build
```

输出包括清洗表、独立可用表、例外清单、字段报告、原始快照、逐格判定、代码、版本与哈希。规则仅适用于字典可证实的标量转录修复。不得填补缺失或无效值，不从汇总行推断总体参数。

## 好效果

同一份 12 格合成输入和相同规则文件下，旧版保留 2 个可用值、5 格待核。V2.0 与 V2.1 均保留 5 个可用值、2 格待核。新增的三项可逐格验证：

| 原始位置 | 差异 | 可用结果 |
|---|---|---|
| r4c1 | 工单明确优先采用通过 QC 的记录。r3c1 的 FAIL 原值单独保留 | 2.5 mg/L |
| r5c1 | 解析乘方记法并核实微前缀，3.0×10^3 μg/L 乘 0.001 | 3.0 mg/L |
| r6c1 | 按声明的全角转换和单位别名读取 １．２５ mg L⁻¹ | 1.25 mg/L |

两个相互冲突的合格数值继续待核。真零保留，ND 和检出限不作数值替代，等值的比例与百分数关联为同一项。用快照复跑得到相同的清洗表和决策记录。另在测试副本上改动解析值并更新日志哈希，独立核算仍能识别源值不一致。

上述数字来自本地合成案例。旧版是本作品早期实现，未使用组织方白板或正式案例作本地对照，实际评分及 Agent 增益由平台评测。

### V2.1 合成交付示例

```sh
python -B scripts/run_case.py examples/case.json examples/mini.csv examples/dictionary.json examples/workorder.json examples/project-map.json demo21
```

示意输出为 measurements.csv 共 11 行，含 5 个可用值、3 个暂缺、1 个无效、2 个待核。第 07 条来源的数值栏为空，限定符为 <，限值为 0.2。结果 JSON 引用这份实际 CSV。复核器逐行检查工单指定的列名、顺序、值、状态和定位。可单独重验：

```sh
python -B scripts/deliver.py demo21/recipe/case.json demo21/result.json demo21/audit demo21/recipe/mapping.json
```

在同一字典中额外声明将 <0.2 修成 0.2 时，V2.0 会输出一个可用标量；V2.1 在规则验证时拒绝该配置。此项本地对照说明删失信息得到保护。输出文件中的精度、来源或行次发生变化时，复核会报告差异位置。复杂工单的语义仍需按原文校核。
