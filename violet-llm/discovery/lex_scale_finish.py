"""Post-classification spelling retrieval and graph generation in the 100k sandbox."""
from collections import Counter
from contextlib import closing
from pathlib import Path
import json, random, time
from lex_scale import (N, SLOTS, ROOT, BASE, Runner, compact, save, read, digest, readonly, mapped_server)
from lex_scale_candidates import iterate, retrieve
from lex_stage4 import ask, COPY, VERIFY, edit
from lex_stage4_score import propose
from lex_judge import PAIR
from lex_graph import VECTORS, OLD, ROOT as GRAPH, nearest, pair, PROMPT, CODES, reverse, suffix
from lex_graph_direction import request, implication, eligible

def repair(run,rows,data):
    report=ROOT/'retrieval.json'
    if not report.exists():retrieve(rows)
    if read(report)['source']!=digest(ROOT/'ranked.json'):raise ValueError('Different candidate inventory')
    with closing(readonly(BASE)) as db:
        names={w for w, in db.execute('select tag from concept where active')}
    todo=[]
    top={}
    registered={}
    for w,(_,_,options) in iterate(rows):
        check=data[w]['spelling'] or data[w]['held']
        if check or (not options and len(w)>=3):todo.append(w)
        if options and (check or options[0][2]):
            top[w]=options[0][0]
            if options[0][2]:registered[w]=top[w]
    order=list(top)
    random.Random(40427).shuffle(order)
    votes=run.batch('spelling-pairs',[sorted([w,top[w]]) for w in order],PAIR,'VSRD')
    batch={w:dict(target=top[w],vote=k) for w,k in zip(order,votes)}
    save('spelling-pairs.json',batch)
    jobs=((ask(COPY,'입력: '+w+'\n출력:', '[가-힣]{2,9}',18),'text') for w in todo)
    copies=dict(zip(todo,run.run('spelling-copy',jobs,len(todo))))
    save('copies.json',copies)
    checks=set(registered.items())
    checks.update((w,t) for w,t in copies.items() if edit(w,t))
    checks=sorted(checks)
    jobs=((ask(VERIFY,w+' → '+t,'[01]'),'bit') for w,t in checks)
    verified=dict(zip(checks,run.run('spelling-verify',jobs,len(checks))))
    # All retrieved alternatives are saved in retrieval/. Only decisions go in this file.
    result={}
    for w,(trim,compound,opts) in iterate(rows):
        d=data[w]
        raw=dict(known=bool(rows[w][4]),works=rows[w][1],stage3=d['pred'],held=d['held'],
                 spelling=d['spelling'],trim=trim,options=[dict(target=t,method=k,registered=b) for t,k,b,_ in opts])
        voted=dict(target=registered[w],verify=verified[w,registered[w]]) if w in registered else {}
        t=copies.get(w,'')
        extra=dict(copy=t,verify=verified.get((w,t),''),registered=t in names)
        p=propose(w,raw,dict(pick='',choices=[],verify=''),extra,
                  compound if d['pred']!='T' else [],voted,batch.get(w,{}))
        result[w]={k:p[k] for k in ('trim','compound','direct','confirm_copy','legacy','top',
                                    'top_vote','batch_vote','verified','pool','flags','status')}
    assert len(result)==len(data)==len(rows)
    save('stage4.json',result)
    print('spelling review pool',Counter(r['status'] for r in result.values()),flush=True)

