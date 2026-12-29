"""Make a portable, stand-alone experimental index. No connection to Violet."""
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
import argparse, hashlib, json, re, sqlite3, zlib
from tag_engine import DEFAULT, FINAL, read, compact, digest, readonly, evidence
from tag_policy import PLACES, OBJECTS, IDENTITY, NON_STORY, FACT, PRESENT, WEAK, NEG

# Freeze the conservative tier after the first blind pilot. Do not fit this on
# the later, disjoint sample. Weak mentions stay in the broader review view.
CAUTION=re.compile('거나|라던|하고싶|싶[어다은]|안해|못했|할까|갈까|가자|하자|씻자|내일|나중|계획|가면|갈건|갈거|갈게|와줘|할지|하기전|때까지|줘야|처럼|해줘|라도|세요|인척|취급|역할|해야|아닌|아니|마치|때문일|가능|상상|착각|농담|꿈속|연습삼아|없|따위|좋겠|겠[지어]|할수|[?？]|게임속|것같|광고|소개|코믹|모집|작품|발매|옮긴|편집|잡지|개인촬영|작화|일러스트|책을|동인|기출|출판|주석|번외|태그')
RISK=set('동안 종족 조수 마님 가면 의식 포로 노출 변기 처녀보지 간병 그녀의몸 성인만화 발정 보스 부인 남녀 도망 촬영 사원 진동 선물 가슴 마스터 주인님 강제 거짓말'.split())
HANGUL=re.compile('[가-힣]')
ENDED=re.compile('^(?:을|를|도|는|이|가)?(?:했[다어었지네고던으습]|해버렸|하고있|됐[다어었]|되었|당했|받았|한뒤|한후|이었|였다|였습니다|입니다|중인|에다니|을입은|를입은|에서일하|에살고|을맡고|를맡고)')
MOTION=re.compile('^(?:에서|으로|로|에)(?:.{0,5})(?:왔|갔|찾아|따라|만났|도착|다니|살고|하고있|일하|일했|돌아|들어|있는|나왔)')
TRUE_ROLE=re.compile('^(?:인[가-힣]|이었|였[어다]|으로서|입니다|이다|라고해|이자|한테|에게)')
def priority(tag,anchors,lines):
    """Return the supporting spans only. An empty list means keep as provisional."""
    if tag in RISK or tag.startswith(('의','은','는','그녀의','게섹','서자위')):return []
    good=[]
    distinct=set()
    for j,a,b in anchors:
        page,conf,_,s=lines[str(j)]
        if conf<.92 or len(HANGUL.findall(s)) < b-a+4:continue
        key=''.join(HANGUL.findall(s))
        if key in distinct:continue
        distinct.add(key)
        tail=s[b:b+16]
        if NON_STORY.search(s) or CAUTION.search(s) or WEAK.search(s) or NEG.match(tail):continue
        if any(re.search('역자후기|작가후기|역식자|발행일|발행처|역/식|번역후기|제작후기',lines[str(l)][3])
               for l in (j-1,j+1) if str(l) in lines and lines[str(l)][0]==page):continue
        if tag=='교사' and ('구교사' in s or tail.startswith(('에','동'))):continue
        if tag=='학교' and s[:a].endswith(('중','대','고등','초등')):continue
        if tag in ('엄마','어머니','아버지','아빠','동생','언니','오빠','누나','할아버지') and not re.search('가족|부모|내|우리|나의|자기|제[아어]|친[아어]|딸|아들|돌아가|여동생|남동생',s):continue
        if tag in PLACES and not re.match('^(?:에|으로|로|의|[이가]있|안|[을를]|인|이다)',tail):continue
        strong=bool(ENDED.match(tail) or tag in PLACES and MOTION.match(tail)
                    or tag in IDENTITY and TRUE_ROLE.match(tail)
                    or tag in OBJECTS and re.search('입고|벗어|갈아입|벗고|입은|착용|벗었|가져|차림',s))
        good.append((strong,page,(j,a,b)))
    if any(h[0] for h in good) or len({h[1] for h in good})>=2:
        return [h[2] for h in sorted(good,key=lambda h:not h[0])]
    return []


def literal_anchors(concept, spans, lines, forms):
    # An exact occurrence can share the work with a fuzzy near miss. The
    # latter must not promote the work or become its displayed evidence.
    return [(j,a,b) for j,a,b in spans if forms.get(lines[str(j)][3][a:b]) == concept]


