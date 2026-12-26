"""Independent output reconciliation, no import of the cleaning engine."""
from pathlib import Path
from collections import Counter, defaultdict
from decimal import Decimal as D, getcontext, localcontext
from independent import reconcile
import csv,sys,json,hashlib
getcontext().prec=100

def check(ok,msg):
    if not ok: raise ValueError(msg)

def check_records(path, raw, layouts, quality, cells, expected, groups):
    prefix=quality["record_prefix"]
    fields=quality["input_fields"]
    with path.open(encoding="utf8",newline="") as stream:
        rows=csv.DictReader(stream,strict=True)
        suffixes="value target status kind operator limit flags ref representative".split()
        extras=[prefix+s["value"]+"__"+k for s in layouts for k in suffixes]
        check(rows.fieldnames==fields+extras,"Source-aligned columns differ")
        for i,source in enumerate(raw,1):
            row=next(rows,None)
            check(row is not None and None not in row,f"Misaligned input record {i}")
            for k in fields:
                original="" if source.get(k) is None else str(source[k])
                check(row[k]==original,f"Source field mismatch at {i}, {k}")
            for j,spec in enumerate(layouts,1):
                ref=f"r{i}c{j}"
                cell=cells[ref]
                block=prefix+spec["value"]+"__"
                for k in suffixes:
                    actual=row[block+k]
                    value=cell[k]
                    if k=="flags": actual=json.loads(actual)
                    if k=="status" and expected[ref]["disposition"]=="linked":
                        value="linked"
                    check(actual==value,f"Source-aligned {ref} {k} differs")
        check(next(rows,None) is None,"Extra source-aligned records")
    totals=Counter()
    affected=defaultdict(set)
    samples={}
    for ref,a in expected.items():
        state=a["status"] if a["disposition"]=="retain" else "linked"
        if state!="linked": totals[state]+=1
        events=set(cells[ref]["flags"])
        events.add("status:"+state)
        if a["kind"].startswith("coded:") or a["kind"] in ("absent","null","blank"): events.add("missing")
        if a["kind"]=="censored": events.add("censored")
        if a["duplicate"] not in ("unique","not_comparable"): events.add("duplicate_member")
        for event in events:
            affected[event].add(a["row"])
            samples.setdefault(event,ref)
    check(quality["retained_by_status"]=={s:totals[s] for s in ("usable","invalid","review","withheld")},
          "Retained status breakdown")
    check(quality["affected_rows"]=={k:len(v) for k,v in affected.items()},"Affected row counts")
    check(quality["example_refs"]==samples,"Event examples")
    members={ref for group in groups for ref in group["members"]}
    check(quality["duplicate_group_count"]==len(groups) and quality["duplicate_member_cells"]==len(members),
          "Duplicate membership totals")

