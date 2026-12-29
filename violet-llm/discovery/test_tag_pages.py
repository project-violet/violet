import unittest
from tag_pages import prepare

class PagePromptTests(unittest.TestCase):
    def test_mixed_page_and_original_ids(self):
        x={'work':1,'terms':{'집':[8,23],'우산':[23]}}
        y=prepare(x,{1:[('8','집에왔어',.7)],5:[('11','잘가',.99),('19','역/식자 후기',.91),('23','우산이랑 집',.95)]})
        self.assertEqual(y['terms'],{'집':[8]})
        self.assertIn('[1쪽]\n8 ~집에왔어\n[5쪽]\n11 잘가',y['content'])
        self.assertNotIn('우산',y['content'])
        self.assertEqual(y['pages']['11'],5)
        self.assertEqual(y['excluded'],{'19':'afterword','23':'afterword'})

    def test_dialogue_and_subsequent_page(self):
        x={'work':2,'terms':{}}
        y=prepare(x,{7:[('11','후기좀남겨줘',.95),('14','감사합니다',.84),('15','작가후기',.99)],
                     8:[('17','일년후',.95)]})
        self.assertEqual(y['excluded'],{'15':'afterword'})
        self.assertIn('17 일년후',y['content'])

    def test_cover_preserves_dialogue(self):
        y=prepare({'work':7,'terms':{}},{1:[('1','역자:이름',1),('2','여보세요',.95)],
                                          9:[('6','안녕',1)]})
        self.assertEqual(y['excluded'],{'1':'credit'})
        self.assertIn('여보세요',y['content'])

class MergeTests(unittest.TestCase):
    def test_events(self):
        from tag_pages_merge import assess
        for text in ('해고','해고하면','해고해주세요','해고는아닌것같아'):
            self.assertEqual(assess(dict(tag='해고',evidence=text)),0)
        self.assertEqual(assess(dict(tag='해고',evidence='결국해고됐다')),2)

    def test_prefer_strong_and_keep_extra(self):
        from tag_pages_merge import merge
        a=dict(tag='결혼',evidence='결혼할까',source='C')
        b=dict(tag='결혼',evidence='둘이결혼했다',source='D')
        c=dict(tag='학교',evidence='학교에다니고있다',source='D')
        out=merge({'1':[a]},{'1':[b,c]})['1']
        self.assertEqual(out,dict(primary=[b],additional=[c],review=[]))
