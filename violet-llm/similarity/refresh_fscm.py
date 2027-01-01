"""Stage a new append-only FSCM release and optionally switch the local current link."""
import argparse
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from append_fscm import BASE, digest, update

ROOT = BASE / 'outputs/discovery'
CURRENT = ROOT / 'current'
HERE = BASE / 'similarity'
BACKEND = BASE.parent / 'violet-web/packages/backend'

# Include committed WAL rows without copying a live SQLite file or any user database.
BACKUP = """
const fs = require('node:fs'), {pipeline} = require('node:stream/promises');
const Database = require('better-sqlite3');
(async () => {
  const dir = fs.mkdtempSync('/tmp/violet-catalog-');
  const db = new Database(process.env.DATA_DB_PATH, {readonly:true, fileMustExist:true});
  try {
    const path = dir+'/snapshot.db';
    await db.backup(path, {progress: () => 2048});
    await pipeline(fs.createReadStream(path), process.stdout);
  } finally {
    db.close();
    fs.rmSync(dir, {recursive:true, force:true});
  }
})().catch(e => {console.error(e); process.exitCode=1});
"""


def copy_catalog(output, catalog, container):
    if output.exists():
        raise FileExistsError(output)
    if catalog:
        with closing(sqlite3.connect(catalog.resolve().as_uri()+'?mode=ro',uri=True)) as source:
            with closing(sqlite3.connect(output)) as target:
                source.backup(target)
    else:
        with output.open('xb') as dst:
            subprocess.run(['docker','exec',container,'node','-e',BACKUP],stdout=dst,check=True)
    with closing(sqlite3.connect(output)) as db:
        db.execute('PRAGMA journal_mode=DELETE')
        if db.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise ValueError('Invalid catalog')
        print('Catalog rows and maximum ID:', db.execute('SELECT count(*),max(Id) FROM HitomiColumnModel').fetchone())


