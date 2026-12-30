import json
import tempfile
import unittest
from pathlib import Path

from name_groups import check, evidence
from tag_map import attach_topics, map_id


class GroupNamesTest(unittest.TestCase):
    def test_evidence_deduplicates_and_omits_provisional_members(self):
        groups = [dict(label='야구', members=[0, 1, 2]), dict(label='독서', members=[3])]
        entries = list(evidence(dict(groups=groups, labels=[0, 0, 0, 1]),
                                ['야구', '투수', '희귀어', '독서'], [200, 120, 1, 99],
                                [[1, 3], [0], [], [0]], [[.8, .2], [.8], [], [.2]]))
        self.assertEqual(entries[0]['핵심어와 편수'], [['야구', 200], ['투수', 120]])
        self.assertEqual(entries[0]['내부 연관 쌍'], [['야구', '투수']])
        self.assertEqual(entries[0]['이웃 군집'], ['독서'])

    def test_validation(self):
        topic = dict(name='야구와 경기', short_name='야구', description='야구와 투수', confidence=.5)
        self.assertFalse(check(topic)['name'])
        with self.assertRaises(ValueError):
            check(dict(topic, confidence=.9, description='<bad>'))
        with self.assertRaises(ValueError):
            check(dict(topic, confidence=float('nan')))

    def test_overlays_are_bound_to_graph_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'graph-map.json'
            group = dict(label='대표어', members=[0])
            catalog = dict(groups=[group])
            graph = dict(levels={'g192': catalog})
            path.write_text(json.dumps(graph))
            topics = path.with_name('topics-g192.json')
            data = dict(graphId='old', level='g192', topics=[None])
            topics.write_text(json.dumps(data))
            attach_topics(graph, path)
            self.assertNotIn('named', catalog)
            data['graphId'] = map_id(path)
            topics.write_text(json.dumps(data))
            attach_topics(graph, path)
            self.assertNotIn('named', catalog)
            data['topics'][0] = dict(name='운동과 훈련', short_name='운동', description='시합과 연습')
            topics.write_text(json.dumps(data))
            review = topics.with_suffix('.review.json')
            review.write_text(json.dumps(dict(source='old', changes={'1': None})))
            attach_topics(graph, path)
            self.assertEqual(group['topic']['short_name'], '운동')
            self.assertEqual(group['label'], '대표어')
            review.write_text(json.dumps(dict(source=map_id(topics), changes={'1': None})))
            fresh = json.loads(path.read_text())
            attach_topics(fresh, path)
            self.assertEqual(fresh['levels']['g192']['named'], 0)
            self.assertNotIn('topic', fresh['levels']['g192']['groups'][0])
