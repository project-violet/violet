"""Build work neighbors from OCR only. Catalog metadata is for display and independent checks."""
from compare import ENGINE,HERE,SOURCE,load,log,np
from pathlib import Path
from contextlib import closing
import ctypes, os, tempfile, subprocess, sqlite3

V1=ENGINE/'lex-similarity-v1'
DEST=ENGINE/'lex-neighbors-v1'
CATALOG=Path(os.environ.get('VIOLET_CATALOG_PATH', '~/Library/Application Support/dev.violet.app/data.db')).expanduser()
HIT=np.dtype([('index','<i4'),('overlap','<i4'),('sparse','<f4'),('dense','<f4'),('score','<f4')])
METHODS={'binary':-1.,'tfidf':1.,'svd':0.,'mix40':.4,'mix65':.65}


class Corpus:
    def __init__(self,src=SOURCE,vectors=V1):
        self.ids,off,rows,self.tags,self.alias,self.links=load(src)
        self.src=src
        self.offsets=off
        self.rows=rows
        with np.load(vectors/'svd128.npz') as z:
            if self.tags!=z['tag'].tolist() or not np.array_equal(np.bincount(rows,minlength=len(self.tags)),z['works']):
                raise ValueError('Dictionary mismatch')
            df=z['works']
            idf=z['idf']
            basis=z['basis']
        self.df=df
        # Each distinct nonempty profile has one representative, the lowest work ID.
        unique={}
        group=np.full(len(self.ids),-1,np.int32)
        rep=[]
        for i,(a,b) in enumerate(zip(off,off[1:])):
            if a==b:continue
            key=rows[a:b].tobytes()
            g=unique.get(key)
            if g is None:
                g=len(rep)
                unique[key]=g
                rep.append(i)
            group[i]=g
        del unique
        self.rep=np.asarray(rep,dtype=np.int32)
        self.group=group
        selected=np.zeros(len(group),bool)
        selected[self.rep]=True
        self.values=rows[np.repeat(selected,np.diff(off))]
        self.lens=np.diff(off)[self.rep]
        self.off=np.r_[np.int32(0),self.lens.cumsum(dtype=np.int32)]
        self.weights=(idf*idf).astype(np.float32)
        self.n=len(rep)
        assert self.n and self.off[-1]==len(self.values) and self.lens.min()>0
        # Projection of the centered tag occurrences onto the existing 128 axes.
        proj=idf[:,None]*basis
        avg=(df.astype(np.float64)@proj/df.sum()).astype(np.float32)
        proj-=avg
        mat=np.zeros((self.n,basis.shape[1]),dtype=np.float32)
        for i in range(0,self.n,1536):
            j=min(self.n,i+1536)
            part=proj[self.values[self.off[i]:self.off[j]]]
            mat[i:j]=np.add.reduceat(part,self.off[i:j]-self.off[i],axis=0)
        norms=np.linalg.norm(mat,axis=1,keepdims=True)
        if not np.isfinite(norms).all() or np.min(norms)<1e-8:raise ValueError('Bad embedding')
        self.vectors=mat/norms
        log('corpus',len(group),'profiles',self.n,'candidate profiles',int((self.lens>=5).sum()))

    def tags_for(self,p):
        return self.values[self.off[p]:self.off[p+1]]

    def retrieve(self,q,methods,k):
        q=np.ascontiguousarray(q,np.int32)
        alphas=np.ascontiguousarray([METHODS[m] for m in methods],np.float32)
        assert len(q) and min(q)>=0 and max(q)<self.n and k>0
        result=np.empty((len(q),len(alphas),k),dtype=HIT)
        with tempfile.TemporaryDirectory() as tmp:
            dll=Path(tmp)/'rank.so'
            subprocess.run(['c++','-std=c++17','-pthread','-O3','-fPIC','-shared',HERE/'work_rank.cpp','-o',dll],check=True)
            lib=ctypes.CDLL(str(dll))
            i=ctypes.c_int; ptr=ctypes.c_void_p
            ia=np.ctypeslib.ndpointer(dtype=np.int32,ndim=1,flags='C_CONTIGUOUS')
            fa=np.ctypeslib.ndpointer(dtype=np.float32,flags='C_CONTIGUOUS')
            lib.make_index.argtypes=[i,i,ia,ia,fa]
            lib.make_index.restype=ptr
            lib.discard_index.argtypes=[ptr];lib.discard_index.restype=None
            lib.rank_block.argtypes=[ptr,i,ia,fa,fa,i,i,ptr];lib.rank_block.restype=None
            index=lib.make_index(self.n,len(self.tags),self.off,self.values,self.weights)
            try:
                for start in range(0,len(q),256):
                    batch=q[start:start+256]
                    sim=self.vectors[batch]@self.vectors.T
                    lib.rank_block(index,len(batch),batch,sim,alphas,len(alphas),k,result[start:].ctypes.data)
                    del sim
                    if start and start%10240==0:log('ranked',start,'of',len(q))
            finally:lib.discard_index(index)
        return result


