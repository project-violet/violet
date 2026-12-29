"""Find work/tag pairs with no literal occurrence using distinct contextual cues."""
import re,json,random,hashlib,csv,sys
from collections import Counter,defaultdict
from work_candidates import works,OUT
from v4_candidates import read_jsonl,write_jsonl,DEST as V4,ALIASES
from v4_policy import NON_STORY
BASE=OUT/'ocr-expand'/'by-work.json'
DEST=OUT/'implicit-tags'
# Each space separates evidence families. Alternatives within one family count once.
RULES="""
학교 교실|교무실|교정에서|교장실 등교|하교|통학|방과후 수업|급식|종례|조회시간 반장|동급생|우리반|학급 담임|교장|학생회|전학생
교사 담임|교직|교원|가르치|가르쳐|수업을시작|수업시작 제자|우리반|학생들|학생이|학생에게 교실|교무실|교장|교과서 수업|반장|시험|채점|숙제
동급생 같은반|우리반|같은학년|반친구 전학|반장|학생|교실|담임|학교|친구
시험공부 시험|고사|수능|테스트 공부|복습|문제집|밤샘|벼락치기
운동부 부활동|동아리|부원|주장|부장님 시합|대회|훈련|연습|합숙 감독|코치|선수|운동장|체육관
회사 사원|직원|신입|사내|입사|퇴사|동료 사장|상사|부장|과장|대리님|전무|팀장 업무|근무|일정|회의|거래처|야근 출근|퇴근|직장|사무실
직장인 출근|퇴근|야근|직장|신입사원 회사|부장|상사|입사|업무|사무실|출장
야근 퇴근|업무|회사|사무실|잔업 밤늦|밤새|막차|심야|늦게까지|밤까지|철야|잔업
상사 부하|직속|신입사원|사원 과장|부장|사장|팀장|실장
병원 입원|퇴원|병실|응급실|수술실|진료실|외래|병동 의사|간호|환자|진료|검진 수술|검사|치료|주사|회진
의사 진료|진단|처방|집도|주치의|외과|회진|문진 환자|간호사|병원|진찰|병실|수술
부부 남편|신랑|서방님|유부남 아내|와이프|집사람|마누라|신부|유부녀 결혼|신혼|이혼|혼인|배우자
가족 아빠|아버지|부친 엄마|어머니|모친 아들|딸아이|내딸|우리딸|부모님|자식|자녀
남매 친오빠|친누나|친동생|여동생|남동생 오빠|누나|형제|친남동생|친여동생
자매 언니|여동생 언니랑|언니와|친언니|친동생|여동생
연인 사귀|사귄|사겼|교제|사귀었|남친|여친|남자친구|여자친구 데이트|기념일|커플|헤어|고백|애인|사귀기시작
결혼식 신랑|신부|웨딩 예식|웨딩드레스|축의금|하객|주례|부케|신혼여행|식장
동거 같이살|함께살|둘이살|같이살던|같이사는|같이살고 집에서|집에|집이|생활|이사|살기시작|살게된
임신 뱃속|배속에|태아|산모|산부인과|만삭|예정일|개월째|입덧 아기|아이|출산|낳|태어나|아빠
출산 낳았|낳은|낳고|태어났|태어난|태어나서|분만|진통 아기|아이|아들|딸|엄마|산모|자식
여행 관광|여행지|여정|관광객|숙박|여행사|휴가지|출발|휴가 여관|호텔|온천|공항|비행기|해변|리조트
해변 바다|바닷|해수욕|파도 모래|수영복|비키니|파라솔|해수욕장|해안
수영장 수영복|수영부|수영수업|수영시간|수영을|수영하 풀장|물속|물에|탈의실|수영부|수영수업|수영시간|학교수영|실내풀
목욕 욕조|욕탕|욕실|온천|탕에|노천탕 물에|몸을씻|씻고|들어가|들어오|씻어|뜨거운물|몸을담|비누|수건
호텔 숙박|체크인|체크아웃|프런트|객실|프론트 호실|숙박|객실|프런트|프론트|체크인|룸서비스
식당 주문|메뉴|웨이터|웨이트리스|식사 손님|주방|테이블|레스토랑|메뉴판
술자리 술을|술마|한잔|맥주|소주|와인|회식 취했|취해|건배|마시|마셔|뒤풀이|회식
전철 지하철|열차|차내|전동차|만차|막차|급행 역에|다음역|하차|승객|내리|출근|통학|승강장|만원
공항 비행기|항공|항공편|여객기 탑승|출국|입국|착륙|이륙|출발
휴대폰 스마트폰|핸드폰|휴대전화|폰으로|폰을|폰에|폰이 문자|전화|메시지|사진|연락|번호|화면|통화|찍어
전화 여보세요|수화기|통화|착신|벨소리 끊어|끊지|걸어|받아|번호|연락|여보세요|통화
촬영 카메라|캠코더|동영상|비디오|영상|사진 찍고|찍어|찍었|찍는|찍은|녹화|셔터|렌즈
생방송 시청자|방송중|방송을|방송이|인터넷방송|스트리밍 채팅|댓글|실시간|시청중|구독|후원
카페 커피|라떼|에스프레소|카푸치노|찻집|메이드복 주문|손님|점장|메뉴|아르바이트|알바
아르바이트 알바|시급|파트타임 점장|근무|가게|일하|일해|직원|편의점|손님
게임 플레이어|레벨업|던전|퀘스트|캐릭터|로그인|로그아웃|온라인|스테이지 공략|레벨|스킬|아이템|클리어|보스|파티원|몬스터|콘솔
마법 마력|주문을|마술사|마도사|지팡이|마도구|주술|마법진 소환|발동|시전|마력|마나|마술|마도|봉인|저주
전투 싸우|싸움|싸웠|싸워|전쟁|전장|격퇴|토벌 공격|방어|적군|무기|병사|용사|마왕|마물|몬스터|군대|부대
경찰 형사|순경|경관|파출소|수사관|경찰서 신고|수사|범인|체포|범죄|사건|조사
교회 수녀|신부님|성당|목사|성직자 기도|예배|신앙|주님|신자|고해
협박 약점|비밀|동영상|사진|증거 퍼뜨|뿌리겠|폭로|공개하|알려버|말해버|들키고싶지|시키는대로|유포
생일 태어난날|축하 케이크|선물|축하해|축하드
""".strip()
RULE={p[0]:[re.compile(x) for x in p[1:]] for p in map(str.split,RULES.splitlines())}
def best(hits,limit=4):
    options=[]
    for i,(j,a,b,g,word) in enumerate(hits):
        for k,c,d,h,w in hits[i+1:]:
            if k-j>limit:break
            if h==g or w==word or (j==k and a<d and c<b):continue
            options.append((k-j,-len(w+word),j,k,word,w))
    return min(options) if options else None
