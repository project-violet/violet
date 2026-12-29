from precision_score import *
from quality_rules import rule
from hashlib import sha256
LEVELS={'preserve':1,'balanced':.40,'strict':.20,'focused':.10}
def freeze():
    w=json.loads((DEST/'weights.json').read_text())
    predictions=[]
    for r in corpus():
        predictions.append(dict(work_id=r['work_id'],term=r['term'],dev=r['dev'],test=r['test'],prev=rule(r),reason=reason(r),risk=score(r,w)))
    raw=''.join(json.dumps(x,ensure_ascii=False)+'\n' for x in predictions)
    save(DEST/'predictions.jsonl',raw)
    print(sha256(raw.encode()).hexdigest())
def display(a,b):
    for r in subset('test')[a-1:b]:
        t=r['term']
        def sample(l):
            s=l['text']
            if len(s)<=len(t)+3:s=l['context']
            i=s.index(t)
            return s[max(i-7,0):i+len(t)+8]
        print(r['test'],t,r['category'][0]+str(r['pages']),'/'.join(sample(l) for l in r['lines'][:2]))
if __name__=='__main__':freeze()
