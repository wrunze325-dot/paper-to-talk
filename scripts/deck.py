"""Offline PPTX layout inspector and editable slide compiler. Python 3.9+, stdlib."""
import re,io,sys,os,posixpath as pp,zipfile,copy,struct,subprocess,shutil,math,unicodedata
from pathlib import Path
from xml.etree import ElementTree as E
from sources import load,save,sha,evidence,numbers
from talk import map_crop,verify_media,talk
NS={'p':'http://schemas.openxmlformats.org/presentationml/2006/main','a':'http://schemas.openxmlformats.org/drawingml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships','rel':'http://schemas.openxmlformats.org/package/2006/relationships','ct':'http://schemas.openxmlformats.org/package/2006/content-types'}
for k,v in NS.items(): E.register_namespace(k,v)
def q(t):
    a,b=t.split(':'); return '{'+NS[a]+'}'+b
def add(parent,tag,**attrs): return E.SubElement(parent,q(tag),{k:str(v) for k,v in attrs.items()})
def xml(t,**attrs): return E.Element(q(t),attrs)
def find(t,path): return t.find(path,NS) if t is not None else None
def allx(t,path): return t.findall(path,NS)
def txt(t): return '\n'.join(''.join(r.text or '' for r in allx(p,'.//a:t')) for p in allx(t,'.//a:p')).strip()
def rid(t): return t.get(q('r:id'))
def relfile(path): return pp.join(pp.dirname(path),'_rels',pp.basename(path)+'.rels')
def resolve(p,t): return pp.normpath(pp.join(pp.dirname(p),t)).lstrip('/')
def num(path): return int(re.search(r'(\d+)\.xml$',path)[1])
def readxml(data):
    if b'<!DOCTYPE' in data: raise ValueError('unsupported XML doctype')
    return E.fromstring(data)
def pack(root,old=None):
    # Preserve prefixes referenced only through mc:Ignorable, Requires, etc.
    decl={}
    if old:
        for _,(k,v) in E.iterparse(io.BytesIO(old),events=('start-ns',)):
            if k and not re.fullmatch('ns[0-9]+',k) and k!='xml':
                decl.setdefault(k,v); E.register_namespace(k,v)
    if root.tag in (q('rel:Relationships'),q('ct:Types')): E.register_namespace('',root.tag[1:].split('}')[0])
    data=E.tostring(root,encoding='utf-8',xml_declaration=True)
    for k,v in decl.items():
        if ('xmlns:'+k+'=').encode() not in data: root.set('xmlns:'+k,v)
    return E.tostring(root,encoding='utf-8',xml_declaration=True)
def ident(o):
    c=find(o,'.//p:cNvPr'); return c.get('id') if c is not None else None
def ph(o): return find(o,'.//p:ph')
def phkey(o):
    h=ph(o); return h.get('idx','0') if h is not None else None
def kind(o):
    h=ph(o); return h.get('type','obj') if h is not None else ''
def tree(o): return find(o,'p:cSld/p:spTree')
def objects(o): return [x for x in tree(o) if ident(x) is not None and x.tag!=q('p:nvGrpSpPr')]
def xy(o):
    x=find(o,'p:spPr/a:xfrm'); x=x if x is not None else find(o,'p:xfrm')
    z=find(x,'a:off'); a=find(x,'a:ext')
    if z is not None and a is not None: return [round(int(v)/12700,2) for v in (z.get('x'),z.get('y'),a.get('cx'),a.get('cy'))]
def transform(x,b):
    l,t,w,h=[round(z*12700) for z in b]; add(x,'a:off',x=l,y=t); add(x,'a:ext',cx=w,cy=h)
def frame(t,b):
    x=add(t,'p:spPr')
    if b: transform(add(x,'a:xfrm'),b)
    return x
def nv(t,typ,i,name,holder=None,alt=None):
    n=add(t,'p:nv'+typ+'Pr'); c=add(n,'p:cNvPr',id=i,name=name)
    if alt: c.set('descr',alt)
    a=add(n,'p:cNv'+typ+'Pr'); v=add(n,'p:nvPr')
    if holder is not None: v.append(copy.deepcopy(holder))
    return a
