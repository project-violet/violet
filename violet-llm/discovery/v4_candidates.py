"""Search the fixed V3 cohort, keep original OCR offsets, never replace stored text."""
import csv,hashlib,json,re,subprocess,statistics
from collections import defaultdict,Counter
from pathlib import Path
from v4_judge import DEST,pending
from v4_learn import V3,difference
from work_candidates import works,SAMPLE,TURBO_DEST,vocabulary,OUT

# Deliberately finite, reviewable equivalents. Keep narrower meanings such as 전여친 separate.
GROUPS={
    '소꿉친구':'소꼽친구 는소꿉친구','남자친구':'남친 남자친구랑 남자친구가 남자친구인 남자친구들 남친있',
    '여자친구':'여친 여자친구랑 여친들 여친이있','전여자친구':'전여친 전여친과 전여친이',
    '전남자친구':'전남친 전남친이랑','첫여자친구':'첫여친','첫남자친구':'첫남친',
    '아르바이트':'알바','아르바이트생':'알바생','휴대폰':'핸드폰 휴대전화',
    '아버지':'부친','어머니':'모친','리모컨':'리모콘','콤플렉스':'컴플렉스','초콜릿':'초콜렛',
    '스킨십':'스킨쉽','워크숍':'워크샵','코스프레':'코스플레이','비디오':'비됴',
    '교복':'교복을 교복에','선생님':'선생님으로','간호사':'간호사들','메이드':'메이드들',
    '의사':'의사들','남매':'남매가 남매인데 남매사이 남매지간','마법소녀':'는마법소녀',
    '펠라치오':'펠라','애널섹스':'아날섹스 애널색스 항문섹스 항문색스','약물섹스':'약물색스',
    '근친섹스':'근친색스','섹스파트너':'색스파트너','섹스리스':'색스리스',
    '섹스촬영':'색스촬영','교배섹스':'교배색스','노콘섹스':'노콘색스',
    '불꽃놀이':'불꼬놀이','목욕탕':'목욕탕에서','화장실':'화장실에서','보건실':'보건실에서',
    '도서실':'도서실에서','기숙사':'기숙사에서','대학':'대학에서','여관':'여관에',
}
ALIASES={s:t for t,forms in GROUPS.items() for s in forms.split()}
# Only for decoded text. Generate candidate spellings with the legacy missing final ㅊ.
RESTORE={
 '배경·장소':'꽃집 꽃가게 꽃밭 꽃밭에서 꽃시장 꽃길 꽃동산',
 '사건·상황':'꽃놀이 벚꽃놀이 꽃축제 불꽃놀이 불꽃축제 꽃구경 쫓겨나 쫓기다 쫓기는',
 '의상·소품':'꽃병 꽃다발 꽃장식 꽃무늬 꽃반지 꽃잎 장미꽃 벚꽃 해바라기꽃 국화꽃 꽃가루',
 '외형·특성':'꽃미남 꽃가루알레르기','판타지·종족':'빛마법 빛의마법 불꽃마법',
}
# Context-only restorations are never standalone tags.
READINGS='몇번 몇년 몇달 몇명 몇개 몇시간 몇번째 몇시 몇가지 몇마리 몇분 몇개월'.split()
def legacy(t):
    return ''.join(chr(ord(x)-23) if (ord(x)-44032)%28==23 else x for x in t)
def canonical(t):return ALIASES.get(t,t)
def read_jsonl(p):
    with p.open() as f:
        for line in f:yield json.loads(line)
def write_jsonl(p,rows):
    tmp=p.with_suffix('.tmp')
    with tmp.open('w') as f:
        for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    tmp.replace(p)

# Sparse backoff for edits absent from small training data. Always sent to the model.
SPELL={'학고':'학교','학꾜':'학교','확교':'학교','선생남':'선생님','거등학교':'고등학교',
       '소곱친구':'소꿉친구','소롭친구':'소꿉친구','소굽친구':'소꿉친구','약혼차':'약혼자'}
BANSTART=re.compile('^(?:[을를는]|에서|에게|[의가에이은도한과와서게로]$|이랑|[가-힣]의[가-힣]$|[며던]|[가이]선생|[가이]남편)')
BANEND=re.compile('(?:[은는을를의]|에게|하[자고]|해서|에서|이랑|이라|하러|해줘|인것|하는|한다|하기|으로|할때|한테|하고|이라도)$')
def usable(t):
    if t.startswith(('의','은','에','게','로','와','과','한','서','도','가','이')) and not t.startswith(('의사','의무','의뢰','의붓','의원','의상','의자','의식','은발','은행','은신','에로','엘프','게임','게이','로봇','로리','로션','와이','과외','과학','과장','한국','한복','한밤','서양','서점','서비','서큐','도시','도서','도둑','도우','도련','도전','도쿄','도망','도착','도박','가슴','가정','가족','가사','가게','가면','이상','이웃','이혼','이모','이세','이종','이성','이사','이름','이중')):return False
    return not (BANSTART.search(t) or BANEND.search(t))

