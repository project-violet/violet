import unittest
from implicit_check import strict,best
class ContextTests(unittest.TestCase):
    def test_independent(self):
        self.assertIsNone(best([(0,0,3,0,'반친구'),(0,1,3,1,'친구')]))
        self.assertIsNone(best([(0,0,2,0,'교실'),(1,0,3,0,'교무실')]))
        self.assertIsNone(best([(0,0,2,0,'교실'),(5,0,2,1,'등교')]))
        self.assertIsNotNone(best([(0,0,2,0,'교실'),(1,0,2,1,'등교')]))
    def test_roles(self):
        self.assertFalse(strict(dict(tag='교사',quote='우리반반장이숙제를가르쳐줬다')))
        self.assertTrue(strict(dict(tag='교사',quote='점심마다학생들이질문하러온다')))
        self.assertFalse(strict(dict(tag='교사',quote='전작의담임소개')))
    def test_event(self):
        for q in ['엄마30분만더','언젠가아기를낳고싶어','태어나서처음보는아이']:
            self.assertFalse(strict(dict(tag='출산',quote=q)))
        self.assertTrue(strict(dict(tag='출산',quote='지난주에아기를낳았다')))
