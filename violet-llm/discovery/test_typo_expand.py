import unittest
from collections import defaultdict
from typo_expand import search,index
from typo_sentences import marked
from expand_review import pick

class ExpandTests(unittest.TestCase):
    def test_edits(self):
        targets={'침대','스마트폰','계약서','동급생','반바지'}
        learned=defaultdict(list,{(2,0):[4],(2,21):[4]})
        idx=index(targets,learned)
        for orig,correct,route in [('침데','침대','short'),('스마폰','스마트폰','missing'),
                 ('계게약서','계약서','inserted'),('됐급생','동급생','multi')]:
            self.assertIn((correct,route),list(search(orig,targets,idx)))
        for t in targets:self.assertNotIn(t,[term for term,_ in search(t,targets,idx)])

    def test_mask(self):
        r=dict(start=2,text='내가침데에',word='침데',tag='침대')
        self.assertEqual(marked(r),'내가〈침데〉에')
        self.assertNotIn(r['tag'],marked(r))

    def test_pairs(self):
        a=dict(work_id=1,tag='주택',gain=10)
        b=dict(a,gain=12)
        c=dict(a,work_id=2)
        self.assertEqual(pick([a,b,c]),[b,c])
