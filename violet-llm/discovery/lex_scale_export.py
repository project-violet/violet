"""Build a separate offline dictionary only after the 100k passes have completed."""
from review_inputs import REVIEW as REVIEW_DIR
from collections import Counter
from contextlib import closing
from pathlib import Path
import csv,json,sqlite3,tempfile,time
from lex_scale import ROOT, BASE, N, MODEL, SLOTS, save, read, readonly, compact, digest
from lex_dictionary import checks, SCHEMA, pair
from lex_graph_score import authorize
from lex_stage4_score import pairs, REVIEW as EARLIER
from lex_stage3 import refine

HERE=Path(__file__).parent
REVIEW=REVIEW_DIR/'lex_scale_review.tsv'
BLIND=REVIEW_DIR/'lex_scale_blind.txt'
EXTRA="""
CREATE TABLE ranked(word TEXT PRIMARY KEY REFERENCES evidence,rank INTEGER UNIQUE NOT NULL,
 works INTEGER,hits INTEGER,repeated_works INTEGER,prior TEXT,noun INTEGER,near INTEGER,
 initial TEXT,check_bit TEXT,margin REAL,held INTEGER,spelling_status TEXT,compound TEXT);
CREATE VIEW additions AS SELECT word,tag,reason,rank,works FROM lookup JOIN ranked USING(word) WHERE prior='';
CREATE VIEW candidates AS SELECT word,rank,works,initial,stage3,margin,review,state,resolved,noun,near
 FROM evidence JOIN ranked USING(word) WHERE prior='' AND stage3='T' ORDER BY rank;
CREATE VIEW audit AS SELECT word,rank,works,initial,stage3,margin,review,state
 FROM evidence JOIN ranked USING(word) WHERE cohort='blind' ORDER BY rank;
"""

def blind():
    path=ROOT/'blind.txt'
    lines=BLIND.read_text().splitlines()
    assert digest(path) in lines[0]
    words=[line.split()[1] for line in path.read_text().splitlines()]
    labels={}
    for line in lines:
        if not line.strip() or line.startswith('#'):continue
        code,*indices=line.split()
        assert code in ('T','V','U','F')
        for i in map(int,indices):
            assert 0<=i<len(words) and i not in labels
            labels[i]=code
    assert len(set(words))==len(words)==600
    return {w:labels.get(i,'F') for i,w in enumerate(words)}

def editorial(rows):
    with closing(readonly(BASE)) as db:
        prior={w:k for w,k in db.execute('select word,review from evidence') if w in rows}
    heldout=blind()
    assert not prior.keys() & heldout.keys() and all(not rows[w][4] for w in heldout)
    labels={w:(k,'prior') for w,k in prior.items()}
    labels.update({w:(k,'blind') for w,k in heldout.items()})
    fixes={w:t for w,t in pairs(EARLIER).items() if w in rows}
    relations={}
    if REVIEW.exists():
        for line in REVIEW.read_text().splitlines():
            if line.startswith('#') or not line.strip():continue
            code,*args=line.split()
            if code=='tag':
                for w in args:
                    if w not in rows or rows[w][4]:raise ValueError(('Expected new expression',w))
                    if w not in labels:labels[w]=('T','review')
            elif code=='spell':
                w,t=args
                if w not in rows or w==t or fixes.setdefault(w,t)!=t:raise ValueError(line)
            else:
                a,b=args
                if code not in ('syn','broader','related') or pair(a,b) in relations:raise ValueError(line)
                relations[pair(a,b)]=(code,a,b)
    return labels,fixes,relations

def score(sample,stage3):
    def metrics(key):
        offer={w for w in sample if stage3[w][key]=='T'}
        right={w for w,k in sample.items() if k=='T'}
        return dict(n=len(sample),proposed=len(offer),review_T=len(right),agree_T=len(offer&right),
                    disagreement=Counter(sample[w] for w in sorted(offer-right)))
    return dict(initial=metrics('base'),final=metrics('pred'))