def scan(validation=False):
    DEST.mkdir(exist_ok=True)
    base=json.loads(BASE.read_text())
    assert set(RULE)<={r['tag'] for r in read_jsonl(V4/'lexicon.jsonl')}
    match=re.compile('|'.join(sorted({s for ps in RULE.values() for p in ps for s in p.pattern.split('|')},key=lambda s:(-len(s),s))))
    rows=[];n=lines=0
    for k,ls in works():
        if (str(k) in base)==validation:continue
        n+=1;lines+=len(ls)
        corpus='\n'.join(l['text'] for l in ls)
        indices=[j for j,l in enumerate(ls) if l['confidence']>=.75 and match.search(l['text']) and not NON_STORY.search(l['text'])]
        for t,ps in RULE.items():
            if t in base.get(str(k),[]) or t in corpus or any(a in corpus for a,v in ALIASES.items() if v==t):continue
            hits=sorted((j,m.start(),m.end(),g,m.group()) for j in indices for g,p in enumerate(ps) for m in p.finditer(ls[j]['text']))
            hits=[v for v in hits if not any(x[0]==v[0] and x[1]==v[1] and x[2]==v[2] and x[3]<v[3] for x in hits)]
            pairs=best(hits)
            if not pairs:continue
            _,_,j,h,a,b=pairs
            if ls[h]['page']-ls[j]['page']>1:continue
            window=ls[max(0,j-1):h+2]
            rows.append(dict(work_id=k,tag=t,cues=[a,b],pages=[ls[j]['page'],ls[h]['page']],lines=[ls[j]['line'],ls[h]['line']],quote=' / '.join(l['text'] for l in window),distinct=len({v[3] for v in hits}),repeat=len({ls[v[0]]['page'] for v in hits})))
    if validation:
        assert n==776
        return rows
    assert n==1000 and lines==354776
    random.Random(71).shuffle(rows)
    write_jsonl(DEST/'plans.jsonl',rows)
    print(n,len(RULE),len(rows),Counter(r['tag'] for r in rows))
    print(hashlib.sha256((DEST/'plans.jsonl').read_bytes()).hexdigest())
if __name__=='__main__':scan()
