"""Tests for the isolated fixed-cohort spelling experiment. No model needed."""
import unittest
from types import SimpleNamespace as Token

from ocr_typos import competing_forms, near_forms, noun_span, raw_matches, reason
from typo_report import hold, review_ids, stats
from v4_learn import difference


class TypoTests(unittest.TestCase):
    def test_only_one_jamo(self):
        vs = list(near_forms('유니폼'))
        self.assertEqual(len(vs), len(set(vs)))
        self.assertIn('유니품', vs)
        self.assertNotIn('유니폼', vs)
        self.assertTrue(all(difference(v,'유니폼') is not None for v in vs))
        self.assertEqual(list(near_forms('아침')), [])
        self.assertEqual(list(near_forms('A유니폼')), [])

    def test_offsets(self):
        matches = list(raw_matches('가!유니품은유니.품심체검사', {'유니품':'유니폼','심체검사':None}))
        self.assertEqual(matches, [(2,'유니품','유니폼')])

    def test_nouns(self):
        tokens = [Token(start=0,end=2,tag='NNG',oov=False,form='교수'),
                  Token(start=2,end=3,tag='XSN',oov=False,form='님')]
        self.assertTrue(noun_span(tokens,0,3))
        self.assertFalse(noun_span(tokens,1,3))
        tokens[1].tag = 'JKS'
        self.assertFalse(noun_span(tokens,0,3))
        tokens[0].oov = True
        self.assertFalse(noun_span(tokens,0,2))

    def test_gate(self):
        item = dict(tag='신체검사',quote='오늘〈심체검사〉',known_word=False,noun=True,gain=10)
        self.assertEqual(reason(item),'검토 추천')
        for change in [dict(quote='작가 후기'),dict(known_word=True),dict(noun=False),dict(gain=8)]:
            self.assertNotEqual(reason(dict(item,**change)), '검토 추천')

    def test_page_count_and_competition(self):
        lines = [dict(page=i,text='교주님교주님교수님교추님') for i in (1,1,2,3)]
        item = dict(word='교추님',tag='교수님')
        competing_forms(lines[:3],[item])
        self.assertFalse(item['alternative'])
        competing_forms(lines,[item])
        self.assertEqual((item['alternative'],item['alternative_pages']),('교주님',3))

    def test_complete_labels(self):
        self.assertEqual(review_ids('1 1\n0 2',2), {1:1,2:0})
        for bad in ('0 1','1 1\n0 1 2','1 1 3','6 1 2'):
            with self.assertRaises(ValueError):
                review_ids(bad,2)

    def test_nested_and_alias(self):
        a = dict(word='쌍동이',tag='쌍둥이',work_id=1,line=5,start=0,alternative='')
        b = dict(a,word='쌍동이동생',tag='쌍둥이동생')
        self.assertTrue(hold(a,[],[a,b]))
        self.assertFalse(hold(b,[],[a,b]))
        self.assertFalse(hold(a,[],[a,dict(b,line=6)]))
        self.assertTrue(hold(dict(a,tag='와이프'),['아내'],[]))

    def test_denominator(self):
        a = stats([dict(label=i,supported=int(i in (1,5)),added=0) for i in (0,1,2,5,3)])
        self.assertEqual((a['pct'],a['probable'],a['variant'],a['unknown']),(50.0,1,1,1))
        self.assertIsNone(stats([])['pct'])