def vectors(words):
    import numpy as np
    names=set(words)
    sources={}
    for folder in [VECTORS,OLD,GRAPH]:
        tags=read(folder/'tags.json')
        mat=np.load(folder/'vectors.npy',mmap_mode='r')
        assert mat.shape==(len(tags),1024)
        for i,(w,_) in enumerate(tags):
            if w in names:sources.setdefault(w,mat[i])
    missing=sorted(names-set(sources))
    if missing:
        import relation_embed
        folder=ROOT/'embedding'
        folder.mkdir(exist_ok=True)
        dest=folder/'vectors.npy'
        tags=[[t,''] for t in missing]
        if dest.exists():
            if read(folder/'tags.json')!=tags:raise ValueError('Stale embeddings')
            try:np.load(dest,mmap_mode='r')
            except (ValueError,OSError,EOFError):dest.replace(folder/'incomplete.npy')
        if not dest.exists():
            save('embedding/tags.json',tags)
            before=relation_embed.OUT
            try:
                relation_embed.OUT=folder
                relation_embed.embed()
            finally:relation_embed.OUT=before
        mat=np.load(dest,mmap_mode='r')
        assert mat.shape==(len(tags),1024)
        for i,t in enumerate(missing):sources[t]=mat[i]
    mat=np.stack([sources[w] for w in words])
    assert np.isfinite(mat).all() and np.allclose(np.linalg.norm(mat,axis=1),1,atol=.0001)
    return mat,len(missing)

def graph_inputs(rows,data):
    with closing(readonly(BASE)) as db:
        active={t for t, in db.execute('select tag from concept where active')}
    new={t for t,d in data.items() if d['pred']=='T' and not rows[t][4]}-active
    names=sorted(active|new)
    mat,missing=vectors(names)
    ranks=nearest(names,mat)
    # Save neighbors for every proposal. Judge relations only where BOTH
    # endpoints have survived dictionary review, including incumbent children.
    from lex_scale_links import accepted, expanded
    screened=accepted(rows,data)-active
    todo=expanded(active,screened)
    permitted=active|screened
    pool={}
    pairs=set()
    for w in sorted(new):
        tails=[w[i:] for i in range(1,len(w)-1) if w[i:] in ranks]
        pool[w]=[ranks[w],tails]
        pairs.update(pair(w,t) for t in [*ranks[w],*tails])
        if w not in screened:continue
        best=next((t for t in ranks[w] if t in active),None)
        if best:todo.setdefault(pair(w,best),'vector')
        peer=next((t for t in ranks[w] if t in screened),None)
        if peer and next((t for t in ranks[peer] if t in screened),None)==w:
            todo.setdefault(pair(w,peer),'new')
    pairs.update(todo)
    assert all(a in permitted and b in permitted for a,b in todo)
    save('neighbors.json',pool)
    idx={w:i for i,w in enumerate(names)}
    selected=[dict(a=a,b=b,source=key,cos=round(float(mat[idx[a]] @ mat[idx[b]]),6))
              for (a,b),key in sorted(todo.items())]
    rng=random.Random(561782)
    for r in selected:
        if rng.randrange(2):r['a'],r['b']=r['b'],r['a']
    rng.shuffle(selected)
    save('graph-input.json',selected)
    counts=dict(words=len(names),new=len(new),screened=len(screened),embedded=missing,generated=len(pairs),selected=len(selected),
                routes=Counter(r['source'] for r in selected))
    save('graph-counts.json',counts)
    print('graph',counts,flush=True)
    return selected

def judge_graph(run,selected):
    terms=[[r['a'],r['b']] for r in selected]
    front=run.batch('graph-forward',terms,PROMPT,CODES)
    back=run.batch('graph-reverse',[ts[::-1] for ts in terms],PROMPT,CODES)
    for r,u,v in zip(selected,front,back):
        r.update(forward=u,reverse=reverse(v),both=u if u==reverse(v) else '-',direction='-')
    tasks=[(i,k) for i,r in enumerate(selected) if eligible(r) for k in ('ab','ba')]
    random.Random(90891).shuffle(tasks)
    jobs=((request(*[selected[i][c] for c in k]),'bit') for i,k in tasks)
    bits=run.run('graph-direction',jobs,len(tasks))
    for (i,k),bit in zip(tasks,bits):selected[i][k]=bit
    for r in selected:
        if 'ab' in r:r['direction']=implication(r['ab'],r['ba'])
    save('stage5.json',selected)

def graph(db,rows,data):
    save('status.json',dict(stage='embedding',started=time.time()))
    selected=graph_inputs(rows,data)
    with mapped_server(ROOT,slots=SLOTS,checkpoints=4) as post:
        judge_graph(Runner(db,post),selected)

def export():
    from lex_scale_export import build
    build()
