"""No model or private inputs required."""
from collections import Counter
import json
from pathlib import Path
import tempfile
import unittest

import reconcile as job
import merge_report as report
from test_work_tags import ROLE, PLACE, example


def item(term='배달부',kind='old'):
    return dict(term=term,categories=[ROLE,PLACE],origin=kind,
                evidence=[dict(line=1,page=1,quote='신문'+term,start=0,confidence=.97)],
                rank=1,old=ROLE if kind=='old' else None,full=PLACE if kind=='new' else None)


def request(body):
    req=json.loads(body)
    terms=req['response_format']['json_schema']['schema']['required']
    return dict(votes={t:2 for t in terms},prompt=1,cached=0,tokens=3,elapsed=.1)


class TestReconciliation(unittest.TestCase):
    def test_one_vote_per_term_no_old_choices_visible(self):
        x=item()
        y=dict(item('사장'),categories=[ROLE])
        original=job.payload([x,y])
        self.assertEqual(original,job.payload([dict(x,origin='new',old=None,full=PLACE),y]))
        job.validate([x,y],{'배달부':2,'사장':5})
        for bad in ({},{'배달부':1},{'배달부':True,'사장':1},{'배달부':1,'사장':2},
                    {'배달부':2,'사장':5,'기타':0}):
            with self.assertRaises(ValueError):
                job.validate([x,y],bad)
        with self.assertRaises(ValueError):
            job.unique([('배달부',1),('배달부',0)])

    def test_states(self):
        for a,b,r,kind in [(None,None,2,'neither'),(ROLE,None,3,'old'),(None,PLACE,4,'new'),
                           (None,PLACE,17,'unseen'),(ROLE,ROLE,5,'agreed'),(ROLE,PLACE,6,'category')]:
            self.assertEqual(job.origin(a,b,r,16),kind)

    def test_split_resume_and_reordered_categories(self):
        p=dict(work_id=5,items=[item(),item('화가','category')]+[item('표현'+str(i),'new') for i in range(47)])
        def short(body):
            r=request(body)
            return dict(split='length') if len(r['votes'])>4 else r
        with tempfile.TemporaryDirectory() as d:
            stats=Counter()
            rows=job.score(p,short,stats,Path(d))
            self.assertEqual(len(rows),49)
            self.assertEqual(stats['candidates'],49)
            self.assertTrue(all(r['choice']==PLACE for r in rows))
            self.assertGreater(stats['splits'],0)
            self.assertEqual(rows,job.score(p,None,Counter(),Path(d)))
            p['items'][0]['categories'].reverse()
            with self.assertRaisesRegex(ValueError,'Missing vote'):
                job.score(p,None,Counter(),Path(d))

    def test_context_across_pages(self):
        e=item()['evidence'][0]
        lines=[example('다른쪽',0,1),example('신문배달부',1,2),example('여보세요',2,2)]
        x=job.extend('배달부',dict(e,page=2),lines,{1:1},True)
        self.assertNotIn('before',x)
        self.assertEqual(x['after'],'여보세요')
        report.evidence_check(x,'배달부',{l['line']:l for l in lines})

    def test_old_preserved_new_pending_hidden_and_category_resolved(self):
        terms=['첫째','둘째','셋째','넷째','다섯째','여섯째']
        def source(keys):
            return dict(proposed=4,tags=[dict(term=terms[i],category=cat) for i,cat in keys])
        a=source([(0,ROLE),(1,ROLE),(2,ROLE)])
        b=source([(0,ROLE),(2,PLACE),(3,ROLE),(4,ROLE)])
        p=dict(work_id=7,matched=6,lines=8,pages=2,candidates=[item(t) for t in terms])
        votes={}
        for i,kind,code in ((1,'old',0),(2,'category',2),(3,'new',3),(4,'unseen',1)):
            t=terms[i]
            votes[t]=dict(item(t,kind),old=job.labels(a).get(t),full=job.labels(b).get(t),
                          code=code,choice={1:ROLE,2:PLACE}.get(code))
        row,log=report.merge_one(p,a,b,votes)
        self.assertEqual(job.labels(row),{'첫째':ROLE,'둘째':ROLE,'셋째':PLACE,'다섯째':ROLE})
        self.assertEqual([c['term'] for c in row['tags'] if c['pending']],['둘째'])
        self.assertEqual([r['term'] for r in row['held']],['넷째'])
        self.assertEqual(len(log),5)
        with self.assertRaisesRegex(ValueError,'review set'):
            report.merge_one(p,a,b,{})
        with self.assertRaisesRegex(ValueError,'review set'):
            report.merge_one(p,a,b,dict(votes,첫째=votes['둘째']))

    def test_no_disputes_no_request(self):
        self.assertEqual(job.score(dict(work_id=1,items=[]),None,Counter()),[])
        self.assertEqual(report.decide(ROLE,ROLE,None),(ROLE,False))
        self.assertEqual(report.decide(ROLE,PLACE,dict(old=ROLE,full=PLACE,choice=None)),(ROLE,True))

    def test_context_note_binds_original_and_retains_vote(self):
        lines=[example('신문배달부',1,1),example('배달부님',2,2)]
        term='배달부'
        v=dict(item(term),code=1,choice=ROLE)
        notes={(7,term):dict(status='유보',note='표본 검토',source_hash='different')}
        with self.assertRaises(ValueError):
            report.annotate(7,lines,{term:v},notes)
        notes[7,term]['source_hash']=report.sha256(json.dumps(lines,sort_keys=True).encode()).hexdigest()
        report.annotate(7,lines,{term:v},notes)
        self.assertEqual(v['all_pages'],[1,2])
        self.assertEqual(v['choice'],ROLE)
        self.assertEqual(report.decide(ROLE,None,v),(ROLE,True))


if __name__=='__main__':
    unittest.main()
