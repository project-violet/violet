import json
from pathlib import Path
import sqlite3
import struct
import subprocess
import tempfile
import unittest
from contextlib import closing
import zlib

from tag_catalog import embed
from tag_engine import HERE, init, insert, evidence, stream, compact
from tag_policy import Term, Line, decide, concept_id, CLUES
from tag_release import priority, find, literal_anchors
from tag_refine import strict_proof
from tag_verify import checked, verify


def decision(t, texts, edit=0):
    lines = {k:Line(k,.99,True,s) for k,s in enumerate(texts,1)}
    hits = {k:[(line.text.index(t),len(t),0,edit)] for k,line in lines.items()}
    return decide(lines,hits,[Term(t,t,'확장','literal')],{t:(10,12)})[t]


class EngineTests(unittest.TestCase):
    def test_boundary(self):
        self.assertEqual(decision('요가',['그럴필요가없다'])[0],'reject')
        self.assertEqual(decision('학교',['내일학교에갈까'])[0],'review')

    def test_negative_does_not_cancel_another_span(self):
        self.assertEqual(decision('학교',['학교가아니다'])[0],'reject')
        result=decision('학교',['학교가아니다','나는학교에다니고있다'])
        self.assertEqual(result[0],'accept')
        self.assertEqual(result[-1],[(2,2,4)])

    def test_repetition(self):
        self.assertEqual(decision('학교',['나는학교에다니고있다']*3)[5:7],(3,1))
        self.assertEqual(decision('학교',['나는학교에다니고있다']*3,1)[:2],('review','jamo'))

    def test_context(self):
        lines={1:Line(1,.99,True,'방과후'),2:Line(1,.99,True,'교실')}
        hits={k:[(0,len(l.text),CLUES.index(l.text),0)] for k,l in lines.items()}
        self.assertEqual(decide(lines,hits,[],{})['학교'][:2],('review','context'))
        self.assertNotIn('학교',decide(lines,{1:hits[1]},[],{}))

    def test_tiers(self):
        s='나는학교에다니고있다'
        self.assertTrue(priority('학교',[(1,2,4)],{'1':[1,.99,1,s]}))
        row=[1,1,2,4,.99,1,s]
        self.assertEqual(strict_proof('학교',[row],{'학교':(10,12)}),[row])
        self.assertFalse(strict_proof('학교',[row[:-1]+[s+'면좋겠다']],{'학교':(10,12)}))
        self.assertFalse(strict_proof('학교',[row],{}))

    def test_fuzzy_cannot_become_published_proof(self):
        lines={'1':[1,.99,1,'아이들이왔다'],'2':[2,.99,1,'아이돌이왔다']}
        spans=[(1,0,3),(2,0,3)]
        kept=literal_anchors(15,spans,lines,{'아이돌':15,'아이들':21})
        self.assertEqual(kept,[(2,0,3)])
        self.assertFalse(priority('아이돌',kept,lines))

    def test_resume_and_vote(self):
        with closing(sqlite3.connect(':memory:')) as db:
            terms=[Term('학교','학교','장소','literal')]
            init(db,{},terms)
            c=concept_id('학교')
            s='학교에다니고있다'
            insert(db,17,1,'x','dev',{1:Line(1,.98,True,s)},
                   {'학교':decision('학교',[s])},{'학교':c})
            init(db,{},terms)
            with self.assertRaises(ValueError):init(db,{'version':2},terms)
            proof=evidence(*db.execute('select snippets,anchors from work,decision').fetchone())
            self.assertEqual(proof[0]['match'],'학교')
            args=(17,c,'학교',proof)
            def post(path,body):
                self.assertEqual(path,'/v1/chat/completions')
                self.assertTrue(body['cache_prompt'])
                return dict(usage={},choices=[dict(finish_reason='stop',
                            message=dict(content='{"outcome":"support","anchor":1}'))])
            self.assertIsNone(verify(db,None,'v1',*args))
            self.assertEqual(verify(db,post,'v1',*args),('support',1,False))
            self.assertEqual(verify(db,None,'v1',*args),('support',1,True))
            self.assertIsNone(verify(db,None,'v2',*args))
            self.assertEqual(db.execute('select count(*) from vote').fetchone()[0],1)

    def test_invalid_anchor(self):
        for anchor in (0,2,True,'1',None):
            self.assertEqual(checked(dict(outcome='support',anchor=anchor),1),('unknown',0))
        self.assertEqual(checked(dict(outcome='unknown',anchor=1),1),('unknown',0))

    def test_escaping(self):
        x=['</script><img src=x>&']
        self.assertNotIn('<',embed(x))
        self.assertEqual(json.loads(embed(x)),x)

    def test_lookup(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript("""
              create table form(word,concept,kind);
              create table tag(work,concept,priority,importance,strength,reason,proof);
              create table concept(id,name);
              insert into concept values (1,'교복'),(2,'학교');
              insert into form values ('교복',1,'base'),('교복을',1,'alias'),('학교',2,'base');
            """)
            blob=zlib.compress(b'[]')
            db.executemany('insert into tag values (?,?,?,30,85,"test",?)',
                           [(7,1,1,blob),(7,2,0,blob),(8,1,1,blob)])
            self.assertEqual(find(db,['학교','교복']),[])
            self.assertEqual([r['work'] for r in find(db,['학교','교복을'],broad=True)],[7,7])
            self.assertEqual(len(find(db,['교복','교복을'])),2)
            self.assertEqual(find(db,['미등록']),[])

    def test_fscm(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)
            cmd=[p/'scan',p/'data',p/'terms',p/'confusion',p/'ids','include']
            subprocess.run(['rustc','--edition','2021',HERE/'tag_scan.rs','-o',cmd[0]],check=True)
            (p/'terms').write_text('학교\t0\n')
            (p/'confusion').write_text('')
            (p/'ids').write_text('1\n2\n')
            records,buf=bytearray(),bytearray()
            for w,page,s,raw in [(1,2,'학교에간다',1),(2,0,'문장',1),(1,0,'gkrry',0),(3,0,'학교',1)]:
                data=s.encode()
                records.extend(struct.pack('<IIQIQIf16x',w,page,len(buf),len(data),
                                           len(buf),len(data)*raw,.99))
                buf.extend(data)
            (p/'data').write_bytes(struct.pack('<8sI4xQQ',b'FSCMMSG1',1,4,len(buf))+records+buf)
            first,second=list(stream(cmd))
            self.assertEqual(first[:2],(1,2))
            self.assertEqual(first[3][1].text,'학교')
            self.assertFalse(first[3][1].raw)
            self.assertEqual(first[3][2].page,3)
            self.assertEqual(second[4],{})
            self.assertEqual(first[4][2][0],(0,2,0,0))
