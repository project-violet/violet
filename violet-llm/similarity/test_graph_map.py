import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from graph_map import catalog, graph_edges, np
from tag_map import embed


class GraphMapTest(unittest.TestCase):
    def test_union(self):
        links = np.array([[1, -1], [0, 2], [-1, -1]])
        pairs, weights = graph_edges(links, np.array([[.5, 0], [.6, .4], [0, 0]]))
        np.testing.assert_array_equal(pairs, [[0, 1], [1, 2]])
        np.testing.assert_allclose(weights, [.6, .4])
        with self.assertRaises(ValueError):
            graph_edges(np.array([[0]]), np.array([[.5]]))

    def test_provisional_and_absent(self):
        result = catalog(['가', '나', '다', '라'], np.array([100, 20, 2, 0]),
                         np.array([0, 0, 0, -1]), np.array([[0, 1]]), np.array([.5]))
        self.assertEqual(result['groups'], [dict(label='가 · 나', members=[0, 1, 2])])

    def test_optional_layout_and_stale_data(self):
        with TemporaryDirectory() as temp:
            path = Path(temp)/'tag-map.npz'
            np.savez(path, tags=['a'], df=[1], coords=[[0, 0]], links=[[-1]], counts=[[0]])
            self.assertIn('const graphMap=null;', embed(['a'], [1], path))
            path.with_name('graph-map.json').write_text('{"mapId":"old"}')
            with self.assertRaisesRegex(ValueError, 'stale'):
                embed(['a'], [1], path)
