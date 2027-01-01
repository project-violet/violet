"""Two-stage map. Place group centroids by SVD similarity, then lay out tags locally."""
import json
import subprocess

from cluster import unit
from compare import HERE, MIN_DF, SEED, log, np
from graph_map import graph_edges
from tag_map import OUTPUT, SOURCE, map_id


def averages(x, labels):
    n = np.bincount(labels)
    if (n == 0).any():
        raise ValueError('Missing supported group')
    return np.column_stack([np.bincount(labels, v)/n for v in x.T])


def similarities(vectors, labels):
    # Each supported tag casts one vote. Subtract the shared corpus direction
    # before taking cosines to avoid matching groups on generic vocabulary.
    reps = unit(averages(vectors, labels) - vectors.mean(axis=0))
    return (reps @ reps.T).clip(-1, 1)


def neighbors(sim, count=5):
    order = sim.copy()
    np.fill_diagonal(order, -np.inf)
    return np.argsort(-order, axis=1, kind='stable')[:, :count]


def place_groups(sim, sizes, perplexity=32):
    from sklearn.manifold import TSNE
    from scipy.spatial.distance import cdist
    # TSNE squares precomputed distances. Chord length on unit vectors
    # preserves the ranking of cosine similarity.
    dist = np.sqrt((2-2*sim).clip(0))
    np.fill_diagonal(dist, 0)
    y = TSNE(n_components=2, metric='precomputed', perplexity=min(perplexity, len(sim)-1),
             init='random', method='exact', random_state=SEED, max_iter=1000,
             learning_rate='auto').fit_transform(dist).astype(float)
    # Resolve collisions gently. Larger groups receive somewhat more space.
    y -= y.mean(axis=0)
    y /= y.std()
    start = y.copy()
    radius = .082*np.sqrt(192/len(sim))*np.clip((sizes/sizes.mean())**.25, .75, 1.3)
    desired = radius[:, None]+radius
    for _ in range(120):
        push = (desired/cdist(y, y).clip(1e-7)-1).clip(0)
        np.fill_diagonal(push, 0)
        y += .28*(push.sum(axis=1)[:, None]*y-push@y)+.008*(start-y)
    y -= (y.min(axis=0)+y.max(axis=0))/2
    y *= 9300/np.abs(y).max()
    gap = cdist(y, y)
    np.fill_diagonal(gap, np.inf)
    # The two local maps on any pair of centers must fit inside their gap.
    room = (gap*radius[:, None]/desired).min(axis=1)
    return y, np.minimum(.93*room, 640*np.sqrt(sizes/sizes.mean()).clip(.65, 1.35))


def local_maps(xy, labels, pairs, weights, settings=None):
    # Convert global tag ids to one local graph per group, without any
    # synthetic attraction between groups. Use previous positions as seeds.
    same = labels[pairs[:, 0]] == labels[pairs[:, 1]]
    pairs, weights = pairs[same], weights[same]
    gids = labels[pairs[:, 0]]
    rng = np.random.default_rng(SEED)
    jobs, members = [], []
    for k in range(labels.max()+1):
        ids = np.flatnonzero(labels == k)
        members.append(ids)
        pos = xy[ids].astype(float)
        pos -= pos.mean(axis=0)
        pos *= 15/max(.001, pos.std())
        pos += rng.normal(0, .01, size=pos.shape)
        inside = gids == k
        jobs.append(dict(xy=pos.tolist(), edges=np.searchsorted(ids, pairs[inside]).tolist(),
                         weights=weights[inside].tolist(), iterations=220, settings=settings or
                         dict(strongGravityMode=True, gravity=.035, scalingRatio=1,
                              slowDown=5, edgeWeightInfluence=1.5)))
    raw = subprocess.check_output(['node', str(HERE/'force_layout.js')], input=json.dumps(jobs), text=True)
    result = np.zeros_like(xy, dtype=float)
    for ids, coords in zip(members, json.loads(raw), strict=True):
        local = np.array(coords, dtype=float)
        if not np.isfinite(local).all() or local.shape != (len(ids), 2):
            raise ValueError('Invalid local map')
        local -= local.mean(axis=0)
        # Soften the impact of an outlier on the rest of the group.
        distance = np.linalg.norm(local, axis=1)
        local /= (1+distance[:, None]/max(.001, 2*np.median(distance)))
        local -= local.mean(axis=0)
        result[ids] = local/max(.001, np.linalg.norm(local, axis=1).max())
    return result


def build_layout(xy, labels, df, vectors, pairs, weights):
    active = df >= MIN_DF
    if not np.array_equal(labels >= 0, df > 0):
        raise ValueError('Membership and catalog disagree')
    sizes = np.bincount(labels[active])
    sim = similarities(vectors[active], labels[active])
    centers, room = place_groups(sim, sizes)
    # Local FA2 never sees unsupported members, even as repulsive charges.
    ids = np.flatnonzero(active)
    local = local_maps(xy[active], labels[active], np.searchsorted(ids, pairs), weights)
    coords = np.zeros_like(xy, dtype=float)
    coords[active] = centers[labels[active]] + local*room[labels[active], None]
    # Keep the earlier provisional memberships. Position each near its closest
    # supported member within that group, without creating any extra edge.
    for i in np.flatnonzero((df > 0) & ~active):
        same = ids[labels[ids] == labels[i]]
        peer = same[np.argmax(vectors[same] @ vectors[i])]
        coords[i] = .92*coords[peer] + .08*centers[labels[i]]
    if not np.isfinite(coords).all():
        raise ValueError('Non-finite coordinates')
    coords[~(df > 0)] = 0
    scale = 10000/np.abs(coords).max()
    return dict(xy=np.rint(coords*scale).astype(np.int16), centers=np.rint(centers*scale).astype(np.int16),
                labels=labels, similarity=sim.astype(np.float32))


def project(path=OUTPUT, source=SOURCE):
    graph_path = path.with_name('graph-map.json')
    data = json.loads(graph_path.read_text())
    if data['mapId'] != map_id(path):
        raise ValueError('Rebuild graph-map.json first')
    with np.load(source) as z, np.load(path) as old:
        if any(not np.array_equal(old[k], z[k]) for k in ('df', 'tags')) or not np.array_equal(
                old['links'], z['blend'][:, :6]):
            raise ValueError('Old tag map differs from the source')
        vectors = z['embedding'].astype(float)
        df = z['df']
        pairs, weights = graph_edges(old['links'], z['blend_scores'][:, :6])
    if np.any(df[pairs] < MIN_DF):
        raise ValueError('Unexpected edge involving a provisional tag')
    levels = {key: np.array(c['labels']) for key, c in data['levels'].items()}
    for k in (96, 192, 320):
        with np.load(path.with_name(f'centers-{k}-{int(k != 320)}.npz')) as z:
            levels[str(k)] = z['labels']
    parts = dict(graph_id=map_id(graph_path))
    for key, labels in levels.items():
        layer = build_layout(np.array(data['xy']), labels, df, vectors, pairs, weights)
        parts.update({key+'_'+field: value for field, value in layer.items()})
        log('Group similarity', key, layer['similarity'].shape)
    tmp = path.with_name('group-layout.partial.npz')
    np.savez_compressed(tmp, **parts)
    tmp.replace(path.with_name('group-layout.npz'))


if __name__ == '__main__':
    project()
