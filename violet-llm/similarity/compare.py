"""Compare tag neighbors and masked-work retrieval for the v0.1.0 snapshot."""
import os
os.environ.setdefault('VECLIB_MAXIMUM_THREADS','4')
os.environ.setdefault('OPENBLAS_NUM_THREADS','4')
import ctypes, hashlib, json, sqlite3, subprocess, time
from contextlib import closing
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
ENGINE = Path(os.environ.get('VIOLET_ENGINE_DIR', HERE.parent / 'outputs/discovery/engine')).expanduser()
SOURCE = Path(os.environ.get('VIOLET_OCR_SNAPSHOT', ENGINE)).expanduser()
METHODS = ['npmi','cosine','jaccard','weighted','svd','blend']
MIN_DF, MIN_CO, K, DIM, SEED = 10, 5, 50, 128, 271229
START = time.monotonic()


def log(*args):
    print(f'{time.monotonic()-START:6.1f}s', *args, flush=True)


def read_db(path):
    return sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)


def load(root):
    folder = root/'lex-works-all'
    summary = json.loads((folder/'summary.json').read_text())
    with closing(read_db(folder/'works.sqlite')) as db:
        names = [t for i,t in db.execute('select id,name from tag order by id')]
        m = len(names)
        assert db.execute('select min(id),max(id) from tag').fetchone() == (0,m-1)
        lookup = dict(db.execute('select word,tag from form'))
        data = np.array(db.execute('select id,tags from work order by id').fetchall(),np.int32)
        ids, lengths = data.T
        offsets = np.r_[np.int32(0), np.cumsum(lengths,dtype=np.int32)]
        rows = np.fromiter((t for t, in db.execute('select tag from assignment order by work,tag')),
                           dtype=np.int32,count=int(offsets[-1]))
    assert (len(ids),m,len(rows)) == (summary['works'],summary['concepts'],summary['pairs'])
    if min(rows) < 0 or max(rows) >= m or int(offsets[-1]) != rows.size:
        raise ValueError('Invalid CSR')
    # Sorting and uniqueness make exact duplicates detectable even across different IDs.
    starts = np.zeros(len(rows),bool)
    starts[offsets[:-1][lengths>0]]=True
    if np.any((np.diff(rows)<=0)&~starts[1:]):raise ValueError('Unsorted assignment')
    idx={t:i for i,t in enumerate(names)}
    with closing(read_db(root/'lex-100k/lexicon.sqlite')) as db:
        if {w:idx[t] for w,t in db.execute('select word,tag from lookup')}!=lookup:
            raise ValueError('Mismatched alias table')
        links=[(idx[a],idx[b],kind) for a,kind,b in db.execute('select src,kind,dst from link')
               if a in idx and b in idx]
    return ids,offsets,rows,names,lookup,links


def nested(lookup,m):
    skip=[{t} for t in range(m)]
    for form,t in lookup.items():
        for i in range(len(form)):
            for j in range(i+2,len(form)+1):
                a=lookup.get(form[i:j])
                if a is not None:
                    skip[t].add(a)
                    skip[a].add(t)
    return [np.array(sorted(r),np.int32) for r in skip]


def partition(off,rows):
    # All works with the same complete tag array go into the same partition.
    # Keep one test case per distinct array. No test row enters the training Gram.
    train = np.ones(len(off)-1,bool)
    groups = {}
    for i,(a,b) in enumerate(zip(off,off[1:])):
        key=hashlib.blake2b(rows[a:b].astype('<i4',copy=False).tobytes(),digest_size=16,
                            person=b'tag-mask-v1').digest()
        if int.from_bytes(key[:8],'little')%10 == 0:
            train[i]=False
            groups.setdefault(key,i)
    return train,np.array(list(groups.values()),dtype=np.int32)


def compile_gram(tmp):
    shared = Path(tmp)/'gram.so'
    subprocess.run(['c++','-O3','-std=c++17','-pthread','-fPIC','-shared',HERE/'gram.cpp','-o',shared],check=True)
    fn = ctypes.CDLL(str(shared)).gram
    arg=np.ctypeslib.ndpointer
    i32=arg(dtype=np.int32,ndim=1,flags='C_CONTIGUOUS')
    fn.argtypes=[ctypes.c_int,i32,i32,ctypes.c_int,
                 arg(dtype=np.int32,ndim=2,flags='C_CONTIGUOUS'),
                 arg(dtype=np.float32,ndim=2,flags='C_CONTIGUOUS'),ctypes.c_int]
    fn.restype=None
    return fn


