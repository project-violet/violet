"""Separate locked sample for the final priority tier. Never use it for fitting."""
import argparse
from contextlib import closing
from collections import defaultdict, Counter
import json,random,zlib
from review_inputs import REVIEW as REVIEW_DIR
from tag_engine import DEFAULT, compact, readonly, read, digest
from tag_audit import interval


def sample(db):
    pilot={k for k, in db.execute("select id from work where cohort!='new'")}
    new=[k for k, in db.execute("select id from work where cohort='new' order by id")]
    pilot.update(random.Random(829721).sample(new,2500))
    fp=dict(db.execute("select id,fingerprint from work"))
    seen={fp[k] for k in pilot}
    eligible=set()
    for k in sorted(fp):
        if fp[k] not in seen:
            eligible.add(k)
            seen.add(fp[k])
    pools=defaultdict(list)
    for w,c,p in db.execute('select work,concept,priority from tag order by work,concept'):
        if w in eligible:pools[p].append((w,c))
    rng=random.Random(973147)
    selected=rng.sample(pools[1],200)+rng.sample(pools[0],40)
    rng.shuffle(selected)
    out=[]
    for w,c in selected:
        t,blob=db.execute('select name,proof from tag join concept on concept.id=tag.concept where work=? and concept=?',(w,c)).fetchone()
        out.append(dict(work=w,tag=t,spans=json.loads(zlib.decompress(blob))))
    return out


def evaluate(db,rows,marks):
    assert len(marks)==len(rows) and not set(marks)-set('YN?')
    states=defaultdict(Counter)
    counts=defaultdict(lambda:defaultdict(lambda:[0,0]))
    for r,m in zip(rows,marks):
        p,proof=db.execute('select priority,proof from tag join concept on concept.id=tag.concept where work=? and name=?',(r['work'],r['tag'])).fetchone()
        assert json.loads(zlib.decompress(proof))==r['spans']
        key='priority' if p else 'provisional'
        states[key][m]+=1
        counts[key][r['work']][0]+=int(m=='Y')
        counts[key][r['work']][1]+=1
    result={}
    for k,c in states.items():
        ci=interval(counts[k])
        result[k]=dict(counts=dict(c),works=len(counts[k]),supported=c['Y']/sum(c.values()),ci95=ci)
    return result


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--show',type=int)
    ap.add_argument('--labels',action='store_true')
    args=ap.parse_args()
    path=DEFAULT/'confirmation-blind.json'
    with closing(readonly(DEFAULT/'tags.sqlite')) as db:
        if args.show:
            for i,r in enumerate(read(path),1):
                if args.show<=i<args.show+60:
                    print(i,r['tag'],'|'.join(s[max(0,a-7):b+11] for _,_,a,b,_,_,s in r['spans'][:2]))
        elif args.labels:
            h,*marks=(REVIEW_DIR/'results/engine/confirmation-labels.txt').read_text().split()
            assert digest(path)==h
            report=evaluate(db,read(path),''.join(marks))
            (DEFAULT/'confirmation.json').write_text(json.dumps(report,indent=2))
            print(report)
        else:
            payload=compact(sample(db))
            if path.exists() and path.read_text()!=payload:raise ValueError('Sample changed')
            path.write_text(payload)
            print(digest(path))
