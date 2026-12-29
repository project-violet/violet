"""Evaluate dictionary controls separately from Codex's blinded pair review."""
from review_inputs import REVIEW as REVIEW_DIR
from relation_prepare import OUT,read,save,compact,Counter,math
from pathlib import Path
from relation_screen import screen

def metrics(rows):
    def rate(ok,total):
        return dict(correct=ok,total=total,percent=round(100*ok/total,1) if total else None)
    def group(c):return 'M' if c in 'SV' else c
    def precision(types):
        picked=[r for r in rows if r['pred'] in types]
        return rate(sum(group(r['pred'])==group(r['ref']) for r in picked),len(picked))
    merges=[r for r in rows if r['pred'] in 'SV']
    return dict(n=len(rows),model=Counter(r['pred'] for r in rows),ref=Counter(r['ref'] for r in rows),
                merge=precision('SV'),broader=precision('AB'),related=precision('R'),
                merge_recall=rate(sum(r['ref'] in 'SV' for r in merges),sum(r['ref'] in 'SV' for r in rows)),
                unresolved=sum(r['ref']=='U' for r in merges),
                conflict=sum(r['ref'] in 'ABRD' for r in merges),
                strict=rate(sum(group(r['pred'])==group(r['ref']) for r in rows),len(rows)))

def evaluate():
    pilot=read(OUT/'pilot.json')
    import hashlib
    pairs=compact([(r['a'],r['b']) for r in pilot])
    if hashlib.sha256(pairs.encode()).hexdigest()!='01b0c5839f731fbe3a5e8387a55e998c8f35af153647ac9dbff92f7798417ed2':
        raise ValueError('Pilot pairs changed. New blinded labels required.')
    ref=''.join(REVIEW_DIR.joinpath('relation_pilot_labels.txt').read_text().split())
    assert len(ref)==len(pilot)==500 and set(ref)<=set('SVABRDU')
    assert len({tuple(sorted([r['a'],r['b']])) for r in pilot})==500
    freq=read(OUT/'freq.json')
    ctx=read(OUT/'context.json')
    results=[read(OUT/f'judge-{i:03}.json') for i in range(0,500,10)]
    pred=[v for r in results for v in r['result']]
    assert len(pred)==500
    for i,r in enumerate(pilot):
        if r['truth']:assert ref[i]==r['truth'] or (ref[i] in 'SV' and r['truth']=='M')
        a,b=r['a'],r['b']
        r.update(id=i,ref=ref[i],pred=pred[i],counts=[freq.get(a,0),freq.get(b,0)],
                 examples=[min(3,len(ctx[t])) for t in (a,b)])
    tags=dict(read(OUT/"tags.json"))
    for r in pilot:r["screen"]=screen(r,tags)
    novel=[r for r in pilot if not r['truth']]
    controls=[r for r in pilot if r['truth']]
    stats={k:metrics(rows) for k,rows in [('new',novel),('control',controls),
        ('screen',[r for r in novel if r['screen']]),('one_seen',[r for r in novel if max(r['counts'])]),('both_seen',[r for r in novel if min(r['counts'])]),
        *[(k,[r for r in novel if r['source']==k]) for k in ('vector','co','string')]]}
    stats['timing']=dict(seconds=round(sum(r['seconds'] for r in results),2),
        tokens=sum(r['usage']['prompt_tokens'] for r in results),out=sum(r['usage']['completion_tokens'] for r in results))
    stats['retrieved']=sum(bool(r['signals']) for r in controls)
    stats['coverage']=Counter(n for r in pilot for n in r['examples'])
    save('results.json',pilot)
    save('summary.json',stats)
    html=Path(__file__).with_name('relation_report.html').read_text()
    (OUT/'index.html').write_text(html.replace('/*DATA*/',compact([stats,pilot]).replace('<',r'\u003c')))
    for k in ['new','control','screen','one_seen','both_seen','timing']:print(k,stats[k])
if __name__=='__main__':evaluate()
