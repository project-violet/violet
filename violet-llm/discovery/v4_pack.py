"""Offline package. Self-check the embedded browser data and work assignments."""
import csv
import json
from pathlib import Path
import zipfile

from v4_report import DEST, ROUTES, baseline, totals, canonical

def pack():
    def get(name):
        return json.loads((DEST/(name+'.json')).read_text())
    info=get('evaluation')
    content=(DEST/'index.html').read_text().split('id="data">',1)[1].split('</script>',1)[0]
    stats,names,works=json.loads(content)
    assert (stats,names)==(info,ROUTES)
    raw,b=baseline()
    out=get('by-work')
    for name,field in [('automatic','automatic'), ('preserved','preserved'), ('by-work','final')]:
        data=get(name)
        assert totals(data)==info[field] and data.keys()==raw.keys()
    assert len(works)==len({w[0] for w in works})==1000
    for k,old,norm,delta in works:
        assert old==b[k] and all(canonical(w)==t and w in raw[k] for w,t in norm)
        assert out[k]==old+[row[0] for row in delta if row[2]]
    with (DEST/'changes.csv').open(encoding='utf-8-sig') as f:
        changes=list(csv.DictReader(f))
    assert len(changes)==sum(len(out[k])-len(b[k]) for k in b)
    assert all(r['tag'] in out[r['work_id']] and r['tag'] not in b[r['work_id']] for r in changes)
    path=DEST.parent/'violet-ocr-quality-v4.zip'
    files=['by-work.json','preserved.json','automatic.json','evaluation.json','benchmark.json',
           'index.html','aliases.csv','decisions.csv','changes.csv','audit.csv','v3-review.csv','confusion.tsv']
    with zipfile.ZipFile(path.with_suffix('.tmp'),'w',zipfile.ZIP_DEFLATED,compresslevel=6) as f:
        for name in files:f.write(DEST/name,name)
        f.write(Path(__file__).with_name('v4.md'),'README.md')
    with zipfile.ZipFile(path.with_suffix('.tmp')) as f:
        assert f.testzip() is None
    path.with_suffix('.tmp').replace(path)
    print('checked',len(works),len(changes),path,path.stat().st_size)

if __name__=='__main__':pack()
