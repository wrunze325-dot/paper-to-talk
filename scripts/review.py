"""Render current PPTX, compare actual PDF text by page, and check delivery contracts."""
from pathlib import Path
import argparse,sys,shutil,subprocess,tempfile,os,re,collections,zipfile
from sources import save,load,sha,norm,extract,numbers
from deck import Deck,txt,objects,kind

def run(args,timeout=60):
    r=subprocess.run(list(map(str,args)),capture_output=True,timeout=timeout)
    if r.returncode: raise RuntimeError((r.stderr+r.stdout).decode(errors='replace')[:500])
    return r.stdout.decode('utf8',errors='replace').strip()

def crop(pdf,page,coords,dest,dpi):
    # Pixel coordinates in a full-page render at this exact DPI.
    x,y,w,h=map(int,coords)
    if min(x,y)<0 or min(w,h,page,dpi)<=0: raise ValueError('invalid crop')
    dest=Path(dest); pdf=Path(pdf).resolve(strict=True)
    if dest.suffix.lower()!='.png' or dest.is_symlink(): raise ValueError('use a real PNG destination')
    dest.parent.mkdir(exist_ok=True,parents=True)
    digest=sha(pdf)
    with tempfile.TemporaryDirectory(dir=dest.parent) as wip:
        product=Path(wip)/'crop.png'
        if shutil.which('pdftoppm'):
            run(['pdftoppm','-f',page,'-l',page,'-singlefile','-r',dpi,'-x',x,'-y',y,'-W',w,'-H',h,'-png',pdf,product.with_suffix('')])
        else:
            import fitz
            with fitz.open(pdf) as f:
                clip=fitz.Rect(*(v*72/dpi for v in [x,y,x+w,y+h])); f[page-1].get_pixmap(dpi=dpi,clip=clip).save(str(product))
        if not product.is_file(): raise ValueError('renderer did not produce a crop for this page')
        import struct
        with product.open('rb') as f: head=f.read(24)
        if head[:8]!=b'\x89PNG\r\n\x1a\n' or head[12:16]!=b'IHDR': raise ValueError('renderer did not produce a PNG')
        dims=struct.unpack('>II',head[16:24])
        if any(abs(a-b)>1 for a,b in zip(dims,(w,h))): raise ValueError('crop was cut by page boundary')
        if sha(pdf)!=digest: raise ValueError('source PDF changed during crop')
        record={'source':str(pdf),'sha256':digest,'page':page,'box_px':[x,y,w,h],'dpi':dpi,'png_sha256':sha(product)}
        product.replace(dest)
        save(dest.with_suffix('.crop.json'),record)

def render(file,existing=None):
    file=Path(file).resolve(); folder=file.parent; pdf=file.with_suffix('.pdf'); doc={'deck_sha256':sha(file),'flags':[],'pages':[]}; flags=doc['flags']
    try:
        d=Deck(file)
        if existing:
            supplied=Path(existing).resolve(strict=True); doc['renderer']='external; record actual tool/version and verify freshness separately'
            if supplied.stat().st_mtime+2<file.stat().st_mtime: flags.append('PDF predates deck')
            if supplied == file: raise ValueError('PPTX and export PDF must be different files')
            if supplied.parent!=folder or supplied.suffix.lower()!='.pdf':
                with tempfile.TemporaryDirectory(dir=folder) as w:
                    product=Path(w)/pdf.name
                    shutil.copyfile(supplied,product)
                    if sha(product)!=sha(supplied): raise ValueError('external PDF changed while copying')
                    if not product.read_bytes().startswith(b'%PDF-'): raise ValueError('external export is not PDF')
                    product.replace(pdf)
            else:
                pdf=supplied
        else:
            exe=shutil.which('libreoffice') or shutil.which('soffice')
            if not exe: raise RuntimeError('No Office renderer; use actual Office export with --pdf')
            doc['renderer']=run([exe,'--version'],20)
            with tempfile.TemporaryDirectory(dir=folder) as w:
                run([exe,'-env:UserInstallation='+(Path(w)/'profile').as_uri(),'--headless','--convert-to','pdf:impress_pdf_Export','--outdir',w,file],130)
                product=Path(w)/pdf.name
                if not product.exists() or not product.stat().st_size: raise RuntimeError('no new PDF')
                product.replace(pdf)
        doc.update(pdf=pdf.name,pdf_sha256=sha(pdf)); pages=extract(pdf); doc['count']=len(pages)
        if len(pages)!=len(d.old): raise ValueError('PDF/slide count mismatch')
        if shutil.which('pdffonts'): doc['pdffonts']=run(['pdffonts',pdf])
        else:
            try:
                import fitz
                with fitz.open(pdf) as f: doc['fonts']=sorted({font[3] for page in f for font in page.get_fonts()})
            except Exception: flags.append('inspect rendered fonts manually')
        preview=folder/'preview'; preview.mkdir(exist_ok=True)
        expected_names={f'page-{i:03d}.png' for i in range(1,len(pages)+1)}
        if {p.name for p in preview.glob('page-*.png')}-expected_names:
            raise ValueError('stale preview from different slide count; render in a clean directory')
        for k,((_,path),page) in enumerate(zip(d.old,pages),1):
            root=d.get(path); expected=[txt(o) for o in objects(root) if kind(o) not in ('dt','sldNum','ftr') and txt(o)]
            # Ignore text ordering across parallel columns, check characters per shape and numeric tokens separately.
            canon=lambda s:re.sub(r'[^\w%μ+-]','',norm(s).lower()); got=canon(page); missing=[]
            for s in expected:
                for line in s.splitlines():
                    if canon(line) and canon(line) not in got: missing.append(line[:120])
            for obj in objects(root):
                if kind(obj) in ('ftr','sldNum') and txt(obj) and canon(txt(obj)) not in got: flags.append(f'page {k}: check rendered footer {kind(obj)}')
            diff=sorted(numbers('\n'.join(expected))-numbers(page))
            if missing or diff: flags.append(f'page {k}: compare missing or reordered text and numbers to image')
            png=preview/f'page-{k:03d}.png'
            if shutil.which('pdftoppm'): run(['pdftoppm','-png','-r',115,'-f',k,'-l',k,'-singlefile',pdf,png.with_suffix('')])
            else:
                import fitz
                with fitz.open(pdf) as f: f[k-1].get_pixmap(dpi=115).save(str(png))
            doc['pages'].append({'page':k,'check_text':missing,'check_numbers':diff,'preview':str(png.relative_to(folder)),'sha256':sha(png)})
        if sha(file)!=doc['deck_sha256'] or sha(pdf)!=doc['pdf_sha256']: raise ValueError('deck or PDF changed during rendering')
        doc['status']='needs_visual_review'
    except Exception as e:
        doc['status']='failed'; flags.append(str(e))
    save(folder/'render.json',doc); print(doc['status'],doc['flags']); return int(doc['status']=='failed')