def verify(d):
    def obj(n): return json.loads((d/n).read_text(encoding="utf8"))
    def tab(n):
        with (d/n).open(encoding="utf8",newline="") as f: return list(csv.DictReader(f))
    rules,raw,run=obj("rules.json"),obj("raw.json"),obj("run.json")
    quality=obj("quality.json")
    changes=[json.loads(s) for s in (d/"ledger.jsonl").read_text(encoding="utf8").splitlines()]
    records=tab("clean.csv")
    layouts=[rules["long"]] if rules.get("long") else rules["wide"]
    expected={f"r{i}c{j}" for i in range(1,len(raw)+1) for j in range(1,len(layouts)+1)}
    cells={r["ref"]:r for r in changes}
    retained={r["ref"]:r for r in records}
    check(len(expected)==len(changes) and expected==set(cells),"Missing or duplicate input cells")
    check(len(retained)==len(records),"Repeated output reference")
    groups=obj("duplicates.json")
    recomputed=reconcile(d,run,rules,raw,cells,groups)
    if run.get("version")=="2.2":
        check_records(d/"records.csv",raw,layouts,quality,cells,recomputed,groups)
    decisions=tab("decisions.csv")
    check(len(decisions)==len(changes),"Decision coverage")
    for line,a in zip(decisions,changes):
        check({"ref","value","raw","status","disposition","basis","flags"}<=set(line),"Decision columns")
        for k,v in line.items():
            check((json.loads(v) if k in ("locator","raw_key","key","flags","raw") else v)==
                  (str(a[k]) if k=="row" else a[k]),"Decision mismatch: "+a["ref"]+" "+k)
    check(quality["case_id"]==rules["case_id"] and quality["source"]==rules["source"] and quality["basis"]==rules["basis"],"Source identity mismatch")
    check(quality["duplicate_groups"]==Counter(g["category"] for g in groups),"Duplicate totals")
    check(quality["kinds"]==Counter(a["kind"] for a in recomputed.values()),"Source kind totals")
    check(quality["issues"]==Counter(f for a in changes for f in a["flags"]),"Issue totals")
    linked=set()
    for ref,a in cells.items():
        row=raw[a["row"]-1]
        layout=layouts[int(ref.split("c")[1])-1]
        col=layout["value"]
        check(a["field"]==col and row.get(col)==a["raw"] and (col in row)==a["present"],ref+" raw mismatch")
        check(a["raw_key"]=={k:row.get(k) for k in rules["key"]},ref+" raw key mismatch")
        metric=a["metric"]
        rule=rules["metrics"].get(metric)
        if a["factor"]:
            factor=D(rule["units"][a["unit"]])
            check(factor==D(a["factor"]) and a["target"]==rule["target"],ref+" unit mismatch")
            check(D(a["limit"] if a["operator"] else a["converted"])==D(a["token"])*factor,ref+" scaling error")
        if a["disposition"]=="linked":
            link=a["representative"]
            b=cells[link]
            check(rules.get("collapse") and link in retained and a["key"]==b["key"] and
                  metric==b["metric"] and a["status"]==b["status"]=="usable" and
                  D(a["converted"])==D(b["value"]) and not a["value"],ref+" invalid merge")
            linked.add(ref)
            continue
        r=retained[ref]
        for k,v in r.items():
            check((json.loads(v) if k in ("key","flags","locator") else v)==
                  (str(a[k]) if k=="row" else a[k]),ref+" output mismatch "+k)
        if r["status"]=="usable":
            check(r["kind"]=="observed" and r["value"]==a["converted"] and bool(a["factor"]),ref+" unusable value leaked")
            if a["has_qc"]: check(rule.get("qc",{}).get(a["qc_raw"].strip())=="pass",ref+" QC not passed")
            lo,hi=rule.get("bounds",[None,None])
            z=D(r["value"])
            check((lo is None or z>=D(lo)) and (hi is None or z<=D(hi)),ref+" hard bound error")
        else: check(r["value"]=="",ref+" unexpected substitution")
    check(not linked.intersection(retained) and linked|set(retained)==expected,"Cell conservation failed")
    usable=[r for r in records if r["status"]=="usable"]
    check(usable==tab("usable.csv"),"Downstream subset mismatch")
    check(tab("exceptions.csv")==[r for r in records if r["status"]!="usable" or
          set(json.loads(r["flags"]))-{"format_repair","unit_conversion","unit_normalization"}],"Exceptions mismatch")
    check([len(raw),len(expected),len(records),len(linked),len(usable)]==
          [quality[k] for k in ("input_rows","source_cells","output_cells","linked","usable")],"Report totals mismatch")
    summary=tab("field_quality.csv")
    check(summary==[{k:str(v) for k,v in r.items()} for r in quality["fields"]],"Field reports disagree")
    check({r["metric"] for r in summary}==set(rules["metrics"])|{a["metric"] for a in changes},"Metric coverage")
    for r in summary:
        m=r["metric"]
        sub=[a for a in changes if a["metric"]==m]
        kept=[a for a in records if a["metric"]==m]
        independent=[a for a in recomputed.values() if a["metric"]==m]
        check(int(r["key_changes"])==sum(any(("" if v is None else str(v))!=a["key"][k] for k,v in a["raw_key"].items()) for a in independent),m+" key changes")
        check(int(r["duplicate_groups"])==sum(g["metric"]==m for g in groups),m+" duplicate groups")
        check(int(r["initially_usable"])==sum(a["initial_status"]=="usable" for a in independent),m+" original usable")
        check(int(r["unit_repairs"])==sum(a["unit_raw"]!=a["unit"] for a in independent),m+" unit repairs")
        check(int(r["format_repairs"])==sum("format_repair" in a["flags"] for a in sub),m+" format repairs")
        for key in ("unparsed","censored"):
            check(int(r[key])==sum(a["kind"]==key for a in independent),m+" "+key)
        check(int(r["retained_missing"])==sum(a["kind"] in ("absent","null","blank") or a["kind"].startswith("coded:") for a in kept),m+" retained missing")
        with localcontext() as ctx:
            ctx.prec=12
            check(r["missing_fraction"]==(str(D(r["missing_codes"])/len(sub)) if sub else ""),m+" missing fraction")
        check(int(r["source_cells"])==len(sub)==int(r["linked"])+len(kept) and
              int(r["retained"])==len(kept),m+" denominator mismatch")
        check(int(r["missing_codes"])==sum(a["kind"] in ("blank","absent","null") or
              a["kind"].startswith("coded:") for a in sub),m+" missing count")
        for field,event in [("conversions","unit_conversion"),("outside_bounds","outside_bounds"),("qc_invalid","qc_invalid")]:
            check(int(r[field])==sum(event in a["flags"] for a in sub),m+" issue count "+field)
        for state in ("usable","invalid","withheld","review"):
            check(int(r[state])==sum(a["status"]==state for a in kept),m+" status mismatch "+state)
        check(int(r["usable_zero"])==sum(a["value"]!="" and D(a["value"])==0 for a in kept),m+" zero count")
    mandatory={"ledger.py","verify.py","independent.py","deliver.py","rules.json","raw.json","profile.json","quality.md",
               "clean.csv","usable.csv","exceptions.csv","field_quality.csv","quality.json","duplicates.json",
               "decisions.csv","ledger.jsonl",run["snapshot"]}
    if run.get("version")=="2.2": mandatory.add("records.csv")
    check(mandatory<=set(run["hashes"]),"Incomplete audit manifest")
    for n,h in run["hashes"].items():
        check(n==Path(n).name and hashlib.sha256((d/n).read_bytes()).hexdigest()==h,"File changed: "+n)
    print(f"Verified {len(expected)} source cells = {len(records)} retained + {len(linked)} linked; {len(usable)} usable.")
    return quality

if __name__=="__main__":
    verify(Path(sys.argv[1]))