def empty(tag):
    s=xml('p:'+tag); t=add(add(s,'p:cSld'),'p:spTree'); nv(t,'GrpSp',1,''); add(t,'p:grpSpPr'); return s
def body(t,text,b,tag='p:txBody',old=None):
    tb=add(t,tag); bp=find(old,'a:bodyPr'); ls=find(old,'a:lstStyle')
    if bp is not None: tb.append(copy.deepcopy(bp))
    else:
        bp=add(tb,'a:bodyPr',wrap='square'); add(bp,'a:noAutofit')
    if ls is not None: tb.append(copy.deepcopy(ls))
    else: add(tb,'a:lstStyle')
    oldps=allx(old,'a:p') if old is not None else []
    for j,line in enumerate(str(text).split('\n')):
        p=add(tb,'a:p'); template=oldps[min(j,len(oldps)-1)] if oldps else None
        ppr=find(template,'a:pPr'); rp=find(template,'a:r/a:rPr')
        if ppr is not None: p.append(copy.deepcopy(ppr))
        if 'align' in b or 'bullet' in b:
            ppr=find(p,'a:pPr'); ppr=add(p,'a:pPr') if ppr is None else ppr
            if 'align' in b: ppr.set('algn',b['align'])
            if 'bullet' in b:
                for child in list(ppr):
                    if child.tag.split('}')[-1].startswith('bu'): ppr.remove(child)
                bullet=xml('a:buChar',char='•') if b['bullet'] else xml('a:buNone')
                ppr.insert(next((n for n,c in enumerate(ppr) if c.tag in [q('a:tabLst'),q('a:defRPr'),q('a:extLst')]),len(ppr)),bullet)
        r=add(p,'a:r'); prop=copy.deepcopy(rp) if rp is not None else xml('a:rPr'); r.append(prop)
        for a in list(prop):
            if 'hlink' in a.tag: prop.remove(a)
        if 'pt' in b: prop.set('sz',str(round(b['pt']*100)))
        if 'bold' in b: prop.set('b',str(int(b['bold'])))
        if 'font' in b:
            for name in ['latin','ea','cs']:
                prev=find(prop,'a:'+name)
                if prev is not None: prop.remove(prev)
                add(prop,'a:'+name,typeface=b['font'])
        add(r,'a:t').text=line
    if old is not None:
        j=list(t).index(old); t.remove(old); t.remove(tb); t.insert(j,tb)
    return tb

def newtext(t,i,b,holder=None):
    s=add(t,'p:sp'); c=nv(s,'Sp',i,b.get('name','Text '+str(i)),holder)
    if holder is None: c.set('txBox','1')
    frame(s,b.get('box')); body(s,b['text'],b); return s

def add_footer(tree_node, slots, used, cfg, ordinal, idx, warn):
    """Only populate explicitly requested native fields. Preserve existing objects."""
    import uuid
    for typ in ('dt','ftr','sldNum'):
        value=cfg.get(typ)
        if not value: continue
        candidates=[k for k,v in slots.items() if v.get('type')==typ]
        if len(candidates)!=1:
            warn('[footer] missing or ambiguous layout slot: '+typ);continue
        key=candidates[0]
        if key in used: continue
        used.add(key);idx+=1
        obj=newtext(tree_node,idx,{'text':str(ordinal if typ=='sldNum' else value),'name':'Template '+typ},slots[key])
        if typ=='sldNum':
            run=find(obj,'p:txBody/a:p/a:r'); run.tag=q('a:fld');run.set('type','slidenum')
            run.set('id','{'+str(uuid.uuid5(uuid.NAMESPACE_OID,f'paper-to-talk:{ordinal}:{key}')).upper()+'}')
    return idx

