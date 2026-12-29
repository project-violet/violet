"""Audit the two prior passes, replay only the requested third judgments and export local results."""
from collections import Counter
import csv
from hashlib import sha256
import json
from zipfile import ZIP_DEFLATED, ZipFile

from reconcile import (DEST, OLD, FULL, PLANS, SOURCE, REASONS, labels, sources, origin, score, load_rows,
                       item_for)
from work_candidates import SAMPLE, TURBO_DEST, works, vocabulary
from work_report import (check, save, verify_dictionary, review, table, write_table, write_report,
                         verify_exports, evidence_check)

ORIGINS={'agreed':'두 판정 일치','category':'범주 차이','old':'기존만 선택',
         'new':'제한 해제 후에만 선택','unseen':'첫 판정 때 미제시'}


def join(values):
    return ' | '.join(values)


def reason(v):
    return REASONS.get(v['code'],'채택')


def context_notes():
    """Additional case-specific reading of every OCR match in the previously empty works."""
    path=DEST/'context-review.tsv'
    if not path.exists():
        return {}
    with path.open() as f:
        rows=list(csv.DictReader(f,delimiter='\t'))
    notes={(int(r['work_id']),r['term']):r for r in rows}
    check(len(notes)==len(rows),'Duplicate contextual note')
    return notes


def annotate(key,lines,items,notes):
    fingerprint=sha256(json.dumps(lines,sort_keys=True).encode()).hexdigest()
    for t,v in items.items():
        note=notes[key,t]
        check(note['source_hash']==fingerprint and note['status'] in ('유지','유보') and note['note'],
              'Context note not bound to this OCR')
        hits=[l for l in lines if t in l['text']]
        check(hits,'No matches for note')
        v.update(context_status=note['status'],context_note=note['note'],
                 all_lines=[l['line'] for l in hits],all_pages=list(dict.fromkeys(l['page'] for l in hits)))


def recoveries(old, full, decisions):
    rows=[]
    details=[]
    for key,prior in old.items():
        if full[key]['tags']:
            continue
        tags=labels(prior)
        votes=decisions[key]
        check(set(votes)==set(tags) and all(v['origin']=='old' for v in votes.values()),'Missing recovery vote')
        ok=[t for t in tags if votes[t]['choice']]
        deferred=[t for t in tags if not votes[t]['choice']]
        contextual=[t for t in ok if votes[t].get('context_status')=='유보']
        supported=[t for t in ok if t not in contextual]
        rows.append(dict(work_id=key,previous_count=len(tags),uncapped_count=0,reconfirmed_count=len(ok),
                         preserved_count=len(tags),reconfirmed=join(ok),pending=join(deferred),
                         context_hold=join(contextual),supported_count=len(supported),supported=join(supported)))
        for t in tags:
            v=votes[t]
            details.append(dict(work_id=key,term=t,previous_category=tags[t],
                                checked_category=v['choice'] or '',decision='재채택' if t in supported else '기존 보존·검토 필요',
                                reason=reason(v),pages=join(str(e['page']) for e in v['evidence']),
                                lines=join(str(e['line']) for e in v['evidence']),
                                context_status=v.get('context_status',''),context_note=v.get('context_note',''),
                                all_pages=join(map(str,v.get('all_pages',[]))),
                                all_lines=join(map(str,v.get('all_lines',[])))))
    if rows:
        write_table(DEST/'recovery-17.csv',list(rows[0]),rows)
        write_table(DEST/'recovery-detail.csv',list(details[0]),details)
    return dict(works=len(rows),previous=len(details),reconfirmed=sum(r['reconfirmed_count'] for r in rows),
                supported=sum(r['supported_count'] for r in rows),supported_works=sum(r['supported_count']>0 for r in rows),
                works_reconfirmed=sum(r['reconfirmed_count']>0 for r in rows),
                all_reconfirmed=sum(r['reconfirmed_count']==r['previous_count'] for r in rows))


def first_recoveries():
    old,full=sources()
    votes={p['work_id']:{r['term']:r for r in score(p,None,Counter())}
           for p in load_rows(PLANS) if p['was_empty']}
    notes=context_notes()
    if notes:
        for k,lines in works():
            if k in votes:
                annotate(k,lines,votes[k],notes)
    print(recoveries(old,full,votes))


