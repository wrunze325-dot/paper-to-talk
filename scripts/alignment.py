"""Local consistency checks, not semantic entailment. Offsets for tables are zero-based."""
import re
import unicodedata

LABEL = re.compile(r'(?<![a-zA-Z])(?P<kind>(?i:fig(?:ure)?|table|tab(?!le)|图|表))\.?\s*(?P<id>(?:[sS]?\d+(?:[.\-]\d+)*|[IVXLCDM]+|[A-Z]))(?![0-9])(?:\s*\(([a-zA-Z])\)|([a-zA-Z])(?![a-zA-Z]))?(?![a-zA-Z])')

def labels(text):
    result=set()
    for m in LABEL.finditer(unicodedata.normalize('NFKC',text)):
        k='figure' if m['kind'].lower().startswith(('fig','图')) else 'table'
        result.add((k,m['id'].upper(),(m[3] or m[4] or '').lower()))
    for m in re.finditer(r'(?<![a-z])(?:eq(?:uation)?\.?|公式|方程)\s*\(?([A-Z]?\d+(?:[.\-]\d+)*[a-z]?)\)?(?![a-z0-9])',
                         unicodedata.normalize('NFKC',text),re.I):
        result.add(('equation',m[1].upper(),''))
    return result

def label_text(x): return x[0]+' '+x[1]+('('+x[2]+')' if x[2] else '')

def cite_check(refs,db,display,flag):
    cited=set()
    for r in refs:
        page=db.get(r['source'],{}).get('pages',{}).get(str(r['page']),[])
        actual=labels('\n'.join(page)); locators=labels(r.get('locator',''))
        quoted=labels(r.get('quote','')) if r.get('matched') else set()
        r['labels_on_page']=[label_text(x) for x in sorted(actual)]
        for item in sorted(locators):
            cited.add(item)
            if item not in actual and not (not item[2] and any(k[:2]==item[:2] for k in actual)):
                flag(f"[locator] {r['source']} p{r['page']}: verify {label_text(item)} on source page (including panel)")
            elif any(t[0]==item[0] for t in quoted) and not any(t[:2]==item[:2] and
                    (not item[2] or not t[2] or t[2]==item[2]) for t in quoted):
                flag('[locator] cited excerpt refers to a different label than '+label_text(item))
    for item in sorted(labels(display)):
        if item not in cited and not (not item[2] and any(x[:2]==item[:2] for x in cited)):
            flag('[locator] displayed but not mapped: '+label_text(item))

# Scope checks are conservative: collect subjects of explicit restricted and negative assertions.
VERBS=r'(?:test|measur|evaluat|assess|examin|includ|observ|report|investigat|analyz|stud)(?:ed|d|ied)'
SUBJECT=r'[a-z][a-z0-9_\-]*(?:[ \t]+[a-z][a-z0-9_\-]*){0,5}?'
AUX=r'\s+(?:is|are|was|were|has been|have been)\s+'

