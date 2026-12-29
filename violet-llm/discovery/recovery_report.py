from precision_recovery import *
from recovery_rules import automatic
from quality_corpus import BASE
import zipfile

def audit_rows():
    known=reviews()
    keep=[];changes=[]
    for r,d in zip(corpus(),previous()):
        if d['sample'] or key(r) in known:continue
        passed,_=automatic(r,d)
        if passed!=bool(int(d['auto'])):changes.append(r)
        elif passed:keep.append(r)
    rng=random.Random(271234)
    rows=changes+rng.sample(keep,400)
    rng.shuffle(rows)
    return rows
def display(a,b):
    for i,r in enumerate(audit_rows()[a-1:b],a):
        t=r['term'];ls=r['lines']
        def near(l):
            s=l['text']
            if len(s)<=len(t)+3:s=l['context']
            j=s.index(t)
            return s[max(0,j-5):j+len(t)+10]
        print(i,t,'/'.join(near(l) for l in (ls if len(ls)<4 else [ls[0],ls[1],ls[-1]])))

def audit():
    rows=audit_rows()
    assert len(rows)==524
    y={}
    for l in (OUT/'audit.txt').read_text().splitlines():
        code,*ids=map(int,l.split())
        assert all(1<=i<=len(rows) for i in ids) and code in range(5)
        y.update(dict.fromkeys(ids,code))
    return {key(r):(i,y.get(i,1)) for i,r in enumerate(rows,1)}

from pathlib import Path
from collections import defaultdict
import hashlib

