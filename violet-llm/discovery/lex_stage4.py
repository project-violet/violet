"""Read-only spelling research. No transcript, tag assignment or embedding input."""
from collections import Counter, defaultdict
from contextlib import ExitStack
from pathlib import Path
import csv, hashlib, json, math, random, re, signal, sys, time

from lex_prepare import DATA, DEFAULT, SURVEY, ROOT as OLD, compact, dictionaries, digest, read
from lex_runtime import mapped_server, MODEL, PROFILE

STAGE3=DEFAULT/'lex-stage3'
ROOT=DEFAULT/'lex-stage4'
ROOT.mkdir(parents=True, exist_ok=True)
PLAN=Path(__file__).with_suffix('.md')
SUPPLEMENT=PLAN.with_name('lex_stage4_followup.md')
HANGUL=re.compile('[가-힣]+')
CHECKPOINTS=4
LETTERS='ABCDEF'
COPY="""한국어 OCR 맞춤법 교정기. 입력된 낱말을 올바른 한글로 다시 써라. 오자나 오독이 있으면 바로잡고, 맞는 표기나 불분명한 표현이면 입력을 그대로 복사한다. 조사, 어미, 이름, 문장 조각을 삭제하거나 대체하지 않는다. 뜻을 고치거나 단어를 추가하지 않는다.
입력: 도서간
출력: 도서관
입력: 우체국
출력: 우체국
입력: 친구얘게
출력: 친구에게
입력: 지하실
출력: 지하실
한글 결과 하나만 쓴다."""
OPEN="""한국어 OCR 문자열을 원형으로 교정한다. 단어 전체에서 글자 자체가 오독되었거나 한글 표기가 잘못된 것이 확실하면 고친 단어 하나만 써라. 예를 들어 자전거르 같은 조사 조각은 0, 자전꺼는 자전거. 원문도 정상 단어일 때, 고유명사, 불확실할 때, 조사를 떼거나 잘라야 할 때는 반드시 0. 동의어나 번역, 연상, 뜻 보충은 금지. 설명 없이 0 또는 한국어 한 단어만."""
PICK="""한국어 OCR 오자 교정. 원문 전체가 잘못 적힌 경우에만 원래 표기 하나를 고른다. 0은 그대로 유지. 자모 한두 자리, 받침 누락, 글자 오독, 중간 글자 누락·중복으로 망가진 단어나 일반적인 맞춤법 오류를 복원한다. 글자가 비슷해도 원문이 정상적인 별개 단어이거나 두 가지가 다 말이 되면 무조건 0. 조사·문장 조각을 자르거나 단어를 추가하면 안 된다. 인명, 동의어, 연관어, 번역, 어미 변경, 불확실한 경우 모두 0. 예시: 지하철→지하실 0, 수학→수업 0, 도서간→도서관 가능. 0 또는 해당 알파벳 한 글자만 답하라."""
VERIFY="""한국어 교정자가 다음 왼쪽 표기를 오른쪽 표기로 바로잡아도 안전한가? 글자를 잘못 읽거나 잘못 적은 경우로, 고쳐야 할 한 가지 원형이 분명하고 의미가 그대로일 때만 1. 원문도 독립된 정상 단어, 이름, 구어체, 활용형, 잘린 문장일 수 있거나 두 단어의 뜻이 다르면 0. 부분 문자열, 동의어 치환도 0. 애매하면 0. 숫자만 출력한다."""

def save(name,data):
    path=ROOT/name
    tmp=path.with_suffix('.tmp')
    tmp.write_text(compact(data))
    tmp.replace(path)


