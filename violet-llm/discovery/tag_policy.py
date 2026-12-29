"""Offline OCR policy. Scores order the review queue, they are not probabilities."""
from collections import defaultdict, Counter
from dataclasses import dataclass
import hashlib
import json
import re

from architecture_replay import V4, FINAL, read
from implicit_tags import RULE
from implicit_check import strict as confirmed_cues
from recovery_rules import FACT, NEG, META, CROSS
from v4_policy import NON_STORY, NON_TAGS, AMBIGUOUS, LINK
from transfer_tags import EXCLUDE, STRONG

# Stable integer concept keys are independent of insertion order.
def concept_id(name):
    return int.from_bytes(hashlib.blake2b(name.encode(), digest_size=8).digest(), 'big') >> 1


@dataclass(frozen=True)
class Term:
    word: str
    tag: str
    category: str
    kind: str
    fuzzy: bool = False


@dataclass(frozen=True)
class Line:
    page: int
    confidence: float
    raw: bool
    text: str


def vocabulary(extra=()):
    lex = [json.loads(l) for l in (V4/'lexicon.jsonl').read_text().splitlines()]
    entries = {r['word']: Term(**r) for r in lex}
    for t in sorted(read(FINAL/'dictionary.json')):
        entries.setdefault(t, Term(t, t, '확장', 'extension'))
    for term in list(entries.values()):
        entries.setdefault(term.tag, Term(term.tag, term.tag, term.category, 'literal'))
    for r in extra:
        t = Term(**r)
        if t.kind not in ('literal','alias','extension','spelling') or t.word in entries:
            raise ValueError(f'Invalid or conflicting new form: {t.word}')
        entries[t.word] = t
    for t in entries.values():
        if not all(re.fullmatch('[가-힣]{2,7}', s) for s in (t.word,t.tag)):
            raise ValueError(f'Unsupported term {t}')
        if entries[t.tag].tag != t.tag or (t.fuzzy and len(t.word) < 3):
            raise ValueError(f'Inconsistent term {t}')
    return list(entries.values())


# Frozen tag-level prior from the development cohort. Never look up a work's label.
def prior():
    names = [json.loads(l)['tag'] for l in (V4/'lexicon.jsonl').read_text().splitlines()]
    positives = read(FINAL/'by-work.json')
    support = Counter(t for tags in positives.values() for t in tags)
    seen = defaultdict(set)
    with (V4/'hits.tsv').open() as f:
        for line in f:
            work, _, _, _, index, edit = line.split()
            if edit == '0':
                seen[names[int(index)]].add(work)
    for r in read(FINAL/'candidates.json'):
        seen[r['tag']].add(r['work'])
    return {t:(n, len(seen[t])) for t,n in support.items()}


CUES = defaultdict(list)
for tag, patterns in RULE.items():
    for group, p in enumerate(patterns):
        for word in p.pattern.split('|'):
            CUES[word].append((tag, group))
