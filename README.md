# Cell Ledger 2.1 · 科研汇总表清洗

Agentic Science Playground · challenge-a0e888fa

按工单生成可用数据、逐格证据和字段质量报告，保留缺失、删失、无效、真零及待核状态。支持 Python 3.10+，仅使用标准库。

```sh
python -B scripts/run_case.py examples/case.json examples/mini.csv examples/dictionary.json examples/workorder.json examples/project-map.json demo21
```

示例为合成数据。打开 demo21/measurements.csv 查看 11 行保留结果，另有 1 格重复项关联至代表格。查看 demo21/audit/decisions.csv 追溯每个判断，查看 demo21/recipe/validation.json 核验交付合同。

[Skill 入口](SKILL.md) · [使用方法与验证](SUBMISSION.md) · [规则接口](references/workflow.md)
