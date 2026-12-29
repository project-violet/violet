from survey_sample import ROOT,load,save,CUT,OUT
from tag_engine import DEFAULT,readonly,compact
from classify import CATEGORIES
from collections import Counter,defaultdict
import math,random,csv
from pathlib import Path

# Secondary, non-blind review of unregistered whole terms. Not a validated gold set.
DUP={780:'거유녀',4189:'남성사원',4783:'연인'}
UNSURE={659,1959,2232,2348,3006,3411,3633,3821,4637,595,4975,5201,4589,3439}
CATEGORY=dict(zip('자격증반 돼지노예 전애인 이단자 미인엄마 입오나홀 성지순례 긴속눈썹 장마철 치안유지 야키소바 애니송 바둑 초밥 트럭 연하의남자 씻기기 구멍동서 정보전 끈적한정액 만담 먹여주기 아저씨취향 발정암컷 무감정 쾌락주의'.split(),
    '장소 역할 관계 역할 관계 소품 사건 외형 배경 사건 소품 소품 행동 소품 소품 관계 행동 관계 사건 특성 행동 행동 취향 특성 특성 특성'.split()))
def labels():
    rows=load('sample.json')
    nouns=load('nouns.json')
    db=readonly(DEFAULT/'engine.sqlite')
    known=dict(db.execute('select word,name from form join concept on form.concept=concept.id'))
    for r in rows:
        t=r['term']
        r.update(ref='X',target=t,known=known.get(t,''),noun=nouns['sample'][t],new=False,category='',status='')
    for part in range(2):
        for k,items in load(f'blind{part}.json').items():
            for i,t in items.items():
                r=rows[int(i)]
                assert int(i)//3000==part and r['ref']=='X' and (k=='V' or r['term']==t)
                r.update(ref=k,target=t,known=known.get(t,''))
                if k=='T' and not r['known']:
                    r.update(new=True,category=CATEGORY.get(t,''),status='유사 · '+DUP[int(i)] if int(i) in DUP else '재검토' if int(i) in UNSURE else '신규 후보')
                    assert r['category'] or r['status']!='신규 후보',r
    return rows

def mark(rows,second=False):
    key='retry' if second else 'qwen'
    seconds=0;bad=0;conflicts=0
    for r in rows:r[key]='미선택' if not second or r['noun'] else '미대상'
    ids_seen=[]
    for path in sorted((ROOT/'nouns' if second else ROOT).glob('batch*.json')):
        b=load(path.relative_to(ROOT));seconds+=b['seconds']
        start=int(path.stem[5:])
        ids=b['ids'] if second else list(range(start,start+100))
        ids_seen.extend(ids)
        out=defaultdict(set)
        for k,seq in b['result'].items():
            name=k if second else (CATEGORIES+['교정'])[int(k)-1]
            for i in seq:
                if type(i)==int and 1<=i<=len(ids):out[ids[i-1]].add(name)
                else:bad+=1
        for i,v in out.items():
            if len(v)==1:rows[i][key]=next(iter(v))
            else:conflicts+=1;rows[i][key]='충돌'
    assert ids_seen==[r['id'] for r in rows if not second or r['noun']]
    picks=[r for r in rows if r[key] in CATEGORIES]
    return dict(seconds=round(seconds,1),invalid=bad,conflicts=conflicts,picked=len(picks),matched=sum(r['ref']=='T' for r in picks),
        correction=sum(r[key]=='교정' for r in rows),new=sum(r['new'] for r in picks),matched_noun=sum(r['ref']=='T' and r['noun'] for r in picks))
def summary(rows):
    return dict(n=len(rows),direct=sum(r['ref']=='T' for r in rows),new=sum(r['new'] for r in rows),
        novel=sum(r['status']=='신규 후보' for r in rows),v=sum(r['ref']=='V' for r in rows),u=sum(r['ref']=='U' for r in rows),
        used=sum(r['ref']=='V' and bool(r['known']) for r in rows),noun=sum(r['noun'] for r in rows),
        noun_t=sum(r['noun'] and r['ref']=='T' for r in rows),noun_new=sum(r['noun'] and r['new'] for r in rows))
def report(rows):
    groups=[summary([r for r in rows if r['band']==k]) for k in range(6)]
    pop=[b-a for a,b in zip(CUT,CUT[1:])]
    projection={}
    for key in ('direct','new','novel','v','u','noun_t','noun_new'):
        projected=sum(g[key]*n/1000 for g,n in zip(groups,pop))
        projection[key]=round(projected)
    rng=random.Random(7)
    vals=sorted(sum(n*rng.betavariate(g['new']+.5,1000-g['new']+.5) for g,n in zip(groups,pop)) for _ in range(30000))
    stats=dict(groups=groups,total=summary(rows),projected=projection,interval=[round(vals[750]),round(vals[29249])])
    return stats
if __name__=='__main__':
    rows=labels()
    stats=report(rows)
    print(stats)
    stats['qwen']=mark(rows)
    stats['retry']=mark(rows,True)
    print(stats['qwen'],stats['retry'])
    save('summary.json',stats)
    save('review.json',rows)
    with (ROOT/'sample.csv').open('w',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(sorted(rows,key=lambda r:r['rank']))
    template=Path(__file__).with_name('survey.html').read_text()
    (ROOT/'index.html').write_text(template.replace('/*DATA*/',compact([stats,rows]).replace('<',r'\u003c')))
