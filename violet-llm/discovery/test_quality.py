import unittest
from quality_rules import rule
from quality_report import totals
from quality_audit import body


def trial(t,*lines,category='사건·상황'):
    return dict(term=t,category=category,lines=[dict(text=s,context=s) for s in lines])


class QualityTests(unittest.TestCase):
    def test_false_boundary(self):
        self.assertTrue(rule(trial('전생','예전생활로돌아가고싶다')))
        self.assertFalse(rule(trial('전생','전생에마법사였어요')))
        self.assertTrue(rule(trial('구두','구두약속',category='의상·소품')))

    def test_other_occurrence_preserves(self):
        self.assertFalse(rule(trial('구두','구두약속','구두를신었다',category='의상·소품')))
        self.assertFalse(rule(trial('구두','구두약속후구두를신었다',category='의상·소품')))

    def test_context_and_conditional(self):
        self.assertTrue(rule(trial('이혼','이혼할거야')))
        self.assertFalse(rule(trial('이혼','이혼할거야','이미이혼했다')))
        self.assertTrue(rule(trial('배우','역자후기 / 주연배우')))
        self.assertFalse(rule(trial('배우','주연배우입니다')))

    def test_blind_payload(self):
        r=trial('온천','온천에왔다')
        self.assertEqual(body(r),body(dict(r,ref=2,split='test',risk='키워드')))

    def test_unknown_denominator(self):
        t=totals([dict(ref=i) for i in (0,1,1,2)])
        self.assertEqual(t['supported_pct'],50)
        self.assertEqual(t['precision_excluding_uncertain'],66.67)
