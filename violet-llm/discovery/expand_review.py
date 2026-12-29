"""Replay the fixed blind sample and inspect additional Qwen proposals."""
import hashlib,random,json,csv
from typo_expand import DEST,PREV,Counter,read_jsonl,write_jsonl
from typo_sentences import marked
def pair(r):return r['work_id'],r['tag']
def pick(pool):
    unique={}
    for r in sorted(pool,key=lambda x:-x['gain']):
        unique.setdefault(pair(r),r)
    return list(unique.values())
def blind(pool):
    rng=random.Random(602)
    sample=[]
    for kind,size in [('short',90),('multi',70),('double',20),('inserted',100),('missing',100)]:
        p=[r for r in pick(pool) if r['kind']==kind]
        sample+=rng.sample(p,min(size,len(p)))
    rng.shuffle(sample)
    return sample
def loadlabels(name,n):
    out={}
    for line in (DEST/name).read_text().splitlines():
        y,*ids=map(int,line.split())
        for i in ids:
            assert i not in out and 1<=i<=n
            out[i]=y
    return [out.get(i,2) for i in range(1,n+1)]
def sample():
    rows=blind(list(read_jsonl(DEST/'pool.jsonl')))
    write_jsonl(DEST/'blind.jsonl',rows)
    assert hashlib.sha256((DEST/'blind.jsonl').read_bytes()).hexdigest()=='25174b8f076976ded463041eb19195c61f5d11759ef414c1e5d96e0c73dda99b'
    return rows,loadlabels('labels.txt',len(rows))

def rest():
    pool=list(read_jsonl(DEST/'pool.jsonl'))
    taken={pair(r) for r in blind(pool)}
    return [r for r in pick(pool) if pair(r) not in taken]

def llm_only():
    from typo_expand import V3,V4,canonical,records,works,NON_TAGS
    seen={int(k):set(v) for k,v in json.loads((PREV/'by-work.json').read_text()).items()}
    for path,key in [(V3/'decisions.csv','term'),(V4/'decisions.csv','tag'),(PREV/'decisions.csv','tag')]:
        for r in records(path):seen[int(r['work_id'])].add(canonical(r[key]))
    for r in rest()+sample()[0]:seen[r['work_id']].add(r['tag'])
    lex={r['word']:r['tag'] for r in read_jsonl(V4/'lexicon.jsonl')}
    candidates={}
    for r in read_jsonl(DEST/'strict.jsonl'):
        t=lex.get(r['llm'])
        if t and t not in NON_TAGS and t not in seen[r['work_id']] and r['llm']!=r['word']:
            candidates.setdefault(r['work_id'],[]).append(dict(r,tag=t,kind='sentence',agree=False))
    result=[]
    for k,ls in works():
        if k not in candidates:continue
        corpus='\n'.join(l['text'] for l in ls)
        for r in candidates[k]:
            if r['tag'] not in corpus and r['llm'] not in corpus:result.append(r)
    return pick(result)

def sentence_tags():
    """Rescan corrected lines. Exclude tags already present anywhere in the original work."""
    from typo_expand import V3,V4,canonical,records,works,NON_TAGS,HANGUL
    from difflib import SequenceMatcher
    seen={int(k):set(v) for k,v in json.loads((PREV/'by-work.json').read_text()).items()}
    for path,key in [(V3/'decisions.csv','term'),(V4/'decisions.csv','tag'),(PREV/'decisions.csv','tag')]:
        for r in records(path):seen[int(r['work_id'])].add(canonical(r[key]))
    words={d['word']:d['tag'] for d in read_jsonl(V4/'lexicon.jsonl')
           if d['tag'] not in NON_TAGS and d['kind'] not in ('legacy','spelling')}
    fixed={r['text']:r['corrected'] for r in read_jsonl(DEST/'full.jsonl')}
    todo={}
    for r in sample()[0]:todo.setdefault(r['work_id'],{})[r['line']]=r
    tags={}
    for k,ls in works():
        if k not in todo:continue
        src='\n'.join(l['text'] for l in ls)
        for r in todo[k].values():
            x=r['text'];y=fixed[x]
            if x==y:continue
            for a in range(len(y)):
                for n in range(2,min(7,len(y)-a)+1):
                    w=y[a:a+n];t=words.get(w)
                    if not t or t in seen[k] or w in src or t in src:continue
                    tags.setdefault((k,t),dict(work_id=k,page=r['page'],line=r['line'],tag=t,
                        match=w,text=x,corrected=y,similarity=round(SequenceMatcher(None,x,y).ratio(),3)))
    return list(tags.values())

