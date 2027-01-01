"""Batch build. Uses a new folder for each run and never modifies the input DB."""
from compare import (ENGINE, SOURCE, MIN_CO, compile_gram, load, log, matrices, nested,
                     partition, ranker)
from contextlib import closing
from pathlib import Path
import argparse, json, sqlite3, tempfile, zlib
import numpy as np

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source',type=Path,default=SOURCE)
parser.add_argument('--output',type=Path,default=ENGINE/'lex-similarity-v1')
args=parser.parse_args()
root=args.output
root.mkdir(exist_ok=False,parents=True)
ids,off,rows,tags,lookup,links=load(args.source)
skip=nested(lookup,len(tags))
train,test=partition(off,rows)
log('loaded',len(tags),len(rows),'train',train.sum(),'test groups',len(test),'dropped substring',sum(len(v)-1 for v in skip)//2)
with tempfile.TemporaryDirectory() as tmp:
    fn=compile_gram(tmp)
    for mode in ['train','all']:
        sizes=np.diff(off)
        if mode=='train':
            arr=rows[np.repeat(train,sizes)]
            offsets=np.r_[np.int32(0),np.cumsum(sizes[train],dtype=np.int32)]
        else:arr=rows;offsets=off
        c,g=matrices(fn,offsets,arr,len(tags))
        df=c.diagonal().copy()
        log(mode,'pairs',int((c.sum()-len(arr))//2),'unique',int((np.count_nonzero(c)-np.count_nonzero(df))//2))
        results,e,v,idf,stats=ranker(c,g,len(offsets)-1,skip)
        arrays=dict(df=df,embedding=e,tags=np.array(tags),basis=v,idf=idf)
        for name,(it,scores) in results.items():
            arrays[name]=it
            arrays[name+'_scores']=scores
            arrays[name+'_co']=np.where(it<0,0,c[np.arange(len(df))[:,None],it])
        np.savez_compressed(root/(mode+'.npz'),**arrays)
        if mode=='all':
            np.savez_compressed(root/'svd128.npz',tag=arrays['tags'],works=df,vector=e,basis=v,idf=idf)
        stats.update(works=len(offsets)-1,pairs=int((c.sum()-len(arr))//2),
                     distinct_pairs=int((np.count_nonzero(c)-np.count_nonzero(df))//2),
                     frequent_pairs=int(((c>=MIN_CO).sum()-(df>=MIN_CO).sum())//2))
        (root/(mode+'.json')).write_text(json.dumps(stats))
        if mode=='all':
            # All off-diagonal values fit uint16 if second-highest df fits.
            assert sorted(df)[-2]<65536
            with closing(sqlite3.connect(root/'cooccurrence.sqlite')) as db:
                db.execute('create table tag(id integer primary key, name text unique, works integer, upper_zlib blob)')
                db.executemany('insert into tag values(?,?,?,?)',(
                    (i,t,int(df[i]),zlib.compress(c[i,i+1:].astype('<u2').tobytes(),1))
                    for i,t in enumerate(tags)))
                db.execute('create table lookup(form text primary key,tag integer)')
                db.executemany('insert into lookup values(?,?)',lookup.items())
                db.commit()
        del c,g,results,arrays,e
        log(mode,'done')
