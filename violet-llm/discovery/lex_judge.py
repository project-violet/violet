"""Matched local classification and independent spelling / relation checks."""
import hashlib,json,time,signal,sys,random
from lex_prepare import ROOT,SEED,read,save,compact,dictionaries
from lex_runtime import mapped_server,MODEL,PROFILE,CACHE
from ocr_runtime import memory

CLASSIFY="""한국어 만화 검색 사전을 만든다. 입력은 번호와 OCR 문자열이다. 각 번호에 독립적으로 네 코드 중 하나를 답하라.
T 그대로 검색어로 쓸 만한 구체적인 관계·직업·역할·장소·장르·물건·복장·사건·행동·설정·외형을 가리키는 독립 명사 또는 명사구. 드문 단어나 긴 복합어도 가능하다.
V 표기가 잘못된 단어로 오타, 오독, 받침 유실 가능성이 높다.
F 앞뒤 문장이 붙거나 잘린 조각, 조사·활용형, 같은 말 반복. 부분만 의미가 있어도 전체가 어색하면 F.
U 단순 호칭, 인명·작품명, 일반어, 대명사, 감탄, 광고, 불확실한 표현.
단어 일부가 사전에 있을 것 같다는 이유로 전체를 T로 선택하지 않는다. 제시된 모든 번호에 코드 한 개씩만 답하라."""
PAIR="""한국어 검색 사전의 표현 쌍을 하나씩 독립적으로 검토하라. 두 단어 전체를 비교한다.
V 오타, 오독, 외래어 표기 차이 또는 받침 손실로 표기만 다르다. 우연히 비슷한 다른 단어라면 금지.
S 동의어·약어라서 양방향으로 바꿔도 검색 의미가 같다.
R 상위·하위, 연관, 주체나 조건 차이, 반대말 등 서로 관련되지만 독립적으로 찾아야 한다.
D 다른 뜻, 잘린 말, 조사·활용 차이, 관계 불명, 판단할 근거가 없다.
기본값은 D. 더 긴 말에 짧은 말이 들어가는 것만으로 S 또는 V를 고르지 않는다."""
def body(prompt,choices,batch):
    props={str(i):dict(type='string',enum=list(choices)) for i in range(len(batch))}
    schema=dict(type='object',properties=props,required=list(props),additionalProperties=False)
    data='\n'.join(f'{i} '+(' ↔ '.join(t) if isinstance(t,list) else t) for i,t in enumerate(batch))
    return dict(messages=[dict(role='system',content=prompt),dict(role='user',content=data)],
                temperature=0,seed=27,max_tokens=384,cache_prompt=True,chat_template_kwargs={'enable_thinking':False},
                response_format={'type':'json_schema','json_schema':{'name':'labels','schema':schema}})
def classify(post,stage,items):
    prompt,choices=(CLASSIFY,'TVFU') if stage=='labels' else (PAIR,'VSRD')
    out=[]
    for j in range(0,len(items),24):
        batch=items[j:j+24]
        req=body(prompt,choices,batch)
        sig=hashlib.sha256(compact([req,MODEL,PROFILE]).encode()).hexdigest()
        file=CACHE+'/'+sig+'.json'
        if not (ROOT/file).exists():
            if not post:raise ValueError('Incomplete inference cache')
            start=time.monotonic()
            r=post('/v1/chat/completions',req)
            ch=r['choices'][0]
            if ch['finish_reason']!='stop':raise ValueError(ch['finish_reason'])
            obj=json.loads(ch['message']['content'])
            assert set(obj)==set(map(str,range(len(batch)))) and all(v in list(choices) for v in obj.values())
            save(file,dict(values=[obj[str(i)] for i in range(len(batch))],model=MODEL,
                           seconds=round(time.monotonic()-start,3),usage=r['usage']))
        rec=read(ROOT/file)
        assert len(batch)==len(rec['values'])
        out.extend(rec['values'])
        if j%120==0:print(stage,j,len(items),rec['seconds'],memory(),flush=True)
    return out

def make_pairs(pred):
    corpus=read(ROOT/'corpus.json')
    neighbors=read(ROOT/'neighbors.json')
    forms,normal,links=dictionaries()
    checks=read(ROOT/'checks.json')
    pairs={}
    def offer(a,b,key):
        if a==b:return
        pair=tuple(sorted([a,b]))
        pairs.setdefault(pair,[]).append([a,b,key])
    for t,y in pred.items():
        r=corpus[t]
        # Spelling candidates use single-jamo neighbors, including rejected words.
        for v in r['near'][:3]:offer(t,v,'jamo')
        if y not in ('T','V'):continue
        for v,_ in neighbors[t]:
            if v in normal or t in v or v in t:continue
            offer(t,v,'vector')
            break
    for name in ['fixes','syn']:
        for t,v in checks[name].items():offer(t,v,name)
    for t,v in checks['distinct']:offer(t,v,'distinct')
    items=[dict(pair=list(k),links=v) for k,v in sorted(pairs.items())]
    random.Random(SEED+1).shuffle(items)
    return items

def run(post):
    terms=[t for t,_ in read(ROOT/'tags.json')]
    labels=dict(zip(terms,classify(post,'labels',terms)))
    save('pred.json',labels)
    pairs=make_pairs(labels)
    result=classify(post,'pairs',[r['pair'] for r in pairs])
    for r,y in zip(pairs,result):r['pred']=y
    save('pairs.json',pairs)
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    (ROOT/CACHE).mkdir(exist_ok=True)
    try:run(None)
    except ValueError as e:
        if str(e)!='Incomplete inference cache':raise
    else:sys.exit(0)
    print('Starting local Qwen4 35B',memory(),flush=True)
    with mapped_server(ROOT) as post:run(post)
    print('released',memory(),flush=True)
