"""A separate conservative subset. Preserve all broad results and the first tier."""
from contextlib import closing
import hashlib,json,re,sqlite3,zlib,random
from collections import Counter
from pathlib import Path
from tag_engine import DEFAULT,read,compact,digest,readonly
from tag_audit import interval
from tag_policy import PLACES,OBJECTS,IDENTITY,FACT,prior
from tag_confirmation import sample as first_draw

# Do not infer an event from a threat, counterfactual or figurative comparison.
MODAL=re.compile('으면|이라면|다면|했다간|였다간|려고|할걸|일까|걸까|려면|보자|하고자|해볼|해라|하라|하겠|갈까|쉴까|갈거|예정|앞으로|준비|가능|하자|오기전|전에|줄게|하기로|약속|금지|경험이없|생각|상상|계획|암시|시늉|제안|원해|원하는|소문|듯이|듯한|착각|거짓말|는척|인척|관해서|관한|대해서|면안|안하|아닐|않|못한|말아|했을텐|했을까|하지마|한다면|그렇다면|어떻게|일지도|이었던가|싶|나중|해달|가르쳐|도와줘|해주세요|영화|소설|연기|역할|연습삼아|대본|장면|신간|독자|여러분|감상|구입|그리|선생님의코멘트|촬영회|공개중|발매|아무래도|설마|의심|만약|때까지|할수|하기위해|한다고해|절대로|있을지|수있|이되면|보여줘|\bLV[0-9]')
AMBIG=set('유혹 오나홀 수사 조수 모델 키스 마스터 조교 주인님 거짓말 망상 종족 노출 발정 저항 포로 시골 일본 의식 음모 체력 진동 가족 촬영 마법소녀이 사정중에 알을낳 괴물이 강제 지배 연구 사모님 연습'.split())
ACTION=re.compile('^(?:[을를이가도은는])?(?:했[다어었지네고던으습]|해버렸|하고있|됐[다어었]|되었|당했|받았|한뒤|한후|이었|였다|였습니다|중인|중이|가되었|에다니|을입은|를입은|에서일하|에살고|을맡고|를맡고)')
FAMILY=set('어머니 아버지 누나 형님 오빠 언니 여동생 남동생 딸 아들 이모 조카 삼촌 자매 부부 남매 친척'.split())
KIN=re.compile('(?:우리|나의|내|너의|네|제|친|그녀의|그의|의붓|자기|여친의|동생의|남편의|엄마의|아빠의|그아이의|아이의)$')
PROF=set('선생님 교사 의사 간호사'.split())
DRESS=re.compile('입고|입었|벗겨|벗고|착용|차림|입은|갈아입|벗어|벗은|벗었|속으로|안으로')
PLACE=re.compile('^(?:에서|에|으로|로).{0,8}(?:다녔|다니|있[는었어다]|도착|들어|나왔|왔다|돌아|일하|살고|갔|만났|나가|지내|보냈|오던|하는중)')
LINK=re.compile('^(?:의|에게|한테|이랑|랑|께서|과|와|이다|이라고|입니다|인[가-힣]|으로서|이자|이었|였어|을|를|[이가은는][가-힣])')
BAD=re.compile('^(?:[은는을를의]|나의|그녀의|저의)|(?:했다|하고|하는|해줘|하는것|한다|당하|해버리|시켜|시킬|되어|[을를의에하])$')


