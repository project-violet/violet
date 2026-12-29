"""Stage 6. A local, auditable SQLite dictionary and offline explorer."""
import csv, json, sqlite3, sys, tempfile, unicodedata
from contextlib import closing
from pathlib import Path
from collections import Counter
from lex_graph import ROOT as GRAPH, DEFAULT, OLD, S4, load, read, compact, digest, pair
from lex_prepare import DATA
from lex_graph_score import export as score_graph
from tag_normalize import flatten, check_graph
from tag_engine import readonly

ROOT=DEFAULT/'lex-dictionary'
ROOT.mkdir(parents=True, exist_ok=True)
DB=ROOT/'lexicon.sqlite'
SPELLINGS={'도너츠':'도넛','색스연습':'섹스연습'}
SCHEMA="""
PRAGMA foreign_keys=ON;
CREATE TABLE concept(tag TEXT PRIMARY KEY, origin TEXT NOT NULL, active INTEGER NOT NULL);
CREATE TABLE lookup(word TEXT PRIMARY KEY,tag TEXT NOT NULL REFERENCES concept,reason TEXT NOT NULL,
                   original_tag TEXT NOT NULL, original_reason TEXT NOT NULL);
CREATE INDEX by_tag ON lookup(tag);
CREATE TABLE link(src TEXT REFERENCES concept,kind TEXT CHECK(kind IN ('broader','related','distinct')),
                  dst TEXT REFERENCES concept,origin TEXT,PRIMARY KEY(src,kind,dst),CHECK(src!=dst));
CREATE INDEX by_target ON link(dst);
CREATE TABLE evidence(word TEXT PRIMARY KEY, stage3 TEXT, review TEXT, cohort TEXT, state TEXT,
                      resolved TEXT REFERENCES concept, reason TEXT, spelling_candidates TEXT,
                      substring_candidates TEXT, spelling_review TEXT);
CREATE TABLE proposal(a TEXT,b TEXT,source TEXT,cos REAL,forward TEXT,reverse TEXT,review TEXT,
                      state TEXT,decision TEXT,direction TEXT,route TEXT,PRIMARY KEY(a,b));
CREATE TABLE occurrence(word TEXT PRIMARY KEY REFERENCES lookup, rank INTEGER UNIQUE,
                        works INTEGER, hits INTEGER, repeated_works INTEGER);
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
CREATE VIEW synonyms AS SELECT word,tag,reason FROM lookup WHERE reason IN ('동의어','기존 동의어');
"""


def checks(edges,lookup,protected):
    check_graph(edges)
    kinds={}
    for a,k,b in edges:
        if a==b:raise ValueError('Collapsed edge')
        before=kinds.setdefault(pair(a,b),k)
        if before!=k:raise ValueError(('Conflicting relations',a,b))
    for a,b in protected:
        if lookup.get(a,a)==lookup.get(b,b):
            raise ValueError(('Protected pair',a,b))
    if any(lookup.get(t)!=t for t in lookup.values()):raise ValueError('Unresolved target')


def assemble(proposals):
    forms,origins,old_edges,sample,new=load()
    original={w:t for w,(t,k) in forms.items()}
    prev_syn=read(OLD/'checks.json')['syn']
    assert all(original[w]==original[t] for w,t in prev_syn.items())
    reasons={w:('기존 동의어' if w in prev_syn else k) for w,(_,k) in forms.items()}
    aliases={w:t for w,t in original.items() if w!=t}
    new_edges=[]
    protected=[(a,b) for a,k,b in old_edges if k=='distinct']
    for row in proposals:
        if not row['apply']:continue
        k,a,b=row['apply']
        if k=='syn':
            if original.get(a)!=a or original.get(b)!=b or a in aliases:
                raise ValueError(('Alias conflict',a,b))
            aliases[a]=b
            reasons[a]='동의어'
        else:
            if a not in origins or b not in origins:raise ValueError(('Unknown endpoint',a,b))
            new_edges.append((a,k,b))
    reviewed=read(S4/'reviewed.json')
    for w,t in SPELLINGS.items():
        if reviewed.get(w)!=t or w in forms or t not in original:
            raise ValueError(('Spelling conflict',w,t))
        aliases[w]=t
        reasons[w]='4단계 표기'
    flat=flatten(aliases)
    def norm(w):return flat.get(w,w)
    mapped={w:norm(w) for w in reasons}
    links={}
    for source,edges in [('기존',old_edges),('5단계',new_edges)]:
        for a,k,b in edges:
            a,b=norm(a),norm(b)
            if k!='broader':a,b=pair(a,b)
            links.setdefault((a,k,b),source)
    checks(links,mapped,protected)
    targets=set(mapped.values())
    nodes=targets|{w for a,_,b in links for w in (a,b)}
    concepts=[(t,origins[t],int(t in targets)) for t in sorted(nodes)]
    lookup=[(w,t,reasons[w],*forms.get(w,('',''))) for w,t in sorted(mapped.items())]
    edges=[(*k,v) for k,v in sorted(links.items())]
    repair=read(S4/'stage4.json')
    if set(repair)!=set(sample):raise ValueError('Stage 3 / stage 4 words changed')
    evidence=[]
    for w,r in sample.items():
        item=repair[w]
        assert item['stage3']==r['pred']
        if r['group']=='repair':state='오타 대조군'
        elif w in mapped:state='사전 수록'
        elif w in reviewed:state='원형 미등록'
        elif item['pool']:state='교정 검토'
        elif r['pred']=='T':state='단독 제안'
        elif r['held']=='True':state='재확인 보류'
        elif r['pred']=='V':state='오타 의심'
        elif r['pred']=='F':state='파편'
        else:state='보류'
        evidence.append((w,r['pred'],r['ref'],r['group'],state,mapped.get(w),reasons.get(w,''),
                         compact(item['pool']),compact(item['trim']),reviewed.get(w,'')))
    details=[]
    for r in proposals:
        state=('대조군' if r['source']=='control' else '확인' if r['apply'] else
               '순서 불일치' if r['both']=='-' else '검토 불일치' if r['ref']!=r['both'] else '미적용')
        details.append((r['a'],r['b'],r['source'],r['cos'],r['forward'],r['reverse'],r['ref'],state,
                        compact(r['apply']),r['direction'],r['route']))
    occurrence=[]
    with (DATA/'ranked.tsv').open() as f:
        header=next(f).split()
        assert header==['score','term','works','hits','repeated_works']
        for rank,line in enumerate(f,1):
            _,w,works,hits,repeated=line.split()
            if w in mapped:occurrence.append((w,rank,int(works),int(hits),int(repeated)))
    stats=dict(old_forms=len(original)-len(new),old_concepts=len(set(original.values()))-len(new),
               stage3_added=len(new),stage4_added=len(SPELLINGS),concepts=len(targets),relation_only=len(nodes-targets),
               forms=len(lookup),synonyms=sum(k in ('기존 동의어','동의어') for k in reasons.values()),
               new_syn=sum(k=='동의어' for k in reasons.values()),edges=Counter(k for _,k,_,_ in edges),
               added=Counter(k for _,k,_,s in edges if s=='5단계'),states=Counter(r[4] for r in evidence),
               proposals=Counter(r[7] for r in details),source=digest(OLD/'lexicon.sqlite'),
               graph=digest(GRAPH/'evaluated.json'),stage4=digest(S4/'stage4.json'))
    stats.update(ranked=rank,matched_forms=len(occurrence),
                 matched_concepts=len({mapped[r[0]] for r in occurrence}))
    return stats,dict(concept=concepts,lookup=lookup,link=edges,evidence=evidence,proposal=details,occurrence=occurrence)