SHORT = ['낳','딸']
assert sorted(w for w in CUES if len(w)==1) == SHORT
CLUES = sorted(w for w in CUES if len(w)>1) + SHORT
assert all(re.fullmatch('[가-힣]{1,7}',w) for w in CLUES)
FRAGMENT = re.compile('(?:에서|으로|에게|하고|라고|하는|했다|한다|하지|하는데|이다|했다가|해줘|한테|였다|하기|있는|해야|하는것|[을를의])$')
WEAK = re.compile('같[은아]|처럼|아니|아닌|아냐|하고싶|하고파|했으면|해줘|해볼|주세요|할까|할래|겠어|하자|못해|할거|내일|예정|만약|라면|[?？]')
BOUND = re.compile(r'^(?:$|[^가-힣]|은|는|이|가|을|를|께|에|의|와|과|도|만|랑|로|인|들|님|씨|한테|이다|이라|에서|으로|에게|한뒤|하고|했|하던|하는|중|였다|부터|까지|인데)')
ROLE_WORDS = set('언니 형님 오빠 누나 선배 후배 엄마 아빠 동생 아저씨 아줌마 할아버지 형아'.split())
WEAK_TERMS = set('인간 여성 남성 미인 욕망 몸매 약속 변태 소녀 사정 다음 이번 사람 사원 조교장 혀로 절정을맞 늙은 구멍보지 네보지 주름 진동 이웃집 교미하 후타나리아 친구 반응 감정 도망 여자 남자 기분 옛날 소리 피부 혼자 장난 부탁 가슴 자지 보지'.split())
NOUN = re.compile(r'^(?:에서|으로|에[서도]|에게|들이|을|를|과|와|한테|의|인데|이라는|이었던|가된|인[가-힣]|[은는이가][가-힣])')
PLACES = set('학교 고등학교 대학교 중학교 교실 도서실 도서관 화장실 아파트 사무실 편의점 영화관 호텔 러브호텔 기숙사 레스토랑 수영장 공원 침실 지하철 빌라 노래방 거실 목욕탕 욕실 보건실 전철 학원 병원 회사 체육관 공항 해수욕장 출장지 대학교 남자화장실 교무실 탈의실 운동장 현관 자택 사무소 여관 온천 부실'.split())
OBJECTS = set('수영복 스마트폰 휴대폰 교복 체육복 속옷 팬티 카메라 목걸이 넥타이 원피스 비키니 안경 메이드복 드레스 미니스커트 경찰복'.split())
IDENTITY = set('소꿉친구 동급생 고등학생 선생님 아르바이트 남자친구 여자친구 여동생 남동생 남편 아버지 어머니 대학생 직장인 직장동료 아이돌 마법소녀 학생회장 간호사 프로듀서 가정교사 여대생 유부녀 부장님 사장님'.split())
BAD_EDGE = re.compile('스트레스|필요가|요괴도|가정사정|여자친구인척|선배구나|부부장|고정액|아내려|제자궁|모자라')
BAD_LEFT = {'남자친구':('전',),'여자친구':('전',),'남편':('전',),'드레스':('스',),
            '괴도':('요',),'요가':('필',),'학교':('대','고등','중','초등')}
BLOCKED = {k:re.compile(v) for k,v in EXCLUDE.items()}
AFFIRM = {k:re.compile(v) for k,v in STRONG.items()}
PRESENT = re.compile(r'^(?:이다|입니다|였다|이에요|이었|으로서|에다니|에서|에왔|에들어|에있는|을입|를입|입고|에살|로일하|의일원|를맡|을맡|로근무)')
# Negative evidence only vetoes the matching mention, not the work.
def judge_hit(term, line, start, end, edit, nested, meta):
    text = line.text
    t = term.tag
    right, left = text[end:end+14], text[max(0,start-9):start]
    local = left + text[start:end] + right
    if meta or line.confidence < .55:
        return 0,'metadata' if meta else 'low_ocr'
    if term.kind == 'legacy' and line.raw:
        return 0,'raw_legacy'
    if t in NON_TAGS or left.endswith(BAD_LEFT.get(t,())):
        return 0,'fragment'
    if t in BLOCKED and BLOCKED[t].search(local):
        return 0,'other_sense'
    if any(m.start() <= start and end <= m.end() and m.group()!=term.word
           for expr in (BAD_EDGE,CROSS) for m in expr.finditer(text)):
        return 0,'boundary'
    if NEG.match(right) or re.match('^(?:은|는|이|가|도)?(?:아니|아닌|아냐|없|하지마|하지않|해줘|해주세요|할예정|할까|할거|하고싶)',right):
        return 0,'negation_or_plan'
    if edit or term.kind in ('spelling','legacy'):
        return 25,'ocr_variant'
    if nested or not BOUND.match(right) and not FACT.match(right):
        return 30,'boundary_check'
    if line.confidence < .81 or WEAK.search(local) or len(text)<len(term.word)+2:
        return 40,'weak_context'
    if t in ROLE_WORDS or t in WEAK_TERMS or AMBIGUOUS.fullmatch(t) or FRAGMENT.search(t):
        return 45,'ambiguous'
    if (len(t)>2 and t.endswith(('하','하는','이랑','으로','에서','에게','한테','까지','부터','하여','하게','에'))
            or t.endswith(('슬라임이','메이드가','애액이','애널이','서큐버스가','유령이','수인들'))):
        return 35,'fragment_check'
    if t=='정액':
        if re.search('정액(?:범벅|투성이|이(?:들어|가득|흘러|올라|넘쳐|나오|잔뜩|묻|뿜|짜여)|으로.{0,6}(?:가득|질퍽|끈적|더럽|엉망|질척)|을.{0,7}(?:쌌|마셨|삼켜|먹어|뿜어|발사한|흘리))',local):
            return 88,'specific'
        return 52,'general_mention'
    if t in PLACES and NOUN.match(right) and not right.startswith(('가면','으로가자')):
        return 84,'place'
    if t in OBJECTS and (NOUN.match(right) or re.search('입고|갈아입|입은|벗고|벗은|차림|착용|신고|쓰고|찍었',local)):
        return 84,'object'
    if t in IDENTITY and len(term.word)>=3 and NOUN.match(right):
        return 84,'identity'
    if t in AFFIRM and AFFIRM[t].search(local):
        return 88,'specific'
    if t in ('임신','결혼','출산','강간','교제','최면','자살','약혼','고백','이혼','납치','감금') and not FACT.match(right):
        return 48,'event_unclear'
    if FACT.match(right) or (PRESENT.match(right) and not right.startswith('에서')):
        return 85,'fact'
    if term.category in ('관계','직업·역할') and LINK.match(right):
        return 74,'role'
    return 62,'mention'


