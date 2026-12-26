# Cell Ledger 2.2 · 科研数据清洗与处理

Agentic Science Playground · `challenge-a0e888fa`

[Skill 入口](SKILL.md) · [作品与验证说明](SUBMISSION.md) · [清洗规则字典](references/workflow.md) · [V2 输入与交付接口](references/contract.md)

Cell Ledger 用于清洗已发表汇总表的转录记录。每个测量值都有来源和处理记录，读者可以检查原文、单位换算、质控、重复项与最终去向。缺失、无效、低于检出限和真零分别保存。原始文件保持不变。

## 2.2 的核验功能

在字段角色和规则已确定时，未知单位和质控码可逐格隔离。records.csv 保留原行顺序、元数据和追加的判定，quality.md 提供按输入行去重的事件计数与定位。支持按字典检查无效码、整数和开闭边界。输出列映射见 [合同示例](references/contract.md)。

## 在本地运行

使用 Python 3.10 或以上版本，仅依赖标准库。进入仓库根目录，在新的输出目录运行以下示例。Windows 上可按本机安装情况将 `python` 换为 `py -3`。

```sh
python -B scripts/plan.py examples/mini.csv examples/dictionary.json examples/workorder.json demo/plan
python -B scripts/ledger.py examples/mini.csv demo/plan/rules.json demo/audit
python -B scripts/verify.py demo/audit
python -B scripts/deliver.py examples/case.json demo/result.json demo/audit examples/map.json --build
python -B scripts/deliver.py examples/case.json demo/result.json demo/audit examples/map.json
```

[示例数据](examples/mini.csv) 全部为合成数据。12 个测量格中保留 11 个，另有 1 个等值重复项关联至代表格。5 个值可直接使用，3 个暂缺，1 个无效，2 个因冲突待核。

| 要核查的问题 | 生成文件 |
|---|---|
| 哪些值可用于下游计算 | `demo/audit/usable.csv` |
| 哪些值被隔离，依据是什么 | `demo/audit/decisions.csv` |
| 是否丢失或重复计算了测量格 | `demo/audit/quality.md` 与 `demo/audit/duplicates.json` |
| 是否符合示例的字段和交付约定 | `demo/result.json` 与最后一条检查命令的输出 |

例如，示例中的 `3.0×10^3 μg/L` 经字典确认后换成 `3.0 mg/L`。标为 `<0.2` 的记录仍保留限定符与限值，数值栏留空。两个合格但冲突的值都保留供核查。

## 适用边界

真实材料使用前，请按原始字典和工单确认业务键、单位、缺失码和质控优先级。工具支持 CSV、TSV、JSON、JSONL 与只读 SQLite 查询。它不能据汇总表还原个体实验，也不替代对论文脚注、跨表对应关系和非标准输出要求的核查。
