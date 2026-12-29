"""Standalone offline CPU tagging engine. See engine.md for the CLI and schema."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess
import tempfile
import time
import zlib

from architecture_replay import DATA, HERE, V4, FINAL, SAMPLE, read
from tag_policy import CLUES, SHORT, Line, concept_id, decide, prior, vocabulary

DEFAULT = DATA/'engine'
SOURCE = Path.home()/'Downloads/merged-0.fscm'
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS concept(id INTEGER PRIMARY KEY, name TEXT UNIQUE, category TEXT);
CREATE TABLE IF NOT EXISTS form(word TEXT PRIMARY KEY, concept INTEGER, kind TEXT, fuzzy INTEGER);
CREATE TABLE IF NOT EXISTS work(id INTEGER PRIMARY KEY, lines INTEGER, fingerprint TEXT, cohort TEXT,
                              snippets BLOB);
CREATE TABLE IF NOT EXISTS decision(
 work INTEGER, concept INTEGER, state TEXT, route TEXT, reason TEXT,
 strength INTEGER, importance INTEGER, hits INTEGER, pages INTEGER, anchors TEXT,
 PRIMARY KEY(work, concept)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS vote(
 cache_key TEXT PRIMARY KEY, outcome TEXT, anchor INTEGER, response TEXT);
CREATE TABLE IF NOT EXISTS assessment(
 work INTEGER, concept INTEGER, cache_key TEXT, PRIMARY KEY(work,concept)) WITHOUT ROWID;
"""
INDEX = """CREATE INDEX IF NOT EXISTS accepted ON decision(concept,importance DESC,work)
           WHERE state='accept'"""


def compact(x):
    return json.dumps(x,ensure_ascii=False,separators=(',',':'))


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for buf in iter(lambda:f.read(4*1024*1024),b''):
            h.update(buf)
    return h.hexdigest()


def readonly(path):
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)


def signature(src,terms,profile):
    inputs=[HERE/p for p in ('tag_engine.py','tag_scan.rs','v4_match.rs','tag_policy.py',
            'v4_policy.py','recovery_rules.py','transfer_tags.py','implicit_check.py','implicit_tags.py')]
    inputs += [HERE/'../../violet-message-search/src/displant.rs', V4/'confusion.tsv', SAMPLE, V4/'ids']
    return {'source':digest(src), 'policy':hashlib.sha256(compact([digest(p) for p in inputs]).encode()).hexdigest(),
            'vocabulary':hashlib.sha256(compact([vars(t) for t in terms]).encode()).hexdigest(),
            'profile':hashlib.sha256(compact(sorted(profile.items())).encode()).hexdigest()}


def cohorts():
    dev=set(map(int,(V4/'ids').read_text().split()))
    with SAMPLE.open() as f:
        next(f)
        known={int(line.split('\t',1)[0]) for line in f}
    return dev,known


def init(db,identity,terms):
    db.execute('PRAGMA cache_size=-32768')
    db.execute('PRAGMA temp_store=FILE')
    tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if tables and 'meta' not in tables:
        raise ValueError('Not a tag engine workspace')
    if tables and db.execute("SELECT value FROM meta WHERE key='identity'").fetchone() != (compact(identity),):
        raise ValueError('Input, dictionary or policy changed. Use a new --db for a separate version.')
    if tables:return
    db.executescript(SCHEMA)
    with db:
        db.execute("INSERT INTO meta VALUES('identity',?)",(compact(identity),))
        db.executemany('INSERT INTO concept VALUES(?,?,?)',
                       [(concept_id(t.tag),t.tag,t.category) for t in terms if t.word==t.tag])
        db.executemany('INSERT INTO form VALUES(?,?,?,?)',
                       [(t.word,concept_id(t.tag),t.kind,t.fuzzy) for t in terms])


def stream(cmd):
    with subprocess.Popen(cmd,stdout=subprocess.PIPE,text=True,encoding='utf-8') as proc:
        count=0
        done=False
        try:
            for row in proc.stdout:
                cols=row.rstrip('\n').split('\t',5)
                if cols[0]=='W':
                    _,work,size,fp=cols
                    lines={}
                    matches={}
                elif cols[0]=='E':
                    count+=1
                    yield int(work),int(size),fp,lines,matches
                elif cols[0]=='DONE':
                    if int(cols[1])!=count:raise ValueError('Incomplete stream')
                    done=True
                else:
                    j,page,conf,raw,hits,text=cols
                    j=int(j)
                    lines[j]=Line(int(page),float(conf),raw=='1',text)
                    if hits:matches[j]=[tuple(map(int,h.split(','))) for h in hits.split()]
            if proc.wait() or not done:raise RuntimeError('FSCM scan aborted')
        finally:
            if proc.poll() is None:proc.terminate()


