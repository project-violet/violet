"""Extra OCR retrieval on the previous review's 1,000 works. Never patch source text."""
import csv,json,sys,re
from collections import defaultdict,Counter
from ocr_typos import DEST as PREV, V4, V3, noun_span, decompose, read_jsonl, write_jsonl, canonical, NON_TAGS, NON_STORY, HANGUL, OUT, works
from v4_candidates import excerpt
DEST=OUT/'ocr-expand'
def records(p):
    with p.open(encoding='utf-8-sig') as f: yield from csv.DictReader(f)
def distance(x,y):
    return sum(a!=b for i,j in zip(x,y) if i!=j for a,b in zip(decompose(i),decompose(j)))
def masks(w):
    for j in range(len(w)):
        yield w[:j],w[j+1:]
def index(targets,learned):
    change=defaultdict(set)
    lost=defaultdict(set)
    double=defaultdict(set)
    for t in targets:
        for a,b in masks(t):
            change[a,b].add(t)
            if len(t)>=3 and a and b:lost[a+b].add(t)
        if len(t)<3:continue
        variants=[]
        for i,x in enumerate(t):
            for axis,orig in enumerate(decompose(x)):
                for src in learned[axis,orig]:
                    variants.append((i,chr(ord(x)+(src-orig)*(588,28,1)[axis])))
        for i,x in variants:
            for j,y in variants:
                if j>i:double[t[:i]+x+t[i+1:j]+y+t[j+1:]].add(t)
    return change,lost,double
def search(w,targets,idx):
    change,lost,double=idx
    if len(w)<=5:
        for mask in masks(w):
            for t in change.get(mask,()):
                d=distance(w,t)
                if len(w)==2 and d==1:yield t,'short'
                if len(w)>=3 and d==2:yield t,'multi'
        for t in double.get(w,()):yield t,'double'
        for t in lost.get(w,()):yield t,'missing'
    if len(w)>=4:
        for t in {w[:j]+w[j+1:] for j in range(1,len(w)-1)} & targets:
            yield t,'inserted'
def scan():
    from kiwipiepy import Kiwi
    kiwi=Kiwi(num_workers=3)
    DEST.mkdir(exist_ok=True)
    base=json.loads((PREV/'by-work.json').read_text())
    seen={int(k):set(ts) for k,ts in base.items()}
    for path,key in [(V3/'decisions.csv','term'),(V4/'decisions.csv','tag'),(PREV/'decisions.csv','tag')]:
        for r in records(path):seen[int(r['work_id'])].add(canonical(r[key]))
    lex=list(read_jsonl(V4/'lexicon.jsonl'))
    words=sorted({r['tag'] for r in lex if r['word']==r['tag'] and r['tag'] not in NON_TAGS and 2<=len(r['tag'])<=5})
    targets={w for w,tok in zip(words,kiwi.tokenize(words)) if noun_span(tok,0,len(w))}
    learned=defaultdict(list)
    with (V4/'confusion.tsv').open() as f:
        for r in csv.DictReader(f,delimiter='\t'):
            if min(int(r['works']),int(r['contexts']))>=2:learned[int(r['axis']),int(r['dst'])].append(int(r['src']))
    idx=index(targets,learned)
    blocked={r['word'] for r in lex}
    from work_candidates import TURBO_DEST
    blocked.update(r['term'] for r in records(TURBO_DEST/'all.csv') if int(r['works'])>=100)
    print(len(targets),len(idx[2]),flush=True)
    n=lines=0
    pool=[]
    counts=Counter()
    for k,ls in works():
        if k not in seen:continue
        n+=1;lines+=len(ls)
        corpus='\n'.join(l['text'] for l in ls)
        tmp=[]
        for j,l in enumerate(ls):
            x=l['text']
            if len(x)<5 or len(x)>115 or NON_STORY.search(x):continue
            for m in HANGUL.finditer(x):
                for a in range(m.start(),m.end()-1):
                    for b in range(a+2,min(a+6,m.end())+1):
                        if b<m.end() and x[b] not in '이는은을를에서의과가와도야로랑하했인인데라으들만좀님한해다씨나까입':continue
                        w=x[a:b]
                        if w in blocked:continue
                        for t,kind in search(w,targets,idx):
                            if t in seen[k] or t in corpus:continue
                            tmp.append((j,a,w,t,kind))
        old={j:res[0] for j,res in zip(sorted({p[0] for p in tmp}),kiwi.analyze([ls[j]['text'] for j in sorted({p[0] for p in tmp})],top_n=1))}
        pending=[]
        for j,a,w,t,kind in tmp:
            b=a+len(w)
            toks,s=old[j]
            if any(v.start==a and v.end==b and not v.oov and v.tag.startswith(('N','V')) for v in toks):continue
            if any(v.start<a and v.end>=b and not v.oov for v in toks):continue
            x=ls[j]['text']
            pending.append((j,a,w,t,kind,x[:a]+t+x[b:]))
        counts['tested']+=len(pending)
        for (j,a,w,t,kind,new),res in zip(pending,kiwi.analyze([v[-1] for v in pending],top_n=1)):
            toks,sc=res[0]
            gain=sc-old[j][1]
            if gain<9 or not noun_span(toks,a,a+len(t)):continue
            l=ls[j]
            pool.append(dict(work_id=k,line=l['line'],page=l['page'],start=a,word=w,tag=t,kind=kind,
                             confidence=l['confidence'],gain=round(gain,2),quote=excerpt(ls,j,a,w),text=l['text'],fixed=new))
        if n%200==0:print(n,counts,len(pool),flush=True)
    assert (n,lines)==(1000,354776)
    # Reproduce the original blind draw across Python hash seeds.
    key=lambda r:(r['work_id'],r['line'],r['start'],r['word'],r['tag'])
    order_path=DEST/'order.json'
    if order_path.exists():
        order={tuple(k):i for i,k in enumerate(json.loads(order_path.read_text()))}
        assert len(pool)==len(order) and set(map(key,pool))==set(order)
        pool.sort(key=lambda r:order[key(r)])
    else:
        pool.sort(key=key)
        order_path.write_text(json.dumps(list(map(key,pool)),ensure_ascii=False))
    write_jsonl(DEST/'pool.jsonl',pool)
    print(Counter(r['kind'] for r in pool))
if __name__=='__main__':scan()