def validate(db):
    assert db.execute('pragma integrity_check').fetchone()==('ok',)
    assert not db.execute('pragma foreign_key_check').fetchall()
    assert db.execute('select count(*) from evidence').fetchone()[0]==2029
    assert not db.execute('select 1 from lookup a left join lookup b on a.tag=b.word where b.tag is null or b.tag!=a.tag').fetchone()
    lookup=dict(db.execute('select word,tag from lookup'))
    assert lookup['여친']=='여자친구' and lookup['전여친']!=lookup['여친']
    assert lookup['교사']!=lookup['선생님'] and lookup['여장부']!=lookup['여장']
    assert lookup['임신']=='임신' and lookup['도너츠']=='도넛'
    assert db.execute("select 1 from link where src='첫임신' and kind='broader' and dst='임신'").fetchone()
    assert not db.execute("select 1 from evidence where cohort='repair' and resolved is not null").fetchone()
    assert db.execute("select count(*) from proposal").fetchone()[0]==848


def write_db(path,stats,tables):
    with closing(sqlite3.connect(path)) as db:
        db.executescript(SCHEMA)
        for name,rows in tables.items():
            db.executemany('insert into '+name+' values ('+','.join(['?']*len(rows[0]))+')',rows)
        db.executemany('insert into metadata values(?,?)',[(k,compact(v)) for k,v in stats.items()])
        db.commit()
        validate(db)


def build():
    scores=score_graph()
    stats,tables=assemble(read(GRAPH/'evaluated.json'))
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        d=Path(tmp)
        write_db(d/DB.name,stats,tables)
        (d/'summary.json').write_text(compact(dict(stats=stats,scores=scores)))
        for name in ['lookup','synonyms','link','evidence','proposal','occurrence']:
            with closing(readonly(d/DB.name)) as db,(d/(name+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
                result=db.execute('select * from '+name)
                writer=csv.writer(f)
                writer.writerow([c[0] for c in result.description])
                writer.writerows(result)
        html=Path(__file__).with_name('lex_dictionary.html')
        if html.exists():
            data=compact(dict(stats=stats,scores=scores,**tables)).replace('<',r'\u003c')
            (d/'index.html').write_text(html.read_text().replace('__PAYLOAD__',data))
        for p in d.iterdir():p.replace(ROOT/p.name)
    return stats


def query(db,term):
    term=unicodedata.normalize('NFC',term.strip())
    row=db.execute('select tag,reason from lookup where word=?',(term,)).fetchone()
    node=row[0] if row else term
    return dict(word=term,tag=row[0] if row else None,reason=row[1] if row else None,
                forms=list(db.execute('select word,reason from lookup where tag=? order by word',(node,))),
                edges=list(db.execute('select src,kind,dst from link where src=? or dst=? order by kind,src,dst',(node,node))),
                evidence=db.execute('select state,spelling_review from evidence where word=?',(term,)).fetchone())


if __name__=='__main__':
    if len(sys.argv)==1:print(build())
    else:
        with closing(readonly(DB)) as db:
            for t in sys.argv[1:]:print(compact(query(db,t)))
