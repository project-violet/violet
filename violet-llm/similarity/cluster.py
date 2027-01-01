"""Spherical k-means on the normalized 128-D OCR tag vectors, with independent restarts."""
from compare import log,np,MIN_DF,SEED,SOURCE,closing,read_db,nested
from works import DEST,V1
import json


def unit(x):
    return x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-8)


def means(x,labels,k):
    counts=np.bincount(labels,minlength=k)
    sums=np.zeros((k,x.shape[1]),dtype=x.dtype)
    np.add.at(sums,labels,x)
    return sums/np.maximum(counts,1)[:,None].astype(x.dtype),counts


def spherical(x,k,seed,maxiter=45):
    rng=np.random.default_rng(seed)
    centers=x[rng.choice(len(x),k,replace=False)].copy()
    labels=None
    for _ in range(maxiter):
        sim=x@centers.T
        new=sim.argmax(axis=1)
        if np.array_equal(new,labels):break
        labels=new
        avg,num=means(x,labels,k)
        centers=unit(avg)
        if not np.all(num):
            ix=np.argsort(sim[np.arange(len(x)),labels])[:int((num==0).sum())]
            centers[num==0]=x[ix]
    sim=x@centers.T
    labels=sim.argmax(axis=1)
    return float(sim[np.arange(len(x)),labels].mean()),centers,labels


def silhouette(x,labels,k):
    # Exact mean cosine distances to all groups; exclude the query from its group.
    avg,num=means(x,labels,k)
    distances=1-x@avg.T
    ix=np.arange(len(x))
    count=num[labels]
    a=distances[ix,labels]*count/np.maximum(1,count-1)
    distances[ix,labels]=np.inf
    distances[:,num==0]=np.inf
    b=distances.min(axis=1)
    return np.where(count==1,0.,(b-a)/np.maximum(1e-6,np.maximum(a,b)))


def ari(a,b):
    def pairs(num):
        return (num*(num-1)).sum()/2
    f=pairs(np.bincount(a));s=pairs(np.bincount(b))
    common=pairs(np.bincount(a*(1+b.max())+b))
    expected=f*s/(len(a)*(len(a)-1)*.5)
    return float((common-expected)/max((f+s)*.5-expected,1e-9))


def known_pairs(tags,df):
    idx={t:i for i,t in enumerate(tags)}
    with closing(read_db(SOURCE/'lex-100k/lexicon.sqlite')) as db:
        lookup={w:idx[t] for w,t in db.execute('select word,tag from lookup')}
        skip=nested(lookup,len(tags))
        links=[(idx[a],idx[b]) for a,b in db.execute("select src,dst from link where kind in ('related','broader')")
               if a in idx and b in idx and idx[a] not in skip[idx[b]] and min(df[idx[a]],df[idx[b]])>=MIN_DF]
    return links


def train(root=DEST):
    root.mkdir(exist_ok=True,parents=True)
    with np.load(V1/'all.npz') as z:
        tags=z['tags'].tolist()
        df=z['df']
        emb=z['embedding']
        near=z['blend'][:,:5]
    links=known_pairs(tags,df)
    active=df>=MIN_DF
    results=[]
    for center in (False,True):
        x=unit(emb-emb[active].mean(axis=0)) if center else emb
        for k in (96,192,320):
            restarts=[spherical(x[active],k,SEED+i) for i in range(3)]
            score,centers,main=max(restarts,key=lambda t:t[0])
            sim=x@centers.T
            label=sim.argmax(axis=1)
            label[df==0]=-1
            sil=silhouette(x[active],main,k)
            sizes=np.bincount(main,minlength=k)
            adj=np.mean([ari(a[2],b[2]) for i,a in enumerate(restarts) for b in restarts[:i]])
            rows,cols=np.where(near>=0)
            info=dict(k=k,center=center,mean_cosine=score,mean_silhouette=float(sil.mean()),
                      negative_share=float((sil<0).mean()),stability_ari=float(adj),
                      median=int(np.median(sizes)),max=int(sizes.max()),min=int(sizes.min()),
                      blend5_same=float((label[rows]==label[near[rows,cols]]).mean()),
                      known_same=sum(int(label[a]==label[b]) for a,b in links),known_total=len(links))
            results.append(info)
            log(k,center,'silhouette %.4f ARI %.4f same %.4f, known %d/%d median %d max %d'%(
                info['mean_silhouette'],adj,info['blend5_same'],info['known_same'],len(links),info['median'],info['max']))
            np.savez_compressed(root/f'centers-{k}-{int(center)}.npz',centers=centers,labels=label)
    (root/'cluster-sweep.json').write_text(json.dumps(results,indent=2))


if __name__=='__main__':train()