def implicit_pairs(cues, lines):
    for tag, hits in cues.items():
        # Keep the closest pair of different clue families in a five-line window.
        hits.sort()
        best = None
        for i,(a,x,y,g,w) in enumerate(hits):
            for j in range(i+1,len(hits)):
                b,u,v,h,z = hits[j]
                if b-a > 4 or lines[b].page-lines[a].page > 1:
                    break
                if g==h or w==z or (a==b and u<y and x<v):
                    continue
                candidate = (b-a,-len(w+z),a,x,y,b,u,v)
                if best is None or candidate < best:
                    best = candidate
        if best:
            _,_,a,x,y,b,u,v = best
            quote = ' '.join(lines[k].text for k in sorted({a,b}))
            yield tag, confirmed_cues({'tag':tag,'quote':quote}), [(a,x,y),(b,u,v)]


def decide(lines, matches, terms, profile):
    """One decision per (work, concept). Evidence uses 1-based line, 0-based [start,end)."""
    groups = defaultdict(list)
    cues = defaultdict(list)
    for number, hits in matches.items():
        line = lines[number]
        meta = NON_STORY.search(line.text) or META.search(line.text)
        material = [(a,a+n,terms[i],s) for a,n,i,s in hits if i<len(terms)]
        for a,n,i,s in hits:
            if i>=len(terms) and not meta and line.confidence>=.75:
                word = CLUES[i-len(terms)]
                for tag,g in CUES[word]:
                    cues[tag].append((number,a,a+n,g,word))
        for a,b,term,s in material:
            nested = any(not edit and x<=a and b<=y and y-x>b-a and longer.tag!=term.tag
                         for x,y,longer,edit in material)
            strength,reason = judge_hit(term,line,a,b,s,nested,meta)
            route = 'jamo' if s else (term.kind if term.word!=term.tag else 'literal')
            groups[term.tag].append((strength,number,a,b,route,reason))
    decisions = {}
    for tag, hits in groups.items():
        hits.sort(key=lambda h:(-h[0],-lines[h[1]].confidence,h[1:4]))
        score,_,_,_,route,reason = hits[0]
        anchors, unique, pages = [],set(),set()
        for strength,j,a,b,_,_ in hits:
            line = lines[j]
            if line.text in unique:continue
            unique.add(line.text)
            if strength>=62:pages.add(line.page)
            if len(anchors)<3 and (strength>0 or not anchors):
                anchors.append((j,a,b))
        support,total = profile.get(tag,(0,0))
        stable = support>=3 and support>=.48*total
        # Repetition can promote good mentions. It cannot rescue a negative, a
        # guessed spelling, a truncated word or a bare family vocative.
        if len(pages)>=2 and score>=62:
            score=min(98,score+20)
            reason='multi_page'
        state = 'reject' if not score else 'review'
        if score>=82 and (stable or score>=85 and support>=2 and support>=.43*total):
            state='accept'
        importance = min(100, 6*min(len(unique),5)+10*min(len(pages),5)+min(len(tag),5)*4)
        decisions[tag] = (state,route,reason,score,importance,len(hits),len(pages),anchors)
    for tag, strong, spans in implicit_pairs(cues,lines):
        if tag not in decisions or decisions[tag][3] < 50:
            decisions[tag]=('review','context','paired',76 if strong else 50,30,2,
                            len({lines[n].page for n,_,_ in spans}),spans)
    return decisions
