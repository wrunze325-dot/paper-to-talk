"""Case-bound source verification, editable generation and actual-render QA."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import shutil
import unicodedata

from evidence import inspect_pdf, verify_evidence
from deck_engine import build_deck
from render import render

UNIT=r"(?:%|‰|[°℃℉]?[CFK]|[kMGT]?Pa|[kMGT]?Hz|[knumµμ]?(?:mol|[sgmLlAWFVJ])|[mµμ]M|ng|kg|ms|ns|µs|μs|km|cm|mm|nm|µm|μm|h|Å|dB)(?:(?:[ \t]*(?:/|[·⋅×*])[ \t]*[A-Za-zµμ°Å]+(?:\^?[+-]?\d+)?)|(?:[ \t]+[A-Za-zµμ°Å]+\^?[+-]\d+))*(?![A-Za-zµμ])"
NUM=re.compile(r"(?<![\w.])([-+−]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?)(?:[ \t]*("+UNIT+r"))?(?![\w]|\.\d)")
SPACE=re.compile(r"\s+")

def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))

def put(p,obj):
    p=Path(p)
    q=p.with_suffix(p.suffix+".tmp")
    q.write_text(json.dumps(obj,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    q.replace(p)

def sha(p):
    h=hashlib.sha256()
    with Path(p).open("rb") as f:
        while b:=f.read(1<<20):
            h.update(b)
    return h.hexdigest()

def path_under(root, value):
    if not isinstance(value,str) or not value.strip():
        raise ValueError("source path must be a nonempty string")
    p=(root/value).resolve()
    if not p.is_relative_to(root):
        raise ValueError(f"path outside supplied materials: {value!r}")
    return p

def case_load(p):
    d=read(p)
    if not isinstance(d,dict):
        raise ValueError("case must be an object")
    ct=d.get("output_contract")
    if isinstance(ct,str) and ct.lower().endswith(".json"):
        side=path_under(p.parent,ct)
        if side.is_file():
            d["output_contract"]=read(side)
    if ct is None:
        for n in ("output_contract.json","output-contract.json"):
            side=path_under(p.parent,n)
            if side.is_file():
                d["output_contract"]=read(side)
                break
    return d

def schema(ct):
    if not isinstance(ct,dict):
        return None
    if any(k in ct for k in ("properties","$schema","$ref")):
        return ct
    for k in ("schema","json_schema","result.json","result_json","output_schema"):
        if s:=schema(ct.get(k)):
            return s
    return None

def require(ct):
    s=schema(ct)
    if s:
        return set(s.get("required",[]))
    raw=ct
    if isinstance(ct,dict):
        raw=next((ct[k] for k in ("required_fields","required","fields") if k in ct),[])
    if isinstance(raw,dict):
        return {k for k,v in raw.items() if not isinstance(v,dict) or v.get("required",True)}
    if isinstance(raw,list):
        out={i if isinstance(i,str) else i.get("field",i.get("name")) for i in raw
             if isinstance(i,str) or isinstance(i,dict) and i.get("required",True)}
        return out-{None}
    return set()

def source_plan(case,plan):
    def pull(keys):
        for src in (case,case.get("constraints"),case.get("requirements")):
            if isinstance(src,dict):
                for k in keys:
                    if k in src:
                        return src[k]
        return None
    top={"audience":pull(("audience","target_audience")),
         "duration_seconds":pull(("duration_seconds","talk_duration_seconds")),
         "max_slides":pull(("max_slides","slide_limit")),
         "slide_count":pull(("slide_count","required_slide_count"))}
    if top["duration_seconds"] is None:
        m=pull(("duration_minutes","talk_duration_minutes"))
        if type(m) in (float,int):
            top["duration_seconds"]=m*60
    for k,v in top.items():
        if v is not None and k in plan and plan[k]!=v:
            raise ValueError(f"plan.{k} conflicts with actual case constraint")
    return {k:(v if v is not None else plan.get(k)) for k,v in top.items()}

def pick(obj,context,out):
    if isinstance(obj,list):
        return [pick(v,context,out) for v in obj]
    if isinstance(obj,dict):
        if set(obj)=={"$artifact"}:
            f=path_under(out,obj["$artifact"])
            if not f.is_file():
                raise KeyError(f"missing artifact {obj['$artifact']}")
            return f.relative_to(out).as_posix()
        if set(obj)=={"$from"}:
            x=context
            for k in obj["$from"].split("/"):
                x=x[int(k)] if isinstance(x,list) else x[k]
            return x
        return {k:pick(v,context,out) for k,v in obj.items()}
    return obj

def validate_result_schema(obj,s):
    if not s:
        return []
    def external(x):
        if isinstance(x,list):
            return any(map(external,x))
        if isinstance(x,dict):
            return any((k in ("$ref","$dynamicRef","$recursiveRef") and
                        isinstance(v,str) and not v.startswith("#")) or external(v)
                       for k,v in x.items())
        return False
    if external(s):
        return ["Schema references a nonlocal document; no network lookup attempted"]
    try:
        import jsonschema
        cls=jsonschema.validators.validator_for(s)
        cls.check_schema(s)
        return [f"{'/'.join(map(str,e.path)) or '$'}: {e.message}" for e in cls(s).iter_errors(obj)]
    except ImportError:
        return ["Full JSON Schema validation unavailable (jsonschema not installed)"]
    except Exception as e:
        return [f"Invalid or unsupported output schema: {type(e).__name__}: {e}"]

def artifact_errors(obj,out,key=None):
    if key in ("sources","source","source_path","uncertainty","change_records","text","notes","title","quote","citations"):
        return []
    if isinstance(obj,dict):
        return [err for k,v in obj.items() for err in artifact_errors(v,out,k)]
    if isinstance(obj,list):
        return [err for v in obj for err in artifact_errors(v,out,key)]
    if isinstance(obj,str) and re.search(r"\.(?:pptx|pdf|png|svg|jpe?g|webp)$",obj,re.I):
        if key in {"path","file","deck","presentation","preview","output","artifact"} or re.fullmatch(r"[\w./\\~@%+()\-]+",obj):
            try:
                f=path_under(out,obj)
                if not f.is_file():
                    return [f"Artifact reference is missing: {obj}"]
            except (ValueError,OSError):
                return [f"Artifact path is invalid: {obj}"]
    return []


def result(case,plan,ctx,out,stage):
    cid=case.get("case_id",case.get("id"))
    obj={"case_id":cid,"status":stage,"sources":ctx.get("sources",{}),
         "uncertainty":ctx["issues"],"change_records":ctx.get("change_records",[])}
    ct=case.get("output_contract")
    s=schema(ct)
    errors=[]
    if not cid:
        errors.append("actual case identifier missing")
    if ct is None:
        errors.append("actual output_contract unavailable")
    bindings=plan.get("result_fields",{})
    if not isinstance(bindings,dict):
        errors.append("result_fields must be an object")
        bindings={}
    for k,v in bindings.items():
        if k in ("case_id","status"):
            continue
        try:
            obj[k]=pick(v,ctx,out)
        except (TypeError,KeyError,IndexError,ValueError) as e:
            obj[k]=None
            errors.append(f"{k}: {e}")
    if s and s.get("additionalProperties") is False:
        obj={k:v for k,v in obj.items() if k=="case_id" or k in s.get("properties",{}) or k in require(ct)}
    for k in sorted(require(ct)-obj.keys()):
        obj[k]=None
        errors.append(f"missing explicit binding for required {k}")
    errors.extend(artifact_errors(obj,out))
    vals=plan.get("status_values",{})
    if not isinstance(vals,dict):
        vals={}
        errors.append("status_values must be an object")
    if errors and stage=="ok":
        stage="partial"
    if "status" in obj:
        obj["status"]=vals.get(stage,stage)
    schema_errors=validate_result_schema(obj,s)
    if schema_errors and stage=="ok":
        stage="partial"
        if "status" in obj:
            obj["status"]=vals.get(stage,stage)
        schema_errors=validate_result_schema(obj,s)
    return obj,{"status":stage,"required":sorted(require(ct)),
                "unresolved":errors,"schema_errors":schema_errors}

def numeric(v):
    s=unicodedata.normalize("NFKC",str(v)).replace("−","-")
    return {(x.replace(",","").casefold(), re.sub(r"\s+","",unicodedata.normalize("NFKC",u))) for x,u in NUM.findall(s)}

def supported_claim(text, quote_sets):
    tokens=numeric(text)
    return not tokens or any(tokens<=q for q in quote_sets)

def bullets_string(items):
    return "\n".join(str(x.get("text","")) if isinstance(x,dict) else str(x) for x in items or [])

def trusted(entry):
    if not isinstance(entry,dict):
        return False
    if isinstance(entry.get("verified"),bool):
        return entry["verified"]
    return str(entry.get("status","")).casefold() in {"verified","ok","matched","valid"}

def validate_evidence_for_slides(plan,ea,ctx,out):
    entries=ea.get("entries",{})
    if isinstance(entries,list):
        entries={e["id"]:e for e in entries if isinstance(e,dict) and "id" in e}
    if not isinstance(entries,dict):
        raise ValueError("invalid evidence module output")
    slides=[]
    for i,s in enumerate(plan["slides"],1):
        if not isinstance(s,dict):
            raise ValueError(f"slide {i} is not an object")
        refs=s.get("evidence",[])
        if not isinstance(refs,list) or not all(isinstance(j,str) for j in refs):
            raise ValueError(f"slide {i} evidence must be a list of evidence IDs")
        attached=[(j,entries.get(j)) for j in refs]
        actual=[(j,v) for j,v in attached if trusted(v)]
        asset_only=[(j,v) for j,v in attached if isinstance(v,dict) and v.get("status")=="asset_only"]
        if not actual or len(actual)!=len(refs):
            ctx["issues"].append(f"Slide {s.get('id',i)}: unresolved evidence; do not present as fully verified")
        quote_sets=[numeric(v.get("source_quote",v.get("verified_quote",v.get("matched_text","")))) for _,v in actual]
        bad_title=not supported_claim(s.get("title",""),quote_sets)
        bad_indices=[i for i,b in enumerate(s.get("bullets",[])) if not supported_claim(bullets_string([b]),quote_sets)]
        notes_parts=re.split(r"(?<=[.!?])\s+|[。！？]|\n",str(s.get("notes","")))
        bad_notes=any(not supported_claim(part,quote_sets) for part in notes_parts)
        if bad_title or bad_indices or bad_notes:
            ctx["issues"].append(f"Slide {s.get('id',i)}: numerical statement without a single co-located verified quotation omitted; title={bad_title}, bullet indices={[k+1 for k in bad_indices]}, notes={bad_notes}")
        notes=SPACE.sub(" ",str(s.get("notes","")).strip())
        body=SPACE.sub(" ",bullets_string(s.get("bullets")).strip())
        if not notes or notes in (str(s.get("title","")).strip(),body):
            ctx["issues"].append(f"Slide {s.get('id',i)}: independent speaker notes absent or duplicate")
        cites=[]
        for j,e in actual+asset_only:
            src=e.get("source",e.get("source_path","source"))
            pg=e.get("page")
            locator=e.get("locator","").strip()
            scoped=e.get("source_quote","")
            if pg:
                place=f"Physical PDF p. {pg}"
                if locator and scoped and SPACE.sub(" ",locator).casefold() in SPACE.sub(" ",scoped).casefold():
                    place+=f" ({locator})"
                if not trusted(e):
                    place+=" (source crop only)"
            else:
                place="Source text"
                if e.get("text_scope") in {"document lines","JSON pointer"} and locator:
                    place+=f" ({locator})"
            cites.append(f"{place} — {Path(src).name}")
        new=dict(s,citations=cites)
        if bad_title:
            new["title"]="Evidence check needed"
        if bad_indices:
            new["bullets"]=[b for i,b in enumerate(s.get("bullets",[])) if i not in bad_indices]
            if not new["bullets"]:
                new["bullets"]=["Numerical claims withheld pending source verification."]
        if bad_notes:
            new["notes"]="Discuss only independently verified findings; check the omitted values against the source."
        figures=[]
        for j,e in actual+asset_only:
            asset=e.get("asset",e.get("asset_path",e.get("crop_path")))
            if isinstance(asset,dict):
                asset=asset.get("path") or asset.get("file")
            if asset:
                try:
                    path=path_under(out,str(asset))
                    if not path.is_file():
                        path=path_under(out/"assets",str(asset))
                    if path.is_file():
                        pg=e.get("page")
                        locator=e.get("locator","").strip()
                        excerpt=SPACE.sub(" ",e.get("source_quote","")).casefold()
                        caption=(locator if locator and trusted(e) and SPACE.sub(" ",locator).casefold() in excerpt
                                 else f"Physical PDF p. {pg} (source crop)" if pg else "Source crop")
                        figures.append({"path":str(path),"caption":caption})
                except (ValueError,OSError):
                    ctx["issues"].append(f"Slide {s.get('id',i)}: invalid figure asset path")
        if figures:
            new["figures"]=figures
        else:
            new.pop("figures",None)
        slides.append(new)
    return slides

def files(out):
    return [{"path":p.relative_to(out).as_posix(),"bytes":p.stat().st_size,"sha256":sha(p)}
            for p in sorted(out.rglob("*")) if p.is_file() and not p.is_symlink()
            and p.name!="manifest.json" and not p.name.endswith(".tmp")]

def build(case_path,plan_path,outdir):
    cp=Path(case_path).resolve()
    case=case_load(cp)
    out=Path(outdir).resolve()
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("use a fresh output folder to avoid passing stale slide artifacts")
    ctx={"issues":[],"sources":{},"slides":[]}
    plan={}
    stage="partial"
    try:
        inp=read(plan_path)
        if not isinstance(inp,dict):
            raise ValueError("plan must be an object")
        plan=inp
        con=source_plan(case,plan)
        ctx["constraints"]=con
        put(out/"case.json",case)
        put(out/"plan.json",plan)
        provisional,check=result(case,plan,ctx,out,"partial")
        put(out/"result.json",provisional)
        put(out/"contract_check.json",check)
        mode=plan.get("mode","new")
        actual_mode=case.get("mode",case.get("presentation_mode"))
        if actual_mode in ("new","template","edit","adapt") and (
                ("edit" if actual_mode=="adapt" else actual_mode)!=mode and
                not (actual_mode=="new" and mode=="template")):
            raise ValueError("requested operation differs from real case mode")
        if mode not in ("new","template","edit"):
            raise ValueError("mode must be new, template or edit")
        if mode=="template" and plan.get("retain_template_slides"):
            raise ValueError("for preserving existing slides choose explicit edit mode with the actual starting deck")
        if mode=="new" and any(case.get(k) for k in ("template","template_path","deck","starting_deck","starting_deck_path")):
            raise ValueError("case specifies a template or starting deck; cannot silently make a generic deck")
        base=None
        if mode!="new":
            key="template" if mode=="template" else "deck"
            supplied=plan.get(key)
            declared=case.get(key,case.get("template_path") if mode=="template" else case.get("starting_deck",case.get("starting_deck_path")))
            if isinstance(declared,str):
                if supplied is not None and path_under(cp.parent,supplied)!=path_under(cp.parent,declared):
                    raise ValueError("plan substitutes a different template or start deck")
                supplied=declared
            if not supplied:
                raise FileNotFoundError(f"actual {key} required")
            base=path_under(cp.parent,supplied)
            if not base.is_file():
                raise FileNotFoundError(f"actual {key} missing")
            ctx["sources"][key]={"path":base.relative_to(cp.parent).as_posix(),"sha256":sha(base)}
        slides=plan.get("slides")
        if not isinstance(slides,list) or not slides or len(slides)>100:
            raise ValueError("provide a nonempty list of at most 100 slide proposals")
        if mode!="edit" and type(con["slide_count"]) is int and len(slides)!=con["slide_count"]:
            raise ValueError("planned slide count differs from the fixed case count")
        if mode!="edit" and type(con["max_slides"]) is int and len(slides)>con["max_slides"]:
            raise ValueError("slide count exceeds the fixed case limit")
        evidence=plan.get("evidence",[])
        if not isinstance(evidence,list) or len(evidence)>300:
            raise ValueError("evidence should be a list of no more than 300 entry objects")
        for e in evidence:
            if not isinstance(e,dict):
                raise ValueError("invalid evidence entry")
            if "source" in e:
                f=path_under(cp.parent,e["source"])
                if f.is_file() and f.relative_to(cp.parent).as_posix() not in ctx["sources"]:
                    ctx["sources"][f.relative_to(cp.parent).as_posix()]={"path":f.relative_to(cp.parent).as_posix(),"sha256":sha(f)}
        assetdir=out/"assets"
        assetdir.mkdir()
        audit=verify_evidence(cp.parent,evidence,assetdir)
        ctx["issues"].extend(audit.get("issues",[]))
        put(out/"evidence.json",audit)
        actual=validate_evidence_for_slides(plan,audit,ctx,out)
        timing=[s.get("seconds") for s in actual]
        if any(t is not None for t in timing):
            if not all(type(t) in (int,float) and t>0 for t in timing):
                ctx["issues"].append("Incomplete or invalid per-slide timing")
            elif type(con["duration_seconds"]) in (int,float) and sum(timing)>con["duration_seconds"]:
                ctx["issues"].append("Planned timing exceeds supplied talk duration")
        output=out/"deck.pptx"
        deck=build_deck(dict(plan,slides=actual),base,output)
        ctx["issues"].extend(deck.get("warnings",[]))
        count=deck["slide_count"]
        if type(con["slide_count"]) is int and count!=con["slide_count"]:
            ctx["issues"].append("Actual editable slide count differs from fixed case count")
        if type(con["max_slides"]) is int and count>con["max_slides"]:
            ctx["issues"].append("Actual editable slide count exceeds case limit")
        realized=deck.get("slides",[])
        if len(realized)!=len(actual):
            raise ValueError("cannot bind all planned slides to actual deck indices")
        ctx["slides"]=[{"id":s.get("id"),"index":int(x["index"]),
                        "title":s.get("title"),"evidence":s.get("evidence",[]),
                        "citations":s.get("citations"),"notes":s.get("notes"),
                        "seconds":s.get("seconds")} for s,x in zip(actual,realized)]
        if mode=="edit":
            changed={s["index"] for s in ctx["slides"]}
            ctx["preserved_slides"]=[{"index":i,"evidence_status":"Inherited unchanged from starting deck; not re-verified against the paper",
                                      "source":ctx["sources"]["deck"]}
                                     for i in range(1,count+1) if i not in changed]
        ctx["deck"]=deck
        ctx["change_records"]=[{"mode":mode,"slide_index":s["index"],"planned_id":s["id"]}
                              for s in ctx["slides"]]
        put(out/"slides.json",ctx["slides"])
        ctx["render"]=render(output,out,count,{s["index"]:s["title"] or "" for s in ctx["slides"]})
        ctx["issues"].extend(ctx["render"].get("issues",[]))
        stage="partial" if ctx["issues"] else "ok"
    except FileNotFoundError as e:
        stage="partial" if (out/"deck.pptx").is_file() else "missing_input"
        ctx["issues"].append(f"Material or dependency missing: {e}")
    except Exception as e:
        stage="partial" if (out/"deck.pptx").is_file() else "failed"
        ctx["issues"].append(f"{type(e).__name__}: {e}")
    put(out/"audit.json",ctx)
    obj,check=result(case,plan,ctx,out,stage)
    put(out/"result.json",obj)
    put(out/"contract_check.json",check)
    put(out/"manifest.json",{"files":files(out),"case_id":case.get("case_id",case.get("id"))})
    print(json.dumps(check,ensure_ascii=False))
    return 0 if check["status"]=="ok" and not check["schema_errors"] else 2

def parse_pages(value):
    if value is None:
        return None
    pages=set()
    for chunk in value.split(","):
        m=re.fullmatch(r"([1-9]\d*)(?:-([1-9]\d*))?",chunk.strip())
        if not m:
            raise ValueError("--pages expects e.g. 2,4-6")
        lo,hi=int(m[1]),int(m[2] or m[1])
        if hi<lo or hi-lo>49:
            raise ValueError("choose at most 50 physical pages per request")
        pages.update(range(lo,hi+1))
    if not pages or len(pages)>50:
        raise ValueError("choose 1 to 50 physical pages per request")
    return sorted(pages)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="cmd",required=True)
    a=sub.add_parser("inspect");a.add_argument("--case",required=True)
    a=sub.add_parser("pdf");a.add_argument("file");a.add_argument("--index",action="store_true");a.add_argument("--pages")
    a=sub.add_parser("build");a.add_argument("--case",required=True);a.add_argument("--plan",required=True);a.add_argument("--out",required=True)
    a=sub.add_parser("verify");a.add_argument("--out",required=True)
    z=ap.parse_args()
    if z.cmd=="build":
        return build(z.case,z.plan,z.out)
    if z.cmd=="inspect":
        p=Path(z.case).resolve()
        fs=[f.relative_to(p.parent).as_posix() for f in sorted(p.parent.rglob("*"))
            if f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(p.parent)]
        print(json.dumps({"case":case_load(p),"files":fs[:200]},ensure_ascii=False))
        return 0
    if z.cmd=="pdf":
        print(json.dumps(inspect_pdf(Path(z.file),parse_pages(z.pages),z.index),ensure_ascii=False))
        return 0
    out=Path(z.out).resolve()
    previous=read(out/"manifest.json")["files"]
    actual=files(out)
    bad=sorted({i["path"] for i in previous if i not in actual}|{i["path"] for i in actual if i not in previous})
    print(json.dumps({"changed_or_missing":bad,"number_checked":len(previous)}))
    return int(bool(bad))

if __name__=="__main__":
    raise SystemExit(main())