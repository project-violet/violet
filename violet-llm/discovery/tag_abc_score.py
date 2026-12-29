"""Pool unique work/tag/line claims for OCR review before showing method metrics."""
from tag_abc import read,compact,Counter,defaultdict
from tag_abc import ROOT
import os
if os.environ.get('ABC_MODEL','35')=='35':
    from tag_abc35 import ROOT
import re,sys,random,json,hashlib
from statistics import median

def parse(s):
    try:
        rows=json.loads(s.strip().removeprefix('```json').removesuffix('```'))
        if isinstance(rows,dict) and isinstance(rows.get('tags'),list):
            rows=[str(x['tag'])+'|'+str(x['line']) for x in rows['tags']]
        if not isinstance(rows,list):raise ValueError
        return rows,False
    except ValueError:
        return re.findall(r'"([^"]+\|[0-9]+)"',s),True

def load(start,end):
    data=read(ROOT/'sample.json')
    claims=defaultdict(set)
    stats={}
    for i in range(start,end):
        x=data[i]
        for k in 'ABC':
            result=read(ROOT/f'{i:02}{k}.json')
            rows,broken=parse(result['text'])
            nums=Counter(time=result['seconds'],tokens=result['tokens'],output=result['out'],works=1,
                         raw=len(rows),broken=int(broken),empty=int(not rows))
            stats[i,k]=nums
            seen=set()
            for row in rows:
                m=re.fullmatch(r'([^|]+)\|\s*([0-9]+)',str(row))
                if not m:
                    nums['invalid']+=1
                    continue
                tag,j=m.groups()
                tag=tag.strip().replace(' ','')
                if j not in x['lines'] or (k=='B' and (int(j) not in x['keep'] or tag not in x['terms'])):
                    nums['invalid']+=1
                    continue
                if tag in seen:continue
                seen.add(tag)
                nums['valid']+=1
                nums['noncandidate']+=int(tag not in x['terms'])
                nums['pregnancy']+=int(tag=='임신')
                claims[i,tag,j].add(k)
    order=sorted(claims)
    random.Random(327+start).shuffle(order)
    return data,stats,claims,order

def audit(start,end,marks=''):
    data,stats,claims,order=load(start,end)
    rows=[]
    for i,t,j in order:
        lines=data[i]['lines']
        rows.append([i,t,j,lines.get(str(int(j)-1),''),lines[j],lines.get(str(int(j)+1),'')])
    digest=hashlib.sha256(compact(rows).encode()).hexdigest()
    path=ROOT/f'labels-{start}-{end}.json'
    if marks:
        assert len(marks)==len(rows) and not set(marks)-set('YN?'),(len(marks),len(rows))
        if path.exists():assert read(path)['hash']==digest
        path.write_text(compact(dict(hash=digest,marks=marks)))
    if not path.exists():
        for n,(i,t,j,a,b,c) in enumerate(rows,1):
            print(n,t,a[-10:]+'['+b[:40]+']'+c[:10])
        return
    assert read(path)['hash']==digest
    for claim,y in zip(order,read(path)['marks']):
        i,t,j=claim
        for k in claims[claim]:
            stats[i,k][y]+=1
            if y=='Y' and t not in data[i]['terms']:stats[i,k]['extraY']+=1
    return stats

def summarize():
    stats={}
    for i in range(0,24,4):
        stats.update(audit(i,i+4))
    report={}
    for group,a,b in [('general',0,12),('positive',12,18),('contrast',18,24),('total',0,24)]:
        report[group]={}
        for k in 'ABC':
            s=Counter()
            for i in range(a,b):s.update(stats[i,k])
            s['time']=round(s['time'],2)
            s['supportedWorks']=sum(stats[i,k]['Y']>0 for i in range(a,b))
            report[group][k]=dict(s)
        print(group,report[group])
    paired=[stats[i,'C']['Y']-stats[i,'A']['Y'] for i in range(24)]
    rng=random.Random(662)
    boot=sorted(sum(rng.choices(paired,k=24))/24 for _ in range(10000))
    report['C_minus_A']=dict(mean=sum(paired)/24,interval=[boot[249],boot[9749]],wins=sum(x>0 for x in paired),ties=paired.count(0))
    print(report['C_minus_A'])
    (ROOT/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=='__main__':
    if len(sys.argv)==1:summarize()
    else:audit(int(sys.argv[1]),int(sys.argv[1])+4,''.join(sys.argv[2:]))
