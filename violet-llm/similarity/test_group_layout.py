import json
from pathlib import Path
import tempfile
import unittest

from group_layout import averages, neighbors, np, similarities
from tag_map import attach_layouts, map_id


class GroupLayoutTest(unittest.TestCase):
    def test_centered_cosine_and_order(self):
        vectors = np.array([[10., 1., 0.], [10., 1., 0.], [10., .8, .2],
                            [10., -1., 0.], [10., -.8, -.2]])
        membership = np.array([0, 0, 1, 2, 3])
        sim = similarities(vectors, membership)
        np.testing.assert_allclose(sim, sim.T)
        np.testing.assert_allclose(np.diag(sim), 1.)
        self.assertEqual(neighbors(sim, 1)[:, 0].tolist(), [1, 0, 3, 2])
        self.assertAlmostEqual(sim[0, 2], -1.)
        np.testing.assert_allclose(averages(vectors, membership)[0], vectors[0])

    def test_layout_stale_if_memberships_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            graph_path = Path(tmp)/'graph-map.json'
            data = dict(levels=dict(g192=dict(labels=[0, 1])))
            graph_path.write_text(json.dumps(data))
            layout_path = graph_path.with_name('group-layout.npz')
            np.savez(layout_path, graph_id=map_id(graph_path), g192_labels=[1, 0])
            attach_layouts(data, graph_path, {})
            self.assertNotIn('projections', data)
            np.savez(layout_path, graph_id='old')
            attach_layouts(data, graph_path, {})
            self.assertNotIn('projections', data)
