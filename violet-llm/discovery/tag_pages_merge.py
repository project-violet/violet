"""Preserve broad tags, challenge event claims and keep additional evidence separate."""
from collections import defaultdict, Counter
import re
from tag_pages import BASE, ROOT, read, compact

EVENTS=set('임신 결혼 출산 교제 자살 약혼 고백 이혼 납치 감금 해고 숙청 취직 이사 도망 변신'.split())
MODAL=re.compile(r'만약|라면|였다면|했으면|한다면|하면|하겠|원하|하고싶|시켜주겠|해주세|해줘|해라|해랏|려나|할까|할래|할지도|시키고싶|하지않|못한|아닌|아니라|위협|금지|[?？]')
FACT=re.compile(r'^(?:[을를이가])?(?:했[다어습으고네지던]|해버렸|하고있|되었|됐[다어습]|당했|중[이에인]|한상태|[0-9]+(?:개월|주|달))')

def assess(row):
    t=row['tag']
    s=re.sub(r'\s','',row['evidence'])
    if t not in EVENTS:return 1
    if s==t or MODAL.search(s):return 0
    if t in s and FACT.match(s.split(t,1)[1]):return 2
    return 1 if len(s)>=5 else 0

def merge(previous,current):
    if previous.keys()!=current.keys():raise ValueError('Mismatched samples')
    result={}
    for work in previous:
        pool=defaultdict(list)
        for r in previous[work]+current[work]:
            pool[r['tag']].append(r)
        out={'primary':[],'additional':[],'review':[]}
        for tag,rows in pool.items():
            best=max(rows,key=assess)
            if not assess(best):group='review'
            elif any(r['source']=='C' for r in rows) or assess(best)==2:group='primary'
            else:group='additional'
            out[group].append(best)
        result[work]=out
    return result

def evaluate(result):
    from tag_pages_score import baseline,audit
    old=baseline()
    grades=old.copy()
    for n in range(0,24,4):grades.update(audit(n,old))
    stats=defaultdict(Counter)
    preg=defaultdict(Counter)
    for i,x in enumerate(read(BASE/'sample.json')):
        for group,rows in result[str(x['work'])].items():
            for row in rows:
                tag=row['tag']
                label=grades[i,tag,str(row['line'])]
                stats[group][label]+=1
                if tag=='임신':preg[group][label]+=1
    return dict(total=stats,pregnancy=preg)

if __name__=='__main__':
    result=merge(read(ROOT/'filtered_C.json'),read(ROOT/'page_tags.json'))
    (ROOT/'merged.json').write_text(compact(result))
    report=evaluate(result)
    (ROOT/'merge_summary.json').write_text(compact(report))
    print(report)
