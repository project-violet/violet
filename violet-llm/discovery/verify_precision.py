"""Offline consistency checks for local OCR precision artifacts."""
import csv,json,zipfile
from collections import Counter
from quality_corpus import DEST,BASE

def verify():
    def read(name):
        return json.loads((DEST/name).read_text())
    def table(name):
        with (DEST/name).open(encoding='utf-8-sig',newline='') as f:
            return list(csv.DictReader(f))
    source=json.loads((BASE/'by-work.json').read_text())
    results=read('by-work.json')
    rows=table('decisions.csv')
    mapping={(r['work_id'],r['term']):r for r in rows}
    assert len(mapping)==len(rows)==20274
    assert source.keys()==results.keys()
    for k,terms in source.items():
        assert results[k]==[t for t in terms if mapping[k,t]['published']=='1']
    assert all(int(r['published'])==(r['reference']=='근거 확인') for r in rows if r['sample'])
    assert table('review-queue.csv')==[r for r in rows if r['published']=='0' and r['status']!='오분류 확인']
    assert len({(r['work_id'],r['term']) for r in rows if r['sample']})==3000
    checks=table('sample.csv')
    assert [int(r['id']) for r in checks]==list(range(1,501))
    report=read('evaluation.json')
    for k,mode in [('v1','v1'),('.3','auto'),('.15','strict')]:
        counts=Counter(r['reference'] for r in checks if r[mode]=='1')
        s=report['policies'][k]
        assert s['good']==counts['근거 확인'] and s['unknown']==counts['근거 불충분']
        assert s['errors']==sum(counts.values())-s['good']-s['unknown']
    html=(DEST/'index.html').read_text()
    stats,samples=json.loads(html.split('type="application/json">')[1].split('</script>')[0])
    assert stats==report and len(samples)==500
    assert all(a['term']==b['term'] and str(a['work_id'])==b['work_id'] for a,b in zip(samples,checks))
    with zipfile.ZipFile(DEST.parent/'violet-ocr-quality-v2.zip') as z:
        assert z.testzip() is None and len(z.namelist())==10
        assert all(z.read(f)==(DEST/f).read_bytes() for f in z.namelist())
    print('Verified source, published tags, review queue, sample, metrics, HTML and archive')
if __name__=='__main__':verify()
