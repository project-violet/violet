"""A separate experiment overlay for exact lookup. No fuzzy query expansion."""
from review_inputs import REVIEW as REVIEW_DIR
from lex_prepare import ROOT,DEFAULT,PLAN,read,save,compact,dictionaries,Counter,SEED
from tag_normalize import flatten,check_graph
from lex_score import build
from contextlib import closing
from pathlib import Path
import csv,sqlite3,sys

SQL="""
PRAGMA foreign_keys=ON;
CREATE TABLE concept(tag TEXT PRIMARY KEY,origin TEXT NOT NULL);
CREATE TABLE lookup(word TEXT PRIMARY KEY,tag TEXT NOT NULL REFERENCES concept,reason TEXT NOT NULL);
CREATE TABLE link(src TEXT REFERENCES concept,kind TEXT,dst TEXT REFERENCES concept,PRIMARY KEY(src,kind,dst));
CREATE TABLE sample(word TEXT PRIMARY KEY,cohort TEXT,arms TEXT,probe TEXT,rank INTEGER,works INTEGER,
 noun INTEGER,nearby TEXT,model TEXT,review TEXT,review_target TEXT,status TEXT);
CREATE TABLE proposal(a TEXT,b TEXT,method TEXT,prediction TEXT,state TEXT,PRIMARY KEY(a,b,method));
CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
CREATE INDEX by_name ON lookup(tag);
"""
def manual():
    path=REVIEW_DIR.joinpath('lex_confirmed.tsv')
    if not path.exists():return []
    with path.open() as f:return [line.strip().split('\t') for line in f if line.strip() and not line.startswith('#')]

def index(rows,pairs,forms,normal,links,approved):
    base={w:t for w,(t,k) in forms.items() if k not in ('legacy','spelling')}
    names={t for t,k in forms.values()}
    for t in names:base.setdefault(t,t)
    base.update(normal)
    for t in normal.values():base.setdefault(t,t)
    reasons={w:('기존 대표어' if w==t else '기존 표기') for w,t in base.items()}
    hits={w for w,r in rows.items() if r['pred']=='T' and r['ref']=='T' and r['probe']!='repair'}
    for t in sorted(hits):
        if t not in base:
            base[t]=t;reasons[t]='신규 대표어'
    for kind,a,b in approved:
        if a not in rows or not rows[a]['pred'] or a in normal or (a in forms and forms[a][0]!=a) or b not in base or a==b:
            raise ValueError(('unsafe or unknown manual mapping',kind,a,b))
        if kind not in ('오타','동의어','표기'):raise ValueError(kind)
        if reasons.get(a) in ('오타','동의어','표기'):raise ValueError('conflicting decision')
        base[a]=b;reasons[a]=kind
    flat=flatten({w:t for w,t in base.items() if w!=t})
    mapped={w:flat.get(w,w) for w in base}
    check_graph([(mapped.get(a,a),k,mapped.get(b,b)) for a,k,b in links])
    assert all(mapped[t]==t for t in mapped.values())
    for t,r in rows.items():
        if r['probe']=='repair':status='교정 대조군'
        elif not r['pred']:status='대기'
        elif t in mapped and reasons[t] in ('오타','동의어','표기'):status=reasons[t]
        elif t in hits:status=reasons[t]
        elif r['pred']=='T':status='단독 제안'
        elif r['ref']=='T':status='미선택'
        elif r['ref']=='V' or r['pred']=='V':status='교정 검토'
        elif r['pred']=='F':status='파편'
        else:status='보류'
        r.update(status=status,canonical=mapped.get(t,''))
    suggestions=[]
    for p in pairs:
        for a,b,method in p['links']:
            state='대조군' if method in ('fixes','syn','distinct') else (
                '기등록' if mapped.get(a,a)==mapped.get(b,b) and a not in {x for _,x,_ in approved}
                else '확인' if mapped.get(a,a)==mapped.get(b,b) else '검토')
            suggestions.append([a,b,method,p['pred'],state])
    return mapped,reasons,suggestions

def export():
    stats=build()
    forms,normal,links=dictionaries()
    rows=read(ROOT/'scored.json')
    pairs=read(ROOT/'pairs.json')
    mapped,reasons,suggestions=index(rows,pairs,forms,normal,links,manual())
    stats['result']=Counter(r['status'] for r in rows.values())
    stats['active_concepts']=len(set(mapped.values()))
    edges=[(mapped.get(a,a),kind,mapped.get(b,b)) for a,kind,b in links]
    nodes=set(mapped.values()) | {t for a,_,b in edges for t in (a,b)}
    stats['relation_only']=len(nodes)-stats['active_concepts']
    stats['new_by_group']=Counter(r['group'] if not r['probe'] else r['probe'] for r in rows.values() if r['status']=='신규 대표어')
    stats['lookup']=len(mapped)
    tmp=ROOT/'scratch.sqlite'
    if tmp.exists():raise FileExistsError(tmp)
    with closing(sqlite3.connect(tmp)) as db:
        db.executescript(SQL)
        db.executemany('insert into concept values(?,?)',[(t,reasons.get(t,'관계 전용')) for t in sorted(nodes)])
        db.executemany('insert into lookup values(?,?,?)',[(w,t,reasons[w]) for w,t in mapped.items()])
        db.executemany('insert into link values(?,?,?)',edges)
        db.executemany('insert into sample values(?,?,?,?,?,?,?,?,?,?,?,?)',
            [(w,r['group'],r['arms'],r['probe'],r['rank'],r['works'],r['noun'],compact(r['near']),r['pred'],r['ref'],r['target'],r['status']) for w,r in rows.items()])
        db.executemany('insert into proposal values(?,?,?,?,?)',suggestions)
        db.executemany('insert into metadata values(?,?)',[('manifest',compact(read(ROOT/'manifest.json'))),('stats',compact(stats))])
        db.commit()
        assert db.execute('pragma integrity_check').fetchone()==('ok',)
        assert not list(db.execute('pragma foreign_key_check'))
        assert db.execute('select count(*) from sample').fetchone()==(len(rows),)
    tmp.replace(ROOT/'lexicon.sqlite')
    with (ROOT/'lookup.csv').open('w',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(['검색 표현','대표어','출처'])
        for a,b in sorted(mapped.items()):w.writerow([a,b,reasons[a]])
    report_rows=[r for r in rows.values() if r['pred']]
    with (ROOT/'review.csv').open('w',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(report_rows[0]))
        w.writeheader();w.writerows(report_rows)
    save('results.json',stats)
    template=REVIEW_DIR.joinpath('lex_trial.html').read_text()
    data=compact([stats,report_rows,suggestions,mapped]).replace('<',r'\u003c')
    (ROOT/'index.html').write_text(template.replace('/*DATA*/',data))
    print(stats['result'])
if __name__=='__main__':export()
