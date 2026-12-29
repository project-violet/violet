from precision_plus import *
import csv,zipfile
def labels():
    d={}
    for line in (DEST/'confirm.txt').read_text().splitlines():
        code,*ids=map(int,line.split())
        assert 0<=code<=4 and all(1<=i<=500 for i in ids)
        d.update(dict.fromkeys(ids,code))
    return {(r['work_id'],r['term']):(i,d.get(i,1)) for i,r in enumerate(confirm(),1)}
def collect():
    a=labels()
    rows=[]
    for r,p in run():
        p['plus']=plus(r,p)
        p['id'],p['y']=a.get((p['work_id'],p['term']),(None,None))
        rows.append(p)
    return rows
def passes(p,k):
    if k=='base':return True
    if k=='v1':return not p['prev']
    if k=='gate':return not p['gate']
    return not p['plus'] and p['risk']<float(k)
levels=['base','v1','gate','1','.3','.2','.15','.1']
names=['근거 불충분','근거 확인','다른 뜻·조각','부정·가정·요청 등','이름·본문 외']
def stats(rows,k):
    groups=defaultdict(Counter)
    for p in rows:
        g=groups[p['work_id']]
        if passes(p,k):g[p['y']]+=1
    c=sum(groups.values(),Counter())
    good=sum(p['y']==1 for p in rows)
    bad=sum(p['y']>1 for p in rows)
    n=sum(c.values())
    rng=random.Random(271232)
    pairs=[(g[1],sum(g.values())-g[0]) for g in groups.values()]
    samples=[]
    for _ in range(4000):
        x,y=zip(*rng.choices(pairs,k=len(pairs)))
        if sum(y):samples.append(sum(x)/sum(y))
    samples.sort()
    return dict(accepted=n,good=c[1],errors=sum(c[i] for i in (2,3,4)),unknown=c[0],
                precision=c[1]/(n-c[0]),retained=c[1]/good,total_good=good,total_errors=bad,
                breakdown=[c[i] for i in range(5)],interval=[samples[int(len(samples)*q)] for q in (.025,.975)])

def dump(name,obj):
    save(DEST/name,json.dumps(obj,ensure_ascii=False,indent=1)+'\n')
def writecsv(name,data):
    with (DEST/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]))
        w.writeheader()
        w.writerows(data)