def matrices(fn,off,rows,m):
    c=np.zeros((m,m),np.int32)
    g=np.empty((m,m),np.float32)
    fn(len(off)-1,off,rows,m,c,g,4)
    if not np.array_equal(c.diagonal(),np.bincount(rows,minlength=m)):raise ValueError('df mismatch')
    if c.sum() != np.square(np.diff(off).astype(np.int64)).sum():raise ValueError('sum mismatch')
    if not np.allclose(g.sum(axis=1),c.diagonal(),rtol=1e-5):raise ValueError('weight mismatch')
    return c,g


def svd(g,df,n,dim=DIM):
    # G = X.T X with X_it = 1[tag t in i] / sqrt(tags in i).
    # Apply IDF, then approximate the top eigenspace of the weighted Gram.
    idf=(1+np.log((1+n)/(1+df))).astype(np.float32)
    g *= idf[:,None]
    g *= idf[None,:]
    rank=min(len(df),dim+48)
    rng=np.random.default_rng(SEED)
    q=rng.standard_normal((len(df),rank),dtype=np.float32)
    for _ in range(5):
        q=np.linalg.qr(g@q,mode='reduced')[0]
    h=q.T@(g@q)
    s,u=np.linalg.eigh((h+h.T)*.5)
    ev=s[::-1][:dim].clip(min=0)
    v=q@u[:,::-1][:,:dim].copy()
    residual=np.linalg.norm(g@v-v*ev)/np.linalg.norm(ev)
    e=v*np.sqrt(ev)
    e[df==0]=0
    e /= np.maximum(np.linalg.norm(e,axis=1,keepdims=True),1e-12)
    return e,v,idf, dict(dimensions=int(e.shape[1]),energy=float(ev.sum()/g.trace()),residual=float(residual))


def top(scores,k):
    # Select the maximum k, with a stable ascending tag-id order for boundary ties.
    k=min(scores.shape[1],k)
    cut=np.partition(scores,-k,axis=1)[:,-k]
    ids=np.empty((len(scores),k),np.int32)
    for i,(row,t) in enumerate(zip(scores,cut)):
        strict=np.flatnonzero(row>t)
        keep=np.concatenate([strict,np.flatnonzero(row==t)[:k-len(strict)]])
        ids[i]=keep[np.lexsort((keep,-row[keep]))]
    values=np.take_along_axis(scores,ids,axis=1)
    ids[values<=0]=-1
    values[values<=0]=0
    return ids,values


def ranker(c,g,n,skip):
    df=c.diagonal().copy()
    wdf=g.diagonal().copy()
    good=df>=MIN_DF
    m=len(df)
    stats={}
    results={}
    for name in METHODS:
        if name=='svd':
            e,v,idf,stats=svd(g,df,n)
            log('SVD',stats)
        it=np.full((m,K),-1,np.int32)
        scores=np.zeros((m,K),np.float32)
        for start in range(0,m,192):
            sl=slice(start,min(start+192,m))
            overlap=c[sl].astype(np.float32)
            a=df[sl,None].astype(np.float32)
            b=df[None,:].astype(np.float32)
            with np.errstate(divide='ignore',invalid='ignore'):
                if name=='npmi':
                    sim=np.log(overlap*n/(a*b))/np.log(n/overlap)
                elif name=='cosine':sim=overlap/np.sqrt(a*b)
                elif name=='jaccard':sim=overlap/(a+b-overlap)
                elif name=='weighted':
                    sim=g[sl]/np.sqrt(wdf[sl,None]*wdf[None,:])
                elif name=='svd':sim=e[sl]@e.T
                elif name=='blend':
                    # Require both signals and shrink unreliable associations.
                    pmi=np.log(overlap*n/(a*b))/np.log(n/overlap)
                    latent=e[sl]@e.T
                    sim=np.sqrt(np.maximum(pmi,0)*np.maximum(latent,0)*overlap/(overlap+20))
            sim[~good[sl],:]=0
            sim[:,~good]=0
            if name!='svd':sim[overlap<MIN_CO]=0
            for i,row in enumerate(sim):row[skip[start+i]]=0
            np.maximum(sim,0,out=sim)
            if not np.isfinite(sim).all():raise ValueError(name)
            it[sl],scores[sl]=top(sim,K)
        results[name]=(it,scores)
        log(name, 'queries',int((it[:,0]>=0).sum()))
    return results,e,v,idf,stats
