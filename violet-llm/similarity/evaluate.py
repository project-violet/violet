"""Compare neighbor retrieval and reconstruction on distinct held-out tag sets."""
import argparse, json
from pathlib import Path
import numpy as np
from compare import ENGINE, SOURCE, K, SEED, METHODS, MIN_DF, MIN_CO, load, log, nested, partition


def prepare(off,rows,idx,skip,df):
    rng=np.random.default_rng(SEED)
    queries=[]
    for w in idx:
        arr=rows[off[w]:off[w+1]]
        if len(arr)<5:continue
        perm=rng.permutation(arr)
        k=max(1,round(len(arr)*.2))
        hide,visible=perm[:k],perm[k:]
        # Do not give credit for recovering a label via a longer or shorter form.
        banned=np.unique(np.concatenate([skip[t] for t in visible]))
        targets=np.setdiff1d(hide[df[hide]>=MIN_DF],banned,assume_unique=True)
        if targets.size:
            queries.append((visible,banned,targets))
    return queries


def top10(scores,df):
    cutoff=np.partition(scores,-10)[-10]
    candidates=np.flatnonzero(scores>=cutoff)
    return candidates[np.lexsort((candidates,-df[candidates],-scores[candidates]))[:10]]


def fold_in(queries,basis,idf):
    # Xv V V^T / IDF. The visible work norm scales every candidate equally.
    # Apply the projection in batches without materializing an entire prediction matrix.
    decoder=(basis/idf[:,None]).T.copy()
    encoder=basis*idf[:,None]
    for start in range(0,len(queries),256):
        batch=queries[start:start+256]
        z=np.stack([encoder[v].sum(axis=0) for v,_,_ in batch])
        yield from (z@decoder)


def measure(queries,df,train_n,ids=None,weights=None,predictions=None):
    eligible=df>=MIN_DF
    popular=df.astype(float)
    popular[~eligible]=-1
    rare=df<train_n*.01
    discounts=1/np.log2(np.arange(2,12))
    sums=np.zeros((len(queries),7))
    for i,(visible,banned,targets) in enumerate(queries):
        if predictions is not None:
            scores=next(predictions)
            scores[~eligible]=-np.inf
        elif ids is None:
            scores=popular.copy()
        else:
            votes=ids[visible].ravel()
            keep=votes>=0
            scores=np.bincount(votes[keep],weights=weights[visible].ravel()[keep],minlength=len(df))
            scores[~eligible]=-1
        scores[banned]=-np.inf
        chosen=top10(scores,df)
        relevant=np.isin(chosen,targets,assume_unique=True)
        hit=relevant.sum()
        sums[i]=(hit/len(targets),hit>0,discounts[relevant].sum()/discounts[:len(targets)].sum(),
                 hit,rare[chosen[relevant]].sum(),df[chosen].mean(),rare[chosen].mean())
    recall,hr,ndcg,_,_,mean_freq,rare_share=sums.mean(axis=0)
    total=sum(len(t) for _,_,t in queries)
    low=sum(int(rare[t].sum()) for _,_,t in queries)
    return dict(recall10=recall,hit10=hr,ndcg10=ndcg,micro_recall10=sums[:,3].sum()/total,
                rare_recall10=sums[:,4].sum()/low,rare_count=low,targets=total,
                mean_recommended_df=mean_freq,rare_share=rare_share),sums[:,0]


def known_pairs(links,skip,df):
    return [(a,b,k) for a,b,k in links if k in ('broader','related') and
            min(df[a],df[b])>=MIN_DF and a not in skip[b]]


def relationships(pairs,ids):
    out={}
    for kind in ['all','related','broader']:
        directions=[(i,j) for a,b,k in pairs if kind in ('all',k) for i,j in [(a,b),(b,a)]]
        ranks=[]
        for i,j in directions:
            hit=np.flatnonzero(ids[i]==j)
            ranks.append(int(hit[0])+1 if len(hit) else 0)
        out[kind]=dict(directions=len(ranks),found10=sum(0<x<=10 for x in ranks),
                    found50=sum(x>0 for x in ranks),mrr50=sum(1/x for x in ranks if x)/max(len(ranks),1))
    return out


def run(root,source):
    ids,off,rows,tags,lookup,links=load(source)
    train,test=partition(off,rows)
    skip=nested(lookup,len(tags))
    stats={'all':json.loads((root/'all.json').read_text()),'train':json.loads((root/'train.json').read_text())}
    with np.load(root/'train.npz') as z:
        df=z['df']
        assert tags==z['tags'].tolist()
        assert np.array_equal(df,np.bincount(rows[np.repeat(train,np.diff(off))],minlength=len(tags)))
        queries=prepare(off,rows,test,skip,df)
        pairs=known_pairs(links,skip,df)
        stats.update(heldout=int((~train).sum()),unique_test=int(len(test)),queries=len(queries),
                     known_pairs=len(pairs),matched=int((df>0).sum()),seed=SEED,
                     min_train_works=MIN_DF,min_overlap=MIN_CO,neighbors=K,
                     nested_pairs=sum(len(v)-1 for v in skip)//2)
        metrics={}
        for name in ['popular',*METHODS,'projection']:
            support=(z[name],z[name+'_scores']) if name in METHODS else ()
            pred=fold_in(queries,z['basis'],z['idf']) if name=='projection' else None
            met,recalls=measure(queries,df,train.sum(),*support,predictions=pred)
            if name=='popular':baseline=recalls
            else:
                if support:met['links']=relationships(pairs,support[0])
                diff=recalls-baseline
                err=1.96*np.std(diff,ddof=1)/np.sqrt(len(diff))
                met['paired_recall_delta_ci95']=[diff.mean()-err,diff.mean()+err]
            metrics[name]=met
            log(name, 'recall@10 %.3f%%, rare %.3f%%, hit %.3f%%'%(100*met['recall10'],100*met['rare_recall10'],100*met['hit10']),met.get('links',{}).get('all'))
    stats['methods']=metrics
    with np.load(root/'all.npz') as z:
        df=z['df']
        stats.update(all_matched=int((df>0).sum()),query_tags=int((df>=MIN_DF).sum()),
                     tags=len(df),forms=len(lookup),assignments=int(df.sum()))
        for name in METHODS:
            ix=z[name][:,:10]
            stats['methods'][name].update(query_coverage=int((ix[:,0]>=0).sum()),
                median_neighbor_df=float(np.median(df[ix[ix>=0]])),
                distinct_neighbors=int(np.unique(ix[ix>=0]).size))
    (root/'evaluation.json').write_text(json.dumps(stats,indent=2,ensure_ascii=False,allow_nan=False)+'\n')
    log('queries',len(queries),'targets',metrics['popular']['targets'],'reference pairs',len(pairs))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=SOURCE)
    parser.add_argument('--output',type=Path,default=ENGINE/'lex-similarity-v1')
    args=parser.parse_args()
    run(args.output,args.source)
