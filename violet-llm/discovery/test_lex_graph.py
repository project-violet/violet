from unittest import TestCase
from lex_graph import reverse,suffix,pair
from lex_graph_score import authorize,score
from lex_graph_direction import implication
from lex_dictionary import checks

class TestGraph(TestCase):
    def test_reverse(self):
        self.assertEqual(reverse('A'),'B')
        self.assertEqual(reverse('B'),'A')
        for c in 'SVABRDU':self.assertEqual(reverse(reverse(c)),c)

    def test_manual_and_bidirectional_required(self):
        a,b='국어교사','교사'
        ok=('broader',a,b)
        self.assertTrue(authorize(a,b,'B','B','B',ok))
        self.assertTrue(authorize(b,a,'A','A','A',ok))
        for codes in ('BBA','BBB','SSS','VSS'):
            self.assertFalse(authorize(a,b,*codes,None))
        self.assertFalse(authorize(a,b,'A','A','A',ok))
        self.assertFalse(authorize(a,b,'B','A','B',ok))
        self.assertFalse(authorize(a,b,'S','S','S',ok))

    def test_spellings_separate(self):
        perm=('syn','남친','남자친구')
        self.assertFalse(authorize(*perm[1:],'V','S','S',perm))
        self.assertTrue(authorize(*perm[1:],'S','S','S',perm))
        self.assertFalse(authorize('남친','전남친','S','S','S',perm))

    def test_cycles_and_collisions(self):
        edges=[('가','broader','나'),('나','broader','가')]
        with self.assertRaises(ValueError):checks(edges,{},[])
        with self.assertRaises(ValueError):checks([],{'가':'나','나':'나'},[('가','나')])
        with self.assertRaises(ValueError):checks([],{'가':'나'},[])
        with self.assertRaises(ValueError):checks([('가','related','나'),('나','distinct','가')],{},[])

    def test_direction_metrics(self):
        row=dict(forward='A',reverse='B',both='-',ref='B',apply=[],direction=implication('1','0'),route='')
        metrics=score([row])
        self.assertEqual(metrics['forward']['hierarchy']['matched'],0)
        self.assertEqual(metrics['reverse']['hierarchy']['matched'],1)
        self.assertEqual(metrics['both']['hierarchy']['proposed'],0)
        self.assertEqual(metrics['direction']['matched'],1)
        self.assertEqual(implication('0','1'),'A')
        self.assertEqual(implication('1','1'),'-')
        self.assertEqual(implication('0','0'),'-')
        self.assertTrue(suffix('선교사','교사'))
        self.assertEqual(pair('교사','선교사'),pair('선교사','교사'))
