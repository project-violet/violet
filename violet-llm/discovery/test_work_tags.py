"""No model weights or private data needed."""
import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import ocr_runtime
import tag_works as tagging
import work_candidates as retrieval
import work_report as report

ROLE='직업·역할'
PLACE='배경·장소'
EVENT='사건·상황'
VOCAB={'화가':([ROLE],20),'만화가':([ROLE],10),'해변':([PLACE,EVENT],100)}


def example(text, i=1, page=1):
    return dict(page=page,line=i,confidence=.97,text=text)


def demo():
    return retrieval.propose(42,[example('전만화가입니다'),example('해변으로가자',2),
                                 example('해변으로가자',3,4)],VOCAB,500)


def ids(plan):
    _,options=tagging.payload(plan)
    return {(plan['candidates'][i]['term'],cat):n for n,(i,cat) in options.items()}


class TestWorkTags(unittest.TestCase):
    def test_clipping_and_boundaries(self):
        self.assertFalse(retrieval.occurrences('해.변', VOCAB))
        word='앞'*27+'해변'+'뒤'*29
        row=example(word)
        e=retrieval.excerpt([row],0,27,'해변')
        self.assertIn('해변', e['quote'])
        self.assertLessEqual(len(e['quote']),32)
        report.evidence_check(e,'해변',{1:row})
        with self.assertRaises(ValueError):
            report.evidence_check(dict(e,page=2),'해변',{1:row})
        with self.assertRaises(ValueError):
            report.evidence_check(dict(e,quote='다른해변'),'해변',{1:row})

    def test_same_page_neighbors(self):
        lines=[example('이전',1),example('해변',2),example('다른쪽',3,2)]
        e=retrieval.excerpt(lines,1,0,'해변')
        self.assertNotIn('after',e)
        self.assertEqual(e['before'],'이전')
        report.evidence_check(e,'해변',{x['line']:x for x in lines})

    def test_dedup_support(self):
        c=next(c for c in demo()['candidates'] if c['term']=='해변')
        self.assertEqual(c['pages'],2)
        self.assertEqual(c['hits'],2)
        self.assertEqual(len(c['evidence']),1)

    def test_unknown_conflicts_and_nested(self):
        p=demo()
        k=ids(p)
        row={'work_id':42,'tags':[k['화가',ROLE],k['만화가',ROLE],k['해변',PLACE],
                                  k['해변',EVENT],k['만화가',ROLE],991],'compact':False}
        r=tagging.read_result(p,row)
        self.assertEqual([c['term'] for c in r['tags']],['만화가'])
        self.assertCountEqual(r['ignored'],['conflict','duplicate','nested','unknown'])
        with self.assertRaises(ValueError):
            tagging.read_result(p,dict(row,work_id=41))

    def test_invalid_and_empty(self):
        for bad in (None, {'anything':[]},{'tags':[True]}, {'tags':[1.5]}, {'tags':[1]*9}):
            with self.assertRaises(ValueError):
                tagging.parse_tags(bad)
        self.assertEqual(tagging.parse_tags({'tags':[]}),[])
        self.assertEqual(tagging.read_result(demo(),dict(work_id=42,tags=[],compact=False))['tags'],[])

    def test_prompt_and_cache(self):
        p=demo()
        request=json.loads(tagging.payload(p)[0])
        self.assertNotIn('42',request['messages'][1]['content'])
        self.assertTrue(request['cache_prompt'])
        self.assertEqual(ocr_runtime.server_environment(True,('tags',))['VIOLET_MTP_LITERALS'],' "tags":')
        changed=demo()
        changed['candidates'][0]['evidence'][0]['quote']='가짜'
        self.assertNotEqual(tagging.cache_path(p),tagging.cache_path(changed))

    def test_cache_only_first_supported(self):
        with TemporaryDirectory() as d:
            base=Path(d)
            plans=[dict(demo(),work_id=n) for n in range(3)]
            path=base/'plans.jsonl'
            path.write_text(''.join(json.dumps(p)+'\n' for p in plans))
            for n,p in enumerate(plans[:2]):
                tagging.cache_path(p,base).write_text(json.dumps(dict(work_id=n,tags=[1] if n else [],compact=False)))
            with patch.object(tagging,'server') as launch:
                tagging.process({},1,path,base)
                launch.assert_not_called()
            rows=list(tagging.results(1,path,base))
            self.assertEqual(len(rows),2)
            self.assertFalse(rows[0]['tags'])
            self.assertEqual(len(rows[1]['tags']),1)

    def test_work_record_roundtrip(self):
        with TemporaryDirectory() as d:
            sample=Path(d)/'work.tsv'
            sample.write_text('work_id\tpage\tline\tconfidence\tsource\ttext\n'
                              '42\t1\t1\t0.97\tdecoded\t전만화가입니다\n'
                              '42\t1\t2\t0.97\tdecoded\t해변으로가자\n'
                              '42\t4\t3\t0.97\tdecoded\t해변으로가자\n')
            p=demo()
            r=tagging.read_result(p,dict(work_id=42,tags=[ids(p)['해변',PLACE]],compact=False))
            records,empty,freq,_=report.review([r],sample,VOCAB,{'해변':27},1)
            self.assertEqual(len(records),1)
            self.assertEqual(len(empty),0)
            self.assertEqual(freq['해변',PLACE],1)
            r['tags'][0]['evidence'][0]['page']=55
            with self.assertRaises(ValueError):
                report.review([r],sample,VOCAB,{'해변':27},1)

    def test_all_exports_match(self):
        from contextlib import ExitStack, redirect_stdout
        import io
        with TemporaryDirectory() as d, ExitStack() as stack:
            temp=Path(d)
            a=demo()
            b=retrieval.propose(93,[example('놀이터가어디야')],VOCAB,500)
            c=tagging.read_result(a,dict(work_id=42,tags=[ids(a)['해변',PLACE]],compact=False))
            empty=tagging.read_result(b,dict(work_id=93,tags=[],compact=False))
            sample=temp/'sample.tsv'
            sample.write_text('work_id\tpage\tline\tconfidence\tsource\ttext\n'
                              '42\t1\t1\t0.97\tdecoded\t전만화가입니다\n'
                              '42\t1\t2\t0.97\tdecoded\t해변으로가자\n'
                              '42\t4\t3\t0.97\tdecoded\t해변으로가자\n'
                              '93\t1\t1\t0.97\tdecoded\t놀이터가어디야\n')
            for plan in (a,b):
                tagging.cache_path(plan,temp).write_text(json.dumps(dict(elapsed=0,prompt=0,cached=0,tokens=0,compact=False)))
            plans=temp/'plans.jsonl'
            plans.write_text(json.dumps(a)+'\n'+json.dumps(b)+'\n')
            check_review=report.review
            stack.enter_context(patch.multiple(report,DEST=temp,PLANS=plans,SAMPLE=sample,TARGET=1,
                verify_dictionary=lambda:({'ranked':100000,'shortlist':3},{'해변':27}),
                vocabulary=lambda path:VOCAB,results=lambda:[c,empty],
                cache_path=lambda p:tagging.cache_path(p,temp),
                review=lambda *args:check_review(*args,target=1)))
            with redirect_stdout(io.StringIO()):
                report.export()
            self.assertEqual(json.loads((temp/'by-work.json').read_text()),{'42':['해변']})
            (temp/'by-work.json').write_text('{}')
            with self.assertRaises(ValueError):
                report.verify_exports(temp)

    def test_lookup_keys_keep_source_and_sense(self):
        from search_forms import catalogue
        vocab={'데이트','데이트하러','의데이트','모험가','모험','화가','만화가','통학','통학로','화장실에서','화장실','이세계','이세계에서','세상에는'}
        lookup=catalogue(vocab,vocab)
        for term in ('모험가','만화가','화가','통학로','세상에는'):
            self.assertEqual(lookup[term][0],term)
        for term in ('데이트하러','의데이트'):
            self.assertEqual(lookup[term],('데이트','표기 정리'))
        self.assertEqual(lookup['이세계에서'][0],'이세계')
        self.assertEqual(lookup['화장실에서'][0],'화장실')

    def test_resident_model_requires_all_headroom_checks(self):
        with patch.object(ocr_runtime,'normal_pressure',return_value=True) as pressure, \
             patch.object(ocr_runtime,'missing_model_gib',return_value=3) as need:
            self.assertFalse(ocr_runtime.warm_headroom(10.8,53))
            self.assertFalse(ocr_runtime.warm_headroom(11.4,51.9))
            self.assertTrue(ocr_runtime.warm_headroom(11.4,53))
            need.return_value=float('inf')
            self.assertFalse(ocr_runtime.warm_headroom(14,54))
            need.return_value=0
            self.assertFalse(ocr_runtime.warm_headroom(10,54))
            pressure.return_value=False
            self.assertFalse(ocr_runtime.warm_headroom(15,54))

    def test_resident_model_declines_fluctuating_memory(self):
        settings=dict(ocr_runtime.fast_settings('turbo'),check_residency=True)
        with patch.object(ocr_runtime,'memory',side_effect=[(12,41,n//10) for n in range(26)]), \
             patch.object(ocr_runtime,'normal_pressure',return_value=True), \
             patch.object(ocr_runtime,'missing_model_gib',return_value=2), \
             patch.object(ocr_runtime.time,'sleep'), patch.object(ocr_runtime.subprocess,'Popen') as launch:
            with self.assertRaisesRegex(RuntimeError,'memory'):
                with ocr_runtime.server(settings,None):
                    self.fail()
            launch.assert_not_called()

    def test_review_binds_quotes_and_id(self):
        p=demo()
        selected=ids(p)
        item=tagging.read_result(p,dict(work_id=42,tags=[selected['해변',PLACE],selected['만화가',ROLE]],compact=False))
        with TemporaryDirectory() as d:
            review=Path(d)/'review.csv'
            c=item['tags'][0]
            note=dict(work_id=42,term='해변',category=PLACE,decision=EVENT,
                      evidence_hash=report.evidence_id(c),reason='원본 대사 대조')
            report.write_table(review,list(note),[dict(note,evidence_hash='invalid')])
            with self.assertRaisesRegex(ValueError,'quotes'):
                report.apply_review([item],review)
            report.write_table(review,list(note),[note])
            self.assertEqual(report.apply_review([item],review)['changed'],1)
            self.assertEqual(item['tags'][0]['category'],EVENT)
            self.assertEqual(item['tags'][1]['category'],ROLE)
