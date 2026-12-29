"""Reuse the exact local embedding runtime and the existing 9,909 vectors."""
from lex_prepare import ROOT,DEFAULT,read,save
import relation_embed
import numpy as np

def run():
    names=[r[0] for r in read(ROOT/'tags.json')]
    relation_embed.OUT=ROOT
    relation_embed.embed()
    db=DEFAULT/'relations500'
    ref=[r[0] for r in read(db/'tags.json')]
    y=np.load(db/'vectors.npy')
    x=np.load(ROOT/'vectors.npy')
    assert x.shape==(len(names),1024) and y.shape==(len(ref),1024)
    matches={}
    for i in range(0,len(x),128):
        for t,s in zip(names[i:i+128],x[i:i+128]@y.T):
            top=np.argpartition(-s,10)[:10]
            matches[t]=[[ref[j],round(float(s[j]),5)] for j in sorted(top,key=lambda j:-s[j]) if ref[j]!=t][:8]
    save('neighbors.json',matches)
if __name__=='__main__':run()
