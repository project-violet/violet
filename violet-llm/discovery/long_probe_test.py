"""Independent check of generated candidate counts and row boundaries."""
from tag_engine import SAMPLE,DEFAULT
import csv,re
from collections import defaultdict
OUT=DEFAULT/'long-probe'
def check():
    terms=(OUT/'candidates.txt').read_text().splitlines()
    wanted=set(terms)
    expected={r['term']:int(r['works']) for r in csv.DictReader((OUT/'terms.tsv').open(),delimiter='\t') if r['term'] in wanted}
    observed=defaultdict(set)
    # Forward literal lookaheads, grouped by length to count overlapping substrings.
    regexes=[re.compile('(?=('+'|'.join(t for t in terms if len(t)==n)+'))') for n in sorted(set(map(len,terms)))]
    with SAMPLE.open() as f:
        next(f)
        for r in f:
            i,_,_,_,_,text=r.split('\t',5)
            for regex in regexes:
                for t in regex.findall(text):observed[t].add(i)
    assert expected=={t:len(v) for t,v in observed.items()}
    print('verified',len(expected),'compound counts')
if __name__=='__main__':check()