def decide(a,b,v):
    """Return the published category and whether it is being retained pending review."""
    if a==b:
        check(v is None,'Rechecked an agreement')
        return a,False
    check(v is not None and (v['old'],v['full'])==(a,b),'Recheck source differs')
    if a and v.get('context_status')=='유보':
        return a,True
    return v['choice'] or a,bool(a and not v['choice'])


def merge_one(p,old,full,votes):
    a,b=labels(old),labels(full)
    check(set(votes)=={t for t in a.keys()|b.keys() if a.get(t)!=b.get(t)},'Wrong review set')
    tags=[]
    dropped=[]
    checks=[]
    for rank,c in enumerate(p['candidates'],1):
        t=c['term']
        before,after=a.get(t),b.get(t)
        kind=origin(before,after,rank,old['proposed'])
        if kind=='neither':
            continue
        v=votes.get(t)
        category,pending=decide(before,after,v)
        evidence=v['evidence'] if v else c['evidence']
        check(v is None or v['origin']==kind,'Vote type mismatch')
        if not category:
            decision='신규 보류'
            dropped.append(dict(term=t,reason=reason(v),evidence=evidence,category=after))
        else:
            decision=('기존 보존·검토 필요' if pending else '일치 유지' if not v else
                      '기존 복구' if kind=='old' else '범주 재판정' if kind=='category' else '신규 채택')
            tags.append(dict(c,category=category,evidence=evidence,candidate_rank=rank,
                             added=not before,pending=pending,decision=decision,origin=kind,
                             old=before,full=after,reason=reason(v) if v else '두 판정 일치',
                             context_note=v.get('context_note') if v else None))
        checks.append(dict(work_id=p['work_id'],term=t,candidate_rank=rank,source=ORIGINS[kind],
                           old=before or '',uncapped=after or '',rechecked=(v['choice'] or '') if v else '',
                           decision=decision,reason=reason(v) if v else '두 판정 일치',category=category or '',
                           pending=int(pending),context_note=v.get('context_note','') if v else '',
                           pages=join(str(e['page']) for e in evidence),
                           lines=join(str(e['line']) for e in evidence)))
    check(len(checks)==len(a.keys()|b.keys()),'Source lost a term')
    check(set(a)<={t['term'] for t in tags},'Lost an original term')
    row=dict(work_id=p['work_id'],pages=p['pages'],lines=p['lines'],matched=p['matched'],proposed=p['matched'],
             tags=tags,ignored=[],removed=[],previous=list(a),previous_proposed=old['proposed'],
             full_count=len(b),rechecked=len(votes),was_empty=not b,held=dropped)
    return row,checks


def replay(old,full,timing):
    plans={p['work_id']:p for p in load_rows(PLANS)}
    check(set(plans)==set(old),'Work mismatch')
    notes=context_notes()
    if notes:
        check(set(notes)=={(k,t) for k,r in full.items() if not r['tags'] for t in labels(old[k])},
              'Wrong context note coverage')
    source=((k,lines) for k,lines in works() if k in old)
    for p in load_rows(SOURCE):
        key,lines=next(source)
        check(key==p['work_id'],'OCR order changed')
        pos={l['line']:i for i,l in enumerate(lines)}
        lookup={l['line']:l for l in lines}
        plan=plans[key]
        check(plan['was_empty']==(not full[key]['tags']),'Wrong special group')
        items={c['term']:c for c in plan['items']}
        check(len(items)==len(plan['items']),'Repeated check')
        for rank,c in enumerate(p['candidates'],1):
            candidate=item_for(c,rank,old[key],full[key],lines,pos)
            check(candidate==items.get(c['term']),'Wrong review context')
            if candidate:
                for e in candidate['evidence']:
                    evidence_check(e,c['term'],lookup)
        votes={v['term']:v for v in score(plan,None,timing)}
        if notes and plan['was_empty']:
            annotate(key,lines,votes,notes)
        row,log=merge_one(p,old[key],full[key],votes)
        yield row,log,votes
    check(next(source,None) is None,'Incomplete sample')


