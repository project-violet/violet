"""Revisit cached proposals using source lines from the same work. CPU only."""
from collections import defaultdict,Counter
import json,re,random
from work_candidates import OUT,works
from v4_policy import NON_STORY

D=OUT/'free-tags'
DEST=D/'evidence'
def baseline():
    return json.loads((OUT/'implicit-tags/by-work.json').read_text())
NEG=re.compile(r'[?？]|아니[라고야었잖]|아닌|않[은는아]|만약|하려고|할까|해볼|한다면|라면|거야|할게|해줘|하자|싶다|예정|내일|다음에|후기|번역|감사합니다|그려봤|소재로|광고|모집|그렸|만든책|작품|기대해')
META=re.compile('성인만화|동인만화|동인지|만화책|성인물|작가후기|후기|번역|호칭|주인공$')
FACT=re.compile('였다|이었다|이다|입니다|랍니다|했다|했어|됐다|됐다|당하|하는중|살고있|출신|시작했|하고있|다니고|근무|소속|맡고|붙잡|태어|사망|돌아가셨|발견|취득|일하는|입고|입은|하고있|착용|덕분에|에다니|하고있는')
CUES={
 '부모사망':('부모','돌아가신|돌아가셨|사망|잃었'),
 '유리세공':('유리','녹인|녹여|세공|가공'),
 '불임':('아이|아기|임신','가질수없|못낳|못가|할수없|불가능'),
 '학창시절':('학년|학교','선배|후배|반장|동급생|부활동'),
 '소꿉친구':('어릴|어렸|어린시절','친구|소급친구'),
 '고민상담':('고민','들어주|듣고|상담'),
 '일대일대결':('일대일','싸움|싸우|쓰러졌|대결|결투'),
 '비혈족':('혈족은아니|피가이어지지|피가섞이지','누나|남매|동생|오빠|형제|가족'),
 '미래사회':('서기','2[1-9][0-9]{2}년'),
 '인질사건':('인질','잡|구출|풀어|셋|범인'),
 '아침조깅':('아침','조깅|달리고'),
 '선배후배':('선배','후배'),
 '모녀관계':('친모|어머니|엄마','우리딸|내딸|딸이'),
 '남매관계':('남매|친오빠|친누나','여동생|남동생|동생|오빠|누나'),
 '스승과제자':('제자','스승|사부|제자로서'),
 '사제지간':('제자','선생|스승|사제지간'),
 '약혼관계':('약혼녀|약혼자','나의|내|의약혼|우리'),
 '키성장':('키가','자라|컸|커졌'),
 '격리생활':('격리','시켰|시켜주|생활|지냈'),
 '방과후문예부':('방과후','문예부'),
}
def norm(t):return re.sub(r'\s','',t)
def decide(r,lines):
    t=r['tag']
    if META.search(t) or len(t)>7:return 'review',[]
    hits=[]
    for page,line,s in lines:
        if t in s and not NEG.search(s) and len(s)>=max(5,len(t)+2):
            if not any(s==h[2] for h in hits):hits.append((page,line,s))
    pages={h[0] for h in hits}
    if len(pages)>=2:return 'repeat',hits[:4]
    for h in hits:
        if FACT.search(h[2]) and len(h[2])>=7:return 'fact',[h]
    if t in CUES:
        for h in lines:
            if all(re.search(k,h[2]) for k in CUES[t]) and not NEG.search(h[2]):return 'paired',[h]
    return 'review',hits[:2]
def collect():
    dev={r['work'] for r in json.loads((D/'tuning/review.json').read_text())}
    groups=defaultdict(list)
    for r in json.loads((D/'partial-candidates.json').read_text()):groups[r['work']].append(r)
    out=[]
    for k,rows in works():
        i=str(k)
        if i not in groups:continue
        lines=[(v['page'],v['line'],norm(v['text'])) for v in rows if v['confidence']>=.75 and not NON_STORY.search(v['text'])]
        for r in groups[i]:
            route,hits=decide(r,lines)
            out.append(dict(r,route=route,hits=hits,dev=i in dev))
    assert len(out)==2081
    return out
if __name__=='__main__':
    DEST.mkdir(exist_ok=True)
    rows=collect()
    print(Counter((r['dev'],r['route']) for r in rows))
    (DEST/'rows.json').write_text(json.dumps(rows,ensure_ascii=False))

def ordered(rows):
    return sorted([r for r in rows if r['route']!='review'],key=lambda r:r['dev'])
