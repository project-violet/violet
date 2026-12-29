from tag_engine import readonly, DEFAULT
import csv
from collections import Counter
import json
OUT=DEFAULT/'long-probe'
db=readonly(DEFAULT/'engine.sqlite')
tags={r[0] for r in db.execute('select name from concept')}
forms={r[0] for r in db.execute('select word from form')}
groups=Counter()
candidates={}
for r in csv.DictReader((OUT/'terms.tsv').open(),delimiter='\t'):
    t=r['term']
    for df in (2,3,5,30):
        if int(r['works'])>=df:groups[len(t),df]+=1
    if t not in forms and any(t[:j] in tags and t[j:] in tags for j in range(2,len(t)-1)):
        candidates[t]=r
print(groups,Counter(map(len,candidates)))
(OUT/'candidates.txt').write_text(''.join(t+'\n' for t in sorted(candidates)))
# Once source verification finishes, rerun to produce the joined table.
if (OUT/'counts.tsv').is_file():
    counts={r['term']:int(r['all_works']) for r in csv.DictReader((OUT/'counts.tsv').open(),delimiter='\t')}
    if counts.keys()!=candidates.keys():
        raise ValueError('Re-run long_probe_check.rs for the same candidate list')
    assert all(counts[t]>=int(r['works']) for t,r in candidates.items())
    with (OUT/'compounds.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['표현','음절 수','분해 예시','표본 1776편','전체 111576편','표본 외'])
        for t,n in sorted(counts.items(),key=lambda x:(-x[1],x[0])):
            j=next(j for j in range(2,len(t)-1) if t[:j] in tags and t[j:] in tags)
            sample=int(candidates[t]['works'])
            writer.writerow([t,len(t),t[:j]+' + '+t[j:],sample,n,n-sample])
    stats=dict(sample_works=1776,sample_lines=595188,
               terms_by_min_works={n:{k:groups[k,n] for k in range(6,10)} for n in [2,3,5,30]},
               compounds=len(candidates),source_works=111576,compounds_above_30_in_source=sum(n>=30 for n in counts.values()))
    (OUT/'summary.json').write_text(json.dumps(stats,indent=2))
    print(stats)