def write_deltas(records,old,full,log,decisions):
    supported={}
    changes=[]
    for row in records:
        key=row['work_id']
        tags=row['tags']
        supported[key]=[c['term'] for c in tags if not c['pending']]
        changes.append(dict(work_id=key,original=len(row['previous']),uncapped=row['full_count'],
                            merged=len(tags),supported=len(supported[key]),rechecked=row['rechecked'],
                            recovered=join(c['term'] for c in tags if c['decision']=='기존 복구'),
                            pending=join(c['term'] for c in tags if c['pending']),
                            added=join(c['term'] for c in tags if c['added']),
                            held=join(c['term'] for c in row['held'])))
    save(DEST/'supported-by-work.json',json.dumps(supported,ensure_ascii=False,indent=1)+'\n')
    write_table(DEST/'changes.csv',list(changes[0]),changes)
    write_table(DEST/'candidates.csv',list(log[0]),log)
    write_table(DEST/'recheck.csv',list(log[0]),(r for r in log if r['source']!=ORIGINS['agreed']))
    save(DEST/'rechecked.jsonl',''.join(json.dumps(dict(work_id=k,votes=list(v.values())),ensure_ascii=False)+'\n'
                                       for k,v in decisions.items() if v))
    counts=Counter(r['decision'] for r in log)
    details={}
    for key,name in ORIGINS.items():
        subset=[r for r in log if r['source']==name]
        details[key]=dict(total=len(subset),reaccepted=sum(bool(r['rechecked']) for r in subset),
                          pending=sum(r['pending'] for r in subset),held=sum(not r['category'] for r in subset))
    original=sum(len(r['tags']) for r in old.values())
    uncapped=sum(len(r['tags']) for r in full.values())
    summary=dict(uncapped=True,merged=True,previous=dict(assignments=original),uncapped_assignments=uncapped,
                 comparison=dict(added=counts['신규 채택'],removed=0),over_eight=sum(len(r['tags'])>8 for r in records),
                 max_tags=max(len(r['tags']) for r in records),candidates=len(log),
                 reviewed=sum(len(v) for v in decisions.values()),review_works=sum(bool(v) for v in decisions.values()),
                 preserved=original,pending=counts['기존 보존·검토 필요'],recovered=counts['기존 복구'],
                 context_hold=sum(r['pending'] and bool(r['rechecked']) for r in log),
                 supported=sum(map(len,supported.values())),supported_works=sum(map(bool,supported.values())),
                 supported_distinct=len({t for tt in supported.values() for t in tt}),
                 new_held=counts['신규 보류'],decisions=counts,by_source=details,
                 previous_category_changes=sum(bool(r['old']) and r['old']!=r['category'] for r in log),
                 recovery=recoveries(old,full,decisions))
    return summary


def verify():
    verify_exports(DEST)
    old,full=sources()
    union=json.loads((DEST/'union-by-work.json').read_text())
    result=json.loads((DEST/'by-work.json').read_text())
    supported=json.loads((DEST/'supported-by-work.json').read_text())
    s=json.loads((DEST/'summary.json').read_text())
    expected={(k,t) for k in old for t in labels(old[k]).keys()|labels(full[k]).keys()}
    logs=list(table(DEST/'candidates.csv'))
    checks=list(table(DEST/'recheck.csv'))
    check(len(logs)==len(expected)==s['candidates'] and
          {(int(r['work_id']),r['term']) for r in logs}==expected,'Wrong union')
    check([r for r in logs if r['source']!=ORIGINS['agreed']]==checks and
          len(checks)==s['reviewed']==s['generation']['candidates'],'Wrong recheck rows')
    check(list(result)==list(supported)==list(union)==list(map(str,old)),'Cohort order changed')
    check([(str(r['work_id']),c['term'],c['category']) for r in load_rows(DEST/'works.jsonl') for c in r['tags']]==
          [(r['work_id'],r['term'],r['category']) for r in logs if r['category']],'Published choices differ')
    recovered={int(r['work_id']):r for r in table(DEST/'recovery-17.csv')}
    check(set(recovered)=={k for k,r in full.items() if not r['tags']},'Wrong recovery group')
    for key in old:
        k=str(key)
        a,b=labels(old[key]),labels(full[key])
        check(set(union[k])==a.keys()|b.keys(),'Missing union item')
        check(set(a)<=set(result[k])<=set(union[k]),'Missing original')
        check(set(supported[k])<=set(result[k]),'Extra supported item')
        if key in recovered:
            check(set(supported[k])==set(filter(None,recovered[key]['supported'].split(' | '))),'Recovery mismatch')
    check(sum(map(len,result.values()))==s['preserved']+s['comparison']['added']==s['assignments'],'Merge total')
    check(sum(map(len,supported.values()))==s['supported']==s['assignments']-s['pending'],'Support total')
    check(s['candidates']==s['assignments']+s['new_held'],'Wrong hold count')
    check(s['model_assignments']==s['by_source']['agreed']['total']+sum(bool(r['rechecked']) for r in checks),
          'Reconfirmed model count mismatch')


