"""Audit the ranked 100k export and produce local work/assignment review files."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
from itertools import islice
import json
from pathlib import Path
import statistics

from rank import OUT
from scale import LIMIT, FIELDS, TURBO_DEST, BLOCK
from tag_works import TARGET, PLANS, MODEL_KEY, results, cache_path
from work_candidates import DEST, SAMPLE, works, vocabulary
from classify import CATEGORIES
from search_forms import catalogue


def check(ok, message):
    if not ok:
        raise ValueError(message)


def table(path):
    with path.open(encoding='utf-8-sig') as f:
        yield from csv.DictReader(f)


def write_table(path, fields, rows):
    temp=path.with_suffix('.partial')
    with temp.open('w', encoding='utf-8-sig', newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    temp.replace(path)


def save(path, text):
    temp=path.with_suffix('.partial')
    temp.write_text(text,encoding='utf-8')
    temp.replace(path)


def verify_dictionary(base=TURBO_DEST):
    # Compare each stage against the original rank order, including non-selections.
    terms=set()
    ranks={}
    stages=Counter()
    blocks=defaultdict(Counter)
    all_rows=table(base/'all.csv')
    chosen=table(base/'selected.csv')
    tags=table(base/'tags.csv')
    shortlist=table(base/'shortlist.csv')
    with (OUT/'ranked.tsv').open() as f:
        ranked=csv.DictReader(f,delimiter='\t')
        for rank,source in enumerate(islice(ranked,LIMIT),1):
            r=next(all_rows)
            term=source['term']
            check(term not in terms and int(r['rank'])==rank and all(r[k]==v for k,v in source.items()),
                  f'Rank mismatch at {rank}')
            terms.add(term)
            first,second=r['category'],r['second_category']
            stage=('1차 미선택' if not first else '보류' if not second else
                   '일치' if first==second else '분류 차이')
            check(stage==r['review'],f'Wrong review at {rank}')
            stages[stage]+=1
            blocks[(rank-1)//BLOCK][stage]+=1
            if first:
                check(first in CATEGORIES and next(chosen)=={k:r[k] for k in FIELDS},'Selection mismatch')
                check(next(tags)=={k:r[k] for k in FIELDS+['review','second_category']},'Tag mismatch')
            if second:
                check(first and second in CATEGORIES and next(shortlist)==r,'Shortlist mismatch')
                ranks[term]=rank
    check(len(terms)==LIMIT,'Not all terms were evaluated')
    for rows in (all_rows,chosen,tags,shortlist):
        check(next(rows,None) is None,'Unexpected trailing row')
    summary=list(table(base/'summary.csv'))
    check(len(summary)==len(blocks),'Invalid block count')
    for i,r in enumerate(summary):
        check(int(r['start'])==i*BLOCK+1 and int(r['end'])==(i+1)*BLOCK,'Wrong rank interval')
        check(all(int(r[k])==blocks[i][k] for k in ('일치','분류 차이','보류','1차 미선택')),'Wrong summary')
    stats=dict(ranked=len(terms),selected=len(terms)-stages['1차 미선택'],
               shortlist=len(ranks),agreed=stages['일치'],disputed=stages['분류 차이'],
               pending=stages['보류'],not_selected=stages['1차 미선택'])
    return stats,ranks


def evidence_check(e,term,lines):
    i=e['line']
    source=lines[i]
    pos=e['start']
    check(pos>=0 and term in e['quote'] and source['text'][pos:pos+len(e['quote'])]==e['quote'],
          f'Invalid quote for source line {i}')
    check(e['page']==source['page'] and e['confidence']==source['confidence'],'Mismatched evidence page')
    for key in ('before','after'):
        if key in e:
            order=list(lines)
            index=order.index(i)+(-1 if key=='before' else 1)
            check(0<=index<len(order),'Out of bounds context')
            neighbor=lines[order[index]]
            check(neighbor['page']==e['page'] and e[key] in neighbor['text'],'Mismatched context')


def review(records, sample, vocab, ranks, target=TARGET, *, fixed_ids=None):
    source=works(sample)
    if fixed_ids is not None:
        source=((key,lines) for key,lines in source if key in fixed_ids)
    accepted,empty=[],[]
    seen=set()
    unique_texts=set()
    counts=Counter()
    ignored=Counter()
    for r in records:
        work_id,lines=next(source)
        check(r['work_id']==work_id and work_id not in seen,'Duplicate or out of order work')
        seen.add(work_id)
        fingerprint=sha256('\n'.join(sorted({l['text'] for l in lines})).encode()).digest()
        check(fingerprint not in unique_texts,'Duplicate OCR text')
        unique_texts.add(fingerprint)
        lookup={l['line']:l for l in lines}
        check(len(lines)==len(lookup)==r['lines'],'Wrong number of OCR lines')
        check(len({l['page'] for l in lines})==r['pages'],'Wrong number of OCR pages')
        ignored.update(r['ignored'])
        if fixed_ids is not None:
            check(r['matched']==r['proposed']>=len(r['tags']),'Incomplete candidate set')
        if not r['tags']:
            empty.append(r)
            continue
        check((fixed_ids is not None or len(r['tags'])<=8) and len({c['term'] for c in r['tags']})==len(r['tags']),'Invalid tag count')
        for c in r['tags']:
            term,category=c['term'],c['category']
            check(term in vocab and category in vocab[term][0] and c['categories']==vocab[term][0],
                  'Choice outside dictionary')
            check(len(c['evidence']) in (1,2),'Missing evidence')
            hits=[l for l in lines if term in l['text']]
            check(len(hits)==c['hits'] and len({l['page'] for l in hits})==c['pages'],'Wrong match counts')
            for e in c['evidence']:
                evidence_check(e,term,lookup)
            c['rank']=ranks[term]
            counts[term,category]+=1
        accepted.append(r)
    if fixed_ids is None:
        check(len(accepted)==target,'Wrong number of tagged works')
    else:
        check(seen==set(fixed_ids) and next(source,None) is None,'Incomplete fixed cohort')
    return accepted,empty,counts,ignored


def verify_exports(dest):
    """Check what the user will actually open, including the embedded offline data."""
    summary=json.loads((dest/'summary.json').read_text())
    detail=[json.loads(r) for r in (dest/'works.jsonl').read_text().splitlines()]
    expected={str(r['work_id']):[c['term'] for c in r['tags']] for r in detail}
    fixed=summary.get('uncapped',False)
    check(len(expected)==len(detail)==summary['examined' if fixed else 'assigned'],'Wrong export size')
    check(sum(bool(v) for v in expected.values())==summary['assigned'],'Wrong tagged count')
    check(json.loads((dest/'by-work.json').read_text())==expected,'Lookup mismatch')
    folded={str(r['work_id']):list(dict.fromkeys(c['lookup'] for c in r['tags'])) for r in detail}
    check(json.loads((dest/'search-by-work.json').read_text())==folded,'Search lookup mismatch')
    check(all(bool(v)==bool(expected[k]) for k,v in folded.items()),'Empty search terms')
    check({r['term']:(r['lookup'],r['status']) for r in table(dest/'forms.csv')}==
          {c['term']:(c['lookup'],c['status']) for r in detail for c in r['tags']},'Form mismatch')
    works_csv=list(table(dest/'works.csv'))
    check(len(works_csv)==len(expected) and
          {r['work_id']:(r['tags'].split(' | ') if r['tags'] else []) for r in works_csv}==expected,'Work CSV mismatch')
    actual=list(table(dest/'assignments.csv'))
    keys=[(str(r['work_id']),c['term'],c['category']) for r in detail for c in r['tags']]
    check(len(keys)==summary['assignments'] and
          [(r['work_id'],r['term'],r['category']) for r in actual]==keys,'Assignment CSV mismatch')
    check([(r['lookup'],r['status']) for r in actual]==
          [(c['lookup'],c['status']) for r in detail for c in r['tags']], 'Search form CSV mismatch')
    check(Counter((term,category) for _,term,category in keys)==
          {(r['term'],r['category']):int(r['works']) for r in table(dest/'frequencies.csv')},
          'Frequency CSV mismatch')
    page=(dest/'index.html').read_text()
    payload=json.loads(page.split('<script id="data" type="application/json">',1)[1].split('</script>',1)[0])
    check(payload['summary']==summary and [r for r in payload['rows'] if fixed or r['tags']]==detail,
          'Web page data mismatch')
    withheld=[str(r['work_id']) for r in payload['rows'] if not r['tags']]
    check(len(withheld)==summary['withheld'] and withheld==[r['work_id'] for r in table(dest/'withheld.csv')],
          'Withheld CSV mismatch')
    raw=[json.loads(r) for r in (dest/'model-raw.jsonl').read_text().splitlines()]
    expected_raw=(summary['supported']+summary['context_hold'] if summary.get('merged')
                  else len(keys)+summary['held_after_check'])
    check(sum(len(r['tags']) for r in raw)==summary['model_assignments']==expected_raw, 'Review count mismatch')


def evidence_id(c):
    data=json.dumps(c['evidence'],sort_keys=True).encode('utf-8')
    return sha256(data).hexdigest()


def apply_review(records,path, *, allow_empty=False):
    """Apply individual, evidence-bound notes only. Never remove a term globally."""
    counts=Counter()
    if not path.exists():
        return counts
    pending={}
    for row in table(path):
        key=(int(row['work_id']),row['term'],row['category'],row['evidence_hash'])
        check(key not in pending and row['reason'],'Invalid review note')
        pending[key]=row['decision']
    for r in records:
        kept=[]
        for c in r['tags']:
            key=(r['work_id'],c['term'],c['category'],evidence_id(c))
            action=pending.pop(key,None)
            if action=='보류':
                counts['held']+=1
                continue
            if action:
                check(action in c['categories'] and action!=c['category'],'Unexpected review category')
                c['category']=action
                counts['changed']+=1
            kept.append(c)
        check(allow_empty or kept,'Review would leave a work without tags')
        r['tags']=kept
    check(not pending,'Review notes do not match these works and quotes')
    return counts


def export():
    dictionary,ranks=verify_dictionary()
    vocab=vocabulary(TURBO_DEST/'shortlist.csv')
    records=list(results())
    selected,empty,counts,ignored=review(records,SAMPLE,vocab,ranks)
    timing=Counter()
    with PLANS.open() as f:
        for line in islice(f,len(records)):
            row=json.loads(cache_path(json.loads(line)).read_text())
            timing.update({k:row[k] for k in ('elapsed','prompt','cached','tokens','compact')})
    timing['elapsed']=round(timing['elapsed'],2)
    write_report(DEST,dictionary,ranks,vocab,records,selected,empty,counts,ignored,timing)


def write_report(dest,dictionary,ranks,vocab,records,selected,empty,counts,ignored,timing,*,compare=None):
    """For a fixed cohort, include empty works in every lookup and in the mean."""
    original=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in selected)
    num_raw=sum(counts.values())
    decisions=apply_review(selected,dest/'review-changes.csv',allow_empty=bool(compare))
    extra={}
    if compare:
        extra=compare(selected)
        empty=[r for r in selected if not r['tags']]
    counts=Counter((c['term'],c['category']) for r in selected for c in r['tags'])
    assigned=[c for r in selected for c in r['tags']]
    tag_counts=Counter(c['term'] for c in assigned)
    forms=catalogue(tag_counts,vocab)
    for c in assigned:
        c['lookup'],c['status']=forms[c['term']]
        check(c['lookup'] in vocab and c['lookup'] in c['term'],'Unattested form')
    search={r['work_id']:list(dict.fromkeys(c['lookup'] for c in r['tags'])) for r in selected}
    index_freq=Counter(t for labels in search.values() for t in labels)
    distribution=Counter(len(r['tags']) for r in selected)
    evidence_count=sum(len(c['evidence']) for c in assigned)
    summary=dict(dictionary=dictionary,model=MODEL_KEY,examined=len(records),assigned=len(selected)-len(empty) if compare else len(selected),
                 withheld=len(empty),first_1000_tagged=sum(bool(r['tags']) for r in records[:TARGET]),
                 assignments=len(assigned),unique_tags=len(tag_counts),category_pairs=len(counts),
                 mean=round(len(assigned)/len(selected),2),median=statistics.median(len(r['tags']) for r in selected),
                 per_work=dict(sorted(distribution.items())),multi_page=sum(c['pages']>=2 for c in assigned),
                 evidence=evidence_count,disputed=sum(len(c['categories'])>1 for c in assigned),
                 beyond_25k=sum(c['rank']>25000 for c in assigned),ignored=ignored,
                 categories=Counter(c['category'] for c in assigned),generation=timing,
                 model_assignments=num_raw,held_after_check=decisions['held'],
                 categories_changed=decisions['changed'],search_terms=len(index_freq),search_assignments=sum(index_freq.values()),
                 form_status=Counter(c['status'] for c in assigned))
    if compare:
        del summary['first_1000_tagged']
        summary.update(extra)
    if summary.get('merged'):
        # Separate model-supported choices from earlier tags kept for review.
        raw=[dict(r,tags=[c for c in r['tags'] if not c['pending'] or c['reason']=='채택']) for r in selected]
        original=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in raw)
        summary.update(model_assignments=sum(len(r['tags']) for r in raw),
                       retained_without_reconfirmation=summary['pending']-summary['context_hold'],
                       held_after_check=summary['context_hold'],categories_changed=summary['previous_category_changes'])
    save(dest/'model-raw.jsonl',original)
    save(dest/'summary.json',json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
    save(dest/'works.jsonl',''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in selected))
    save(dest/'by-work.json',json.dumps({r['work_id']:[c['term'] for c in r['tags']]
                                        for r in selected},ensure_ascii=False,indent=1)+'\n')
    save(dest/'search-by-work.json',json.dumps(search,ensure_ascii=False,indent=1)+'\n')
    write_table(dest/'forms.csv',['term','lookup','status','works','lookup_works'],
                (dict(term=t,lookup=forms[t][0],status=forms[t][1],works=n,lookup_works=index_freq[forms[t][0]])
                 for t,n in tag_counts.most_common()))
    write_table(dest/'works.csv',['work_id','ocr_pages','ocr_lines','tag_count','tags'],
                (dict(work_id=r['work_id'],ocr_pages=r['pages'],ocr_lines=r['lines'],
                      tag_count=len(r['tags']),tags=' | '.join(c['term'] for c in r['tags'])) for r in selected))
    write_table(dest/'withheld.csv',['work_id','pages','lines','matched','proposed'],
                ({k:r[k] for k in ('work_id','pages','lines','matched','proposed')} for r in empty))
    merge_fields=['decision','pending','reason','old','full'] if summary.get('merged') else []
    write_table(dest/'assignments.csv',['work_id','term','lookup','status','category','rank','review','hit_lines',
                                        'hit_pages','evidence_pages','evidence_lines']+merge_fields,
                (dict(work_id=r['work_id'],term=c['term'],category=c['category'],rank=c['rank'],
                      lookup=c['lookup'],status=c['status'],
                      review='일치' if len(c['categories'])==1 else '분류 차이',hit_lines=c['hits'],
                      hit_pages=c['pages'],evidence_pages=' | '.join(str(e['page']) for e in c['evidence']),
                      evidence_lines=' | '.join(str(e['line']) for e in c['evidence']),
                      **{k:c[k] for k in merge_fields})
                 for r in selected for c in r['tags']))
    write_table(dest/'frequencies.csv',['term','category','works','rank'],
                (dict(term=t,category=k,works=n,rank=ranks[t]) for (t,k),n in counts.most_common()))
    page=Path(__file__).with_name('work_browser.html').read_text()
    data=dict(summary=summary,categories=CATEGORIES,rows=records)
    content=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    check(page.count('%%DATA%%')==1,'Missing review page data slot')
    save(dest/'index.html',page.replace('%%DATA%%',content))
    verify_exports(dest)
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dictionary',action='store_true')
    if p.parse_args().dictionary:
        print(verify_dictionary()[0])
    else:
        export()
