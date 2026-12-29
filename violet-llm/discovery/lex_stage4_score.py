"""Separate reference scoring from OCR proposals. Never modify existing lookup tables."""
from review_inputs import REVIEW as REVIEW_DIR
import csv
from collections import Counter, defaultdict
from pathlib import Path
from lex_stage4 import (ROOT, STAGE3, OLD, PLAN, SUPPLEMENT, MODEL,
                        compact, dictionaries, digest, edit, read, save)

REFERENCE=REVIEW_DIR.joinpath('lex_stage4_reference.tsv')
REVIEW=REVIEW_DIR.joinpath('lex_stage4_review.tsv')


def pairs(path):
    if not path.exists():return {}
    records={}
    for line in path.read_text().splitlines():
        if not line or line.startswith('#'):continue
        w,t=line.split('\t')
        if w in records or w==t:raise ValueError('Invalid review record '+w)
        records[w]=t
    return records


def references():
    # A source can have a spelling or a substring reference, never both.
    audit=read(ROOT/'audit.json')
    source=read(OLD/'scored.json')
    extra=pairs(REFERENCE)
    labels={}
    with (STAGE3/'comparison.csv').open(encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            w=r['term']
            group=r['group']
            target=source.get(w,{}).get('target','') if r['ref']=='V' else ''
            if w in extra:
                assert group in ('validate','confirm') and r['ref']=='V'
                target=extra[w]
            if target==w:target=''
            kind=('known' if group=='repair' else 'trim' if target and target in w
                  else 'example' if target else 'normal' if r['ref']=='T' else '')
            labels[w]=dict(group=group,reference=kind,target=target,negatives=[])
    assert len(labels)==2029 and set(extra)<=set(labels) and not set(labels)&set(audit)
    for w,r in audit.items():
        labels[w]=dict(group=r['group'],reference='audit' if 'target' in r else 'rejected',
                       target=r.get('target',''),negatives=r.get('negatives',[]))
    return labels


def compound_map(rows,names):
    # The source remains intact. A possible prefix cut never becomes a spelling alias.
    words=[w for w,r in rows.items() if r['stage3'] and r['stage3']!='T' and len(w)>=4 and w[0] in '이가을를은는의에도와과로서한']
    cores={w[1:] for w in words}
    out=defaultdict(list)
    index=defaultdict(set)
    for t in names:
        if len(t)>=3:
            for i in range(len(t)):index[i,t[:i]+t[i+1:]].add(t)
    for t in sorted(cores-names):
        matches=set()
        for i in range(len(t)):
            for u in index.get((i,t[:i]+t[i+1:]),()):
                e=edit(t,u)
                if e and e[0] in ('jamo','final'):matches.add(u)
        if matches:out[t]=sorted(matches)
    result={}
    for w in words:
        options=set(out[w[1:]])
        for v in rows[w]['options']:
            t=v['target']
            if w[0]==t[0] and v['method']=='syllable' and t[1:] in names and v['works']:
                options.add(t[1:])
        if options:result[w]=sorted(options)
    return result


def propose(word,raw,pred,extra,compounds,top,batch):
    chosen=pred['pick']
    direct=extra.get('copy','')
    if direct==word:direct=''
    if chosen and (chosen not in pred['choices'] or not edit(word,chosen)):
        raise ValueError('Invalid choice '+word)
    verified=[]
    if chosen and pred['verify']=='1':verified.append(chosen)
    if direct and direct!=chosen and extra['verify']=='1' and edit(word,direct):
        verified.append(direct)
    opts=raw['options']
    legacy=[v['target'] for v in opts if v['method']=='final' and v['registered']]
    legacy=legacy[0] if len(legacy)==1 else ''
    if top:
        assert top['target']==opts[0]['target'] and opts[0]['registered']
        if top['verify']=='1' and top['target'] not in verified:
            verified.append(top['target'])
    if batch:assert batch['target']==opts[0]['target']
    pair=batch['target'] if batch.get('vote')=='V' else ''
    # These are review candidates, not automatic assignments.
    pool=list(dict.fromkeys(filter(None,[legacy,pair,*verified])))
    suggested=pool[0] if len(pool)==1 else ''
    concordant=bool(suggested and suggested in verified and suggested in (pair,legacy))
    conflict=len(pool)>1
    caution=[]
    if raw['known']:caution.append('기존 표기')
    if raw['stage3']=='T':caution.append('태그 유지')
    if len(word)==2:caution.append('두 글자')
    if legacy:caution.append('받침 유실 가능')
    if conflict:caution.append('제안 충돌')
    if suggested and chosen and chosen!=suggested:caution.append('선택형 불일치')
    if suggested and direct and direct!=suggested:caution.append('생성형 불일치')
    if compounds:caution.append('주변 글자 포함')
    registered=(any(x['target']==suggested and x['registered'] for x in opts)
                or bool(suggested==direct and extra.get('registered'))) if suggested else None
    if suggested and not registered:caution.append('사전 밖')
    status=('conflict' if conflict else 'priority' if concordant and not caution else
            'review' if suggested else 'unconfirmed' if chosen or direct else
            'compound' if compounds else 'trim' if raw['trim'] else 'hold')
    return dict(word=word,stage3=raw['stage3'],spelling=raw['spelling'],held=raw['held'],
                works=raw['works'],known=raw['known'],trim=raw['trim'],compound=compounds,
                options=[v['target'] for v in opts],choices=pred['choices'],pick=chosen,
                verify=pred['verify'],direct=direct,confirm_copy=extra.get('verify',''),
                verified=verified,suggestion=suggested,registered=registered,legacy=legacy,
                top=top.get('target',''),top_vote=top.get('verify',''),
                pair=pair,batch_vote=batch.get('vote',''),pool=pool,
                concordant=concordant,flags=caution,status=status)


def compare(items):
    assert all(r['target'] and r['target'] not in r['word'] for r in items)
    return dict(n=len(items),top=sum(r['options'][:1]==[r['target']] for r in items),
                found=sum(r['target'] in r['options'] for r in items),
                shown=sum(r['target'] in r['choices'] for r in items),
                picked=sum(r['pick']==r['target'] for r in items),
                checked=sum(r['pick']==r['target'] and r['verify']=='1' for r in items),
                independent=sum(r['top_vote']=='1' and r['top']==r['target'] for r in items),
                batch=sum(r['target']==r['pair'] for r in items),
                legacy=sum(r['target']==r['legacy'] for r in items),
                proposed=sum(r['target'] in r['pool'] for r in items),
                suggested=sum(r['suggestion']==r['target'] and r['status']!='conflict' for r in items),
                other=sum(bool(r['pick']) and r['pick']!=r['target'] for r in items),
                direct=sum(r['direct']==r['target'] for r in items))


def previous(items):
    method={}
    for pair in read(OLD/'pairs.json'):
        for a,b,kind in pair['links']:
            if kind in ('jamo','vector'):method[a,b]=pair['pred']
    return dict(n=len(items),found=sum((r['word'],r['target']) in method for r in items),
                agreed=sum(method.get((r['word'],r['target']))=='V' for r in items))


def diagnostics(items):
    return dict(n=len(items),picked=sum(bool(r['pick']) for r in items),
                confirmed=sum(r['verify']=='1' for r in items),
                prior_rejected=sum(r['pick'] in r['negatives'] for r in items),
                prior_rejected_confirmed=sum(r['pick'] in r['negatives'] and r['verify']=='1' for r in items),
                ranked_rejected=sum(bool(r['options']) and r['options'][0] in r['negatives'] for r in items),
                pair=sum(bool(r['pair']) for r in items),
                batch_rejected=sum(r['pair'] in r['negatives'] for r in items),
                pool_rejected=sum(bool(set(r['pool'])&set(r['negatives'])) for r in items),
                queue=sum(bool(r['pool']) for r in items),
                priority=sum(r['status']=='priority' for r in items),
                suggested=sum(bool(r['suggestion']) and r['status']!='conflict' for r in items))


def collect():
    meta=read(ROOT/'meta.json')
    assert meta['model']==MODEL and meta['plan']==digest(PLAN)
    assert meta['inputs']==digest(ROOT/'inputs.json') and meta['audit']==digest(ROOT/'audit.json')
    assert meta['stage3']==digest(STAGE3/'stage3.json')
    rows=read(ROOT/'inputs.json')
    preds=read(ROOT/'pred.json')
    copies=read(ROOT/'copy.json')
    follow=read(ROOT/'followup-meta.json')
    top=read(ROOT/'top.json')
    batch=read(ROOT/'batch.json')
    batch_meta=read(ROOT/'batch-meta.json')
    assert batch_meta['inputs']==meta['inputs'] and batch_meta['result']==digest(ROOT/'batch.json')
    assert set(batch)=={w for w,r in rows.items() if r['options'] and
                        (r['options'][0]['registered'] or r['spelling'] or r['held'])}
    assert follow==dict(plan=digest(SUPPLEMENT),pred=digest(ROOT/'pred.json'),top=digest(ROOT/'top.json'),
                        copy=digest(ROOT/'copy.json'),inputs=meta['inputs'])
    forms,_,_=dictionaries()
    names={t for t,_ in forms.values()}
    combined=compound_map(rows,names)
    assert set(rows)==set(preds)
    assert set(copies)=={w for w,r in rows.items() if r['stage3'] and
                         (r['spelling'] or r['held'] or len(w)>=3 and not r['options'])}
    output={w:propose(w,r,preds[w],copies.get(w,{}),combined.get(w,[]),top.get(w,{}),batch.get(w,{}))
            for w,r in rows.items()}
    stage={w:r for w,r in output.items() if r['stage3']}
    assert set(stage)==set(read(STAGE3/'stage3.json'))
    save('stage4.json',stage)
    refs=references()
    assert set(refs)==set(output)
    return [dict(r,**refs[w]) for w,r in output.items()]


def results(rows):
    main=[r for r in rows if r['stage3'] and r['group']!='repair']
    by=lambda key:[r for r in rows if r['reference']==key]
    known=by('known')
    trims=by('trim')
    assert len(known)==41
    controls={g:compare([r for r in rows if r['group']==g]) for g in ('ocr','expanded')}
    controls.update(known=compare(known),example=compare(by('example')),audit=compare(by('audit')))
    controls['short']=compare([r for r in by('audit') if len(r['word'])==2])
    controls['regular']=compare([r for r in known if not r['legacy']])
    return dict(controls=controls,previous=previous(known),
                unsupported=diagnostics(by('rejected')),normal=diagnostics(by('normal')),
                partial=dict(n=len(trims),found=sum(r['target'] in r['trim'] for r in trims)),
                main=dict(n=len(main),retrieved=sum(bool(r['options']) for r in main),
                          flags=Counter(r['status'] for r in main),
                          raw_pick=sum(bool(r['pick']) for r in main),
                          checked=sum(r['verify']=='1' for r in main),
                          raw_copy=sum(bool(r['direct']) for r in main),
                          copy_checked=sum(r['confirm_copy']=='1' for r in main),
                          trim=sum(bool(r['trim']) for r in main),
                          compound=sum(bool(r['compound']) for r in main)),
                timing=read(ROOT/'all-times.json'),batch_time=read(ROOT/'batch-meta.json'))


def export():
    rows=collect()
    stats=results(rows)
    review=pairs(REVIEW)
    previous={tuple(line.split('\t')[1:]) for line in REVIEW.with_name('lex_confirmed.tsv').read_text().splitlines()
              if line and not line.startswith('#')}
    names={t for t,_ in dictionaries()[0].values()}
    selected={}
    for r in rows:
        w=r['word']
        r['approved']=review.get(w,'')
        r['previous']=(w,r['approved']) in previous
        r['outside']=bool(r['approved'] and r['approved'] not in names)
        if not r['approved']:continue
        t=r['approved']
        if not r['stage3'] or r['group']=='repair' or (r['known'] and not r['previous']):
            raise ValueError('Ineligible review source '+w)
        if t in w or w in t or t not in r['options']+[r['direct']]:
            raise ValueError('Unobserved change '+w)
        selected[w]=t
    if set(review)!=set(selected) or set(review)&set(review.values()):
        raise ValueError('Dangling or chained review')
    stats['review']=dict(n=len(selected),unique=len(set(selected.values())),
                         in_pool=sum(r['approved'] in r['pool'] for r in rows if r['approved']),
                         previous=sum(r['previous'] for r in rows),
                         outside=sum(t not in names for t in set(selected.values())))
    save('reviewed.json',selected)
    stats['review']['by_stage3']=Counter(r['stage3'] for r in rows if r['approved'])
    stats['review']['hash']=digest(REVIEW)
    stats['main']['queued']=sum(bool(r['pool']) for r in rows if r['stage3'] and r['group']!='repair')
    stats['main']['without_stage3_v']=sum(r['stage3']!='V' and bool(r['approved']) for r in rows)
    save('summary.json',stats)
    fields='word group stage3 status approved previous outside suggestion flags pool options choices pick verify direct confirm_copy top top_vote pair batch_vote legacy trim compound known works spelling held reference target negatives'.split()
    with (ROOT/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(fields)
        for r in rows:
            writer.writerow([' | '.join(r[k]) if isinstance(r[k],list) else r[k] for k in fields])
    template=REVIEW_DIR.joinpath('lex_stage4.html')
    if template.exists():
        content=compact(dict(rows=rows,stats=stats)).replace('<',r'\u003c')
        (ROOT/'index.html').write_text(template.read_text().replace('__PAYLOAD__',content))
    return stats


if __name__=='__main__':
    summary=export()
    for k,v in summary.items():
        if k=='controls':
            for g,s in v.items():print(g,s)
        else:print(k,v)
