"""Runtime contract adapter. Do not assume any case's field names."""
import re,math
from pathlib import Path

def local_file(root,value):
    if not isinstance(value,str) or not value.strip(): raise ValueError('empty file path')
    if any(ch in value for ch in ('\x00','\r','\n')): raise ValueError('invalid file path')
    candidate=(root/value).resolve()
    if not candidate.is_relative_to(root.resolve()): raise ValueError('outside output directory: '+value)
    if not candidate.is_file() or not candidate.stat().st_size: raise ValueError('missing or empty: '+value)
    return candidate

def check_contract(case,result,root):
    errors=[]; pending=[]; root=Path(root)
    if not isinstance(result,dict): return ['result must be an object'],[]
    if case.get('case_id') is None or type(case['case_id']) is not type(result.get('case_id')) or case['case_id']!=result.get('case_id'): errors.append('case_id mismatch')
    contract=case.get('output_contract')
    def schema(c):
        if isinstance(c,list): c={'fields':c}
        if not isinstance(c,dict): return {}
        fields=c.get('fields'); reserved={'required','required_fields','properties','fields','type','items','enum','const','anyOf','oneOf','allOf','$ref','description','additionalProperties','minLength','minItems','format','pattern','minimum','maximum','maxLength','maxItems','uniqueItems','if','not','optional','name','key'}
        if not (reserved & c.keys()) and c and c is contract: fields=c
        raw_props=c.get('properties',{})
        props=dict(raw_props) if isinstance(raw_props,dict) else {}
        if not isinstance(raw_props,dict): pending.append('check malformed properties')
        required=[]
        def decl(spec):
            if isinstance(spec,str) and spec in ('object','array','string','number','integer','boolean','null'):
                return {'type':spec}
            return spec if isinstance(spec,dict) else {}
        def add(group,tag):
            if group is None: return
            forced=tag!='fields'
            if isinstance(group,dict): iterable=group.items()
            elif isinstance(group,list):
                iterable=[(a if isinstance(a,str) else a.get('name',a.get('key')) if isinstance(a,dict) else None,a if isinstance(a,dict) else {}) for a in group]
            else:
                pending.append('check malformed '+tag); return
            for name,spec in iterable:
                if not isinstance(name,str) or not name:
                    pending.append('review unnamed '+tag+' field'); continue
                d=decl(spec)
                if d or tag!='required': props[name]={**(props.get(name,{}) if isinstance(props.get(name,{}),dict) else {}),**d}
                if forced or (d.get('required') is not False and not d.get('optional')): required.append(name)
        add(fields,'fields')
        add(c.get('required_fields'),'required_fields')
        add(c.get('required'),'required')
        return {**c,'properties':props,'required':list(dict.fromkeys(required))}
    types={'object':dict,'array':list,'string':str,'number':(int,float),'integer':int,'boolean':bool,'null':type(None)}
    def equal(a,b):
        # JSON booleans are not numbers. Nested enum/const comparisons follow suit.
        if type(a) is bool or type(b) is bool: return type(a) is type(b) and a==b
        if isinstance(a,dict) and isinstance(b,dict): return a.keys()==b.keys() and all(equal(v,b[k]) for k,v in a.items())
        if isinstance(a,list) and isinstance(b,list): return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
        return a==b
    def check(x,c,path):
        c=schema(c); typ=c.get('type'); tt=typ if isinstance(typ,list) else [typ] if typ else []
        def fits(t): return isinstance(t,str) and t in types and isinstance(x,types[t]) and not (type(x) is bool and t in ('integer','number'))
        if tt and not any(fits(t) for t in tt):
            if all(isinstance(t,str) and t in types for t in tt): errors.append(path+' wrong type'); return
            pending.append(path+' check nonstandard type')
        if isinstance(c.get('enum'),list) and not any(equal(x,item) for item in c['enum']): errors.append(path+' not in enum')
        if 'const' in c and not equal(x,c['const']): errors.append(path+' wrong constant')
        for k in ['$ref','oneOf','allOf','anyOf','if','not','patternProperties','dependentRequired','contains','uniqueItems','exclusiveMinimum','exclusiveMaximum']:
            if k in c: pending.append(path+' manually check '+k)
        if c.get('format') in ('path','file-path','file') and isinstance(x,str) and not x.startswith(('/input/','http:','https:')):
            try: local_file(root,x)
            except ValueError as e: errors.append(path+': '+str(e))
        if isinstance(x,dict):
            props=c.get('properties',{}); required=c.get('required',c.get('required_fields',[]))
            if isinstance(required,list):
                for k in required:
                    if isinstance(k,str) and k not in x: errors.append(path+'.'+k+' missing')
            if isinstance(props,dict):
                for k,v in x.items():
                    if k not in props and c.get('additionalProperties') is False: errors.append(path+'.'+k+' unexpected')
                    check(v,props.get(k,{}),path+'.'+k)
        elif isinstance(x,list):
            if len(x)<c.get('minItems',0) or len(x)>c.get('maxItems',math.inf): errors.append(path+' invalid array length')
            for i,v in enumerate(x): check(v,c.get('items',{}),f'{path}[{i}]')
        elif isinstance(x,str):
            if len(x)<c.get('minLength',0) or len(x)>c.get('maxLength',math.inf): errors.append(path+' invalid length')
            if 'pattern' in c and not re.search(c['pattern'],x): errors.append(path+' pattern mismatch')
            hint=path.rsplit('.',1)[-1].lower().split('[')[0]
            output_hint=re.search(r'(?:^|_)(?:pptx|pdf|deck|preview|previews|artifact|artifacts|export|render|output|output_file|deck_path|pptx_path|pdf_path|preview_path|evidence_path|slides_file|output_path|presentation_file|presentation_path|rendered_pdf|pptx_file|pdf_file|artifact_path|office_file|preview_file|file_path)$',hint)
            is_output=c.get('format') in ('output-path','artifact-path') or x.startswith('/app/output/') or (output_hint and re.search(r'\.(?:pptx|pdf|png|jpe?g|json|csv|tsv|txt|md)$',x,re.I) and not x.startswith(('/input/','http:','https:')))
            if is_output:
                try: local_file(root,x)
                except ValueError as e: errors.append(path+': '+str(e))
        elif type(x) in (int,float):
            if not math.isfinite(x) or x<c.get('minimum',-math.inf) or x>c.get('maximum',math.inf): errors.append(path+' out of range')
    if not isinstance(contract,(list,dict)) or not contract: pending.append('inspect narrative or absent output_contract')
    check(result,contract,'result'); return list(dict.fromkeys(errors)),list(dict.fromkeys(pending))

