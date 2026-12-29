"""Compare two local API servers on six free-form prompts. Store timing data and digests only."""
import argparse
import csv
import json
import signal
import sys
import time
from pathlib import Path

from summarize_mtp_single import aggregate


def prompts():
    from bench_mtp_single import PROMPTS
    rows = list(PROMPTS.items()) + [
        ('ko2', 'Python에서 제너레이터가 어떻게 동작하는지 입문자에게 예제 두 개와 함께 1500자 이상으로 설명해줘.'),
        ('code2', 'Write a complete TypeScript implementation of an immutable binary search tree including insert, delete, traversal, tests, and time complexity comments. Start with the code.'),
        ('story2', '깊은 밤 불이 켜진 도서관과 사라진 책을 소재로 자연스러운 대화와 반전이 있는 한국어 추리소설을 1800자 이상 써줘.'),
    ]
    return [(name, dict(messages=[dict(role='user', content=text)], max_tokens=192, ignore_eos=True))
            for name, text in rows]


def measure(folder, before, after):
    import bench_mtp_single as bench
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    folder.mkdir()
    tasks = prompts()
    for mtp in (0, 2):
        for order, names in [(1, ('before', 'after')), (2, ('after', 'before'))]:
            for name in names:
                binary = before if name == 'before' else after
                bench.BINARY = binary.resolve(strict=True)
                dest = folder / f'{name}{mtp}'
                dest.mkdir(exist_ok=True)
                for _ in range(10):
                    free, file, _ = bench.memory()
                    if free >= 16.75 and free + file >= 50:
                        break
                    time.sleep(3)
                else:
                    raise RuntimeError("Low headroom")
                bench.bench(dest, order, mtp, tasks if order == 1 else tasks[::-1], strict_guard=True)
                time.sleep(4)


def load(folder, name, mode, order):
    src = folder / f'{name}{mode}' / str(order)
    run = json.loads(src.with_suffix('.json').read_text())
    if run['mtp'] != mode or run.get('guard') or run['exit_code'] or run['swapouts']:
        raise ValueError(f'Interrupted run {src}')
    warm, *rows = [json.loads(line) for line in src.with_suffix('.jsonl').read_text().splitlines()]
    cases = ['ko', 'code', 'explain', 'ko2', 'code2', 'story2']
    if warm['case'] != 'warmup' or warm['predicted_n'] != 80 or [r['case'] for r in rows] != (cases if order == 1 else cases[::-1]):
        raise ValueError(f'Incomplete run {src}')
    for r in rows:
        if (r['mtp'] != mode or r['order'] != order or r['cache_n'] or r['predicted_n'] != 192
                or r['predicted_ms'] <= 0 or bool(r.get('draft_n')) != bool(mode)):
            raise ValueError(f'Inconsistent metrics {src}')
    return rows


def compare(folder, mode):
    a, b = ([r for order in (1, 2) for r in load(folder, v, mode, order)] for v in ['before', 'after'])
    for x, y in zip(a, b):
        for key in ('case', 'input_hash', 'output_hash', 'draft_n', 'draft_n_accepted'):
            if x.get(key) != y.get(key):
                raise ValueError(f'Changed {key} for {x["case"]} in MTP {mode}')
    for label, names in [('all', {r['case'] for r in a}), ('code', {'code', 'code2'}),
                         ('story', {'ko', 'story2'}), ('explain', {'explain', 'ko2'})]:
        old, new = ([r for r in group if r['case'] in names] for group in (a, b))
        x, y = aggregate(old), aggregate(new)
        yield dict(mtp=mode, group=label, pairs=len(old), tokens=x['tokens'],
                   faster=sum(v['predicted_ms'] < u['predicted_ms'] for u,v in zip(old, new)),
                   before_tps=x['decode_tps'], after_tps=y['decode_tps'],
                   gain_pct=100*(y['decode_tps']/x['decode_tps']-1),
                   before_ttft=x['ttft_ms'], after_ttft=y['ttft_ms'],
                   before_ms=x['elapsed_ms'], after_ms=y['elapsed_ms'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--measure', nargs=2, type=Path, metavar=('BEFORE', 'AFTER'))
    parser.add_argument('--modes', nargs='+', type=int, choices=[0, 2], default=[0, 2])
    args = parser.parse_args()
    if args.measure:
        measure(args.folder, *args.measure)
    rows = [row for mode in args.modes for row in compare(args.folder, mode)]
    writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