def decide_links(proposals,permissions,new,active):
    aliases={}
    edges=[]
    detail=[]
    for r in proposals:
        a,b=r['a'],r['b']
        perm=permissions.get(pair(a,b))
        ref=route=''
        if perm:
            k,src,dst=perm
            ref={'syn':'S','broader':'B' if src==a else 'A','related':'R'}[k]
            if authorize(a,b,ref,r['forward'],r['reverse'],perm):route='두 순서'
            elif k=='broader' and r['direction']==ref:route='포함 검사'
        if not perm:state='순서 불일치' if r['both']=='-' else '미검토'
        elif not route:state='검토 불일치'
        elif not {a,b}<=active|new:state='태그 보류'
        else:
            state='확인'
            if k=='syn':
                if src not in new or src in aliases:raise ValueError(perm)
                aliases[src]=dst
            else:
                if k!='broader':src,dst=pair(src,dst)
                edges.append((src,k,dst))
        detail.append((a,b,r['source'],r['cos'],r['forward'],r['reverse'],ref,state,
                       compact(perm if state=='확인' else []),r['direction'],route))
    if set(aliases)&set(aliases.values()):raise ValueError('Chained aliases require review')
    return aliases,edges,detail

def assemble(rows,pred,repair,proposals):
    assert len(rows)==N and rows.keys()==pred.keys()==repair.keys()
    with closing(readonly(BASE)) as db:
        concepts={t:(o,n) for t,o,n in db.execute('select * from concept')}
        forms={w:tuple(rest) for w,*rest in db.execute('select * from lookup')}
        edges={(a,k,b):v for a,k,b,v in db.execute('select * from link')}
        occ=list(db.execute('select * from occurrence'))
    original=set(forms)
    active={t for t,(_,n) in concepts.items() if n}
    old_counts=len(active),len(forms),len(edges)
    labels,fixes,permissions=editorial(rows)
    from lex_scale_review import reviewed
    for w,k in reviewed().items():
        if w in labels or pred[w]['pred']!='T' or rows[w][4]:raise ValueError(('Changed review pool',w))
        labels[w]=(k,'screen')
    proposed={w for w in rows if pred[w]['pred']=='T' and w not in forms}
    new={w for w in proposed if labels.get(w,('',))[0]=='T'}
    aliases,extra,detail=decide_links(proposals,permissions,new,active)
    for w in sorted(new):
        if w in aliases:
            forms[w]=(aliases[w],'동의어','','')
        else:
            concepts[w]=('10만 · 검토 일치',1)
            forms[w]=(w,'10만 · 검토 일치','','')
    spell={}
    for w,t in fixes.items():
        candidates=repair[w]['pool']
        if (w not in original and w not in new and t in forms and candidates==[t]
            and labels.get(w,('',))[0]!='T'):
            spell[w]=forms[t][0]
            forms[w]=(spell[w],'10만 · 표기 복원','','')
    for a,k,b in extra:
        a,b=forms[a][0],forms[b][0]
        if k!='broader':a,b=pair(a,b)
        edges.setdefault((a,k,b),'10만 · 검토 일치')
    mapping={w:r[0] for w,r in forms.items()}
    checks(edges,mapping,[(a,b) for a,k,b in edges if k=='distinct'])
    assert {k for k,(_,n) in concepts.items() if n}==set(mapping.values())
    for w in sorted(set(forms)-original):occ.append((w,*rows[w][:4]))
    occ.sort(key=lambda x:x[1])
    evidence=[]
    ranking=[]
    for w,row in rows.items():
        p=pred[w]
        assert all(p[k]==v for k,v in refine(p).items())
        r=repair[w]
        label,cohort=labels.get(w,('','unreviewed'))
        if w in original:state='기존 수록'
        elif w in spell:state='신규 표기'
        elif w in aliases:state='신규 동의어'
        elif w in new:state='신규 대표어'
        elif w in fixes and fixes[w] not in forms:state='원형 미등록'
        elif w in proposed:state='검토 불일치' if label else '태그 검토 대기'
        elif r['pool']:state='교정 검토'
        elif p['held']:state='재확인 보류'
        elif p['pred']=='V':state='오타 의심'
        elif p['pred']=='F':state='파편'
        else:state='보류'
        evidence.append((w,p['pred'],label,cohort,state,mapping.get(w),forms[w][1] if w in forms else '',
                         compact(r['pool']),compact(r['trim']),fixes.get(w,'')))
        ranking.append((w,*row,p['base'],p.get('check'),p.get('margin'),p['held'],r['status'],compact(r['compound'])))
    stats=dict(scale=N,model=MODEL,slots=SLOTS,old_concepts=old_counts[0],old_forms=old_counts[1],old_edges=old_counts[2],
               concepts=len(set(mapping.values())),forms=len(mapping),edges=Counter(k for _,k,_ in edges),
               synonyms=sum(v[1] in ('동의어','기존 동의어') for v in forms.values()),new_syn=len(aliases),
               matched_forms=len(occ),matched_concepts=len({mapping[r[0]] for r in occ}),source=digest(BASE),
               states=Counter(r[4] for r in evidence),votes=Counter(p['base'] for p in pred.values()),
               decisions=Counter(p['pred'] for p in pred.values()),held=sum(p['held'] for p in pred.values()),
               known=Counter(pred[w]['pred'] for w in rows if w in original),
               unregistered=Counter(pred[w]['pred'] for w in rows if w not in original),
               new_candidates=len(proposed),new_words=len(new),spellings=len(spell),
               new_by_cohort=Counter(labels[w][1] for w in sorted(new)),
               unreviewed=len(proposed-labels.keys()),new_non_noun=sum(not rows[w][5] for w in new),
               spelling_review=sum(bool(r['pool']) for r in repair.values()),
               spelling_unregistered=sum(bool(r['pool']) and w not in original for w,r in repair.items()),
               proposals=Counter(r[7] for r in detail),audit=score(blind(),pred))
    return stats,dict(concept=[(t,*concepts[t]) for t in sorted(concepts)],
                      lookup=[(w,*forms[w]) for w in sorted(forms)],
                      link=[(*k,edges[k]) for k in sorted(edges)],occurrence=occ,evidence=evidence,proposal=detail,ranked=ranking)