def publish():
    assert hashlib.sha256(Path('recovery_rules.py').read_bytes()).hexdigest()=='935d215a865a38ae6d2a3d8f5c581de05128b69345aec65f0c527f7fa23a4f5f'
    dev,test=reviews(),audit()
    assert not dev.keys() & test.keys()
    original=json.loads((BASE/'by-work.json').read_text())
    prior=json.loads((DEST/'by-work.json').read_text())
    out={k:[] for k in original}
    labels=['근거 불충분','근거 확인','다른 뜻·조각','부정·가정·요청 등','이름·본문 외']
    groups=defaultdict(Counter)
    cluster=defaultdict(Counter)
    decisions=[];samples=[]
    for r,d in zip(corpus(),previous()):
        k=key(r);w,t=k;w=str(w)
        assert k==key(d) and t in original[w]
        before=t in prior[w]
        assert before==bool(int(d['published']))
        rule,reason=automatic(r,d)
        keep=before
        status=d['status']
        ref=d['reference']
        split='';i=''
        if k in test or k in dev:
            assert not d['sample']
            if k in dev:
                i,y=dev[k]
                split='control' if before else 'rescue'
            else:
                i,y=test[k]
                assert before
                split='audit' if rule else 'flag'
                if rule:cluster[w][y]+=1
            groups[split][y]+=1
            ref=labels[y]
            keep=y==1
            status=('확인 유지' if before else '확인 복구') if keep else ('근거 불충분' if not y else '오분류 확인')
            samples.append(dict(id=split+'-'+str(i),term=t,work_id=w,category=r['category'],pages=r['pages'],reference=ref,auto=before,status=status,reason=shortlist(r,d) if not before else reason,contexts=[l['context'] for l in r['lines']]))
        elif not d['sample']:
            assert rule==before
        if keep:out[w].append(t)
        decisions.append(dict(work_id=w,term=t,category=r['category'],previous=int(before),published=int(keep),status=status,reference=ref,group=split,id=i,rule=int(rule),reason=reason,evidence=d['evidence']))
    for w,v in out.items():
        chosen=set(v)
        out[w]=[t for t in original[w] if t in chosen]
    assert len(out)==1000 and len(decisions)==20274 and len(samples)==2016
    assert all(i['reference']=='근거 확인' for i in decisions if i['published'] and i['reference'])
    assert all(i['group'] for i in decisions if i['published']!=i['previous'])
    def tab(c):
        return dict(n=sum(c.values()),good=c[1],errors=c[2]+c[3]+c[4],unknown=c[0])
    summary={k:tab(c) for k,c in groups.items()}
    assert [summary[k]['n'] for k in ('rescue','control','flag','audit')]==[1142,350,124,400]
    rng=random.Random(271235)
    pairs=[(c[1],sum(c.values())-c[0]) for c in cluster.values()]
    ratios=[]
    for _ in range(4000):
        g,n=zip(*rng.choices(pairs,k=len(pairs)))
        ratios.append(sum(g)/sum(n))
    ratios.sort()
    s=summary['audit']
    n=s['good']+s['errors']
    new=sum(map(len,out.values()))
    changes=[i for i in decisions if i['published']!=i['previous']]
    report=dict(groups=summary,works=len({r['work_id'] for r in samples}),audit_works=len(cluster),precision=s['good']/n,judged=n,interval=[ratios[100],ratios[3900]],changes=dict(Counter(i['status'] for i in changes)),tags=new,unique=len(set().union(*out.values())),nonempty=sum(map(bool,out.values())),regained_works=sum(bool(v) and not prior[w] for w,v in out.items()),lost_works=sum(not v and bool(prior[w]) for w,v in out.items()))
    print(report)
    for name,rows in [('decisions',decisions),('changes',changes),('review-queue',[i for i in decisions if i['status'] in ('근거 불충분','자동 보류')])]:
        with (OUT/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    for name,obj in [('by-work',out),('evaluation',report)]:
        save(OUT/(name+'.json'),json.dumps(obj,ensure_ascii=False,indent=1))
    data=json.dumps([report,samples],ensure_ascii=False).replace('<','\\u003c')
    save(OUT/'index.html',Path('recovery_browser.html').read_text().replace('@@DATA@@',data))
    save(OUT/'README.txt',f"""Violet OCR 태그 복구판
기존 1,000편의 V2 결과를 기준으로 배정 20,274건 중 추가 2,016건을 판독했다. 기존 판독 3,000건은 그대로 유지했다.
보류 후보 1,142건과 이전 통과 표본 350건을 섞어 기존 판정을 숨긴 상태에서 Codex가 OCR 문맥을 판독했다.
추가 규칙을 정한 후 변경 후보 124건 전부와 나머지 통과 건 중 무작위 400건을 다시 섞어 검토했다. 표본 단위는 작품과 태그의 쌍이며 같은 작품이 여러 차례 등장할 수 있다.
판독한 건은 정상만 채택하고 오류와 불명을 분리했다. 미검토 건에는 기존 결과를 적용했다. 새 규칙은 검토 대상 선정에 사용하며 자동 삭제하지 않는다.
정밀도는 마지막 통과 무작위 400건 중 판정 가능한 {n}건 기준이다. 작품 단위 복원추출 4,000회로 구간을 계산했다. 복구 후보는 선별된 집단이라 전체 보존율 추정에 쓸 수 없다.
OCR 맥락에서 단어의 핵심 의미를 확인했다. 다른 뜻, 잘린 표현, 가정과 요청뿐인 사건, 후기 등은 오류로 보았다. 사람이나 원본 이미지로 검증하지 않았다.
by-work.json은 작품별 기본 결과, changes.csv는 이전판과 달라진 배정, decisions.csv는 전체 결정이다. previous는 이전판 포함 여부, published는 최종 포함 여부, rule은 실험 규칙 결과다.
review-queue.csv는 자동 보류와 근거 불충분 건을 담았다. evidence는 페이지/행이다. index.html에서 추가 판독 근거를 확인할 수 있다.
""")
    archive=OUT.parent/'violet-ocr-quality-v3.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as z:
        for name in ['README.txt','by-work.json','changes.csv','decisions.csv','review-queue.csv','index.html','evaluation.json']:
            z.write(OUT/name,name)
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert all(z.read(f)==(OUT/f).read_bytes() for f in z.namelist())

if __name__=='__main__':publish()
