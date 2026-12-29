"""CPU-only retrieval and a reproducible blind sample for the 100k run."""
from contextlib import closing
from collections import Counter
import json,random,time
from lex_scale import BASE,ROOT,compact,read,readonly,save,digest,SURVEY
from lex_stage4 import load_lexicon,candidates
from lex_stage4_score import compound_map

def sample(rows):
    exclude={r['term'] for r in read(SURVEY/'sample.json')}
    with closing(readonly(BASE)) as db:
        exclude.update(t for t, in db.execute('select word from evidence'))
    pool=[w for w,r in rows.items() if not r[4] and w not in exclude]
    words=random.Random(829717).sample(pool,600)
    path=ROOT/'blind.txt'
    text=''.join(f'{i} {w}\n' for i,w in enumerate(words))
    if path.exists() and path.read_text()!=text:raise ValueError('Blind inputs changed')
    path.write_text(text)
    print('audit eligible',len(pool),'sample',len(words),digest(path),flush=True)

def retrieve(rows):
    folder=ROOT/'retrieval'
    folder.mkdir(exist_ok=True)
    words=list(rows)
    lex=load_lexicon(set(words))
    with closing(readonly(BASE)) as db:
        names={t for t, in db.execute('select tag from concept where active')}
        known={w for w,k in db.execute('select word,reason from lookup') if k not in ('4단계 표기','오타','표기')}
    lex=(names,known,*lex[2:])
    start=time.monotonic()
    totals=Counter()
    for i in range(0,len(words),5000):
        chunk=words[i:i+5000]
        name=f'retrieval/{i:06}.json'
        if not (ROOT/name).exists():
            raw=candidates(set(chunk),lex)
            # Generate the independent trim + spelling route here, gate on stage 3 at consumption.
            for r in raw.values():r['stage3']='U'
            extra=compound_map(raw,names)
            records={}
            for w in chunk:
                r=raw[w]
                assert r['works']==rows[w][1]
                records[w]=[r['trim'],extra.get(w,[]),
                            [[o['target'],o['method'],o['registered'],o['score']] for o in r['options']]]
            save(name,records)
        else:
            records=read(ROOT/name)
            assert list(records)==chunk
        for w,(trim,compound,opts) in records.items():
            totals['raw']+=1
            totals['trim']+=bool(trim)
            totals['compound']+=bool(compound)
            totals['options']+=bool(opts)
            totals['registered_top']+=bool(opts and opts[0][2])
            totals['no_long']+=len(w)>=3 and not opts
        print(i+len(chunk),round(time.monotonic()-start,2),totals,flush=True)
    save('retrieval.json',dict(totals=totals,source=digest(ROOT/'ranked.json'),elapsed=round(time.monotonic()-start,2)))

def iterate(rows):
    words=list(rows)
    for i in range(0,len(words),5000):
        chunk=read(ROOT/f'retrieval/{i:06}.json')
        if list(chunk)!=words[i:i+5000]:raise ValueError('Retrieval order mismatch')
        yield from chunk.items()

if __name__=='__main__':
    rows=read(ROOT/'ranked.json')
    sample(rows)
    retrieve(rows)
