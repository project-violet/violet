"""Compare page-aware results with the locked C baseline, reusing identical claims."""
from collections import Counter
from tag_pages import ROOT, BASE, read, compact, signature, request
import tag_abc_score as abc
import random,json,sys,hashlib

def baseline():
    assert abc.ROOT==BASE
    old={}
    for n in range(0,24,4):
        abc.audit(n,n+4)
        order=abc.load(n,n+4)[-1]
        marks=read(BASE/f'labels-{n}-{n+4}.json')['marks']
        old.update(zip(order,marks))
    return old

def load(n,old):
    data=read(BASE/'sample.json')
    pages=read(ROOT/'input.json')
    out={}
    for i in range(n,n+4):
        x=pages[i]
        r=read(ROOT/f'{i:02}D.json')
        assert signature(request(x))==r['signature'] and r['finish']=='stop'
        seen=set()
        for entry in json.loads(r['text'])['tags']:
            tag=entry['tag'].strip().replace(' ','')
            j=str(entry['line'])
            if tag in seen:continue
            seen.add(tag)
            out[i,tag,j]='N' if j not in x['pages'] or j in x['excluded'] else old.get((i,tag,j))
    unknown=[k for k in out if out[k] is None]
    random.Random(449+n).shuffle(unknown)
    rows=[]
    for i,t,j in unknown:
        loc=pages[i]['pages']
        def at(a):
            k=str(int(j)+a)
            return data[i]['lines'][k] if loc.get(k)==loc[j] and k not in pages[i]['excluded'] else ''
        rows.append([i,t,j,at(-1),at(0),at(1)])
    return out,unknown,rows

def audit(n,old,marks=''):
    out,unknown,rows=load(n,old)
    path=ROOT/f'labels-{n}.json'
    key=hashlib.sha256(compact(rows).encode()).hexdigest()
    if marks:
        assert len(marks)==len(rows) and not set(marks)-set('YN?'),(len(marks),len(rows))
        if path.exists():assert read(path)==dict(hash=key,marks=marks)
        path.write_text(compact(dict(hash=key,marks=marks)))
    if not path.exists():
        for k,(_,t,_,a,b,c) in enumerate(rows,1):
            print(k,t,a[-5:]+'['+b[:45]+']'+c[:5])
        return
    assert read(path)['hash']==key
    out.update(zip(unknown,read(path)['marks']))
    return out

def report(old):
    data=read(BASE/'sample.json')
    pages=read(ROOT/'input.json')
    new={}
    for n in range(0,24,4):new.update(audit(n,old))
    base={claim:old[claim] for claim,methods in abc.load(0,24)[2].items() if 'C' in methods}
    result={}
    filtered={k:v for k,v in base.items() if k[2] not in pages[k[0]]['excluded']}
    result['filtered_C']=dict(Counter(filtered.values()))
    # Keep automatic outputs separate from evaluation labels.
    for name,claims,source in [('page_tags',new,'D'),('filtered_C',filtered,'C')]:
        export={str(x['work']):[] for x in data}
        for i,t,j in claims:
            if j not in pages[i]['pages'] or j in pages[i]['excluded']:continue
            export[str(data[i]['work'])].append(dict(tag=t,page=pages[i]['pages'][j],line=int(j),
                evidence=data[i]['lines'][j],source=source))
        (ROOT/(name+'.json')).write_text(compact(export))
    for name,claims,root in [('C',base,BASE),('D',new,ROOT)]:
        scores={}
        for i,x in enumerate(data):
            r=read(root/f'{i:02}{name}.json')
            s=Counter(tokens=r['tokens'],output=r['out'],seconds=r['seconds'])
            for (w,t,j),y in claims.items():
                if i!=w:continue
                s[y]+=1
                if j in pages[i]['excluded']:s['excluded_'+y]+=1
                if t=='임신':s['pregnancy_'+y]+=1
            scores[i]=s
        groups={}
        for group,ids in [('general',range(12)),('targeted',range(12,24)),('all',range(24))]:
            s=sum((scores[i] for i in ids),Counter())
            s['seconds']=round(s['seconds'],2)
            s['works_supported']=sum(scores[i]['Y']>0 for i in ids)
            groups[group]=dict(s)
        result[name]=groups
        print(name,groups)
    for name,claims in [('C',base),('D',new)]:
        result[name]['supported']=[sum(i==w and y=='Y' for (w,t,j),y in claims.items()) for i in range(24)]
    diff=[a-b for a,b in zip(result['D']['supported'],result['C']['supported'])]
    rng=random.Random(94)
    vals=sorted(sum(rng.choices(diff,k=24))/24 for _ in range(10000))
    result['diff']=dict(wins=sum(x>0 for x in diff),ties=diff.count(0),mean=sum(diff)/24,ci=[vals[249],vals[9749]])
    print(result['diff'])
    (ROOT/'summary.json').write_text(json.dumps(result,indent=2))

if __name__=='__main__':
    old=baseline()
    if len(sys.argv)>1:audit(int(sys.argv[1]),old,''.join(sys.argv[2:]))
    else:report(old)
