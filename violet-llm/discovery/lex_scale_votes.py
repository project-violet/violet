"""Align the cached graph votes with the two orders for editorial inspection."""
from lex_scale import batches,signature,json,closing,readonly,ROOT,read
from lex_graph import PROMPT,CODES,pair,reverse
from lex_scale_editor import groups
from collections import Counter
def votes():
    pool=read(ROOT/'graph-input.json')
    terms=[[r['a'],r['b']] for r in pool]
    with closing(readonly(ROOT/'progress.sqlite')) as db:
        cache={s:json.loads(a) for s,a in db.execute("select sig,answer from cache where stage in ('graph-forward','graph-reverse')")}
    def flat(items):
        return [label for req,_ in batches(items,PROMPT,CODES) for label in cache[signature(req)]]
    f=flat(terms)
    rev=flat([t[::-1] for t in terms])
    return {pair(a,b):(x if x==reverse(y) else '-') for (a,b),x,y in zip(terms,f,rev)}
if __name__=='__main__':
    vote=votes()
    active,group=groups()
    show=lambda t:t+('*' if t in active else '')
    for k,items in group.items():
        print(k,Counter(vote[pair(a,b)] for a,b in items))
        print(' '.join(str(i)+show(a)+'/'+show(b) for i,(a,b) in enumerate(items) if vote[pair(a,b)]=='S')[:820])
