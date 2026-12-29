"""Build fixed-cohort outputs. No model calls. Keep votes and audit outcomes separate."""
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import statistics
from v4_candidates import DEST, V3, canonical, legacy, difference, read_jsonl, works
from v4_audit import EXTRA, COUNTS, LABELS, key, labels, baseline
from v4_policy import automatic, strict, NON_TAGS

ROUTES={'dictionary':'보류 사전','alias':'표기 통합','legacy':'받침 복원','spelling':'지정 오타','fuzzy':'학습 자모'}
MAIN='f12e6fc3db2b6b431c53d167faea0b78160477e74096f7523e225da21005403e'

def write(name,txt):
    path=DEST/name
    tmp=path.with_suffix('.tmp')
    tmp.write_text(txt,encoding='utf-8')
    tmp.replace(path)

def save(name,data):
    write(name+'.json',json.dumps(data,ensure_ascii=False,indent=1)+'\n')

def table(name,rows):
    with (DEST/(name+'.csv')).open('w',newline='',encoding='utf-8-sig') as f:
        out=csv.DictWriter(f,fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)

def totals(data):
    sizes=list(map(len,data.values()))
    return dict(works=len(data),nonempty=sum(map(bool,sizes)),assignments=sum(sizes),
                unique=len(set().union(*data.values())),mean=statistics.mean(sizes),
                median=statistics.median(sizes),maximum=max(sizes))

def check(plans,b):
    known=set()
    with (V3/'decisions.csv').open(encoding='utf-8-sig') as f:
        for d in csv.DictReader(f):
            known.add((int(d['work_id']),canonical(d['term'])))
    assert not known.intersection(plans)
    with (DEST/'confusion.tsv').open() as f:
        support={(int(r['axis']),int(r['src']),int(r['dst'])):int(r['works'])
                 for r in csv.DictReader(f,delimiter='\t') if int(r['works'])>=2 and int(r['contexts'])>=2}
    ev=defaultdict(list)
    for (k,t),r in plans.items():
        assert str(k) in b and r['evidence'] and canonical(t)==t
        ev[k].extend((t,z) for z in r['evidence'])
    lines=0
    for k,ls in works():
        if str(k) not in b:continue
        lines+=len(ls)
        index={l['line']:l for l in ls}
        assert len(index)==len(ls)
        for t,z in ev.pop(k,[]):
            row=index[z['line']]
            a=z['start'];w=z['term']
            assert row['text'][a:a+len(w)]==w and row['page']==z['page']
            assert '〈'+w+'〉' in z['quote']
            if z['route']=='legacy':assert legacy(t)==w
            if z['route']=='fuzzy':assert support[difference(w,t)]==z['support']
    assert not ev and lines==354776
    return lines

def tab(values):
    c=Counter(values)
    n=sum(c.values())
    return dict(n=n,good=c[1],errors=n-c[0]-c[1],unknown=c[0],
                precision=c[1]/(n-c[0]) if n>c[0] else None,lower=c[1]/n if n else None)

