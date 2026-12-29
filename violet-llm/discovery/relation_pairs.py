from relation_prepare import OUT,ROOT,FINAL,DEFAULT,save,read,readonly,Counter,math,random,defaultdict
from tag_normalize import phonetic
import numpy as np

def generate():
    db=readonly(ROOT/(read(ROOT/'summary.json')['version']+'.sqlite'))
    tags=dict(read(OUT/'tags.json'))
    names=list(tags)
    x=np.load(OUT/'vectors.npy')
    assert len(names)==len(x)
    aliases=dict(db.execute('select word,name from form join concept on concept.id=form.concept where word!=name'))
    ids={t:i for i,t in enumerate(names)}
    def pair(a,b):return tuple(sorted((a,b)))
    links=list(db.execute('select a.name,kind,b.name from relation join concept a on src=a.id join concept b on dst=b.id order by kind,a.name'))
    known={pair(a,b) for a,k,b in links}
    def norm(t):return aliases.get(t,t)
    pool={}
    controls=[]
    for a,b in aliases.items():
        if a in ids and b in ids and a in [r[0] for r in db.execute("select word from form where reason='alias'")]:
            controls.append((a,b,'M'))
    for a,k,b in sorted(links,key=lambda r:r[1]=='broader'):
        if a in ids and b in ids and len(controls)<50:controls.append((a,b,dict(broader='B',distinct='D',related='R')[k]))
    assert len(controls)==50
    works=read(DEFAULT/'broad-by-work.json')
    works.update(read(FINAL/'by-work.json'))
    seen=defaultdict(set)
    for w,ts in works.items():
        for t in ts:seen[t].add(w)
    def add(a,b,method,score):
        k=pair(a,b)
        pool.setdefault(k,{})[method]=round(float(score),5)
    for j in range(0,len(x),256):
        sim=x[j:j+256]@x.T
        for i,row in enumerate(sim):
            for v in np.argpartition(-row,25)[:26]:
                if v!=j+i:add(names[j+i],names[v],'vector',row[v])
    index=defaultdict(list)
    for t in names:
        for key in phonetic(t):
            for a in index[key]:add(a,t,'string',1)
            index[key].append(t)
        for i in range(len(t)):
            a=t[:i]+t[i+1:]
            if len(a)>=2 and a in ids:add(a,t,'string',len(a)/len(t))
    for a,b,n in read(OUT/'co.json'):
        if a in ids and b in ids and n>=3:add(a,b,'co',n/math.sqrt(len(seen[a])*len(seen[b]))*n/(n+5))
    save('pool.json',[[a,b,s] for (a,b),s in sorted(pool.items())])
    pilot=[];used=Counter()
    def append(a,b,source,truth=''):
        signals=pool.get(pair(a,b),{})
        pilot.append(dict(a=a,b=b,source=source,truth=truth,signals=signals,both=len(seen[a]&seen[b])))
    for a,b,y in controls:append(a,b,'control',y)
    taken=set(known)
    for method,n in [('string',100),('co',100),('vector',250)]:
        def rank(p):
            scores=pool[p]
            return (-scores[method],-scores.get('vector',0),p)
        for a,b in sorted((p for p in pool if method in pool[p]),key=rank):
            p=pair(norm(a),norm(b))
            if norm(a)!=a or norm(b)!=b or p in taken or max(used[a],used[b])>=2:continue
            if method=='vector' and ('string' in pool[a,b] or a in b or b in a):continue
            append(a,b,method)
            taken.add(p);used.update([a,b]);n-=1
            if not n:break
        assert not n
    random.Random(829).shuffle(pilot)
    save('pilot.json',pilot)
    print(len(pool),Counter(p['source'] for p in pilot),Counter(p['truth'] for p in pilot if p['signals']))
if __name__=='__main__':generate()
