import unittest
from transfer_tags import select,strong

class TransferTests(unittest.TestCase):
    def decide(self,tag,*quotes):
        work='42'
        r=dict(work=work,tag=tag,hits=[[i,1,s,i] for i,s in enumerate(quotes)])
        r['route'],r['proof']=select(r,{work:[]})
        return r['route'],strong(r)
    def test_false_boundaries(self):
        for t,q in [('요가','그럴필요가없어'),('과자','그의마음과자신감'),('사정','가정사정이다'),('배구','선배구나')]:
            self.assertEqual(self.decide(t,q),('review',False))
    def test_negation(self):
        self.assertEqual(self.decide('약혼','약혼한사이가아니야'),('review',False))
    def test_positive(self):
        self.assertEqual(self.decide('연습','어제도연습했어'),('specific',True))
    def test_repeat(self):
        self.assertEqual(self.decide('괴도','나는진짜괴도','나는진짜괴도'),('review',False))
