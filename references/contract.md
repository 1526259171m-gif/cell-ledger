# V2 工单与交付检查

## 可复制示例（合成转录表，非正式案例）

从 Skill 根目录运行，Python 3.10+ 标准库即可。输出目录须为新目录。示例文件中所有数值与规则均为演示，禁用于正式案例。现场按工作目录与原合同替换路径、字段与规则。

```sh
python -B scripts/plan.py examples/mini.csv examples/dictionary.json examples/workorder.json demo/plan
python -B scripts/ledger.py examples/mini.csv demo/plan/rules.json demo/audit
python -B scripts/verify.py demo/audit
python -B scripts/deliver.py examples/case.json demo/result.json demo/audit examples/map.json --build
python -B scripts/deliver.py examples/case.json demo/result.json demo/audit examples/map.json
```

预期示意输出为 `Verified 12 source cells = 11 retained + 1 linked; 5 usable.` 质控冲突两格待核，故数据状态为 review，程序验收可同时为 checks_passed。检查 demo/audit/quality.md 和 decisions.csv。

## 规则编译与编码修复

1. 用字典中的 metrics、missing、metric_aliases 以及工单中的 key、layout（long 或 wide）、locator、来源和处理策略生成规则。文件必须是可读 JSON。对 PDF、散文或非本结构字典，先把条款逐项映射并保留页码/条号，不假定脚本能自动理解论文。plan.py 记录规则源哈希；已给角色按原名使用。缺布局时只按中英文表头建议长表字段，须核查主键、单位、QC 和未用列。无依据的规则不得开启。未知项写入 inspection.json 的 unmapped。未知指标、单位或 QC 码保留原始记录，已确认的规则继续执行。字段角色或结构未决会进入 unresolved，需补充依据后重编译。
2. V2 的 mini.csv 使用 [基础字典](workflow.md) 中的单位与分组定义，增加以下示例规则。minus 处理 Unicode 负号，fullwidth 只处理全角数字、数值标点和比较符，scientific 识别 `3.0×10^3`。decimal_comma 不解释千分号。先按原文查缺失，再查规范化字符串，numeric_missing 仅按授权处理数值等价。missing 适合字面代码。不要把 0、空白、删失和未检测相互代换。tokens 只允许有条款支持的文本修复，不能改写合法数字。
3. 单位精确匹配优先。micro_alias 只把 µ 和 μ 按同一微前缀处理，要求两者无换算冲突；unit_aliases 是逐指标的显式映射，如 mg L⁻¹ → mg/L。不同大小写、ppm 和未知单位不自行换算。量纲不明转待核。阈值在换算后检查。
4. duplicate_policy 默认为 conservative。prefer_pass 必须有 duplicate_basis 与完整键。仅当合格记录可用且值完全一致，其他成员全部明确 QC 无效，才允许合格成员保留可用状态。未知质控、合格候选缺值、合格值不一致仍需审阅。collapse=true 只关联等值可用候选，稳定排序第一条作代表。无效成员留在表内，绝不将合格值写入无效行。原值、判定前后状态、代表格、规则依据见 decisions.csv。重复组证据另见 duplicates.json。
5. key_changes 比较原始键和规范键的文本内容，数字转同内容字符串不计改动。initially_usable 和 usable 分别表示去重判定前可用格与去重后保留可用格。format_repairs、unit_repairs 和 conversions 可能重叠。对照 field_quality.csv、quality.json 和 quality.md 的分母。

## 原行交付与自查

records.csv 每原行一条，先放原字段，每个测量列再追加 value、target、status、kind、operator、limit、flags、ref、representative。前缀从 quality.json 的 record_prefix 读取，默认 clean__，与原列冲突时自动加下划线。linked 行的值留空，代表格单列。空白、字段缺席与 JSON null 按 kind 和快照区分。flags 保存可能重叠的事件。

例如工单要求三列的 final.csv，先从 records.csv 取对应列、改名并写出，在 map.json 的 tables 写入如下对象。检查器按键的书写顺序核对每个表头和每一行。示例保留原始 source_line 的前导零。

```json
{"final.csv":{"from":"records.csv","columns":{"line":"source_line","value":"clean__reported__value","status":"clean__reported__status"}}}
```

quality.json 的 duplicate_group_count 以业务键和指标计组，duplicate_member_cells 计所有组员，linked 只计关联格。affected_rows 为按事件去重后的输入行数，example_refs 定位各事件首格，未出现的事件用 0 计数。一个宽表输入行可以有多个异常格。各类状态的保留格数见 retained_by_status。

## 独立算验与交付映射

verify.py 调用独立实现 independent.py，直接读取输入快照或在 SQLite 备份重跑有序查询。以分数复算十进制乘法、阈值、QC 和重复决策，与日志及表格比较。脚本可发现数据和下游副本不一致，但不能证明字典适用、上游转录正确或临床/实验假设成立。数据库 REAL 的原始二进制精度无法靠后处理恢复。正式材料如有源表或原文，仍须逐处核查。

deliver.py 的四个位置参数依次是原 case.json、结果路径、审计目录、映射 JSON。路径示意见 examples/map.json。bindings 把结果 JSON 指针绑定到 quality.json 指针，支持嵌套与数组读取，目标为对象字段。files 将结果中的路径绑定到结果目录内已有非空文件。tables 将交付 CSV 的相对路径对应到 clean.csv、records.csv、usable.csv、decisions.csv、exceptions.csv 或 field_quality.csv，逐行逐列对比。转置、重排数据行或额外过滤需另做键级复核。没有绑定的内容仍要审阅。不要用 review 直接代替工单定义的案例完成状态。

默认只检查。加 --build 可在**不存在**的路径创建候选，加 --draft 原稿路径可保留原有非绑定内容；只从核验过的报告、case_id 和文件映射重建指定字段，打印 changed_paths，不得用来猜测解释或结论。检查前后保留原稿和修改依据。识别字段列表、required_fields、简单直接字段对象、常用 JSON Schema 的嵌套类型、必填、额外字段、范围、枚举、长度、模式和数组项。该工具不实现完整 JSON Schema；复杂引用、条件或自然语言约束需按原文另查。退出码 0 表示已实现的检查通过，2 为 manual_review 或参数错误；其他错误查具体异常。合同与案例不一致时不强行生成缺失证据。