def evaluate(audit,plans,b,gate=automatic):
    """Two independently sampled strata. Post-stratify on known release counts."""
    import numpy as np
    primary={k:y for k,(i,y) in audit.items() if i<=sum(COUNTS)}
    old={k:y for k,y in primary.items() if k not in plans}
    new={k:y for k,y in primary.items() if k in plans}
    assert (len(old),len(new))==COUNTS
    accepted={k:y for k,y in new.items() if gate(plans[k])}
    raw={k:y for k,y in new.items() if plans[k]['selected']}
    held={k:y for k,y in new.items() if not gate(plans[k])}
    if gate==strict:
        # Census of every strict pass including the original development draw.
        accepted={k:audit[k][1] for k,r in plans.items() if gate(r)}
    pop=[sum(map(len,b.values())),sum(map(gate,plans.values()))]
    ids=sorted({k[0] for k in primary.keys()|accepted.keys()})
    idx={k:i for i,k in enumerate(ids)}
    counters=np.zeros((len(ids),2,3),dtype=float)
    for j,group in enumerate((old,accepted)):
        for (k,t),y in group.items():
            counters[idx[k],j]+=[int(y==1),int(y!=0),1]
    def estimates(x):
        rate=x[:,:,:2]/x[:,:,2:]
        part=rate[:,:,0]/rate[:,:,1]
        joint=(rate*np.array(pop)[None,:,None]).sum(axis=1)
        p=joint[:,0]/joint[:,1]
        return np.column_stack((part,p,p-part[:,0],joint[:,0]/sum(pop)))
    point=estimates(counters.sum(axis=0,keepdims=True))[0]
    rng=np.random.default_rng(271242)
    # Cluster on work ID. Use the same draws for both sides of the difference.
    reps=np.concatenate([estimates(counters[rng.integers(len(ids),size=(100,len(ids)))].sum(axis=1))
                         for _ in range(40)])
    lo,hi=np.quantile(reps,[.025,.975],axis=0)
    est={name:dict(value=float(p),interval=[float(l),float(h)])
         for name,p,l,h in zip(['baseline','new','combined','delta','conservative'],point,lo,hi)}
    confirm={k:y for k,y in accepted.items() if audit[k][0]>sum(COUNTS)}
    ci=None
    if confirm:
        pairs=defaultdict(lambda:[0,0])
        for (k,t),y in confirm.items():
            pairs[k][0]+=int(y==1)
            pairs[k][1]+=int(y!=0)
        m=np.array(list(pairs.values()))
        draws=np.concatenate([m[rng.integers(len(m),size=(100,len(m)))].sum(axis=1)
                              for _ in range(40)])
        ci=np.quantile(draws[:,0]/draws[:,1],[.025,.975]).tolist()
    return dict(works=len(ids),base=tab(old.values()),candidates=tab(new.values()),
                model=tab(raw.values()),added=tab(accepted.values()),held=tab(held.values()),
                confirmation=tab(confirm.values()),confirmation_interval=ci,
                confirmation_works=len({k[0] for k in confirm}),
                by_route={t:tab(y for k,y in new.items() if plans[k]['route']==t) for t in ROUTES},
                selected_route={t:tab(y for k,y in accepted.items() if plans[k]['route']==t) for t in ROUTES},
                estimates=est)

