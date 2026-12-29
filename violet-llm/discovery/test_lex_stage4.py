from unittest import TestCase
from lex_stage4 import edit, ask, candidates, OPEN, PICK
from lex_stage4_score import propose, compare, compound_map


class SpellTests(TestCase):
    def test_jamo_and_short_words(self):
        for w,t,kind in [('불꼬놀이','불꽃놀이','final'),('학꾜','학교','short'),
                         ('소급친구','소꿉친구','syllable'),('캐리터','캐릭터','jamo'),
                         ('스마폰','스마트폰','missing'),('점심먹시간','점심시간','extra')]:
            self.assertEqual(edit(w,t)[0],kind)
        for w,t in [('학교에서','학교'),('사람','사람들'),('학생','학생'),('가','나'),('abc','abd')]:
            self.assertIsNone(edit(w,t))

    def test_order_independent_retrieval(self):
        names={'학교','꽃집','고집','겨드랑이','스마트폰','계약서'}
        lex=names,names,{'캐릭터'},{'고집':10},{}
        rows=candidates({'학꾜','꼬집','거드랑이','캐리터','학교에서','스마폰','계게약서'},lex)
        self.assertEqual(rows['꼬집']['options'][0]['target'],'꽃집')
        self.assertEqual(rows['학교에서']['trim'],['학교'])
        self.assertEqual(rows['학교에서']['options'],[])
        self.assertFalse(rows['캐리터']['options'][0]['registered'])
        self.assertEqual(rows['스마폰']['options'][0]['target'],'스마트폰')
        self.assertEqual(rows['계게약서']['options'][0]['target'],'계약서')
        self.assertEqual(rows['학꾜']['options'][0]['target'],'학교')

    def test_conflict_does_not_become_alias(self):
        base=dict(stage3='T',spelling=False,held=False,known=False,works=2,trim=[],
                  options=[dict(target='꽃집',method='final',registered=True)])
        result=propose('꼬집',base,dict(pick='고집',choices=['고집','꽃집'],verify='1'),{},[],{}, {})
        self.assertEqual(result['status'],'conflict')
        self.assertEqual(result['suggestion'],'')
        self.assertIn('꽃집',result['pool'])
        self.assertEqual(result['word'],'꼬집')
        self.assertIn('두 글자',result['flags'])
        self.assertIn('태그 유지',result['flags'])

    def test_compound(self):
        rows={'는소급친구':dict(stage3='F',options=[dict(target='는소꿉친구',method='syllable',works=90)])}
        self.assertEqual(compound_map(rows,{'소꿉친구'}),{'는소급친구':['소꿉친구']})
        rows['는소급친구']['stage3']='T'
        self.assertFalse(compound_map(rows,{'소꿉친구'}))

    def test_request_isolation(self):
        req=ask(OPEN,'학꾜','[가-힣]{2,9}',18)
        self.assertNotIn('top_logprobs',req)
        self.assertEqual(req['messages'][1]['content'],'학꾜')
        self.assertTrue(ask(PICK,'원문','[0AB]')['logprobs'])

    def test_trim_not_counted(self):
        with self.assertRaises(AssertionError):
            compare([dict(word='학교에서',target='학교')])