def publish():
    import hashlib
    assert hashlib.sha256((DEST/'predictions.jsonl').read_bytes()).hexdigest()=='c9344160457f0a9d2070f9af0a9592c4a1b32f6eba1e4e4b5e69375795a4bfcd'
    ps=collect()
    test=[p for p in ps if p['id']]
    assert len(test)==500 and len(ps)==20274
    a=evaluation()
    old=readings()
    new=refs()
    known={p['work_id'] for p in ps if p['test'] or p['dev'] or (p['work_id'],p['term']) in a}
    report=dict(works=len({p['work_id'] for p in test}),n=len(test),
                unseen_works=len({p['work_id'] for p in test}-known),
                policies={k:stats(test,k) for k in levels},selected='.3')
    src=json.loads((BASE/'by-work.json').read_text())
    prior=json.loads((OUT/'by-work.json').read_text())
    outputs={mode:{k:[] for k in src} for mode in ('by-work','strict','preserve','automatic')}
    decisions=[]
    sample=[]
    for p,r in zip(ps,corpus()):
        t=p['term'];w=p['work_id'];k=str(w)
        assert r['term']==t and r['work_id']==w
        split='';idx='';y=None
        if p['dev']:split='dev';idx=p['dev'];y=old.get(idx,1)
        if p['test']:split='revision';idx=p['test'];y=new.get(idx,1)
        if (w,t) in a:split='trial';idx,y=a[w,t]
        if p['id']:split='confirm';idx=p['id'];y=p['y']
        for mode,level in [('by-work','.3'),('strict','.15'),('preserve','1'),('automatic','.3')]:
            keep=passes(p,level) if mode=='automatic' or y is None else y==1
            if keep:outputs[mode][k].append(t)
        auto=passes(p,'.3')
        why=p['plus'] or ('위험 점수 기준' if not auto else '')
        state='확인 복구' if y==1 and not auto else '확인 유지' if y==1 else '근거 불충분' if y==0 else '오분류 확인' if y else '자동 유지' if auto else '자동 보류'
        item=dict(work_id=w,term=t,category=r['category'],status=state,previous=int(t in prior[k]),auto=int(auto),published=int(t in outputs['by-work'][k]),reason=why,
                  score=round(p['risk'],6),origin=r['origin'],pages=r['pages'],evidence=' '.join(str(l['page'])+'/'+str(l['line']) for l in r['lines']),
                  sample=split,id=idx,reference=names[y] if y is not None else '')
        decisions.append(item)
        if p['id']:
            sample.append(dict(**item,v1=int(passes(p,'v1')),strict=int(passes(p,'.15')),contexts=[l['context'] for l in r['lines']]))
    assert len(decisions)==len({(i['work_id'],i['term']) for i in decisions})==sum(map(len,src.values()))
    assert sum(bool(i['sample']) for i in decisions)==3000
    for name,out in outputs.items():
        assert len(out)==1000
        for k,v in out.items():
            keep=set(v)
            assert len(keep)==len(v) and keep<=set(src[k])
            out[k]=[t for t in src[k] if t in keep]
        dump(name+'.json',out)
    report['outputs']={m:dict(tags=sum(map(len,o.values())),nonempty=sum(map(bool,o.values())),unique=len(set().union(*o.values()))) for m,o in outputs.items()}
    report['states']=dict(Counter(i['status'] for i in decisions))
    report['changes']=dict(Counter(str(i['previous'])+'->'+str(i['published']) for i in decisions))
    sample.sort(key=lambda i:i['id'])
    queue=[i for i in decisions if i['status'] in ('근거 불충분','자동 보류')]
    writecsv('decisions.csv',decisions)
    writecsv('review-queue.csv',queue)
    writecsv('sample.csv',[{k:v for k,v in i.items() if k!='contexts'} for i in sample])
    dump('evaluation.json',report)
    payload=json.dumps([report,sample],ensure_ascii=False).replace('<','\\u003c')
    save(DEST/'index.html',Path('precision_browser.html').read_text().replace('@@DATA@@',payload))
    print(report['outputs'],report['states'],report['changes'],report['unseen_works'],report['policies']['.3'])
    readme=f"""Violet OCR 태그 검증
작품 1,000편의 원래 배정 20,274건을 모두 재검토 대상으로 삼았다. 원본과 기존 결과는 유지된다.
by-work.json은 기본판, strict.json은 보수판, preserve.json은 점수 제한을 해제한 판이다.
세 파일은 OCR 판독 3,000건에서 정상은 복구하고 오류와 불확실은 분리했다. automatic.json은 판독 보정 전 기본판이다.
decisions.csv는 전체 결정, review-queue.csv는 재검토 대기열, sample.csv와 index.html은 마지막 평가 500건이다.
evidence는 페이지/행이고 score는 순위용 위험 점수이다. 정확한 오분류 확률로 해석할 수 없다.

이전 1,000건으로 규칙과 점수를 개발했다. 별도 작품 392편의 1,000건과 추가 500건은 순차 개선에 사용했다.
마지막 500건은 앞선 2,500건을 제외한 배정에서 시드 271231로 무작위 추출했다. 326편 중 이전 표본에 없던 작품은 {report['unseen_works']}편이다.
Codex가 자동 판정을 보기 전에 OCR 문구의 핵심 의미를 판독했다. 사람이나 원본 이미지 검증은 없고 범주 정확도와 전체 누락률은 측정하지 않았다.
표현 조각과 다른 뜻, 가정과 요청뿐인 사건, 이름이나 후기만의 언급은 오류로 봤다. 모든 OCR 줄을 사람이 전수 확인한 것은 아니다.
정밀도는 자동 유지 중 판정 가능한 건에 한한다. 보존율은 표본에서 확인한 정상 중 자동 유지 비율이다.
evaluation.json의 base는 원본, v1은 기존 규칙, gate는 중간판, 숫자는 새 규칙 통과 뒤 위험 점수 상한이다.
같은 평가에서 90% 이상인 후보 중 정상 보존이 최대인 0.30을 선택했다. 구간은 작품별 복원추출 4,000회이며 후보 선택의 영향은 반영하지 않는다.
수치는 자동 판정에 대한 표본 추정치다. 최종 보정 파일이나 신규 작품에 대한 보장치는 아니다.
"""
    save(DEST/'README.txt',readme)
    with zipfile.ZipFile(DEST.parent/'violet-ocr-quality-v2.zip','w',zipfile.ZIP_DEFLATED) as z:
        for f in ['README.txt','index.html','evaluation.json','sample.csv','decisions.csv','review-queue.csv']+[m+'.json' for m in outputs]:
            z.write(DEST/f,f)

if __name__=='__main__':
    publish()