def dictionary():
    old=vocabulary(TURBO_DEST/'shortlist.csv')
    proposals=list(read_jsonl(DEST/'dictionary.jsonl'))
    assert [r['term'] for r in proposals]==[r['term'] for r in pending()]
    cat={t:c[0][0] for t,c in old.items()}
    rows={}
    def add(w,t,kind,fuzzy=False):
        rows[w]=dict(word=w,tag=canonical(t),kind=kind,category=cat.get(t,cat.get(canonical(t),'')),fuzzy=fuzzy)
    for t,(cats,freq) in old.items():
        add(t,t,'base',len(t)>2 and t not in ALIASES and len(cats)==1 and usable(t))
    for r in proposals:
        t=r['term']
        if not r['selected'] or not usable(t):continue
        assert t not in old
        cat[t]=r['category']
        add(t,t,'dictionary',len(t)>2 and t not in ALIASES)
    for w,t in ALIASES.items():
        if w not in rows and t in cat and not w.startswith(('는','로')):add(w,t,'alias')
        if w in cat and t not in rows:
            cat[t]=cat[w]
            add(t,t,'alias')
    for category,terms in RESTORE.items():
        for t in terms.split():
            assert legacy(t)!=t
            cat[t]=category
            add(legacy(t),t,'legacy')
    for w,t in SPELL.items():
        if w not in rows and t in cat:add(w,t,'spelling')
    return list(rows.values())

def prepare():
    base=json.loads((V3/'by-work.json').read_text())
    terms=dictionary()
    write_jsonl(DEST/'lexicon.jsonl',terms)
    (DEST/'words.tsv').write_text(''.join(f"{r['word']}\t{int(r['fuzzy'])}\n" for r in terms))
    (DEST/'ids').write_text(''.join(k+'\n' for k in base))
    assert len(base)==1000
    print('lexicon',Counter(r['kind'] for r in terms))
    return terms,base

def benchmark(rounds=3):
    """Measure initialization + scan + serialization. Compare every hit, including offsets."""
    trials=[];digest=None
    for turn in range(rounds):
        for slow in ([True,False] if turn%2==0 else [False,True]):
            args=[DEST/'match',DEST/'words.tsv',DEST/'confusion.tsv',DEST/'ids',SAMPLE]
            out=subprocess.run(args+(['--reference'] if slow else []),capture_output=True,check=True)
            h=hashlib.sha256(out.stdout).hexdigest()
            if digest is None:digest=h
            assert digest==h
            result=json.loads(out.stderr)
            assert result['lines']==354776
            trials.append(result)
            if not slow and turn==0:(DEST/'hits.tsv').write_bytes(out.stdout)
    ms=[statistics.median(x['elapsed_ms'] for x in trials if x['reference']==v) for v in (True,False)]
    report=dict(ms=ms,speedup=ms[0]/max(ms[1],1),sha256=digest,runs=trials)
    print('search',ms,report['speedup'],trials[-1])
    (DEST/'benchmark.json').write_text(json.dumps(report,indent=2))

def shortlist(t,x,a,b,kind):
    left=x[max(a-5,0):a];right=x[b:b+10]
    if t in ('의사랑','단행보'):return False
    if kind=='spelling' and t=='학교':
        return not left.endswith(('과','대')) and right.startswith(('에','가','는','를','로','에서','생활','수업'))
    if t in ('남자친구','여자친구') and left.endswith('전'):return False
    if t in ('선배','누나','후배','언니','아빠','오빠','형님','형','언니들'):
        # Kinship or role needs more than an isolated vocative.
        if not (re.search('친$|우리$|내$|같은학교|동아리|학교|직장|회사|부활동|동생|남매|가족|학년|자매|쌍둥',x) or right.startswith(('로서','사이','와','랑','의동생','하고','인','이었','입니다','이다','인데','이자','에게'))):return False
    if kind=='fuzzy':
        if t=='드레스' and left.endswith('스') and x[a:b]=='트레스':return False
        if right and '가'<=right[0]<='힣' and not re.match('이|에|가|도|[는은을를의]|들|야|로|과|와|님|[하했한해]|다|인|야|라|네|랑|죠|씨|만|부터|처럼|까지|보다',right):return False
        if t[-1] in '은는이가로에을를의한들하해' and x[b-1]!=t[-1]:return False
    if t=='꽃집' and re.match('어|히|었|지|는|고|을|게|자|으|다|혀|기|하',right):return False
    if t=='남편' and left.endswith('전'):return False
    if t=='엘프' and left.endswith(('다크','하프')):return False
    return True

