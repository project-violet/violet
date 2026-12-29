"""Aggregate the first-token-excluded decode rates of the single-slot trials."""
from pathlib import Path
import json
import math
import sys


def aggregate(rows):
    def total(field):
        return sum(r.get(field,0) for r in rows)
    n = len(rows)
    drafts = total('draft_n')
    return dict(
        responses=n, tokens=total('predicted_n'),
        decode_tps=1000*(total('predicted_n')-n)/total('predicted_ms'),
        ttft_ms=total('ttft_ms')/n, elapsed_ms=total('elapsed_ms')/n,
        drafts=drafts, accepted=total('draft_n_accepted'),
        acceptance=total('draft_n_accepted')/drafts if drafts else None,
    )


def load_trials(folder):
    trials=[]
    for i,mode in enumerate([0,1,2,2,1,0],1):
        run=json.loads((folder/f'{i}.json').read_text())
        if 'guard' in run or run['exit_code'] != 0:
            raise ValueError(f'Interrupted run {i}')
        warmup,*rows=[json.loads(line) for line in (folder/f'{i}.jsonl').read_text().splitlines()]
        assert warmup['case']=='warmup' and warmup['predicted_n']==80
        assert len(rows)==5 and len(set(r['case'] for r in rows))==5
        for r in rows:
            assert r['mtp']==mode and r['order']==i and r['cache_n']==0
            assert bool(r.get('draft_n'))==bool(mode)
            assert 0 <= r.get('draft_n_accepted',0) <= r.get('draft_n',0)
            assert math.isclose(r['predicted_per_second'],1000*(r['predicted_n']-1)/r['predicted_ms'],rel_tol=.00001)
            assert r['ttft_ms']>0 and r['elapsed_ms']>r['ttft_ms']
            if 'selected' in r:
                assert r['finish']=='stop'
            else:
                assert r['predicted_n']==192
        trials.extend(rows)
    return trials


def report(rows):
    cases=['ko','code','explain','first-0-5','first-0-41']
    subsets={case:[case] for case in cases}
    subsets.update(fixed=cases[:3], ocr=cases[3:], all=cases)
    result={}
    for name,names in subsets.items():
        selected=[r for r in rows if r['case'] in names]
        if len(names)==1:
            assert len(selected)==6 and len({r['input_hash'] for r in selected})==1
            assert len({r['prompt_n'] for r in selected})==1
        entry=dict(output_match=all(len({r['output_hash'] for r in selected if r['case']==k})==1 for k in names))
        for mode in (0,1,2):
            runs=[r for r in selected if r['mtp']==mode]
            s=aggregate(runs)
            entry[str(mode)]=s
            s['decode_gain_pct']=100*(s['decode_tps']/entry['0']['decode_tps']-1)
            s['wall_reduction_pct']=100*(1-s['elapsed_ms']/entry['0']['elapsed_ms'])
            s['rate_by_round']=[aggregate([r for r in runs if (r['order']>3)==reverse])['decode_tps']
                                for reverse in (False,True)]
        result[name]=entry
    return result


if __name__=='__main__':
    print(json.dumps(report(load_trials(Path(sys.argv[1]))),indent=2))