def scope_check(proof,display,flag):
    lower=proof.lower(); shown=display.lower()
    limits=re.findall(r'\bonly\s+('+SUBJECT+')'+AUX+VERBS+r'\b',lower)
    denied=re.findall(r'\b('+SUBJECT+')'+AUX+r'(?:not|never)\s+'+VERBS+r'\b',lower)
    denied+=re.findall(r'\bno\s+('+SUBJECT+')'+AUX+VERBS+r'\b',lower)
    def bare(s): return re.sub(r'^(?:the|an?)\s+','',s)
    limits=list(map(bare,limits)); denied=list(map(bare,denied))
    for m in re.finditer(r'\b('+SUBJECT+')'+AUX+r'(?:(?:also|additionally|actually|both)\s+)?'+VERBS+r'\b',shown):
        subject=re.sub(r'^(?:(?:and|the|an?|only|both|in addition|also|no)\s+)+','',m[1])
        if m[1].startswith('no ') or shown[m.end():].lstrip().startswith('?'): continue
        if any(subject==x or subject.endswith(' '+x) for x in denied):
            flag('[scope] positive claim conflicts with source negation: '+m[0])
        for x in limits:
            if subject!=x and subject.split()[-1]==x.split()[-1] and len(x.split())>1:
                flag('[scope] source restricted to '+x+'; verify '+m[0])
    for x in re.findall(r'(?:仅|只)(?:对|在)?([^。；，、\n]{2,18}?)(?:进行|做了|接受|纳入|被|验证|检测|测试|测量|评估)',proof):
        for y in re.findall(r'(?:^|[。；，、\n])([^。；，、\n]{2,18}?)(?:也|同样|均|都)(?:被|经过|做过|接受了|进行了)?(?:验证|检测|测试|测量|评估)',display):
            if x!=y: flag('[scope] 限定范围需核实：'+x+' / '+y)
    for r in re.findall(r'(?:未|没有)(?:测试|测量|评估|纳入|报告)([^，。；、\n]{2,16})',proof):
        if re.search(r'(?:已|也|确实)(?:测试|测量|评估|纳入|报告)了?'+re.escape(r),display): flag('[scope] 与原文否定陈述冲突：'+r)

def interval_check(proof,display,flag):
    """Named CIs only; do not infer statistical meaning from bare ranges or error bars."""
    from decimal import Decimal
    number=r'([+−-]?(?:\d+\.?\d*|\.\d+))'
    ci=re.compile(r'(?:(\d+(?:\.\d+)?)\s*%\s*)?(?:\bCI\b|confidence interval|置信区间)'
                  r'\s*[:=]?\s*[\[(]?\s*'+number+r'\s*(?:,|;|to|至|–|~)\s*'+number,re.I)
    def intervals(text):
        for m in ci.finditer(unicodedata.normalize('NFKC',text)):
            yield m[1],Decimal(m[2].replace('−','-')),Decimal(m[3].replace('−','-'))
    # Compare only explicitly named p values; no inference of significance.
    def p_values(text):
        text=unicodedata.normalize('NFKC',text).replace('≤','<=').replace('≥','>=')
        return set(re.findall(r'(?<![A-Za-z])p(?:[- ]value)?\s*([<>]=?|=)\s*((?:\d*\.\d+|\d+)(?:[eE][+−-]?\d+)?)',text,re.I))
    stated=p_values(proof)
    if stated:
        for op,threshold in sorted(p_values(display)-stated):
            flag('[statistic] check p '+op+' '+threshold+' against the quoted value and comparator')
    reported=list(intervals(proof))
    for level,lo,hi in intervals(display):
        if lo>hi: flag(f'[interval] check reversed CI limits: {lo} to {hi}')
        elif reported and not any(a==lo and b==hi and (not level or not l or l==level) for l,a,b in reported):
            flag(f'[interval] review CI endpoints and level against a single excerpt: {lo} to {hi}')

