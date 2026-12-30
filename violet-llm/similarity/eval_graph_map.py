"""Compare fixed layouts and memberships on the same supported tags."""
import json
from scipy.spatial import cKDTree
from scipy.spatial.distance import pdist, squareform
from scipy.stats import spearmanr

from cluster import known_pairs
from compare import MIN_DF, np
from group_layout import averages, neighbors, similarities
from tag_map import OUTPUT, SOURCE, map_id


def group_metrics(positions, labels, sim):
    """Compare actual, rounded tag centroids, for a fixed set of memberships."""
    distances = pdist(averages(positions, labels))
    expected = neighbors(sim, 10)
    measured = neighbors(-squareform(distances), 10)
    def recall(k):
        return float((expected[:, :k, None] == measured[:, None, :k]).any(axis=2).mean())
    return dict(group_top5=recall(5), group_top10=recall(10),
                group_rank_corr=float(spearmanr(sim[np.triu_indices(len(sim), 1)], -distances).statistic))


def evaluate():
    graph = json.loads(OUTPUT.with_name('graph-map.json').read_text())
    if graph['mapId'] != map_id(OUTPUT):
        raise ValueError('Mismatched projection')
    with np.load(OUTPUT) as z:
        tags, df = z['tags'].tolist(), z['df']
        tsne, links = z['coords'], z['links']
    with np.load(SOURCE) as z:
        order = z['blend'][:, :20]
        vectors = z['embedding'].astype(float)
        if not np.array_equal(links, order[:, :6]) or tags != z['tags'].tolist():
            raise ValueError('Mismatched neighbors')
    active = np.flatnonzero(df >= MIN_DF)
    pairs = known_pairs(tags, df)
    out = {'nodes': len(active), 'dictionary_pairs': len(pairs)}
    leiden = np.array(graph['levels']['g192']['labels'])
    with np.load(OUTPUT.parent/'centers-192-1.npz') as z:
        maps = [('tsne_kmeans', tsne, z['labels']), ('fa2_leiden', np.array(graph['xy']), leiden)]
    path = OUTPUT.with_name('group-layout.npz')
    if path.exists():
        with np.load(path) as z:
            if (z['graph_id'].item() != map_id(OUTPUT.with_name('graph-map.json'))
                    or not np.array_equal(z['g192_labels'], leiden)):
                raise ValueError('Stale group layout')
            maps.append(('similarity_leiden', z['g192_xy'], leiden))
    for name, xy, labels in maps:
        positions = xy[active]
        # Exclude the query by ID, including when rounded coordinates coincide.
        ids = active[cKDTree(positions).query(positions, k=11)[1]]
        mask = ids != active[:, None]
        top = ids[mask & (np.cumsum(mask, axis=1) <= 10)].reshape(-1, 10)

        def recall(candidates):
            seen = (top[:, :, None] == candidates[:, None, :]).any(axis=1)
            return float(seen.sum() / (candidates >= 0).sum())

        i, r = np.where(links[active] >= 0)
        sim = similarities(vectors[active], labels[active])
        out[name] = dict(
            **group_metrics(positions, labels[active], sim),
            top6_same=float((labels[active[i]] == labels[links[active[i], r]]).mean()),
            top6_near10=recall(order[active, :6]),
            ranks7_to_20_near10=recall(order[active, 6:]),
            near10_same=float((labels[top] == labels[active, None]).mean()),
            dictionary_same=sum(int(labels[a] == labels[b]) for a, b in pairs))
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    evaluate()