def validate(root):
    summary = json.loads((root/'lex-works-all/summary.json').read_text())
    coverage = json.loads((root/'lex-neighbors-v1/coverage.json').read_text())
    if (summary['works'],summary['matched_works']) != (coverage['works'],coverage['tagged']):
        raise ValueError('Recommendation coverage mismatch')
    with closing(sqlite3.connect((root/'tag-map.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
        for name,p in [('ocr','lex-works-all/works.sqlite'),('rec','lex-neighbors-v1/explore.sqlite'),
                       ('catalog','data.db')]:
            db.execute(f'ATTACH DATABASE ? AS {name}',((root/p).as_uri()+'?mode=ro',))
        if db.execute('SELECT count(*) FROM posting').fetchone()[0] != summary['pairs']:
            raise ValueError('Posting count mismatch')
        missing = db.execute('SELECT count(*) FROM ocr.work w LEFT JOIN catalog.HitomiColumnModel c '
                             'ON c.Id=w.id WHERE c.Id IS NULL').fetchone()[0]
        if missing:
            raise ValueError(f'Catalog missing {missing} OCR works. Check the metadata source.')
        if db.execute('SELECT 1 FROM ocr.work w LEFT JOIN rec.work r ON r.id=w.id '
                      'WHERE r.id IS NULL OR r.tags!=w.tags OR (w.tags>0)!=(r.profile IS NOT NULL) LIMIT 1').fetchone():
            raise ValueError('Inconsistent recommendation profiles')
        if db.execute('SELECT 1 FROM rec.neighbor GROUP BY profile,mode '
                      'HAVING count(*)<>10 OR count(DISTINCT candidate)<>10 LIMIT 1').fetchone():
            raise ValueError('Incomplete or duplicate neighbors')
        atlas = json.loads(db.execute('SELECT payload FROM atlas WHERE id=1').fetchone()[0])
        points, groups = atlas['points'], atlas['groups']
        members = [i for k,g in enumerate(groups) for i in g['members'] if points[i][2]==k]
        if (sorted(members) != [i for i,p in enumerate(points) if p]
                or len(members)!=summary['matched_tags'] or sum(p[1] for p in points if p)!=summary['pairs']):
            raise ValueError('Tag coverage mismatch')
        titles = db.execute('SELECT count(*) FROM title').fetchone()[0]
        expected = db.execute('SELECT count(*) FROM ocr.work w JOIN catalog.HitomiColumnModel c ON w.id=c.Id '
                              'WHERE w.tags>0 AND c.ExistOnHitomi=1 AND c.Title IS NOT NULL').fetchone()[0]
        if titles!=expected:
            raise ValueError('Title coverage mismatch')
        print('Validated',len(members),'tags,',len(groups),'clusters,',titles,'searchable titles')


def build(previous, root):
    env = dict(os.environ,VIOLET_ENGINE_DIR=str(root),VIOLET_OCR_SNAPSHOT=str(root),
               VIOLET_CATALOG_PATH=str(root/'data.db'),DATA_DB_PATH=str(root/'data.db'))
    for key,paths in [('PYTHONPATH',['graph-deps','map-deps']), ('NODE_PATH',['graph-tools/node_modules'])]:
        local = [str(BASE/'.runtime'/p) for p in paths if (BASE/'.runtime'/p).is_dir()]
        env[key] = os.pathsep.join(local+([env[key]] if env.get(key) else []))
    def run(*args, cwd=HERE):
        subprocess.run(args,env=env,cwd=cwd,check=True)
    def py(name,*args):
        run(sys.executable,'-Bu',name+'.py',*args)
    for name in ('build','evaluate','explore','cluster','rank_all','benchmark_works','tag_map'):
        py(name)
    py('refresh_groups',previous/'lex-neighbors-v1')
    py('group_layout')
    py('publish_local')
    py('web_atlas','--output',root/'tag-map.sqlite')
    py('web_search')
    run('node','test_explore.js',root/'lex-similarity-v1/index.html')
    for test in ('test_works.js','test_cluster_graph.js'):
        run('node',test,root/'lex-neighbors-v1/index.html')
    if (BACKEND/'dist/services/suggestion-engine.js').exists():
        env['WEB'] = str(BACKEND/'dist/services')
        run('node','--input-type=module','-e',
            'const {getContentDb}=await import(process.env.WEB+"/content-db.js");'
            'const {buildSuggestionCache}=await import(process.env.WEB+"/suggestion-engine.js");'
            'buildSuggestionCache(getContentDb());',cwd=root)
    validate(root)


def activate(path, expected, link=CURRENT):
    if (link.exists() and not link.is_symlink()) or link.resolve() != expected.resolve():
        raise ValueError('Current snapshot changed during update')
    path = path.resolve(strict=True)
    with TemporaryDirectory(dir=link.parent) as tmp:
        stage = Path(tmp)/'current'
        stage.symlink_to(os.path.relpath(path,link.parent.resolve()),target_is_directory=True)
        stage.replace(link)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fscm',type=Path)
    parser.add_argument('--previous',type=Path,default=CURRENT if CURRENT.exists() else ROOT/'engine')
    catalog = parser.add_mutually_exclusive_group(required=True)
    catalog.add_argument('--catalog',type=Path)
    catalog.add_argument('--container',help='Local Violet Web container with DATA_DB_PATH set')
    parser.add_argument('--activate',action='store_true',help='Replace the current link after validation')
    args = parser.parse_args()
    previous = args.previous.resolve(strict=True)
    expected = CURRENT.resolve()
    if args.activate and CURRENT.exists() and previous!=expected:
        parser.error('The active snapshot must be the base of an activated refresh')
    ROOT.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=ROOT) as tmp:
        stage = Path(tmp)/'snapshot'
        if not update(previous,args.fscm,stage):
            return
        copy_catalog(stage/'data.db',args.catalog,args.container)
        build(previous,stage)
        sha = json.loads((stage/'lex-works-all/summary.json').read_text())['scan']['source']
        if digest(args.fscm)!=sha:
            raise ValueError('FSCM changed during rebuild')
        release = ROOT/('refresh-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+sha[:8])
        stage.rename(release)
    if args.activate:
        activate(release,expected)
    print('Activated' if args.activate else 'Staged',release)


if __name__=='__main__':
    main()
