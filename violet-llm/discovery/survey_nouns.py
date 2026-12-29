"""Measure a cheap term-only ranking signal, keeping the original rank intact."""
from survey_sample import OUT,ROOT,load,save,CUT
from kiwipiepy import Kiwi
from collections import Counter
from itertools import islice
def noun(tokens):
    return bool(tokens) and any(t.tag=='NNG' for t in tokens) and all(t.tag in ('NNG','NNP','XSN','XPN') for t in tokens)
def run():
    kiwi=Kiwi(num_workers=2)
    totals=[0]*6
    check={r['rank']:r['term'] for r in load('sample.json')}
    sample={}
    with (OUT/'ranked.tsv').open() as f,(ROOT/'noun-ranks.tsv').open('w') as out:
        next(f)
        i=0;b=0
        while True:
            words=[line.split('\t')[1] for line in islice(f,8000)]
            if not words:break
            for word,ts in zip(words,kiwi.tokenize(words)):
                i+=1
                if i>CUT[b+1]:b+=1
                ok=noun(ts)
                if ok:
                    totals[b]+=1
                    out.write(f'{i}\t{word}\n')
                if i in check:
                    assert check[i]==word
                    sample[word]=ok
            if i%400000==0:print(i,totals,flush=True)
    assert len(sample)==6000 and i==CUT[-1]
    save('nouns.json',dict(totals=totals,sample=sample))
    print(totals)
if __name__=='__main__':run()
