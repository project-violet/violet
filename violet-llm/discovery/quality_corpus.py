"""Prepare reproducible, local morphological annotations for full OCR hits."""
from collections import defaultdict,Counter
from pathlib import Path
import random,json
from quality_audit import BASE,OUT,load_rows,works,save,check,readings
DEST=OUT.parent/'quality-v2'
SEED=271229
def build():
    from kiwipiepy import Kiwi
    DEST.mkdir(exist_ok=True)
    rows={r['work_id']:r for r in load_rows(BASE/'works.jsonl')}
    dev={(r['work_id'],r['term']):r['id'] for r in load_rows(OUT/'sample.jsonl')}
    seen={k for k,t in dev}
    pool=[(k,c['term']) for k,r in rows.items() if k not in seen for c in r['tags']]
    test={kt:i for i,kt in enumerate(random.Random(SEED).sample(pool,1000),1)}
    assert len(seen)==499 and len(pool)==4945
    kiwi=Kiwi(num_workers=2)
    tmp=DEST/'corpus.tmp'
    n=0
    with tmp.open('w') as out:
        for k,ls in works():
            if k not in rows:continue
            hits=defaultdict(list)
            used=set()
            for c in rows[k]['tags']:
                t=c['term']
                for j,l in enumerate(ls):
                    if t in l['text']:
                        hits[t].append(j)
                        used.add(j)
                assert len(hits[t])==c['hits']
            indices=sorted(used)
            texts=[ls[j]['text'] for j in indices]
            tokens={j:[(w.form,w.tag,w.start,w.end) for w in tok] for j,tok in zip(indices,kiwi.tokenize(texts))}
            for c in rows[k]['tags']:
                t=c['term']
                lines=[]
                for j in hits[t]:
                    l=ls[j]
                    win=[v['text'] for v in ls[max(j-2,0):j+3] if v['page']==l['page']]
                    lines.append(dict(text=l['text'],line=l['line'],page=l['page'],context=' / '.join(win),tokens=tokens[j]))
                r=dict(work_id=k,term=t,category=c['category'],pages=c['pages'],lookup=c['lookup'],rank=c['candidate_rank'],origin=c['origin'],pending=c['pending'],lines=lines,dev=dev.get((k,t)),test=test.get((k,t)))
                out.write(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n')
                n+=1
    assert n==20274
    tmp.replace(DEST/'corpus.jsonl')
    print('rows',n,'test works',len({k for k,t in test}))
def corpus():
    yield from load_rows(DEST/'corpus.jsonl')
def subset(field):
    return sorted((r for r in corpus() if r[field]),key=lambda r:r[field])
if __name__=='__main__':build()
