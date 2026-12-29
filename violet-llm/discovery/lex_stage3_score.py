"""Reproduce the initial grid and score the follow-up on a separate blind sample."""
from fractions import Fraction
import csv
import hashlib
import json
from pathlib import Path

from lex_stage3 import (OLD, ROOT, PLAN, FOLLOW, FOLLOW_PLAN, MODEL, PROFILE, SINGLE_PROFILE, ONE, CHECK,
                        CLASSIFY, CUTOFF, compact, digest, read, save, single, refine)

SOURCES = ('base', 'one', 'intersection', 'union')
CUTOFFS = (None, -4, -2, 0, 1, 2, 3, 4, 6, 8)
BASE = ('base', None)
FOLLOW_RULE = ('base', CUTOFF)
GROUPS = dict(validate=469, confirm=288, fresh=380, dev=772, long=79, repair=41)


def accepts(row, rule):
    source, cutoff = rule
    batch, alone = row['base'] == 'T', row.get('one') == 'T'
    propose = {'base': batch, 'one': alone, 'union': batch or alone,
               'intersection': batch and alone}[source]
    return propose and (cutoff is None or row['margin'] >= cutoff)


def route(row, rule):
    """No reference labels, frequencies, arms or manual exceptions used here."""
    if rule==FOLLOW_RULE:
        return refine(row)
    selected = accepts(row, rule)
    spelling = 'V' in (row['base'], row.get('one'))
    held = not selected and (row['base']=='T' or (rule[0]!='base' and row.get('one')=='T'))
    if rule[0] == 'base':
        # Only T is reconsidered. Preserve the original V/F/U decisions.
        return dict(pred='U' if held else row['base'], spelling=spelling, held=held)
    if selected:
        label = 'T'
    elif spelling:
        label = 'V'
    elif not held and row['base'] == row['one'] == 'F':
        label = 'F'
    else:
        label = 'U'
    return dict(pred=label, spelling=spelling, held=held)


def pct(a, b):
    return round(100*a/b, 2) if b else None


def measure(rows, rule):
    proposed = [r for r in rows if accepts(r, rule)]
    reference = [r for r in rows if r['ref'] == 'T']
    matched = [r for r in proposed if r['ref'] == 'T']
    correct_before = sum(r['base'] == 'T' for r in reference)
    kept = sum(r['base'] == 'T' for r in matched)
    tp, n = len(matched), len(proposed)
    return dict(n=len(rows), reference=len(reference), proposed=n, matched=tp,
                unmatched=n-tp, kept=kept, lost=correct_before-kept, gained=tp-kept,
                removed=sum(r['base']=='T' and r['ref']!='T' for r in rows)
                        -sum(r['base']=='T' and r['ref']!='T' for r in proposed),
                added=sum(r['base']!='T' and r['ref']!='T' for r in proposed),
                precision=pct(tp,n), recall=pct(tp,len(reference)), retention=pct(kept,correct_before))


def eligible(m):
    return m['kept']*10 >= 9*(m['kept']+m['lost'])


def improved(a, b):
    return (a['matched'] > 0 and eligible(b)
            and a['matched']*b['proposed'] < b['matched']*a['proposed'])


def select(dev):
    if not dev or any(r['group'] != 'dev' for r in dev):
        raise ValueError('Development set required')
    results = []
    for source in SOURCES:
        for cutoff in CUTOFFS:
            m = measure(dev, (source, cutoff))
            results.append(dict(source=source, cutoff=cutoff, ok=eligible(m), **m))

    def key(r):
        extra = int(r['source'] not in ('base', 'one')) + int(r['cutoff'] is not None)
        return (Fraction(r['matched'], r['proposed'] or 1), r['matched'], -extra,
                -SOURCES.index(r['source']))

    best = max((r for r in results if r['ok']), key=key)
    return (best['source'], best['cutoff']), results


