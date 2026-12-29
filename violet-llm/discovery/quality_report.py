"""Evaluate the frozen rule before applying any single-pair corrections."""
import csv, json, random
from collections import Counter,defaultdict
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from quality_audit import OUT,BASE,SEED,load_rows,readings,sample,verdict,path,works,write_table,check,save,table
from quality_rules import rule

LABELS={0:'판단 유보',1:'근거 있음',2:'단어 일부·다른 뜻·오독',3:'가정·부정·비유·요청',4:'이름·후기·작품 외 정보'}
def totals(rows):
    c=Counter(r['ref'] for r in rows)
    ok=c[1];bad=len(rows)-ok-c[0]
    return dict(n=len(rows),ok=ok,wrong=bad,uncertain=c[0],supported_pct=round(100*ok/len(rows),2),
                precision_excluding_uncertain=round(100*ok/(ok+bad),2))
def measure(rows):
    passed=[r for r in rows if not r['risk']]
    held=[r for r in rows if r['risk']]
    groups=defaultdict(list)
    for r in rows: groups[r['work_id']].append(r)
    # Resample whole works for the paired difference in support rates.
    blocks=[(len(g),sum(r['ref']==1 for r in g),sum(not r['risk'] for r in g),
             sum(not r['risk'] and r['ref']==1 for r in g)) for g in groups.values()]
    diff=[]; before=[]
    rng=random.Random(SEED)
    for _ in range(4000):
        n,a,m,b=map(sum,zip(*rng.choices(blocks,k=len(blocks))))
        diff.append(100*(b/m-a/n)); before.append(100*a/n)
    def interval(x):
        return [round(sorted(x)[i],2) for i in [99,3899]]
    return dict(works=len(groups),baseline=totals(rows),rule=totals(passed),held=totals(held),
                baseline_interval=interval(before),support_delta_pp=round(100*(sum(r['ref']==1 for r in passed)/len(passed)-sum(r['ref']==1 for r in rows)/len(rows)),2),
                delta_interval=interval(diff),label_counts={LABELS[i]:sum(r['ref']==i for r in rows) for i in LABELS})
def scan():
    reviewed=readings()
    check(all(1<=i<=1000 and c in LABELS for i,c in reviewed.items()),'Bad reading')
    items,dev=sample()
    rows=list(load_rows(OUT/'sample.jsonl'))
    check(len(rows)==1000,'sample size')
    for i,(r,(k,c)) in enumerate(zip(rows,items),1):
        check((r['id'],r['work_id'],r['term'],r['category'])==(i,k,c['term'],c['category']),'Wrong order')
        r.update(ref=reviewed.get(i,1),risk=rule(r))
    check({r['work_id'] for r in rows if r['split']=='test'}.isdisjoint(dev),'Group leak')
    return rows
def apply(rows):
    ref={(r['work_id'],r['term']):r for r in rows}
    original=list(load_rows(BASE/'works.jsonl'))
    by_id={r['work_id']:r for r in original}
    out,strict,all_rows={},{},[]
    counts=Counter()
    for k,ls in works():
        if k not in by_id:continue
        keep=[]; certain=[]
        for c in by_id[k]['tags']:
            t=c['term']; s=ref.get((k,t))
            hits=[]
            for j,l in enumerate(ls):
                if t not in l['text']:continue
                window=[v['text'] for v in ls[max(0,j-2):j+3] if v['page']==l['page']]
                hits.append(dict(page=l['page'],line=l['line'],text=l['text'],context=' / '.join(window)))
            check(len(hits)==c['hits']>0,'Invalid hits')
            risk=rule(dict(term=t,category=c['category'],lines=hits))
            if s:
                check(sorted(s['lines'],key=lambda e:e['line'])==sorted(hits,key=lambda e:e['line']) and
                      bool(s['risk'])==bool(risk),'Evidence changed')
                action={1:'표본 유지',0:'표본 유보'} .get(s['ref'],'표본 제외')
                reason=LABELS[s['ref']]
            else:
                action='규칙 보류' if risk else '원본 유지'
                reason=risk
            counts[action]+=1
            if action not in ('표본 제외','규칙 보류'):
                keep.append(t)
                if action!='표본 유보':certain.append(t)
            all_rows.append(dict(work_id=k,term=t,lookup=c['lookup'],category=c['category'],sample_id=s['id'] if s else '',
                                 action=action,reason=reason,rule=risk,previous_pending=int(c['pending']),
                                 pages=','.join(map(str,sorted({l['page'] for l in hits}))),
                                 lines=','.join(str(l['line']) for l in hits)))
        out[k]=keep; strict[k]=certain
    check(list(out)==list(by_id) and len(all_rows)==20274,'Missing IDs')
    for name,lookup in [('by-work',out),('without-uncertain',strict)]:
        save(OUT/(name+'.json'),json.dumps(lookup,ensure_ascii=False,indent=1)+'\n')
    write_table(OUT/'decisions.csv',list(all_rows[0]),all_rows)
    write_table(OUT/'review-queue.csv',list(all_rows[0]),(r for r in all_rows if r['action'] not in ('원본 유지','표본 유지')))
    return dict(decisions=counts,kept=sum(map(len,out.values())),tagged=sum(map(bool,out.values())),
                distinct=len({t for v in out.values() for t in v}),strict=sum(map(len,strict.values())),
                strict_tagged=sum(map(bool,strict.values())))
