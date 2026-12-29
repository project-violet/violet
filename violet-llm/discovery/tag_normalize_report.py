"""Build a standalone search report without including OCR excerpts."""
from contextlib import closing
from tag_normalize import ROOT, HERE, read, compact, readonly, LEVELS

# Only reviewed synonyms and abbreviations. Resolve their targets from the live dictionary.
SYNONYMS = """
남매사이 남매지간 남매관계 남친 모친 부친 알바 알바생 여친 전남친 전여친 첫남친 첫여친
펠라 항문섹스 핸드폰 휴대전화 고교 대학 친구의엄마 친구의누나 과외선생 체육선생
임신한상태 코스프레플레이 룸메 룸메의아들 동정상실
""".split()

def report():
    info=read(ROOT/'summary.json')
    data={}
    with closing(readonly(ROOT/(info['version']+'.sqlite'))) as db:
        aliases=dict(db.execute('select word,name from form join concept on concept.id=form.concept where word!=name order by word'))
        links=list(db.execute('select a.name,kind,b.name from relation join concept a on src=a.id join concept b on dst=b.id'))
        pending=list(db.execute('select word,target,reason from suggestion order by word'))
        for key in info['datasets']:
            works={str(w):[] for w, in db.execute('select work from work where dataset=?',(key,))}
            for work,cid,name,level in db.execute('select work,concept,name,level from assignment join concept on concept.id=assignment.concept where dataset=? order by work,level,name',(key,)):
                works[str(work)].append(dict(id=str(cid),name=name,level=LEVELS[level] if key=='recent' else None,raw=[]))
            idx={(w,t['name']):t['raw'] for w,items in works.items() for t in items}
            for w,name,raw in db.execute('select work,name,raw from mapped where dataset=? order by work,seq',(key,)):
                idx[str(w),name].append(raw)
            data[key]=works
    (ROOT/'by-work.json').write_text(compact(data))
    rows={key:[[w,t['name'],t['raw'],t['level']] for w,items in d.items() for t in items] for key,d in data.items()}
    groups={}
    for word in SYNONYMS:
        groups.setdefault(aliases[word],[]).append(word)
    print(len(groups),len(SYNONYMS))
    payload=compact([info,aliases,links,pending,rows,groups]).replace('<',r'\u003c')
    template=(HERE/'tag_normalize.html').read_text()
    for filename,start in [('index.html','browse'),('synonyms.html','synonyms')]:
        (ROOT/filename).write_text(template.replace('/*START*/',start).replace('/*DATA*/',payload))
    print(ROOT/'index.html')

if __name__=='__main__': report()
