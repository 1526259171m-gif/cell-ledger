# 操作手册与字段字典 · 2.2

本页说明基础规则和保守去重。完整 V2 调用、质控优先与交付验证见 [工单与合同](contract.md)。

从 Skill 根目录运行。Python 3.10+ 标准库，无第三方依赖，无需网络。本版在 Python 3.13.14 完成回归验证。使用 -B 避免写入字节码。脚本和合成示例由本作品提供，实际材料的来源、版本与使用条件随案例记录。脚本不使用随机值。

## 最小示例（虚构数据，仅演示接口）

```sh
python -B scripts/ledger.py examples/table.csv --inspect
python -B scripts/ledger.py examples/table.csv examples/rules.json demo
python -B scripts/verify.py demo
```

示例表模拟转录工作。source_line 为两位字符串行号，只作定位。arm 是忽略首尾空格与大小写的组名，visit 是区分时点的原文，二者和指标共同标识一格。等值且所有成员均通过 QC 时，按输入顺序保留首个，其他成员可按 ref 找回。冲突不择一。reported 是原始标量字符串，unit 区分大小写，qc 只接受 OK，FAIL 表示无效，未知码待核。ND 表示未检出，-999 是录入缺失，空白单列；限定符保留为删失信息。这里的约定不适用于其他数据集。

- **Concentration**（conc）统一为 mg/L。1 µg/mL = 1 mg/L，1 µg/L = 0.001 mg/L。下界 0，超过 50 待核。允许十进制逗号和 Unicode 负号，不假定 ppm 等价。
- **Rate**（rate）统一为 %。无量纲 ratio 乘以 100，允许闭区间 [0,100]。不能把百分数再乘 100。

示意输出：

```text
Verified 16 source cells = 15 retained + 1 linked; 4 usable.
```

示例中 r1c1 的 0 可用，r2c1 链接至 r1c1。r4c1 的 <0.2 保留符号与限值，数值栏空。r6c1 从 2.050e3 µg/L 换成 2.050 mg/L。r9c1 与 r10c1 数值冲突，均待核。r16c1 的 0.825 转成 82.500%，乘数本身不增加测量精度，请沿用原表有效位。示例数字不代表正式案例。

## 逐指标约束

可选字段写在 metrics 的相应指标内。invalid 是原文无效码到原因的映射，如 {"ERR":"storage_error"}。它与 missing 分开计数。integer 为 true 时目标单位下的非整数判为无效。open_min、open_max 为 true 时排除 bounds 对应端点。仅在原字典有明确约束时使用。例如计数允许 0 时应保留下界，比例区间 (0, 100] 才给下界 0 和 open_min。越界或无效格的 value 为空，解析轨迹可在 decisions.csv 查询。单位前缀、原文缺失原因或检出限不能靠推测填补。

## 编写 rules.json

参考 examples/rules.json 复制结构，逐个替换内容。所有单位、阈值、乘数、别名和代码建议以 JSON 字符串给出。不要把纯数字文本 ID 转整数。

|字段|语义和条件|
|---|---|
|case_id、source、basis|原案例 ID，源表版本与定位，字典/工单条款；source、basis 必填|
|encoding、sep|CSV 默认 utf-8-sig、逗号；TSV 默认制表符。其他格式明确指定；解码严格，禁止忽略坏字符|
|path|嵌套 JSON 记录数组路径，例如 ["body","rows"]。支持 JSONL 平面对象，区分字段缺席、null、空白|
|sql、params|SQLite 只读 SELECT 或 WITH，显式列名和稳定 ORDER BY，绑定参数数组可选。先用 --inspect 看 schema，再带规则文件 --inspect 查看实际结果|
|key、locator|业务键字段列表和来源定位字段列表。指标自动加入键。无可证实业务键时用 [] 并关闭 collapse。原文全部保存在 raw.json|
|normalize|对 key 分列设置 unicode（如 NFC）、trim、spaces、casefold、aliases、missing、date（strptime），按此顺序执行。带时区日期统一到 UTC，无时区不猜。缺键或日期失败转待核|
|long|对象，metric 和 value 指表头，unit 指单位列或用 fixed_unit 固定，qc 指质控列，可选。多个值列用 wide|
|wide|对象数组，metric 此时为指标的固定名称，每个 value 指不同测量列。与 long 二选一。示意见下|
|collapse|默认 false。保守模式仅在键完整、成员全部可用且精确换算后等值时允许关联重复。无该授权保留所有等值项，报告提醒核对权重。质控优先须有工单授权，见 V2 接口。不同值冲突、含不可用项的未决组不自动补齐|
|metric_aliases、missing|去两端空格后精确匹配，分别为指标别名和缺失原因映射，例如 {"ND":"not_detected"}。不要让 ND、空白和零共享下游数值|
|metrics|按规范指标名索引规则，必须提供 basis、target 和 units。未知指标或单位进入待核|

