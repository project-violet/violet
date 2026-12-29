"""Replay every request ID without starting a model. Verify both passes and count ambiguous labels."""
from collections import Counter
import csv
from hashlib import sha256
from itertools import islice
import json
import random

from bench_formats import resolve
from classify import CATEGORIES, OUT, PROMPT, request_data
from refine import STRICT
from scale import BLOCK,LIMIT,TURBO_DEST
from work_report import check,save,table,verify_dictionary


def replay(batch,prompt,stats):
    key=sha256(json.dumps(request_data(batch,prompt)).encode()).hexdigest()+'.json'
    cache=OUT/'cache'/key
    if not cache.is_file():
        cache=OUT/'cache-turbo'/key
    if not cache.is_file() and len(batch)>=8:
        mid=len(batch)//2
        return replay(batch[:mid],prompt,stats)+replay(batch[mid:],prompt,stats)
    data=json.loads(cache.read_text())
    ids,bad,dups,conflicts=resolve(data,'korean',len(batch))
    stats.update(dict(requests=1,candidates=len(batch),outside_range=bad,duplicate_numbers=dups,
                      conflicting_candidates=conflicts))
    stats[cache.parent.name]+=len(batch)
    return [(r['term'],CATEGORIES[i-1]) for r,i in zip(batch,ids) if i>0]


def verify_cache(base=TURBO_DEST,limit=LIMIT):
    first,second=Counter(),Counter()
    totals=Counter()
    output=iter(table(base/'tags.csv'))
    with (OUT/'ranked.tsv').open() as f:
        rows=csv.DictReader(f,delimiter='\t')
        for _ in range(0,limit,BLOCK):
            block=list(islice(rows,BLOCK))
            check(len(block)==BLOCK,'Incomplete block')
            chosen=[]
            for i in range(0,BLOCK,80):
                chosen.extend(replay(block[i:i+80],PROMPT,first))
            work=[dict(term=term) for term,cat in chosen]
            random.Random(27).shuffle(work)
            final={}
            for i in range(0,len(work),48):
                final.update(replay(work[i:i+48],STRICT,second))
            for term,cat in chosen:
                row=next(output)
                check((term,cat,final.get(term,''))==(row['term'],row['category'],row['second_category']),
                      'Unexpected difference between saved responses and export')
                totals[row['review']]+=1
        check(next(output,None) is None,'Extra terms')
    return dict(first=first,second=second,review=totals)


if __name__=='__main__':
    stats,_=verify_dictionary()
    audit=verify_cache()
    check(stats['ranked']==audit['first']['candidates'] and stats['selected']==audit['second']['candidates'],
          'Pass sizes do not agree')
    report=json.dumps(dict(dictionary=stats,cache=audit),ensure_ascii=False,indent=2)
    save(TURBO_DEST/'validation.json',report+'\n')
    print(report)
