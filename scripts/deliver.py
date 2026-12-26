"""Validate a case result. Optionally build a separate candidate from verified bindings."""
import argparse, csv, json, math, re, sys
from pathlib import Path
from verify import verify

def check(ok,why):
    if not ok: raise ValueError(why)

def read(p):
    def pairs(items):
        d={}
        for k,v in items:
            check(k not in d,"Duplicate JSON key "+k)
            d[k]=v
        return d
    def finite(x):
        f=float(x)
        check(math.isfinite(f),"Nonfinite number")
        return f
    return json.loads(p.read_text(encoding="utf-8-sig"),object_pairs_hook=pairs,
                      parse_float=finite,parse_constant=finite)

def under(root,s):
    check(isinstance(s,str) and s and not Path(s).is_absolute(),"Require a relative file path")
    p=(root/s).resolve()
    check(p.is_relative_to(root.resolve()) and p.is_file() and p.stat().st_size>0,"Missing/empty or outside output: "+s)
    return p

def parts(pointer):
    check(pointer.startswith("/") and pointer!="/","Expected a JSON pointer: "+pointer)
    return [s.replace("~1","/").replace("~0","~") for s in pointer[1:].split("/")]

def get(doc,path):
    for k in parts(path):
        if isinstance(doc,list):
            check(k.isdigit() and int(k)<len(doc),"Bad index: "+path)
            doc=doc[int(k)]
        else:
            check(isinstance(doc,dict) and k in doc,"Missing "+path)
            doc=doc[k]
    return doc

def put(doc,path,value):
    keys=parts(path)
    for k in keys[:-1]:
        if isinstance(doc,list):
            check(k.isdigit() and int(k)<len(doc),"No array entry for "+path)
            doc=doc[int(k)]
        else:
            check(isinstance(doc,dict),"Not an object: "+path)
            doc=doc.setdefault(k,{})
    check(isinstance(doc,dict),"Binding destination must be an object key: "+path)
    doc[keys[-1]]=value

TYPES={"string":lambda x:isinstance(x,str),"integer":lambda x:type(x)==int,
       "number":lambda x:type(x) in (float,int),"object":lambda x:type(x)==dict,
       "boolean":lambda x:type(x)==bool,"array":lambda x:isinstance(x,list),"null":lambda x:x is None}

def schema(spec,notes):
    if isinstance(spec,list):
        if not spec: notes.append("Empty contract list; check original task")
        names=[]
        props={}
        for f in spec:
            if isinstance(f,str): names.append(f)
            elif isinstance(f,dict) and ("name" in f or "key" in f):
                field=dict(f)
                k=field.pop("name") if "name" in field else field.pop("key")
                if not isinstance(field.get("required"),bool) or field.pop("required"):
                    names.append(k)
                props[k]=field
            else: notes.append("Review field definition "+str(f)[:100])
        return {"type":"object","required":names,"properties":props}
    if not isinstance(spec,dict) or not spec:
        notes.append("Missing or unstructured output_contract; check original")
        return {}
    if "properties" in spec or "type" in spec or "required" in spec:
        if "properties" in spec and "required" not in spec: notes.append("Check whether optional fields are required by the workorder")
        return spec
    for k in ("required_fields","required_keys","fields"):
        if k in spec:
            if set(spec)-{k}: notes.append("Review additional directives: "+str(sorted(set(spec)-{k})))
            return schema(spec[k],notes)
    return {"type":"object","required":list(spec),"properties":spec}

def validate(val,s,path,notes):
    if isinstance(s,str):
        if s in TYPES: s={"type":s}
        else:
            notes.append(path+": verify description manually")
            return
    if not isinstance(s,dict):
        notes.append(path+": verify custom structure")
        return
    if s and not set(s)&{"type","required","properties","enum","items","const","description","title","$ref",
                           "minimum","maximum","minLength","maxLength","minItems","maxItems","pattern","additionalProperties"}:
        s=schema(s,notes)
    unknown=set(s)-{"type","required","properties","additionalProperties","items","enum","const","description",
                    "title","minimum","maximum","minItems","maxItems","minLength","maxLength","pattern","$schema"}
    if unknown: notes.append(path+": manually check "+str(sorted(unknown)))
    t=s.get("type")
    if t:
        options=t if isinstance(t,list) else [t]
        if all(k in TYPES for k in options): check(any(TYPES[k](val) for k in options),path+" wrong type: "+str(t))
        else: notes.append(path+": unsupported type "+str(t))
    if "enum" in s: check(any(type(val)==type(v) and v==val for v in s["enum"]),path+" invalid enum")
    if "const" in s: check(type(val)==type(s["const"]) and val==s["const"],path+" invalid constant")
    if ("properties" in s or "required" in s) and not (val is None and isinstance(t,list) and "null" in t):
        check(isinstance(val,dict),path+" expected object")
    if "items" in s and t is None: check(isinstance(val,list),path+" expected array")
    if isinstance(val,dict):
        props=s.get("properties",{})
        req=s.get("required",[])
        check(isinstance(req,list) and all(isinstance(k,str) for k in req),path+" unrecognized required list")
        check(set(req)<=set(val),path+" missing "+str(sorted(set(req)-set(val))))
        for k,v in val.items():
            if k in props: validate(v,props[k],path+"/"+k,notes)
            elif s.get("additionalProperties") is False: raise ValueError(path+" unexpected "+k)
            elif isinstance(s.get("additionalProperties"),dict): validate(v,s["additionalProperties"],path+"/"+k,notes)
    if isinstance(val,list) and "items" in s:
        for i,x in enumerate(val): validate(x,s["items"],path+"/"+str(i),notes)
    if isinstance(val,str) and "pattern" in s: check(re.search(s["pattern"],val),path+" pattern mismatch")
    if isinstance(val,(str,list)):
        ending="Length" if isinstance(val,str) else "Items"
        check(s.get("min"+ending,0)<=len(val)<=s.get("max"+ending,math.inf),path+" length")
    if type(val) in (int,float):
        check(s.get("minimum",-math.inf)<=val<=s.get("maximum",math.inf),path+" range")

