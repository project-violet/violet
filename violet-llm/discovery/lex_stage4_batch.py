"""Replay the original relationship prompt on independently generated first choices."""
import hashlib,json,random,signal,sys,time
from lex_judge import PAIR,body
from lex_stage4 import ROOT,MODEL,PROFILE,CHECKPOINTS,read,compact,save,mapped_server,digest

def batch(post,terms):
    votes={}
    times=[]
    folder=ROOT/'pairs'
    folder.mkdir(exist_ok=True)
    for i in range(0,len(terms),24):
        items=terms[i:i+24]
        req=body(PAIR,'VSRD',[sorted(pair) for pair in items])
        sig=hashlib.sha256(compact([MODEL,PROFILE,CHECKPOINTS,req]).encode()).hexdigest()
        path=folder/(sig+'.json')
        if not path.exists():
            if post is None:raise LookupError('uncached pair')
            start=time.monotonic()
            resp=post('/v1/chat/completions',req)
            choice=resp['choices'][0]
            result=json.loads(choice['message']['content'])
            assert choice['finish_reason']=='stop'
            assert set(result)==set(map(str,range(len(items)))) and all(v in list('VSRD') for v in result.values())
            save(path,dict(model=MODEL,result=result,seconds=round(time.monotonic()-start,4)))
        record=read(path)
        assert record['model']==MODEL
        times.append(record['seconds'])
        for j,(w,t) in enumerate(items):votes[w]=dict(target=t,vote=record['result'][str(j)])
        if i%240==0:print(i,len(terms),flush=True)
    save('batch.json',votes)
    save('batch-meta.json',dict(inputs=digest(ROOT/'inputs.json'),result=digest(ROOT/'batch.json'),
                                pairs=len(terms),requests=len(times),seconds=round(sum(times),2)))


def run():
    # No review labels, legacy answers, or model votes influence which target is first.
    data=read(ROOT/'inputs.json')
    terms=[(w,r['options'][0]['target']) for w,r in data.items() if r['options'] and
           (r['options'][0]['registered'] or r['spelling'] or r['held'])]
    random.Random(40427).shuffle(terms)
    try:batch(None,terms)
    except LookupError as exc:
        if str(exc)!='uncached pair':raise
        with mapped_server(ROOT/'pairs',checkpoints=CHECKPOINTS) as post:batch(post,terms)


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    run()
