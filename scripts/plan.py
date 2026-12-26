"""Compile explicit dictionary/workorder rules, propose field matches, expose unresolved facts."""
import argparse, json, re
from pathlib import Path
from collections import Counter,defaultdict
from ledger import read,load_data,profile,validate,canonical_unit,require,string,hashfile

ALIASES={
    "metric":"metric analyte indicator parameter variable 指标 指标名 测量项",
    "value":"reported value result measurement measured_value raw_value numeric_value 数值 值 结果 原始值",
    "unit":"unit units raw_unit 单位 量纲",
    "qc":"qc qc_flag quality_flag qc_status 质控 质控状态",
}
def compile_rules(src,dictionary,order):
    rules=read(order)
    facts=read(dictionary)
    require("metrics" in facts,"Supply a dictionary with a metrics object")
    for k in ("metrics","missing","metric_aliases"):
        if k not in facts: continue
        require(k not in rules or rules[k]==facts[k],"Dictionary/workorder mismatch: "+k)
        rules[k]=facts[k]
    cols,rows=load_data(src,rules)
    queries=[]
    matches={}
    if not rules.get("long") and not rules.get("wide"):
        spec={}
        for role,words in ALIASES.items():
            candidates=[k for k in cols if re.sub(r"[\s-]+","_",k.strip().casefold()) in words.split()]
            matches[role]=candidates
            if len(candidates)==1: spec[role]=candidates[0]
            elif role in ("metric","value") or candidates: queries.append("Resolve column: "+role)
        queries.append("Confirm proposed roles, including presence/absence of unit and QC; use wide if needed")
        rules["long"]=spec
    for k in ("case_id","source","basis","key"):
        if k not in rules: queries.append("Supply "+k+" from case and dictionary")
    layouts=[rules["long"]] if "long" in rules else rules["wide"]
    used=set(rules.get("key",[]))|set(rules.get("locator",[]))
    freq=defaultdict(Counter)
    unknown=Counter()
    for s in layouts:
        for k in ("unit","qc","value","metric"):
            if k in s and not (k=="metric" and rules.get("wide")): used.add(s[k])
        for row in rows:
            m=string(row.get(s.get("metric")) if "long" in rules else s.get("metric")).strip()
            name=rules.get("metric_aliases",{}).get(m,m)
            unit=string(row.get(s["unit"])) if "unit" in s else s.get("fixed_unit","")
            qc=string(row.get(s.get("qc")))
            rule=rules["metrics"].get(name)
            freq[name][(unit,qc)]+=1
            if not rule: unknown["metric "+name]+=1
            else:
                if canonical_unit(unit,rule) not in rule["units"]: unknown[f"{name} unit {unit!r}"]+=1
                if "qc" in s and qc.strip() not in rule.get("qc",{}): unknown[f"{name} QC {qc!r}"]+=1
    # Unknown data codes are evidence. Only unresolved configuration blocks execution.
    if unknown:
        rules["unmapped_input"]=dict(unknown)
    if not queries:
        try: validate(rules,cols)
        except (KeyError,ValueError,TypeError) as e: queries.append(str(e))
    rules["unresolved"]=queries
    rules["rule_sources"]={"dictionary":hashfile(dictionary),"workorder":hashfile(order)}
    evidence=dict(source_sha256=hashfile(src),rows=len(rows),columns=profile(cols,rows),suggestions=matches,
                  remaining_columns=[k for k in cols if k not in used],unmapped=unknown,
                  observed={m:[dict(unit=u,qc=q,count=n) for (u,q),n in counts.items()] for m,counts in freq.items()})
    return rules,evidence

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("input","dictionary","workorder","directory"): p.add_argument(k,type=Path)
    a=p.parse_args()
    cfg,inspection=compile_rules(a.input,a.dictionary,a.workorder)
    a.directory.mkdir(parents=True,exist_ok=False)
    for filename,body in [("rules.json",cfg),("inspection.json",inspection)]:
        (a.directory/filename).write_text(json.dumps(body,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print(json.dumps({"observed":inspection["observed"],"unmapped":inspection["unmapped"],
                      "review":cfg["unresolved"]},ensure_ascii=False))