def audit_sources(exclude):
    # Split by surface form before generating any candidates, never copy a quote.
    groups=defaultdict(lambda:defaultdict(set))
    for label,source in [('ocr','ocr-typos'),('expanded','ocr-expand')]:
        with (DATA/source/'decisions.csv').open(encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                y=r.get('label',r.get('added'))
                if y=='1':key='hit'
                elif (label=='ocr' and y in ('2','4')) or (label=='expanded' and y=='0'):key='other'
                else:key='skip'
                groups[r['word']][label,key].add(r['tag'])
    rng=random.Random(44173)
    found={}
    stats=Counter()
    for name in ('ocr','expanded'):
        other=[]
        for word,decisions in sorted(groups.items()):
            hit=decisions.get((name,'hit'))
            if hit:
                stats[name+'_positive']+=1
                if word in exclude:
                    stats[name+'_overlap']+=1
                elif len(hit)>1 or len(decisions)>1:
                    stats[name+'_mixed']+=1
                else:
                    found[word]=dict(group=name, target=next(iter(hit)))
            elif word not in exclude and len(decisions)==1 and (name,'other') in decisions:
                other.append((word, sorted(decisions[name,'other'])))
        for word,wrong in rng.sample(other,150):
            found[word]=dict(group=name+'_other', negatives=wrong)
    return found,stats


def parts(c):
    n=ord(c)-44032
    return n//588,n//28%21,n%28


def edit(a,b):
    """Return change type and differing jamo. Never count trimming as a typo."""
    if min(len(a),len(b))<2 or a in b or b in a:return None
    if not (HANGUL.fullmatch(a) and HANGUL.fullmatch(b)):return None
    if len(a)!=len(b):
        x,y=(a,b) if len(a)>len(b) else (b,a)
        if len(x)==len(y)+1 and any(x[:i]+x[i+1:]==y for i in range(1,len(x)-1)):
            return ('extra' if x==a else 'missing'),[]
        return None
    d=[(i,x,y) for s,t in zip(a,b) if s!=t
       for i,(x,y) in enumerate(zip(parts(s),parts(t))) if x!=y]
    if len(d)==1:
        return ('final' if d==[(2,0,23)] else 'short' if len(a)==2 else 'jamo'),d
    if len(d)==2 and len(a)>=3:
        return ('syllable' if sum(s!=t for s,t in zip(a,b))==1 else 'double'),d
    return None


def masks(w):
    for i in range(len(w)):
        yield i,w[:i]+w[i+1:]


def load_lexicon(words):
    forms,_,_=dictionaries()
    known={w for w,(_,k) in forms.items() if k not in ('spelling','legacy')}
    names={t for t,_ in forms.values()}
    nouns=set()
    with (SURVEY/'noun-ranks.tsv').open() as f:
        for line in f:
            i,t=line.split()
            if int(i)>100000:break
            nouns.add(t)
    freq={}
    with (DATA/'ranked.tsv').open() as f:
        next(f)
        for line in f:
            _,t,w,_,_=line.split()
            if t in names or t in nouns or t in words:freq[t]=int(w)
    confusion={}
    with (DATA/'quality-v4/confusion.tsv').open() as f:
        for r in csv.DictReader(f,delimiter='\t'):
            confusion[tuple(int(r[k]) for k in ('axis','src','dst'))]=min(int(r['works']),int(r['contexts']))
    return names,known,nouns,freq,confusion


def candidates(words,lex):
    names,known,nouns,freq,conf=lex
    targets=names|nouns
    # Build a reverse index on the smaller side for single-syllable and internal edits.
    same=defaultdict(list)
    double=defaultdict(list)
    near=defaultdict(set)
    for w in sorted(words):
        for i,s in masks(w):
            same[i,s].append(w)
            if 0<i<len(w)-1 and s in targets:near[w].add(s)
            if len(w)>=3:
                for j in range(i+1,len(w)):
                    double[i,j,w[:i]+w[i+1:j]+w[j+1:]].append(w)
    for t in sorted(targets):
        for i,s in masks(t):
            for w in same.get((i,s),()):near[w].add(t)
            if 0<i<len(t)-1 and s in words:near[s].add(t)
            if len(t)>=3 and t in names:
                for j in range(i+1,len(t)):
                    for w in double.get((i,j,t[:i]+t[i+1:j]+t[j+1:]),()):
                        if t[i]!=w[i] and t[j]!=w[j] and edit(w,t):near[w].add(t)
    output={}
    for w in sorted(words):
        options=[]
        for t in sorted(near[w]):
            e=edit(w,t)
            if not e:continue
            kind,ds=e
            if kind=='double' and not all(conf.get(d,0)>=2 for d in ds):continue
            weight=dict(final=10,short=6,jamo=6,extra=4,missing=4,syllable=3,double=2)[kind]
            score=weight+2*(t in names)+.27*math.log1p(freq.get(t,0))+sum(.32*math.log1p(conf.get(d,0)) for d in ds)
            options.append(dict(target=t,method=kind,registered=t in names,works=freq.get(t,0),score=round(score,4)))
        options.sort(key=lambda r:(-r['score'],r['target']))
        # Preserve all substring hits in a separate list. A match here cannot overwrite the input.
        trims=sorted({w[i:j] for i in range(len(w)) for j in range(i+2,len(w)+1)
                      if j-i<len(w) and w[i:j] in targets},key=lambda t:(-len(t),t not in names,t))
        output[w]=dict(known=w in known,noun=w in nouns,works=freq.get(w,0),trim=trims,options=options)
    return output


def prepare():
    original=read(STAGE3/'stage3.json')
    audit,stats=audit_sources(set(original))
    words=set(original)|set(audit)
    assert len(words)==len(original)+len(audit)
    lex=load_lexicon(words)
    rows=candidates(words,lex)
    for w,r in rows.items():
        row=original.get(w,{})
        r.update(stage3=row.get('pred',''),spelling=row.get('spelling',False),held=row.get('held',False))
    save('inputs.json',rows)
    save('audit.json',audit)
    save('meta.json',dict(model=MODEL,profile=PROFILE,checkpoints=CHECKPOINTS,
           stage3=digest(STAGE3/'stage3.json'),plan=digest(PLAN),excluded=stats,
           inputs=digest(ROOT/'inputs.json'),audit=digest(ROOT/'audit.json')))
    print('main',len(original),'audit',len(audit),stats,'retrieval',sum(bool(r['options']) for r in rows.values()),
          'open',sum(r['spelling'] or r['held'] for r in rows.values()),flush=True)
    return rows,lex[0]

def ask(prompt,text,grammar,limit=1):
    return dict(messages=[dict(role='system',content=prompt),dict(role='user',content=text)],
                temperature=0,seed=27,cache_prompt=True,max_tokens=limit,
                chat_template_kwargs={'enable_thinking':False},grammar='root ::= '+grammar,
                **(dict(logprobs=True,top_logprobs=12) if limit==1 else {}))


def infer(rows,names):
    with ExitStack() as stack:
        query,times=requests(stack)
        preds=_run(rows,names,query,times)
        supplement(rows,names,preds,query)
        save('all-times.json',timings(times))
        return preds


def requests(stack):
    log=ROOT/'requests.jsonl'
    cache={}
    if log.exists():
        for line in log.read_text().splitlines():
            rec=json.loads(line)
            cache[rec['sig']]=rec
    post=None
    times=defaultdict(list)
    def query(mode,req):
        nonlocal post
        sig=hashlib.sha256(compact([MODEL,PROFILE,CHECKPOINTS,req]).encode()).hexdigest()
        if sig not in cache:
            if not post:
                post=stack.enter_context(mapped_server(ROOT,checkpoints=CHECKPOINTS))
            start=time.monotonic()
            v=post('/v1/chat/completions',req)
            ch=v['choices'][0]
            ans=ch['message']['content'].strip()
            if ch['finish_reason']!='stop' and mode in ('open','copy'):ans='0'
            probs={}
            if mode not in ('open','copy'):
                if len(ans)!=1 or ans not in req['grammar'].split('[')[1].split(']')[0]:
                    raise ValueError('Unexpected choice '+repr(ans))
                tops=ch['logprobs']['content'][0]['top_logprobs']
                probs={x['token']:x['logprob'] for x in tops if x['token'] in '01ABCDEF'}
            elif ans!='0' and not HANGUL.fullmatch(ans):raise ValueError('Invalid correction')
            rec=dict(sig=sig,model=MODEL,mode=mode,answer=ans,probs=probs,usage=v['usage'],seconds=round(time.monotonic()-start,5))
            with log.open('a') as f:f.write(compact(rec)+'\n')
            cache[sig]=rec
        rec=cache[sig]
        assert rec['model']==MODEL and rec['mode']==mode
        times[mode].append(rec)
        if len(times[mode])%300==0:print(mode,len(times[mode]),flush=True)
        return rec
    return query,times


def timings(times):
    return {k:dict(requests=len(v),seconds=round(sum(x['seconds'] for x in v),2),
                  prompt=sum(x['usage']['prompt_tokens'] for x in v),
                  cached=sum(x['usage']['prompt_tokens_details']['cached_tokens'] for x in v))
           for k,v in times.items()}


def _run(rows,names,query,times):
    preds={}
    for w,r in rows.items():
        direct=''
        if r['spelling'] or r['held']:
            ans=query('open',ask(OPEN,w,'"0" | [가-힣]{2,9}',18))['answer']
            if ans not in ('0',w):direct=ans
        options=[v['target'] for v in r['options'][:len(LETTERS)]]
        if direct and edit(w,direct) and direct not in options:
            options=options[:len(LETTERS)-1]+[direct]
        random.Random('lex4-'+w).shuffle(options)
        preds[w]=dict(direct=direct,choices=options,pick='',verify='',margin=None)
    print('open done',len(times['open']),flush=True)
    for w,r in preds.items():
        if not r['choices']:continue
        txt='원문 «'+w+'»\n'+'\n'.join(k+' '+t for k,t in zip(LETTERS,r['choices']))
        codes=LETTERS[:len(r['choices'])]
        rec=query('pick',ask(PICK,txt,'[0'+codes+']'))
        if rec['answer']!='0':r['pick']=r['choices'][LETTERS.index(rec['answer'])]
    print('pick done',len(times['pick']),flush=True)
    for w,r in preds.items():
        if not r['pick']:continue
        rec=query('verify',ask(VERIFY,w+' → '+r['pick'],'[01]'))
        p=rec['probs']
        r.update(verify=rec['answer'],margin=round(p['1']-p['0'],4) if {'0','1'}<=p.keys() else None,
                 registered=r['pick'] in names)
    save('pred.json',preds)
    stats=timings(times)
    save('times.json',stats)
    print(stats,flush=True)
    return preds


def supplement(rows,names,preds,query):
    extra={}
    for w,r in rows.items():
        if not r['stage3']:continue
        if not (r['spelling'] or r['held'] or (len(w)>=3 and not r['options'])):continue
        req=ask(COPY,'입력: '+w+'\n출력:', '[가-힣]{2,9}',18)
        t=query('copy',req)['answer']
        if t=='0':t=''
        extra[w]=dict(copy=t,registered=t in names,verify='',method='')
    print('copy done',len(extra),flush=True)
    for w,item in extra.items():
        t=item['copy']
        e=edit(w,t)
        if e is None:continue
        item['method']=e[0]
        if t==preds[w]['pick']:
            item['verify']=preds[w]['verify']
        else:
            item['verify']=query('verify',ask(VERIFY,w+' → '+t,'[01]'))['answer']
    save('copy.json',extra)
    top={}
    for w,r in rows.items():
        if not r['options'] or not r['options'][0]['registered']:continue
        t=r['options'][0]['target']
        if t==preds[w]['pick']:
            vote=preds[w]['verify']
        elif t==extra.get(w,{}).get('copy'):
            vote=extra[w]['verify']
        else:
            vote=query('verify',ask(VERIFY,w+' → '+t,'[01]'))['answer']
        top[w]=dict(target=t,verify=vote)
    save('top.json',top)
    save('followup-meta.json',dict(plan=digest(SUPPLEMENT),pred=digest(ROOT/'pred.json'),
                                   copy=digest(ROOT/'copy.json'),inputs=digest(ROOT/'inputs.json'),
                                   top=digest(ROOT/'top.json')))


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    infer(*prepare())
    print('complete')
