"""Reuse reviewed discoveries against other works without another model pass."""
from free_evidence import D,DEST,works,json,Counter,NON_STORY,re,norm,NEG
from collections import defaultdict
OUT=D/'transfer'
from functools import lru_cache

@lru_cache(maxsize=1)
def baseline():
    return json.loads((DEST/'by-work.json').read_text())
def vocabulary():
    return sorted({r['tag'] for r in json.loads((DEST/'audit.json').read_text()) if r['label']=='추가' and r['novel']})
seen={p.stem for p in (D/'raw').glob('*.json')}
def scan():
    base, vocab = baseline(), vocabulary()
    pattern=re.compile('|'.join(sorted(vocab,key=len,reverse=True)))
    for k,rows in works():
        i=str(k)
        if i not in base:continue
        hits=defaultdict(list)
        for j,r in enumerate(rows):
            s=norm(r['text'])
            if r['confidence']<.75 or NON_STORY.search(s):continue
            for t in set(pattern.findall(s)):
                if t not in base[i]:
                    hits[t].append([r['page'],r['line'],s,j])
        for t,hs in sorted(hits.items()):
            hs.sort(key=lambda h:(bool(NEG.search(h[2])), -min(len(h[2]),32)))
            j=hs[0][3]
            yield dict(work=i,tag=t,fresh=i not in seen,hits=hs,context=' / '.join(v['text'] for v in rows[max(0,j-1):j+2]))
if __name__=='__main__':
    print(vocabulary())
    OUT.mkdir(exist_ok=True)
    a=list(scan())
    print(len(a),Counter(r['fresh'] for r in a),Counter(r['tag'] for r in a))
    (OUT/'candidates.json').write_text(json.dumps(a,ensure_ascii=False))

