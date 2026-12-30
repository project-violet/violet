"""Build a local, self-contained explorer and compact review DB; no network."""
import argparse, base64, csv, json, sqlite3
from contextlib import closing
from works import Corpus, V1, HERE, DEST, log, metadata, np, editions
from cluster import unit,MIN_DF
import tag_map

CONFIGS=[(96,True),(192,True),(320,False)]


def groups(c):
    with np.load(V1/'svd128.npz') as z:
        emb=z['vector']
    out={}
    for k,center in CONFIGS:
        x=unit(emb-emb[c.df>=MIN_DF].mean(axis=0)) if center else emb
        with np.load(DEST/f'centers-{k}-{int(center)}.npz') as z:
            labels=z['labels']
            sim=x@z['centers'].T
        margin=np.sort(sim,axis=1)
        margin=margin[:,-1]-margin[:,-2]
        confidence=sim[np.arange(len(c.tags)),labels]
        groups=[]
        for j in range(k):
            mem=np.flatnonzero(labels==j)
            # A descriptive label uses representative tag words, not generated claims.
            order=mem[np.argsort(-confidence[mem]-.04*np.log(c.df[mem]),kind='stable')]
            key=[]
            for i in order:
                t=c.tags[i]
                if c.df[i]>=MIN_DF and not any(t in s or s in t for s in key):key.append(t)
                if len(key)==3:break
            groups.append(dict(label=' · '.join(key),members=order.tolist()))
        out[str(k)]=dict(labels=labels.tolist(),groups=groups)
        if k==192:
            with (DEST/'tag-clusters.csv').open('w',encoding='utf-8-sig',newline='') as f:
                dest=csv.writer(f)
                dest.writerow(['태그','작품 수','군집 번호','군집 대표어','중심 유사도','차순위와의 차이','상태'])
                for j,g in enumerate(groups):
                    for i in g['members']:
                        dest.writerow([c.tags[i],c.df[i],j+1,g['label'],float(confidence[i]),float(margin[i]),
                                       '표본 부족' if c.df[i]<MIN_DF else '배정'])
                for i in np.flatnonzero(c.df==0):dest.writerow([c.tags[i],0,'','','','','미출현'])
            out[str(k)]['uncertain']=int(((margin<.025)&(c.df>=MIN_DF)).sum())
    return out


def read(name):
    return json.loads((DEST/(name+'.json')).read_text())


def database(c,info,ranked,modes,cluster):
    tmp=DEST/'explore.partial.sqlite'
    if tmp.exists():raise FileExistsError(tmp)
    with closing(sqlite3.connect(tmp)) as db:
        db.executescript("""
        CREATE TABLE work(id INTEGER PRIMARY KEY, profile INTEGER, tags INTEGER, title TEXT, artists TEXT);
        CREATE TABLE neighbor(profile INTEGER, mode TEXT, position INTEGER, candidate INTEGER, score REAL,
            shared INTEGER, tfidf REAL, latent REAL, PRIMARY KEY(profile,mode,position)) WITHOUT ROWID;
        CREATE TABLE tag(id INTEGER PRIMARY KEY,name TEXT UNIQUE,works INTEGER,cluster INTEGER,description TEXT);
        CREATE TABLE lookup(word TEXT PRIMARY KEY, tag INTEGER);
        CREATE VIEW recommendations AS SELECT w.id AS source, n.mode, n.position,n.candidate, n.score,
            n.shared, n.tfidf,n.latent FROM work w JOIN neighbor n ON n.profile=w.profile;
        """)
        db.executemany('insert into work values(?,?,?,?,?)',(
            (int(w),int(g) if g>=0 else None,int(n),name,artist)
            for w,g,n,(name,artist) in zip(c.ids,c.group,np.diff(c.offsets),info)))
        db.executemany('insert into lookup values(?,?)',c.alias.items())
        db.executemany('insert into tag values(?,?,?,?,?)',(
            (i,t,int(c.df[i]),label+1 if label>=0 else None,
             cluster['groups'][label]['label'] if label>=0 else None)
            for i,(t,label) in enumerate(zip(c.tags,cluster['labels']))))
        recs=c.ids[c.rep]
        for p,batch in enumerate(ranked):
            db.executemany('insert into neighbor values(?,?,?,?,?,?,?,?)',(
                (p,modes[mode],j+1,int(recs[ix]),score,count,sparse,dense)
                for mode,a in enumerate(batch) for j,(ix,count,sparse,dense,score) in enumerate(a.tolist())))
        db.commit()
        if db.execute('pragma quick_check').fetchone()[0]!='ok':raise ValueError('DB check failed')
    tmp.replace(DEST/'explore.sqlite')


def payload(c,info,ranked,modes,clusters):
    meta=dict(tags=c.tags,aliases={k:v for k,v in c.alias.items() if k!=c.tags[v]},df=c.df.tolist(),
              ids=c.ids.tolist(),profiles=c.group.tolist(),reps=c.rep.tolist(),meta=info,
              offsets=c.off.tolist(),clusters=clusters,modes=modes,summary=read('coverage'),metrics=read('benchmark'))
    (DEST/'catalog-data.json').write_text(json.dumps(meta,ensure_ascii=False,separators=(',',':')))
    assert c.n<2**17 and len(c.tags)<65536 and (ranked['index']>=0).all()
    # Neighbors occupy one little-endian word each, with a 17-bit profile and a 15-bit display score.
    code=(ranked['index'].astype('<u4') | (np.rint(ranked['score'].clip(0,1)*32767).astype('<u4')<<17))
    with (DEST/'catalog-data.bin').open('wb') as f:
        f.write(code.astype('<u4',copy=False).tobytes())
        f.write(c.values.astype('<u2').tobytes())


def render():
    info=(DEST/'catalog-data.json').read_text()
    if (DEST/'tag-map.npz').is_file():
        catalog=json.loads(info)
        atlas=tag_map.embed(catalog['tags'],catalog['df'],DEST/'tag-map.npz',catalog['clusters'])
        del catalog
    else:
        atlas=''
    info=info.replace('<',r'\u003c').replace('&',r'\u0026')
    a,b=(HERE/'works.html').read_text().split('__BINARY__')
    with (DEST/'index.partial.html').open('wb') as f:
        f.write(a.encode())
        f.write(base64.b64encode((DEST/'catalog-data.bin').read_bytes()))
        f.write(b.replace('<!-- TAG_MAP -->',atlas).replace('__CATALOG__',info).encode())
    (DEST/'index.partial.html').replace(DEST/'index.html')
    for ext in ('bin','json'):
        (DEST/('catalog-data.'+ext)).unlink()


def generate(html_only=False):
    c=Corpus()
    records=metadata(c)
    info=[]
    for w in c.ids:
        row=records.get(int(w),('',[]))
        info.append([row[0],' · '.join(sorted(row[1]))])
    with np.load(DEST/'neighbors.npz') as z:
        assert np.array_equal(z['work_id'],c.ids) and np.array_equal(z['profile'],c.group)
        ranked=z['ranked']
        modes=z['modes'].tolist()
    for p,ban in editions(c,records).items():
        assert not ban.intersection(ranked['index'][p].ravel().tolist())
    clusters=groups(c)
    log('clusters',[(k,len(v['groups'])) for k,v in clusters.items()])
    if not html_only:
        database(c,info,ranked,modes,clusters['192'])
    payload(c,info,ranked,modes,clusters)
    log('Explorer payload complete')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--html-only',action='store_true',help='Reuse rankings and skip the SQLite export')
    generate(parser.parse_args().html_only)
    render()
