"""Freeze a reproducible OCR audit before reading any model votes."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import statistics
from contextlib import closing

from tag_engine import DEFAULT, readonly, evidence, compact, read


def sample(db):
    known=set(row[0] for row in db.execute("select fingerprint from work where cohort!='new'"))
    fresh=[row[0] for row in db.execute("select id from work where cohort='new' order by id")]
    if len(fresh)<2500:raise ValueError('Build the pilot first')
    # The same fixed ID draw as the pilot, even after a full run.
    fresh=random.Random(829721).sample(fresh,2500) if len(fresh)>2500 else fresh
    pools=defaultdict(list)
    for work in sorted(fresh):
        fp=db.execute('SELECT fingerprint FROM work WHERE id=?',(work,)).fetchone()[0]
        if fp in known:continue
        known.add(fp)
        for concept,state in db.execute('SELECT concept,state FROM decision WHERE work=? ORDER BY concept',(work,)):
            pools[state].append((work,concept))
    rng=random.Random(391042)
    trials=[]
    for state,n in [('accept',200),('review',40),('reject',10)]:
        trials.extend(rng.sample(pools[state],n))
    rng.shuffle(trials)
    rows=[]
    for w,c in trials:
        name,blob,anchors=db.execute('''SELECT name,snippets,anchors FROM decision d
              JOIN work w ON w.id=d.work JOIN concept c ON c.id=d.concept
              WHERE d.work=? AND d.concept=?''',(w,c)).fetchone()
        rows.append(dict(work=w,tag=name,anchors=evidence(blob,anchors)))
    return rows


def interval(samples):
    # Cluster bootstrap: resample entire works, retaining all inspected pairs.
    rng=random.Random(4402)
    values=list(samples.values())
    scores=[]
    for _ in range(4000):
        picked=rng.choices(values,k=len(values))
        scores.append(sum(y for y,n in picked)/sum(n for y,n in picked))
    scores.sort()
    return [round(scores[i],4) for i in (99,3899)]


def score(db,rows,labels):
    if len(labels)!=len(rows) or set(labels)-set('YN?'):raise ValueError('Expected Y/N/? per row')
    groups=defaultdict(Counter)
    clusters=defaultdict(lambda:defaultdict(lambda:[0,0]))
    for r,mark in zip(rows,labels):
        state,blob,anchors=db.execute('''SELECT state,snippets,anchors FROM decision d
            JOIN work w ON w.id=d.work JOIN concept c ON c.id=d.concept
            WHERE d.work=? AND c.name=?''',(r['work'],r['tag'])).fetchone()
        assert evidence(blob,anchors)==r['anchors']
        groups[state][mark]+=1
        pair=clusters[state][r['work']]
        pair[0]+=mark=='Y'
        pair[1]+=1
    return {state:dict(counts=dict(v),works=len(clusters[state]),
                       supported=v['Y']/sum(v.values()),ci95=interval(clusters[state]))
            for state,v in groups.items()}


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--db',type=Path,default=DEFAULT/'engine.sqlite')
    ap.add_argument('--labels',type=Path)
    ap.add_argument('--show',type=int)
    args=ap.parse_args()
    path=args.db.parent/'blind.json'
    with closing(readonly(args.db)) as db:
        if args.show:
            for i,r in enumerate(read(path),1):
                if args.show<=i<args.show+50:
                    print(i,r['tag'],' | '.join(e['text'][max(0,e['start']-9):e['end']+15] for e in r['anchors'][:2]))
        elif args.labels:
            h,*marks=args.labels.read_text().split()
            assert hashlib.sha256(path.read_bytes()).hexdigest()==h
            report=score(db,read(path),''.join(marks))
            print(report)
            (path.parent/'audit.json').write_text(json.dumps(report,indent=2))
        else:
            payload=compact(sample(db)).encode()
            if path.exists() and path.read_bytes()!=payload:raise ValueError('Audit changed')
            path.write_bytes(payload)
            print(hashlib.sha256(payload).hexdigest())
