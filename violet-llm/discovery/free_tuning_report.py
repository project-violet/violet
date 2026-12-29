from free_gate import T,keep,json
from collections import Counter
rows=json.loads((T/'single.json').read_text())
assert len(rows)==200
summary={}
for label,s in [('dev',rows[:100]),('tuned',rows[100:]),('combined',rows)]:
    for r in s:r['keep']=keep(r)
    summary[label]={k:Counter(r['verdict'] for r in s if k=='all' or r[k]) for k in ['all','old','strict','single','keep']}
print(summary['combined'])
for cp in [0,4]:
    a=json.loads((T/f'cache{cp}.json').read_text())[1:]
    assert len(a)==10 and all(x['cached']==(294 if cp else 0) for x in a)
    summary[f'cache{cp}']={k:sum(x[k] for x in a)/len(a) for k in ['ms','prefill','tokens','cached']}
for name,data in [('summary',summary),('review',rows)]:
    (T/(name+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2))
