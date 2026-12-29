"""Re-score every matched dictionary term on the exact previously tagged cohort."""
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
import re
import signal
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request

from ocr_runtime import OPENER, fast_settings, server
from tag_works import MODEL_KEY, TARGET, payload, parse_tags, resolve
from work_candidates import DEST as OLD, SAMPLE, TURBO_DEST, propose, vocabulary, works
from work_report import check, save

DEST = OLD.parent/'works-1000-full'
PLANS = DEST/'plans.jsonl'
CACHE = DEST/'decisions'


def load_rows(path):
    with path.open() as f:
        for line in f:
            yield json.loads(line)


def cohort():
    rows = list(load_rows(OLD/'works.jsonl'))
    ids = [r['work_id'] for r in rows]
    check(len(ids)==len(set(ids))==TARGET, 'Wrong baseline size')
    check(json.loads((OLD/'by-work.json').read_text()) ==
          {str(r['work_id']):[c['term'] for c in r['tags']] for r in rows}, 'Wrong baseline lookup')
    return dict(zip(ids, rows))


def build():
    DEST.mkdir(exist_ok=True)
    baseline = cohort()
    previous = (p for p in load_rows(OLD/'plans.jsonl') if p['work_id'] in baseline)
    terms = vocabulary(TURBO_DEST/'shortlist.csv')
    count = int(re.search(r'\bworks=(\d+)', (SAMPLE.parent/'sample.log').read_text())[1])
    sizes, ids = [], []
    tmp = PLANS.with_suffix('.partial')
    with tmp.open('w') as out:
        for key, lines in works():
            if key not in baseline:
                continue
            old = next(previous)
            p = propose(key,lines,terms,count,limit=None)
            n = len(old['candidates'])
            check(dict(p,candidates=p['candidates'][:n])==old and n==baseline[key]['proposed'],
                  'Baseline candidates, order or evidence changed')
            check(len(p['candidates'])==len({c['term'] for c in p['candidates']})
                  ==p['matched']==baseline[key]['matched'], 'Missing candidates')
            ids.append(key)
            sizes.append(p['matched'])
            out.write(json.dumps(p,ensure_ascii=False,separators=(',',':'))+'\n')
    check(ids==list(baseline) and next(previous,None) is None, 'Cohort changed')
    tmp.replace(PLANS)
    print('works',len(ids),'dictionary',len(terms),'old',sum(r['proposed'] for r in baseline.values()),
          'candidates',sum(sizes),'max',max(sizes),'previously capped',sum(n>16 for n in sizes))


if __name__ == '__main__':
    build()


def ranges(plan):
    """Balance requests by text size. Fall back to smaller slices on context errors."""
    body,_ = payload(plan,uncapped=True)
    lengths = [len(line)+1 for line in json.loads(body)['messages'][1]['content'].split('\n')]
    check(len(lengths)==len(plan['candidates']), 'Unexpected newline in candidate')
    total = sum(lengths)
    groups = (total+1359)//1360
    size = start = 0
    for i,n in enumerate(lengths):
        if groups>1 and size and size+n/2>total/groups:
            yield start,i
            start = i
            groups -= 1
            total -= size
            size = 0
        size += n
    yield start,len(lengths)


def predict(url, body):
    req = Request(url+'/v1/chat/completions',body,{'Content-Type':'application/json'})
    start = time.monotonic()
    try:
        with OPENER.open(req,timeout=120) as response:
            answer = json.load(response)
    except HTTPError as e:
        if e.code in (400,413) and b'context' in e.read().lower():
            return dict(split='context')
        raise
    choice = answer['choices'][0]
    if choice['finish_reason']!='stop' or answer.get('truncated'):
        return dict(split='length')
    ids = parse_tags(json.loads(choice['message']['content']),uncapped=True)
    t = answer['timings']
    return dict(tags=ids,prompt=t['prompt_n'],cached=t['cache_n'],tokens=t['predicted_n'],
                elapsed=round(time.monotonic()-start,4))


