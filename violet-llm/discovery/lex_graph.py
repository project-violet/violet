"""Stage 5. Only label strings enter embedding and classification."""
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
import csv, hashlib, json, random, signal, sys, time

from lex_prepare import ROOT as OLD, DEFAULT, digest, compact, read
from lex_runtime import mapped_server, MODEL, PROFILE
from lex_judge import body
from tag_engine import readonly

ROOT=DEFAULT/'lex-graph'
ROOT.mkdir(parents=True, exist_ok=True)
VECTORS=DEFAULT/'relations500'
S3=DEFAULT/'lex-stage3'
S4=DEFAULT/'lex-stage4'
PLAN=Path(__file__).with_suffix('.md')
SEED=561782
CODES='SVABRDU'
PROMPT="""한국어 검색 태그 두 개의 의미 관계를 판정한다. 각 번호에서 왼쪽과 오른쪽을 구별하고 다른 번호와 독립적으로 답한다.
S: 동의어 또는 약어. 두 표현을 양방향으로 바꿔도 같은 작품 조건을 지정한다.
V: 같은 어휘의 맞춤법, 외래어 표기, 활용형, 조사 차이. 동의어와 구별한다.
A: 왼쪽이 더 넓은 분류. 오른쪽은 반드시 왼쪽의 일종이다. 예: 과일 ↔ 사과.
B: 오른쪽이 더 넓은 분류. 왼쪽은 반드시 오른쪽의 일종이다. 예: 소설가 ↔ 작가.
R: 같은 소재에 직접 관련되거나 함께 쓰이나 상하위는 아니다. 예: 자전거 ↔ 페달.
D: 뜻·사람·시점·역할이 다르거나 상반되거나 무관하다. 예: 환자 ↔ 의사, 현직 ↔ 전직.
U: 문장 조각, 오타 의심, 정보가 부족해 모호한 경우.
어떤 표현이 다른 표현을 포함해도 의미가 같다는 보장은 없다. 일부 단어, 분위기, 연관성만 같으면 S가 아니다. 성별·연령·신분 등 추가 조건을 없애는 병합을 금지한다. 포함 방향은 반드시 위 예시대로 정한다. 각 번호에 코드 하나만 쓴다."""


def save(filename,data):
    p=ROOT/filename
    tmp=p.with_suffix('.tmp')
    tmp.write_text(compact(data))
    tmp.replace(p)


def pair(a,b):
    return tuple(sorted((a,b)))


def reverse(label):
    return {'A':'B','B':'A'}.get(label,label)


def load():
    with closing(readonly(OLD/'lexicon.sqlite')) as db:
        original={w:(t,k) for w,t,k in db.execute('select word,tag,reason from lookup')}
        sources=dict(db.execute('select tag,origin from concept'))
        edges=list(db.execute('select src,kind,dst from link order by 1,2,3'))
    with (S3/'comparison.csv').open(encoding='utf-8-sig') as f:
        sample={r['term']:r for r in csv.DictReader(f)}
    decisions=read(S3/'stage3.json')
    assert set(sample)==set(decisions) and all(r['pred']==decisions[w]['pred'] for w,r in sample.items())
    new=sorted(w for w,r in sample.items() if r['pred']==r['ref']=='T' and w not in original)
    for w in new:
        original[w]=(w,'3단계 양쪽 일치')
        sources[w]='3단계 양쪽 일치'
    return original,sources,edges,sample,new


def existing():
    forms,origins,edges,_,new=load()
    syn=read(OLD/'checks.json')['syn']
    checks=[(a,b,'S') for a,b in syn.items()]
    checks += [(a,b,{'broader':'B','related':'R','distinct':'D'}[k]) for a,k,b in edges]
    return forms,origins,new,checks


def embedding(names):
    import numpy as np
    vectors={}
    for folder in [VECTORS,OLD]:
        tags=read(folder/'tags.json')
        mat=np.load(folder/'vectors.npy',mmap_mode='r')
        assert mat.shape==(len(tags),1024)
        for i,(w,_) in enumerate(tags):
            if w in names:vectors.setdefault(w,mat[i])
    missing=sorted(names-set(vectors))
    dest=ROOT/'vectors.npy'
    if missing:
        tags=[[w,''] for w in missing]
        if not dest.exists():
            import relation_embed
            save('tags.json',tags)
            previous=relation_embed.OUT
            try:
                relation_embed.OUT=ROOT
                relation_embed.embed()
            finally:relation_embed.OUT=previous
        if read(ROOT/'tags.json')!=tags:raise ValueError('Embedding vocabulary changed')
        m=np.load(dest)
        assert m.shape==(len(tags),1024)
        vectors.update(zip(missing,m))
    mat=np.stack([vectors[w] for w in sorted(names)])
    assert np.isfinite(mat).all() and np.allclose(np.linalg.norm(mat,axis=1),1,atol=.0001)
    return mat,len(missing)


