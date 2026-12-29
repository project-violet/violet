"""Bidirectional, independent requests for tags, never OCR sentences."""
from lex_graph import (ROOT, SEED, MODEL, PROFILE, PROMPT, CODES, mapped_server, body,
                       read, save, digest, compact, reverse, random, time, signal, sys, hashlib, json)


def judge(post=None):
    data=read(ROOT/'pairs.json')+read(ROOT/'extra.json')
    votes=[{} for _ in data]
    times=[]
    for rev in (0,1):
        ids=list(range(len(data)))
        random.Random(SEED+10+rev).shuffle(ids)
        for i in range(0,len(ids),24):
            batch=ids[i:i+24]
            items=[[data[j]['a'],data[j]['b']][::(-1 if rev else 1)] for j in batch]
            req=body(PROMPT,CODES,items)
            sig=hashlib.sha256(compact([MODEL,PROFILE,4,req]).encode()).hexdigest()
            f=ROOT/'cache'/(sig+'.json')
            if not f.exists():
                if not post:raise FileNotFoundError('missing request')
                start=time.monotonic()
                ans=post('/v1/chat/completions',req)
                choice=ans['choices'][0]
                result=json.loads(choice['message']['content'])
                if choice['finish_reason']!='stop':raise ValueError('Incomplete response')
                save(f,dict(model=MODEL,seconds=round(time.monotonic()-start,4),result=result))
            rec=read(f)
            res=rec['result']
            assert rec['model']==MODEL and set(res)==set(map(str,range(len(batch))))
            assert all(v in list(CODES) for v in res.values())
            times.append(rec['seconds'])
            for k,j in enumerate(batch):
                votes[j]['reverse' if rev else 'forward']=reverse(res[str(k)]) if rev else res[str(k)]
            if i%240==0:print(rev,i,len(ids),flush=True)
    save('votes.json',votes)
    save('inference.json',dict(model=MODEL,requests=len(times),seconds=round(sum(times),2),
          pairs=digest(ROOT/'pairs.json'),extra=digest(ROOT/'extra.json'),votes=digest(ROOT/'votes.json'),
          prompt=hashlib.sha256(PROMPT.encode()).hexdigest()))


if __name__=='__main__':
    (ROOT/'cache').mkdir(exist_ok=True)
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    try:judge()
    except FileNotFoundError as exc:
        if str(exc)!='missing request':raise
        with mapped_server(ROOT,checkpoints=4) as post:judge(post)
    print('done')
