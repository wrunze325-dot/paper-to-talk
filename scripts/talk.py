"""Evidence navigation and a rehearsal script compiled from the saved presentation."""
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import json,re,struct
from sources import norm,sha,load


def overview(db,folder):
    """Navigational hints only. Never equate indexing with reading the paper."""
    pattern=re.compile(r'^(?:(?:\d+\.)*\d+\.?\s+)?(?:abstract|introduction|method[s]?|results?|discussion|limitations?|conclusions?|appendix|supplement|references|图\s*\d|表\s*\d|摘要|引言|方法|结果|讨论|局限|小结|结论|补充|附录|参考文献|(?:fig(?:ure)?|table)\.?\s*\w{1,5}\b)',re.I)
    lines=['# Source index · navigation only; confirm each item in context']
    for sid,src in db.items():
        lines.append(f"\n## {sid} — {Path(src['file']).name}")
        if src.get('error'): lines.append('Extraction error: '+src['error'])
        for page,rows in src.get('pages',{}).items():
            used=[(i,' '.join(line.split())) for i,line in enumerate(rows,1) if line.strip()]
            hits=[p for p in used if pattern.search(p[1])]
            if not hits: hits=used[:1]
            lines.append(f"- {sid}:{page} ({len(rows)} lines)"+(' [inspect original]' if int(page) in src.get('inspect',[]) else ''))
            for i,line in hits[:10]: lines.append(f'  {sid}:{page}:{i}  {line[:130]}')
    (folder/'overview.md').write_text('\n'.join(lines)+'\n',encoding='utf8')


def resolve_refs(plan,db):
    """Resolve optional short addresses, never guess a line, never override a supplied quote."""
    for page,s in enumerate(plan['slides'],1):
        for e in s.get('evidence',[]):
            if 'at' not in e: continue
            m=re.fullmatch(r'(S[1-9]\d*):([1-9]\d*):([1-9]\d*)(?:-([1-9]\d*))?',str(e['at']))
            if not m: raise ValueError(f"slide {page}: expected S1:2:3-4, got {e['at']}")
            sid,n,a,b=m.groups(); a,b=int(a),int(b or a)
            rows=db.get(sid,{}).get('pages',{}).get(n,[])
            if not a<=b<=len(rows) or b-a>=12: raise ValueError(f"slide {page}: invalid or overlong span {e['at']}")
            if e.get('source',sid)!=sid or str(e.get('page',n))!=n: raise ValueError('source/page conflicts with '+e['at'])
            chosen='\n'.join(rows[a-1:b]).strip()
            if not chosen or not norm(e.get('quote',chosen)) or norm(e.get('quote',chosen)) not in norm(chosen): raise ValueError('empty or inconsistent excerpt '+e['at'])
            e.update(source=sid,page=int(n),selected_lines=[a,b]); e.setdefault('quote',chosen)


def map_crop(block,refs,flag):
    """Check physical PDF page, original digest and raw PNG against a crop receipt."""
    path=Path(block['image']); receipt=path.with_suffix('.crop.json'); ref=block.get('ref')
    if not receipt.is_file():
        flag('[image] no crop receipt: verify origin, region and licence for '+path.name); return None
    try:
        data=load(receipt); stamp=data['sha256']; page=data['page']; box=data['box_px']; dpi=data['dpi']
        if data['png_sha256']!=sha(path): raise ValueError('image changed after crop')
        if type(page)!=int or page<1 or type(dpi)!=int or dpi<=0 or len(box)!=4 or not all(type(z)==int for z in box) or min(box[:2])<0 or min(box[2:])<1: raise ValueError('invalid coordinates or DPI')
        png=path.read_bytes()
        if png[:8]!=b'\x89PNG\r\n\x1a\n' or png[12:16]!=b'IHDR': raise ValueError('crop is not a PNG')
        dims=struct.unpack('>II',png[16:24])
        if any(abs(a-b)>1 for a,b in zip(dims,box[2:])): raise ValueError('crop truncated by page boundary')
        matches=[i for i,r in enumerate(refs,1) if r.get('sha256')==stamp and str(r.get('page'))==str(page)]
        if ref is None and len(matches)==1: ref=matches[0]
        if ref is None and matches: flag('[image] multiple citations on this page; set image ref for '+path.name); return None
        if type(ref)!=int or ref not in matches: raise ValueError('image source or page differs from cited evidence')
        selected=refs[ref-1]; info={'ref':ref,'source':selected['source'],'page':page,'locator':selected['locator'],'box_px':box,'dpi':dpi,'source_sha256':stamp,'png_sha256':data['png_sha256']}
        selected.setdefault('crops',[]).append(info); return info
    except (KeyError,TypeError,ValueError,OSError,struct.error) as err:
        flag('[image-mismatch] '+path.name+': '+str(err)); return None


