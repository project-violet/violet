"""Summarize only complete trials with matching input digests and validated responses."""
from pathlib import Path
import argparse
import csv
import json
import sys

from format_report import summarize
from rank import OUT


def read(path):
    obj=json.loads((path/'metrics.json').read_text())
    if obj.get('guard') or obj['exit_code'] or obj['swapouts'] or not obj.get('rows') or obj['seconds']<=0:
        raise ValueError(f'Invalid trial {path}')
    if any('labels' not in r or r['predicted_ms']<=0 for r in obj['rows']):
        raise ValueError(f'Incomplete responses in {path}')
    obj['fmt']='korean'
    obj.setdefault('literals', False)
    return obj


def report(folder, names):
    trials=[read(folder/name) for name in names]
    ref={r['case']:r for r in trials[0]['rows']}
    for name,trial in zip(names,trials):
        rows=trial['rows']
        if len(rows)!=len(ref) or any(r['input_hash']!=ref[r['case']]['input_hash'] for r in rows):
            raise ValueError(f'Inputs differ for {name}')
        totals=summarize({'off-korean':[trials[0]], 'trial':[trial]})[-1]
        totals.update(name=name,slots=trial['slots'],mtp=trial['mtp'],ubatch=trial['ubatch'],
                      min_gib=round(trial['min_free'],2),
                      same_text=sum(r['output_hash']==ref[r['case']]['output_hash'] for r in rows),
                      same_labels=sum(r['labels']==ref[r['case']]['labels'] for r in rows),
                      cached=sum(r['cache'] for r in rows),
                      decode_tps=round((totals['tokens']-len(rows))*1000/sum(r['predicted_ms'] for r in rows),2),
                      prefill_ms=round(sum(r['prompt_ms'] for r in rows)/len(rows),2))
        yield totals


def paired(folder, names):
    """Aggregate paired forward/reverse runs without counting repeated labels twice."""
    base, trial = [], []
    for i in range(0, len(names), 2):
        before, after = names[i:i+2]
        a, b = [read(folder/n) for n in (before,after)]
        if [(r['case'],r['input_hash']) for r in a['rows']] != [(r['case'],r['input_hash']) for r in b['rows']]:
            raise ValueError('Mismatched cases or request order')
        base.append(a)
        trial.append(b)
    for group in [base,trial]:
        for col in ('slots','mtp','ubatch','cache','guided','compact','literals'):
            if len({w[col] for w in group}) != 1:
                raise ValueError(f'Different {col} in repeated tests')
        signature = lambda w: {r['case']:(r['input_hash'],r['output_hash'],r['labels']) for r in w['rows']}
        if any(signature(w)!=signature(group[0]) for w in group[1:]):
            raise ValueError('Repeated measurements gave different answers')
    scores = list(report(folder,names[:2]))[1]
    n = scores['n'] * len(base)
    old, new = [n / sum(t['seconds'] for t in g) for g in [base,trial]]
    yield dict(reference=names[0], trial=names[1], rounds=len(base), cases=scores['batches'],
               candidates=scores['n'], previous_s=round(old,2), optimized_s=round(new,2),
               gain_pct=round(100*(new/old-1),2),
               before_selected=scores['reference'],after_selected=scores['selected'],
               omitted=scores['omitted'],added=scores['added'],changed=scores['changed'],
               matching_labels=scores['n']-scores['omitted']-scores['added']-scores['changed'],
               category_f1=scores['category_f1'],same_text=scores['same_text'],
               min_free_gib=round(min(t['min_free'] for t in base+trial),2))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('names',nargs='+')
    p.add_argument('--folder',type=Path,default=OUT.parents[1]/'outputs/ocr-throughput')
    p.add_argument('--paired',action='store_true',help='Give baseline and test names in pairs for each repeat.')
    args=p.parse_args()
    if args.paired and len(args.names)%2:
        p.error('Expected a pair of names for each repeat')
    rows=list((paired if args.paired else report)(args.folder,args.names))
    writer=csv.DictWriter(sys.stdout,fieldnames=rows[0].keys(),lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