def insert(db, work, size, fp, cohort, lines, decisions, ids):
    keep=set()
    batch=[]
    for tag,(state,route,reason,strength,importance,hits,pages,anchors) in decisions.items():
        for j,a,b in anchors:
            if not 0<=a<b<=len(lines[j].text):raise ValueError('Invalid OCR span')
            keep.update(k for k in (j-1,j,j+1) if k in lines and lines[k].page==lines[j].page)
        batch.append((work,ids[tag],state,route,reason,strength,importance,hits,pages,compact(anchors)))
    packed={j:(lines[j].page,lines[j].confidence,int(lines[j].raw),lines[j].text) for j in sorted(keep)}
    db.execute('INSERT INTO work VALUES(?,?,?,?,?)',
               (work,size,fp,cohort,zlib.compress(compact(packed).encode(),1)))
    db.executemany('INSERT INTO decision VALUES(?,?,?,?,?,?,?,?,?,?)',batch)


def evidence(blob,anchors):
    lines=json.loads(zlib.decompress(blob))
    out=[]
    for j,a,b in json.loads(anchors):
        page,confidence,raw,text=lines[str(j)]
        context=[lines[str(n)][3] for n in (j-1,j,j+1)
                 if str(n) in lines and lines[str(n)][0]==page]
        out.append(dict(page=page,line=j,start=a,end=b,match=text[a:b],ocr=confidence,
                        source='raw' if raw else 'decoded',text=text,context=context))
    return out


def build(args):
    start=time.monotonic()
    terms=vocabulary(read(args.extra) if args.extra else ())
    profile=prior()
    ids={t.tag:concept_id(t.tag) for t in terms}
    dev,known=cohorts()
    args.db.parent.mkdir(exist_ok=True,parents=True)
    identity=signature(args.source,terms,profile)
    with closing(sqlite3.connect(args.db)) as db, tempfile.TemporaryDirectory() as tmpdir:
        init(db,identity,terms)
        tmp=Path(tmpdir)
        (tmp/'terms').write_text(''.join(f'{t.word}\t{int(t.fuzzy)}\n' for t in terms)
                                +''.join(f'{w}\tc\n' for w in CLUES[:-len(SHORT)]))
        subprocess.run(['rustc','--edition','2021','-O',HERE/'tag_scan.rs','-o',tmp/'scan'],check=True)
        cmd=[tmp/'scan',args.source,tmp/'terms',V4/'confusion.tsv',tmp/'ids']
        (tmp/'ids').write_text('')
        universe=set(map(int,subprocess.check_output(cmd+['list'],text=True).split()))
        processed={r[0] for r in db.execute('SELECT id FROM work')}
        target=universe
        if args.scope=='sample':target=dev
        if args.scope=='pilot':
            other=sorted(universe-known)
            target=known | set(random.Random(829721).sample(other,min(2500,len(other))))
        if not target<=universe:raise ValueError('Sample IDs missing from source')
        todo=target-processed
        if args.limit:todo=set(sorted(todo)[:args.limit])
        print('source',len(universe),'completed',len(processed),'pending',len(todo),flush=True)
        if todo:
            (tmp/'ids').write_text(''.join(f'{k}\n' for k in sorted(todo)))
            counts=Counter()
            with closing(stream(cmd+['include'])) as records:
                for n,(work,size,fp,lines,matches) in enumerate(records,1):
                    todo.remove(work)
                    cohort='dev' if work in dev else 'legacy' if work in known else 'new'
                    results=decide(lines,matches,terms,profile)
                    insert(db,work,size,fp,cohort,lines,results,ids)
                    counts.update(row[0] for row in results.values())
                    if n%100==0:
                        db.commit()
                        if shutil.disk_usage(args.db.parent).free<2*1024**3:
                            raise RuntimeError('Low disk space. Work saved.')
                    if n%2500==0:
                        print(n,round(time.monotonic()-start,1),dict(counts),flush=True)
            if todo:raise ValueError('Missing work frames')
            db.commit()
        with db:
            db.execute(INDEX)
            db.execute("INSERT OR REPLACE INTO meta VALUES('universe',?)",(str(len(universe)),))
            db.execute("INSERT OR REPLACE INTO meta VALUES('complete',?)",
                       (str(int(db.execute('SELECT count(*) FROM work').fetchone()[0]==len(universe))),))
        print('elapsed',round(time.monotonic()-start,2),'seconds',flush=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source',type=Path,default=SOURCE)
    ap.add_argument('--db',type=Path,default=DEFAULT/'engine.sqlite')
    ap.add_argument('--extra',type=Path,help='Additional forms in JSON')
    ap.add_argument('--scope',choices=('sample','pilot','all'),default='sample')
    ap.add_argument('--limit',type=int,help='Stop after N new works')
    args=ap.parse_args()
    if args.limit is not None and args.limit<1:ap.error('limit must be positive')
    build(args)


if __name__=='__main__':main()
