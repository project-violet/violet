from unittest import TestCase
from lex_prepare import choose,compact
from lex_score import decision,score
from lex_store import index
from lex_judge import body,CLASSIFY

class TestLexTrial(TestCase):
    def test_rank(self):
        rows=[dict(rank=i,noun=n,near=near) for i,n,near in
              [(10,False,[]),(12,False,['x']),(20,True,[])]]
        self.assertEqual(choose(rows,'A',1)[0]['rank'],20)
        self.assertEqual(choose(rows,'B',1)[0]['rank'],10)
        self.assertEqual([r['rank'] for r in choose(rows,'C',3)],[20,12,10])
        self.assertEqual(len(rows),3)

    def test_one_shared_label(self):
        rows=[dict(pred=x,ref=y,base='',noun=False) for x,y in [('T','T'),('T','U'),('F','T'),('V','V')]]
        res=score(rows)
        self.assertEqual((res['agreed'],res['direct'],res['unmatched'],res['non_noun']),(1,2,1,1))
        self.assertEqual(res['held'],0)
        req=body(CLASSIFY,'TVFU',['학교','학교에서'])
        self.assertEqual(req['messages'][-1]['content'],'0 학교\n1 학교에서')
        self.assertEqual(len(req['response_format']['json_schema']['schema']['required']),2)

    def test_frozen_decision(self):
        def eval_diff(a,b):
            return decision({key:{'B':{'agreed':20},'C':{'agreed':20+diff}}
                             for key,diff in [('dev',a),('fresh',b)]})
        self.assertEqual(eval_diff(3,4),'hold')
        self.assertEqual(eval_diff(-2,8),'hold')
        self.assertEqual(eval_diff(2,5),'C')
        self.assertEqual(eval_diff(-1,-5),'B')

    def test_review_before_merge(self):
        base={'교사':('교사','base'),'학교':('학교','base'),'학고':('학교','spelling')}
        rows={w:dict(pred=a,ref=b,probe='') for w,a,b in
             [('보건소','T','T'),('보관소','T','U'),('학꾜','V','V')]}
        pairs=[dict(pred='S',links=[['보관소','보건소','vector']])]
        m,_,suggestions=index(rows,pairs,base,{},[],[['오타','학꾜','학교']])
        self.assertEqual(m['보건소'],'보건소')
        self.assertEqual(m['학꾜'],'학교')
        self.assertNotIn('학고',m)
        self.assertNotIn('보관소',m)
        self.assertEqual(suggestions[0][-1],'검토')
        with self.assertRaises(ValueError):
            index(rows,pairs,base,{},[('보관소','distinct','보건소')],[['동의어','보관소','보건소']])

class RuntimeTests(TestCase):
    def test_server_is_scoped_to_preexisting_model(self):
        import lex_runtime as rt
        from unittest.mock import patch,MagicMock
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as path, patch.object(rt,'LOCAL_MODEL',MagicMock()), \
                patch.object(rt,'OPENER'),patch.object(rt,'socket'), \
                patch.object(rt,'subprocess') as sp,patch.object(rt,'stop') as stop:
            rt.socket.socket.return_value.__enter__.return_value.getsockname.return_value=('127.0.0.1',40401)
            sp.Popen.return_value.poll.return_value=None
            with self.assertRaisesRegex(RuntimeError,'stop test'):
                with rt.mapped_server(Path(path)):
                    raise RuntimeError('stop test')
            cmd=sp.Popen.call_args.args[0]
            self.assertIn('Qwen4-35B-A3B-',cmd[cmd.index('-m')+1])
            self.assertEqual(cmd[cmd.index('--host')+1],'127.0.0.1')
            stop.assert_called_once_with(sp.Popen.return_value)
