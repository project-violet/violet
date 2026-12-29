"""Compare a pair of local llama-server builds with the same five requests."""
import argparse
import csv
import json
from pathlib import Path
import sys
import time
from summarize_mtp_single import aggregate

# Fresh processes, alternating both the binary order and request order.
TRIALS = [(2, 'baseline'), (2, 'tuned'), (1, 'tuned'), (1, 'baseline')]


def measure(folder, versions):
    import bench_mtp_single as bench
    tests = bench.workloads()
    folder.mkdir()
    for version in versions:
        (folder / version).mkdir()
    for i, (mtp, first) in enumerate(TRIALS, 1):
        for version in (first, 'baseline' if first == 'tuned' else 'tuned'):
            bench.BINARY = versions[version].resolve()
            bench.bench(folder / version, i, mtp, tests if i % 2 else tests[::-1])
            time.sleep(2)


def compare(folder):
    runs = {}
    for i, (mode, _) in enumerate(TRIALS, 1):
        ref = None
        for version in ('baseline', 'tuned'):
            file = folder / version / str(i)
            info = json.loads(file.with_suffix('.json').read_text())
            if info.get('guard') or info['exit_code'] or info['mtp'] != mode:
                raise ValueError(f'Interrupted or incorrect trial {file}')
            warm, *rows = [json.loads(line) for line in file.with_suffix('.jsonl').read_text().splitlines()]
            if warm['case'] != 'warmup' or len(rows) != 5:
                raise ValueError(f'Incomplete trial {file}')
            fields = ('case', 'input_hash', 'output_hash', 'label_hash', 'finish', 'prompt_n',
                      'predicted_n', 'draft_n', 'draft_n_accepted')
            matched = {r['case']:tuple(r.get(k) for k in fields) for r in rows}
            if len(matched)!=5 or any(r['cache_n'] or r['mtp']!=mode for r in rows):
                raise ValueError(f'Unexpected trial setup {file}')
            if ref is not None and matched != ref:
                raise ValueError(f'Responses or draft counters changed in trial {i}')
            ref = matched
            runs.setdefault((mode, version), []).extend(rows)
    for mode in (1,2):
        for group in ('ko','code','explain','fixed','ocr','all'):
            for v in ('baseline','tuned'):
                s = aggregate([r for r in runs[mode,v] if group=='all' or r['case']==group
                               or (group=='fixed' and 'selected' not in r)
                               or (group=='ocr' and 'selected' in r)])
                if v=='baseline':
                    base=s
                yield dict(mtp=mode,version=v,case=group,**s,
                           decode_gain_pct=100*(s['decode_tps']/base['decode_tps']-1),
                           wall_saving_pct=100*(1-s['elapsed_ms']/base['elapsed_ms']))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--measure',type=Path,nargs=2,metavar=('BASELINE','TUNED'))
    args=parser.parse_args()
    if args.measure:
        import signal
        signal.signal(signal.SIGTERM, lambda *_:sys.exit(143))
        measure(args.folder,dict(zip(['baseline','tuned'],args.measure)))
    rows=list(compare(args.folder))
    writer=csv.DictWriter(sys.stdout,fieldnames=list(rows[0]),lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
