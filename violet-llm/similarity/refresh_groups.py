"""Re-optimize Leiden communities, seeding from the previous tag snapshot."""
import json
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from graph_map import leiden, project
from tag_map import OUTPUT, attach_topics, map_id, log


def align(old, new, n):
    """Match communities by maximum total Jaccard overlap, without reusing a name."""
    size = int(new.max())+1
    table = np.zeros((n, size), dtype=int)
    known = old >= 0
    np.add.at(table, (old[known], new[known]), 1)
    union = table.sum(1)[:, None] + np.bincount(new)[None, :] - table
    jaccard = table / np.maximum(union, 1)
    i, j = linear_sum_assignment(jaccard, maximize=True)
    mapping = dict(zip(j.tolist(), i.tolist()))
    order = sorted(range(size), key=lambda x: mapping.get(x, n+x))
    ids = np.argsort(order)
    return ids[new], [(mapping.get(k), float(jaccard[mapping[k],k]) if k in mapping else 0.)
                      for k in order]


def refresh(previous, dest=OUTPUT):
    path = previous / 'graph-map.json'
    original = json.loads(path.read_text())
    if original['mapId'] != map_id(previous/'tag-map.npz'):
        raise ValueError('Stale base graph')
    with np.load(previous/'tag-map.npz') as a, np.load(dest) as b:
        if not np.array_equal(a['tags'], b['tags']):
            raise ValueError('Incompatible tag IDs')
    attach_topics(original, path)
    match, report = {}, {}

    def optimize(graph, weights, k, res, active):
        level = original['levels']['g'+str(k)]
        old = np.array(level['labels'])[active]
        _, seed = np.unique(old, return_inverse=True)
        seed[old < 0] = np.arange(sum(old<0)) + len(np.unique(seed))
        initial = np.unique(seed, return_inverse=True)[1].tolist()
        best = None
        # Search only around the original setting. Prefer the requested granularity,
        # then the smallest adjustment. Labels never influence the graph or weights.
        for step in range(17):
            for sign in ((1,-1) if step else (1,)):
                trial = res*(1+sign*step*.005)
                new = leiden(graph,weights,trial,initial)
                size = int(new.max())+1
                score = abs(k-size), step
                if best is None or score < best[0]:
                    best = score, trial, new
            if best[0][0] == 0:
                break
        _, resolution, labels = best
        labels, matches = align(old, labels, len(level['groups']))
        match[k] = matches
        report[k] = dict(groups=len(matches), resolution=resolution,
                         mean_jaccard=float(np.mean([s for i,s in matches])))
        log('Refreshed', k, report[k])
        return labels

    project(path=dest, partitioner=optimize)
    out = dest.with_name('graph-map.json')
    current = json.loads(out.read_text())
    base = original['levels']['g192']['groups']
    groups = current['levels']['g192']['groups']
    topics, transfers = [], []
    for j,(i,score) in enumerate(match[192]):
        item = base[i] if i is not None else {}
        core = item.get('members',[])[:10]
        retained = len(set(core).intersection(groups[j]['members'])) / max(1,len(core))
        topic = item.get('topic') if score >= .5 and retained >= .6 else None
        # Blank records mark an explicit abstention. A null entry denotes unfinished generation.
        topics.append(topic or dict(name='',short_name='',description=''))
        transfers.append(dict(previous=i,current=j,jaccard=score,core=retained,transferred=bool(topic)))
    output = dict(graphId=map_id(out),level='g192',sourceGraph=map_id(path),topics=topics)
    out.with_name('topics-g192.json').write_text(json.dumps(output,ensure_ascii=False,indent=2))
    out.with_name('continuity.json').write_text(json.dumps(dict(levels=report, matches=transfers),indent=2))
    log('Retained names',sum(bool(t['name']) for t in topics),'of',len(topics))


if __name__ == '__main__':
    import sys
    refresh(Path(sys.argv[1]))
