"""Inspect proposed pairs offline and record explicit, directional review decisions."""
import sys
from lex_scale import BASE, ROOT, readonly, read
from contextlib import closing
from lex_scale_export import REVIEW,editorial
from lex_graph import pair

def groups():
    with closing(readonly(BASE)) as db:
        active={t for t, in db.execute('select tag from concept where active')}
    pools={}
    for r in read(ROOT/'graph-input.json'):
        a,b=r['a'],r['b']
        if (b not in active,a in active)>(a not in active,b in active) or ((a in active)==(b in active) and (len(b),b)>(len(a),a)):
            a,b=b,a
        if r['source']=='suffix' and len(a)<len(b):a,b=b,a
        pools.setdefault(r['source'],[]).append((a,b))
    for k in pools:pools[k].sort(key=lambda v:(v[1][::-1],v[0]))
    return active,pools

def display(group,lo,hi):
    old,pools=groups()
    fmt=lambda t:t+('*' if t in old else '')
    if group=='suffix':
        tail=None
        out=''
        for i,(a,b) in enumerate(pools[group][lo:hi],lo):
            if tail!=b:
                out+='\n'+b+':'
                tail=b
            out+=' '+str(i)+a[:-len(b)]
        print(out)
    else:print(' '.join(f'{i}{fmt(a)}/{fmt(b)}' for i,(a,b) in enumerate(pools[group][lo:hi],lo)))

def decide(group,label,ids):
    old,pools=groups()
    pairs=editorial(read(ROOT/'ranked.json'))[2]
    add=[]
    for entry in ids.split():
        flip=entry.startswith('~')
        first,_,last=entry.lstrip('~').partition('-')
        for i in range(int(first),int(last or first)+1):
            a,b=pools[group][i]
            if flip:a,b=b,a
            if label=='syn' and a in old:raise ValueError((i,a))
            key=pair(a,b)
            if key in pairs:raise ValueError(key)
            pairs[key]=True
            add.append(f'{label}\t{a}\t{b}\n')
    with REVIEW.open('a') as f:f.writelines(add)
    print('Added',len(add))
if __name__=='__main__':
    if sys.argv[1]=='show':display(sys.argv[2],*map(int,sys.argv[3:]))
    else:decide(*sys.argv[1:])
