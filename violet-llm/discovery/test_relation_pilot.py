import unittest
from relation_score import metrics
from relation_screen import screen
class Pilot(unittest.TestCase):
    def test_uncertain(self):
        m=metrics([dict(ref=a,pred=b) for a,b in [('S','V'),('U','S'),('D','S'),('V','U')]])
        self.assertEqual((m['merge']['correct'],m['merge']['total']),(1,3))
        self.assertEqual(m['merge_recall']['total'],2)
        self.assertEqual((m['unresolved'],m['conflict']),(1,1))
    def test_direction(self):
        self.assertEqual(metrics([dict(ref='A',pred='B')])['broader']['correct'],0)
    def test_fragments(self):
        row=dict(a='는교사',b='교사',examples=[3,3],counts=[0,1])
        self.assertFalse(screen(row,{'교사'}))
        row.update(a='여교사')
        self.assertTrue(screen(row,{'교사'}))
        row.update(examples=[1,3])
        self.assertFalse(screen(row,{'교사'}))
