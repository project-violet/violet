"""Audit current cached batches without calling the model or modifying the cache."""
import random,json
from collections import Counter
from contextlib import closing
from lex_scale import ROOT,SEED,CLASSIFY,batches,read,readonly,signature
from lex_scale_export import blind,score

def partial(rows):
    words=list(rows)
    random.Random(SEED).shuffle(words)
    with closing(readonly(ROOT/'progress.sqlite')) as db:
        batch={sig:json.loads(raw) for sig,raw in db.execute("select sig,answer from cache where stage='classify'")}
    out={}
    for i,(req,(_,n)) in enumerate(batches(words,CLASSIFY,'TVFU')):
        answer=batch.get(signature(req))
        if answer is not None:
            assert len(answer)==n
            out.update(zip(words[i*24:(i+1)*24],answer))
    assert len(out)==sum(len(x) for x in batch.values())
    return out

def main():
    rows=read(ROOT/'ranked.json')
    current=read(ROOT/'stage3.json') if (ROOT/'stage3.json').exists() else None
    votes={t:r['base'] for t,r in current.items()} if current else partial(rows)
    print('expressions',len(votes),'labels',Counter(votes.values()))
    print('registered',Counter(v for w,v in votes.items() if rows[w][4]))
    print('unregistered',Counter(v for w,v in votes.items() if not rows[w][4]))
    if current:
        print('audit',score(blind(),current))
        print('new T',Counter((rows[w][5],p['check']) for w,p in current.items() if not rows[w][4] and p['pred']=='T'))
if __name__=='__main__':main()
