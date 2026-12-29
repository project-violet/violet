"""Local, uncached OCR format comparison. Never writes production cache or raw words."""
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
import argparse
import csv
import json
import random
import time
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, Request

from classify import CATEGORIES, OUT, PROMPT, SCHEMA
from refine import STRICT

LETTERS = list('ABCDEFGH')
INDEXES = {'type':'array', 'items':{'type':'integer'}}
ARRAY = {'type':'array', 'items':INDEXES, 'minItems':8, 'maxItems':8}
FORMATS = ('korean','letters','wrapped','array')


def make_request(batch, prompt, fmt):
    if fmt == 'korean':
        schema = SCHEMA
    elif fmt == 'letters':
        schema = {'type':'object', 'required':LETTERS, 'additionalProperties':False,
                  'properties':{k:INDEXES for k in LETTERS}}
        prompt += '\n출력 키와 범주 매핑은 다음과 같다. ' + ', '.join(k+'='+c for k,c in zip(LETTERS,CATEGORIES))
    elif fmt in ('wrapped','array'):
        schema = ARRAY
        if fmt == 'wrapped':
            schema = {'type':'object', 'properties':{'a':ARRAY}, 'required':['a'], 'additionalProperties':False}
        prompt += '\n' + ('a 값은 ' if fmt=='wrapped' else '출력은 ') + '다음 순서대로 정확히 8개의 번호 목록을 모은 배열이다. ' + ', '.join(CATEGORIES) + '. 순서를 지키고 빈 목록도 생략하지 마라.'
    else:
        raise ValueError(fmt)
    msg = '\n'.join(f"{i} {r['term']}" for i,r in enumerate(batch,1))
    return dict(messages=[dict(role='system',content=prompt), dict(role='user',content=msg)],
                temperature=0, max_tokens=900, chat_template_kwargs={'enable_thinking':False},
                response_format={'type':'json_schema','json_schema':{'name':'tags','schema':schema}})


def resolve(answer, fmt, length):
    if fmt not in FORMATS:
        raise ValueError(fmt)
    if fmt == 'wrapped':
        if not isinstance(answer, dict) or set(answer) != {'a'}:
            raise ValueError('wrapper')
        answer = answer['a']
    if fmt in ('letters','korean'):
        keys = LETTERS if fmt=='letters' else CATEGORIES
        if not isinstance(answer,dict) or set(answer)!=set(keys):
            raise ValueError('keys')
        answer = [answer[c] for c in keys]
    if not isinstance(answer,list) or len(answer) != len(CATEGORIES):
        raise ValueError('length')
    seen = [set() for _ in range(length)]
    bad = dup = 0
    for cat,nums in enumerate(answer,1):
        if not isinstance(nums,list):
            raise ValueError('list')
        for n in nums:
            if type(n) is not int or not 1<=n<=length:
                bad += 1
                continue
            if seen[n-1]:
                dup += 1
            seen[n-1].add(cat)
    return [next(iter(s)) if len(s)==1 else 0 for s in seen], bad, dup, sum(len(s)>1 for s in seen)


def cases():
    with (OUT/'ranked.tsv').open() as f:
        ranked = list(islice(csv.DictReader(f, delimiter='\t'), 20000))
    with (OUT/'100k'/'selected.csv').open(encoding='utf-8-sig') as f:
        selected = list(csv.DictReader(f))
    first, second = [], []
    for i in range(4):
        part = ranked[i*5000:(i+1)*5000]
        words = {r['term'] for r in part}
        chosen = [r for r in selected if r['term'] in words]
        random.Random(27).shuffle(chosen)
        for n in (5, 41):
            first.append((f'first-{i}-{n}', part[n*80:(n+1)*80], PROMPT))
        second.append((f'strict-{i}', chosen[96:144], STRICT))
    if [len(rows) for _, rows, _ in first+second] != [80]*8 + [48]*4:
        raise ValueError('Incomplete first or strict candidate batches')
    return first+second


def query(endpoint, case, fmt):
    name,rows,prompt = case
    payload=make_request(rows,prompt,fmt)
    payload.update(cache_prompt=False,seed=27)
    url=f'http://127.0.0.1:{endpoint}/v1/chat/completions'
    body=json.dumps(payload).encode()
    result=dict(case=name,fmt=fmt,n=len(rows))
    for attempt in range(2):
        try:
            req=Request(url, body, {'Content-Type':'application/json'})
            with build_opener(ProxyHandler({})).open(req,timeout=35) as r:
                response=json.load(r)
            choice=response['choices'][0]
            if choice['finish_reason'] != 'stop':
                raise ValueError('incomplete')
            answer=json.loads(choice['message']['content'])
            labels,bad,dup,conflicts=resolve(answer,fmt,len(rows))
            timing=response.get('timings',{})
            result.update(labels=labels, bad=bad, dup=dup, conflicts=conflicts,
                          tokens=response['usage']['completion_tokens'],
                          prompt=response['usage']['prompt_tokens'],
                          draft=timing.get('draft_n',0), accepted=timing.get('draft_n_accepted',0),
                          predicted_ms=timing.get('predicted_ms'), prompt_ms=timing.get('prompt_ms'),
                          retries=attempt)
            return result
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if attempt:
                return dict(result, retries=1, error=type(exc).__name__)
    raise AssertionError()


def run(port, mode, path, formats, groups=3):
    corpus=cases()
    with path.open('x') as f, ThreadPoolExecutor(4) as pool:
        def wave(cases,fmt,tag):
            start=time.monotonic()
            data=list(pool.map(lambda c:query(port,c,fmt), cases))
            duration=time.monotonic()-start
            if tag!='warmup':
                f.write(json.dumps(dict(mode=mode,tag=tag,fmt=fmt,seconds=duration,rows=data))+'\n')
                f.flush()
            print(mode,tag,fmt,round(duration,2),'s',
                  'tokens',sum(r.get('tokens',0) for r in data),
                  'errors',sum('error' in r for r in data),
                  'accepted/drafted',sum(r.get('accepted',0) for r in data),sum(r.get('draft',0) for r in data),flush=True)
            if all('error' in r for r in data) and fmt=='korean':
                raise RuntimeError('Korean baseline failed')
        wave([(n,r[:12],p) for n,r,p in corpus[:4]],'korean','warmup')
        for group in range(groups):
            order=formats[group%len(formats):]+formats[:group%len(formats)]
            for fmt in order:
                wave(corpus[4*group:4*group+4],fmt,str(group))


if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('--port',type=int,required=True)
    arg.add_argument('--mode',choices=['off','mtp1','mtp2'],required=True)
    arg.add_argument('--groups',choices=[1,2,3],type=int,default=3)
    arg.add_argument('--out',type=Path,required=True)
    arg.add_argument('--formats',nargs='+',choices=FORMATS,default=list(FORMATS))
    a=arg.parse_args()
    run(a.port,a.mode,a.out,a.formats,a.groups)
