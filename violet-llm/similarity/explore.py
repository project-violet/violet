"""Offline six-way comparison. Only aggregate counts and tags enter the HTML."""
import argparse, base64, json, sqlite3, zlib
from contextlib import closing
from pathlib import Path
import numpy as np
from compare import ENGINE, HERE, METHODS, read_db

LIMIT = 20


def joint(db,a,b):
    lo,hi=sorted((int(a),int(b)))
    freq,packed=db.execute('select works, upper_zlib from tag where id=?',(lo,)).fetchone()
    if lo==hi:return freq
    row=np.frombuffer(zlib.decompress(packed),dtype='<u2')
    return int(row[hi-lo-1])


def write(root):
    stats=json.loads((root/'evaluation.json').read_text())
    with closing(read_db(root/'cooccurrence.sqlite')) as db:
        aliases=dict(db.execute('select form,tag from lookup a join tag t on t.id=a.tag where form<>name'))
    with np.load(root/'all.npz') as z:
        names=z['tags'].tolist()
        meta=dict(names=names,alias=aliases,df=z['df'].tolist(),keys=METHODS,stats=stats,limit=LIMIT)
        packed=np.zeros((len(METHODS),len(names),LIMIT,3),dtype='<u2')
        for i,k in enumerate(METHODS):
            packed[i,:,:,0]=z[k][:,:LIMIT]+1
            packed[i,:,:,1]=np.rint(z[k+'_scores'][:,:LIMIT].clip(0,1)*65535)
            packed[i,:,:,2]=z[k+'_co'][:,:LIMIT]
    template=(HERE/'explore.html').read_text()
    js=json.dumps(meta,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    (root/'index.html').write_text(template.replace('__META__',js).replace('__DATA__',base64.b64encode(packed).decode()))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=ENGINE/'lex-similarity-v1')
    p.add_argument('--pair',nargs=2)
    args=p.parse_args()
    if args.pair:
        with closing(read_db(args.output/'cooccurrence.sqlite')) as db:
            lookup=dict(db.execute('select form,tag from lookup'))
            if not set(args.pair)<=lookup.keys():p.error('Unknown tag or alias')
            print(joint(db,*(lookup[w] for w in args.pair)))
    else:write(args.output)
