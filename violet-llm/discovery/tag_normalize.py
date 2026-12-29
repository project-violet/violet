"""Versioned, reversible tag normalization for existing local OCR snapshots."""
from review_inputs import REVIEW as REVIEW_DIR
from collections import Counter,defaultdict
from contextlib import closing
from pathlib import Path
import hashlib,json,sqlite3,unicodedata,re
from tag_engine import DEFAULT,FINAL,DATA,HERE,read,compact,digest,readonly,concept_id

ROOT=DEFAULT/'normalized'
RULES=REVIEW_DIR/'tag_aliases.tsv'
SOURCES={'v3':DATA/'quality-v3/by-work.json','final':FINAL/'by-work.json',
         'recent':DEFAULT/'recheck35/by-work.json'}
LEVELS=('priority','standard','wide','review')
SCHEMA="""
CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT);
CREATE TABLE concept(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,category TEXT);
CREATE TABLE form(word TEXT PRIMARY KEY,concept INTEGER REFERENCES concept(id),reason TEXT);
CREATE TABLE relation(src INTEGER REFERENCES concept(id),kind TEXT,dst INTEGER REFERENCES concept(id),
PRIMARY KEY(src,kind,dst));
CREATE TABLE work(dataset TEXT,work INTEGER,PRIMARY KEY(dataset,work));
CREATE TABLE original(dataset TEXT,work INTEGER,seq INTEGER,level INTEGER,raw TEXT,payload TEXT,
 PRIMARY KEY(dataset,work,seq),FOREIGN KEY(dataset,work) REFERENCES work);
CREATE VIEW mapped AS SELECT o.*,f.concept,c.name,f.reason FROM original o JOIN form f
 ON o.raw=f.word JOIN concept c ON c.id=f.concept;
CREATE TABLE assignment(dataset TEXT,work INTEGER,concept INTEGER REFERENCES concept(id),
 level INTEGER,PRIMARY KEY(dataset,work,concept),FOREIGN KEY(dataset,work) REFERENCES work);
CREATE INDEX by_tag ON assignment(dataset,concept,level,work);
CREATE INDEX by_original ON original(dataset,raw,work);
CREATE TABLE suggestion(word TEXT,target TEXT,reason TEXT,PRIMARY KEY(word,target));
"""

def clean(w):
    return ' '.join(unicodedata.normalize('NFC',w).split())

def flatten(edges):
    final={}
    for start in edges:
        cur=start
        seen=set()
        while cur in edges:
            if cur in seen:raise ValueError(f'Alias cycle: {start}')
            seen.add(cur)
            cur=edges[cur]
        final[start]=cur
    return final

def dictionary(db,rules=RULES):
    cat=dict(db.execute('select name,category from concept'))
    edges={};reason={};relations=[];pending=[]
    def link(a,b,k):
        if a==b:return
        if a in edges and edges[a]!=b:raise ValueError((a,edges[a],b))
        edges[a]=b
        reason[a]=k
    for a,b,kind in db.execute('select word,name,kind from form f join concept c on f.concept=c.id'):
        if kind in ('legacy','spelling'):
            pending.append((a,b,kind))
        else:link(a,b,'existing')
    for line in rules.read_text().splitlines():
        if not line.strip() or line.startswith('#'):continue
        kind,b,words=line.split('\t')
        for a in words.split():
            if kind=='particle':link(a+b,a,kind)
            elif kind=='alias':link(a,b,kind)
            elif kind in ('broader','related','distinct'):relations.append((a,kind,b))
            else:raise ValueError(kind)
    return cat,flatten(edges),reason,relations,pending

def records(dataset,doc):
    if dataset=='recent':
        if set(doc)-set(LEVELS):raise ValueError('Unknown tier')
        for i,k in enumerate(LEVELS):
            for r in doc.get(k,[]):yield i,r['tag'],r
    else:
        for t in doc:yield 0,t,t

def check_graph(relations):
    graph=defaultdict(set)
    for a,k,b in relations:
        if a==b:raise ValueError(f'Relation collapsed: {a}')
        if k=='broader':graph[a].add(b)
    done=set()
    def visit(a,path):
        if a in path:raise ValueError('Hierarchy cycle')
        if a in done:return
        for b in graph[a]:visit(b,path|{a})
        done.add(a)
    for a in list(graph):visit(a,set())