def build():
    rows=scan()
    stats={s:measure([r for r in rows if s=='all' or r['split']==s]) for s in ('test','dev','all')}
    stats['applied']=apply(rows)
    for r in rows:r['vote']=verdict(r)
    for key in ('test','dev','all'):
        selected=[r for r in rows if key in (r['split'],'all')]
        stats[key]['model_only']=totals([r for r in selected if r['vote']==1])
    stats['retry']=sum('retry' in json.loads(path(r).read_text()) for r in rows)
    stats['seed']=SEED
    print(stats['test'],stats['all'],stats['applied'],flush=True)
    export(rows,stats)
    save(OUT/'evaluation.json',json.dumps(stats,ensure_ascii=False,indent=2)+'\n')


def export(rows,stats):
    data=[]
    for r in rows:
        data.append(dict(id=r['id'],subset=r['split'],work_id=r['work_id'],term=r['term'],category=r['category'],
                         reading=LABELS[r['ref']],rule=r['risk'] or '통과',model='채택' if r['vote']==1 else '보류',
                         hit_pages=r['pages'],lines=','.join(str(x['line']) for x in r['lines'])))
    write_table(OUT/'sample.csv',list(data[0]),data)
    template=Path(__file__).with_name('quality_browser.html').read_text()
    blob=json.dumps(dict(rows=rows,stats=stats,labels=LABELS),ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    save(OUT/'index.html',template.replace('%%DATA%%',blob))
    s=stats['test']
    a=stats['applied']
    save(OUT/'README.txt',f"""Violet OCR · 무작위 1,000건 품질 점검
기준은 works-1000-merged의 작품·원문 표현 20,274쌍입니다. 시드 {SEED}로 복원 없이 1,000건을 뽑았습니다.
첫 180건에 나온 작품은 모두 개선용에 배정했습니다. 같은 작품이 평가용에 다시 나오지 않습니다.
평가용은 {s['works']}편 {s['baseline']['n']}건입니다. 태그가 많은 작품은 개선용에 들어갈 확률이 높습니다.
평가용 정밀도는 {s['baseline']['precision_excluding_uncertain']}%에서 {s['rule']['precision_excluding_uncertain']}%로 바뀌었습니다.
판단 유보를 포함한 근거 확인율은 {s['baseline']['supported_pct']}%에서 {s['rule']['supported_pct']}%로 바뀌었습니다.
구간은 작품 단위 4,000회 재표집한 95% 백분위 범위입니다. 판독 오류까지 반영하지는 않습니다.

Codex가 OCR 일치 구절 위주로 판독하고 불확실한 경우 다른 출현 위치와 인접 문장을 추가로 보았습니다.
표현이 가리키는 소재의 근거를 평가했습니다. 조사와 활용형은 허용하며 범주·표기 자체나 작품에서의 중요도는 채점하지 않았습니다.
다른 단어, 오독, 부정이나 가정에 그친 단서, 본문 밖의 표현 등은 오류로 보았습니다. 근거가 불충분하면 유보했습니다.
사람이 확정한 정답이나 작품 이미지와 비교한 결과는 아닙니다. 미부여 태그의 재현율도 알 수 없습니다.
로컬 모델의 재판정은 별도 비교용입니다. 모델 판정을 정답으로 삼지 않았고 최종 규칙에 쓰지 않았습니다.

index.html   평가 화면. 대사에 성인용 표현이 포함될 수 있습니다.
sample.csv   표본별 판독과 규칙 및 별도 모델 결과
evaluation.json   전체·개선용·평가용 통계. rule은 표본 교정 전 자동 규칙만 반영합니다.
decisions.csv   최초 20,274건의 처리 사유와 원본 위치
review-queue.csv   제외·유보·보류 목록
by-work.json   개선본 {a['kept']:,}건. 표본에서 판독한 오류를 제외하고 판단 유보는 유지합니다.
without-uncertain.json   위 목록에서 이번 표본의 판단 유보도 제외한 {a['strict']:,}건

표본 판독은 규칙보다 우선합니다. 표본 밖은 모든 OCR 일치 위치에서 규칙에 걸리면 보류합니다.
원래 작품 1,000편을 빈 배열까지 모두 보존합니다. 운영 DB와 기존 파일은 변경하지 않았습니다.
표본 밖의 보류는 오분류 확정이 아닙니다. 이전 결과의 검토 표시는 decisions.csv의 previous_pending에서 확인할 수 있습니다.
""")
def verify():
    a=list(table(OUT/'decisions.csv'))
    check(len(a)==len(set((r['work_id'],r['term']) for r in a))==20274,'decisions')
    detail=json.loads((OUT/'index.html').read_text().split('type="application/json">')[1].split('</script>')[0])
    check(detail['stats']==json.loads((OUT/'evaluation.json').read_text()),'web stats')
    check(len(detail['rows'])==len(list(table(OUT/'sample.csv')))==1000,'sample')
    original=json.loads((BASE/'by-work.json').read_text())
    check([(r['work_id'],r['term']) for r in a]==[(k,t) for k,v in original.items() for t in v],'original')
    for name,valid in [('by-work',('원본 유지','표본 유지','표본 유보')),('without-uncertain',('원본 유지','표본 유지'))]:
        expected={k:[] for k in original}
        for r in a:
            if r['action'] in valid: expected[r['work_id']].append(r['term'])
        check(expected==json.loads((OUT/(name+'.json')).read_text()),'lookup')
    archive=OUT.parent/'violet-ocr-quality-1000.zip'
    with ZipFile(archive,'w',compression=ZIP_DEFLATED) as z:
        for f in ('README.txt','index.html','sample.csv','evaluation.json','decisions.csv','review-queue.csv','by-work.json','without-uncertain.json'):
            z.write(OUT/f,f)
    with ZipFile(archive) as z:check(z.testzip() is None,'zip')
if __name__=='__main__':
    build()
    verify()