def publish():
    raw,b=baseline()
    rows=list(read_jsonl(DEST/'context.jsonl'))
    plans={key(r):r for r in rows}
    assert len(plans)==len(rows)==6868
    assert [{k:v for k,v in r.items() if k!='selected'} for r in rows]==list(read_jsonl(DEST/'plans.jsonl'))
    lines=check(plans,b)
    audit=labels()
    assert hashlib.sha256(b''.join((DEST/'blind.jsonl').read_bytes().splitlines(True)[:sum(COUNTS)])).hexdigest()==MAIN
    manifest=(DEST/'review-complete.sha256').read_text().splitlines()
    assert manifest==[hashlib.sha256((DEST/name).read_bytes()).hexdigest()+'  '+name
                      for name in ('blind.jsonl','reading.txt','context.jsonl')]
    assert all(key(r) in audit for r in rows if r['route'] in EXTRA and r['selected'])
    assert all(key(r) in audit for r in rows if r['route'] in ('legacy','spelling'))
    assert all(key(r) in audit for r in rows if strict(r))
    assert hashlib.sha256(Path(__file__).with_name('v4_policy.py').read_bytes()).hexdigest()=='00a1ca82c1a52473257709355490716482215f3c14f7166651cda38292c4c0f7'
    automatic_out={k:ts.copy() for k,ts in b.items()}
    out={k:ts.copy() for k,ts in b.items()}
    intact={k:ts.copy() for k,ts in raw.items()}
    states={};records=[];aliases=[]
    for k,ts in raw.items():
        seen=set()
        for t in ts:
            c=canonical(t)
            if c!=t:
                aliases.append(dict(work_id=k,original=t,tag=c,
                                    route='legacy' if legacy(c)==t else 'alias',
                                    merged=int(c in ts or c in seen)))
            seen.add(c)
    assert sum(r['merged'] for r in aliases)==totals(raw)['assignments']-totals(b)['assignments']
    for kt,r in plans.items():
        w,t=kt;k=str(w)
        i,y=audit.get(kt,(None,None))
        auto=strict(r)
        if auto:automatic_out[k].append(t)
        keep=y==1 and t not in NON_TAGS
        if keep:
            out[k].append(t)
            intact[k].append(t)
        states[kt]=keep
        status=('검토 추가' if y is not None else '자동 추가') if keep else (
            '표현 보류' if t in NON_TAGS else '오류 확인' if y in (2,3,4) else
            '근거 불충분' if y==0 else '자동 보류')
        records.append(dict(work_id=k,tag=t,route=r['route'],hits=r['hits'],model=int(r['selected']),
                            broad=int(automatic(r)),automatic=int(auto),published=int(keep),status=status,review_id=i or '',
                            reference=LABELS[y] if y is not None else '',
                            evidence=' '.join(f"{e['page']}/{e['line']}@{e['start']}" for e in r['evidence']),
                            context=r['input']))
    for k,ts in raw.items():
        assert set(ts)<=set(intact[k]) and set(map(canonical,ts))<=set(out[k])
        assert list(dict.fromkeys(map(canonical,intact[k])))==out[k]
        assert len(out[k])==len(set(out[k]))
    assert len(raw)==len(b)==len(out)==1000 and totals(raw)['assignments']==15123
    checks=[]
    for kt,(i,y) in sorted(audit.items(),key=lambda z:z[1][0]):
        w,t=kt;r=plans.get(kt)
        checks.append(dict(id=i,work_id=w,tag=t,reference=LABELS[y],supplement=int(i>sum(COUNTS)),
                           route=r['route'] if r else 'v3',automatic=int(strict(r)) if r else 1,
                           published=int(states.get(kt,True))))
    summary={}
    for t in ROUTES:
        subset=[r for r in records if r['route']==t]
        selected=[r for r in subset if r['published']]
        summary[t]=dict(candidates=len(subset),model=sum(r['model'] for r in subset),
                        broad=sum(r['broad'] for r in subset),
                        model_audit=tab(audit[key(r)][1] for r in subset if r['model'] and key(r) in audit),
                        automatic=sum(r['automatic'] for r in subset),published=len(selected),
                        works=len({r['work_id'] for r in selected}),unique=len({r['tag'] for r in selected}),
                        reviewed=sum(bool(r['review_id']) for r in subset))
    d=list(read_jsonl(DEST/'dictionary.jsonl'))
    lex=list(read_jsonl(DEST/'lexicon.jsonl'))
    info=dict(raw=totals(raw),canonical=totals(b),automatic=totals(automatic_out),final=totals(out),
              preserved=totals(intact),lines=lines,rewritten=len(aliases),
              rewritten_works=len({r['work_id'] for r in aliases}),legacy_rewrites=sum(r['route']=='legacy' for r in aliases),
              changed=sum(b[k]!=out[k] for k in b),revived=sum(not b[k] and bool(out[k]) for k in b),
              routes=summary,audit=evaluate(audit,plans,b,strict),initial=evaluate(audit,plans,b),
              read=len(checks),reviewed_works=len({r['work_id'] for r in checks}),
              dict_review=[len(d),sum(r['selected'] for r in d),sum(r['kind']=='dictionary' for r in lex)],
              search=json.loads((DEST/'benchmark.json').read_text()),
              accepted_additions=dict(Counter(r['status'] for r in records if r['published'])),
              confirmed_from_held=sum(r['published']>r['automatic'] for r in records),
              stopped_after_review=sum(r['published']<r['automatic'] for r in records))
    for name,data in [('evaluation',info),('by-work',out),('preserved',intact),('automatic',automatic_out)]:
        save(name,data)
    table('decisions',records)
    table('changes',[r for r in records if r['published']])
    table('aliases',aliases)
    table('audit',checks)
    table('v3-review',[r for r in checks if r['route']=='v3' and r['reference']!=LABELS[1]])
    print(json.dumps({k:v for k,v in info.items() if k!='search'},ensure_ascii=False,indent=1))
    page(info,b,out,records,aliases)

def page(info,b,out,records,aliases):
    changes=defaultdict(list)
    eq=defaultdict(list)
    for r in records:
        changes[r['work_id']].append([r['tag'],r['route'],r['published'],r['status'],r['evidence'],r['context']])
    for r in aliases:
        eq[r['work_id']].append([r['original'],r['tag']])
    data=[[k,b[k],eq[k],changes[k]] for k in b]
    data.sort(key=lambda row:(-(len(out[row[0]])-len(row[1])),int(row[0])))
    text=json.dumps([info,ROUTES,data],ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    html=Path(__file__).with_name('v4_browser.html').read_text()
    assert html.count('@@DATA@@')==1
    write('index.html',html.replace('@@DATA@@',text))

if __name__=='__main__':publish()
