import json
import sqlite3
import unittest
from collections import Counter
from contextlib import closing
from unittest.mock import Mock

import tag_normalize as n


class NormalizationTests(unittest.TestCase):
    def test_chains_and_conflicts(self):
        self.assertEqual(n.flatten({'a':'b','b':'c'}),{'a':'c','b':'c'})
        with self.assertRaises(ValueError):
            n.flatten({'a':'b','b':'a'})
        db=Mock()
        db.execute.return_value=[]
        rules=Mock()
        rules.read_text.return_value='alias\ta\tx\nalias\tb\tx'
        with self.assertRaises(ValueError):
            n.dictionary(db,rules)

    def test_whole_word_rules(self):
        db=Mock()
        db.execute.return_value=[]
        rules=Mock()
        rules.read_text.return_value='particle\t에게\t슬라임\nbroader\t생물\t괴물'
        _,aliases,_,links,_=n.dictionary(db,rules)
        self.assertEqual(aliases['슬라임에게'],'슬라임')
        self.assertNotIn('모험가',aliases)
        self.assertNotIn('임신검사',aliases)
        n.check_graph(links)

    def test_relation_guard(self):
        for edges in [[('a','distinct','a')],[('a','broader','b'),('b','broader','a')]]:
            with self.assertRaises(ValueError):
                n.check_graph(edges)

    def test_similarity_is_only_a_hint(self):
        counts=Counter({'초등학생':2,'고등학생':1})
        self.assertTrue(n.suggest(counts,counts,set(),set()))
        self.assertFalse(n.suggest(counts,counts,set(),{frozenset(counts)}))

    def test_roundtrip_and_best_level(self):
        doc={'priority':[{'tag':'알바','evidence':[123]}],'review':[{'tag':'아르바이트'}]}
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript(n.SCHEMA)
            db.execute("insert into concept values (1,'아르바이트','test')")
            db.executemany('insert into form values (?,1,?)',[('알바','alias'),('아르바이트','exact')])
            db.execute("insert into work values ('recent',1)")
            for j,(l,t,r) in enumerate(n.records('recent',doc)):
                db.execute("insert into original values ('recent',1,?,?,?,?)",(j,l,t,n.compact(r)))
            n.assign(db,'recent')
            self.assertEqual(db.execute('select level from assignment').fetchall(),[(0,)])
            self.assertEqual([json.loads(r) for r, in db.execute('select payload from original order by seq')],
                             doc['priority']+doc['review'])
