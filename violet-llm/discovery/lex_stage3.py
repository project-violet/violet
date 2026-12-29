"""Batch and recheck stage 3 candidates using only the existing local 35B."""
from contextlib import ExitStack
import argparse, hashlib, json, random, signal, sys, time
from lex_prepare import ROOT as OLD, DEFAULT, DATA, SURVEY, choose, dictionaries, phonetic, read, compact, digest
from lex_judge import body, CLASSIFY
from lex_runtime import mapped_server, MODEL, PROFILE
from pathlib import Path

ROOT=DEFAULT/'lex-stage3'
ROOT.mkdir(parents=True, exist_ok=True)
PLAN=Path(__file__).with_suffix('.md')
FOLLOW=ROOT/'validation'
FOLLOW_PLAN=PLAN.with_name('lex_stage3_followup.md')
CUTOFF=-5
CHECKPOINTS=4
SINGLE_PROFILE=f'{PROFILE}-cp{CHECKPOINTS}'
ONE="""너는 한국어 만화 검색 사전의 편집자다. 입력은 OCR에서 공백 없이 잘라낸 문자열 하나다. 원문에 없는 정보는 상상하지 말고 전체 표현을 분류하라.
T = 구체적인 작품 소재를 나타내는 자연스러운 독립 명사·명사구. 직업·인물 관계·특수한 역할·종족·능력·복장·신체 특징·장소·상황·행동·도구·취향도 포함. 희귀한 복합어도 그대로 검색할 수 있으면 가능하다.
F = 조사, 어미, 지시어, 소유격이나 문장이 앞뒤에 붙은 조각, 반복. 일부를 잘라야 정상 단어라면 F.
V = 글자가 틀려 보이는 표기, 오독·오타. 교정이 필요하다.
U = 인명, 작품명, 단순 호칭, 일상적인 말, 추상어, 감탄사, 광고나 불확실한 경우. 명사라는 이유만으로 T로 두지 않는다.
예시: 양호교사 T, 우주정거장 T, 진실의약 T, 남동생의친구 T, 서점에서 F, 을기사 F, 니시무라 U, 기본적인 U, 약깐 V, 연습중이 F, 그냥 U. 코드 한 글자만 써라."""
CHECK="""독자가 한국어 만화를 찾을 때 쓰는 소재 태그를 검수한다. 아래 표현 전체를 한 글자도 덜거나 고치지 않고 정식 검색 태그 목록에 싣겠는가? 구체적인 역할, 관계, 장소, 복장, 인상적 특징, 특수 소품, 장르, 취향, 특정 사건이나 행동을 명확히 지칭하는 자연스러운 명사형이면 1. 드문 줄임말·합성어도 가능하다. 일반적인 말이나 추상적 상태, 평범한 대사에 나오는 말, 앞뒤가 잘린 것, 조사·어미가 덧붙은 것, 사람이름·작품명·호칭, 불명확한 표기, 오타는 0. 흔한 명사라도 특정 작품 소재가 분명하면 1이다. 다른 단어의 일부나 그럴듯한 이야기를 추측해야 하면 0. 1 또는 0 한 글자만 출력하라."""

def save(path,data):
    p=ROOT/path
    tmp=p.with_suffix('.tmp')
    tmp.write_text(compact(data))
    tmp.replace(p)

def prepare(followup=False):
    folder=FOLLOW if followup else ROOT
    folder.mkdir(exist_ok=True)
    old=set(read(OLD/'corpus.json'))
    if followup:
        old.update(r['term'] for r in read(ROOT/'pool.json'))
    forms,_,_=dictionaries()
    nouns=set()
    with (SURVEY/'noun-ranks.tsv').open() as f:
        for line in f:
            i,t=line.split()
            if int(i)>300000:break
            nouns.add(t)
    idx={k for t in {v[0] for v in forms.values()} for k in phonetic(t)}
    pool=[]
    with (DATA/'ranked.tsv').open() as f:
        next(f)
        for i,line in enumerate(f,1):
            if i>300000:break
            _,t,works,_,_=line.split()
            if t not in old and t not in forms:
                pool.append((t,i,int(works)))
    rng=random.Random(81437 if followup else 37073)
    rows=[dict(term=t,rank=i,works=w,noun=t in nouns,near=any(k in idx for k in phonetic(t)),arms='')
          for t,i,w in rng.sample(pool,6000)]
    for a in 'ABC':
        for r in choose(rows,a,300 if followup else 180):r['arms']+=a
    test=[r for r in rows if r['arms']]
    rng.shuffle(test)
    blind='\n'.join(f"{i} {r['term']}" for i,r in enumerate(test))
    if (folder/'blind.txt').exists() and (folder/'blind.txt').read_text()!=blind:raise ValueError('Changed blind pool')
    (folder/'blind.txt').write_text(blind)
    save(folder/'pool.json',rows)
    save(folder/'meta.json',dict(model=MODEL,profile=SINGLE_PROFILE if followup else PROFILE,
                         single_profile=SINGLE_PROFILE,plan=digest(FOLLOW_PLAN if followup else PLAN),old=digest(OLD/'pred.json'),
                         blind=digest(folder/'blind.txt'),prompts=hashlib.sha256(compact([ONE,CHECK,CLASSIFY]).encode()).hexdigest()))
    print('new terms',len(test))