def inputs():
    meta = read(ROOT/'meta.json')
    assert meta['plan'] == digest(PLAN) and meta['blind'] == digest(ROOT/'blind.txt')
    assert meta['old'] == digest(OLD/'pred.json')
    assert (meta['model'],meta['profile'],meta['single_profile']) == (MODEL,PROFILE,SINGLE_PROFILE)
    assert meta['prompts'] == hashlib.sha256(compact([ONE,CHECK,CLASSIFY]).encode()).hexdigest()
    data = read(ROOT/'inference.json')
    old = read(OLD/'scored.json')
    new_pool = read(ROOT/'pool.json')
    assert len(new_pool)==len({r['term'] for r in new_pool})==6000
    assert not set(old).intersection(r['term'] for r in new_pool)
    assert {r['term'] for r in new_pool if r['arms']} == {
        l.split()[1] for l in (ROOT/'blind.txt').read_text().splitlines()}
    rows = []
    for r in list(old.values()) + [dict(v, group='confirm', probe='') for v in new_pool]:
        if not (r['arms'] or r['probe']):
            continue
        t, group = r['term'], r['probe'] or r['group']
        inf = data[t]
        assert inf['base'] in list('TVFU') and inf['one'] in list('TVFU')
        if group!='confirm':
            assert r['pred'] == inf['base']
        if 'T' in (inf['base'],inf['one']):
            if not inf.get('both'):
                raise ValueError('Incomplete check logprobs')
            assert inf['check'] in ('0','1')
        rows.append(dict(term=t, group=group, arms=r['arms'], rank=r['rank'], works=r['works'],
                         noun=r['noun'], **inf))
    assert len(rows)==len(data)==len(set(r['term'] for r in rows))
    dev = [dict(r, ref=old[r['term']]['ref']) for r in rows if r['group']=='dev']
    assert len(dev)==GROUPS['dev']
    rule, grid = select(dev)
    save('dev-grid.json', grid)
    confirm = read(ROOT/'blind-labels.json')
    assert set(confirm)=={r['term'] for r in rows if r['group']=='confirm'}
    for r in rows:
        t = r['term']
        r['ref'] = confirm[t] if r['group']=='confirm' else old[t]['ref']
        assert r['ref'] in list('TVFUX')
    return rows, rule


def validation():
    meta=read(FOLLOW/'meta.json')
    assert meta['plan']==digest(FOLLOW_PLAN) and meta['blind']==digest(FOLLOW/'blind.txt')
    assert meta['model']==MODEL and meta['profile']==meta['single_profile']==SINGLE_PROFILE
    assert meta['prompts']==read(ROOT/'meta.json')['prompts']
    pool=read(FOLLOW/'pool.json')
    earlier=set(read(OLD/'corpus.json')) | {r['term'] for r in read(ROOT/'pool.json')}
    assert len(pool)==len({r['term'] for r in pool})==6000
    assert earlier.isdisjoint(r['term'] for r in pool)
    assert all(sum(a in r['arms'] for r in pool)==300 for a in 'ABC')
    refs=read(FOLLOW/'blind-labels.json')
    data=read(FOLLOW/'inference.json')
    assert set(refs)==set(data)=={r['term'] for r in pool if r['arms']}=={
        l.split()[1] for l in (FOLLOW/'blind.txt').read_text().splitlines()}
    rows=[]
    for v in pool:
        if not v['arms']:
            continue
        t=v['term']
        r=data[t]
        assert r['base'] in list('TVFU') and refs[t] in list('TVFU')
        assert 'one' not in r and (r['base']=='T')==('margin' in r)
        if r['base']=='T':
            assert r['both'] and r['check'] in ('0','1')
        rows.append(dict(v, group='validate', ref=refs[t], **r))
    return rows


