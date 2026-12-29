import unittest
from unittest.mock import patch
from tag_recheck import group
from tag_ranked import organize, rank

class RecheckTests(unittest.TestCase):
    def test_evidence(self):
        x={'lines':{'1':'앞','2':'결혼하면','3':'어제결혼했다','4':'작가후기'}}
        p={'pages':{'1':1,'2':1,'3':2,'4':2},'excluded':{'4':'afterword'}}
        a={'tags':[dict(tag='결혼',line=2),dict(tag='결혼',line=2),
                   dict(tag='제작팀',line=4),dict(tag='오류',line=9)]}
        b={'tags':[dict(tag='결혼',line=3)]}
        row,=group(x,p,a,b)
        self.assertTrue(row['both'])
        self.assertEqual(row['line'],3)
        self.assertEqual(row['before'],'')
        self.assertEqual(row['after'],'')
        self.assertEqual(len(row['options']),2)

    @patch('tag_ranked.registered',return_value={'학교'})
    def test_rank(self,_):
        a=dict(source='D',both=True,verified=True,tag='임신',evidence='임신한다면')
        self.assertEqual(rank(a),'review')
        b=dict(a,evidence='이미임신했어')
        self.assertEqual(rank(b),'priority')
        c=dict(a,both=False,verified=False,tag='학교',evidence='학교에다녀')
        d=dict(c,tag='신규표현',evidence='신규표현')
        grouped=organize([a,b,c,d])
        self.assertEqual(grouped,dict(priority=[b],standard=[c],wide=[d],review=[a]))
