"""Review repeated measurements. Draft counts may change for constrained requests."""
import csv
from pathlib import Path
import sys

from compare_gdn import read
from summarize_mtp_single import aggregate


def compare(folder):
    versions = ['original', 'final']
    rows = {v: [] for v in versions}
    first = None
    fields = ['case', 'input_hash', 'output_hash', 'label_hash', 'finish', 'prompt_n', 'predicted_n']
    for order in (1, 2):
        for version in versions:
            run = read(folder / version, order)
            signature = [tuple(r.get(k) for k in fields) for r in (run if order == 1 else run[::-1])]
            if len(set(r['case'] for r in run)) != 10 or (first is not None and first != signature):
                raise ValueError(f'Request or output mismatch in {version}, order {order}')
            first = signature
            rows[version].extend(run)
    for a,b in zip(*rows.values()):
        if 'label_hash' not in a and any(a[k]!=b[k] for k in ('draft_n', 'draft_n_accepted')):
            raise ValueError('Unconstrained draft counters changed')
    groups = {'all': lambda r: True, 'ocr': lambda r: 'label_hash' in r,
              'free': lambda r: 'label_hash' not in r, 'code': lambda r: r['case'].startswith('code'),
              'story': lambda r: r['case'] in ('ko','story2'), 'explain': lambda r: r['case'] in ('ko2','explain')}
    for name, include in groups.items():
        old,new = [[r for r in run if include(r)] for run in rows.values()]
        a,b = aggregate(old), aggregate(new)
        yield dict(group=name,pairs=len(old),tokens=a['tokens'],
                   faster=sum(y['predicted_ms'] < x['predicted_ms'] for x,y in zip(old,new)),
                   before_tps=a['decode_tps'],after_tps=b['decode_tps'],
                   decode_gain_pct=100*(b['decode_tps']/a['decode_tps']-1),
                   before_ttft=a['ttft_ms'],after_ttft=b['ttft_ms'],
                   before_ms=a['elapsed_ms'],after_ms=b['elapsed_ms'],
                   wall_saving_pct=100*(1-b['elapsed_ms']/a['elapsed_ms']),
                   old_accept=a['accepted'],old_draft=a['drafts'],new_accept=b['accepted'],new_draft=b['drafts'])


if __name__ == '__main__':
    data=list(compare(Path(sys.argv[1])))
    writer=csv.DictWriter(sys.stdout,fieldnames=list(data[0]),lineterminator='\n')
    writer.writeheader()
    writer.writerows(data)
