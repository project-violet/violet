from unittest import TestCase

from lex_stage3 import single
from lex_stage3_score import accepts, route, select, measure, BASE, improved, eligible


def example(base='T', one='T', margin=2, ref='T', group='dev'):
    return dict(base=base, one=one, margin=margin, ref=ref, group=group)


class Stage3Tests(TestCase):
    def test_boundaries(self):
        self.assertTrue(accepts(example('U'), ('union', 2)))
        self.assertFalse(accepts(example('U'), ('union', 3)))
        self.assertFalse(accepts(example('U'), ('intersection', 2)))
        self.assertTrue(accepts(example('T','F',-2), ('base',-2)))
        self.assertFalse(accepts(dict(base='F',one='V'), ('union',-4)))

    def test_no_reference_access(self):
        req=single('보건실',True)
        self.assertEqual(req['messages'][1]['content'],'표현 «보건실»')
        self.assertEqual(req['max_tokens'],1)
        self.assertEqual(req['grammar'],'root ::= [01]')
        self.assertTrue(req['cache_prompt'])
        self.assertEqual(route(dict(base='V',one='T',margin=1),('one',2)),
                         dict(pred='V',held=True,spelling=True))
        self.assertTrue(route(dict(base='T',one='V'),BASE)['spelling'])
        self.assertEqual(route(dict(base='F',one='F'),BASE)['pred'],'F')
        with self.assertRaises(ValueError):
            select([example(group='confirm')])

    def test_retention_not_offset_by_new_hits(self):
        rows=[example()]*8+[example('T','F')]*2+[example('U')]*3
        result=measure(rows,('one',None))
        self.assertEqual((result['matched'],result['kept'],result['gained']),(11,8,3))
        self.assertFalse(eligible(result))
        self.assertTrue(eligible(measure(rows+[example()]*10,('one',None))))
        self.assertFalse(improved(measure(rows,BASE),result))

    def test_dev_only(self):
        dev=[example()]*10+[example(margin=-5,ref='U')]*8
        rule,grid=select(dev)
        self.assertEqual(len(grid),40)
        self.assertEqual(rule,('base',-4))
        self.assertTrue(improved(measure(dev,BASE),measure(dev,rule)))
        self.assertEqual(select([example()])[0],BASE)

    def test_empty_reference(self):
        m=measure([example('V','V',ref='V')],BASE)
        for k in ('precision','recall','retention'):
            self.assertIsNone(m[k])
        self.assertFalse(improved(m,m))

    def test_strong_veto_only(self):
        from lex_stage3 import refine
        for initial in 'VFU':
            self.assertEqual(refine(dict(base=initial))['pred'],initial)
        self.assertEqual(refine(dict(base='T',margin=-5))['pred'],'T')
        self.assertEqual(refine(dict(base='T',margin=-5.01)),
                         dict(pred='U',held=True,spelling=False))

    def test_unlabelled_candidates_and_cached_run(self):
        import json
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from lex_stage3 import infer
        candidates=['기숙사생','는남자친구','학꾜','학교에서','학교에서']
        def respond(_,req):
            if 'response_format' in req:
                result=json.dumps(dict(enumerate('TTVF')))
                ch=dict(message=dict(content=result),finish_reason='stop')
            else:
                self.assertEqual(req['grammar'],'root ::= [01]')
                first='기숙사생' in req['messages'][1]['content']
                values=[dict(token='1',logprob=-1 if first else -7),dict(token='0',logprob=0)]
                ch=dict(message=dict(content='0'),logprobs=dict(content=[dict(top_logprobs=values)]))
            return dict(choices=[ch],usage=dict(prompt_tokens=10))
        with TemporaryDirectory() as path,patch('lex_stage3.mapped_server') as server:
            post=server.return_value.__enter__.return_value
            post.side_effect=respond
            out=infer(candidates,path)
            self.assertEqual([x['pred'] for x in out.values()],list('TUVF'))
            self.assertEqual(infer(candidates,path),out)
            self.assertEqual(post.call_count,3)
            server.assert_called_once()
            self.assertEqual(server.call_args.kwargs['checkpoints'],4)
            server.return_value.__exit__.assert_called_once()
