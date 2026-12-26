"""Cell Ledger 2.2. Read publication aggregates without statistical imputation."""
import argparse, csv, json, hashlib, re, shutil, sys, sqlite3, unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, getcontext, localcontext
from pathlib import Path

getcontext().prec=100
D=Decimal
def require(b,msg):
    if not b: raise ValueError(msg)

def hashfile(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def unique(items):
    d={}
    for k,v in items:
        require(k not in d,"Duplicate JSON key: "+k)
        d[k]=v
    return d

def loads(s):
    return json.loads(s,object_pairs_hook=unique,parse_float=str,
                      parse_constant=lambda x:require(False,"Non-standard JSON number "+x))

def read(p):
    return loads(Path(p).read_text(encoding="utf-8-sig"))

def packed(x):
    return json.dumps(x,ensure_ascii=False,separators=(",",":"),allow_nan=False)

def save(p,x):
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")

def writecsv(p,rows,fields):
    with p.open("w",encoding="utf8",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def string(x):
    return "" if x is None else str(x)

def number(s):
    s=string(s).strip()
    require(bool(re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?",s)), "Not a decimal")
    v=D(s)
    require(v.is_finite() and abs(v.as_tuple().exponent)<=100 and len(v.as_tuple().digits)<=40,
            "Number exceeds precision limit")
    return v

def dbopen(path):
    con=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
    con.execute("pragma query_only=on")
    con.execute("pragma trusted_schema=off")
    return con

def load_data(src,c):
    fmt=src.suffix.lower()
    if c.get("sql") or fmt in (".sqlite",".sqlite3",".db"):
        with dbopen(src) as db:
            sql=c.get("sql","")
            require(re.match(r"^\s*(SELECT|WITH)\b",sql,re.I) and re.search(r"\border\s+by\b",sql,re.I),
                    "Read-only SQL required, with stable ORDER BY")
            cur=db.execute(sql,c.get("params",[]))
            columns=[d[0] for d in cur.description]
            rows=[dict(zip(columns,r)) for r in cur]
        db.close()
    elif fmt in (".json",".jsonl"):
        if fmt==".json":
            rows=read(src)
            for key in c.get("path",[]): rows=rows[key]
        else: rows=[loads(s) for s in src.read_text(encoding="utf-8-sig").splitlines() if s.strip()]
        require(isinstance(rows,list) and all(isinstance(r,dict) for r in rows),"Expected an array of flat records")
        columns=list(dict.fromkeys(k for r in rows for k in r))
    else:
        with src.open(encoding=c.get("encoding","utf-8-sig"),newline="") as f:
            rd=csv.reader(f,delimiter=c.get("sep","\t" if fmt==".tsv" else ","),strict=True)
            columns=next(rd,[])
            rows=[]
            for i,r in enumerate(rd,1):
                require(len(r)==len(columns),f"Bad field count at record {i}; check quoting/delimiter")
                rows.append(dict(zip(columns,r)))
    require(rows and columns,"Empty input")
    require(len(set(columns))==len(columns) and all(k.strip() for k in columns),"Duplicate or empty column names")
    require(all(not isinstance(v,(dict,list,bytes)) for r in rows for v in r.values()),"Flatten nested or binary fields with provenance first")
    return columns,rows

def profile(cols,rows):
    return {k:dict(absent=sum(k not in r for r in rows),
                   null=sum(k in r and r[k] is None for r in rows),
                   blank=sum(r.get(k) is not None and not string(r[k]).strip() for r in rows),
                   distinct=len(set(string(r.get(k)) for r in rows)),
                   common=Counter(string(r.get(k)) for r in rows).most_common(5)) for k in cols}

def norm(raw,rule):
    if raw is None: return ""
    t=string(raw)
    if rule.get("unicode"): t=unicodedata.normalize(rule["unicode"],t)
    if rule.get("trim"): t=t.strip()
    if rule.get("spaces"): t=" ".join(t.split())
    if rule.get("casefold"): t=t.casefold()
    t=rule.get("aliases",{}).get(t,t)
    if t in rule.get("missing",[]): return ""
    if t and rule.get("date"):
        dt=datetime.strptime(t,rule["date"])
        if dt.tzinfo: dt=dt.astimezone(timezone.utc)
        return dt.isoformat()
    return t

def validate(c,cols):
    require(c.get("case_id") not in (None,""),"Missing case_id")
    require(not c.get("unresolved"),"Resolve rule draft questions before running")
    require(c.get("source") and c.get("basis"),"Supply source and dictionary/workorder references")
    keys=c["key"]
    require(isinstance(keys,list) and len(keys)==len(set(keys)),"key must be a list of distinct contextual fields")
    require(bool(keys) or not c.get("collapse"),"Cannot collapse without an approved natural key")
    require(isinstance(c.get("collapse",False),bool),"collapse must be boolean")
    require(isinstance(c.get("metrics"),dict) and c["metrics"],"Expected per-metric dictionary")
    require(c.get("duplicate_policy","conservative") in ("conservative","prefer_pass"),"Unknown duplicate policy")
    if c.get("duplicate_policy")=="prefer_pass":
        require(keys and c.get("duplicate_basis"),"Cite the QC priority rule and use a natural key")
    required=set(keys)|set(c.get("normalize",{}))|set(c.get("locator",[]))
    require(bool(c.get("long"))!=bool(c.get("wide")),"Specify either long or wide")
    layouts=[c["long"]] if c.get("long") else c["wide"]
    require(isinstance(layouts,list) and layouts,"Empty layout")
    require(len(set(s["value"] for s in layouts))==len(layouts),"Repeated measurement column")
    for spec in layouts:
        required.add(spec["value"])
        if c.get("long"): required.add(spec["metric"])
        else: require(spec["metric"] in c["metrics"],"Unknown wide metric")
        for k in ("unit","qc"):
            if k in spec: required.add(spec[k])
        require(not ("unit" in spec and "fixed_unit" in spec),"Choose per-cell or fixed unit")
        require(spec["value"] not in keys,"Measurement value cannot be part of identity")
        roles=[spec[k] for k in ("value","unit","qc") if k in spec]
        if c.get("long"): roles.append(spec["metric"])
        require(len(set(roles))==len(roles),"Measurement, metric, unit and QC roles overlap")
    require(not required-set(cols),"Missing columns: "+str(sorted(required-set(cols))))
    require(set(c.get("normalize",{}))<=set(keys),"Only normalize identity fields")
    for name,r in c["metrics"].items():
        require(r.get("basis") and "target" in r and r.get("units"),"Missing rule source/target/conversions: "+name)
        for u,f in r["units"].items():
            require(number(f)>0,"Invalid multiplier for "+u)
            if u==r["target"]: require(number(f)==1,"Target must map to itself")
        if r.get("micro_alias"):
            factors={}
            for u,f in r["units"].items():
                require(factors.setdefault(u.replace("µ","μ"),number(f))==number(f),"Conflicting micro-unit factors")
        for field in ("bounds","review"):
            if field in r:
                lo,hi=r[field]
                if lo is not None: number(lo)
                if hi is not None: number(hi)
                if None not in (lo,hi): require(number(lo)<=number(hi),"Reversed limits")
        require(set(r.get("qc",{}).values())<= {"pass","invalid","review"},"Unknown QC action")
        for option in ("minus","decimal_comma","fullwidth","micro_alias","scientific","integer","open_min","open_max"):
            require(isinstance(r.get(option,False),bool),"Expected boolean: "+option)
        for index,option in enumerate(("open_min","open_max")):
            if r.get(option):
                require(r.get("bounds",[None,None])[index] is not None,"Missing bound for "+option)
        invalid=r.get("invalid",{})
        require(isinstance(invalid,dict) and all(isinstance(why,str) and why.strip() for why in invalid.values()),
                "Supply reasons for invalid source codes")
        for alias,u in r.get("unit_aliases",{}).items():
            require(u in r["units"] and alias not in r["units"],"Invalid or ambiguous unit alias "+alias)
        codes={**c.get("missing",{}),**r.get("missing",{})}
        for raw in invalid:
            require(raw.strip() and raw==raw.strip() and raw not in codes and lex(raw,r) not in codes,
                    "Invalid source code overlaps missing or blank")
        for key,reason in codes.items():
            canonical=lex(key,r)
            require(reason and codes.get(canonical,reason)==reason,"Contradictory missing codes")
        seen={}
        for k,why in r.get("numeric_missing",{}).items():
            require(seen.setdefault(number(k),why)==why,"Conflicting numeric sentinels")
        for raw in invalid:
            try: numeric_code=number(lex(raw,r))
            except ValueError: continue
            require(numeric_code not in seen,"Invalid code overlaps numeric sentinel")
        for k,why in codes.items():
            try: num=number(lex(k,r))
            except ValueError: continue
            require(seen.get(num,why)==why,"Conflicting exact and numeric sentinels")
        for k,v in r.get("tokens",{}).items():
            require(k.strip() and k not in c.get("missing",{}) and k not in r.get("missing",{}),
                    "Token repair cannot impute missing values")
            require(isinstance(v,str) and lex(k,r) not in codes,"Unsafe token replacement")
            require(k not in invalid and lex(k,r) not in invalid, "Cannot repair an explicitly invalid value")
            original=lex(k,r)
            if original.startswith(("<",">","≤","≥")):
                require(original==v,"Token repair would change a censoring limit")
            try: z=number(lex(k,r))
            except ValueError: continue
            require(z not in seen and number(v)==z,"Do not rewrite a number as another value")
    return layouts

WIDTH=str.maketrans("０１２３４５６７８９．，＋－Ｅｅ＜＞","0123456789.,+-Ee<>")
def lex(raw,rule):
    s=string(raw).strip()
    if rule.get("fullwidth"): s=s.translate(WIDTH)
    if rule.get("minus"): s=s.replace("−","-")
    if rule.get("decimal_comma") and re.fullmatch(r"(?:[<>]=?|[≤≥])?\s*[+-]?\d+,\d+(?:[eE][+-]?\d+)?",s):
        s=s.replace(",",".")
    if rule.get("scientific"):
        s=re.sub(r"\s*×\s*10\^\s*([+-]?[0-9]+)$",r"e\1",s)
    return s

def canonical_unit(raw,rule):
    u=raw.strip()
    if u in rule["units"]: return u
    if u in rule.get("unit_aliases",{}): return rule["unit_aliases"][u]
    if rule.get("micro_alias"):
        choices=[v for v in rule["units"] if v.replace("µ","μ")==u.replace("µ","μ")]
        if len(choices)==1: return choices[0]
    return u

def outside(z,limits):
    lo,hi=limits
    return (lo is not None and z<number(lo)) or (hi is not None and z>number(hi))

def evaluate(cell,rule,c,problems):
    flags=[]
    raw=cell["raw"]
    x=string(raw).strip()
    kind="observed"
    action="usable"
    factor=converted=limit=op=""
    unit=canonical_unit(cell["unit_raw"],rule) if rule else cell["unit_raw"].strip()
    if unit!=cell["unit_raw"]: flags.append("unit_normalization")
    token=x
    if not rule:
        flags.append("unknown_metric")
        kind="unclassified"
        action="review"
    else:
        codes={**c.get("missing",{}),**rule.get("missing",{})}
        token=lex(x,rule)
        invalid=rule.get("invalid",{})
        if x not in codes and token not in codes and x not in invalid and token not in invalid:
            token=rule.get("tokens",{}).get(x,token)
        if raw is not None and token!=str(raw): flags.append("format_repair")
        if raw is None: kind="null" if cell["present"] else "absent"
        elif x in codes: kind="coded:"+codes[x]
        elif token in codes: kind="coded:"+codes[token]
        elif x in invalid or token in invalid:
            kind="invalid:"+invalid[x if x in invalid else token]
            flags.append("invalid_source")
            action="invalid"
        elif not x: kind="blank"
        else:
            matched=re.fullmatch(r"(<=|>=|≤|≥|<|>)\s*(.+)",token)
            if matched:
                op,token=matched.groups()
                kind="censored"
            try: value=number(token)
            except (ValueError,InvalidOperation):
                kind="unparsed"
                flags.append("invalid_number")
                action="review"
            else:
                sentinels={number(k):v for k,v in rule.get("numeric_missing",{}).items()}
                if not op and value in sentinels:
                    kind="coded:"+sentinels[value]
                elif unit not in rule["units"]:
                    flags.append("unknown_unit")
                    action="review"
                else:
                    factor=string(rule["units"][unit])
                    z=value*number(factor)
                    if unit!=rule["target"] or D(factor)!=1: flags.append("unit_conversion")
                    if op: limit=format(z,"f")
                    else:
                        converted=format(z,"f")
                        bounds=rule.get("bounds",[None,None])
                        if (outside(z,bounds) or (rule.get("open_min") and z==number(bounds[0]))
                                or (rule.get("open_max") and z==number(bounds[1]))):
                            flags.append("outside_bounds")
                            action="invalid"
                        if rule.get("integer") and z!=z.to_integral_value():
                            flags.append("non_integer")
                            action="invalid"
                        if outside(z,rule.get("review",[None,None])):
                            flags.append("review_range")
                            if action=="usable": action="review"
        if kind not in ("observed","unparsed") and action=="usable": action="withheld"
        if unit not in rule["units"] and "unknown_unit" not in flags:
            flags.append("unknown_unit")
        q=cell["qc_raw"].strip()
        if cell["has_qc"]:
            verdict=rule.get("qc",{}).get(q,"unknown")
            if verdict!="pass":
                flags.append("qc_"+verdict)
                if verdict=="invalid": action="invalid"
                elif action!="invalid": action="review"
    flags.extend(problems)
    if problems and action!="invalid": action="review"
    cell.update(kind=kind,flags=flags,token=token,unit=unit,operator=op,limit=limit,factor=factor,
                converted=converted,target=rule.get("target","") if rule else "",
                initial_status=action,status=action,basis=rule["basis"] if rule else c["basis"])

def expand(c,rows,layouts):
    cells=[]
    for i,row in enumerate(rows,1):
        normalized={}
        problems=[]
        for k in c["key"]:
            try: normalized[k]=norm(row.get(k),c.get("normalize",{}).get(k,{}))
            except ValueError:
                normalized[k]=string(row.get(k))
                problems.append("invalid_key:"+k)
            if not normalized[k].strip(): problems.append("missing_key:"+k)
        rawkey={k:row.get(k) for k in c["key"]}
        locator={k:row.get(k) for k in c.get("locator",[])}
        for j,s in enumerate(layouts,1):
            col=s["value"]
            m=string(row.get(s["metric"])) if c.get("long") else s["metric"]
            metric=c.get("metric_aliases",{}).get(m.strip(),m.strip())
            unit=string(row.get(s["unit"])) if "unit" in s else s.get("fixed_unit","")
            qc=string(row.get(s["qc"])) if "qc" in s else ""
            cell=dict(ref=f"r{i}c{j}",row=i,field=col,locator=locator,raw_key=rawkey,key=normalized,
                      metric_raw=m,metric=metric,present=col in row,raw=row.get(col),
                      unit_raw=unit,has_qc="qc" in s,qc_raw=qc)
            evaluate(cell,c["metrics"].get(metric),c,problems)
            cells.append(cell)
    return cells

def dedup(c,cells):
    buckets=defaultdict(list)
    for a in cells:
        a.update(disposition="retain",representative=a["ref"],duplicate="unique")
        if not c["key"] or any("key:" in f for f in a["flags"]) or a["metric"] not in c["metrics"]:
            a["duplicate"]="not_comparable"
            continue
        buckets[packed([a["key"],a["metric"]])].append(a)
    groups=[]
    for seq in buckets.values():
        if len(seq)<2: continue
        values={D(a["converted"]) for a in seq if a["status"]=="usable"}
        all_valid=all(a["status"]=="usable" for a in seq)
        mode="conflict" if len(values)>1 else "equivalent" if all_valid else "unresolved"
        accepted=[a for a in seq if a["initial_status"]=="usable"]
        rejected=[a for a in seq if "qc_invalid" in a["flags"]]
        if (c.get("duplicate_policy")=="prefer_pass" and len(values)==1 and rejected
                and len(accepted)+len(rejected)==len(seq) and all(a["has_qc"] for a in accepted)):
            mode="qc_resolved"
        first=accepted[0]["ref"] if accepted else None
        collapse=mode in ("equivalent","qc_resolved") and c.get("collapse",False)
        groups.append(dict(key=seq[0]["key"],metric=seq[0]["metric"],category=mode,
                           members=[a["ref"] for a in seq],representative=first if collapse else None,
                           basis=c.get("duplicate_basis",c["basis"]),valid_candidates=[a["ref"] for a in accepted]))
        for a in seq:
            a["duplicate"]=mode
            if collapse and a["initial_status"]=="usable":
                a["representative"]=first
                if a["ref"]!=first: a["disposition"]="linked"
            elif mode not in ("equivalent","qc_resolved"):
                a["flags"].append("duplicate_"+mode)
                if a["status"]=="usable": a["status"]="review"
    for a in cells:
        a["value"]=a["converted"] if a["status"]=="usable" and a["disposition"]=="retain" else ""
    return groups

OUTPUT=["ref","row","field","locator","key","metric","value","target","status","kind","operator","limit","duplicate","flags"]

def export_row(a):
    return {k:packed(a[k]) if isinstance(a[k],(dict,list)) else a[k] for k in OUTPUT}

def record_export(d, cols, rows, layouts, cells):
    """Preserve source row order and append one block per measurement column."""
    prefix="clean__"
    while any(name.startswith(prefix) for name in cols):
        prefix="_"+prefix
    attributes=("value","target","status","kind","operator","limit","flags","ref","representative")
    columns=list(cols)
    for layout in layouts:
        columns.extend(prefix+layout["value"]+"__"+key for key in attributes)
    def aligned_rows():
        for i,row in enumerate(rows):
            output=dict(row)
            for j,layout in enumerate(layouts):
                cell=cells[i*len(layouts)+j]
                for key in attributes:
                    value=cell[key]
                    if key=="flags": value=packed(value)
                    if key=="status" and cell["disposition"]=="linked": value="linked"
                    output[prefix+layout["value"]+"__"+key]=value
            yield output
    writecsv(d/"records.csv",aligned_rows(),columns)
    return prefix

def row_events(a):
    yield from a["flags"]
    yield "status:"+("linked" if a["disposition"]=="linked" else a["status"])
    if a["duplicate"] not in ("unique","not_comparable"):
        yield "duplicate_member"
    if a["kind"] in ("blank","absent","null") or a["kind"].startswith("coded:"):
        yield "missing"
    if a["kind"]=="censored": yield "censored"

def impact(cells, groups):
    statuses=Counter(a["status"] for a in cells if a["disposition"]=="retain")
    rows=defaultdict(set)
    examples={}
    for a in cells:
        for event in row_events(a):
            rows[event].add(a["row"])
            examples.setdefault(event,a["ref"])
    return {
        "retained_by_status":{k:statuses[k] for k in ("usable","withheld","invalid","review")},
        "duplicate_group_count":len(groups),
        "duplicate_member_cells":sum(len(g["members"]) for g in groups),
        "affected_rows":{key:len(value) for key,value in sorted(rows.items())},
        "example_refs":examples
    }

def fraction(n,total):
    if not total: return ""
    with localcontext() as ctx:
        ctx.prec=12
        return str(D(n)/total)

def report(cells,groups,rows,cols,c):
    fields=[]
    for m in sorted(set(c["metrics"])|{a["metric"] for a in cells}):
        seq=[a for a in cells if a["metric"]==m]
        retained=[a for a in seq if a["disposition"]=="retain"]
        missing=sum(a["kind"] in ("absent","null","blank") or a["kind"].startswith("coded:") for a in seq)
        fields.append(dict(metric=m,source_cells=len(seq),missing_codes=missing,
                           missing_fraction=fraction(missing,len(seq)),
                           censored=sum(a["kind"]=="censored" for a in seq),
                           unparsed=sum(a["kind"]=="unparsed" for a in seq),
                           conversions=sum("unit_conversion" in a["flags"] for a in seq),
                           outside_bounds=sum("outside_bounds" in a["flags"] for a in seq),
                           qc_invalid=sum("qc_invalid" in a["flags"] for a in seq),
                           key_changes=sum(any(a["key"][k]!=string(v) for k,v in a["raw_key"].items()) for a in seq),
                           format_repairs=sum("format_repair" in a["flags"] for a in seq),
                           unit_repairs=sum("unit_normalization" in a["flags"] for a in seq),
                           initially_usable=sum(a["initial_status"]=="usable" for a in seq),
                           retained_missing=sum(a["kind"] in ("absent","null","blank") or a["kind"].startswith("coded:") for a in retained),
                           duplicate_groups=sum(g["metric"]==m for g in groups),
                           linked=len(seq)-len(retained),retained=len(retained),
                           **{state:sum(a["status"]==state for a in retained)
                              for state in ("usable","withheld","invalid","review")},
                           usable_zero=sum(a["value"]!="" and D(a["value"])==0 for a in retained)))
    warnings=[]
    if c.get("unmapped_input"):
        warnings.append("Unmapped source codes: check rules.json / unmapped_input and decisions.csv")
    if not c["key"]: warnings.append("Identity unknown: duplicate analysis disabled")
    for f in fields:
        if not f["usable"]: warnings.append(f"{f['metric']}: no usable output values")
        if f["review"]: warnings.append(f"{f['metric']}: review unresolved records")
        if f["duplicate_groups"] and not c.get("collapse"): warnings.append(f"{f['metric']}: check repeat weighting")
    return dict(case_id=c.get("case_id"),source=c["source"],basis=c["basis"],**impact(cells,groups),
                input_rows=len(rows),input_fields=cols,source_cells=len(cells),
                output_cells=sum(f["retained"] for f in fields),linked=sum(f["linked"] for f in fields),
                usable=sum(f["usable"] for f in fields),issues=Counter(v for a in cells for v in a["flags"]),
                kinds=Counter(a["kind"] for a in cells),duplicate_groups=Counter(g["category"] for g in groups),
                status="review" if warnings else "processed",uncertainty=warnings,fields=fields)

def quality_note(q,c,cells,groups):
    def flat(value): return str(value).replace("|",r"\|").replace("\n"," ").replace("\r"," ")
    lines=["# 清洗复核记录", "",f"案例 {flat(q['case_id'])}　来源 {flat(q['source'])}",
           "",f"处理依据为 {flat(q['basis'])}。", "",
           f"读取 {q['input_rows']} 条记录。{q['source_cells']} 个测量格中保留 {q['output_cells']} 格，"
           f"另有 {q['linked']} 格关联到等值代表。保留项中有 {q['usable']} 格可用。",
           "", "| 指标 | 来源格 | 缺失 | 删失 | 越界 | QC 无效 | 换算 | 重复组 | 关联 | 可用 | 暂缺 | 无效 | 待核 |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for f in q["fields"]:
        keys="metric source_cells missing_codes censored outside_bounds qc_invalid conversions duplicate_groups linked usable withheld invalid review"
        lines.append("| "+" | ".join(flat(f[k]) for k in keys.split())+" |")
    lines.extend(["","缺失分母为各指标全部来源格。越界与 QC 异常可以重叠，四种保留状态互斥。"
                  "这里只统计表格质量，未填补原始数据，也未据此推断个体或总体。","",
                  "## 字段依据和定位",""])
    for f in q["fields"]:
        m=f["metric"]
        spec=c["metrics"].get(m,{})
        lines.append(f"### {flat(m) or '空指标名'}")
        lines.extend(["",f"依据为 {flat(spec.get('basis','未映射'))}。目标单位 {flat(spec.get('target','未知'))}。"
                      f"按输入格统计，缺失 {f['missing_codes']}/{f['source_cells']}，"
                      f"初始可用 {f['initially_usable']} 格，最终可用 {f['usable']} 格，其中真零 {f['usable_zero']} 格。",""])
        samples=defaultdict(list)
        for a in cells:
            if a["metric"]!=m: continue
            for event in set(a["flags"]+[a["kind"]]):
                samples[event].append(a["ref"])
        for event,refs in sorted(samples.items()):
            lines.append(f"- {flat(event)} 共 {len(refs)} 格，定位示例 {', '.join(refs[:4])}")
        lines.append("")
    lines.extend(["## 原表影响范围","",
                  f"共 {q['duplicate_group_count']} 个重复组，涉及 {q['duplicate_member_cells']} 格。"
                  "以下按原始行号去重，宽表同一行可能出现在多类事件中。",
                  "", "| 事件 | 涉及原行 / 输入行 | 首条定位与原值 | 判定结果 |",
                  "|---|---:|---|---|"])
    by_ref={a["ref"]:a for a in cells}
    for event,count in q["affected_rows"].items():
        sample=by_ref[q["example_refs"][event]]
        where=flat(packed(sample["locator"])) if sample["locator"] else ""
        state="linked" if sample["disposition"]=="linked" else sample["status"]
        example=flat(packed(sample["raw"]))[:80]
        result=flat(sample["value"]+" "+sample["target"]) if sample["value"] else "空"
        lines.append(f"| {flat(event)} | {count}/{q['input_rows']} | {where} {sample['ref']} {example} | {state} · {result} |")
    lines.extend(["","records.csv 按输入顺序保留原列及逐格结果。"
                  "保留状态以 clean.csv 为准，关联格可通过 representative 回查。",
                  "","## 使用边界","",f"重复组判定依据为 {flat(c.get('duplicate_basis',c['basis']))}。",
                  "全部变更见 decisions.csv，关联关系见 duplicates.json。下游仅从 usable.csv 取合格标量，"
                  "需要单独评估重复权重、可比性与缺失机制。"])
    for warning in q["uncertainty"]: lines.append("- "+flat(warning))
    return "\n".join(lines)+"\n"

def run(src,c,d):
    snap=d/("snapshot"+(src.suffix.lower() or ".csv"))
    if c.get("sql") or src.suffix.lower() in (".db",".sqlite",".sqlite3"):
        db=dbopen(src)
        backup=sqlite3.connect(snap)
        try: db.backup(backup)
        finally: backup.close();db.close()
    else: shutil.copyfile(src,snap)
    save(d/"rules.json",c)
    for name in ["ledger.py","verify.py","independent.py","deliver.py"]:
        shutil.copyfile(Path(__file__).with_name(name),d/name)
    cols,rows=load_data(snap,c)
    save(d/"raw.json",rows)
    save(d/"profile.json",profile(cols,rows))
    layouts=validate(c,cols)
    cells=expand(c,rows,layouts)
    groups=dedup(c,cells)
    save(d/"duplicates.json",groups)
    with (d/"ledger.jsonl").open("w",encoding="utf8",newline="\n") as f:
        for a in cells: f.write(packed(a)+"\n")
    audit_fields=["ref","row","field","locator","metric_raw","metric","raw_key","key","raw",
                  "token","unit_raw","unit","factor","converted","target","qc_raw","kind",
                  "operator","limit","initial_status","duplicate","representative",
                  "disposition","status","value","flags","basis"]
    writecsv(d/"decisions.csv",[{k:packed(a[k]) if k in ("locator","raw_key","key","flags","raw") else a[k]
                                  for k in audit_fields} for a in cells],audit_fields)
    kept=[export_row(a) for a in cells if a["disposition"]=="retain"]
    writecsv(d/"clean.csv",kept,OUTPUT)
    writecsv(d/"usable.csv",[r for r in kept if r["status"]=="usable"],OUTPUT)
    writecsv(d/"exceptions.csv",[r for r in kept if r["status"]!="usable" or r["flags"]!="[]" and
              any(x not in ("format_repair","unit_conversion","unit_normalization") for x in loads(r["flags"]))],OUTPUT)
    q=report(cells,groups,rows,cols,c)
    q["record_prefix"]=record_export(d,cols,rows,layouts,cells)
    save(d/"quality.json",q)
    (d/"quality.md").write_text(quality_note(q,c,cells,groups),encoding="utf8")
    writecsv(d/"field_quality.csv",q["fields"],list(q["fields"][0]))
    save(d/"run.json",dict(version="2.2",python=sys.version,sqlite=sqlite3.sqlite_version,
         unicode=unicodedata.unidata_version,source_name=src.name,source_sha256=hashfile(src),
         snapshot=snap.name,randomness="none",rerun=f"python ledger.py {snap.name} rules.json replay",
         stages=["snapshot","parse","validate","normalize","QC","reconcile","export"],
         hashes={p.name:hashfile(p) for p in sorted(d.iterdir()) if p.is_file()}))
    from verify import verify
    verify(d)
    print(packed({k:q[k] for k in ["status","input_rows","source_cells","output_cells","linked","usable","uncertainty"]}))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    parser.add_argument("rules",type=Path,nargs="?")
    parser.add_argument("out",type=Path,nargs="?")
    parser.add_argument("--inspect",action="store_true")
    args=parser.parse_args()
    if args.inspect:
        cfg=read(args.rules) if args.rules else {}
        if args.input.suffix.lower() in (".db",".sqlite",".sqlite3") and not cfg.get("sql"):
            with dbopen(args.input) as conn:
                print(packed(dict(conn.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('table','view')"))))
        else:
            cols,rows=load_data(args.input,cfg)
            print(packed({"n":len(rows),"sha256":hashfile(args.input),"profile":profile(cols,rows)}))
    else:
        if not args.rules or not args.out: parser.error("Expected INPUT RULES NEW_DIRECTORY")
        args.out.mkdir(parents=True,exist_ok=True)
        require(not any(args.out.iterdir()),"Choose an empty directory to prevent overwriting evidence")
        try: run(args.input,read(args.rules),args.out)
        except Exception as exc:
            save(args.out/"failure.json",dict(status="failed",error=type(exc).__name__,reason=str(exc)))
            raise