def validate(casefile,out):
    from contract import local_file,check_contract,check_deck_result
    from deck import num
    out=Path(out); issues=[]; pending=[]
    def read(name): return load(local_file(out,name))
    try:
        case=load(casefile); result=read('result.json'); issues,pending=check_contract(case,result,out)
        build=read('build.json'); file=local_file(out,build['output']); d=Deck(file); links=read('evidence.json'); report=read('render.json'); warnings=read('issues.json')
        if build.get('speaker_sha256') and sha(local_file(out,'speaker.md'))!=build['speaker_sha256']: issues.append('speaker guide changed since build')
        if build['case_id']!=case.get('case_id'): issues.append('build case mismatch')
        if sha(file)!=build['sha256'] or report['deck_sha256']!=sha(file): issues.append('stale build/render')
        for name in ('issues','evidence'):
            if sha(out/(name+'.json'))!=build.get(name+'_sha256'): issues.append('changed '+name+' since build: rebuild')
        n=len(d.old)
        if not n or not n==build['pages']==len(links)==len(report['pages'])==report.get('count'): issues.append('slide/evidence/preview count mismatch')
        if build.get('count') is not None and build['count']!=n: issues.append('wrong exact count')
        if build.get('max_slides') is not None and n>build['max_slides']: issues.append('slide limit exceeded')
        seconds=[e.get('seconds',0) for e in links]
        if not all(type(t) in (int,float) and t>0 for t in seconds) or sum(seconds)!=build['seconds'] or (build.get('budget_seconds') is not None and build['seconds']>build['budget_seconds']): issues.append('invalid timings')
        if report.get('status') not in ('needs_visual_review','reviewed'): issues.append('no completed render')
        pdf=local_file(out,report['pdf'])
        if sha(pdf)!=report['pdf_sha256'] or not pdf.read_bytes().startswith(b'%PDF-'): issues.append('changed or invalid PDF')
        paths=set(); previews=[]
        for i,page in enumerate(report['pages'],1):
            png=local_file(out,page['preview'])
            if page['page']!=i or png in paths: issues.append(f'{i}: duplicate preview or wrong preview order')
            paths.add(png); previews.append(png)
            if sha(png)!=page['sha256'] or not png.read_bytes().startswith(b'\x89PNG\r\n\x1a\n'): issues.append(f'{i}: changed or invalid PNG')
        if {p.resolve() for p in (out/'preview').glob('page-*.png')}-paths: issues.append('unexpected preview from different render')
        err,flags=check_deck_result(result,links,out,file,pdf,previews)
        issues.extend(err); pending.extend(flags)
        for i,((_,p),e) in enumerate(zip(d.old,links),1):
            if not e.get('change'): pending.append(f'{i}: record retained/changed content and reason')
            if 'uncertainty' not in e or e['uncertainty'] is None: pending.append(f'{i}: account for uncertainty')
            lp=d.linked(p,'slideLayout'); mp=d.linked(lp,'slideMaster') if lp else None
            if lp not in d.layouts or mp not in d.d or e.get('layout_part')!=lp or e.get('master_part')!=mp or num(lp)!=e['layout']: issues.append(f'{i}: template chain mismatch')
            if e['slide']!=i or not e['evidence'] or not e.get('claim') or p!=e['part'] or txt(d.get(p))!=e['visible_text']: issues.append(f'{i}: map mismatch')
            part=d.linked(p,'notesSlide'); notes=next((txt(o) for o in objects(d.get(part)) if kind(o)=='body'),'') if part else ''
            if e.get('notes_preserved') and e.get('from'):
                if norm(notes)!=norm(e.get('notes','')) or (part and d.linked(part,'slide')!=p):
                    issues.append(f'{i}: retained source notes changed')
                if not notes: pending.append(f'{i}: original notes absent; verify whether brief permits this')
            elif not e.get('notes') or not norm(notes).startswith(norm(e['notes'])) or d.linked(part,'slide')!=p:
                issues.append(f'{i}: notes missing or changed')
            for ref in e['evidence']:
                if not ref.get('sha256') or ref.get('sha256')!=build['inputs'].get(ref.get('source'),{}).get('sha256'): issues.append(f'{i}: source id/hash mismatch')
                if not ref.get('matched') and not (ref.get('region') and ref.get('visual_check')): issues.append(f'{i}: unlocated evidence')
        for k,src in build.get('inputs',{}).items():
            original=Path(src['file'])
            if original.is_file() and src.get('sha256')!=sha(original): issues.append('source changed since build: '+k)
            if not original.is_file(): pending.append('confirm unavailable original against archived hash: '+k)
        for item in warnings+report['flags']:
            if any(x in item for x in ['[structure]','[image-mismatch]','[calculation]','missing or changed input','broken relationship','unknown source','missing locator','out of canvas','does not exist','PDF predates deck','row, column or value differs from binding','nonexistent table cell','duplicate binding','missing claim or evidence','unexplained source page omissions','edit mode did not preserve']): issues.append(item)
            else: pending.append(item)
        pending=list(dict.fromkeys(pending))
        # Checklist belongs in work, not the case's output schema. Bind decisions to exact files.
        review_path=Path.cwd()/'review-checklist.json'
        stamp={k:sha(out/k) for k in ('build.json','render.json','evidence.json','issues.json','result.json')}; stamp['case']=sha(casefile)
        decisions={'version':'2.3','fingerprints':stamp,'pages':[{'page':i,'visual':'','science':''} for i in range(1,n+1)],'flags':[{'message':m,'resolution':''} for m in pending]}
        if not review_path.exists() and not issues: save(review_path,decisions)
        prev=load(review_path) if review_path.exists() else decisions
        if prev.get('fingerprints')!=stamp:
            pending.append('stale checklist; archive it and re-run to create a fresh one')
        else:
            def explained(x): return isinstance(x,str) and len(x.strip())>=6
            checked={v.get('page') for v in prev.get('pages',[]) if explained(v.get('visual')) and explained(v.get('science'))}
            done={v.get('message') for v in prev.get('flags',[]) if explained(v.get('resolution'))}
            pending=[x for x in pending if x not in done]
            for i in range(1,n+1):
                if i not in checked: pending.append(f'{i}: record visual and science review in {review_path.name}')
    except (OSError,KeyError,TypeError,ValueError,IndexError,AttributeError,zipfile.BadZipFile,re.error,OverflowError) as e:
        issues.append(f'Incomplete or invalid artifact: {type(e).__name__}: {e}')
    print('Structural errors:',issues,'\nReview required:',pending)
    return 1 if issues else 2 if pending else 0

if __name__=='__main__':
    cli=argparse.ArgumentParser(); sub=cli.add_subparsers(dest='cmd',required=True)
    a=sub.add_parser('crop'); a.add_argument('pdf'); a.add_argument('page',type=int); a.add_argument('coords',nargs=4,type=int); a.add_argument('dest'); a.add_argument('--dpi',type=int,default=180)
    a=sub.add_parser('render'); a.add_argument('file'); a.add_argument('--pdf')
    a=sub.add_parser('validate'); a.add_argument('case'); a.add_argument('out')
    v=cli.parse_args()
    if v.cmd=='crop': crop(v.pdf,v.page,v.coords,v.dest,v.dpi)
    if v.cmd=='render': sys.exit(render(v.file,v.pdf))
    if v.cmd=='validate': sys.exit(validate(v.case,v.out))
