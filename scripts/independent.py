"""Second implementation: read the frozen source, derive expectations using rational arithmetic."""
import csv, json, re, sqlite3, unicodedata, hashlib
from collections import defaultdict, Counter
from datetime import datetime, timezone
from decimal import Decimal
from fractions import Fraction as Q

def ensure(ok,msg):
    if not ok: raise ValueError(msg)

def source(d,run,c):
    filename=run["snapshot"]
    ensure(filename.startswith("snapshot.") and "/" not in filename and "\\" not in filename,"Unsafe snapshot")
    p=d/filename
    db=c.get("sql") or p.suffix in (".db",".sqlite",".sqlite3")
    if db:
        con=sqlite3.connect(p.resolve().as_uri()+"?mode=ro",uri=True)
        try:
            con.execute("PRAGMA query_only=ON")
            con.execute("PRAGMA trusted_schema=OFF")
            ensure(re.match(r"\s*(select|with)\b",c["sql"],re.I),"Read-only SELECT required")
            con.row_factory=sqlite3.Row
            return [dict(row) for row in con.execute(c["sql"],c.get("params",[]))]
        finally: con.close()
    ensure(hashlib.sha256(p.read_bytes()).hexdigest()==run["source_sha256"],"Source digest mismatch")
    if p.suffix==".json":
        root=json.loads(p.read_text(encoding="utf-8-sig"),parse_float=str)
        for sub in c.get("path",[]): root=root[sub]
        return root
    if p.suffix==".jsonl":
        return [json.loads(line,parse_float=str) for line in p.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    with p.open(encoding=c.get("encoding","utf-8-sig"),newline="") as f:
        return list(csv.DictReader(f,delimiter=c.get("sep","\t" if p.suffix==".tsv" else ","),strict=True))

def text(v): return "" if v is None else str(v)

def identity(row,c):
    result={}
    bad=False
    for col in c["key"]:
        rule=c.get("normalize",{}).get(col,{})
        s=text(row.get(col))
        if row.get(col) is not None:
            if "unicode" in rule: s=unicodedata.normalize(rule["unicode"],s)
            if rule.get("spaces"): s=" ".join(s.split())
            elif rule.get("trim"): s=s.strip()
            if rule.get("casefold"): s=s.casefold()
            s=rule.get("aliases",{}).get(s,s)
            if s in rule.get("missing",[]): s=""
            if rule.get("date") and s:
                try:
                    stamp=datetime.strptime(s,rule["date"])
                    s=(stamp.astimezone(timezone.utc) if stamp.tzinfo else stamp).isoformat()
                except ValueError:
                    s=text(row.get(col)); bad=True
        result[col]=s
        bad=bad or not s.strip()
    return result,bad

def parse(s):
    if not re.fullmatch(r"[-+]?(?:[0-9]*\.[0-9]+|[0-9]+\.?[0-9]*)(?:[eE][+-]?[0-9]+)?",s):
        return None
    try: info=Decimal(s).as_tuple()
    except ArithmeticError: return None
    if abs(info.exponent)>100 or len(info.digits)>40: return None
    return Q(s)

def expect(row,c,layout,bad):
    field=layout["value"]
    raw=row.get(field)
    t=text(raw).strip()
    name=text(row.get(layout["metric"])) if c.get("long") else layout["metric"]
    m=c.get("metric_aliases",{}).get(name.strip(),name.strip())
    r=c["metrics"].get(m,{})
    rawunit=text(row.get(layout["unit"])) if "unit" in layout else layout.get("fixed_unit","")
    u=rawunit.strip()
    qc=text(row.get(layout["qc"])) if "qc" in layout else ""
    expected=dict(metric=m,metric_raw=name,unit_raw=rawunit,qc_raw=qc,has_qc="qc" in layout,
                  raw=raw,field=field,present=field in row,unit=u,target=r.get("target",""),
                  basis=r.get("basis",c["basis"]),operator="",factor="",converted="",limit="",
                  locator={k:row.get(k) for k in c.get("locator",[])},token=t)
    if not r:
        return dict(expected,kind="unclassified",initial_status="review")
    units=r["units"]
    if u not in units:
        if u in r.get("unit_aliases",{}): u=r["unit_aliases"][u]
        elif r.get("micro_alias"): u=next((k for k in units if k.replace("μ","µ")==u.replace("μ","µ")),u)
    expected["unit"]=u
    codes=dict(c.get("missing",{})); codes.update(r.get("missing",{}))
    value=t
    if r.get("fullwidth"):
        value="".join(unicodedata.normalize("NFKC",ch) if ch in "１２３４５６７８９０，．－＋Ｅｅ＜＞" else ch for ch in value)
    if r.get("minus"): value=value.replace("−","-")
    if r.get("decimal_comma") and re.fullmatch(r"(?:<=|>=|<|>|≤|≥)?\s*[-+]?\d+,\d+(?:[Ee][-+]?\d+)?",value):
        value=value.replace(",",".")
    if r.get("scientific"):
        value=re.sub(r"\s*×\s*10\^\s*([-+]?[0-9]+)\Z",lambda a:"e"+a[1],value)
    invalid=r.get("invalid",{})
    if not any(x in codes or x in invalid for x in (t,value)):
        value=r.get("tokens",{}).get(t,value)
    expected["token"]=value
    state="withheld"
    if raw is None: kind="null" if field in row else "absent"
    elif t in codes or value in codes: kind="coded:"+codes[t if t in codes else value]
    elif t in invalid or value in invalid:
        kind="invalid:"+invalid.get(t,invalid.get(value))
        state="invalid"
    elif not t: kind="blank"
    else:
        kind="observed"
        for symbol in ("<=",">=","≤","≥","<",">"):
            if value.startswith(symbol) and len(value)>len(symbol):
                value=value[len(symbol):].strip()
                expected.update(operator=symbol,token=value)
                kind="censored"
                break
        v=parse(value)
        sentinel={Q(s):why for s,why in r.get("numeric_missing",{}).items()}
        if v is None: kind,state="unparsed","review"
        elif kind=="observed" and v in sentinel: kind="coded:"+sentinel[v]
        elif u not in units: state="review"
        else:
            expected["factor"]=str(units[u])
            z=v*Q(str(units[u]))
            if kind=="censored": expected["limit"]=z
            else:
                expected["converted"]=z
                state="usable"
                for bounds,classification in [("review","review"),("bounds","invalid")]:
                    minimum,maximum=r.get(bounds,[None,None])
                    if (minimum is not None and z<Q(str(minimum))) or (maximum is not None and z>Q(str(maximum))):
                        state=classification
                minimum,maximum=r.get("bounds",[None,None])
                if r.get("integer") and z.denominator!=1: state="invalid"
                if r.get("open_min") and z==Q(str(minimum)): state="invalid"
                if r.get("open_max") and z==Q(str(maximum)): state="invalid"
    if "qc" in layout:
        verdict=r.get("qc",{}).get(qc.strip())
        if verdict=="invalid": state="invalid"
        elif verdict!="pass": bad=True
    if bad and state!="invalid": state="review"
    return dict(expected,kind=kind,initial_status=state)

def reconcile(d,run,rules,raw,cells,groups):
    records=source(d,run,rules)
    ensure(records==raw,"Frozen source differs from raw.json")
    index=defaultdict(list)
    expected={}
    layouts=[rules["long"]] if rules.get("long") else rules["wide"]
    for i,row in enumerate(records,1):
        key,bad=identity(row,rules)
        for j,layout in enumerate(layouts,1):
            ref=f"r{i}c{j}"
            a=expect(row,rules,layout,bad)
            a.update(row=i,key=key,raw_key={k:row.get(k) for k in rules["key"]},status=a["initial_status"],
                     duplicate="not_comparable",representative=ref,disposition="retain")
            if key and not bad and a["metric"] in rules["metrics"]:
                a["duplicate"]="unique"
                index[tuple(key.values()),a["metric"]].append(ref)
            expected[ref]=a
    decisions=[]
    for ids in index.values():
        if len(ids)<2: continue
        selected=[k for k in ids if expected[k]["initial_status"]=="usable"]
        distinct={expected[k]["converted"] for k in selected}
        m=expected[ids[0]]["metric"]
        qc=rules["metrics"][m].get("qc",{})
        passed=[k for k in ids if expected[k]["has_qc"] and qc.get(expected[k]["qc_raw"].strip())=="pass"]
        failed=[k for k in ids if expected[k]["has_qc"] and qc.get(expected[k]["qc_raw"].strip())=="invalid"]
        category="unresolved"
        if len(distinct)>1: category="conflict"
        elif len(selected)==len(ids): category="equivalent"
        elif (rules.get("duplicate_policy")=="prefer_pass" and selected and selected==passed and
              len(failed)+len(passed)==len(ids)): category="qc_resolved"
        match=category in ("equivalent","qc_resolved")
        winner=selected[0] if match and rules.get("collapse") else None
        decisions.append(dict(key=expected[ids[0]]["key"],metric=m,category=category,members=ids,
                              representative=winner,basis=rules.get("duplicate_basis",rules["basis"]),
                              valid_candidates=selected))
        for k in ids:
            a=expected[k]
            a["duplicate"]=category
            if k not in selected: continue
            if not match: a["status"]="review"
            elif winner and k!=winner:
                a.update(disposition="linked",representative=winner)
    ensure(groups==decisions,"Duplicate groups do not match raw input")
    for ref,a in expected.items():
        a["value"]=a["converted"] if a["status"]=="usable" and a["disposition"]=="retain" else ""
        for field,v in a.items():
            actual=cells[ref][field]
            ok=(isinstance(actual,str) and bool(actual) and Q(actual)==v) if isinstance(v,Q) else actual==v
            ensure(ok,f"{ref} source recomputation mismatch: {field}")
    return expected