def excerpt(lines,i,a,w):
    row=lines[i];x=row['text'];b=a+len(w)
    snippet=x[max(a-15,0):a]+'〈'+w+'〉'+x[b:b+17]
    if len(snippet)<19:
        if i>0 and lines[i-1]['page']==row['page']:snippet=lines[i-1]['text'][-12:]+' / '+snippet
        if i+1<len(lines) and lines[i+1]['page']==row['page']:snippet+=' / '+lines[i+1]['text'][:12]
    return snippet

def context_hints():
    return {legacy(t):t for t in sorted(READINGS,key=len,reverse=True)}
def plans():
    from kiwipiepy import Kiwi
    kiwi=Kiwi(num_workers=1)
    terms=list(read_jsonl(DEST/'lexicon.jsonl'))
    base=json.loads((V3/'by-work.json').read_text())
    known=defaultdict(set)
    with (V3/'decisions.csv').open(encoding='utf-8-sig') as f:
        for d in csv.DictReader(f):known[d['work_id']].add(canonical(d['term']))
    exact=defaultdict(set);data=defaultdict(list)
    with (DEST/'hits.tsv').open() as f:
        for line in f:
            k,row,a,n,i,q=map(int,line.split())
            data[k].append((row,a,n,i,q))
            if not q:exact[k].add(terms[i]['tag'])
    # Don't propose an OCR edit to a common expression or a different established word.
    with (TURBO_DEST/'all.csv').open(encoding='utf-8-sig') as f:
        common={r['term'] for r in csv.DictReader(f) if int(r['works'])>=150}
    legacy_keys=context_hints()
    assert all(x['source']=='decoded' for x in csv.DictReader(SAMPLE.open(),delimiter='\t',quoting=csv.QUOTE_NONE) if x['work_id'] in base)
    routes=Counter();proposals=[];hints=Counter()
    rank={'dictionary':0,'alias':1,'legacy':2,'spelling':3,'fuzzy':4}
    for k,ls in works():
        if str(k) not in base:continue
        byrow={r['line']:j for j,r in enumerate(ls)}
        nouns={};spans=defaultdict(list)
        for row,a,n,i,q in data[k]:
            if not q:spans[row].append((a,a+n))
        found=defaultdict(list)
        for row,a,n,i,q in data[k]:
            r=terms[i];tag=r['tag'];kind='fuzzy' if q else r['kind']
            if kind=='base' or tag in known[str(k)]:continue
            j=byrow[row];x=ls[j]['text'];w=x[a:a+n]
            if q:
                if tag in exact[k] or w in common:continue
                if q<3 and len(w)==3:continue
                if r['category'] in ('사건·상황','취향·행동') and len(w)==3 and q<5:continue
                if w[0]!=tag[0] and a>0 and x[a-1] in '이그저하의가':continue
                if any(s in w for s in ('싶어','하고','하지','하는','있어','하니','는데','해야','한다','했어','해줘','네요','거야','하면')):continue
            else:assert w==r['word']
            if not shortlist(tag,x,a,a+n,kind):continue
            if kind=='dictionary' and n==2:
                if row not in nouns:
                    nouns[row]={(p.start,p.len) for p in kiwi.tokenize(x) if p.tag.startswith(('NNG','NNP','SL'))}
                if (a,n) not in nouns[row]:continue
            if kind=='legacy' and any(l<=a and a+n<=h and h-l>n for l,h in spans[row]):continue
            # Avoid recovering broad aliases solely from more specific exact spans.
            if any(len(prev)>n and any(x.startswith(prev,pos) for pos in range(max(0,a+n-len(prev)),a+1)) for prev in base[str(k)]):continue
            item=dict(term=w,line=row,page=ls[j]['page'],start=a,confidence=ls[j]['confidence'],support=q,route=kind,
                      quote=excerpt(ls,j,a,w))
            found[tag].append((item,r['category']))
        for tag,items in found.items():
            items.sort(key=lambda z:(rank[z[0]['route']],-z[0]['confidence'],-len(z[0]['quote'])))
            first,cat=items[0];route=first['route']
            chosen=[first]
            for other,_ in items[1:]:
                if other['page']!=first['page'] and other['quote']!=first['quote']:
                    chosen.append(other);break
            ctx=' | '.join(it['quote'] for it in chosen)
            alt=[]
            for src,dst in legacy_keys.items():
                if src in ctx and not any(src in longer for longer in legacy_keys if len(longer)>len(src) and longer in ctx):
                    hints[dst]+=1
                    alt.append(src+'≈'+dst)
            if alt:ctx+=' ('+', '.join(alt)+')'
            proposals.append(dict(work_id=k,tag=tag,route=route,category=cat,hits=len(items),evidence=chosen,input=f"{tag} [{first['term']}] {ctx}"))
            routes[route]+=1
    assert len(proposals)==len({(r['work_id'],r['tag']) for r in proposals})
    print('plans',len(proposals),routes,hints)
    write_jsonl(DEST/'plans.jsonl',proposals)
if __name__=='__main__':
    prepare()
    benchmark()
    plans()