def table(t,i,b,holder=None):
    rows=b['table']; w,h=b['box'][2:]; nc=len(rows[0]); nr=len(rows)
    if not nc or any(len(row)!=nc for row in rows): raise ValueError('inconsistent table columns')
    f=add(t,'p:graphicFrame'); nv(f,'GraphicFrame',i,b.get('name','Data table'),holder); transform(add(f,'p:xfrm'),b['box'])
    g=add(add(f,'a:graphic'),'a:graphicData',uri=NS['a'].replace('/main','/table')); a=add(g,'a:tbl'); pr=add(a,'a:tblPr',firstRow=1,bandRow=1)
    add(pr,'a:tableStyleId').text=b.get('style','{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}')
    grid=add(a,'a:tblGrid'); widths=b.get('widths',[1]*nc)
    if len(widths)!=nc or min(widths)<=0: raise ValueError('invalid column widths')
    for v in widths: add(grid,'a:gridCol',w=round(12700*w*v/sum(widths)))
    for j,row in enumerate(rows):
        tr=add(a,'a:tr',h=round(12700*h/nr))
        for value in row:
            tc=add(tr,'a:tc'); body(tc,value,{**b,'bold':j==0},'a:txBody'); add(tc,'a:tcPr')

def style_pt(shapes, master, typ):
    """First-level text only. Never treat a missing or theme-derived size as measured."""
    for o in shapes:
        for key in ('a:p/a:r/a:rPr','a:p/a:pPr/a:defRPr','a:lstStyle/a:lvl1pPr/a:defRPr'):
            r=find(o,'p:txBody/'+key)
            if r is not None and r.get('sz'): return int(r.get('sz'))/100
    key={'title':'titleStyle','body':'bodyStyle'}.get(typ,'otherStyle')
    r=find(master,'p:txStyles/p:'+key+'/a:lvl1pPr/a:defRPr')
    if r is not None and r.get('sz'): return int(r.get('sz'))/100

def risk(text,box,pt):
    # Approximate line packing. Latin words wrap together; CJK usually wraps by glyph.
    capacity=max(1,(box[2]-15)/pt); count=0
    for line in text.split('\n'):
        count+=1; used=0
        for token in re.findall(r'[A-Za-z0-9._%+−-]+|.',line):
            width=sum(1 if unicodedata.east_asian_width(c) in 'WF' else
                      .30 if c in " ijlt.,:;'" else .75 if c.isupper() or c in 'mw' else .54 for c in token)
            if used and used+width>capacity:
                used=0; count+=1
                if token.isspace(): continue
            used+=width
            if used>capacity: return True
    return count*pt*1.29>box[3]-6

def fit_text(b,slot,box,idx,change,warn):
    """Never truncate, distort geometry or reduce an explicit size without permission."""
    if not box: return
    title=slot.get('type') in ('title','ctrTitle')
    size=b.get('pt',slot.get('pt') or (28 if title else 18))
    if not 1<=size<=400: raise ValueError('expected a font size in points')
    auto=b.get('fit','pt' not in b and slot.get('ph') is not None)
    floor=b.get('min_pt',22 if title else 17)
    if not 1<=floor<=400: raise ValueError('invalid min_pt')
    new=size
    if auto:
        while new>floor and risk(b['text'],box,new): new=max(floor,new-1)
        if new!=size:
            b['pt']=new
            change.append({'id':str(idx),'fit_pt':new,'initial_pt_estimate':size})
    if risk(b['text'],box,new): warn(f'check text fit #{idx}: shorten wording or select a larger slot')

