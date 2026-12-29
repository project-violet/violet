"""Exact ranking for every nonempty tag set. All editions point at the same ranked row."""
import json
from works import Corpus,metadata,editions,DEST,log,complete_lists,np,HIT
MODES=['mix65','tfidf','svd']


def main():
    DEST.mkdir(exist_ok=True)
    c=Corpus()
    avoid=editions(c,metadata(c))
    matrix=c.retrieve(np.arange(c.n,dtype=np.int32),MODES,32)
    log('all candidates completed')
    best=np.zeros((c.n,len(MODES),10),dtype=HIT)
    best['index']=-1
    skipped=[]
    for mi,m in enumerate(MODES):
        best[:,mi]=complete_lists(c,np.arange(c.n,dtype=np.int32),m,matrix[:,mi],avoid)
        changed=int((best[:,mi]['index']!=matrix[:,mi,:10]['index']).any(axis=1).sum())
        b=best[:,mi]
        ix=b['index']
        assert all(not set(ix[p].tolist())&avoid[p] for p in avoid)
        assert not (ix==np.arange(c.n)[:,None]).any()
        assert (ix>=0).all()
        assert (c.lens[ix]>=5).all()
        assert (100*b['overlap']<85*(c.lens[ix]+c.lens[:,None]-b['overlap'])).all()
        assert np.isfinite(b['score']).all() and (np.diff(b['score'],axis=1)<=0).all()
        skipped.append(changed)
        log(m,'changed lists',changed,'mean overlap',float(b['overlap'].mean()))
    np.savez_compressed(DEST/'neighbors.npz',modes=np.array(MODES),work_id=c.ids,profile=c.group,
                        representative=c.ids[c.rep],ranked=best)
    log('stored',best.shape)
    stats=dict(works=len(c.ids),tagged=int((c.group>=0).sum()),empty=int((c.group<0).sum()),
               low_evidence=int(((np.diff(c.offsets)>0)&(np.diff(c.offsets)<5)).sum()),
               profiles=c.n,collapsed=int((c.group>=0).sum()-c.n),candidate_profiles=int((c.lens>=5).sum()),
               possible_reprints=len(avoid),modes=MODES,changed_lists=dict(zip(MODES,skipped)),topk=10)
    (DEST/'coverage.json').write_text(json.dumps(stats,indent=2))
if __name__=='__main__':main()
