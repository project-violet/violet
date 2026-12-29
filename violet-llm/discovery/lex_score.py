"""Separate discovery, classifier, and end-to-end spelling control metrics."""
from lex_prepare import ROOT,SURVEY,LIMITS,read,save,Counter,dictionaries,digest,PLAN
from lex_runtime import CACHE,MODEL,PROFILE
from lex_judge import body,CLASSIFY,PAIR,make_pairs
from tag_engine import compact
import hashlib

def reference():
    old=read(SURVEY/'review.json')
    refs={r['term']:(r['ref'],r['target']) for r in old}
    for t,s in read(ROOT/'blind-labels.json').items():
        y,_,v=s.partition(' ')
        assert t not in refs and y in ('T','V','F','U')
        refs[t]=(y,v or t)
    return refs

def score(rows):
    by_ref=Counter(r['ref'] for r in rows)
    proposal=[r for r in rows if r['pred']=='T']
    correct=[r for r in proposal if r['ref']=='T']
    return dict(budget=len(rows),direct=by_ref['T'],recoverable=by_ref['V'],suggested=len(proposal),
                agreed=len(correct),non_noun=sum(r['noun'] is False for r in correct),
                undiscovered=sum(not r['base'] for r in correct),
                unmatched=len(proposal)-len(correct),ambiguous=sum(r['ref']=='U' for r in proposal),
                spelling=sum(r['pred']=='V' for r in rows),
                cuts=sum(r['pred']=='F' for r in rows),
                held=sum(r['pred']=='U' for r in rows))

def decision(stats):
    diff={g:q['C']['agreed']-q['B']['agreed'] for g,q in stats.items()}
    if abs(diff['fresh'])<5 or diff['dev']*diff['fresh']<0:return 'hold'
    return 'C' if diff['fresh']>0 else 'B'

def verify_cache(pred,pairs):
    terms=[t for t,_ in read(ROOT/'tags.json')]
    expected=make_pairs(pred)
    assert all({k:p[k] for k in ['pair','links']}==e for p,e in zip(pairs,expected))
    assert len(pairs)==len(expected)
    records=[]
    for items,answers,instruction,choices in [
        (terms,[pred[t] for t in terms],CLASSIFY,'TVFU'),
        ([p['pair'] for p in pairs],[p['pred'] for p in pairs],PAIR,'VSRD')
    ]:
        for j in range(0,len(items),24):
            req=body(instruction,choices,items[j:j+24])
            sig=hashlib.sha256(compact([req,MODEL,PROFILE]).encode()).hexdigest()
            rec=read(ROOT/CACHE/(sig+'.json'))
            assert rec['model']==MODEL and rec['values']==answers[j:j+24]
            records.append(rec)
    return records

def build():
    forms,normal,links=dictionaries()
    manifest=read(ROOT/'manifest.json')
    for p in [PLAN,ROOT/'blind.txt',ROOT/'tags.json',ROOT/'corpus.json']:
        assert digest(p)==manifest['sha256'][p.name]
    corpus=read(ROOT/'corpus.json')
    pred=read(ROOT/'pred.json')
    checks=read(ROOT/'checks.json')
    pairs=read(ROOT/'pairs.json')
    refs=reference()
    assert set(pred)=={t for t,r in corpus.items() if r['arms'] or r['probe']}
    for t,r in corpus.items():
        if r['probe']=='repair':y,target='V',checks['fixes'][t]
        else:y,target=refs.get(t,('',t))
        r.update(ref=y,target=target,pred=pred.get(t,''),base=forms.get(t,('',))[0])
    scores={}
    for g,n in LIMITS.items():
        scores[g]={}
        for a in 'ABC':
            selected=[r for r in corpus.values() if a in r['arms'] and r['group']==g]
            assert len(selected)==n and all(r['ref'] and r['pred'] for r in selected)
            scores[g][a]=score(selected)
    stats=dict(arms=scores,decision=decision(scores),unique=len(pred),pairs=len(pairs),
               long=score([r for r in corpus.values() if r['probe']=='long']))
    stats['long']['frequent']=sum(r['probe']=='long' and r['works']>=30 and r['ref']==r['pred']=='T' for r in corpus.values())
    stats['control']={}
    for k in ('fixes','syn','distinct'):
        active=[(p,a,b) for p in pairs for a,b,kind in p['links'] if kind==k]
        assert len(active)==len(checks[k])
        hist=Counter(p['pred'] for p,a,b in active)
        stats['control'][k]=dict(n=len(active),pred=hist,retrieved=sum(any(l[2] in ('vector','jamo') for l in p['links']) for p,_,_ in active))
        if k=='fixes':
            stats['control'][k].update(flagged=sum(pred[a]=='V' for _,a,b in active),
                recovered=sum(p['pred']=='V' and any(l[2] in ('vector','jamo') for l in p['links']) for p,a,b in active))
    rec=verify_cache(pred,pairs)
    for group in LIMITS:
        rows=[r for r in corpus.values() if r['group']==group and r['arms']]
        confirmed=[r for r in rows if r['ref']==r['pred']=='T']
        stats.setdefault('combined',{})[group]=dict(unique=len(rows),agreed=len(confirmed),
            complementary=sum('A' not in r['arms'] for r in confirmed),
            outside_noun=sum(not r['noun'] for r in confirmed),
            ref=sum(r['ref']=='T' for r in rows),
            corrections=sum(r['ref']=='V' for r in rows),
            intact=sum(r['ref']=='V' and r['target'] in r['term'] for r in rows))
    stats['labels']=Counter(pred.values())
    assert rec and all(r['model']==MODEL for r in rec)
    stats['timing']=dict(requests=len(rec),seconds=round(sum(r['seconds'] for r in rec),1),model=rec[0]['model'])
    save('scored.json',corpus)
    save('summary.json',stats)
    return stats
if __name__=='__main__':print(build())
