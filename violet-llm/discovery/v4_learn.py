"""Weak supervision from repeated, locally aligned OCR spans in disjoint works."""
from collections import Counter,defaultdict
import csv,json
from work_candidates import OUT,works,HANGUL
from v4_judge import DEST

V3=OUT/'quality-v3'
INITIAL='ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
MEDIAL='ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ'
FINAL='∅ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ'
TABLE=(INITIAL,MEDIAL,FINAL)
def decompose(ch):
    v=ord(ch)-44032
    return v//588,v//28%21,v%28

def difference(a,b):
    """Return exactly one same-position jamo substitution, including empty final."""
    if len(a)!=len(b):return None
    out=None
    for x,y in zip(a,b):
        if x==y:continue
        for i,(s,t) in enumerate(zip(decompose(x),decompose(y))):
            if s!=t:
                if out is not None:return None
                out=(i,s,t)
    return out

def pairs(lines):
    # Hold the two syllables on each side fixed. Compare only different lines.
    slots=defaultdict(dict)
    for l in lines:
        for run in HANGUL.findall(l['text']):
            for i in range(2,len(run)-2):
                frame=run[i-2:i]+run[i+1:i+3]
                ch=run[i]
                by_char=slots[frame]
                if ch not in by_char or by_char[ch][0]<l['confidence']:
                    by_char[ch]=(l['confidence'],l['line'])
    for frame, variants in slots.items():
        if len(variants)<2 or len(variants)>4:continue
        target=max(variants,key=variants.get)
        conf,line=variants[target]
        for src,(q,j) in variants.items():
            if line==j or q+.015>conf or conf<.8:continue
            d=difference(src,target)
            if d:yield d,frame,src,target

def fit():
    cohort=set(json.loads((V3/'by-work.json').read_text()))
    seen=set();works_per_pair=Counter();examples=Counter();frames=defaultdict(set)
    for k,ls in works():
        if str(k) in cohort:continue
        assert k not in seen
        seen.add(k)
        unique=set()
        for d,frame,x,y in pairs(ls):
            examples[d]+=1
            frames[d].add(frame)
            unique.add(d)
        works_per_pair.update(unique)
    assert len(seen)==776 and len(cohort)==1000
    with (DEST/'confusion.tsv').open('w') as f:
        print('axis','src','dst','from','to','works','contexts','examples',sep='\t',file=f)
        for d,n in works_per_pair.most_common():
            i,x,y=d
            print(*d,TABLE[i][x],TABLE[i][y],n,len(frames[d]),examples[d],sep='\t',file=f)
    print(len(seen),'train',len(works_per_pair),'directions',sum(examples.values()),'examples')
if __name__=='__main__':fit()
