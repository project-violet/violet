import io, sqlite3, tempfile, unittest
from pathlib import Path
from contextlib import closing,redirect_stdout
from unittest.mock import patch
import lex_scale as scale
import lex_scale_finish as finish
import lex_scale_export as export

class ScaleTest(unittest.TestCase):
    def test_incomplete_or_bad_result(self):
        for raw in ['{"0":"T"}','{"1":"Z","0":"T"}','{"1":"V","0":"TF"}']:
            with self.assertRaises(ValueError):
                scale.decode(dict(message=dict(content=raw),finish_reason='stop'),('TVFU',2))
        self.assertEqual(scale.decode(dict(message=dict(content='{"1":"T","0":"F"}'),finish_reason='stop'),('TVFU',2)),['F','T'])

    def test_cache_order_and_content(self):
        calls=[]
        def fake(path,req):
            calls.append(req)
            return dict(choices=[dict(message=dict(content=str(req['id']%2)))])
        with tempfile.TemporaryDirectory() as d,patch.object(scale,'ROOT',Path(d)),closing(sqlite3.connect(':memory:')) as db:
            run=scale.Runner(db,fake)
            with redirect_stdout(io.StringIO()):
                for _ in range(2):
                    jobs=((dict(id=i),'bit') for i in range(33))
                    self.assertEqual(run.run('sample',jobs,33),[str(i%2) for i in range(33)])
            self.assertEqual(len(calls),33)

    def test_when_to_link(self):
        refs={('가','나'):('broader','나','가')}
        row=dict(a='가',b='나',source='suffix',cos=.9,forward='B',reverse='A',both='-',direction='A')
        self.assertEqual(export.decide_links([row],refs,{'나'},{'가'})[1],[('나','broader','가')])
        self.assertFalse(export.decide_links([row],{}, {'나'},{'가'})[1])
        self.assertFalse(export.decide_links([row],refs,set(),{'가'})[1])
        self.assertFalse(export.decide_links([dict(row,direction='B')],refs,{'나'},{'가'})[1])

    def test_spelling(self):
        class Sim:
            def batch(self,stage,items,prompt,codes):
                return ['V']*len(items)
            def run(self,stage,jobs,total):
                values=['1' if mode=='bit' else '도서관' for req,mode in jobs]
                self.assertEqual(len(values),total)
                return values
            assertEqual=self.assertEqual
        source=[('도서간',[[],[],[['도서관','jamo',True,1.0]]]),
                ('학교에서',[['학교'],[],[]])]
        p={'도서간':dict(pred='V',held=False,spelling=True),'학교에서':dict(pred='F',held=False,spelling=False)}
        with tempfile.TemporaryDirectory() as d,patch.object(scale,'ROOT',Path(d)),patch.object(finish,'ROOT',Path(d)),patch.object(finish,'iterate',return_value=source):
            scale.save('ranked.json',{})
            scale.save('retrieval.json',dict(source=scale.digest(Path(d)/'ranked.json')))
            db_path=Path(d)/'baseline.sqlite'
            with closing(sqlite3.connect(db_path)) as db:
                db.executescript("create table concept(tag text,active integer); insert into concept values('도서관',1);")
            with patch.object(finish,'BASE',db_path), redirect_stdout(io.StringIO()):
                finish.repair(Sim(),{w:[1,2,3,4,''] for w in p},p)
            result=scale.read(Path(d)/'stage4.json')
            self.assertEqual(result['도서간']['pool'],['도서관'])
            self.assertEqual(result['학교에서']['pool'],[])
            self.assertEqual(result['학교에서']['trim'],['학교'])

    def test_direction(self):
        class Sim:
            def batch(self,stage,items,prompt,codes):
                return ['A' if stage=='graph-forward' else 'B']
            def run(self,stage,jobs,total):
                return ['1' if '「소설가」'==r['messages'][1]['content'][:5] else '0' for r,k in jobs]
        row=dict(a='작가',b='소설가',source='suffix')
        with tempfile.TemporaryDirectory() as d,patch.object(scale,'ROOT',Path(d)):
            finish.judge_graph(Sim(),[row])
            self.assertEqual(row['both'],'A')
            self.assertEqual(row['direction'],'A')

    def test_schema(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(export.SCHEMA+export.EXTRA)
            for v in ['audit','candidates','additions']:db.execute('select * from '+v).fetchall()
