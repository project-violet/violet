"""Additional paired metrics for the locked 24-work pilot."""
from tag_abc_score import ROOT,read,parse,load,audit,summarize,Counter,json,median

def metrics():
    d,_,_,_=load(0,24)
    statuses={k:Counter() for k in 'ABC'}
    matched={k:Counter() for k in 'ABC'}
    for n in range(0,24,4):
        _,stats,claims,order=load(n,n+4)
        audit(n,n+4)
        marks=read(ROOT/f'labels-{n}-{n+4}.json')['marks']
        for (i,t,j),v in zip(order,marks):
            if t=='임신':
                for k in claims[i,t,j]:
                    statuses[k][v]+=1
                    matched[k][d[i]['kind']]+=1
    out={}
    for k in 'ABC':
        times=[]
        counts=Counter()
        for i,x in enumerate(d):
            result=read(ROOT/f'{i:02}{k}.json')
            assert result['finish']=='stop'
            times.append(result['seconds'])
            for row in parse(result['text'])[0]:
                t,j=row.split('|')
                if j not in x['lines'] or (k=='B' and int(j) not in x['keep']):counts['bad_line']+=1
                elif k=='B' and t.strip().replace(' ','') not in x['terms']:counts['not_candidate']+=1
        out[k]=dict(median_seconds=median(times),invalid=counts,pregnancy_evidence=statuses[k],pregnancy_cohort=matched[k])
    (ROOT/'metrics.json').write_text(json.dumps(out,indent=2))
    print(out)

if __name__=='__main__':
    summarize()
    metrics()
