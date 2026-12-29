"""Extend the ranked discovery run in 5,000-term blocks with resumable requests."""
import argparse
import csv
from contextlib import nullcontext
import itertools
import random
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from classify import OUT, PROMPT, classify
from refine import STRICT

DEST = OUT / '100k'
FAST_DEST = OUT / '100k-fast'
REUSE_DEST = OUT / '100k-reuse'
TURBO_DEST = OUT / '100k-turbo'
BLOCK = 5000
LIMIT = 100000
FIELDS = ['category', 'term', 'works', 'hits', 'repeated_works', 'score']
REVIEW = ['review', 'second_category']


def save(name, rows, fields, dest=DEST):
    path = dest / name
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8-sig') as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    tmp.replace(path)


def run_batch(batch, prompt, local=None):
    for attempt in range(3):
        try:
            return classify(batch, prompt, local=local)
        except (OSError, RuntimeError, ValueError, KeyError) as exc:
            if local is not None and local.stopped():
                raise
            print('retry', len(batch), str(exc)[:120], flush=True)
            if attempt < 2:
                time.sleep(2 ** attempt)
            elif len(batch) >= 8 and not isinstance(exc, OSError):
                mid = len(batch) // 2
                return run_batch(batch[:mid], prompt, local) + run_batch(batch[mid:], prompt, local)
            else:
                raise


def stage(pool, rows, width, prompt, label, local=None):
    result = []
    batches = [rows[i:i+width] for i in range(0, len(rows), width)]
    if local is not None:
        groups = (run_batch(batch, prompt, local) for batch in batches)
    else:
        groups = pool.map(run_batch, batches, itertools.repeat(prompt))
    for n, group in enumerate(groups, 1):
        result.extend(group)
        if n % 16 == 0 or n == len(batches):
            print(time.strftime('%H:%M:%S'), label, min(len(rows), n*width),
                  '/', len(rows), 'selected', len(result), flush=True)
    return result


def parse_mode(description):
    parser = argparse.ArgumentParser(description=description)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--turbo', dest='mode', action='store_const', const='turbo',
                       help='Local MTP with schema key proposals and isolated 100k-turbo results.')
    group.add_argument('--fast', dest='mode', action='store_const', const='fast',
                       help='Local MTP 4 with prompt reuse and isolated 100k-fast results.')
    group.add_argument('--reuse', dest='mode', action='store_const', const='reuse',
                       help='Local MTP 2 with prompt reuse and isolated 100k-reuse results.')
    return parser.parse_args().mode


def destination(mode):
    return {None: DEST, 'fast': FAST_DEST, 'reuse': REUSE_DEST, 'turbo': TURBO_DEST}[mode]


def main(local=None):
    dest = destination(local.mode if local else None)
    dest.mkdir(exist_ok=True)
    (OUT / 'cache').mkdir(exist_ok=True)
    with (OUT / 'ranked.tsv').open() as f:
        ranked = list(itertools.islice(csv.DictReader(f, delimiter='\t'), LIMIT))
    assert len(set(r['term'] for r in ranked)) == LIMIT
    first, final = [], []
    with (nullcontext() if local else ThreadPoolExecutor(16)) as pool:
        for offset in range(0, LIMIT, BLOCK):
            block = ranked[offset:offset+BLOCK]
            chosen = stage(pool, block, 80, PROMPT, f'{offset} first', local)
            first.extend(chosen)
            save('selected.csv', first, FIELDS, dest)
            shuffled = chosen.copy()
            random.Random(27).shuffle(shuffled)
            checked = stage(pool, shuffled, 48, STRICT, f'{offset} second', local)
            second = {r['term']:r['category'] for r in checked}
            for r in chosen:
                cat = second.get(r['term'], '')
                status = '보류' if not cat else '일치' if cat == r['category'] else '분류 차이'
                final.append(dict(r, review=status, second_category=cat))
            save('tags.csv', final, FIELDS + REVIEW, dest)
            subprocess.run([sys.executable, Path(__file__).with_name('browse.py'), dest], check=True)
            print('completed', offset+len(block), len(final),
                  sum(bool(r['second_category']) for r in final), flush=True)


if __name__ == '__main__':
    mode = parse_mode(__doc__)
    if mode:
        from ocr_runtime import local_classifier
        with local_classifier(mode) as local:
            main(local)
    else:
        main()