def strict_proof(t,spans,support):
    n,total=support.get(t,(0,0))
    if n<5 or n<.53*total or t in AMBIG or BAD.search(t):return []
    clean=[]
    for row in spans:
        p,j,a,b,conf,raw,s=row
        if conf<.96 or MODAL.search(s) or len(re.findall('[가-힣]',s))<max(8,b-a+5):continue
        if re.search('[ㅏ-ㅣㄱ-ㅎ]{2,}|[A-Za-z]{3,}|[0-9]{4,}',s):continue
        left,tail=s[:a],s[b:]
        if t in PROF and (t!='선생님' or re.search('병원|진료|환자|수술|작가|원장|박사|만화|의사',s)):continue
        if t in FAMILY and not (KIN.search(left) or re.search('가족|혈연|남매|형제|자매|아들|엄마|아빠|딸|결혼',s)):continue
        if t in OBJECTS and not DRESS.search(s):continue
        if t in PLACES and not PLACE.match(tail) and not re.match('^(에서|에선|의|에다니|에있)',tail):continue
        if t in ('남자친구','여자친구','연인') and left.endswith(('전','가짜','계약')):continue
        if t=='선생님' and not re.search('학교|학생|교실|수업|담임|가르|선생님과|선생님한테|선생님의|선생님이',s):continue
        decisive=bool(ACTION.match(tail) or t in PLACES and PLACE.match(tail)
                      or t in OBJECTS and DRESS.search(s)
                      or t in IDENTITY-FAMILY-PROF and re.match('^(?:인[가-힣]|입니다|이었|이자|였다|으로서)',tail))
        if decisive or LINK.match(tail) or t in PLACES:clean.append((decisive,row))
    if any(a for a,_ in clean) or (len({row[0] for _,row in clean})>=2 and n>=8):
        return [row for _,row in clean]
    return []


def refine(path):
    profile=prior()
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True)) as db,db:
        db.execute('CREATE TABLE IF NOT EXISTS precise(work INTEGER,concept INTEGER,proof BLOB,PRIMARY KEY(work,concept)) WITHOUT ROWID')
        version=digest(Path(__file__))
        key=db.execute("select value from meta where key='refinement'").fetchone()
        if key and key[0]!=version:raise ValueError('Use a new export for another rule version')
        if key:return
        for w,c,t,proof in db.execute('select work,concept,name,proof from tag join concept on concept.id=tag.concept where priority=1'):
            keep=strict_proof(t,json.loads(zlib.decompress(proof)),profile)
            if keep:db.execute('insert into precise values(?,?,?)',(w,c,zlib.compress(compact(keep).encode(),1)))
        db.execute('create index precise_by_tag on precise(concept,work)')
        db.execute("insert into meta values('refinement',?)",(version,))
        print(db.execute('select count(*),count(distinct work),count(distinct concept) from precise').fetchone())


def freeze(db):
    # Exclude prior evaluation IDs, including other works with identical OCR.
    prev=read(DEFAULT/'confirmation-blind.json')
    assert first_draw(db)==prev
    exclude={row['work'] for row in prev}
    other=[w for w, in db.execute("select id from work where cohort='new' order by id")]
    exclude.update(random.Random(829721).sample(other,2500))
    fp=dict(db.execute('select id,fingerprint from work'))
    known={fp[w] for w in exclude}|{f for f, in db.execute("select fingerprint from work where cohort!='new'")}
    eligible=set()
    for w in other:
        if fp[w] not in known:
            eligible.add(w)
            known.add(fp[w])
    groups=[[],[]]
    for w,c,p in db.execute('select t.work,t.concept,p.work is not null from tag t left join precise p using(work,concept) where t.priority=1 order by t.work,t.concept'):
        if w in eligible:groups[p].append((w,c))
    rng=random.Random(922047)
    order=rng.sample(groups[1],200)+rng.sample(groups[0],40)
    rng.shuffle(order)
    return [dict(work=w,tag=t,spans=json.loads(zlib.decompress(b))) for w,c in order
            for t,b in db.execute('select name,coalesce(p.proof,t.proof) from tag t left join precise p using(work,concept) join concept c on c.id=t.concept where t.work=? and t.concept=?',(w,c))]


if __name__=='__main__':
    refine(DEFAULT/'tags.sqlite')
    with closing(readonly(DEFAULT/'tags.sqlite')) as db:
        # A proof correction can change rank pools. Keep the original blind
        # draw locked and replay its labels against the corrected index.
        if dict(db.execute('select * from meta')).get('proof_policy')=='registered-forms':
            raise SystemExit(0)
        path=DEFAULT/'strict-blind.json'
        rows=freeze(db)
        if path.exists() and read(path)!=rows:raise ValueError('Changed validation')
        path.write_text(compact(rows))
        print(digest(path))
