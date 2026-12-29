"""Generate work-level proposals from local OCR. Nothing here assigns a final tag."""
import argparse
from collections import defaultdict
import csv
from itertools import groupby
import json
import math
from pathlib import Path
import re

from rank import OUT
from scale import TURBO_DEST
from classify import CATEGORIES

DEST = OUT/'works-1000'
SAMPLE = DEST/'sample.tsv'
HANGUL = re.compile('[가-힣]+')
PARTICLES = frozenset('이가을를은는의와과에도로만랑인야아에들한으님씨')
PREFIX = frozenset('내그의저이한난넌와과에가서')
MAX_TERMS = 16


def vocabulary(path):
    terms = {}
    with path.open(encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if not row['second_category']:
                continue
            word = row['term']
            cats = list(dict.fromkeys([row['category'],row['second_category']]))
            if (word in terms or not HANGUL.fullmatch(word) or not 2 <= len(word) <= 5
                    or not set(cats).issubset(CATEGORIES)):
                raise ValueError('Invalid dictionary entry')
            terms[word] = (cats, int(row['works']))
    return terms


def works(path=SAMPLE):
    with path.open(encoding='utf-8') as f:
        rows = csv.DictReader(f,delimiter='\t',quoting=csv.QUOTE_NONE)
        for key,group in groupby(rows, key=lambda r:r['work_id']):
            lines = [dict(page=int(r['page']),line=int(r['line']),text=r['text'],
                          confidence=float(r['confidence'])) for r in group]
            yield int(key),lines


def occurrences(text, terms):
    # Never bridge a line or non-Hangul boundary, exactly as discovery/scan.rs.
    best = {}
    for m in HANGUL.finditer(text):
        run = m.group()
        for i in range(len(run)-1):
            for j in range(i+2,min(i+5,len(run))+1):
                term = run[i:j]
                if term not in terms:
                    continue
                right = 1.0 if j==len(run) else .85 if run[j] in PARTICLES else 0.0
                left = 1.0 if i==0 else .5 if run[i-1] in PREFIX else 0.0
                boundary = .65*right + .35*left
                if term not in best or boundary>best[term][0]:
                    best[term] = (boundary,m.start()+i)
    return best


def excerpt(lines, index, start, term):
    """A literal quote plus optional adjacent lines on the same page."""
    row = lines[index]
    text = row['text']
    assert text[start:start+len(term)] == term
    before = max(0,start-13)
    quote = text[before:start+len(term)+15]
    context = {}
    if len(quote)<16:
        for delta, side in ((-1,'before'), (1,'after')):
            i = index + delta
            if 0<=i<len(lines) and lines[i]['page']==row['page'] and lines[i]['confidence']>=.7:
                s=lines[i]['text']
                context[side] = s[-10:] if delta<0 else s[:10]
    return dict(line=row['line'],page=row['page'],confidence=row['confidence'],
                start=before,quote=quote,**context)


def context(e):
    return ' / '.join([v for v in (e.get('before'),e['quote'],e.get('after')) if v])


def propose(work_id, lines, terms, work_count, limit=MAX_TERMS):
    matches = defaultdict(list)
    for i,row in enumerate(lines):
        line_hits = occurrences(row['text'],terms)
        for word,(boundary,start) in line_hits.items():
            nested = any(word!=other and pos<=start and pos+len(other)>=start+len(word)
                         for other,(_,pos) in line_hits.items())
            confidence=min(1,max(0,row['confidence']))
            quality=(.55+.45*boundary)*confidence*(.33 if nested else 1.0)
            matches[word].append((quality,i,start))
    candidates = []
    for word,hits in matches.items():
        categories,df = terms[word]
        hits.sort(key=lambda x:(-x[0],x[1]))
        # Different lines on different pages support a motif better than repeated text.
        pages=set()
        texts=set()
        unique=[]
        for quality,i,start in hits:
            row=lines[i]
            if row['text'] in texts:
                continue
            texts.add(row['text'])
            unique.append((quality,i,start))
            pages.add(row['page'])
        support=sum(q for q,_,_ in unique[:10])
        specificity=min(4.5,math.log(1+work_count/(df+1)))
        score=(.65+.16*specificity) * (1+.2*(len(word)-2))
        score*= (1 if len(categories)==1 else .8) * hits[0][0]
        score*= (1+math.log1p(support)+.5*math.log(len(pages)))
        chosen=[unique[0]]
        if len(pages)>1:
            second=next(h for h in unique if lines[h[1]]['page']!=lines[unique[0][1]]['page'])
            if second[0]>.45:
                chosen.append(second)
        examples=[excerpt(lines,i,start,word) for _,i,start in chosen]
        candidates.append(dict(term=word,categories=categories,score=round(score,5),
                               hits=len(hits),pages=len({lines[i]['page'] for _,i,_ in hits}),
                               evidence=examples))
    candidates.sort(key=lambda c:(-c['score'],c['term']))
    return dict(work_id=work_id, lines=len(lines), pages=len({x['page'] for x in lines}),
                matched=len(candidates),candidates=candidates[:limit])


def make_plans(shortlist=TURBO_DEST/'shortlist.csv', destination=DEST/'plans.jsonl', sample=SAMPLE,
               limit=None):
    terms=vocabulary(shortlist)
    work_count=int(re.search(r'\bworks=(\d+)',(sample.parent/'sample.log').read_text())[1])
    temp=destination.with_suffix('.partial')
    ids=set()
    support=0
    with temp.open('w') as out:
        for work_id,lines in works(sample):
            if work_id in ids:
                raise ValueError('Duplicate work ID')
            ids.add(work_id)
            plan=propose(work_id,lines,terms,work_count)
            out.write(json.dumps(plan,ensure_ascii=False,separators=(',',':'))+'\n')
            support+=bool(plan['candidates'])
            if limit and len(ids)>=limit:
                break
    temp.replace(destination)
    print('dictionary',len(terms),'works',len(ids),'with_candidates',support,flush=True)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--preview',type=int)
    args=p.parse_args()
    if args.preview:
        make_plans(TURBO_DEST/'tags.csv', DEST/'preview.jsonl',limit=args.preview)
    else:
        make_plans()
