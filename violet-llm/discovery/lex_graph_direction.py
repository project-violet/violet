"""Follow-up to the frozen seven-way comparison. Test each implication separately."""
from contextlib import ExitStack
from lex_graph import ROOT,MODEL,PROFILE,read,save,digest,compact,mapped_server,suffix,random,time,json,hashlib,signal,sys

QUESTION="""한국어 분류 사전에서 문장의 참·거짓을 판정한다. 첫 용어가 두 번째 용어의 더 구체적인 종류여야 참이다. 첫 용어에 해당하는 것은 모두 두 번째에 포함되고, 두 번째 중에는 첫 용어가 아닌 것도 있어야 한다.
예시
장미는 꽃의 한 종류다 → 1
꽃은 장미의 한 종류다 → 0
비행장은 공항의 한 종류다 → 0
손잡이는 문의 한 종류다 → 0
제빵사는 요리사의 한 종류다 → 1
부모에 속하는 사례와 자식 사례의 방향을 바꾸지 않는다. 동의어, 구성 부품, 자주 같이 쓰이는 단어, 비슷한 철자, 잘린 글자나 판단 불가는 거짓이다. 참이면 1, 아니면 0 한 글자만 답한다."""


def request(a,b):
    topic='은' if (ord(a[-1])-44032)%28 else '는'
    return dict(messages=[dict(role='system',content=QUESTION),dict(role='user',content=f'「{a}」{topic} 「{b}」의 한 종류다 →')],
                seed=27,temperature=0,max_tokens=1,cache_prompt=True,grammar='root ::= [01]',
                chat_template_kwargs={'enable_thinking':False})


def eligible(r):
    return r['source']=='control' or suffix(r['a'],r['b']) or r['forward'] in 'AB' or r['reverse'] in 'AB'


def implication(ab,ba):
    return {('1','0'):'B',('0','1'):'A'}.get((ab,ba),'-')


def run():
    rows=read(ROOT/'pairs.json')+read(ROOT/'extra.json')
    first=read(ROOT/'votes.json')
    want=[i for i,r in enumerate(rows) if eligible(dict(r,**first[i]))]
    order=[(i,k) for i in want for k in ('ab','ba')]
    random.Random(90891).shuffle(order)
    path=ROOT/'directions.jsonl'
    db={}
    if path.exists():
        for line in path.read_text().splitlines():
            r=json.loads(line)
            db[r['sig']]=r
    answers={str(i):{} for i in want}
    total=0
    with ExitStack() as stack:
        post=None
        for j,(i,k) in enumerate(order):
            req=request(*[rows[i][letter] for letter in k])
            sig=hashlib.sha256(compact([req,MODEL,PROFILE,4]).encode()).hexdigest()
            if sig not in db:
                if not post:
                    folder=ROOT/'typecheck'
                    folder.mkdir(exist_ok=True)
                    post=stack.enter_context(mapped_server(folder,checkpoints=4))
                start=time.monotonic()
                ans=post('/v1/chat/completions',req)['choices'][0]['message']['content']
                assert ans in ('0','1')
                db[sig]=dict(sig=sig,answer=ans,seconds=round(time.monotonic()-start,5))
                with path.open('a') as f:f.write(compact(db[sig])+'\n')
            answers[str(i)][k]=db[sig]['answer']
            total+=db[sig]['seconds']
            if j%200==0:print(j,len(order),flush=True)
    save('directions.json',dict(answers=answers,seconds=round(total,2),votes=digest(ROOT/'votes.json'),
                                pairs=digest(ROOT/'pairs.json'),extra=digest(ROOT/'extra.json')))
    print('done',len(want),total)

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    run()
