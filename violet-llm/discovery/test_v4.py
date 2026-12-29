"""Offline regression checks for the V4 OCR pipeline."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from v4_candidates import (ALIASES, canonical, legacy, context_hints, shortlist,
                           excerpt, read_jsonl, write_jsonl)
from v4_judge import predict
from v4_learn import decompose, difference, pairs
from v4_policy import automatic, strict
from v4_report import tab


class OcrV4Tests(unittest.TestCase):
    def test_alias(self):
        for original,target in ALIASES.items():
            self.assertEqual(canonical(original),target)
            self.assertEqual(canonical(target),target)
        self.assertNotEqual(canonical('여친'),canonical('전여친'))
        self.assertEqual(canonical('소꼽친구'),'소꿉친구')

    def test_jamo(self):
        self.assertEqual(decompose('가'),(0,0,0))
        self.assertEqual(decompose('힣'),(18,20,27))
        self.assertEqual(difference('불꼬놀이','불꽃놀이'),(2,0,23))
        self.assertIsNone(difference('이름','이름'))
        self.assertIsNone(difference('이름','다른말'))
        self.assertIsNone(difference('빛꽃','비꼬'))

    def test_legacy(self):
        self.assertEqual(legacy('벚꽃놀이'),'벚꼬놀이')
        self.assertEqual(legacy('학교'),'학교')
        self.assertEqual(context_hints()['며번'],'몇번')
        self.assertFalse(shortlist('꽃집','팔을꼬집었다',2,4,'legacy'))
        self.assertTrue(shortlist('꽃집','근처꼬집에',2,4,'legacy'))

    def test_source_confidence(self):
        data=[dict(line=1,confidence=.81,text='우리거등학교'),
              dict(line=2,confidence=.95,text='우리고등학교')]
        self.assertEqual(list(pairs(data)),[((1,4,8),'우리등학','거','고')])
        data[1]['confidence']=.82
        self.assertEqual(list(pairs(data)),[])
        data[1].update(confidence=.99,line=1)
        self.assertEqual(list(pairs(data)),[])

    def test_shortlist(self):
        self.assertFalse(shortlist('드레스','스트레스',1,4,'fuzzy'))
        self.assertFalse(shortlist('남자친구','전남자친구',1,5,'dictionary'))
        self.assertFalse(shortlist('학교','과학고에서',1,3,'spelling'))
        self.assertTrue(shortlist('학교','학고에서',0,2,'spelling'))
        self.assertFalse(automatic(dict(selected=True,tag='요선생님')))
        self.assertFalse(automatic(dict(selected=False,tag='남편')))
        self.assertTrue(automatic(dict(selected=True,tag='남편')))

    def test_page_boundary(self):
        lines=[dict(text=t,page=p) for t,p in [('왼쪽',1),('난여친',2),('오른쪽',2)]]
        self.assertEqual(excerpt(lines,1,1,'여친'),'난〈여친〉 / 오른쪽')

    def test_confirmation_gate(self):
        e=dict(term='남편',quote='사랑하는〈남편〉과함께',confidence=.95,route='dictionary')
        r=dict(selected=True,route='dictionary',tag='남편',evidence=[e])
        self.assertTrue(strict(r))
        self.assertFalse(strict(dict(r,route='fuzzy')))
        self.assertFalse(strict(dict(r,selected=False)))
        self.assertFalse(strict(dict(r,evidence=[dict(e,quote='〈남편〉이없다')])))
        self.assertFalse(strict(dict(r,evidence=[dict(e,confidence=.75)])))

    def test_precision(self):
        stats=tab([1,1,0,3])
        self.assertEqual(stats['precision'],2/3)
        self.assertEqual(stats['lower'],.5)
        self.assertIsNone(tab([0])['precision'])

    def test_json_and_cache(self):
        with TemporaryDirectory() as name, patch('v4_judge.DEST',Path(name)):
            p=Path(name)/'data.jsonl'
            write_jsonl(p,[dict(word='토끼')])
            self.assertEqual(list(read_jsonl(p)),[dict(word='토끼')])
            with patch('v4_judge.server') as start:
                predict([], 'test', 'term', 1, 'dictionary')
                start.assert_not_called()


if __name__=='__main__':
    unittest.main()
