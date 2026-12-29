"""Export a local HTML catalog, per-work lists and regression counts."""
from collections import Counter
from contextlib import ExitStack, closing
from itertools import groupby
import json
import zlib

from tag_engine import DEFAULT, FINAL, HERE, compact, read, readonly

TIERS = ('broad', 'priority', 'strict')


def embed(x):
    return compact(x).replace('<', r'\u003c').replace('&', r'\u0026')


def build(root=DEFAULT):
    reference = read(FINAL/'by-work.json')
    with ExitStack() as stack:
        db = stack.enter_context(closing(readonly(root/'tags.sqlite')))
        if dict(db.execute('select * from meta')).get('proof_policy')!='registered-forms':
            raise ValueError('Build a current index before creating the catalog')
        forms = list(db.execute("select word,concept from form where kind not in ('legacy','spelling')"))
        names = dict(db.execute('select id,name from concept order by name'))
        names_list = list(names.values())
        ids = {c:i for i,c in enumerate(names)}
        aliases = {w:ids[c] for w,c in forms if w != names[c]}
        n,lines = db.execute('select count(*),sum(lines) from work').fetchone()
        summary = dict(works=n, lines=lines, concepts=len(ids), reference=sum(map(len,reference.values())))
        history = {}
        states = Counter()
        with closing(readonly(root/'engine.sqlite')) as src:
            if src.execute("select value from meta where key='identity'").fetchone() != db.execute(
                    "select value from meta where key='identity'").fetchone():
                raise ValueError('Mismatched engine and index')
            reverse = {name:i for i,name in enumerate(names_list)}
            for w,tags in reference.items():
                decisions = {names[c]:s for c,s in src.execute(
                    'select concept,state from decision where work=?',(w,))}
                history[w] = [[reverse[t],decisions.get(t,'absent')] for t in tags]
                states.update(s for _,s in history[w])
        summary['previous_decisions'] = dict(states)
        tmp = {}
        def create(name):
            path = root/name
            tmp[path] = path.with_suffix(path.suffix+'.tmp')
            return stack.enter_context(tmp[path].open('w', encoding='utf-8'))
        html = create('index.html')
        head,tail = (HERE/'tag_catalog.html').read_text().split('/*CATALOG*/')
        html.write(head+'const names='+embed(names_list)+',aliases='+embed(aliases)+
                   ',previous='+embed(history)+',works=[')
        paths = {0:create('broad-by-work.json'), 2:create('by-work.json')}
        for f in paths.values():
            f.write('{')
        counts = [Counter() for _ in TIERS]
        types = [set() for _ in TIERS]
        query = """select w.id,t.concept,t.priority+(p.work is not null),coalesce(p.proof,t.proof)
                   from work w left join tag t on w.id=t.work left join precise p on p.work=t.work and p.concept=t.concept
                   order by w.id,t.importance desc,t.concept"""
        for k,(work,group) in enumerate(groupby(db.execute(query),key=lambda r:r[0])):
            rows = []
            for _,c,tier,blob in group:
                if c is None:
                    continue
                page,j,a,b,_,_,text = json.loads(zlib.decompress(blob))[0]
                rows.append([ids[c],tier,page,j,text])
            html.write((',' if k else '')+embed([work,rows])+'\n')
            old = reference.get(str(work))
            for i in range(3):
                tags = [names_list[r[0]] for r in rows if r[1]>=i]
                counts[i].update(pairs=len(tags),works=int(bool(tags)))
                types[i].update(tags)
                if old is not None:
                    counts[i].update(dev_pairs=len(tags),dev_works=int(bool(tags)),overlap=len(set(old)&set(tags)))
                if i in paths:
                    paths[i].write((',' if k else '')+compact(str(work))+':'+compact(tags)+'\n')
        for i,tier in enumerate(TIERS):
            summary[tier] = dict(counts[i], types=len(types[i]))
        for f in paths.values():
            f.write('}')
        html.write('],summary='+embed(summary)+';\n'+tail)
        create('summary.json').write(json.dumps(summary,indent=2))
    for dest,path in tmp.items():
        path.replace(dest)
    return summary


if __name__=='__main__':
    print(build())
