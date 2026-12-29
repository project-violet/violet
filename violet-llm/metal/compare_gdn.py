"""Compare fixed MTP-2 servers in ABBA order. Never store prompts or reply text."""
import argparse
import csv
import json
from pathlib import Path
import signal
import sys
import time

from summarize_mtp_single import aggregate


def measure(folder, binaries):
    import bench_mtp_single as bench
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    tests = bench.workloads()
    prompts = [
        ('ko2', 'Python에서 제너레이터가 어떻게 동작하는지 입문자에게 예제 두 개와 함께 1500자 이상으로 설명해줘.'),
        ('code2', 'Write a complete TypeScript implementation of an immutable binary search tree including insert, delete, traversal, tests, and time complexity comments. Start with the code.'),
        ('story2', '깊은 밤 불이 켜진 도서관과 사라진 책을 소재로 자연스러운 대화와 반전이 있는 한국어 추리소설을 1800자 이상 써줘.'),
    ]
    for name, text in prompts:
        tests.append((name, dict(messages=[dict(role='user', content=text)], max_tokens=192, ignore_eos=True)))
    for name, rows, prompt in bench.cases()[2:4]:
        tests.append((name, bench.make_request(rows, prompt, 'korean')))
    if len(tests) != 10 or any(not binary.is_file() for binary in binaries.values()):
        raise ValueError('Expected both executables and ten inputs')
    folder.mkdir()
    for version in binaries:
        (folder / version).mkdir()
    for order, versions in [(1, ('original', 'final')), (2, ('final', 'original'))]:
        for version in versions:
            bench.BINARY = binaries[version].resolve()
            bench.bench(folder / version, order, 2, tests if order == 1 else tests[::-1], strict_guard=True)
            if (version, order) != ('original', 2):
                time.sleep(4)


def read(folder, order):
    file = folder / str(order)
    run = json.loads(file.with_suffix('.json').read_text())
    if run.get('guard') or run['exit_code'] or run['swapouts'] or run['mtp'] != 2:
        raise ValueError(f'Interrupted or invalid trial {file}')
    warmup, *rows = [json.loads(line) for line in file.with_suffix('.jsonl').read_text().splitlines()]
    if warmup['case'] != 'warmup' or warmup['predicted_n'] != 80 or len(rows) != 10:
        raise ValueError(f'Incomplete trial {file}')
    for r in rows:
        if (r['order'] != order or r['mtp'] != 2 or r['cache_n'] or not r['draft_n']
                or r['predicted_ms'] <= 0 or r['draft_n_accepted'] > r['draft_n']):
            raise ValueError(f'Invalid measurements {file}')
        if r['case'].startswith('first'):
            if r['finish'] != 'stop' or not r['label_hash']:
                raise ValueError(f'Incomplete labels {file}')
        elif r['predicted_n'] != 192:
            raise ValueError(f'Wrong length {file}')
    return rows


def compare(folder):
    runs = {v: [] for v in ('original', 'final')}
    reference = None
    for order in (1, 2):
        versions = {v: read(folder / v, order) for v in runs}
        fields = ('case','input_hash','output_hash','label_hash','finish','prompt_n','predicted_n')
        for v, rows in versions.items():
            normalized = rows if order == 1 else rows[::-1]
            signature = [tuple(r.get(k) for k in fields) for r in normalized]
            if len(set(r['case'] for r in rows)) != 10 or (reference is not None and signature != reference):
                raise ValueError(f'Input, order or output mismatch in {v} run {order}')
            reference = signature
            runs[v].extend(rows)
        for a,b in zip(*versions.values()):
            for key in ('draft_n','draft_n_accepted'):
                if a[key] != b[key]:
                    print(order, a['case'], key, a[key], b[key], file=sys.stderr)
    groups = {'all': lambda r: True, 'ocr': lambda r: 'label_hash' in r,
              'code': lambda r: r['case'].startswith('code'),
              'story': lambda r: r['case'] in ('ko', 'story2'),
              'explain': lambda r: r['case'] in ('ko2', 'explain')}
    for name, include in groups.items():
        before, after = [[r for r in rows if include(r)] for rows in runs.values()]
        a,b = aggregate(before),aggregate(after)
        yield dict(group=name, pairs=len(before), tokens=a['tokens'],
                   faster=sum(y['predicted_ms'] < x['predicted_ms'] for x,y in zip(before,after)),
                   before_tps=a['decode_tps'], after_tps=b['decode_tps'],
                   decode_gain_pct=100*(b['decode_tps']/a['decode_tps']-1),
                   before_ttft=a['ttft_ms'], after_ttft=b['ttft_ms'],
                   before_ms=a['elapsed_ms'], after_ms=b['elapsed_ms'],
                   wall_saving_pct=100*(1-b['elapsed_ms']/a['elapsed_ms']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder', type=Path)
    parser.add_argument('--measure', type=Path, nargs=2, metavar=('ORIGINAL','FINAL'))
    args = parser.parse_args()
    if args.measure:
        measure(args.folder, dict(zip(('original','final'), args.measure)))
    rows = list(compare(args.folder))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]), lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
