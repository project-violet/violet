"""Reconstruct every batch from its input digest and audit before exporting the fixed cohort."""
from collections import Counter, defaultdict
import json
import re
from zipfile import ZipFile, ZIP_DEFLATED

from full_works import DEST, OLD, PLANS, cohort, load_rows, score
from tag_works import payload
from work_candidates import SAMPLE, TURBO_DEST, propose, vocabulary, works
from work_report import (check, evidence_check, evidence_id, review, table, verify_dictionary,
                         verify_exports, write_report, write_table)


def read_results(baseline, vocab, timing):
    total=int(re.search(r'\bworks=(\d+)',(SAMPLE.parent/'sample.log').read_text())[1])
    source=((key,lines) for key,lines in works() if key in baseline)
    for plan in load_rows(PLANS):
        key,lines=next(source)
        check(plan==propose(key,lines,vocab,total,limit=None),'Full OCR candidate mismatch')
        check(plan['matched']==baseline[key]['matched'],'Wrong match count')
        lookup={l['line']:l for l in lines}
        for c in plan['candidates']:
            check(c['evidence'],'No evidence')
            for e in c['evidence']:
                evidence_check(e,c['term'],lookup)
        yield score(plan,None,timing)
    check(next(source,None) is None,'Some works are missing')


def carry_reviews(records):
    notes=list(table(OLD/'review-changes.csv'))
    keys={(r['work_id'],c['term'],c['category'],evidence_id(c)) for r in records for c in r['tags']}
    matching=[r for r in notes if (int(r['work_id']),r['term'],r['category'],r['evidence_hash']) in keys]
    write_table(DEST/'review-changes.csv',list(notes[0]),matching)


def labels(row):
    return {c['term']:c['category'] for c in row['tags']}


def candidate_rows(records,baseline,raw):
    for plan,r in zip(load_rows(PLANS),records):
        key=r['work_id']
        check(plan['work_id']==key,'Wrong work in decision list')
        old=baseline[key]
        before,after=labels(old),labels(r)
        _,options=payload(plan,uncapped=True)
        votes=defaultdict(list)
        for n in r['selected_options']:
            i,cat=options[n]
            votes[i].append(cat)
        for i,c in enumerate(plan['candidates']):
            t=c['term']
            if t in after:
                status='유지' if t in before else '추가'
            elif t in raw[key]:
                status='표본 보류'
            elif len(set(votes[i]))>1:
                status='범주 충돌'
            elif votes[i]:
                status='중첩 제외'
            else:
                status='미선택'
            yield dict(work_id=key,candidate_rank=i+1,term=t,hit_pages=c['pages'],hit_lines=c['hits'],
                       previously_proposed=int(i<old['proposed']),previous_category=before.get(t,''),
                       options=' | '.join(c['categories']),model_choice=' | '.join(votes[i]),
                       decision=status,category=after.get(t,''))


