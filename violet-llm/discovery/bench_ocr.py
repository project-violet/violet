"""Measure local OCR classification with bounded memory. Keep only numeric IDs and timings."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import csv
from itertools import islice
import hashlib
import json
from pathlib import Path
import random
import signal
import sys
import time
from urllib.request import Request

from bench_formats import cases, resolve
from classify import CATEGORIES, request_data, OUT
from ocr_runtime import ROOT, OPENER, server

DEST = ROOT / 'outputs/ocr-throughput'


def compact_grammar():
    literal = lambda s: json.dumps(s, ensure_ascii=False)
    parts = [literal(('{' if i == 0 else ',') + literal(c) + ':') + ' ids'
             for i, c in enumerate(CATEGORIES)]
    return ('root ::= ' + ' '.join(parts) + ' "}"\n'
            'ids ::= "[" (num ("," num)*)? "]"\n'
            'num ::= "0" | [1-9] [0-9]*\n')


def holdout():
    # Four unused first-pass batches in the original rank range and four beyond it.
    from classify import PROMPT
    from refine import STRICT
    with (OUT/'ranked.tsv').open() as f:
        words=list(islice(csv.DictReader(f,delimiter='\t'),100000))
    offsets=(1520, 6360, 11520, 16440, 25800, 45800, 70800, 95800)
    first=[(f'holdout-{n}', words[n:n+80], PROMPT) for n in offsets]
    with (OUT/'100k/selected.csv').open(encoding='utf-8-sig') as f:
        chosen=list(csv.DictReader(f))
    old={r['term'] for _, rows, _ in cases()+first for r in rows}
    pool=[r for r in chosen if r['term'] not in old]
    random.Random(531).shuffle(pool)
    strict=[(f'review-{i}',pool[i*48:(i+1)*48],STRICT) for i in range(4)]
    if len(words)!=100000 or len(pool)<192:
        raise ValueError('Missing ranked or review inputs')
    return first+strict


def query(url, case, compact, cache, sorted_keys):
    key, rows, prompt = case
    q = request_data(rows, prompt)
    fingerprint = hashlib.sha256(json.dumps(q['messages'], sort_keys=True).encode()).hexdigest()
    if compact:
        q.pop('response_format')
        q['grammar'] = compact_grammar()
    q.update(seed=27, cache_prompt=cache)
    req = Request(url + '/v1/chat/completions', json.dumps(q,sort_keys=sorted_keys).encode(), {'Content-Type':'application/json'})
    start = time.monotonic()
    with OPENER.open(req,timeout=38) as r:
        answer = json.load(r)
    elapsed = time.monotonic()-start
    choice = answer['choices'][0]
    if choice['finish_reason'] != 'stop':
        raise RuntimeError('incomplete generation')
    content = choice['message']['content']
    parsed = json.loads(content)
    labels,bad,dup,conflicts = resolve(parsed, 'korean', len(rows))
    t = answer['timings']
    if compact and content != json.dumps(parsed,ensure_ascii=False,separators=(',',':')):
        raise ValueError('grammar not applied')
    return dict(case=key, fmt='korean', n=len(rows), input_hash=fingerprint, labels=labels,
                output_hash=hashlib.sha256(content.encode()).hexdigest(), bad=bad, dup=dup,
                conflicts=conflicts, tokens=t['predicted_n'], prompt=t['prompt_n'], cache=t['cache_n'],
                draft=t.get('draft_n',0), accepted=t.get('draft_n_accepted',0), elapsed=elapsed,
                predicted_ms=t['predicted_ms'], prompt_ms=t['prompt_ms'])


def run(args):
    corpus = holdout() if args.holdout else cases()
    if args.pilot:
        corpus = corpus[:4]
    if args.reverse:
        corpus.reverse()
    dest = args.out / args.name
    slots = args.slots
    record = dict(checkpoints=args.checkpoints if args.cache else None, slots=slots, mtp=args.mtp,
                  cache=args.cache, compact=args.compact, ubatch=args.ubatch, guided=args.guided,
                  reverse=args.reverse, sorted_keys=args.sorted_keys, holdout=args.holdout,
                  literals=args.literals)

    def measure(url):
        def send(case):
            return query(url, case, args.compact, args.cache, args.sorted_keys)
        with ThreadPoolExecutor(slots) as pool:
            _, rows, prompt = cases()[0]
            list(pool.map(send, [('warmup', rows[:12], prompt)]*slots))
            start = time.monotonic()
            results = list(pool.map(send, corpus))
            seconds = time.monotonic()-start
        if not all(bool(r['draft']) == bool(args.mtp) and (args.cache or r['cache'] == 0) for r in results):
            raise ValueError('Incorrect MTP or cache settings')
        record.update(rows=results, seconds=seconds)
        return results, seconds

    dest.mkdir(parents=True)
    try:
        with (dest/'server.log').open('x') as log, server(record, log, seconds_limit=42) as url:
            results, seconds = measure(url)
    finally:
        (dest/'metrics.json').write_text(json.dumps(record,indent=2)+'\n')
    tokens=sum(r['tokens'] for r in results)
    print(args.name,round(seconds,3),'s',round(sum(r['n'] for r in results)/seconds,2),'candidates/s',
          sum(sum(n>0 for n in r['labels']) for r in results),'selected',tokens,'tokens',
          round(1000*(tokens-len(results))/sum(r['predicted_ms'] for r in results),2),'t/s per request',
          sum(r['cache'] for r in results),'cached',round(record['min_free'],1),'GiB min',flush=True)


if __name__=='__main__':
    signal.signal(signal.SIGTERM, lambda *_:sys.exit(143))
    parser=argparse.ArgumentParser()
    parser.add_argument('name')
    parser.add_argument('--out', type=Path, default=DEST)
    parser.add_argument('--checkpoints',type=int,choices=[2,3,4,6],default=4)
    parser.add_argument('--slots',type=int,choices=[1,2,4,8],default=1)
    parser.add_argument('--mtp',type=int,choices=range(0,9),default=2)
    parser.add_argument('--ubatch',type=int,choices=[128,256,512,1024],default=256)
    for flag in ['compact','cache','guided','literals','reverse','sorted-keys','holdout','pilot']:
        parser.add_argument('--'+flag, action='store_true')
    run(parser.parse_args())