def export(source,out,*,historical=False):
    tmp=out.with_suffix('.building')
    if tmp.exists():raise FileExistsError(tmp)
    if source.resolve()==out.resolve():raise ValueError('Separate export path required')
    with closing(readonly(source)) as db,closing(sqlite3.connect(tmp)) as dst:
        meta=dict(db.execute('select * from meta'))
        if meta.get('complete')!='1':raise ValueError('Incomplete workspace')
        dst.executescript('''
        CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE concept(id INTEGER PRIMARY KEY,name TEXT UNIQUE,category TEXT);
        CREATE TABLE form(word TEXT PRIMARY KEY,concept INTEGER,kind TEXT,fuzzy INTEGER);
        CREATE TABLE work(id INTEGER PRIMARY KEY,lines INTEGER,cohort TEXT,fingerprint TEXT);
        CREATE TABLE tag(work INTEGER,concept INTEGER,priority INTEGER,importance INTEGER,
            strength INTEGER,reason TEXT,route TEXT,proof BLOB,PRIMARY KEY(work,concept)) WITHOUT ROWID;
        ''')
        meta['release_code']=digest(Path(__file__))
        meta['stage']='experimental'
        meta['proof_policy']='initial-audit' if historical else 'registered-forms'
        forms=dict(db.execute("select word,concept from form where kind not in ('legacy','spelling')"))
        dst.executemany('insert into meta values(?,?)',meta.items())
        dst.executemany('insert into concept values(?,?,?)',db.execute('select * from concept'))
        dst.executemany('insert into form values(?,?,?,?)',db.execute('select * from form'))
        dst.executemany('insert into work values(?,?,?,?)',db.execute('select id,lines,cohort,fingerprint from work'))
        total=Counter()
        for w,blob in db.execute('select id,snippets from work order by id'):
            lines=None
            rows=[]
            for c,t,imp,score,reason,route,spans in db.execute("""
                SELECT d.concept,c.name,d.importance,d.strength,d.reason,d.route,d.anchors
                FROM decision d JOIN concept c ON c.id=d.concept WHERE d.work=? AND d.state='accept'""",(w,)):
                if lines is None:lines=json.loads(zlib.decompress(blob))
                anchors=json.loads(spans)
                if not historical:
                    anchors=literal_anchors(c,anchors,lines,forms)
                    if not anchors:raise ValueError(f'No exact accepted anchor for {w}/{c}')
                strong=priority(t,anchors,lines)
                proof=[(lines[str(j)][0],j,a,b,lines[str(j)][1],lines[str(j)][2],lines[str(j)][3]) for j,a,b in (strong or anchors)]
                rows.append((w,c,int(bool(strong)),imp,score,reason,route,zlib.compress(compact(proof).encode(),1)))
                total['priority' if strong else 'provisional']+=1
            dst.executemany('insert into tag values(?,?,?,?,?,?,?,?)',rows)
        dst.execute('create index by_tag on tag(concept,priority,importance desc,work)')
        dst.execute('create index by_work on tag(work,priority,importance desc)')
        dst.commit()
        assert dst.execute('pragma quick_check').fetchone()[0]=='ok'
        assert dst.execute('select count(*) from tag').fetchone()[0]==db.execute("select count(*) from decision where state='accept'").fetchone()[0]
        print(total)
    tmp.replace(out)


def find(db,words,work=None,broad=False,limit=20):
    if not words and work is None:raise ValueError('Specify a term or work ID')
    terms=[]
    for word in words:
        r=db.execute("select concept from form where word=? and kind not in ('spelling','legacy')",(word,)).fetchone()
        if not r:return []
        if r[0] not in terms:terms.append(r[0])
    cond=['priority>=?']
    params=[int(not broad)]
    if work is not None:
        cond.append('work=?')
        params.append(work)
    if terms:
        cond.append('concept in ('+','.join('?' for _ in terms)+')')
        params+=terms
    where=' AND '.join(cond)
    ids=db.execute('SELECT work FROM tag WHERE '+where+' GROUP BY work HAVING count(*)>=? ORDER BY sum(importance) DESC,work LIMIT ?',params+[len(terms),limit])
    result=[]
    for (w,) in ids:
        for t,p,imp,score,reason,proof in db.execute('''SELECT name,priority,importance,strength,reason,proof FROM tag JOIN concept ON concept.id=tag.concept WHERE '''
                +where+' AND work=? ORDER BY importance DESC,name',params+[w]):
            result.append(dict(work=w,tag=t,priority=p,importance=imp,strength=score,reason=reason,
                               proof=json.loads(zlib.decompress(proof))))
    return result


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--db',type=Path,default=DEFAULT/'engine.sqlite')
    ap.add_argument('--index',type=Path,default=DEFAULT/'tags.sqlite')
    ap.add_argument('--build',action='store_true')
    ap.add_argument('--audit-snapshot',action='store_true',help='Reproduce original blind sample draws only')
    ap.add_argument('--work',type=int)
    ap.add_argument('--broad',action='store_true')
    ap.add_argument('--limit',type=int,default=20)
    ap.add_argument('words',nargs='*')
    args=ap.parse_args()
    if args.build:export(args.db,args.index,historical=args.audit_snapshot)
    if args.words or args.work:
        with closing(readonly(args.index)) as db:
            print(json.dumps(find(db,args.words,args.work,args.broad,args.limit),ensure_ascii=False,indent=2))