def aligned(x,y):
    from difflib import SequenceMatcher
    import re
    return (SequenceMatcher(None,x,y).ratio()>=.72 and
            set(re.findall('[a-zA-Z]{3,}',y)) <= set(re.findall('[a-zA-Z]{3,}',x)))

def main():
    assert hashlib.sha256((DEST/'pool.jsonl').read_bytes()).hexdigest()=='6709dc56db57c45ccb11ef0bfd8798603c44e5e2acd82d94c510323afc7e944a'
    rows=list(read_jsonl(DEST/'strict.jsonl'))
    pool=list(read_jsonl(DEST/'pool.jsonl'))
    assert pool==[{k:r[k] for k in a} for a,r in zip(pool,rows)] and len(pool)==len(rows)
    strict={marked(r):r['llm'] for r in rows}
    agreement={pair(r) for r in rows if r['agree']}
    fixed={r['text']:r['corrected'] for r in read_jsonl(DEST/'full.jsonl')}
    sampled,labels=sample()
    other=rest()
    prior=json.loads((PREV/'by-work.json').read_text())
    out={k:v.copy() for k,v in prior.items()}
    decisions=[]
    for group,part,annotations in [('sample',sampled,labels),('more',other,loadlabels('more.txt',len(other)))]:
        for i,(r,y) in enumerate(zip(part,annotations),1):
            d=dict(r,group=group,review_id=i,added=int(y==1),llm=strict[marked(r)],
                   agreed_any=int(pair(r) in agreement),full=fixed.get(r['text'],''))
            decisions.append(d)
            if d['added']:out[str(r['work_id'])].append(r['tag'])
    extra=sentence_tags()
    write_jsonl(DEST/'sentence-tags.jsonl',extra)
    assert hashlib.sha256((DEST/'sentence-tags.jsonl').read_bytes()).hexdigest()==FULL_DIGEST
    for i,r in enumerate(extra,1):
        r['added']=0
        r['decision']='기존 추가와 겹침' if i in FULL_KEEP else ('정렬 불량' if not aligned(r['text'],r['corrected']) else '문맥 근거 부족')
    for i in FULL_KEEP:
        r=extra[i-1];k=str(r['work_id'])
        assert aligned(r['text'],r['corrected'])
        if r['tag'] not in out[k]:
            out[k].append(r['tag']);r['added']=1
    def totals(b):return dict(assigned=sum(map(len,b.values())),unique=len(set(t for ts in b.values() for t in ts)),works=sum(bool(v) for v in b.values()))
    assert all(len(ts)==len(set(ts)) and ts[:len(prior[k])]==prior[k] for k,ts in out.items())
    added=[r for r in decisions if r['added']]
    assert len(decisions)==len(set(map(pair,decisions)))==1229
    assert totals(out)['assigned']-totals(prior)['assigned']==len(added)+sum(r['added'] for r in extra)
    report=dict(before=totals(prior),after=totals(out),changed_works=sum(out[k]!=prior[k] for k in out),
                matches=Counter(r['kind'] for r in pool),pairs=Counter(r['kind'] for r in decisions),
                added=Counter(r['kind'] for r in added),marked=len(strict),agreement=len(agreement),
                shared=sum(r['agreed_any'] for r in added),blind_n=len(sampled),
                blind_confirmed=labels.count(1),blind_marked=sum(strict[marked(r)]==r["tag"] and y==1 for r,y in zip(sampled,labels)),blind_matched=sum(aligned(r['text'],fixed[r['text']]) and r['tag'] in fixed[r['text']] and y==1 for r,y in zip(sampled,labels)),
                full_held=sum(not aligned(x,y) for x,y in fixed.items()),full_lines=len(fixed),full_changed=sum(x!=y for x,y in fixed.items()),
                full_tags=len(extra),full_added=sum(r['added'] for r in extra))
    for name,obj in [('by-work',out),('evaluation',report)]:
        (DEST/(name+'.json')).write_text(json.dumps(obj,indent=2,ensure_ascii=False)+'\n')
    for name,items in [('decisions',decisions),('additions',added),('sentence-review',extra),('alternatives',llm_only())]:
        with (DEST/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(items[0]))
            writer.writeheader();writer.writerows(items)
    print(report)

FULL_DIGEST='ca8db8a7ca23e6b5ee85236b93edca2215e203e988795acc444e2ee3ca208ce3'
FULL_KEEP={1,2} # Recovered independently, identical to already-reviewed tags.
if __name__=='__main__':main()
