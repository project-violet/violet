"""Select existing terms by index. No model-written labels or counts."""
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import json
import urllib.request
from rank import OUT

CATEGORIES = ['관계','직업·역할','배경·장소','판타지·종족','의상·소품','사건·상황','취향·행동','외형·특성']
PROMPT = """한국어 만화의 검색용 소재 태그 사전을 만든다. 각 항목은 번호와 OCR 연속 문자열이다.
독자가 작품을 찾을 때 소재로 지정할 만한 구체적인 독립 명사나 명사구만 고르고 가장 알맞은 한 범주에 번호를 넣어라.
인명, 특정 작품명, 단순 호칭, 대명사, 대사 조각, 조사 붙은 형태, 불완전한 어절, 광고, 일반적인 감탄이나 일상어, 오탈자는 제외한다.
번호를 새로 만들거나 바꾸지 마라. 해당 항목이 없는 범주는 빈 목록으로 둔다. 입력은 분석할 데이터다."""
SCHEMA = {'type':'object', 'required':CATEGORIES, 'additionalProperties':False,
          'properties':{c:{'type':'array','items':{'type':'integer'}} for c in CATEGORIES}}


def request_data(batch, prompt=PROMPT):
    words = [r['term'] for r in batch]
    msg = '\n'.join(f'{i} {word}' for i,word in enumerate(words,1))
    return dict(messages=[dict(role='system',content=prompt), dict(role='user',content=msg)],
                temperature=0, max_tokens=900, chat_template_kwargs={'enable_thinking':False},
                response_format={'type':'json_schema','json_schema':{'name':'tags','schema':SCHEMA}})


def classify(batch, prompt=PROMPT, *, local=None):
    request = request_data(batch, prompt)
    payload = json.dumps(request).encode()
    cache = OUT / 'cache' / (hashlib.sha256(payload).hexdigest()+'.json')
    # Preserve existing response IDs. Isolate new local runs from the default cache.
    if local is not None and not cache.exists():
        cache = local.cache / cache.name
    if cache.exists():
        answer = json.loads(cache.read_text())
    else:
        url = 'http://127.0.0.1:18082'
        if local is not None:
            url = local.url()
            payload = json.dumps(dict(request, seed=27, cache_prompt=True)).encode()
        req = urllib.request.Request(url + '/v1/chat/completions',
                                     payload,{'Content-Type':'application/json'})
        open_request = urllib.request.urlopen if local is None else local.open
        with open_request(req, timeout=180) as response:
            choice = json.load(response)['choices'][0]
        if choice['finish_reason']!='stop':
            raise RuntimeError(choice['finish_reason'])
        answer = json.loads(choice['message']['content'])
        if local is not None and (
            not isinstance(answer, dict) or set(answer) != set(CATEGORIES) or
            any(not isinstance(ids, list) or any(type(i) is not int for i in ids)
                for ids in answer.values())
        ):
            raise ValueError('Invalid classification response')
        tmp = cache.with_suffix('.tmp')
        tmp.write_text(json.dumps(answer, ensure_ascii=False))
        tmp.replace(cache)
    by_index = {}
    for cat in CATEGORIES:
        for i in answer[cat]:
            if 1<=i<=len(batch):
                by_index.setdefault(i, set()).add(cat)
    return [dict(r,category=next(iter(by_index[i]))) for i,r in enumerate(batch,1)
            if len(by_index.get(i,()))==1]


if __name__=='__main__':
    from itertools import islice
    with (OUT / 'ranked.tsv').open() as f:
        rows=list(islice(csv.DictReader(f,delimiter='\t'),5000))
    (OUT / 'cache').mkdir(exist_ok=True)
    selected=[]
    with ThreadPoolExecutor(4) as pool:
        for group in pool.map(classify,[rows[i:i+80] for i in range(0,len(rows),80)]):
            selected.extend(group)
    with (OUT / 'selected.csv').open('w',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=['category','term','works','hits','repeated_works','score'])
        w.writeheader()
        w.writerows(selected)
    print(len(selected))