def audit(slide,refs,db,display,tables,flag,final=False):
    from sources import norm,numbers,matches
    cite_check(refs,db,display,flag)
    proof='\n'.join(r['quote'] for r in refs if r.get('matched'))
    scope_check(proof,display,flag)
    interval_check(proof,display,flag)
    covered=set(); records=[]
    for ri,r in enumerate(refs):
        for b in r.get('bindings',[]):
            coords=b.get('cell'); anchor=b.get('anchor',''); metric=b.get('metric',''); group=b.get('group',''); value=b.get('value','')
            if not isinstance(coords,list) or len(coords)!=3 or any(type(i)!=int or i<0 for i in coords):
                flag('[binding] use cell=[table,row,col] with nonnegative integer indexes'); continue
            t,i,j=coords
            if not final and slide.get('from') is not None: continue
            problems=[]
            try:
                data=tables[t]; got=str(data[i][j]); row=str(data[i][0]); header=str(data[0][j])
            except IndexError:
                flag('[binding] nonexistent table cell '+str(coords)); continue
            if not all(isinstance(x,str) and x.strip() for x in [anchor,metric,group,value]):
                flag('[binding] missing group, metric, value or anchor '+str(coords)); continue
            if not r.get('matched') or next(matches(r.get('quote',''),anchor),None) is None: problems.append('anchor not supported by matched excerpt')
            if norm(group)!=norm(row) or norm(value)!=norm(got) or norm(metric)!=norm(header): problems.append('row, column or value differs from binding')
            raw_group=b.get('source_group',group); raw_metric=b.get('source_metric',metric)
            if norm(raw_metric).casefold() not in norm(r.get('quote','')).casefold(): problems.append('metric absent from quote')
            if not re.search(r'(?<![A-Za-z0-9_\-])'+re.escape(raw_group)+r'(?![A-Za-z0-9_\-])',anchor): problems.append('group not in local anchor')
            unit_context=re.sub(r'(?<![A-Za-z0-9_\-])'+re.escape(raw_group)+r'(?![A-Za-z0-9_\-])','',anchor,count=1)
            if not numbers(value) or numbers(value)!=numbers(unit_context): problems.append('anchor should isolate this reading and unit')
            if next(matches(anchor,value),None) is None: problems.append('value text differs; verify conversion or unit')
            condition=b.get('condition')
            # A separate scope excerpt can qualify a whole experiment. Another column's
            # bound reading (or a different paper) cannot supply this cell's condition.
            if condition and not any(other.get('matched') and other['source']==r['source']
                    and (other is r or not other.get('bindings'))
                    and norm(condition).casefold() in norm(other['quote']).casefold() for other in refs):
                problems.append('condition absent from this reading or its source scope')
            if tuple(coords) in covered: problems.append('duplicate binding')
            covered.add(tuple(coords))
            for msg in problems: flag('[binding] '+str(coords)+' '+msg)
            records.append({'evidence_index':ri,'cell':coords,'observed':[row,header,got],'checks':problems})
    if final or slide.get('from') is None:
        for t,tab in enumerate(tables):
            for i,row in enumerate(tab[1:],1):
                for j,v in enumerate(row[1:],1):
                    if not numbers(str(v)) or (t,i,j) in covered: continue
                    flag(f'[binding] numeric cell {t},{i},{j} needs a source binding or a documented review')
    # An explicit guard is especially useful when translating or paraphrasing a scope limit.
    for r in refs:
        for phrase in r.get('contradictions',[]):
            if phrase and norm(phrase).casefold() in norm(display).casefold(): flag('[scope] review possible contradiction: '+phrase)
    reading_checks(records,display,flag)
    return records


def reading_checks(records,display,flag):
    """Only compare named readings within one unambiguous bound column."""
    from sources import norm
    from decimal import Decimal
    from collections import defaultdict
    groups=defaultdict(dict)
    for record in records:
        if record['checks']: continue
        group,metric,value=record['observed']; table,_,col=record['cell']
        if not group.strip() or not re.fullmatch(r'[+−-]?\d+(?:\.\d+)?\s*[a-zA-Zμµ°%‰/]*',value): continue
        pairs=groups[table,col,metric]
        pairs[group]=value if group not in pairs else None
    rows=[(metric,pairs) for (_,_,metric),pairs in groups.items() if len(pairs)>1 and all(pairs.values())]
    for metric,pairs in rows:
        keys=sorted(pairs,key=len,reverse=True)
        name=r'(?<![a-zA-Z0-9_\-])('+'|'.join(map(re.escape,keys))+r')(?![a-zA-Z0-9_\-])'
        vals=sorted(set(pairs.values()),key=len,reverse=True)
        val=r'(?<![.0-9+−-])('+'|'.join(re.escape(v).replace(r'\ ',r'[ \t]*') for v in vals)+r')(?![\dA-Za-z/]|\.\d)'
        for line in display.splitlines():
            if len(rows)>1:
                named=[m for m,_ in rows if norm(m).casefold() in norm(line).casefold()]
                if named!=[metric]: continue
            for rx,reverse in [(val+r'[ \t]+(?:for|in)[ \t]+'+name,True),
                               (name+r'(?:组)?[ \t]*(?:=|:|：|为|是|was |had |recorded )[ \t]*'+val,False)]:
                for m in re.finditer(rx,line):
                    g,v=m.groups()[::-1] if reverse else m.groups()
                    if norm(v)!=norm(pairs[g]): flag(f'[prose] confirm {g} / {metric}: {v} contradicts bound cell {pairs[g]}')
            comparison=(name+r'(?:[ \t]+(?:was |is |had )?(higher|lower|greater|less|larger|smaller)'
                         r'[ \t]+(?:([a-zA-Z -]{1,36}) )?than[ \t]+|[组 ]*(高于|低于|大于|小于)[ ]*)'+name)
            for m in re.finditer(comparison,line):
                left,eng,attribute,zh,right=m.groups()
                if attribute and not re.search(r'(?<![a-z])'+re.escape(attribute)+r'(?![a-z])',metric,re.I): continue
                x,y=[re.fullmatch(r'([+-]?\d+(?:\.\d+)?)(.*)',norm(pairs[g])) for g in [left,right]]
                if not x or not y or x[2]!=y[2]: continue
                sign=1 if (eng or zh) in ('higher','greater','larger','高于','大于') else -1
                if (Decimal(x[1])-Decimal(y[1]))*sign<=0:
                    flag('[direction] compare sentence with bound rows: '+m[0])