def validate(db):
    assert db.execute('pragma integrity_check').fetchone()==('ok',)
    assert not db.execute('pragma foreign_key_check').fetchall()
    assert db.execute('select count(*) from evidence').fetchone()==(N,)
    assert db.execute('select min(rank),max(rank),count(*) from ranked').fetchone()==(1,N,N)
    assert db.execute('select count(*) from audit').fetchone()==(600,)
    assert not db.execute("select 1 from additions join evidence using(word) where word=tag and (stage3!='T' or review!='T')").fetchone()
    assert not db.execute("select 1 from ranked where (initial='T')!=(margin is not null)").fetchone()
    with closing(readonly(BASE)) as before:
        for table in ('lookup','link','occurrence'):
            assert set(before.execute('select * from '+table))<=set(db.execute('select * from '+table))

def build():
    assert read(ROOT/'input.json')['source']==digest(BASE)
    stats,tables=assemble(*(read(ROOT/(k+'.json')) for k in ('ranked','stage3','stage4','stage5')))
    stats.update(graph=read(ROOT/'graph-counts.json'),retrieval=read(ROOT/'retrieval.json'))
    with closing(readonly(ROOT/'progress.sqlite')) as db:
        stats['seconds']={k:round(d,1) for k,d in db.execute('select stage,sum(sec) from times group by stage')}
        stats['requests']=dict(db.execute('select stage,count(*) from cache group by stage'))
        stats['started']=db.execute('select min(started) from times').fetchone()[0]
    assert stats['requests']['classify']==(N+23)//24
    assert stats['requests']['recheck']==stats['votes']['T']
    assert stats['graph']['selected']==len(tables['proposal'])
    assert stats['new_candidates']==stats['unregistered']['T']
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        out=Path(tmp)
        with closing(sqlite3.connect(out/'lexicon.sqlite')) as db:
            db.executescript(SCHEMA+EXTRA)
            for name,records in tables.items():
                if records:db.executemany('insert into '+name+' values('+','.join('?'*len(records[0]))+')',records)
            db.executemany('insert into metadata values(?,?)',[(k,compact(v)) for k,v in stats.items()])
            db.commit()
            validate(db)
            for table in ('lookup','synonyms','link','evidence','proposal','occurrence','candidates','audit','additions'):
                with (out/(table+'.csv')).open('w',encoding='utf-8-sig',newline='') as f:
                    query=db.execute('select * from '+table)
                    writer=csv.writer(f)
                    writer.writerow([c[0] for c in query.description])
                    writer.writerows(query)
        (out/'summary.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2))
        html=(HERE/'lex_dictionary.html').read_text()
        tables.pop('ranked')
        data=compact(dict(stats=stats,**tables)).replace('<',r'\u003c')
        (out/'index.html').write_text(html.replace('__PAYLOAD__',data))
        for p in out.iterdir():p.replace(ROOT/p.name)
    save('status.json',dict(stage='done',completed=N,total=N))
    print(compact(stats),flush=True)
    return stats

if __name__=='__main__':build()