def check_deck_result(result, links, root, deck, pdf, previews):
    """Cross-check the final presentation, without treating paper pages as slides."""
    errors=[]; pending=[]; n=len(links)
    def number(v):
        if type(v) is int: return v
        if isinstance(v,str) and re.fullmatch(r'[0-9]+',v.strip()): return int(v)
        return None
    def compare_path(value,expected,context):
        try:
            if local_file(root,value)!=expected.resolve(): errors.append(context+' points to another artifact')
        except ValueError as e: errors.append(context+': '+str(e))
    def page_list(rows,path):
        if not isinstance(rows,list):
            pending.append(path+': verify non-list slide representation'); return
        if len(rows)!=n: errors.append(f'{path}: expected {n} slides, found {len(rows)}')
        for i,row in enumerate(rows,1):
            where=f'{path}[{i-1}]'
            if isinstance(row,dict):
                if not row: errors.append(where+' empty slide record'); continue
                ids=[row[k] for k in ('slide','slide_number','slide_no','page','page_number','page_no','slide_num') if k in row]
                if not ids: pending.append(where+': confirm order/identifier against actual slide')
                if i<=n:
                    for key in ('claim','speaker_notes','notes'):
                        if key in row:
                            target=links[i-1].get('claim' if key=='claim' else 'notes','')
                            if not row[key]: errors.append(where+' empty '+key)
                            elif row[key]!=target: pending.append(where+': reconcile '+key+' with evidence map')
                    if 'seconds' in row and row['seconds']!=links[i-1].get('seconds'): errors.append(where+' inconsistent seconds')
                    for key in ('preview_path','png_path'):
                        if key in row and i<=len(previews): compare_path(row[key],previews[i-1],where+'.'+key)
            elif isinstance(row,str) and row.strip() and number(row) is None:
                pending.append(where+': check textual entry against slide'); continue
            else: ids=[row]
            for v in ids:
                if number(v)!=i: errors.append(f'{where}: expected slide {i}, got {v!r}')
    def visit(data,path):
        if not isinstance(data,dict): return
        for k,v in data.items():
            label=path+'.'+k
            if k in ('slide_count','total_slides','num_slides') and number(v)!=n: errors.append(label+' inconsistent slide count')
            if k in ('slides','slide_numbers','slide_manifest','slide_records') or (k=='pages' and path in ('result.deck','result.presentation')): page_list(v,label)
            if k in ('pptx_path','deck_path','presentation_path','pptx_file','presentation_file','pptx') and isinstance(v,str): compare_path(v,deck,label)
            if k in ('pdf_path','pdf_file','rendered_pdf') and isinstance(v,str): compare_path(v,pdf,label)
            if k in ('preview_paths','png_paths') and isinstance(v,list):
                if len(v)!=n: errors.append(label+' inconsistent preview count')
                for i,(value,actual) in enumerate(zip(v,previews),1): compare_path(value,actual,f'{label}[{i-1}]')
            if k in ('presentation','deck','main_result','deliverables','artifacts','outputs','result'): visit(v,label)
    visit(result,'result')
    return errors,pending
