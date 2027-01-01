"""Project the existing OCR tag vectors once, keeping all cluster assignments intact."""
import hashlib
import json

from compare import ENGINE, HERE, SEED, log, np

SOURCE = ENGINE / 'lex-similarity-v1/all.npz'
OUTPUT = ENGINE / 'lex-neighbors-v1/tag-map.npz'


def project(source=SOURCE, output=OUTPUT):
    from sklearn.manifold import TSNE
    from sklearn import config_context
    from threadpoolctl import threadpool_limits

    with np.load(source) as data:
        tags, df = data['tags'], data['df']
        vectors = data['embedding'][df > 0]
        links = data['blend'][:, :6]
        counts = data['blend_co'][:, :6]
    log('Projecting', len(vectors), 'tags')
    # Squared Euclidean distance between unit vectors is twice cosine distance.
    # A single projection lets the user change cluster count without moving points.
    with threadpool_limits(limits=4), config_context(working_memory=128):
        xy = TSNE(n_components=2, perplexity=32, init='pca', learning_rate='auto',
                  max_iter=1100, random_state=SEED, n_jobs=1, verbose=1).fit_transform(vectors)
    if not np.isfinite(xy).all():
        raise ValueError('Non-finite projection')
    xy -= (xy.min(axis=0) + xy.max(axis=0)) / 2
    coords = np.zeros((len(df), 2), np.int32)
    coords[df > 0] = np.rint(xy * (10000 / np.abs(xy).max())).astype(np.int32)
    output.parent.mkdir(exist_ok=True, parents=True)
    tmp = output.with_suffix('.partial.npz')
    np.savez_compressed(tmp, tags=tags, df=df, coords=coords, links=links, counts=counts)
    tmp.replace(output)
    log('Stored', output.name)


def map_id(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def attach_topics(graph, graph_path):
    """Overlay only complete topic sets from these exact graph memberships."""
    for key, catalog in graph['levels'].items():
        path = graph_path.with_name(f'topics-{key}.json')
        if not path.is_file():
            continue
        data = json.loads(path.read_text())
        if data['graphId'] != map_id(graph_path) or data['level'] != key:
            log('Ignoring stale topics', key)
            continue
        topics = data['topics']
        if len(topics) != len(catalog['groups']) or None in topics:
            log('Skipping incomplete topics', key)
            continue
        review_path = path.with_suffix('.review.json')
        if review_path.is_file():
            review = json.loads(review_path.read_text())
            if review['source'] == map_id(path):
                for number, edit in review['changes'].items():
                    i = int(number)-1
                    if not 0 <= i < len(topics):
                        raise ValueError('Invalid topic number')
                    topics[i] = edit
        catalog['named'] = sum(bool(t and t['name']) for t in topics)
        for group, topic in zip(catalog['groups'], topics):
            if topic and topic['name']:
                group['topic'] = {k: topic[k] for k in ('name', 'short_name', 'description')}
        log('Named groups', key, catalog['named'], '/', len(topics))


def attach_layouts(graph, graph_path, clusters):
    path = graph_path.with_name('group-layout.npz')
    if not path.is_file():
        return
    from group_layout import neighbors
    with np.load(path) as data:
        if data['graph_id'].item() != map_id(graph_path):
            log('Ignoring stale group layouts')
            return
        projections = {}
        for key, catalog in {**clusters, **graph['levels']}.items():
            if not np.array_equal(data[key+'_labels'], catalog['labels']):
                log('Ignoring layouts with mismatched groups', key)
                return
            sim = data[key+'_similarity']
            top = neighbors(sim)
            projections[key] = dict(
                xy=data[key+'_xy'].tolist(), centers=data[key+'_centers'].tolist(),
                nearby=[[[int(j), round(float(sim[i,j]), 5)] for j in ids]
                        for i, ids in enumerate(top)])
        graph['projections'] = projections


def embed(tags, df, path=OUTPUT, clusters=None):
    if not path.is_file():
        return ''
    with np.load(path) as data:
        if tags != data['tags'].tolist() or not np.array_equal(df, data['df']):
            raise ValueError('Tag map differs from the catalog. Run tag_map.py again.')
        xy, links, counts = data['coords'], data['links'], data['counts']
        rows = [[int(x), int(y), [[int(j), int(n)] for j, n in zip(ids, co) if j >= 0]]
                if freq else None for (x, y), ids, co, freq in zip(xy, links, counts, df)]
    script = (HERE / 'cluster_graph.js').read_text() + '\n'
    script += (HERE / 'tag_contours.js').read_text() + '\n'
    graph_path = path.with_name('graph-map.json')
    graph = 'null'
    if graph_path.is_file():
        data = json.loads(graph_path.read_text())
        if data['mapId'] != map_id(path):
            raise ValueError('Graph layout is stale. Run graph_map.py again.')
        attach_topics(data, graph_path)
        attach_layouts(data, graph_path, clusters or {})
        graph = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        graph = graph.replace('<', r'\u003c').replace('&', r'\u0026')
    script += ((HERE / 'tag_map.js').read_text()
               .replace('__MAP_DATA__', json.dumps(rows, separators=(',', ':')))
               .replace('__GRAPH_DATA__', graph))
    style = (HERE / 'tag_map.css').read_text()
    return f'<style>{style}</style>\n<script>{script}</script>'


if __name__ == '__main__':
    project()
