"""Build the small, read-only OCR exploration index used by Violet Web."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from compare import HERE, SOURCE, log, np
from tag_map import OUTPUT, attach_topics, map_id
from group_layout import neighbors
from works import CATALOG

DEFAULT = HERE.parents[1]/'violet-web/packages/backend/data/tag-map.sqlite'


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def atlas():
    graph_path = OUTPUT.with_name('graph-map.json')
    graph = json.loads(graph_path.read_text())
    if graph['mapId'] != map_id(OUTPUT):
        raise ValueError('Stale graph')
    attach_topics(graph, graph_path)
    catalog = graph['levels']['g192']
    labels, groups = catalog['labels'], catalog['groups']
    with np.load(OUTPUT) as z, np.load(OUTPUT.with_name('group-layout.npz')) as layout:
        if (layout['graph_id'].item() != map_id(graph_path)
                or layout['g192_labels'].tolist() != labels):
            raise ValueError('Stale similarity matrix')
        sim = layout['g192_similarity']
        tags, df = z['tags'].tolist(), z['df'].tolist()
        pairs = [[[int(j), int(c)] for j, c in zip(ids, co) if j >= 0]
                 for ids, co in zip(z['links'], z['counts'])]
    rows = [[*p, links] if count else None for p, links, count in zip(graph['xy'], pairs, df, strict=True)]
    # Reuse the prototype's exact color and density calculations at build time.
    script = """
    const {catalog,rows}=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
    const {hues}=require('./cluster_graph.js')(catalog,rows);
    const rings=require('./tag_contours.js')(rows,catalog.groups).map(r=>({
      group:r.group,count:r.count,tag:r.tag,loop:r.loop.map(p=>p.map(Math.round))
    }));
    process.stdout.write(JSON.stringify({hues,rings}));
    """
    shapes = json.loads(subprocess.check_output(['node', '-e', script], cwd=HERE,
                        text=True, input=encode(dict(catalog=catalog, rows=rows))))
    public_groups = []
    for k, (g, order) in enumerate(zip(groups, neighbors(sim), strict=True)):
        topic = g.get('topic', {})
        public_groups.append(dict(name=topic.get('name'), short=topic.get('short_name'),
                                  description=topic.get('description'), examples=g['label'],
                                  hue=round(shapes['hues'][k]), members=g['members'],
                                  similar=[[int(j), round(float(sim[k,j]), 5)] for j in order]))
    points = [[t, df[i], labels[i], *graph['xy'][i]] if df[i] else None for i,t in enumerate(tags)]
    initial = next((i for i,p in enumerate(points) if p and p[0]=='야구'), groups[0]['members'][0])
    return tags, df, pairs, dict(initial=initial, points=points, groups=public_groups, rings=shapes['rings'])


def build(destination, source=SOURCE, content=CATALOG):
    tags, df, pairs, payload = atlas()
    destination.parent.mkdir(parents=True, exist_ok=True)
    works = source/'lex-works-all/works.sqlite'
    lexicon = source/'lex-100k/lexicon.sqlite'
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        target = Path(tmp)/'tag-map.sqlite'
        with closing(sqlite3.connect(target, uri=True)) as db:
            for name, path in [('ocr', works), ('lex', lexicon), ('content', content)]:
                db.execute(f'ATTACH DATABASE ? AS {name}', (path.resolve().as_uri()+'?mode=ro',))
            if tags != [t for t, in db.execute('SELECT name FROM ocr.tag ORDER BY id')]:
                raise ValueError('Mismatched OCR dictionary')
            if [(i,n) for i,n in enumerate(df) if n] != list(db.execute(
                    'SELECT tag,count(*) FROM ocr.assignment GROUP BY tag ORDER BY tag')):
                raise ValueError('Mismatched frequencies')
            payload['aliases'] = [[w,i] for w,i in db.execute(
                'SELECT l.word,t.id FROM lex.lookup l JOIN ocr.tag t ON l.tag=t.name WHERE l.word<>t.name')
                if df[i]]
            db.executescript("""
                PRAGMA main.user_version=1;
                CREATE TABLE atlas(id INTEGER PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE related(tag INTEGER PRIMARY KEY, links TEXT NOT NULL);
                CREATE TABLE posting(tag INTEGER, work INTEGER, PRIMARY KEY(tag,work)) WITHOUT ROWID;
                CREATE TABLE title(id INTEGER PRIMARY KEY, name TEXT NOT NULL);
                INSERT INTO posting SELECT tag,work FROM ocr.assignment INDEXED BY by_tag ORDER BY tag,work;
                INSERT INTO title SELECT w.id,c.Title FROM ocr.work w CROSS JOIN content.HitomiColumnModel c
                    WHERE c.Id=w.id AND w.tags>0 AND c.ExistOnHitomi=1 AND c.Title IS NOT NULL;
            """)
            db.execute('INSERT INTO atlas VALUES(1,?)', (encode(payload),))
            db.executemany('INSERT INTO related VALUES(?,?)',
                           ((i,encode(pairs[i])) for i,n in enumerate(df) if n))
            db.commit()
            if db.execute('SELECT count(*) FROM posting').fetchone()[0]!=sum(df):
                raise ValueError('Missing assignments')
            if db.execute('PRAGMA main.quick_check').fetchone()[0]!='ok':
                raise ValueError('Index integrity check failed')
            log('map bytes',len(encode(payload).encode()),'groups',len(payload['groups']),
                'tags',sum(n>0 for n in df),'pairs',sum(df),'titles',db.execute('SELECT count(*) FROM title').fetchone()[0])
        target.replace(destination)
    log('Published', destination, destination.stat().st_size)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=DEFAULT)
    build(parser.parse_args().output)