def compare(records,baseline,raw):
    old_summary=json.loads((OLD/'summary.json').read_text())
    delta=Counter()
    differences=[]
    for p,r in zip(load_rows(PLANS),records):
        key=r['work_id']
        old=baseline[key]
        before,after=labels(old),labels(r)
        indices={c['term']:i for i,c in enumerate(p['candidates'],1)}
        added=[t for t in after if t not in before]
        removed=[t for t in before if t not in after]
        extra=[t for t in added if indices[t]>old['proposed']]
        same=before.keys() & after.keys()
        reclassified=[t for t in before if t in same and before[t]!=after[t]]
        for c in r['tags']:
            c['candidate_rank']=indices[c['term']]
            c['added']=c['term'] in added
        r.update(previous=list(before),removed=removed,previous_proposed=old['proposed'])
        delta.update(added=len(added),removed=len(removed),retained=len(same),
                     new_from_tail=len(extra),category_changes=len(reclassified),
                     works_increased=int(len(after)>len(before)),works_decreased=int(len(after)<len(before)),
                     works_unchanged_count=int(len(before)==len(after)),works_with_new_tail=int(bool(extra)))
        differences.append(dict(work_id=key,candidates=len(indices),previous_count=len(before),
                                tag_count=len(after),change=len(after)-len(before),
                                added=' | '.join(added),removed=' | '.join(removed),
                                from_new_candidates=' | '.join(extra),category_changes=' | '.join(reclassified)))
    check(delta['retained']+delta['removed']==old_summary['assignments'],'Baseline count mismatch')
    write_table(DEST/'changes.csv',list(differences[0]),differences)
    fields=['work_id','candidate_rank','term','hit_pages','hit_lines','previously_proposed',
            'previous_category','options','model_choice','decision','category']
    write_table(DEST/'candidates.csv',fields,candidate_rows(records,baseline,raw))
    sizes=sorted(len(r['tags']) for r in records)
    return dict(uncapped=True,previous={k:old_summary[k] for k in ('assignments','model_assignments',
                'unique_tags','search_terms','mean','median')},comparison=delta,
                candidates=sum(r['proposed'] for r in records),
                previous_candidates=sum(r['proposed'] for r in baseline.values()),
                min_tags=sizes[0],max_tags=sizes[-1],over_eight=sum(n>8 for n in sizes),
                p90=sizes[(9*len(sizes)-1)//10],p95=sizes[(19*len(sizes)-1)//20])


def validate(dest=DEST):
    verify_exports(dest)
    summary=json.loads((dest/'summary.json').read_text())
    baseline=cohort()
    detail=list(load_rows(dest/'works.jsonl'))
    check(list(baseline)==[r['work_id'] for r in detail],'Baseline IDs changed')
    choices=table(dest/'candidates.csv')
    changes=table(dest/'changes.csv')
    counts=Counter()
    for p,r in zip(load_rows(PLANS),detail):
        key=r['work_id']
        before=labels(baseline[key])
        after=labels(r)
        delta=next(changes)
        check(int(delta['work_id'])==key and int(delta['change'])==len(after)-len(before),'Delta mismatch')
        for k,terms in [('added',after.keys()-before.keys()),('removed',before.keys()-after.keys())]:
            check(set(delta[k].split(' | ') if delta[k] else [])==terms,'Changed terms mismatch')
        for i,c in enumerate(p['candidates'],1):
            row=next(choices)
            t=c['term']
            check(int(row['work_id'])==key and int(row['candidate_rank'])==i and row['term']==t and
                  row['category']==after.get(t,'') and row['previous_category']==before.get(t,'') and
                  bool(int(row['previously_proposed']))==(i<=baseline[key]['proposed']),'Decision mismatch')
            counts.update(candidates=1,previous_candidates=int(row['previously_proposed']),
                          assignments=int(bool(row['category'])),previous=int(bool(row['previous_category'])),
                          extra=int(t in after and not int(row['previously_proposed'])))
    check(next(choices,None) is None and next(changes,None) is None,'Extra decisions')
    check(all(counts[k]==summary[k] for k in ('candidates','previous_candidates','assignments')) and
          counts['candidates']==summary['generation']['candidates'] and
          counts['previous']==summary['previous']['assignments'] and
          counts['extra']==summary['comparison']['new_from_tail'],'Wrong export totals')


def archive():
    path=DEST.parent/'violet-ocr-100k-1000-full.zip'
    tmp=path.with_suffix('.partial')
    s=json.loads((DEST/'summary.json').read_text())
    notes=f"""Violet OCR 작품별 전체 후보 판정

압축을 풀고 works-1000-full/index.html을 브라우저에서 여세요.
이전 {s['examined']:,}편을 같은 순서로 검토했습니다. 원문 대사에 성인용 표현이 포함될 수 있습니다.
사전 {s['dictionary']['shortlist']:,}개 표현과 일치한 후보 {s['candidates']:,}건을 모두 모델에 제시했습니다.
태그가 붙은 작품은 {s['assigned']:,}편이며 총 {s['assignments']:,}건, 서로 다른 표현은 {s['unique_tags']:,}개입니다.
초록색은 두 쪽 이상, 보라색은 한 쪽에서 찾은 표현이며 +는 이전 목록에 없던 표현입니다.

works-1000-full/changes.csv         이전 결과와 비교한 작품별 증감과 태그 목록
works-1000-full/candidates.csv      모든 후보의 작품 내 순위, 선택과 제외 여부
works-1000-full/by-work.json        작품 번호별 태그 배열
works-1000-full/search-by-work.json 조사와 활용형을 일부 정리한 검색용 배열
works-1000-full/assignments.csv     태그별 범주와 근거 위치
works-1000-full/review-changes.csv  이전 표본 점검에서 동일한 근거에 적용한 수정
100k-turbo/index.html               OCR 표현 10만 개의 분류 결과

태그 개수에 상한이 없습니다. 긴 입력은 여러 묶음으로 판정해 합쳤습니다.
자동 판정이므로 오독, 단어 일부의 우연한 일치 및 대사에 없는 소재의 누락이 있을 수 있습니다.
"""
    with ZipFile(tmp,'w',compression=ZIP_DEFLATED,compresslevel=5) as z:
        z.writestr('README.txt',notes)
        for folder in (DEST,TURBO_DEST):
            for f in sorted(folder.iterdir()):
                if f.suffix in ('.csv','.html','.json','.jsonl') and f.name!='plans.jsonl':
                    z.write(f,f.relative_to(DEST.parent))
    with ZipFile(tmp) as z:
        check(z.testzip() is None,'Corrupt archive')
    tmp.replace(path)


def export():
    baseline=cohort()
    dictionary,ranks=verify_dictionary()
    vocab=vocabulary(TURBO_DEST/'shortlist.csv')
    timing=Counter()
    records=list(read_results(baseline,vocab,timing))
    timing['elapsed']=round(timing['elapsed'],2)
    check([r['work_id'] for r in records]==list(baseline),'Wrong work order')
    _,_,counts,ignored=review(records,SAMPLE,vocab,ranks,fixed_ids=baseline)
    carry_reviews(records)
    raw={r['work_id']:labels(r) for r in records}
    write_report(DEST,dictionary,ranks,vocab,records,records,[],counts,ignored,timing,
                 compare=lambda rows:compare(rows,baseline,raw))
    validate()
    archive()


if __name__=='__main__':
    export()