def phonetic(word):
    if not re.fullmatch('[가-힣]{3,8}',word):return
    key=[]
    for char in word:
        n=ord(char)-0xac00
        key.extend([n//588,n//28%21,n%28])
    for i in range(len(key)):yield i,tuple(key[:i]+key[i+1:])

def suggest(names,counts,known,blocked):
    # One different jamo is only a review hint. No graph edge is inferred.
    index=defaultdict(list)
    for t in names:
        for key in phonetic(t):index[key].append(t)
    pairs={}
    for word in counts:
        for key in phonetic(word):
            for target in index[key]:
                if word==target or frozenset((word,target)) in blocked:continue
                if (target in known,counts[target],target)>(word in known,counts[word],word):
                    pairs[word,target]='jamo'
    return pairs

def assign(db,k):
    db.execute('insert into assignment select dataset,work,concept,min(level) from mapped where dataset=? group by dataset,work,concept',(k,))

def build():
    with closing(readonly(DEFAULT/'engine.sqlite')) as src:
        cat,aliases,reason,links,pending=dictionary(src)
    def norm(w):return aliases.get(clean(w),clean(w))
    links=[(norm(a),k,norm(b)) for a,k,b in links]
    check_graph(links)
    docs={k:read(p) for k,p in SOURCES.items()}
    raw={t for k,d in docs.items() for row in d.values() for _,t,_ in records(k,row)}
    names={norm(t) for t in set(cat)|set(aliases)|raw}|{t for a,k,b in links for t in (a,b)}
    forms=sorted(names|set(cat)|set(aliases)|raw)
    outdir=ROOT
    outdir.mkdir(exist_ok=True,parents=True)
    ident=hashlib.sha256(compact([digest(Path(__file__)),digest(RULES),sorted(cat.items()),sorted(aliases.items()),
                                  sorted(pending),[digest(p) for p in SOURCES.values()]]).encode()).hexdigest()[:16]
    dest=outdir/(ident+'.sqlite')
    tmp=outdir/(ident+'.tmp')
    if tmp.exists():raise FileExistsError(tmp)
    with closing(sqlite3.connect(tmp)) as db:
        db.execute('pragma foreign_keys=ON')
        db.executescript(SCHEMA)
        db.execute("insert into meta values ('version',?)",(ident,))
        db.executemany('insert into concept values(?,?,?)',[(concept_id(t),t,cat.get(t,'미분류')) for t in sorted(names)])
        db.executemany('insert into form values(?,?,?)',[(w,concept_id(norm(w)),reason.get(clean(w),'exact' if w==clean(w) else 'unicode')) for w in forms])
        db.executemany('insert into relation values(?,?,?)',[(concept_id(a),k,concept_id(b)) for a,k,b in links])
        stats={}
        for k,d in docs.items():
            data=[(k,int(w),j,l,t,compact(obj)) for w,row in d.items()
                  for j,(l,t,obj) in enumerate(records(k,row))]
            db.executemany('insert into work values(?,?)',[(k,int(w)) for w in d])
            db.executemany('insert into original values(?,?,?,?,?,?)',data)
            assign(db,k)
            n,types,changed=db.execute('select count(*),count(distinct raw),sum(raw!=name) from mapped where dataset=?',(k,)).fetchone()
            count,new=db.execute('select count(*),count(distinct concept) from assignment where dataset=?',(k,)).fetchone()
            assert n==len(data)
            stats[k]=dict(works=len(d),raw=n,types=types,renamed=changed,normalized=count,unique=new,duplicates=n-count)
        counts=Counter(dict(db.execute('select name,count(*) from mapped group by name')))
        blocked={frozenset((a,b)) for a,k,b in links}
        pairs=suggest(names,counts,set(cat),blocked)
        pairs.update({(w,norm(t)):k for w,t,k in pending if w in raw and w==norm(w) and w!=norm(t) and frozenset((w,norm(t))) not in blocked})
        db.executemany('insert into suggestion values(?,?,?)',[(a,b,k) for (a,b),k in sorted(pairs.items())])
        db.commit()
        assert not db.execute('pragma foreign_key_check').fetchall()
        assert db.execute('pragma quick_check').fetchone()==('ok',)
    tmp.replace(dest)
    summary=dict(version=ident,datasets=stats,aliases=len(aliases),relations=Counter(k for a,k,b in links),review=len(pairs))
    (ROOT/'summary.json').write_text(json.dumps(summary,indent=2))
    print(summary)
    return dest

if __name__=='__main__':build()