def compare(rows, rule):
    before, after = measure(rows, BASE), measure(rows, rule)
    return dict(before=before, after=after, passed=improved(before,after),
                base_v=sum(r['base']=='V' for r in rows),
                one_v=sum(r.get('one')=='V' for r in rows) if all('one' in r for r in rows) else None,
                spelling=sum(r['spelling'] for r in rows),
                held=sum(r['held'] for r in rows))


def checkpoint_comparison():
    file = ROOT/'first-checkpoint.jsonl'
    if not file.exists():
        return None
    db = {r['sig']:r for r in map(json.loads,(ROOT/'requests.jsonl').read_text().splitlines())}
    first = [r for r in map(json.loads,file.read_text().splitlines()) if r['mode']=='one']
    second = []
    for t, r in zip(read(OLD/'pred.json'),first):
        req = single(t,False)
        def sig(profile):
            return hashlib.sha256(compact([MODEL,profile,req]).encode()).hexdigest()
        assert r['sig']==sig(PROFILE)
        second.append(db[sig(SINGLE_PROFILE)])
    assert len(second)==len(first)
    if not first:
        return None
    def timing(records):
        return dict(ms=round(1000*sum(r['sec'] for r in records)/len(records),2),
                    cached=sum(r['usage']['prompt_tokens_details']['cached_tokens'] for r in records),
                    tokens=sum(r['usage']['prompt_tokens'] for r in records))
    return dict(n=len(first), before=timing(first), after=timing(second),
                identical=sum(a['result']==b['result'] for a,b in zip(first,second)))


def build():
    rows, first_rule = inputs()
    rows += validation()
    rule = FOLLOW_RULE
    for r in rows:
        r.update(route(r,rule))
    decisions={**read(ROOT/'decisions.json'), **read(FOLLOW/'decisions.json')}
    assert len(decisions)==len(rows)
    assert all(all(r[k]==v for k,v in decisions[r['term']].items()) for r in rows)
    groups, arms, initial = {}, {}, {}
    for g, n in GROUPS.items():
        items = [r for r in rows if r['group']==g]
        assert len(items)==n
        groups[g]=compare(items,rule)
        if g!='validate':
            initial[g]={name:measure(items,which) for name,which in (
                ('selected',first_rule),('single',('one',None)),('strict',('base',0)),('lenient',('base',-4)))}
        if g in ('dev','fresh','confirm','validate'):
            arms[g]={a:compare([r for r in items if a in r['arms']],rule) for a in 'ABC'}
    summary = dict(rule=rule, groups=groups, arms=arms, times=read(ROOT/'times.json'),
                   initial=initial, first_rule=first_rule, followup_times=read(FOLLOW/'times.json'),
                   initial_pass=all(improved(groups[g]['before'],initial[g]['selected']) for g in ('fresh','confirm')),
                   generalize=groups['validate']['passed'],
                   followup_reference_hash=digest(FOLLOW/'blind-labels.json'),
                   followup_hash=digest(FOLLOW/'inference.json'),
                   checkpoints=checkpoint_comparison(), reference_hash=digest(ROOT/'blind-labels.json'),
                   input_hash=digest(ROOT/'inference.json'), old_reference_hash=digest(OLD/'scored.json'))
    save('summary.json',summary)
    # Machine-readable decisions are independent of the blind evaluations.
    save('stage3.json',{r['term']:{k:r[k] for k in ('pred','held','spelling','base','one','check','margin')
                                   if k in r} for r in rows})
    fields = 'term group arms rank works noun base one check margin pred held spelling ref'.split()
    with (ROOT/'comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fields,extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    html=Path(__file__).with_name('lex_stage3.html')
    payload=compact(dict(summary=summary,rows=rows)).replace('<',r'\u003c')
    (ROOT/'index.html').write_text(html.read_text().replace('__PAYLOAD__',payload))
    return summary


if __name__=='__main__':
    report=build()
    print('Rule', report['rule'], 'Expand',report['generalize'])
    for g, results in report['groups'].items():
        print(g,results['before']['precision'],results['after'])
    print('Cache', report['checkpoints'])
