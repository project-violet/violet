"""Offline regression tests for the fixed 1,000-work pass."""
from collections import Counter
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import full_works as job
import full_report as report
from tag_works import parse_tags, payload
from work_candidates import propose
from work_report import review, verify_exports, write_report
from test_work_tags import example, ROLE, PLACE


def fixture(n):
    vocab={'가'+chr(0xb098+i):([ROLE,PLACE] if i%3==0 else [ROLE],10) for i in range(n)}
    lines=[example(word,i+1,i+1) for i,word in enumerate(vocab)]
    return propose(1,lines,vocab,500,limit=None),vocab,lines


def select_all(body):
    request=json.loads(body)
    rows=request['messages'][1]['content'].splitlines()
    return dict(tags=[int(r.split(' ')[0]) for r in rows],prompt=0,cached=0,tokens=0,elapsed=0)


class TestAllCandidates(unittest.TestCase):
    def test_request_limits(self):
        p,_,_=fixture(23)
        body,options=payload(p,uncapped=True)
        request=json.loads(body)
        self.assertNotIn('최대 8',request['messages'][0]['content'])
        self.assertNotIn('maxItems',request['response_format']['json_schema']['schema']['properties']['tags'])
        self.assertEqual(len(parse_tags({'tags':list(options)},uncapped=True)),len(options))
        with self.assertRaises(ValueError):
            parse_tags({'tags':list(options)})
        for bad in ([1.5],[True],['1'],None):
            with self.assertRaises(ValueError):
                parse_tags({'tags':bad},uncapped=True)

    def test_full_join_and_resume(self):
        p,vocab,lines=fixture(273)
        self.assertEqual(len(propose(1,lines,vocab,500)['candidates']),16)
        with tempfile.TemporaryDirectory() as folder:
            stats=Counter()
            result=job.score(p,select_all,stats,Path(folder))
            self.assertEqual(len(result['tags']),273)
            self.assertEqual({c['category'] for c in result['tags']},{ROLE})
            self.assertGreater(result['batches'],1)
            self.assertEqual(stats['candidates'],273)
            self.assertEqual(result,job.score(p,None,Counter(),Path(folder)))
            p['candidates'][-1]['evidence'][0]['quote']='changed'
            with self.assertRaisesRegex(ValueError,'Missing decision'):
                job.score(p,None,Counter(),Path(folder))

    def test_split_on_truncation_and_unknown(self):
        p,_,_=fixture(47)
        def split(body):
            n=len(select_all(body)['tags'])
            if n>10:
                return dict(split='length')
            if n>4:
                return dict(tags=[999])
            return select_all(body)
        with tempfile.TemporaryDirectory() as folder:
            stats=Counter()
            result=job.score(p,split,stats,Path(folder))
            self.assertEqual(len(result['tags']),47)
            self.assertEqual(stats['candidates'],47)
            self.assertGreater(stats['splits'],0)
            self.assertEqual(result,job.score(p,None,Counter(),Path(folder)))

    def test_repeated_category_splits_into_valid_singletons(self):
        p,_,_=fixture(2)
        p['candidates'].sort(key=lambda c:-len(c['categories']))
        def answer(body):
            request=json.loads(body)
            tags=request['response_format']['json_schema']['schema']['properties']['tags']
            row=select_all(body)
            if 'enum' not in tags:
                return dict(row,tags=[1,2])
            self.assertIn(tags['enum'],([[],[1],[2]],[[],[1]]))
            return dict(row,tags=tags['enum'][-1])
        with tempfile.TemporaryDirectory() as folder:
            stats=Counter()
            r=job.score(p,answer,stats,Path(folder))
            self.assertEqual(stats['splits'],1)
            self.assertEqual([c['category'] for c in r['tags']],[PLACE,ROLE])
            self.assertEqual(r,job.score(p,None,Counter(),Path(folder)))

    def test_dedup_across_requests(self):
        p,_,_=fixture(2)
        p['candidates'][0]['term']='화가'
        p['candidates'][1]['term']='만화가'
        for c in p['candidates']:
            c['evidence'][0]['quote']='만화가'
        with tempfile.TemporaryDirectory() as folder, patch.object(job,'ranges',return_value=[(0,1),(1,2)]):
            result=job.score(p,select_all,Counter(),Path(folder))
            self.assertEqual([c['term'] for c in result['tags']],['만화가'])
            self.assertEqual(result['ignored'],['nested'])

    def test_report_includes_zero_and_preserves_ids(self):
        p,vocab,lines=fixture(35)
        ranks={t:i+1 for i,t in enumerate(vocab)}
        with tempfile.TemporaryDirectory() as folder:
            dest=Path(folder)
            sample=dest/'sample.tsv'
            sample.write_text('work_id\tpage\tline\tconfidence\tsource\ttext\n'+''.join(
                f"{work}\t{l['page']}\t{l['line']}\t0.97\tdecoded\t{l['text']}{work}\n"
                for work in (1,2,3) for l in lines))
            p2=dict(p,work_id=3)
            def empty(body):
                return dict(select_all(body),tags=[])
            rows=[job.score(p,select_all,Counter(),dest),job.score(p2,empty,Counter(),dest)]
            previous={k:dict(proposed=16,tags=rows[0]['tags'][:4]) for k in (1,3)}
            _,_,counts,ignored=review(rows,sample,vocab,ranks,fixed_ids=previous)
            raw={r['work_id']:report.labels(r) for r in rows}
            old=dest/'old'
            old.mkdir()
            (old/'summary.json').write_text(json.dumps(dict(assignments=8,model_assignments=8,
                unique_tags=4,search_terms=4,mean=4,median=4)))
            plans=dest/'plans.jsonl'
            plans.write_text(json.dumps(p)+'\n'+json.dumps(p2)+'\n')
            with patch.multiple(report,DEST=dest,PLANS=plans,OLD=old,cohort=lambda:previous),redirect_stdout(io.StringIO()):
                write_report(dest,dict(ranked=35,shortlist=35),ranks,vocab,rows,rows,[],counts,ignored,
                             dict(candidates=70),compare=lambda rr:report.compare(rr,previous,raw))
                report.validate(dest)
            self.assertEqual(json.loads((dest/'by-work.json').read_text())['3'],[])
            s=json.loads((dest/'summary.json').read_text())
            self.assertEqual(s['comparison']['new_from_tail'],19)
            self.assertEqual(s['mean'],17.5)
            self.assertEqual(s['assigned'],1)
            self.assertEqual(s['withheld'],1)


if __name__=='__main__':
    unittest.main()