def single(t,second):
    return dict(messages=[dict(role='system',content=CHECK if second else ONE),
                          dict(role='user',content='표현 «'+t+'»')],
                temperature=0,seed=27,cache_prompt=True,max_tokens=1,
                chat_template_kwargs={'enable_thinking':False},
                grammar='root ::= [01]' if second else 'root ::= [TVFU]',
                logprobs=True,top_logprobs=16)

def refine(row):
    # Preserve the original V, F, U labels and only hold strongly rejected T.
    held=row['base']=='T' and row['margin'] < CUTOFF
    return dict(pred='U' if held else row['base'],held=held,
                spelling='V' in (row['base'],row.get('one')))


def infer(terms,folder,*,pilot=False):
    """Batch once, then recheck only T. The pilot also tests single labels."""
    folder=Path(folder).resolve()
    folder.mkdir(parents=True,exist_ok=True)
    terms=list(dict.fromkeys(terms))
    if not terms or not all(isinstance(t,str) and t.strip() and '\n' not in t for t in terms):
        raise ValueError('Expected nonempty expressions')
    with ExitStack() as stack:
        return _infer(terms,folder,pilot,stack)


def _infer(new,folder,pilot,stack):
    active=post=None
    cache=folder/'requests.jsonl'
    db={}
    if cache.exists():
        for line in cache.read_text().splitlines():
            rec=json.loads(line)
            db[rec['sig']]=rec
    used=[]
    def request(req,mode):
        nonlocal active,post
        profile=PROFILE if mode=='baseline' and pilot else SINGLE_PROFILE
        sig=hashlib.sha256(compact([MODEL,profile,req]).encode()).hexdigest()
        if sig not in db:
            if active!=profile:
                stack.close()
                post=stack.enter_context(mapped_server(folder,checkpoints=1 if profile==PROFILE else CHECKPOINTS))
                active=profile
            start=time.monotonic()
            ans=post('/v1/chat/completions',req)
            choice=ans['choices'][0]
            raw=choice['message']['content']
            if mode=='baseline':
                result=json.loads(raw)
                if choice['finish_reason']!='stop':raise ValueError('baseline truncated')
                probs={}
            else:
                if raw not in (list('TVFU') if mode=='one' else ['0','1']):raise ValueError(repr(raw))
                result=raw
                tops=choice['logprobs']['content'][0]['top_logprobs']
                probs={v['token']:v['logprob'] for v in tops if v['token'] in ['0','1','T','V','F','U']}
            rec=dict(sig=sig,mode=mode,model=MODEL,result=result,probs=probs,sec=round(time.monotonic()-start,5),usage=ans['usage'])
            with cache.open('a') as f:f.write(compact(rec)+'\n')
            db[sig]=rec
        rec=db[sig]
        assert rec['model']==MODEL and rec['mode']==mode
        used.append(rec)
        return rec
    baseline=read(OLD/'pred.json') if pilot else {}
    assert not set(new)&set(baseline)
    for j in range(0,len(new),24):
        batch=new[j:j+24]
        labels=request(body(CLASSIFY,'TVFU',batch),'baseline')['result']
        assert set(labels)==set(map(str,range(len(batch)))) and all(v in list('TVFU') for v in labels.values())
        baseline.update({t:labels[str(i)] for i,t in enumerate(batch)})
    print('baseline',len(baseline),flush=True)
    preds={}
    for i,(t,base) in enumerate(baseline.items()):
        if not pilot:
            preds[t]=dict(base=base)
            continue
        v=request(single(t,False),'one')
        preds[t]=dict(base=base,one=v['result'])
        if i%250==0:print('one',i,v['sec'],flush=True)
    for t,r in preds.items():
        if 'T' not in (r['base'],r.get('one')):continue
        v=request(single(t,True),'check')
        lp=v['probs']
        if not {'0','1'}<=lp.keys():raise ValueError('Incomplete check logprobs')
        diff=lp['1']-lp['0']
        r.update(check=v['result'],margin=round(diff,4),both='1' in lp and '0' in lp)
    save(folder/'inference.json',preds)
    save(folder/'times.json',{mode:dict(n=len(group),seconds=round(sum(r['sec'] for r in group),2),
                          cached=sum(r['usage'].get('prompt_tokens_details',{}).get('cached_tokens',0) for r in group),
                          tokens=sum(r['usage']['prompt_tokens'] for r in group))
                        for mode in ('baseline','one','check') for group in [[r for r in used if r['mode']==mode]]})
    decisions={t:dict(r,**refine(r)) for t,r in preds.items()}
    save(folder/'decisions.json',decisions)
    return decisions


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--followup',action='store_true')
    mode.add_argument('--terms',type=Path,help='UTF-8 file with one candidate per line')
    args=parser.parse_args()
    if args.terms:
        terms=[t.strip() for t in args.terms.read_text(encoding='utf-8-sig').splitlines() if t.strip()]
        folder=ROOT/'runs'/digest(args.terms)[:20]
    else:
        prepare(args.followup)
        folder=FOLLOW if args.followup else ROOT
        terms=[l.split()[1] for l in (folder/'blind.txt').read_text().splitlines()]
    infer(terms,folder,pilot=folder==ROOT)
    print(folder/'decisions.json')