# Match a concept only with a domain-specific reading or independent pages.
BLOCK=re.compile(r'하고싶|하고싶|거라면|할거|해주|해라|해주세요|달라|지마|해볼|없었|아닐|안돼|같은걸|할수|한다면|부터는|할까|원해|하자|까지도|일러스트|후일담|그렸|그린|코믹|독자|옮긴|장르|작품|만화가|예고|작가|표지|신간|발매|모집|편집|역식|트위터')
EXCLUDE={
'요가':'필요가|요가[까만지아]|세요가','과자':'과자[지신연궁기]|결과자|과자세','사정':'가정사정|개인사정|사정[을이]설명|사정상|사정이있|사정도모|사정거리|형편|사정이생|사정에의|속사정|뒷사정|그런사정|여러사정|사정아|사정을듣|사정이야|사정이니|사정이라|이런사정|통사정',
'정액':'정액제|정액권|월정액','배구':'배구멍|배구나|선배구','소녀':'소녀[시만]|소녀풍|소녀처럼|소녀물|미소녀게임','공주':'공주님안기|공주님처럼|공주님취급','미약':'미약[하한했해]|미약하지만','배신':'배신하지|배신자','가문':'가문제|가문을열|가문앞|가문밖|가문을닫','투사':'투사[되하]|투사체','금기':'지금기|방금기','독기':'독기록','할아버지':'할아버지처럼'}
STRONG={
'사정':'사정(?:했|한후|한뒤|한거|한것|하고있|중|해버렸|해버린|했다|시키고있|시켰)|(?:연속|번째|첫|회|대량|강제)사정',
'정액':'정액(?:이|을|으로|으로는|투성이|냄새|범벅|때문|까지|뿐|도|만|과|이다)|(?:흘러|가득|넘치|묻어|나온|나오는|끈적|잔뜩|쏟아|뿌린|나왔|마셨|삼킨|쌌던|고인|많은|대량의).{0,6}정액',
'소녀':'소녀(?:였다|이다|입니다|가있었|의이름|라고불리|는지금|를만났)',
'요가':'요가(?:수업|매트|강사|교실|자세|학원|센터|클래스|동작)',
'과자':'과자(?:를먹|먹|봉지|가게|를만|를사|를전부|를받)|(?:산|먹던|만든|구운)과자',
'공주':'왕국|왕녀|왕실|왕궁|국왕|공주전하','가문':'가문(?:을잇|의후계|의장남|의명예|을위해|의딸|의일원|에서태어)',
'연습':'연습(?:했|중|하고있|하고있었|하던|해왔|을시작|을했|상대|경기|을하고|이끝|후|하다가|하는중|하느라)',
'약혼':'약혼(?:자|녀|했|을했|상대|남|한사이)','배신':'배신(?:했|당|해버렸|한거|하게됐|한것|한놈|한여자)',
'세뇌':'세뇌(?:가풀|당|된|됐|완료|시켰|한것|장치|되어|하고있|했)',
'미약':'미약(?:효과|성분|을먹|을탔|을넣|이들|을마|때문|을탄|이섞|을투여|을발)',
'휴가':'(?:여름|겨울|출산|유급|장기|특별)휴가|휴가(?:중|를썼|를받|를내|가끝|를나|를보내)',
'학창시절':'학창시절[에는의부때]|학창시절부터','행방불명':'행방불명(?:된|이되|이됐|의|자|이다|상태)',
'박사':'박사학위|박사님','육상부':'육상부(?:원|의|에소속|인|에서|를그만|부장)','양아치':'양아치(?:들|였다|에게|한테)',
'고양이':'고양이(?:를키|를주|를기|가있|를데|를돌|의귀|귀|꼬리|였다|입니다|한마리)|(?:기르는|키우는|길|아기|새끼)고양이',
'배구':'배구(?:부|팀|경기|선수|대회|공|연습)','할아버지':'(?:우리|내|제|친|외)할아버지|할아버지(?:가돌아|의유산|의손)',
'집착':'집착(?:하던|했|하고있|하는|이심|때문)','주인님':'주인님(?:께서|께서는|의명령|이내|이시|한테|께복종)',
'취재':'잠입취재|취재(?:하러|차|기록|중|를하|를했)','재수생':'재수생(?:이다|이야|인|입니다|으로)',
}
def select(r,base=None):
    if base is None:base=baseline()
    t=r['tag']
    if any(t in s for s in base[r['work']]):return 'overlap',[]
    hits=[]
    for p,l,s,j in r['hits']:
        if len(s)<5 or NEG.search(s) or BLOCK.search(s) or (t in EXCLUDE and re.search(EXCLUDE[t],s)):continue
        if any(h[2]==s for h in hits):continue
        hits.append([p,l,s])
    strong=[h for h in hits if t in STRONG and re.search(STRONG[t],h[2])]
    if strong:return 'specific',strong[:2]
    if t not in {'사정','과자','요가','가문','배구','금기','투사','독기','공주','소녀','주인님'} and len(set(h[0] for h in hits))>=2:return 'repeat',hits[:3]
    return 'review',hits[:2]
def proposals():
    a=json.loads((OUT/'candidates.json').read_text())
    for r in a:r['route'],r['proof']=select(r)
    return [r for r in a if r['proof'] and r['route']!='review']
def ordered():
    return sorted(proposals(),key=lambda r:(r['tag']=='정액',r['tag']))

def strong(r):
    t=r['tag']
    if t=='정액':
        return any(re.search(r'정액(?:범벅|투성이|이(?:들어|가득|흘러|올라|쏟아|넘쳐|나오|잔뜩|묻|뿜|짜여)|으로.{0,6}(?:가득|질퍽|끈적|더럽|엉망|질척)|을.{0,8}(?:쌌|마셨|삼켜|먹어|뿜어|발사한|흘리))',s) and not re.search('주세요|싶|테니까|할게|다면|지도몰',s) for _,_,s in r['proof'])
    if t=='사정':
        return any(re.search('사정(?:했|했다|하고있|해버렸)',s) and '착각' not in s for _,_,s in r['proof'])
    if t=='연습':return any(re.search('연습(?:했|해왔|하고있|을했|을계속하고|이끝|하던|하다가)',s) for _,_,s in r['proof'])
    return r['route']=='specific' and t in {'학창시절','행방불명','약혼','육상부','배구','휴가','배신','박사','세뇌','가문','재수생','할아버지','공주','양아치'} and not any(re.search('기대를배신|빌려온|당하렸|탈퇴',s) for _,_,s in r['proof'])