def metadata(c,path=CATALOG):
    # No user history or preference tables. Use read-only catalog fields only.
    if not path.is_file():raise FileNotFoundError(path)
    def parts(s):
        return frozenset(t for t in (s or '').strip('|').split('|') if t and t.lower() not in {'n/a','unknown','original','original work','various','various artists','none'})
    result={}
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        for i in range(0,len(c.ids),750):
            ids=c.ids[i:i+750].tolist()
            query='select Id,Title,Artists,Series,Tags from HitomiColumnModel where Id in ('+','.join(['?']*len(ids))+')'
            for work,title,author,series,tags in db.execute(query,ids):
                result[work]=[title or '',parts(author),parts(series),parts(tags)]
    log('metadata',len(result))
    return result


def examples(c,info):
    return [info.get(int(c.ids[i]),('',frozenset(),frozenset(),frozenset())) for i in c.rep]


def filter_near(c,ranked,blocked,query,k=10):
    # A similar reprint should not occupy multiple slots in a single list.
    # First use the length ratio as an upper bound on binary Jaccard.
    keep=[]
    ban=set(blocked.get(int(query),()))
    for hit in ranked:
        j=int(hit['index'])
        if j<0 or j in ban:continue
        nj=int(c.lens[j])
        for old in keep:
            h=int(old['index'])
            nh=int(c.lens[h])
            if 100*min(nj,nh)<85*max(nj,nh):continue
            both=np.intersect1d(c.tags_for(j),c.tags_for(h),assume_unique=True).size
            if both*100>=85*(nj+nh-both):break
        else:
            keep.append(hit)
            ban.update(blocked.get(j,()))
            if len(keep)==k:break
    return keep


def editions(c,info):
    """Potential reprints. Title/author can only disqualify a pair, never raise its score."""
    import unicodedata
    from collections import defaultdict
    def norm(s):
        return ' '.join(unicodedata.normalize('NFKC',s).casefold().split())
    groups=defaultdict(set)
    for work,p in zip(c.ids,c.group):
        if p<0 or int(work) not in info:continue
        title,authors=info[int(work)][:2]
        title=norm(title)
        if not title or title in ('untitled','무제','n/a','unknown'):continue
        for a in authors:
            groups[title,norm(a)].add(int(p))
    bad=defaultdict(set)
    for dup in groups.values():
        if len(dup)>1:
            for i in dup:bad[i].update(dup-{i})
    return bad


def complete_lists(c,queries,method,first,avoid):
    out=np.zeros((len(queries),10),dtype=HIT)
    out['index']=-1
    todo=np.arange(len(queries))
    batch=first
    for depth in (32,256,2048):
        if not len(todo):break
        if depth>32:
            log('extend',method,'profiles',len(todo),'depth',depth)
            batch=c.retrieve(queries[todo],[method],depth)[:,0]
        missing=[]
        for i,row in zip(todo,batch):
            chosen=filter_near(c,row,avoid,queries[i])
            if chosen:out[i,:len(chosen)]=chosen
            if len(chosen)<10:missing.append(i)
        todo=np.array(missing,dtype=np.int32)
    if len(todo):raise ValueError((method,'short results',queries[todo[:5]],len(todo)))
    return out
