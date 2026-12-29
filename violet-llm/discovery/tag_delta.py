"""Discover and rescan just the new spellings. Never publish their matches."""
import argparse
from collections import Counter
from contextlib import closing
import csv
import json
import subprocess
import tempfile

from tag_engine import DATA, DEFAULT, HERE, SOURCE, V4, compact, digest, readonly, stream
from tag_policy import Term, judge_hit, vocabulary, NON_STORY, META

# A narrow discovery experiment for compounds after the first 100k.
HEADS = tuple('학교 기숙사 선수 여행 공원 친구 회사 교사 기차역 백화점 정류장 도서관 동아리 클럽 시험 호텔 카페 교실 병원 가게 축제 대회 학원 수업 선생님 동생 부모님 사무실 운동장 기념일'.split())


def suggest(known,skip=100000):
    with (DATA/'ranked.tsv').open() as f:
        for i,r in enumerate(csv.DictReader(f,delimiter='\t'),1):
            w=r['term']
            if i>skip and w not in known and len(w)>=4 and w[:2] in known and w.endswith(HEADS):
                yield dict(rank=i,term=w,works=int(r['works']))


def scan(terms,source=SOURCE):
    """Screen a single anchor per candidate for review, with no automatic promotion."""
    with tempfile.TemporaryDirectory() as d:
        from pathlib import Path
        tmp=Path(d)
        (tmp/'terms').write_text(''.join(t.word+'\t0\n' for t in terms))
        (tmp/'skip').write_text('')
        subprocess.run(['rustc','--edition','2021','-O',HERE/'tag_scan.rs','-o',tmp/'scan'],check=True)
        cmd=[tmp/'scan',source,tmp/'terms',V4/'confusion.tsv',tmp/'skip','exclude']
        with closing(stream(cmd)) as records:
            for work,_,_,lines,matches in records:
                best={}
                for j,hits in matches.items():
                    line=lines[j]
                    for a,n,i,edit in hits:
                        if i>=len(terms):continue  # single-character context clues
                        meta=NON_STORY.search(line.text) or META.search(line.text)
                        score,why=judge_hit(terms[i],line,a,a+n,edit,False,meta)
                        if i not in best or best[i]['score']<score:
                            best[i]=dict(work=work,term=terms[i].word,page=line.page,line=j,
                                         start=a,end=a+n,text=line.text,score=score,reason=why)
                yield best.values()


def run(words):
    if len(set(words))!=len(words):raise ValueError('Duplicate new form')
    extra=[vars(Term(w,w,'미검토','extension')) for w in words]
    terms=vocabulary(extra)[-len(extra):]
    with closing(readonly(DEFAULT/'engine.sqlite')) as db:
        meta=dict(db.execute('select * from meta'))
        source=digest(SOURCE)
        if json.loads(meta['identity'])['source']!=source:raise ValueError('OCR version mismatch')
        if any(db.execute('select 1 from form where word=?',(w,)).fetchone() for w in words):
            raise ValueError('Already indexed')
    root=DEFAULT/'delta'
    root.mkdir(exist_ok=True)
    total=Counter()
    usable=Counter()
    with (root/'hits.tmp').open('w') as out:
        for count,rows in enumerate(scan(terms),1):
            for r in rows:
                total[r['term']]+=1
                if r['score']>=62:usable[r['term']]+=1
                out.write(compact(r)+'\n')
    if count!=int(meta['universe']):raise ValueError('Incomplete delta')
    (root/'hits.tmp').replace(root/'hits.jsonl')
    (root/'extra.json').write_text(compact(extra))
    report=dict(source=source,works=count,pairs=sum(total.values()),mentions=total,score_at_least_62=usable)
    (root/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(report)


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('words',nargs='*')
    args=ap.parse_args()
    if args.words:run(args.words)
    else:
        rows=list(suggest({t.word for t in vocabulary()}))
        (DEFAULT/'suggestions.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))
        print('unreviewed compounds',len(rows))
