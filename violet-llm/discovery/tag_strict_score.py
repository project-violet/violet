"""Replay the locked, text-only final evaluation."""
import zlib
import json
from contextlib import closing
from collections import Counter,defaultdict
from review_inputs import REVIEW as REVIEW_DIR
from tag_engine import DEFAULT,read,readonly,digest
from tag_audit import interval


def score(db,rows,labels):
    if len(labels)!=len(rows) or set(labels)-set('YN?'):raise ValueError('Missing vote')
    counts=defaultdict(Counter)
    clusters=defaultdict(lambda:defaultdict(lambda:[0,0]))
    names=defaultdict(set)
    for row,y in zip(rows,labels):
        k=row['work']
        strict,proof=db.execute('''SELECT p.work is not null,coalesce(p.proof,t.proof)
             from tag t left join precise p using(work,concept) join concept c on c.id=t.concept
             where t.work=? and c.name=?''',(k,row['tag'])).fetchone()
        assert json.loads(zlib.decompress(proof))==row['spans']
        group='strict' if strict else 'priority_only'
        names[group].add(row['tag'])
        counts[group][y]+=1
        clusters[group][k][0]+=int(y=='Y')
        clusters[group][k][1]+=1
    return {g:dict(counts=dict(c),works=len(clusters[g]),types=len(names[g]),
                   supported=c['Y']/sum(c.values()),ci95=interval(clusters[g]))
            for g,c in counts.items()}


if __name__=='__main__':
    path=DEFAULT/'strict-blind.json'
    h,*marks=(REVIEW_DIR/'results/engine/strict-labels.txt').read_text().split()
    assert digest(path)==h
    with closing(readonly(DEFAULT/'tags.sqlite')) as db:
        report=score(db,read(path),''.join(marks))
    (DEFAULT/'strict.json').write_text(json.dumps(report,indent=2))
    print(report)