def nearest(words,vectors,k=25):
    import numpy as np
    out={}
    for start in range(0,len(words),128):
        sim=vectors[start:start+128] @ vectors.T
        for i,row in enumerate(sim,start):
            row[i]=-2
            indices=np.argpartition(-row,k)[:k]
            out[words[i]]={words[j]:round(float(row[j]),6) for j in sorted(indices,key=lambda j:(-row[j],words[j]))}
    return out


def suffix(a,b):
    return len(a)!=len(b) and min(len(a),len(b))>=2 and (a.endswith(b) or b.endswith(a))


def draw(pool,budget):
    counts=Counter()
    chosen=[]
    for _,a,b in sorted(pool):
        if counts[a]>=2 or counts[b]>=2:continue
        chosen.append((a,b))
        counts.update([a,b])
        if len(chosen)==budget:break
    if len(chosen)!=budget:raise ValueError('Too few candidates')
    return chosen


def prepare():
    forms,origins,new,checks=existing()
    previous=read(VECTORS/'results.json')
    reserved={pair(p['a'],p['b']) for p in previous}
    prior=[(p['a'],p['b']) for p in previous if not p['truth']]
    names=set(origins)|{s for a,b,_ in checks for s in (a,b)}
    mat,missing=embedding(names)
    words=sorted(names)
    ranks=nearest(words,mat)
    idx={w:i for i,w in enumerate(words)}
    def sim(a,b):return round(float(mat[idx[a]] @ mat[idx[b]]),6)
    def rank(a,b):
        return next((i for i,w in enumerate(ranks[a],1) if b==w),None)
    def covered(a,b):
        return b in ranks[a] or a in ranks[b] or suffix(a,b)
    canonical={w:t for w,(t,_) in forms.items()}
    excluded=reserved|{pair(a,b) for a,b,_ in checks}
    old_edges={pair(canonical.get(a,a),canonical.get(b,b)) for a,b in excluded}
    selected=[]
    def offer(a,b,why,ref=''):
        selected.append(dict(a=a,b=b,source=why,ref=ref,found=covered(a,b),
                             ab=rank(a,b),ba=rank(b,a),cos=sim(a,b)))
    for a,b,ref in checks:offer(a,b,'control',ref)
    for a,b in prior:
        if a not in names or b not in names:
            selected.append(dict(a=a,b=b,source='prior',ref='',found=None,ab=None,ba=None,cos=None))
        else:offer(a,b,'prior')
    active={w for w,(t,_) in forms.items() if w==t}
    forbidden=excluded|old_edges
    pool=set()
    for w in sorted(names):
        for t in ranks[w]:pool.add(pair(w,t))
        for i in range(1,len(w)-1):
            if w[i:] in names:pool.add(pair(w,w[i:]))
    for w in new:
        for t in ranks[w]:
            if t in active and pair(w,t) not in forbidden:
                offer(w,t,'new')
                forbidden.add(pair(w,t))
                break
    old=active-set(new)
    vector=[];tails=[]
    for a,b in sorted(pool-forbidden):
        if a not in old or b not in old:continue
        if suffix(a,b):tails.append((-sim(a,b),a,b))
        elif a not in b and b not in a and a in ranks[b] and b in ranks[a]:
            vector.append((-sim(a,b),a,b))
    for origin,items,n in [('vector',vector,60),('suffix',tails,40)]:
        for a,b in draw(items,n):offer(a,b,origin)
    assert len(set(pair(p['a'],p['b']) for p in selected))==len(selected)
    rng=random.Random(SEED)
    for p in selected:
        if rng.randrange(2):
            p['a'],p['b']=p['b'],p['a']
            p['ab'],p['ba']=p['ba'],p['ab']
            p['ref']=reverse(p['ref'])
    rng.shuffle(selected)
    blind=[(p['a'],p['b']) for p in selected if p['source'] not in ('control','prior')]
    text='\n'.join(f'{i} {a} {b}' for i,(a,b) in enumerate(blind))+'\n'
    path=ROOT/'blind.txt'
    if path.exists() and path.read_text()!=text:raise ValueError('Changed blind sample')
    path.write_text(text)
    save('pairs.json',selected)
    save('neighbors.json',ranks)
    save('manifest.json',dict(model=MODEL,source=digest(OLD/'lexicon.sqlite'),stage3=digest(S3/'comparison.csv'),
        stage4=digest(S4/'reviewed.json'),plan=digest(PLAN),pairs=digest(ROOT/'pairs.json'),blind=digest(path),
        names=len(names),extra_vectors=missing,new=len(new),candidate_pairs=len(pool),groups=Counter(p['source'] for p in selected)))
    print(read(ROOT/'manifest.json')['groups'],'extra vectors',missing,'pairs',len(pool),flush=True)


if __name__=='__main__':prepare()
