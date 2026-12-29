"""Review a reproducible, enriched sample of V2 holds plus a random control."""
import re,csv,random,json
from collections import Counter
from quality_corpus import DEST,corpus,save
OUT=DEST.parent/'quality-v3'
OUT.mkdir(parents=True, exist_ok=True)
def previous():
    with (DEST/'decisions.csv').open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))
def key(r):return int(r['work_id']),r['term']
def hits(r):
    for l in r['lines']:
        x=l['text']
        for m in re.finditer(re.escape(r['term']),x):
            a,b=m.span()
            yield x,a,b,l
def shortlist(r,d):
    t=r['term']
    cause=d['reason']
    if cause in ('앞말과 연결된 조각','어절 앞부분 혼입'):
        if re.match('인터|인스|인트|인신|인싸|도련|도우|도둑|서방|서프|의사선|가학|이케|서양|한지붕|이마|도착|가발|도시|도망|도박|서점|서비|가방|인공|은밀|한밤|이중|가을|이집트',t):return '독립 단어'
        return ''
    if cause in ('가정·희망','다른 단어','감탄 가능성','다른 뜻','문자 깨짐'):return ''
    if re.match('임신|거짓말|의식|도망|지각|신이$|제안$|아기방',t):return ''
    for x,a,b,l in hits(r):
        right=x[b:b+12]
        noun=any(u==a and v==b and p.startswith('NN') for w,p,u,v in l['tokens'])
        if re.search('했[던어지다었고네]|해버렸|하고있|지금.*중|받았|당했|하던|당하[고면]|됐[어다네]|했습|였[어다]|하러왔|하러온|하였|해왔|하는중|하기시작|하고말았|한뒤|했던|해준|했을때|고있어|했으니|한후|하셨|와버렸|되었|당한|하게됐|해봤|가버렸|했잖|중이|한거야|해버린|해버려서|했는|한다[!.]|중인',x[max(a,b-1):b+9]):return '실제 행동 단서'
        if r['category'] not in ('사건·상황','취향·행동') and cause in ('위험 점수 기준','실제 의미·발생 근거 부족','문맥·어절 재검토','제안·요청','시제·조건','가정·요청·부정'):
            if noun or r['pages']>1 or re.match('남편|아내|제자|가족|연인|남친|여친|남매|부부|여동생|형제|엄마|교복|팬티|학교|남자친구|아버지|부모|부하|선생님',t):return '명사·관계'
        if r['pages']>=2 and cause in ('위험 점수 기준','실제 의미·발생 근거 부족','문맥·어절 재검토'):return '여러 페이지'
        if cause=='실제 의미·발생 근거 부족' and float(d['score'])<.135:return '저위험 문맥'
        if cause=='문맥·어절 재검토' and noun and float(d['score'])<.12:return '명사 경계'
    return ''
def prepare():
    pool=[];keep=[];dev=Counter()
    for r,d in zip(corpus(),previous()):
        assert key(r)==key(d)
        if d['auto']=='1':
            if not d['sample']:keep.append(r)
            continue
        why=shortlist(r,d)
        if not why:continue
        if d['sample']:
            dev[d['reference']]+=1
            continue
        pool.append(r)
    rng=random.Random(271233)
    rows=pool+rng.sample(keep,350)
    rng.shuffle(rows)
    print(len(pool),dev,len(rows))
    save(OUT/'blind.jsonl',''.join(json.dumps(dict(id=i,work_id=r['work_id'],term=r['term'],category=r['category'],lines=[{k:l[k] for k in ('context','text','page','line')} for l in r['lines']]),ensure_ascii=False)+'\n' for i,r in enumerate(rows,1)))
def blind():
    return [json.loads(l) for l in (OUT/'blind.jsonl').read_text().splitlines()]
def display(a,b):
    for r in blind()[a-1:b]:
        t=r['term'];ls=r['lines']
        def near(l):
            s=l['text']
            if len(s)<=len(t)+2:s=l['context']
            i=s.index(t)
            return s[max(0,i-5):i+len(t)+9]
        print(r['id'],t,'/'.join(near(l) for l in (ls if len(ls)<3 else [ls[0],ls[-1]])))
if __name__=='__main__':prepare()

def reviews():
    rows=blind()
    assert len(rows)==1492 and len({key(r) for r in rows})==1492
    y={}
    for line in (OUT/'review.txt').read_text().splitlines():
        label,*ids=map(int,line.split())
        assert 0<=label<=4 and all(1<=i<=len(rows) for i in ids)
        y.update(dict.fromkeys(ids,label))
    return {key(r):(r['id'],y.get(r['id'],1)) for r in rows}
