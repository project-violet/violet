import json
from compare import SEED, log, np
from works import Corpus, DEST, METHODS, complete_lists, editions, examples, metadata

def evaluate(c,meta,q,indices):
    # Average official tag Jaccard for comparable pairs and author/series Hit@10.
    vals=[]
    for p,col in zip(q,indices):
        a=meta[p]
        batch=[meta[int(k)] for k in col if k>=0]
        row=[]
        for t in (2,1):
            comparisons=[bool(b[t]&a[t]) for b in batch if b[t]]
            row.append(float(any(comparisons)) if a[t] else np.nan)
        tags=[len(b[3]&a[3])/len(b[3]|a[3]) for b in batch if b[3] and a[3]]
        row.append(np.mean(tags) if tags else np.nan)
        row.append(len(tags))
        vals.append(row)
    vals=np.array(vals)
    return dict(series_hit10=float(np.nanmean(vals[:,0])),artist_hit10=float(np.nanmean(vals[:,1])),
                mean_tag_jaccard=float(np.nanmean(vals[:,2])),eligible_series=int(np.isfinite(vals[:,0]).sum()),
                eligible_artists=int(np.isfinite(vals[:,1]).sum()),eligible_tag_queries=int(np.isfinite(vals[:,2]).sum()),
                comparable_pairs=int(vals[:,3].sum()))

def run():
    DEST.mkdir(exist_ok=True)
    c=Corpus()
    info=metadata(c)
    meta=examples(c,info)
    avoid=editions(c,info)
    pool=np.array([i for i,r in enumerate(meta) if r[3] and c.lens[i]>=5])
    rng=np.random.default_rng(SEED)
    queries=rng.choice(pool,6000,replace=False)
    log('queries',len(queries))
    ranked=c.retrieve(queries,METHODS,32)
    log('retrieval done')
    report={}
    for label,section in [('development',slice(0,2000)),('test',slice(2000,None))]:
        q=queries[section]
        table={}
        # Match retrieval eligibility, but do not select by metadata.
        eligible=np.flatnonzero(c.lens>=5)
        random_rows=[]
        for p in q:
            candidates=rng.choice(eligible,12,replace=False)
            random_rows.append([i for i in candidates if i!=p and i not in avoid.get(int(p),())][:10])
        table['random']=evaluate(c,meta,q,random_rows)
        for k,m in enumerate(METHODS):
            chosen=complete_lists(c,q,m,ranked[section,k],avoid)['index']
            table[m]=evaluate(c,meta,q,chosen)
        report[label]=table
        for name,r in table.items():log(label,name,*(round(r[key],4) for key in ['mean_tag_jaccard','series_hit10','artist_hit10']))
    report.update(total_metadata=len(info),eligible_pool=len(pool),seed=SEED,development_queries=2000,test_queries=4000)
    (DEST/'benchmark.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
if __name__=='__main__':run()