每个指标的 units 为原单位到目标单位的正乘数表，换算用 Decimal；无量纲显式声明。bounds 是硬范围，review 是建议核对范围，默认为两端包含的二元数组，null 表示无限。qc 按去首尾空格后的码映射到 pass、invalid、review。存在 QC 列时，未定义码一律待核。硬性无效优先于待核。missing 覆盖同名全局码，numeric_missing 仅在工单明确数值等价时使用，例如 -999 也覆盖 -9.99e2。minus 和 decimal_comma 须按源格式显式打开，后者不支持千位逗号。tokens 仅限字典有证据的编码映射，不能替换缺失或无效源值。限定符与限值分栏，不能用限值代替观测。对复合统计量、混合单位字符串和带脚注的数字，必要时先按出版表结构拆分为对应字段并保留映射，不要直接截取首个数字。

宽表示例片段，须配套提供指标规则和键：

```json
{"wide":[{"metric":"conc","value":"浓度","fixed_unit":"mg/L","qc":"浓度标记"},{"metric":"rate","value":"比例","fixed_unit":"ratio"}]}
```

## 复核与恢复

- snapshot.* 为原文件复制或 SQLite 一致性备份。run.json 含源哈希、脚本及交付物哈希、版本和命令。raw.json 和 profile.json 分别是读入记录与逐列摘要，JSON 小数按文本保存，精确字节以快照为准。rules.json 为执行规则。数据行从 1 起，不计表头；ref 的 r 为数据行，c 为测量布局序号，field 为原字段。
- ledger.jsonl 覆盖每一测量格，含原键、规范键、原文、类型、因子、换算中间值、目标单位、QC、依据、状态、动作与代表项。converted 可能是无效候选，不能拿去分析。clean.csv 为保留项长表，value 只填可用值。usable.csv 是可用子集，exceptions.csv 收纳不可用或需关注项。duplicates.json 给出成员、分类和代表。用原始快照恢复任何修改。
- field_quality.csv 与 quality.json 分指标计数。missing_codes 包括空白、缺列值、null 和编码缺失，分母为输入格（含关联项），删失与格式错误另计。conversions 计实际换算事件，含仅单位名称变化及后续被隔离者。问题可重叠。保留状态互斥，usable 可用，withheld 缺失或删失，invalid 明确无效，review 需核查。报告状态与任务完成度不同。下游是否可用仍取决于分析目的。
- 从输出目录执行 run.json 的 rerun 命令，结果必须写新目录。verify.py 不调用清洗引擎，重读原始记录、处理日志、结果表，检查主链、换算、QC、计数和文件哈希。不能代替人工审阅字典或证明原文正确。复核时可在副本把 quality.json 的 usable 加 1，检查应失败。
- 失败时查标准错误和可写时的 failure.json。空表、坏编码、字段数不一致、无权限、错误 SQL 或规则都不能当零异常。修复规则后重跑，保留失败原因。对全列缺失标无可用项；无依据不可填补。文件在内存中解析，超大数据按完整业务键分区，跨区先核对主键。仅支持乘法单位；偏移、非线性、精度超过 40 位或复合记录需专门适配。维护时升级规则版本并复跑示例、冲突组和失败样例，再对比逐格差异。
