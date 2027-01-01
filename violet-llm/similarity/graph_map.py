"""Build the optional Leiden + ForceAtlas2 layer for the local tag explorer."""
import json
import random
import subprocess

from compare import HERE, MIN_DF, SEED, log, np
from tag_map import SOURCE, OUTPUT


def graph_edges(links, scores):
    """Union top lists, counting a mutual pair once, with its stronger score."""
    i, rank = np.where(links >= 0)
    j = links[i, rank]
    if np.any(i == j) or np.any(j >= len(links)):
        raise ValueError('Invalid neighbor index')
    pairs, inverse = np.unique(np.sort(np.stack([i, j], axis=1), axis=1),
                               axis=0, return_inverse=True)
    weights = np.zeros(len(pairs))
    np.maximum.at(weights, inverse.ravel(), scores[i, rank])
    if not np.isfinite(weights).all() or (weights <= 0).any():
        raise ValueError('Invalid edge weight')
    return pairs, weights


def leiden(g, weights, resolution, initial=None):
    import igraph as ig
    ig.set_random_number_generator(random.Random(SEED))
    partition = g.community_leiden(objective_function='modularity', weights=weights,
                                   resolution=resolution, n_iterations=4, initial_membership=initial)
    return np.array(partition.membership)


# Resolutions calibrated on this snapshot. New snapshots can yield different counts.
RESOLUTIONS = {96: 3.38, 192: 10.23, 320: 20.89}


def force_layout(xy, groups, edges, weights):
    # Seed the layout near group centroids in the old map. Keep some original
    # variation within a group and jitter identical seeds deterministically.
    centers = np.array([xy[groups == k].mean(axis=0) for k in range(groups.max()+1)])
    init = .13 * centers[groups] + .006 * (xy - centers[groups])
    init += np.random.default_rng(SEED).normal(size=xy.shape) * 4
    # De-emphasize inter-group edges for display only. Do not re-cluster them.
    inside = groups[edges[:, 0]] == groups[edges[:, 1]]
    params = dict(xy=(init * .75).tolist(), edges=edges.tolist(),
                  weights=(weights * np.where(inside, 1., .5)).tolist(), iterations=320,
                  settings=dict(barnesHutOptimize=True, barnesHutTheta=.85, linLogMode=True,
                                scalingRatio=.015, strongGravityMode=True, gravity=.00038,
                                slowDown=1.6, edgeWeightInfluence=1.7))
    result = subprocess.check_output(['node', str(HERE/'force_layout.js')],
                                     input=json.dumps(params), text=True)
    pos = np.array(json.loads(result), dtype=float)
    if pos.shape != xy.shape or not np.isfinite(pos).all() or not np.ptp(pos, axis=0).all():
        raise ValueError('Invalid layout')
    return pos


def catalog(tags, df, labels, pairs, weights):
    # A representative is a well-connected member with enough observations.
    inside = labels[pairs[:, 0]] == labels[pairs[:, 1]]
    strength = np.bincount(pairs[inside].ravel(), np.repeat(weights[inside], 2), len(tags))
    score = np.log1p(strength) + .15 * np.log1p(df)
    score[df < MIN_DF] = -1
    groups = []
    for k in range(labels.max()+1):
        members = np.flatnonzero(labels == k)
        order = members[np.argsort(-score[members], kind='stable')]
        names = []
        for i in order:
            if df[i] >= MIN_DF and not any(tags[i] in t or t in tags[i] for t in names):
                names.append(tags[i])
            if len(names) == 3:
                break
        groups.append(dict(label=' · '.join(names), members=order.tolist()))
    return dict(labels=labels.tolist(), groups=groups)


def project(source=SOURCE, path=OUTPUT, partitioner=None):
    import igraph as ig
    from tag_map import map_id

    with np.load(source) as z:
        tags, df, vectors = z['tags'].tolist(), z['df'], z['embedding']
        links, scores = z['blend'][:, :6], z['blend_scores'][:, :6]
        with np.load(path) as old:
            if (tags != old['tags'].tolist() or not np.array_equal(df, old['df'])
                    or not np.array_equal(links, old['links'])
                    or not np.array_equal(z['blend_co'][:, :6], old['counts'])):
                raise ValueError('Rebuild tag-map.npz before graph-map.json')
            old_xy = old['coords']
    pairs, weights = graph_edges(links, scores)
    active = np.unique(pairs)
    if not np.array_equal(active, np.flatnonzero(df >= MIN_DF)):
        raise ValueError('Unexpected graph coverage')
    edges = np.searchsorted(active, pairs)
    graph = ig.Graph(n=len(active), edges=edges.tolist())
    log('Map nodes and edges', len(active), len(edges))
    partitions = {k: (leiden(graph, weights.tolist(), res) if partitioner is None
                      else partitioner(graph, weights.tolist(), k, res, active))
                  for k, res in RESOLUTIONS.items()}
    log('Leiden counts', {k: len(set(p)) for k, p in partitions.items()})
    coords = np.zeros((len(tags), 2))
    coords[active] = force_layout(old_xy[active], partitions[192], edges, weights)
    # Rare tags have no supported edges. Use a provisional neighbor for
    # display only, without adding any edge or counting them in evaluation.
    rare = np.flatnonzero((df > 0) & (df < MIN_DF))
    nearest = active[np.argmax(vectors[rare] @ vectors[active].T, axis=1)]
    coords[rare] = coords[nearest] + np.random.default_rng(SEED).normal(size=(len(rare), 2)) * 5
    xy = coords[df > 0]
    xy -= (xy.min(axis=0) + xy.max(axis=0)) / 2
    coords[df > 0] = np.rint(xy * (10000 / np.abs(xy).max()))
    levels = {}
    for k, partition in partitions.items():
        labels = np.full(len(tags), -1, dtype=int)
        labels[active] = partition
        labels[rare] = labels[nearest]
        levels['g'+str(k)] = catalog(tags, df, labels, pairs, weights)
    data = dict(mapId=map_id(path), levels=levels, xy=coords.astype(int).tolist(),
                scores=[[round(float(w), 4) for w in row[ids >= 0]]
                        for row, ids in zip(scores, links)])
    dest = path.with_name('graph-map.json')
    tmp = dest.with_suffix('.partial.json')
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False))
    tmp.replace(dest)
    log('Stored', dest.name)


if __name__ == '__main__':
    project()
