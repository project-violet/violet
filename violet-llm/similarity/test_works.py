"""Synthetic checks for the native work ranker and cluster/edition decisions."""
import unittest

from compare import np
from cluster import ari, silhouette, spherical
from works import Corpus, editions, filter_near


class WorkTests(unittest.TestCase):
    def test_native_ranker_and_duplicate_filters(self):
        # Include a near copy of the query, a short candidate and two close editions.
        profiles = [
            list(range(8)),
            list(range(9)),
            list(range(4)),
            [0, 1, 2, 3, 8, 9, 10],
            [0, 1, 2, 3, 8, 9, 10, 11],
            [4, 5, 6, 7, 11],
        ]
        c = Corpus.__new__(Corpus)
        c.n = len(profiles)
        c.tags = list(range(12))
        c.lens = np.array(list(map(len, profiles)), dtype=np.int32)
        c.off = np.r_[0, np.cumsum(c.lens)].astype(np.int32)
        c.values = np.concatenate(profiles).astype(np.int32)
        c.weights = np.arange(1, 13, dtype=np.float32)
        c.vectors = np.array([[1, 0]] * 4 + [[0, 1], [.6, .8]], dtype=np.float32)
        rows = c.retrieve([0], ['tfidf', 'svd', 'mix65'], 5)[0]
        x = np.zeros((c.n, len(c.tags)))
        for i, tags in enumerate(profiles):
            x[i, tags] = np.sqrt(c.weights[tags])
        sparse = (x / np.linalg.norm(x, axis=1, keepdims=True))
        direct = sparse @ sparse[0]
        latent = c.vectors @ c.vectors[0]
        for row, scores in zip(rows, [direct, latent, .65 * direct + .35 * latent]):
            expected = sorted((i for i in [3, 4, 5] if scores[i] > 0), key=lambda i: -scores[i])
            self.assertEqual(row['index'].tolist(), expected + [-1] * (5 - len(expected)))
            np.testing.assert_allclose(row['score'][:len(expected)], scores[expected], rtol=1e-6)
        kept = filter_near(c, rows[0], {}, 0)
        self.assertEqual(len(kept), 2)
        self.assertIn(5, [int(hit['index']) for hit in kept])

    def test_edition_needs_both_title_and_author(self):
        c = Corpus.__new__(Corpus)
        c.ids = [1, 2, 3, 4]
        c.group = [0, 1, 2, 3]
        info = {1: ('Ａ book', ['Author']), 2: ('a  BOOK', ['author']),
                3: ('a book', ['Other']), 4: ('Another', ['Author'])}
        self.assertEqual(dict(editions(c, info)), {0: {1}, 1: {0}})

    def test_two_separated_clusters(self):
        x = np.array([[1., 0.], [1., 0.], [0., 1.], [0., 1.]])
        _, _, labels = spherical(x, 2, seed=3)
        self.assertAlmostEqual(ari(labels, np.array([0, 0, 1, 1])), 1.)
        np.testing.assert_allclose(silhouette(x, labels, 2), 1.)
