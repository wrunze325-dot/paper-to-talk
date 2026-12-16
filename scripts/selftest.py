import sys,copy,unittest,json,os,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from sources import load,sha,evidence,extract
from alignment import labels,scope_check
from contract import check_contract

class Consistency(unittest.TestCase):
    def setUp(self):
        f=ROOT/'references'/'fixture.txt'; self.db={'S1':{'pages':{'1':extract(f)[0].splitlines()},'file':str(f),'sha256':sha(f)}}
        self.plan=load(ROOT/'references'/'example.json'); self.s=self.plan['slides'][0]; self.b=self.s['blocks']; self.e=self.s['evidence']
    def flags(self): return evidence(self.plan,self.db)[1]
    def detects(self,word): self.assertTrue(any(word in x for x in self.flags()),self.flags())
    def test_clean(self): self.assertEqual(self.flags(),[])
    def test_unit(self): self.b[2]['table'][2][1]='18 s'; self.detects('18s')
    def test_number(self): self.b[1]['text']=self.b[1]['text'].replace('24 ms','42 ms'); self.detects('42ms')
    def test_wrong_page(self): self.e[0]['page']=2; self.detects('not found')
    def test_swapped(self):
        tab=self.b[2]['table']; tab[1][1],tab[2][1]=tab[2][1],tab[1][1]; self.detects('[binding]')
    def test_wrong_anchor(self): self.e[0]['bindings'][0]['anchor']='18 ms for B'; self.detects('[binding]')
    def test_missing_binding(self): self.e[0]['bindings']=[]; self.detects('needs a source binding')
    def test_wrong_metric(self): self.b[2]['table'][0][1]='Mean latency'; self.detects('[binding]')
    def test_wrong_condition(self): self.e[0]['bindings'][1]['condition']='cold starts'; self.detects('condition absent')
    def test_wrong_table(self):
        self.e[0]['locator']='Results, Table Z'; self.b[3]['text']=self.b[3]['text'].replace('Table A','Table Z'); self.detects('[locator]')
    def test_display_only(self): self.b[3]['text']='See Fig. 2(b)'; self.detects('[locator]')
    def test_panel(self): self.assertEqual(labels('图 2（b）'),labels('Fig. 2b')); self.assertNotEqual(labels('Figure 2(b)'),labels('Figure 2(c)'))
    def test_scope(self): self.s['notes']='Cold starts were also tested.'; self.detects('[scope]')
    def test_negation(self): self.s['notes']='An interval was reported.'; self.detects('[scope]')
    def test_chinese(self):
        flags=[]; scope_check('仅对热启动进行测量。','冷启动也进行了测试。',flags.append); self.assertTrue(flags)
    def test_contract(self):
        case={'case_id':'demo','output_contract':{'type':'object','required':['case_id','data'],'properties':{'case_id':{'type':'string'},'optional_field':{'type':'integer'},'data':{'type':'array','minItems':1,'items':{'type':'object','required':['n'],'properties':{'n':{'type':'integer','minimum':1}}}}},'additionalProperties':False}}
        for data,ok in [([{'n':1}],True),([],False),([{'n':True}],False),([{'n':0}],False),([{}],False)]:
            errors,pending=check_contract(case,{'case_id':'demo','data':data},ROOT); self.assertEqual(not errors,ok,(errors,pending))
    def test_paths(self):
        case={'case_id':'demo','output_contract':['case_id','deck_path']}
        for bad in ('missing.pptx','../outside.pptx'):
            self.assertTrue(check_contract(case,{'case_id':'demo','deck_path':bad},ROOT)[0])
    def test_fields(self):
        case={'case_id':'demo','output_contract':{'fields':[{'name':'status','enum':['done','partial']},{'key':'note','required':False}]}}
        self.assertFalse(check_contract(case,{'case_id':'demo','status':'done'},ROOT)[0]); self.assertTrue(check_contract(case,{'case_id':'demo','status':'fake'},ROOT)[0])

    def test_result_page_order(self):
        from contract import check_deck_result
        def check(rows): return check_deck_result({'slides':rows},[{},{}],ROOT,None,None,[])[0]
        for bad in ([],[999],[1,999],[1,1],[2,1],[1,True],[1,2,3],[{'slide':1},{'slide_no':1}]): self.assertTrue(check(bad),bad)
        for good in ([1,2],['1','2'],[{'slide':1},{'slide_number':2}]): self.assertFalse(check(good),good)
    def test_paper_pages_are_not_slide_ids(self):
        from contract import check_deck_result
        data={'sources':[{'page':999}],'evidence':{'slides':[999]},'deck':{'slides':[1,2]}}
        self.assertEqual(check_deck_result(data,[{},{}],ROOT,None,None,[]),([],[]))
    def test_nested_result(self):
        from contract import check_deck_result
        data={'main_result':{'presentation':{'slide_count':2,'slides':[{'page':1,'notes':'new','seconds':10}]}}}
        err,flags=check_deck_result(data,[{'notes':'old','seconds':20}],ROOT,None,None,[])
        self.assertEqual(len(err),2); self.assertTrue(flags)
    def test_unrecognized_list_format(self):
        from contract import check_deck_result
        err,flags=check_deck_result({'slides':[{'title':'Example'}]},[{}],ROOT,None,None,[])
        self.assertFalse(err); self.assertTrue(flags)


    def test_prose_swap(self):
        self.b[1]['text']='18 ms for A and 24 ms for B.'; self.detects('[prose]')
    def test_prose_claim(self):
        self.s['claim']='A was lower than B'; self.detects('[direction]')
    def test_correct_comparison(self):
        self.s['notes']='A was higher than B. Compare only warm starts.'; self.assertEqual(self.flags(),[])
    def test_direction_chinese(self):
        self.s['notes']='A组低于B。'; self.detects('[direction]')
    def test_line_selection(self):
        self.e[0]={'at':'S1:1:2','locator':'Table A','supports':'Median latency','bindings':self.e[0]['bindings']}
        self.db['S1']['pages']['1'].append(self.db['S1']['pages']['1'][1]); self.e[0]['at']='S1:1:4'
        result,flags=evidence(self.plan,self.db); self.assertEqual(flags,[]);self.assertEqual(result[0]['evidence'][0]['lines'],[4,4])
    def test_line_conflict(self):
        for at in ('S9:1:1','S1:1:99','S1:1:3-2','S1:1:3','S1:0:1'):
            self.e[0]['at']=at
            with self.assertRaises(ValueError): self.flags()
    def test_relative(self):
        self.s['calculations']=[{'kind':'relative','base':[0,1,1],'test':[0,2,1],'digits':0,'report':'-25%'}]
        self.s['notes']='Relative change from A to B was −25% (computed from medians).'; self.assertEqual(self.flags(),[])
        self.s['calculations'][0]['report']='25%';self.detects('[calculation]')
    def test_units_and_denominator(self):
        from alignment import computed
        data=[{'cell':[0,i,1],'observed':[group,'Rate',v],'checks':[],'evidence_index':0} for i,(group,v) in enumerate([('X','20%'),('Y','25%')],1)]
        calc={'base':[0,1,1],'test':[0,2,1],'digits':0}
        for kind,v,valid in [('points','5 pp',True),('relative','25%',True),('points','25%',False),('relative','5 pp',False),('difference','5%',False)]:
            flags=[]; rec,_=computed({'calculations':[dict(calc,kind=kind,report=v)]},data,'Change: '+v,flags.append); self.assertEqual(bool(rec),valid,(kind,v,flags))
        data[0]['observed'][2]='0%';flags=[];computed({'calculations':[dict(calc,kind='relative',report='25%')]},data,'25%',flags.append);self.assertTrue(flags)
    def test_unknown_cell(self):
        self.s['calculations']=[{'base':[0,9,1],'test':[0,2,1],'report':'8%','kind':'relative'}];self.detects('[calculation]')
    def test_crop_integrity(self):
        import struct,zlib
        from sources import save
        from talk import map_crop
        with tempfile.TemporaryDirectory() as td:
            def chunk(tag,data):
                return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))
            png=Path(td)/'source.png'
            png.write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',90,30,8,0,0,0,0))+
                            chunk(b'IDAT',zlib.compress(bytes(91*30)))+chunk(b'IEND',b''))
            meta=png.with_suffix('.crop.json')
            receipt={'sha256':'test','page':2,'box_px':[5,8,90,30],'dpi':180,'png_sha256':sha(png)}
            def run(data):
                flags=[];save(meta,data);map_crop({'image':str(png),'ref':1},[{'sha256':'test','page':2,'source':'S1','locator':'Equation'}],flags.append);return flags
            self.assertFalse(run(receipt))
            for key,val in [('page',3),('png_sha256','wrong'),('sha256','wrong'),('box_px',[0,0,900,30])]: self.assertTrue(run({**receipt,key:val}))
            png.write_bytes(bytes(16)+struct.pack('>II',90,30))
            self.assertTrue(run({**receipt,'png_sha256':sha(png)}))
    def test_full_source_routes(self):
        from talk import talk
        with tempfile.TemporaryDirectory() as td:
            links,flags=evidence(self.plan,self.db);links[0]['visible_text']='Warm starts'; self.plan['required_roles']=['scope']
            talk(self.plan,links,{**self.db,'S2':{'file':'extra.txt'}},Path(td),flags)
            self.assertTrue(any('scope' in a for a in flags));self.assertTrue(any('S2' in a for a in flags))
    def test_repeated_script(self):
        from talk import talk
        with tempfile.TemporaryDirectory() as td:
            self.plan['slides'].append(copy.deepcopy(self.s)); links,flags=evidence(self.plan,self.db)
            for x in links: x['visible_text']='Short title'
            talk(self.plan,links,self.db,Path(td),flags);self.assertTrue(any('duplicate slide' in f for f in flags))

if __name__=='__main__': unittest.main(verbosity=2)