def verify_media(d,path,root,item,flag):
    from deck import allx,find,ident,q
    rels=d.rels(path); media={}
    for pic in allx(root,'.//p:pic'):
        blip=find(pic,'.//a:blip')
        if blip is None: continue
        part=rels.get(blip.get(q('r:embed')))
        if part in d.d: media[ident(pic)]=(part,sha256(d.d[part]).hexdigest())
    for block in item.get('edits',[]):
        if 'image' not in block: continue
        part,digest=media.get(str(block['shape_id']),(None,None))
        if digest!=block['hash']: flag('[image-mismatch] PPTX embedded bytes differ from selected image')
        block['media_part']=part


def talk(plan,links,db,out,alerts,*,emit=True):
    """Emit a usable script and a reverse source map, not a second case result."""
    def timecode(x): return '%02d:%02d'%divmod(int(x),60)
    cn=str(plan.get('language','')).lower().startswith(('zh','中')) or any(re.search('[一-龥]',r.get('claim','') or '') for r in links)
    def tr(a,b): return a if cn else b
    timeline=0; usage=defaultdict(list); body=[]; overview_lines=[]; notes_seen={}; roles=set()
    for e,slide in zip(links,plan['slides']):
        n=e['slide']; dur=e.get('seconds') or 0; start=timecode(timeline);timeline+=dur; role=slide.get('role',''); roles.add(role)
        e.update(role=role,start_seconds=timeline-dur,end_seconds=timeline)
        claim=e.get('claim') or tr('缺失主张','Claim missing'); title=' '.join(claim.split())
        overview_lines.append(f'{n}. {start}  '+(f'[{role}] ' if role else '')+title)
        body.extend(['',f'## {n}. {title}',f'{start} – {timecode(timeline)}','',str(e.get('notes') or ''),''])
        if e.get('uncertainty'):
            limits=e['uncertainty']; body.append('**'+tr('边界','Limits')+'**  '+(' / '.join(map(str,limits)) if isinstance(limits,list) else str(limits)))
        notes=norm(e.get('notes') or ''); txt=norm(e['visible_text'])
        if notes and len(notes)>12 and notes in txt: alerts.append(f'slide {n}: notes duplicate on-slide text')
        if notes and notes in notes_seen: alerts.append(f'slide {n}: notes duplicate slide {notes_seen[notes]}')
        notes_seen[notes]=n
        cjk=len(re.findall('[一-龥]',e.get('notes',''))); other=len(re.findall(r'[A-Za-z0-9]+',e.get('notes','')))
        if dur and cjk/5.5+other/3>dur: alerts.append(f'slide {n}: rehearse delivery; notes may exceed allocated time')
        for ref in e['evidence']:
            sid=ref['source']; p=ref['page']; usage[sid].append((n,str(p)))
            pos=ref.get('lines'); section=f'{sid} p.{p}'+(f' L{pos[0]}–{pos[1]}' if pos else ' [visual]')
            body.append(f"- {section} · {ref.get('locator','')} — {ref.get('supports','')}")
    for role in plan.get('required_roles',[]):
        if role not in roles: alerts.append('[coverage] missing requested role '+str(role))
    body.extend(['','## '+tr('来源与去向','Sources and slide destinations')])
    for sid,src in db.items():
        routes=', '.join(dict.fromkeys(f'p.{p} → {n}' for n,p in usage[sid]))
        reason=plan.get('source_decisions',{}).get(sid,'')
        if not routes and not reason: alerts.append('[coverage] no slide reference or exclusion rationale for '+sid)
        body.append(f"- {sid} · {Path(src['file']).name} · "+(routes or tr('未引用','Not cited'))+(' · '+reason if reason else ''))
    if not emit: return None
    target=out/'speaker.md'; target.write_text('\n'.join(['# '+tr('讲解提纲','Speaker guide'),str(plan.get('audience',''))+' · '+timecode(timeline),'']+overview_lines+body)+'\n',encoding='utf8')
    return sha(target)
