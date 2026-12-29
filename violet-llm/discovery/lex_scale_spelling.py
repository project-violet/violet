"""Queue suggested variants that could actually point to a dictionary entry."""
from collections import Counter
from contextlib import closing
from lex_scale import ROOT,BASE,read,readonly
from lex_scale_links import accepted
from lex_stage4 import edit

def suggested(rows,p,words):
    pairs=read(ROOT/'spelling-pairs.json')
    pool={}
    for w,v in pairs.items():
        if v['vote']=='V':pool[w]=[v['target']]
    if (ROOT/'stage4.json').exists():
        pool={w:r['pool'] for w,r in read(ROOT/'stage4.json').items() if len(r['pool'])==1}
    return {w:ts[0] for w,ts in pool.items() if not rows[w][4] and w not in words and ts[0] in words and edit(w,ts[0])}

def proposals():
    rows=read(ROOT/'ranked.json')
    p=read(ROOT/'stage3.json')
    words=accepted(rows,p)
    with closing(readonly(BASE)) as db:
        words.update(w for w, in db.execute('select tag from concept where active'))
    pending=suggested(rows,p,words)
    return rows,p,pending

if __name__=='__main__':
    rows,p,pending=proposals()
    print(len(pending),Counter(edit(w,t)[0] for w,t in pending.items()))
    print(Counter(p[w]['pred'] for w in pending))
    print(' '.join(w+'/'+t for w,t in pending.items() if edit(w,t)[0]=='final')[:500])
    print(' '.join(w+'/'+t for w,t in sorted(pending.items(),key=lambda x:rows[x[0]][0]) if p[w]['pred']=='V')[:450])
