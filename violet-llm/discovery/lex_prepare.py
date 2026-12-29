"""Frozen pilot. The sampler deliberately has no access to survey labels."""
from contextlib import closing
from collections import defaultdict,Counter
import random,csv,hashlib
from tag_engine import DEFAULT,DATA,HERE,compact,read,readonly,digest
from tag_normalize import phonetic,ROOT as NORMALIZED
from survey_sample import ROOT as SURVEY
from tag_normalize_report import SYNONYMS

ROOT=DEFAULT/'lex-trial-1'
ROOT.mkdir(parents=True, exist_ok=True)
PLAN=HERE/'lex_trial.md'
SEED=60291
LIMITS={'dev':480,'fresh':240}
def normalized_db():
    return NORMALIZED/(read(NORMALIZED/'summary.json')['version']+'.sqlite')

def save(name,data):
    path=ROOT/name
    tmp=path.with_suffix('.tmp')
    tmp.write_text(compact(data))
    tmp.replace(path)

def dictionaries():
    with closing(readonly(DEFAULT/'engine.sqlite')) as db:
        forms={w:(t,k) for w,t,k in db.execute('select word,name,kind from form join concept on form.concept=concept.id')}
    with closing(readonly(normalized_db())) as db:
        normal={w:t for w,t in db.execute('select word,name from form join concept on form.concept=concept.id where word!=name')}
        links=list(db.execute('select a.name,kind,b.name from relation join concept a on src=a.id join concept b on dst=b.id order by a.name,kind,b.name'))
    return forms,normal,links

def choose(rows,method,n):
    def key(r):
        rank=r['rank']
        weight=(4 if r['noun'] else 7 if r['near'] else 10) if method=='C' else 10
        return weight*rank,rank
    pool=[r for r in rows if method!='A' or r['noun']]
    assert len(pool)>=n
    return sorted(pool,key=key)[:n]

def prepare():
    forms,normal,links=dictionaries()
    concepts=set(t for t,k in forms.values())
    index=defaultdict(list)
    for t in sorted(concepts):
        for key in phonetic(t):index[key].append(t)
    def near(t):return sorted({v for key in phonetic(t) for v in index[key] if v!=t})
    old={r['term']:r['rank'] for r in read(SURVEY/'sample.json')}
    nouns=set()
    with (SURVEY/'noun-ranks.tsv').open() as f:
        for line in f:
            n,t=line.split()
            if int(n)>300000:break
            nouns.add(int(n))
    prior=read(SURVEY/'nouns.json')['sample']
    with (DEFAULT/'long-probe/compounds.csv').open(encoding='utf-8-sig') as f:
        long={row[0]:int(row[4]) for row in list(csv.reader(f))[1:]}
    fixes={w:t for w,(t,k) in forms.items() if k in ('spelling','legacy')}
    assert len(fixes)==41 and len(long)==79
    rng=random.Random(SEED)
    corpus={};eligible=[]
    with (DATA/'ranked.tsv').open() as f:
        next(f)
        for n,line in enumerate(f,1):
            t=line.split('\t')[1]
            if n<=300000 and t not in old and t not in forms:eligible.append(n)
            if n==300000:sample=set(rng.sample(eligible,6000))
            if n==300000:break
    with (DATA/'ranked.tsv').open() as f:
        next(f)
        for n,line in enumerate(f,1):
            _,t,works,_,_=line.split()
            if n not in sample and t not in old and t not in fixes:continue
            group='fresh' if n in sample else 'dev' if t in old else 'probe'
            corpus[t]=dict(term=t,group=group,rank=n,works=int(works),noun=prior.get(t,n in nouns),near=near(t),arms='')
    assert n==1752829
    for g,budget in LIMITS.items():
        rows=[r for r in corpus.values() if r['group']==g]
        assert len(rows)==6000
        for method in 'ABC':
            for r in choose(rows,method,budget):r['arms']+=method
    for t in sorted(set(long)|set(fixes)):
        corpus.setdefault(t,dict(term=t,rank=None,group='probe',works=long.get(t),near=near(t),noun=None,arms=''))
    selected=[]
    for t,r in corpus.items():
        r['probe']='long' if t in long else 'repair' if t in fixes else ''
        if r['arms'] or r['probe']:selected.append(t)
    rng.shuffle(selected)
    blind=[t for t in selected if corpus[t]['group']=='fresh' or t in long]
    rng.shuffle(blind)
    text='\n'.join(f'{i} {t}' for i,t in enumerate(blind))
    path=ROOT/'blind.txt'
    if path.exists() and path.read_text()!=text:raise ValueError('Changed blind sample')
    path.write_text(text)
    save('corpus.json',corpus)
    save('tags.json',[[t,''] for t in selected])
    save('checks.json',dict(fixes=fixes,syn={a:normal[a] for a in SYNONYMS},distinct=[[a,b] for a,k,b in links if k=='distinct']))
    save('manifest.json',dict(seed=SEED,limits=LIMITS,source_size=n,eligible=len(eligible),normalized=normalized_db().name,
        sha256={p.name:digest(p) for p in [PLAN,DATA/'ranked.tsv',SURVEY/'sample.json',SURVEY/'noun-ranks.tsv',ROOT/'tags.json',ROOT/'blind.txt',ROOT/'corpus.json']}))
    print(len(selected),len(blind),Counter((r['group'],r['arms']) for r in corpus.values()))
if __name__=='__main__':prepare()
