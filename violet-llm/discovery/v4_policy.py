"""Lexical checks shared by the published result and the automatic evaluation."""
# Non-standalone forms, sentence fragments, credits and unresolvable names seen in
# the proposed vocabulary. No work IDs, vote results, or evaluation labels.
NON_TAGS=frozenset("""
걸래 꿀력 논리 모시 신불 신타 하학 큐베
가게로 간호사가 갑자기애널 강아지같 같이대학 건섹스 게이녀석 겨드랑이에 경찰이다 고딩이 고머리
고우리 고육변기 고정자 고카메라 고프로듀서 고회장 과장님이 교수님이 교장과 교장이 군에있
그건남편 그런도구 그럼침대 그럼콘돔 그린사람 급마족 기놀이 기사님이 기아빠 기케이크 나꼬리 나남자친구
나는여신 나는팬티 나대장 나처녀 나침대 나카선배 남편분이 남편인 내가담임 내가제독 내성처리
내속옷 내수영복 내신부 내장난감 내조카 내첫키스 내휴대폰 너는우리들 네가방 노예로팔려 노인이
누나로 누나이쪽 능력있 다아야카 다음장소로 담배피 당신의아내 더쾌락 동아리에 뒷구멍에 드래곤이
드레스가 라돼지 라마사 런관계 로리년 리는가슴 리선생님 리신부 리이모 린용사 마가슴 마력이 마법과
마사지라 마스다 마을로 마치선생님 마코토군이 만한남자 면마왕 면메이드 면여동생 모델같 모선배
몸이멋대로 무녀라 바로학교 바이브와 방송중에 방에데려 번역작 보지구 부의에이스 분명남편 사령관과
사의명령 사츠키짱 사키군 사토선생님 삽입하 상업지 상의가슴 상의보지 생일축하해 선배선배 선생님까지
선생님들께 선생님뿐 세뇌에 세뇌하 섹시한 손가락넣 수녀님이 수업받 수업시간에 수영복이 수영하 스클럽
씨가남편 아버지께 아사령관 아지트로 아지휘관 아카기씨가 알바중에 암컷노예로 애인과 어떤임무
어리광부리 어학교 언니의사 얼마나싸 없는성욕 여기화장실 여왕님이 연구소로 연예인이 연인이 오늘도학교
오늘은파파 오마케책 오타쿠라 요마가 요사령관 요사모님 요선생님 요우무 요키스 욕조에들어 용사인데
운행동 유이네 육변기년 육변기로 으로최면 음탕한년 의사각 의사자 의상이 의식사 의원인 의자식 의자지밀크
이모도 이사장님이 인남성 인아줌마 인학원 인형들이 임무에 임무중에 임신시켜줘 입술로 있는누나
자선생님 자아누나 자위그 자전거로 자지가가슴 자지넣어 자지로자궁 자지를넣 자카메라 잡아먹히 장남감
적인치료 전립선이 제성벽 제우유 졸업후에 좀더선배 죠가사키 지만마물 지하에 지휘관과 지휘관도
집엄마 집에찾아온 짱네집 책상이 처녀따위 천사와 촉수가 촉수에 촉수와 최고옷 치르노 카리씨 카메라로찍
카의팬티 케이크를먹 코치랑 코치로서 콘돔사 탯줄이 토라노아나 파티라 팬박스 팬티가보 팬티사 페르시카
폐로몬 포즈를취하 하는성노예 해사정 해상대 했다는소문 허벅지와 헤어졌 헤엄치 형수와 호의가슴
화연구부 회사정 힘을빼앗
""".split())

def automatic(r):
    if not r['selected']:return False
    return r['tag'] not in NON_TAGS

import re
from recovery_rules import META, NEG, FACT

# Freeze after the initial draw. The later confirmation set excludes that draw.
# Only dictionary and alias hits can qualify without a manual OCR check.
AMBIGUOUS=re.compile('(?:우유|마약|스위치|로션|아쿠아|거북|주머니|봉지|라면|용기|동성애|드라마|세이프|저기압|구슬|거머리|원숭이|창녀|토끼|흉기|바닐라|리바이브|파라다이스|선수|휴지|우상|의사|버진|폭군|거짓말쟁이|취급|스텝|상자|템포|장애|시트|왕궁둥이|버튼|패드)$')
NON_STORY=re.compile('작가|역자|번역|오마케|단행본|동인지|후기|식자|발행|출처|독자|편집|그렸|커미션|제작|무단|다운로드|연재|감상|인쇄|감사합니다|서클')
WEAK=re.compile('처럼|같[은아이]|이야[?？]|인가|아니|아냐|없|못해|하고싶|할까|되면|라면|해줘|할래|주세요|이라도|가자|하자|예정|하지마|[?？]')
ROLE=re.compile('^(?:남편|여자친구|남자친구|아내|어머니|아버지|부친|모친|선배|후배|선생님|교수님|여고생|여학생|매니저|고등학생|직장인|점장님|사장님|과장님|전남자친구|전여자친구|아르바이트생|교장선생님|코치님)$')
LINK=re.compile('^(?:의|분[은이가과도]|과|와|랑|에게|이랑|한테|인[가-힣]|이다|입니다|이었다|였[어다]|이었|으로서|로서)')
def strict(r):
    if r['route'] not in ('dictionary','alias') or not automatic(r):return False
    t=r['tag']
    if AMBIGUOUS.fullmatch(t):return False
    strong=0
    for e in r['evidence']:
        q=e['quote']
        if e['route'] not in ('dictionary','alias') or META.search(q) or NON_STORY.search(q):continue
        left,_,after=q.partition('〈'+e['term']+'〉')
        left=left.split(' / ')[-1][-8:]
        tail=after.split(' / ')[0][:13]
        if NEG.match(tail) or WEAK.search(tail) or e['confidence']<.81:continue
        if len(left+tail)<3 or len(re.findall('[가-힣]',left+tail))<3:continue
        if ROLE.fullmatch(t) and LINK.match(tail) or FACT.match(tail):return True
        strong+=1
    return len(r['evidence'])>=2 and strong>=1
