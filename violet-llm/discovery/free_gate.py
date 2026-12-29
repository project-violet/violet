"""Conservative review queue. Keep rejected candidates available for inspection."""
import re,signal,sys,json,random
from tune_free import T,D,JUDGE,local,check
from single_free import verify
def keep(r):
    q=re.sub(r'\s','',r['quote'])
    return r['old'] and r['single'] and not re.search(
        r'[?？]|아니[라고야었잖]|아닌|말라고|하려고|할까|해볼|한다면|라면|거야|할게|해줘|하자|싶다|예정|다음에|후기|번역|감사합니다',q)
def evaluate(rows,name):
    with local(ctx=2048,checkpoints=4,log_name='tuning/'+name+'.log') as post:
        check(post,rows,name,JUDGE)
        for r in rows:
            r['old']=r.pop(name)
            r['single']=verify(post,r)[0] if r['old'] else False
            r['keep']=keep(r)
    (T/(name+'.json')).write_text(json.dumps(rows,ensure_ascii=False,indent=2))
def fresh():
    excluded={r['work'] for r in json.loads((T/'single.json').read_text())}
    pool=[r for r in json.loads((D/'partial-candidates.json').read_text()) if r['work'] not in excluded]
    return random.Random(431).sample(pool,100)
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    evaluate(fresh(),'fresh')
