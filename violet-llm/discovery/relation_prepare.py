"""Collect anchored OCR examples and candidate signals locally."""
from tag_normalize import ROOT, DEFAULT, FINAL, read, compact, readonly
from tag_engine import evidence
from collections import Counter,defaultdict
from itertools import combinations
import json, math,random,sys,time
OUT=DEFAULT/'relations500'
OUT.mkdir(parents=True, exist_ok=True)
def save(name,obj):
    (OUT/name).write_text(compact(obj))

def collect():
    db=readonly(DEFAULT/'engine.sqlite')
    cat={i:(t,k) for i,t,k in db.execute('select id,name,category from concept order by name')}
    save('tags.json',list(cat.values()))
    counts=Counter()
    best=defaultdict(list)
    for w,i,state,hits,score,anchors in db.execute('select work,concept,state,hits,importance,anchors from decision'):
        counts[i]+=1
        rank=(state=='accept',state!='reject',min(4,hits),score)
        pool=best[i]
        if len(pool)<6 or rank>pool[-1][0]:
            pool.append((rank,w,anchors))
            pool.sort(reverse=True)
            del pool[6:]
    rows=defaultdict(list)
    for i,items in best.items():
        for _,w,a in items:rows[w].append((i,a))
    ctx={t:[] for t,k in cat.values()}
    for w in sorted(rows):
        blob=db.execute('select snippets from work where id=?',(w,)).fetchone()[0]
        for i,a in rows[w]:
            t=cat[i][0]
            if len(ctx[t])>=4:continue
            e=evidence(blob,a)[0]
            line=e['text'][max(0,e['start']-18):e['end']+18].strip()
            if line and not any(r[1]==line for r in ctx[t]):ctx[t].append([w,line,e['line']])
    save('context.json',ctx)
    save('counts.json',{t:counts[i] for i,(t,k) in cat.items()})
    print('contexts',Counter(map(len,ctx.values())),flush=True)
    # One vote per work. Prefer reviewed final labels where available.
    works=read(DEFAULT/'broad-by-work.json')
    works.update(read(FINAL/'by-work.json'))
    co=Counter();freq=Counter()
    for labels in works.values():
        tags=sorted(set(labels))
        freq.update(tags)
        co.update(combinations(tags,2))
    save('freq.json',freq)
    save('co.json',[[a,b,n] for (a,b),n in co.items() if n>=2])
    print(len(co),len(freq))
if __name__=='__main__':collect()