def export():
    old,full=sources()
    dictionary,ranks=verify_dictionary()
    vocab=vocabulary(TURBO_DEST/'shortlist.csv')
    rows=[]
    log=[]
    votes={}
    timing=Counter()
    for row,entries,decisions in replay(old,full,timing):
        rows.append(row)
        log.extend(entries)
        votes[row['work_id']]=decisions
    check(list(votes)==list(old),'Reordered IDs')
    timing['elapsed']=round(timing['elapsed'],2)
    timing['cache_records_verified']=timing.pop('reused',0)
    _,_,counts,ignored=review(rows,SAMPLE,vocab,ranks,fixed_ids=old)
    write_report(DEST,dictionary,ranks,vocab,rows,rows,[],counts,ignored,timing,
                 compare=lambda selected:write_deltas(selected,old,full,log,votes))
    verify()
    archive()


def archive():
    s=json.loads((DEST/'summary.json').read_text())
    notes=f"""Violet OCR 작품별 태그 재검증
압축을 풀고 works-1000-merged/index.html을 여세요. 실제 OCR 대사에 성인용 표현이 포함될 수 있습니다.

같은 {s['examined']:,}편의 기존 태그와 제한 해제 결과를 합치면 작품·표현 조합이 {s['candidates']:,}건입니다.
표현과 범주가 동일한 {s['by_source']['agreed']['total']:,}건을 유지하고 다른 {s['reviewed']:,}건은 기존 판정을 숨겨 다시 물었습니다.
이 중 {s['by_source']['unseen']['total']:,}건은 처음에 후보 수 제한으로 모델에 제시되지 않았습니다.
기존 {s['preserved']:,}건에 신규 채택 {s['comparison']['added']:,}건을 더해 총 {s['assignments']:,}건을 보존했습니다.
기존 태그 중 추가 확인이 필요한 {s['pending']:,}건은 ? 표시와 함께 남겼습니다.
이 중 {s['context_hold']:,}건은 직전 미부여 작품의 다른 대사까지 확인하면서 별도로 표시했습니다.
신규 보류 {s['new_held']:,}건은 근거 창의 접힌 목록에서 확인할 수 있습니다.
이전 두 판정과 재검증은 같은 모델을 사용했으며 사람이 만든 정답 자료와 비교하지 않았습니다.

by-work.json            기본 목록. 기존 태그를 모두 보존하고 재검증에서 채택한 신규 표현을 더함
supported-by-work.json  일치 또는 재채택 항목 중 문맥 검토 보류를 제외한 {s['supported']:,}건
union-by-work.json      재검증 전 단순 합집합
search-by-work.json     기본 목록의 조사와 활용형을 일부 정리한 검색용 표기
recovery-17.csv         직전 판정에서 빈 목록이 된 작품들의 복구 내역
recovery-detail.csv     해당 작품의 표현별 근거 위치, 모델 판정과 별도 문맥 검토 의견
changes.csv             작품별 증감과 보류 내역
candidates.csv          합집합 전체에 대한 판정 비교
recheck.csv             재검증한 표현만 추린 판정 내역
rechecked.jsonl         재검증의 근거와 응답 코드
works.jsonl             병합 결과와 인용문, 신규 보류 내역
assignments.csv         기본 목록의 범주와 근거 위치
응답 코드 1·2는 해당 후보의 범주 순서이며 0은 근거 부족, 3은 단어 일부·다른 뜻·오독, 4는 비유·부정·가정, 5는 이름·광고·일상 표현입니다.
"""
    save(DEST/'README.txt',notes)
    path=DEST.parent/'violet-ocr-100k-1000-merged.zip'
    tmp=path.with_suffix('.partial')
    with ZipFile(tmp,'w',compression=ZIP_DEFLATED,compresslevel=5) as z:
        for folder in (DEST,TURBO_DEST):
            for f in sorted(folder.iterdir()):
                if f.suffix in ('.txt','.csv','.html','.json','.jsonl') and f.name not in ('plans.jsonl','model-raw.jsonl'):
                    z.write(f,f.relative_to(DEST.parent))
    with ZipFile(tmp) as z:
        check(z.testzip() is None,'Corrupt archive')
    tmp.replace(path)


if __name__=='__main__':
    export()