class Deck:
    def __init__(self,file):
        self.file=Path(file)
        with zipfile.ZipFile(file) as z: self.d={k:z.read(k) for k in z.namelist()}
        self.p='ppt/presentation.xml'; self.root=self.get(self.p); size=find(self.root,'p:sldSz'); self.size=[int(size.get(k))/12700 for k in ['cx','cy']]
        self.ct=self.get('[Content_Types].xml'); self.sl=find(self.root,'p:sldIdLst'); self.old=[]
        if self.sl is None:
            self.sl=xml('p:sldIdLst'); self.root.insert(list(self.root).index(size),self.sl)
        for ref in self.sl: self.old.append((ref,self.rels(self.p)[rid(ref)]))
        self.layouts=sorted([x for x in self.d if re.fullmatch(r'ppt/slideLayouts/slideLayout\d+.xml',x)],key=num)
        self.alerts=[]; self.log=[]
        if self.file.suffix.lower() not in ('.pptx','.potx') or any(f.lower().endswith('vbaproject.bin') for f in self.d): raise ValueError('only macro-free PPTX/POTX')
    def get(self,p): return readxml(self.d[p])
    def put(self,p,x): self.d[p]=pack(x,self.d.get(p))
    def rels(self,p): return {r.get('Id'):resolve(p,r.get('Target')) for r in self.get(relfile(p)) if r.get('TargetMode')!='External'} if relfile(p) in self.d else {}
    def linked(self,p,typ):
        if relfile(p) in self.d:
            for r in self.get(relfile(p)):
                if r.get('Type').endswith('/'+typ): return resolve(p,r.get('Target'))
    def link(self,p,typ,target):
        f=relfile(p); rr=self.get(f) if f in self.d else xml('rel:Relationships'); ids={r.get('Id') for r in rr}; j=1
        while 'rId'+str(j) in ids: j+=1
        k='rId'+str(j); add(rr,'rel:Relationship',Id=k,Type=NS['r']+'/'+typ,Target=pp.relpath(target,pp.dirname(p))); self.put(f,rr); return k
    def register(self,p,kind):
        add(self.ct,'ct:Override',PartName='/'+p,ContentType='application/vnd.openxmlformats-officedocument.presentationml.'+kind+'+xml')
    def fresh(self,typ):
        n=1
        while f'ppt/{typ}s/{typ}{n}.xml' in self.d: n+=1
        path=f'ppt/{typ}s/{typ}{n}.xml'; self.register(path,typ); return path
    def layout(self,n): return next(x for x in self.layouts if num(x)==n)
    def describe(self,path):
        root=self.get(path); layout=self.linked(path,'slideLayout'); master=self.linked(layout or path,'slideMaster'); info=[]
        lp={phkey(s):s for s in objects(self.get(layout))} if layout else {}
        master_root=self.get(master) if master else None
        mp={kind(s):s for s in objects(master_root)} if master else {}
        for o in objects(root):
            idx=phkey(o); k=kind(o); box=xy(o); key=k
            if idx is not None:
                if idx in lp: box=box or xy(lp[idx]); k=kind(lp[idx])
                key={'ctrTitle':'title','obj':'body','subTitle':'body'}.get(k,k)
                if not box and key in mp: box=xy(mp[key])
            pt=style_pt([o,lp.get(idx) if idx is not None else None,mp.get(key) if key else None],master_root,key)
            info.append({'id':ident(o),'name':find(o,'.//p:cNvPr').get('name'),'ph':idx,'type':k,'box':box,'pt':pt,'text':txt(o)})
        return {'file':path,'name':find(root,'p:cSld').get('name'),'layout':num(layout) if layout else None,'master':master,'shapes':info}
    def inspect(self):
        pages=[]
        for i,(_,p) in enumerate(self.old,1):
            pages.append({'page':i,**self.describe(p),'notes':self.note_text(p)})
        return {'file':str(self.file),'sha256':sha(self.file),'size_pt':self.size,'layouts':{num(p):self.describe(p) for p in self.layouts},'slides':pages}
    def note_text(self,p):
        part=self.linked(p,'notesSlide')
        return next((txt(o) for o in objects(self.get(part)) if kind(o)=='body'),'') if part else ''
    def notes(self,p,text):
        master=self.linked(self.p,'notesMaster')
        if not master:
            master=self.fresh('notesMaster'); m=empty('notesMaster'); add(m,'p:clrMap',bg1='lt1',tx1='dk1',bg2='lt2',tx2='dk2',accent1='accent1',accent2='accent2',accent3='accent3',accent4='accent4',accent5='accent5',accent6='accent6',hlink='hlink',folHlink='folHlink')
            self.put(master,m); theme=self.linked(self.linked(self.p,'slideMaster'),'theme'); serial=1
            while f'ppt/theme/theme{serial}.xml' in self.d: serial+=1
            target=f'ppt/theme/theme{serial}.xml'; self.d[target]=self.d[theme]
            if relfile(theme) in self.d: self.d[relfile(target)]=self.d[relfile(theme)]
            add(self.ct,'ct:Override',PartName='/'+target,ContentType='application/vnd.openxmlformats-officedocument.theme+xml'); self.link(master,'theme',target)
            li=xml('p:notesMasterIdLst'); self.root.insert(list(self.root).index(find(self.root,'p:sldMasterIdLst'))+1,li); add(li,'p:notesMasterId').set(q('r:id'),self.link(self.p,'notesMaster',master))
        path=self.linked(p,'notesSlide')
        if path: note=self.get(path)
        else:
            path=self.fresh('notesSlide'); note=empty('notes'); self.link(p,'notesSlide',path); self.link(path,'notesMaster',master); self.link(path,'slide',p)
            pic=add(tree(note),'p:sp'); nv(pic,'Sp',2,'Slide',xml('p:ph',type='sldImg')); frame(pic,[36,32,468,468*self.size[1]/self.size[0]])
        target=next((o for o in objects(note) if kind(o)=='body'),None)
        if target is None:
            idx=1+max([int(ident(o)) for o in objects(note)]+[1]); newtext(tree(note),idx,{'text':text,'box':[36,400,468,285],'pt':12},xml('p:ph',type='body',idx='1'))
        else: body(target,text,{},old=find(target,'p:txBody'))
        self.put(path,note)
    def image(self,path,t,i,b,holder):
        png=Path(b['image']).read_bytes()
        if not png.startswith(b'\x89PNG\r\n\x1a\n'): raise ValueError('use a PNG crop')
        x,y,w,h=b['box']; a,c=struct.unpack('>II',png[16:24]); k=min(w/a,h/c); b['box']=[x+(w-a*k)/2,y+(h-c*k)/2,a*k,c*k]
        dest='ppt/media/source_'+sha(b['image'])[:20]+'.png'; self.d[dest]=png
        if not any(v.get('Extension')=='png' for v in self.ct): self.ct.insert(0,xml('ct:Default',Extension='png',ContentType='image/png'))
        pic=add(t,'p:pic'); nv(pic,'Pic',i,b.get('name','Source figure'),holder,b['alt']); fill=add(pic,'p:blipFill'); add(fill,'a:blip').set(q('r:embed'),self.link(path,'image',dest)); add(add(fill,'a:stretch'),'a:fillRect'); sp=frame(pic,b['box']); add(add(sp,'a:prstGeom',prst='rect'),'a:avLst')
    def build(self,plan,out,links):
        chosen=set(); ordered=[]; maxid=max([int(x.get('id')) for x,_ in self.old]+[255]); nslides=len(plan['slides'])
        if not nslides: raise ValueError('empty plan')
        if plan.get('count',nslides)!=nslides or nslides>plan.get('max_slides',nslides): self.alerts.append('slide count violates brief')
        times=[s.get('seconds',0) for s in plan['slides']]
        if min(times)<=0 or sum(times)>plan.get('budget_seconds',float('inf')): self.alerts.append('timing missing or over budget')
        for j,(s,entry) in enumerate(zip(plan['slides'],links),1):
            warn=lambda x: self.alerts.append(f'slide {j}: '+x)
            old=s.get('from'); change=[]; placed=[]
            if old is not None:
                if type(old)!=int or old in chosen or not 1<=old<=len(self.old): raise ValueError('invalid or repeated from page')
                chosen.add(old); ref,path=self.old[old-1]; root=self.get(path); lp=self.linked(path,'slideLayout')
                if s.get('layout',num(lp))!=num(lp): raise ValueError('cannot silently change layout of an existing slide')
                if root.get('show') in ('false','0'): warn('hidden source slide')
                originals={row['id']:row for row in self.describe(path)['shapes']}
                for id_,value in s.get('replace',{}).items():
                    o=next((v for v in objects(root) if ident(v)==str(id_)),None); box=find(o,'p:txBody')
                    if box is None: raise ValueError(f'{old}/{id_} not an editable text shape')
                    b=dict(value) if isinstance(value,dict) else {'text':value}
                    if len(b)==1 and b.get('text')==txt(o): continue
                    slot=originals[str(id_)]
                    fit_text(b,slot,slot['box'],id_,change,warn)
                    change.append({'id':id_,'before':txt(o),'after':b['text']}); body(o,b['text'],b,old=box)
                for cell in s.get('cells',[]):
                    o=next(v for v in objects(root) if ident(v)==str(cell['id']))
                    if any(type(cell[k])!=int or cell[k]<0 for k in ('row','col')): raise ValueError('cell indices must be nonnegative integers')
                    tc=allx(allx(o,'.//a:tr')[cell['row']],'a:tc')[cell['col']]
                    if any(tc.get(k,'0') in ('1','true') for k in ('hMerge','vMerge')) or any(int(tc.get(k,'1'))>1 for k in ('rowSpan','gridSpan')):
                        raise ValueError('inspect merged cells before editing; no plain-cell replacement')
                    oldbody=find(tc,'a:txBody'); change.append({'cell':cell,'before':txt(tc)})
                    body(tc,cell['text'],cell,'a:txBody',oldbody)
                for id_ in s.get('remove',[]):
                    o=next(v for v in objects(root) if ident(v)==str(id_)); change.append({'removed':id_,'before':txt(o)}); tree(root).remove(o)
                if s.get('remove') and find(root,'p:timing') is not None: warn('removed objects may be animated; verify dependencies')
                for row in originals.values():
                    if row['box'] and str(row['id']) not in map(str,s.get('remove',[])): placed.append((row['id'],row['box']))
            else:
                root=empty('sld'); path=self.fresh('slide'); lp=self.layout(s['layout']); self.link(path,'slideLayout',lp)
                maxid+=1; ref=xml('p:sldId',id=str(maxid)); ref.set(q('r:id'),self.link(self.p,'slide',path)); change.append({'added':j})
            ordered.append(ref); layout=self.get(lp); slots={phkey(o):ph(o) for o in objects(layout) if ph(o) is not None}
            meta={r['ph']:r for r in self.describe(lp)['shapes'] if r['ph'] is not None}
            used={phkey(x) for x in objects(root)}; t=tree(root); idx=max(int(o.get('id')) for o in allx(t,'.//p:cNvPr'))
            for raw in s.get('blocks',[]):
                b=copy.deepcopy(raw); idx+=1; key=str(b['ph']) if 'ph' in b else None; holder=None
                if key is not None:
                    if key not in slots or key in used: raise ValueError(f'slide {j}: missing or occupied ph {key}')
                    holder=slots[key]; used.add(key)
                box=b.get('box') or meta.get(key,{}).get('box')
                if not box and (holder is None or 'text' not in b): raise ValueError('need box in points')
                if 'text' in b:
                    fit_text(b,meta.get(key,{}),box,idx,change,warn)
                    newtext(t,idx,b,holder)
                elif 'image' in b:
                    b['box']=box; self.image(path,t,idx,b,holder); box=b['box']; change.append({'image':b['image'],'hash':sha(b['image']),'alt':b['alt'],'shape_id':idx,'crop':map_crop(b,entry['evidence'],warn)})
                elif 'table' in b:
                    b['box']=box; table(t,idx,b,holder)
                else: raise ValueError('block needs text, image or table')
                if box:
                    x,y,w,h=box
                    if w<=0 or h<=0 or min(x,y)<-.1 or x+w>self.size[0]+.1 or y+h>self.size[1]+.1: warn(f'out of canvas #{idx}')
                    for other,(u,v,a,c) in placed:
                        if min(x+w,u+a)-max(x,u)>1 and min(y+h,v+c)-max(y,v)>1: warn(f'possible overlap #{other} / #{idx}')
                    placed.append((idx,box))
                else: warn(f'confirm inherited box #{idx}')
            footer=s.get('footer',plan.get('footer'))
            if footer and (old is None or s.get('footer')):
                ordinal=int(self.root.get('firstSlideNum','1'))+j-1
                idx=add_footer(t,slots,used,footer,ordinal,idx,warn)
            # Office requires the optional extension list to be last.
            ext=find(t,'p:extLst')
            if ext is not None: t.remove(ext); t.append(ext)
            if not txt(root): warn('no editable slide text')
            # Do not reserialize unchanged slide XML or replace retained notes with generated citations.
            if old is None or change or s.get('blocks') or s.get('footer'): self.put(path,root)
            requested=s.get('notes','').strip(); prior=self.note_text(path) if old else ''
            if old and (s.get('keep_notes') or not requested or requested==prior):
                if requested and requested!=prior: raise ValueError(f'slide {j}: conflicting notes and keep_notes')
                entry.update(notes=prior,notes_preserved=True)
                if not prior: warn('source notes absent; provide original commentary if permitted')
            else:
                loc='; '.join(f"{e['source']} p.{e['page']} {e.get('locator','')}" for e in entry['evidence'])
                self.notes(path,requested+'\n'+loc)
            entry.update({'from':old,'layout':num(lp),'part':path,'visible_text':txt(root),'edits':change,'shape_bounds_pt':placed})
        dropped=[]
        for i,(ref,path) in enumerate(self.old,1):
            self.sl.remove(ref)
            if i not in chosen: dropped.append(i)
        self.sl.extend(ordered)
        if dropped:
            rr=self.get(relfile(self.p)); ids={rid(self.old[i-1][0]) for i in dropped}
            for r in list(rr):
                if r.get('Id') in ids: rr.remove(r)
            self.put(relfile(self.p),rr)
            if plan.get('mode')=='edit' and sorted(plan.get('drop',[]))!=dropped: self.alerts.append('unexplained source page omissions '+str(dropped))
            if find(self.root,'p:custShowLst') is not None or any(x.tag.endswith('}sectionLst') for x in self.root.iter()): self.alerts.append('check custom shows and sections after omissions')
        if plan.get('mode')=='edit' and not chosen: self.alerts.append('edit mode did not preserve any actual slides')
        self.put(self.p,self.root)
        # Remove unreachable sample slides, their notes and unused media, not shared dependencies.
        live=set(); todo=[''];
        while todo:
            f=todo.pop()
            if f in live: continue
            live.add(f); live.add(relfile(f)); todo.extend(v for v in self.rels(f).values() if v in self.d and v not in live)
        for p in list(self.d):
            if p not in live and p.startswith(('ppt/slides/','ppt/notesSlides/','ppt/media/')): del self.d[p]
        for part in list(self.ct):
            name=part.get('PartName','').lstrip('/')
            if name and name not in self.d: self.ct.remove(part)
            elif name==self.p: part.set('ContentType','application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml')
        self.put('[Content_Types].xml',self.ct)
        for p in self.d:
            if p.endswith('.xml') and p in live:
                for dest in self.rels(p).values():
                    if dest not in self.d and '%' not in dest and '#' not in dest: self.alerts.append(f'broken relationship {p}: {dest}')
        import tempfile
        with tempfile.NamedTemporaryFile(dir=out.parent,suffix='.pptx',delete=False) as temp: tmp=Path(temp.name)
        with zipfile.ZipFile(tmp,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for p,data in self.d.items(): z.writestr(p,data)
        check=Deck(tmp); assert len(check.old)==nslides
        for (_,p),entry in zip(check.old,links):
            assert check.linked(p,'slideLayout') in check.layouts
            assert (entry.get('notes') or '').strip() in check.note_text(p)
        tmp.replace(out); return dropped

def postflight(base,product,plan,links,db):
    """Check saved objects, not only staged text; compare the actual original package."""
    from alignment import audit,computed
    original=Deck(base); result=Deck(product); alerts=[]
    if result.size!=original.size: alerts.append('[structure] canvas changed')
    for name,data in original.d.items():
        if name.startswith(('ppt/slideMasters/','ppt/slideLayouts/','ppt/theme/')) and result.d.get(name)!=data:
            alerts.append('[structure] template part changed: '+name)
    for i,((_,path),item,slide) in enumerate(zip(result.old,links,plan['slides']),1):
        def flag(msg): alerts.append(f'slide {i}: '+msg)
        root=result.get(path); lp=result.linked(path,'slideLayout'); mp=result.linked(lp,'slideMaster')
        item['layout_part']=lp; item['master_part']=mp
        if lp not in original.layouts or mp not in original.d: flag('[structure] disconnected layout/master')
        if num(lp)!=item['layout']: flag('[structure] wrong layout')
        tables=[[[txt(cell) for cell in allx(tr,'a:tc')] for tr in allx(tab,'a:tr')] for tab in allx(root,'.//a:tbl')]
        verify_media(result,path,root,item,flag)
        item['footer_fields']={kind(o):txt(o) for o in objects(root) if kind(o) in ('dt','sldNum','ftr')}
        content='\n'.join(txt(o) for o in objects(root) if kind(o) not in ('dt','sldNum','ftr'))+'\n'+(item.get('notes') or '')
        item['bindings_checked']=audit(slide,item['evidence'],db,content+'\n'+slide.get('claim',''),tables,flag,True)
        item['calculations_checked'],derived=computed(slide,item['bindings_checked'],content,flag)
        verified='\n'.join(e.get('quote','') for e in item['evidence'] if e.get('matched'))
        unexplained=numbers(content)-numbers(verified)-derived
        if unexplained: flag('recheck visible values incl. inherited content: '+', '.join(sorted(unexplained)))
        old=item.get('from')
        if old:
            op=original.old[old-1][1]; orig=original.get(op); before={ident(o):o for o in objects(orig)}; after={ident(o):o for o in objects(root)}
            if original.linked(op,'slideLayout')!=lp: flag('[structure] original layout lost')
            changed=set(map(str,slide.get('replace',{})))|{str(c['id']) for c in slide.get('cells',[])}
            removed=set(map(str,slide.get('remove',[])))
            item['retained_ids']=sorted(set(before)&set(after)-changed-removed)
            item['changed_ids']=sorted(changed); item['removed_ids']=sorted(removed)
            for key,obj in before.items():
                if kind(obj) in ('ftr','dt','sldNum') and key in changed|removed: flag('verify authorized footer/date/number edit #'+key)
                if key in removed: continue
                if key not in after: flag('[structure] lost original object #'+key); continue
                if key not in changed and E.tostring(obj)!=E.tostring(after[key]): flag('inspect changed original object #'+key)
            if len(before)!=len(objects(orig)) or len(after)!=len(objects(root)): flag('[structure] duplicate shape IDs')
    return alerts

def main():
    cmd,*args=sys.argv[1:]
    if cmd=='inspect': save(args[1],Deck(args[0]).inspect()); return
    if cmd not in ('build','check'): sys.exit('inspect BASE inventory.json | check PLAN INDEX OUT | build PLAN INDEX OUT')
    plan=load(args[0]); db=load(args[1]); out=Path(args[2]); out.mkdir(exist_ok=True,parents=True); links,alerts=evidence(plan,db)
    if cmd=='check':
        if (out/'build.json').exists(): raise ValueError('use a separate scratch folder for check')
        save(out/'evidence.json',links); save(out/'issues.json',alerts)
    if cmd=='build':
        d=Deck(plan['base']); name=plan.get('file','talk.pptx')
        if Path(name).name!=name or not name.endswith('.pptx') or (out/name).resolve()==d.file.resolve(): raise ValueError('use a new pptx basename')
        dropped=d.build(plan,out/name,links); alerts+=d.alerts; alerts+=postflight(plan['base'],out/name,plan,links,db)
        speaker_hash=talk(plan,links,db,out,alerts,emit=False) if plan.get('speaker') is False else talk(plan,links,db,out,alerts)
        alerts=list(dict.fromkeys(alerts)); save(out/'evidence.json',links); save(out/'issues.json',alerts)
        save(out/'build.json',{'skill':'2.3','speaker_sha256':speaker_hash,'evidence_sha256':sha(out/'evidence.json'),'issues_sha256':sha(out/'issues.json'),'count':plan.get('count'),'max_slides':plan.get('max_slides'),'budget_seconds':plan.get('budget_seconds'),'case_id':plan['case_id'],'mode':plan['mode'],'audience':plan.get('audience'),'base':str(d.file),'base_sha256':sha(d.file),'output':name,'sha256':sha(out/name),'python':sys.version,'plan_sha256':sha(args[0]),'pages':len(links),'seconds':sum(s.get('seconds',0) for s in plan['slides']),'omitted_base_pages':dropped,'inputs':{k:{a:v for a,v in r.items() if a!='pages'} for k,r in db.items()},'review':'pending'})
    print('pages:',len(links),'review flags:',len(alerts)); print('\n'.join(alerts[:40]))
if __name__=='__main__': main()


