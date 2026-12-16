"""Paper-to-talk 2.3. Text index: physical page, line, source hash. No network."""
import sys, re, json, hashlib, shutil, subprocess, zipfile, unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET

def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def save(p,d):
    p=Path(p); p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_suffix(p.suffix+'.tmp'); temp.write_text(json.dumps(d,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8'); temp.replace(p)
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def norm(s): return re.sub(r'\s+','',unicodedata.normalize('NFKC',s).replace('−','-').replace('\u00ad',''))
def page_hash(pages):
    return hashlib.sha256(json.dumps(pages,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def extract(p):
    if p.suffix.lower()=='.pdf':
        if shutil.which('pdftotext'):
            a=subprocess.run(['pdftotext','-enc','UTF-8','-layout',str(p),'-'],capture_output=True,timeout=80)
            if a.returncode: raise ValueError(a.stderr.decode(errors='replace')[:300])
            pages=a.stdout.decode('utf-8',errors='replace').split('\f')
            return pages[:-1] if pages and not pages[-1].strip() else pages
        import fitz
        with fitz.open(p) as f:
            if f.needs_pass: raise ValueError('encrypted')
            return [page.get_text(sort=True) for page in f]
    if p.suffix.lower()=='.docx':
        with zipfile.ZipFile(p) as z: root=ET.fromstring(z.read('word/document.xml'))
        return ['\n'.join(''.join(t.text or '' for t in q.iter() if t.tag.endswith('}t')) for q in root.iter() if q.tag.endswith('}p'))]
    if p.suffix.lower() not in ('.txt','.md','.tex','.json','.csv','.tsv','.html','.xml'):
        raise ValueError('inspect this format separately')
    return p.read_text(encoding='utf-8-sig').split('\f')

def index(paths,folder):
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True); db={}
    for i,path in enumerate(paths,1):
        sid='S'+str(i); p=Path(path).resolve(); d=db[sid]={'file':str(p)}
        try:
            d['sha256']=sha(p); lines=[]; pages=d['pages']={}; d['inspect']=[]
            for n,text in enumerate(extract(p),1):
                if len(norm(text))<75 or '�' in text: d['inspect'].append(n)
                pages[str(n)]=text.splitlines()
                for j,t in enumerate(pages[str(n)],1):
                    if t.strip(): lines.append(f'{sid}:{n}:{j} {t}')
            d['pages_sha256']=page_hash(pages)
            (folder/(sid+'.txt')).write_text('\n'.join(lines),encoding='utf-8')
        except Exception as e: d['error']=str(e)
        print(sid,p.name,len(d.get('pages',{})),d.get('error',''), 'inspect',d.get('inspect',[]))
        save(folder/'index.json',db)

    from talk import overview
    overview(db,folder)

# Keep comparable signs and common compound units together. Not a unit converter.
_UNIT=r'(?:ppm|ppb|pp|%|‰|°[CF]|dB|min|[fpnμumcdkMGT]?(?:mol|Hz|Pa|eV|Wh|Da|[LlsghmKMVWAJNΩ]))(?:\^?[+−-]?[1-9](?!\d))?'
NUM=re.compile(r'(?:[+−-][ \t]*)?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?'
               r'(?:[ \t]*'+_UNIT+r'(?:[ \t]*[/·⋅][ \t]*'+_UNIT+r')*(?![A-Za-zμΩ]))?')
def numbers(text):
    return {norm(t) for t in NUM.findall(unicodedata.normalize('NFKC',text))}

def matches(text,quote):
    """Like a whitespace-insensitive search, but never slice a measured token.
    Keep trying later locations after an invalid substring (13 within −13)."""
    raw=unicodedata.normalize('NFKC',text).replace('−','-').replace('\u00ad','')
    key=norm(quote)
    if not key: return
    whole=norm(raw); forbidden=set(); last=offset=0
    positions=[i for i,c in enumerate(raw) if not c.isspace()]
    for token in NUM.finditer(raw):
        start=offset+len(norm(raw[last:token.start()]))
        offset=start+len(norm(token[0])); last=token.end()
        forbidden.update(range(start+1,offset))
    k=whole.find(key)
    while k!=-1:
        if k not in forbidden and k+len(key) not in forbidden:
            excerpt=raw[positions[k]:positions[k+len(key)-1]+1]
            if numbers(excerpt)==numbers(quote): yield k
        k=whole.find(key,k+1)

def evidence(plan,db):
    from alignment import audit,computed
    from talk import resolve_refs
    import copy,bisect
    plan=copy.deepcopy(plan); resolve_refs(plan,db)
    alerts=[]; links=[]; checked=set()
    for i,s in enumerate(plan['slides'],1):
        refs=[]; proof=[]
        def flag(msg): alerts.append(f'slide {i}: {msg}')
        if not s.get('claim') or not s.get('evidence'): flag('missing claim or evidence')
        for e in s.get('evidence',[]):
            sid=e['source']; src=db.get(sid,{}); n=str(e['page']); lines=src.get('pages',{}).get(n); q=e.get('quote',''); hit=None
            if not src: flag('unknown source '+sid)
            if sid not in checked and src:
                if ('sha256' not in src or not Path(src['file']).is_file() or sha(src['file'])!=src['sha256']
                    or ('pages_sha256' in src and page_hash(src.get('pages'))!=src['pages_sha256'])):
                    flag('missing or changed input or index '+sid)
                else: checked.add(sid)
            if not e.get('locator') or not e.get('supports'): flag('missing locator or supported statement')
            if lines is not None and norm(q) and sid in checked:
                lo,hi=e['selected_lines'] if 'at' in e else (1,len(lines))
                selected=lines[lo-1:hi]
                positions=matches('\n'.join(selected),q)
                k=next(positions,None)
                if k is not None:
                    ends=[]; total=0
                    for t in selected: total+=len(norm(t)); ends.append(total)
                    hit=[lo+bisect.bisect_right(ends,k),lo+bisect.bisect_left(ends,k+len(norm(q)))]
                    proof.append(q)
                    if next(positions,None) is not None: flag('ambiguous excerpt: '+q[:55])
            if not hit:
                if e.get('visual_check') and e.get('region') and src and (lines is not None or src.get('error')):
                    flag(f'{sid} p{n} visual transcription: independently review crop and units')
                else: flag(f'{sid} p{n} excerpt not found: {q[:55]}')
            refs.append({**e,'file':src.get('file'),'sha256':src.get('sha256'),'lines':hit,'matched':bool(hit)})
        visible='\n'.join([s.get('claim',''),s.get('notes','')]+[v['text'] if isinstance(v,dict) else str(v) for v in s.get('replace',{}).values()]+[str(c['text']) for c in s.get('cells',[])]+[str(t) for b in s.get('blocks',[]) for t in [b.get('text',''),b.get('alt',''),*(v for row in b.get('table',[]) for v in row)]])
        records=audit(s,refs,db,visible,[b['table'] for b in s.get('blocks',[]) if 'table' in b],flag)
        calculations,derived=computed(s,records,visible,flag) if s.get('from') is None else ([],set())
        unseen=numbers(visible)-numbers('\n'.join(proof))-derived
        if unseen and not (s.get('from') is not None and s.get('calculations')): flag('numbers/units outside matched excerpts (check numbering or derivation): '+', '.join(sorted(unseen)))
        inherited=s.get('from') is not None and s.get('keep_notes') is True and 'notes' not in s
        if not inherited and (not s.get('notes','').strip() or norm(s['notes'])==norm(s.get('claim',''))):
            flag('speaker notes missing or repeat title')
        links.append({'slide':i,'bindings_checked':records,'calculations_checked':calculations,'claim':s.get('claim'),'seconds':s.get('seconds'),'notes':s.get('notes'),'evidence':refs,'change':s.get('change'),'uncertainty':s.get('uncertainty',[]),'derivations':s.get('derivations',[])})
    return links,alerts

if __name__=='__main__':
    if len(sys.argv)<3: sys.exit('python sources.py INDEX_DIR SOURCE...')
    index(sys.argv[2:],sys.argv[1])
