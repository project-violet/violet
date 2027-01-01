"""Compile the existing tag map and SVD basis for arbitrary web queries."""
import argparse
import hashlib
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from compare import ENGINE, log, np, read_db


def build(atlas_path, vectors, destination):
    with closing(read_db(atlas_path)) as db:
        payload = db.execute('SELECT payload FROM atlas WHERE id=1').fetchone()[0]
        points = json.loads(payload)['points']
        df = np.array([p[1] if p else 0 for p in points], dtype=np.int64)
        with np.load(vectors) as z:
            if (not np.array_equal(z['works'], df) or
                    any(p and p[0] != tag for p, tag in zip(points, z['tag'].tolist(), strict=True))):
                raise ValueError('SVD and map dictionaries differ')
            idf, basis = z['idf'], z['basis']
        actual = list(db.execute('SELECT tag,count(*) FROM posting GROUP BY tag ORDER BY tag'))
        if actual != [(i, int(n)) for i, n in enumerate(df) if n]:
            raise ValueError('Invalid posting frequencies')
        posts = np.fromiter((row[0] for row in db.execute('SELECT work FROM posting ORDER BY tag,work')),
                            dtype='<u4', count=int(df.sum()))
    ids = np.unique(posts)
    if not len(ids) or ids[0] == 0:
        raise ValueError('Invalid work IDs')
    postings = np.searchsorted(ids, posts).astype('<u4')
    del posts
    # Convert tag-major postings to work-major order only during projection.
    order = np.argsort(postings, kind='stable')
    tags = np.repeat(np.arange(len(points), dtype=np.int32), df)[order]
    del order
    offsets = np.r_[0, np.bincount(postings).cumsum()]
    inv_norm = 1 / np.sqrt(np.add.reduceat(idf[tags] ** 2, offsets[:-1]))
    # Same centering as works.Corpus. Keep all editions, one vector per work.
    projection = idf[:, None] * basis
    projection -= (df.astype(np.float64) @ projection / df.sum()).astype(np.float32)
    dense = np.empty((len(ids), basis.shape[1]), dtype='<f4')
    for i in range(0, len(ids), 1024):
        j = min(len(ids), i + 1024)
        block = projection[tags[offsets[i]:offsets[j]]]
        dense[i:j] = np.add.reduceat(block, offsets[i:j] - offsets[i], axis=0)
    dense /= np.maximum(np.linalg.norm(dense, axis=1, keepdims=True), 1e-12)
    arrays = dict(ids=ids, postings=postings, idf=idf, inv_norm=inv_norm, projection=projection, dense=dense)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp) / 'tag-search.sqlite'
        with closing(sqlite3.connect(stage)) as out:
            out.executescript('''
                PRAGMA user_version=1;
                CREATE TABLE metadata(digest TEXT, works INTEGER, dimensions INTEGER);
                CREATE TABLE arrays(name TEXT PRIMARY KEY, data BLOB NOT NULL);
            ''')
            out.execute('INSERT INTO metadata VALUES(?,?,?)',
                        (hashlib.sha256(payload.encode()).hexdigest(), len(ids), dense.shape[1]))
            for key, array in arrays.items():
                if not np.isfinite(array).all():
                    raise ValueError('Invalid array ' + key)
                data = np.ascontiguousarray(array, dtype='<u4' if key in ('ids', 'postings') else '<f4')
                out.execute('INSERT INTO arrays VALUES(?,?)', (key, memoryview(data)))
            out.commit()
            if out.execute('PRAGMA quick_check').fetchone() != ('ok',):
                raise ValueError('Search index integrity check failed')
        stage.replace(destination)
    log('Indexed', len(ids), 'works,', len(postings), 'assignments,', dense.shape[1], 'dimensions,', destination.stat().st_size, 'bytes')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--map', type=Path, default=ENGINE/'tag-map.sqlite')
    parser.add_argument('--vectors', type=Path, default=ENGINE/'lex-similarity-v1/svd128.npz')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    build(args.map, args.vectors, args.output or args.map.with_name('tag-search.sqlite'))
