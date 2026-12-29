"""Reproducible, blinded work-tag sampling. Full proposed pool sampled before model decisions."""
from collections import defaultdict, Counter
import hashlib
import json
import random
from v4_candidates import DEST, V3, canonical, read_jsonl, write_jsonl, works, excerpt
from v4_policy import strict

EXTRA = {'legacy', 'spelling', 'fuzzy'}
COUNTS = (400, 800)
SEED = 271241
LABELS = ['근거 불충분', '근거 확인', '다른 뜻·조각', '부정·가정·요청 등', '이름·본문 외']

def key(r):
    return int(r['work_id']),r['tag']

def baseline():
    old=json.loads((V3/'by-work.json').read_text())
    return old,{k:list(dict.fromkeys(map(canonical,terms))) for k,terms in old.items()}

def sample(supplement=False):
    raw,b=baseline()
    base=[(int(k),t) for k,ts in b.items() for t in ts]
    plans={key(r):r for r in read_jsonl(DEST/'plans.jsonl')}
    assert not set(plans).intersection(base)
    rng=random.Random(SEED)
    rows=rng.sample(sorted(base),COUNTS[0])+rng.sample(sorted(plans),COUNTS[1])
    rng.shuffle(rows)
    extra=[]
    if supplement:
        known=set(rows)
        extra=[key(r) for r in read_jsonl(DEST/'context.jsonl') if
               key(r) not in known and (r['route'] in ('legacy','spelling') or
               (r['route']=='fuzzy' and r['selected']))]
        rng.shuffle(extra)
        fresh=[r for r in read_jsonl(DEST/'context.jsonl') if
               key(r) not in known and r['route'] not in EXTRA]
        confirm=[key(r) for r in fresh if strict(r)]
        held=[key(r) for r in fresh if not strict(r)]
        assert len(confirm)==754
        more=confirm+rng.sample(held,146)
        rng.shuffle(more)
        extra.extend(more)
    rows.extend(extra)
    needed=defaultdict(set)
    for k,t in rows:
        needed[k].add(t)
    cases={}
    for k,ls in works():
        if k not in needed:continue
        for t in needed[k]:
            if (k,t) in plans:
                words={e['term'] for e in plans[k,t]['evidence']}
            else:
                words={w for w in raw[str(k)] if canonical(w)==t}
            snippets=[]
            for j,l in enumerate(ls):
                x=l['text']
                for w in sorted(words):
                    if w not in x:continue
                    a=x.index(w)
                    low=max(0,j-2);high=min(len(ls),j+3)
                    full=' / '.join(r['text'] for r in ls[low:high] if r['page']==l['page'])
                    quote=excerpt(ls,j,a,w).replace('〈','').replace('〉','')
                    if not any(quote==z[0] for z in snippets):
                        snippets.append((quote,full,w))
            assert snippets,(k,t,words)
            cases[k,t]=dict(work_id=k,tag=t,snippets=snippets)
    records=[dict(id=i,**cases[kt]) for i,kt in enumerate(rows,1)]
    path=DEST/'blind.jsonl'
    if path.exists():
        before=list(read_jsonl(path))
        assert json.loads(json.dumps(records[:len(before)]))==before
    write_jsonl(path,records)
    print('samples',COUNTS,len(extra),len(needed))
    print('main digest',hashlib.sha256(b''.join(path.read_bytes().splitlines(True)[:sum(COUNTS)])).hexdigest())

def display(a,b,ids=None):
    for r in read_jsonl(DEST/'blind.jsonl'):
        i=r['id']
        if ids is None and not a<=i<=b or ids is not None and i not in ids:continue
        spans=r['snippets']
        if ids is None and len(spans)>3:spans=[spans[0],spans[1],spans[-1]]
        texts=[]
        for q,full,w in spans[:5]:
            j=q.index(w)
            texts.append(q[max(j-6,0):j+len(w)+10] if ids is None else full[:110])
        print(i,r['tag'],'/'.join(dict.fromkeys(texts)))

def labels():
    cases=list(read_jsonl(DEST/'blind.jsonl'))
    codes={}
    for line in (DEST/'reading.txt').read_text().splitlines():
        if not line.strip():continue
        code,*ids=map(int,line.split())
        assert code in range(5) and all(1<=i<=len(cases) for i in ids)
        codes.update(dict.fromkeys(ids,code))
    return {key(r):(r['id'],codes.get(r['id'],1)) for r in cases}

if __name__=='__main__':
    import sys
    sample('--supplement' in sys.argv)