def batch(plan,first,end,request,stats,folder):
    part = plan['candidates'][first:end]
    body,options = payload({'candidates':part},uncapped=True)
    if len(part)==1:
        # One term can be absent or have one of its proposed senses. A stray number
        # cannot be resolved by splitting a single candidate any further.
        req = json.loads(body)
        schema = req['response_format']['json_schema']['schema']
        schema['properties']['tags'] = {'enum':[[]]+[[n] for n in options]}
        body = json.dumps(req,ensure_ascii=False).encode('utf-8')
    digest = sha256(MODEL_KEY.encode()+b'\0'+body).hexdigest()
    key = dict(work_id=plan['work_id'],first=first,end=end,digest=digest)
    path = folder/f"{plan['work_id']}-{first}-{end}-{digest}.json"
    if path.exists():
        row = json.loads(path.read_text())
        check(all(row[k]==v for k,v in key.items()), 'Invalid cached decision')
        stats['cached_requests'] += 1
    else:
        check(request is not None, 'Missing decision '+path.name)
        row = dict(key,**request(body))
        if 'tags' in row:
            ids = parse_tags({'tags':row['tags']},uncapped=True)
            if any(n not in options for n in ids):
                row = dict(key,split='invalid option')
            elif len({options[n][0] for n in ids})<len(ids):
                row = dict(key,split='repeated option')
        check('split' not in row or len(part)>1, 'Cannot score singleton '+path.name)
        save(path,json.dumps(row)+'\n')
    if 'split' in row:
        stats['splits'] += 1
        check(len(part)>1, 'Bad split')
        mid = (first+end)//2
        yield from batch(plan,first,mid,request,stats,folder)
        yield from batch(plan,mid,end,request,stats,folder)
    else:
        ids = parse_tags({'tags':row['tags']},uncapped=True)
        check(all(n in options for n in ids), 'Option outside request')
        stats.update({k:row[k] for k in ('elapsed','prompt','cached','tokens')})
        stats.update(requests=1,candidates=len(part))
        yield first,end,options,ids


def score(plan,request,stats,folder=CACHE):
    """Map local category options to the original candidate, then dedupe across slices."""
    check(plan['matched']==len(plan['candidates'])>0, 'Incomplete proposal')
    selected = []
    offset = cursor = parts = 0
    _,global_options = payload(plan,uncapped=True)
    for lo,hi in ranges(plan):
        for i,j,options,ids in batch(plan,lo,hi,request,stats,folder):
            check(cursor==i<j,'Gap or overlap in batches')
            for n,(idx,cat) in options.items():
                check(global_options[offset+n]==(i+idx,cat),'Category option shifted')
            selected.extend(offset+n for n in ids)
            offset += len(options)
            parts += 1
            cursor = j
    check(cursor==plan['matched'] and offset==len(global_options),'Incomplete work')
    tags,ignored = resolve(plan,global_options,selected)
    return dict(work_id=plan['work_id'],pages=plan['pages'],lines=plan['lines'],matched=cursor,
                proposed=cursor,tags=tags,ignored=ignored,batches=parts,selected_options=selected)


def process(stats):
    CACHE.mkdir(exist_ok=True)
    stats.update(fast_settings('turbo'))
    tally = Counter()
    baseline = cohort()
    url = None
    with ExitStack() as stack:
        original = signal.signal(signal.SIGTERM,lambda *_: sys.exit(143))
        stack.callback(signal.signal,signal.SIGTERM,original)
        log = stack.enter_context((DEST/'server.log').open('a'))
        def request(body):
            nonlocal url
            if url is None:
                url = stack.enter_context(server(stats,log,literal_keys=('tags',)))
            for attempt in range(3):
                if 'guard' in stats:
                    raise RuntimeError('Inference interrupted')
                try:
                    return predict(url,body)
                except (OSError,ValueError,KeyError):
                    if attempt==2 or 'guard' in stats:
                        raise
                    time.sleep(1)
        for n,(key,p) in enumerate(zip(baseline,load_rows(PLANS)),1):
            check(p['work_id']==key and p['matched']==baseline[key]['matched'],'Cohort mismatch')
            result = score(p,request,tally)
            count = len(result['tags'])
            tally.update(works=1,tags=count,over8=int(count>8))
            if n%20==0 or n in (1,5,10,TARGET):
                print(time.strftime('%H:%M:%S'),'works',n,'candidates',tally['candidates'],
                      'tags',tally['tags'],'over8',tally['over8'],'batches',tally['requests'],
                      'splits',tally['splits'],'reused',tally['cached_requests'],flush=True)
    check(tally['works']==TARGET and tally['candidates']==sum(r['matched'] for r in baseline.values()),
          'Run incomplete')
    print('All candidates processed',dict(tally),flush=True)