def computed(slide,records,display,flag):
    """Optional signed changes, bound to two readings of the same quantity. No expression evaluator."""
    from decimal import Decimal,ROUND_HALF_UP,DecimalException
    from sources import norm,numbers
    verified=set(); results=[]; cells={tuple(r['cell']):r for r in records if not r['checks']}
    for calc in slide.get('calculations',[]):
        try:
            for key in ('base','test'):
                if not isinstance(calc[key],list) or len(calc[key])!=3 or any(type(i)!=int or i<0 for i in calc[key]):
                    raise ValueError('invalid calculation cell')
            a,b=(cells[tuple(calc[k])] for k in ('base','test'))
            if a['cell'][::2]!=b['cell'][::2] or a['cell']==b['cell']: raise ValueError('choose two distinct rows in the same table and column')
            def parse(row):
                m=re.fullmatch(r'([+-]?\d+(?:\.\d+)?)([a-zA-Zμ°%‰/]*)',norm(row['observed'][2]))
                if not m: raise ValueError('only scalar readings with explicit comparable units')
                return Decimal(m[1]),m[2]
            x,unit=parse(a); y,u=parse(b); method=calc['kind']; digits=calc.get('digits',1)
            if type(digits)!=int or not 0<=digits<=8 or u!=unit: raise ValueError('incompatible units or precision')
            if method=='relative' and x>0: value=100*(y-x)/x; suffix='%'; formula='100*(test-base)/base'
            elif method=='points' and u=='%': value=y-x; suffix='pp'; formula='test-base (percentage points)'
            elif method=='difference' and u not in ('%','‰'): value=y-x; suffix=u; formula='test-base'
            else: raise ValueError('invalid method, nonpositive denominator or wrong unit')
            rounded=value.quantize(Decimal(1).scaleb(-digits),rounding=ROUND_HALF_UP)
            expected=f'{rounded:f}'+suffix; reported=norm(str(calc['report']))
            allowed={expected} if expected.startswith('-') else {expected,'+'+expected}
            if reported not in allowed: raise ValueError('expected '+expected+' but got '+reported)
            tokens=numbers(display)
            matches=tokens & allowed
            if not matches: raise ValueError('computed result not found in rendered text or notes')
            verified.update(matches)
            results.append({'base':a['observed'],'test':b['observed'],'formula':formula,'digits':digits,'reported':reported,'evidence_indices':[a['evidence_index'],b['evidence_index']]})
        except (KeyError,ValueError,TypeError,DecimalException) as e: flag('[calculation] '+str(e))
    return results,verified