def check_table(final, audit_dir, reference):
    # Mapping form supports a case-specific layout with individually named columns.
    if isinstance(reference,str):
        table=reference
        columns=None
    else:
        check(isinstance(reference,dict) and set(reference)=={"from","columns"},"Expected from and columns")
        table=reference["from"]
        columns=reference["columns"]
        check(isinstance(columns,dict) and columns and all(columns),"Expected output column mapping")
    check(table in ("clean.csv","usable.csv","field_quality.csv","exceptions.csv","records.csv","decisions.csv"),
          "Unknown audit table")
    with under(audit_dir,table).open(encoding="utf-8-sig",newline="") as src, \
            final.open(encoding="utf-8-sig",newline="") as dst:
        expected=csv.DictReader(src,strict=True)
        actual=csv.reader(dst,strict=True)
        if columns is None:
            columns={k:k for k in expected.fieldnames}
        check(set(columns.values())<=set(expected.fieldnames),"Unrecognized source column")
        check(next(actual,None)==list(columns),final.name+" differs in header or column order")
        for i,row in enumerate(expected,1):
            got=next(actual,None)
            check(got is not None and len(got)==len(columns),f"{final.name} differs at record {i}")
            for j,(name,source) in enumerate(columns.items()):
                check(got[j]==row[source],f"{final.name} differs at record {i}, column {name}")
        check(next(actual,None) is None,final.name+" differs in row count")

def deliver(case_path,result_path,audit_dir,mapping,build=False,draft=None):
    case=read(case_path)
    check("case_id" in case and case["case_id"] not in (None,""),"Missing original case_id")
    quality=verify(audit_dir)
    check(quality["case_id"]==case["case_id"] and type(quality["case_id"])==type(case["case_id"]),"Audit case mismatch")
    root=result_path.parent
    if build:
        check(not result_path.exists(),"Choose a new result path; existing files are preserved")
        out=read(draft) if draft else {}
    else:
        check(draft is None,"--draft requires --build")
        out=read(result_path)
    check(isinstance(out,dict),"Top level must be an object")
    check(not set(mapping)-{"bindings","files","tables"},"Unknown mapping directive")
    check(not set(mapping.get("bindings",{}))&set(mapping.get("files",{})),"Conflicting mappings")
    notes=[]
    edits=[]
    def bind(pointer,value):
        if build:
            try: before=get(out,pointer)
            except ValueError: before=None
            if before!=value or type(before)!=type(value): edits.append(pointer)
            put(out,pointer,value)
        actual=get(out,pointer)
        check(type(actual)==type(value) and actual==value,"Evidence mismatch "+pointer)
    bind("/case_id",case["case_id"])
    for path,ref in mapping.get("bindings",{}).items():
        check(path!="/case_id","Reserved case_id")
        bind(path,get(quality,ref))
    for pointer,filename in mapping.get("files",{}).items():
        check(pointer!="/case_id","Reserved case_id")
        under(root,filename)
        bind(pointer,filename)
    if not mapping.get("bindings"): notes.append("No numeric fields bound; check report values manually")
    if not mapping.get("files"): notes.append("Check artifact references manually")
    if set(mapping.get("files",{}).values())-set(mapping.get("tables",{})) and any(
        x.lower().endswith(".csv") and x not in mapping.get("tables",{}) for x in mapping.get("files",{}).values()):
        notes.append("Unbound CSV contents require manual comparison")
    for filename,reference in mapping.get("tables",{}).items():
        check_table(under(root,filename),audit_dir,reference)
    contract=case.get("output_contract")
    spec=schema(contract,notes)
    validate(out,spec,"$",notes)
    if build:
        payload=json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
        with result_path.open("x",encoding="utf8") as f: f.write(payload)
    return dict(case_id=case["case_id"],status="manual_review" if notes else "checks_passed",
                checked_fields=sorted(out),changed_paths=edits,manual_review=sorted(set(notes)))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("case","result","audit","mapping"): p.add_argument(name,type=Path)
    p.add_argument("--build",action="store_true")
    p.add_argument("--draft",type=Path)
    args=p.parse_args()
    r=deliver(args.case,args.result,args.audit,read(args.mapping),args.build,args.draft)
    print(json.dumps(r,ensure_ascii=False,indent=2))
    if r["manual_review"]: sys.exit(2)
