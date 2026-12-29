"""Independent OCR quote review of new proposals. Freeze labels before scoring."""
from tag_recheck import ROOT,read,compact,assess,random,Counter,sys,json,hashlib
from tag_pages_score import baseline,audit
from collections import defaultdict
import re
from tag_ranked import rank,organize

def pool(i):
    return read(ROOT/f'{i:02}pool.json')['claims']

def grade_dev():
    original=baseline()
    marks=original.copy()
    for i in range(0,24,4):marks.update(audit(i,original))
    return marks

def review(n,labels=''):
    jobs=read(ROOT/'inputs.json')
    rows={}
    for i in range(n,n+4):
        x,p=jobs[i]
        for claim in pool(i):
            for r in claim['options']:
                t,j=r['tag'],r['line']
                def around(k):
                    return x['lines'][k] if p['pages'].get(k)==r['page'] and k not in p['excluded'] else ''
                rows[i,t,str(j)]=(around(str(j-1)),r['evidence'],around(str(j+1)))
    order=sorted(rows)
    random.Random(n+7714).shuffle(order)
    key=hashlib.sha256(compact([(k,rows[k]) for k in order]).encode()).hexdigest()
    path=ROOT/f'{n}-labels.json'
    if labels:
        assert set(labels)<=set('YN?') and len(labels)==len(order),(len(labels),len(order))
        if path.exists():assert read(path)['marks']==labels
        path.write_text(compact(dict(signature=key,marks=labels)))
    if path.exists():
        assert read(path)['signature']==key
        return dict(zip(order,read(path)['marks']))
    for ix,k in enumerate(order,1):
        a,b,c=rows[k]
        print(ix,k[1],a[-5:]+'['+b[:38]+']'+c[:5])

def choices(r):
    modes={'pool':r}
    for x in r['options']:modes[x['source']]=x
    if r['verified']:modes['check']=r
    if r['both']:modes['agree']=r
    if r['both'] or r['verified']:modes['either']=r
    if r['both'] and r['verified']:modes['strict']=r
    if r['verified'] and assess(r):modes['event']=r
    level=rank(r)
    if level=='priority':modes['priority']=r
    if level in ('standard','priority'):modes['standard']=r
    if level!='review':modes['wide']=r
    return modes

def score(ids,grades):
    total=defaultdict(Counter)
    for i in ids:
        for r in pool(i):
            results=choices(r)
            prev=results.get('C')
            yes=prev and grades[i,r['tag'],str(prev['line'])]=='Y'
            for k,x in results.items():
                label=grades[i,r['tag'],str(x['line'])]
                total[k][label]+=1
                if label=='Y':total[k]['kept' if yes else 'new']+=1
    for k,v in total.items():
        print(k,*(v[c] for c in ['Y','N','?','kept','new']),round(100*v['Y']/max(1,v['Y']+v['N']),1))
    return total

if __name__=='__main__':
    if len(sys.argv)>1:review(int(sys.argv[1]),''.join(sys.argv[2:]))
    else:
        report={'dev':score(range(24),grade_dev())}
        if all((ROOT/f'{n}-labels.json').exists() for n in (24,28,32)):
            labels={}
            for n in (24,28,32):labels.update(review(n))
            report['fresh']=score(range(24,36),labels)
        (ROOT/'summary.json').write_text(json.dumps(report,indent=2))
