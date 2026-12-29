"""Stratified random sample, no OCR excerpts."""
from rank import OUT
import random,json,hashlib
from pathlib import Path
ROOT=OUT/'engine'/'survey6000'
ROOT.mkdir(parents=True, exist_ok=True)
CUT=[0,100000,300000,500000,1000000,1500000,1752829]
def save(name,data):
    (ROOT/name).write_text(json.dumps(data,ensure_ascii=False,indent=1))
def load(name):
    return json.loads((ROOT/name).read_text())
def sample():
    rng=random.Random(935721)
    keep={r:k for k,(a,b) in enumerate(zip(CUT,CUT[1:])) for r in rng.sample(range(a+1,b+1),1000)}
    out=[]
    with (OUT/'ranked.tsv').open() as f:
        next(f)
        for i,row in enumerate(f,1):
            if i in keep:
                score,t,n,h,r=row.split()
                out.append(dict(rank=i,term=t,works=int(n),hits=int(h),repeat=int(r),band=keep[i]))
    assert i==CUT[-1] and len(out)==len(set(x['term'] for x in out))==6000
    rng.shuffle(out)
    for j,r in enumerate(out):r['id']=j
    save('sample.json',out)
    for part in range(2):
        (ROOT/f'blind{part}.txt').write_text('\n'.join(f"{r['id']} {r['term']}" for r in out[part*3000:part*3000+3000]))
if __name__=='__main__':sample()
