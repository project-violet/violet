"""Exploratory set, disjoint from the fixed sample. Never mixed into its metrics."""
from collections import Counter
from lex_graph import ROOT,VECTORS,SEED,existing,pair,save,digest,read,random

def build():
    _,origins,_,checks=existing()
    nodes=set(origins)
    used={pair(v['a'],v['b']) for v in read(ROOT/'pairs.json')}
    used.update(pair(p['a'],p['b']) for p in read(VECTORS/'results.json'))
    parents={b for a,b,k in checks if k=='B'}
    nouns=parents|set('선수 복장 공주 의상 마법 마법사 의사 간호사 병원 교복 수영복 소녀 소년 여행 사진 동생 누나 아버지 여동생 언니 엄마 친구 직업'.split())
    nearest=read(ROOT/'neighbors.json')
    terms=[]
    for w in sorted(nodes):
        if w.startswith(('은','는','의','가','로','서','을','를','에게','에서','고교사','어느','중인','그','어교사','지교사','자교사','입고','쪽','하는','도','바로','여긴','오늘도','한교사')):continue
        for parent in sorted(nouns & nodes):
            if w==parent or not w.endswith(parent) or pair(w,parent) in used:continue
            rank=max(nearest[w].get(parent,0),nearest[parent].get(w,0))
            terms.append((parent not in parents,-rank,parent,w))
    selected=[]
    counts=Counter()
    for _,_,a,b in sorted(terms):
        if counts[a]>=14:continue
        selected.append([a,b]);used.add(pair(a,b));counts[a]+=1
        if len(selected)==110:break
    # Substitutions form a candidate only when both whole labels exist.
    changes=[(a,b) for a,b,k in checks if k=='S']
    changes += [('여자','여성'),('남자','남성'),('아빠','아버지'),('엄마','어머니'),
                ('교사','선생님'),('교사','선생'),('남자','남'),('여자','여'),
                ('고등학생','고교생'),('누나','누님'),('오빠','오라버니'),('강한','강력한'),
                ('신부','새색시'),('할아버지','노인'),('여자아이','여아'),('남자아이','남아')]
    equivalents=set()
    for w in sorted(nodes):
        for a,b in changes:
            if a in w:
                t=w.replace(a,b)
                if t!=w and t in nodes and pair(t,w) not in used:equivalents.add(pair(w,t))
        if '의' in w[1:-1] and w.replace('의','') in nodes:
            t=w.replace('의','')
            if pair(t,w) not in used:equivalents.add(pair(w,t))
    randomizer=random.Random(SEED+4)
    rest=sorted(equivalents)
    randomizer.shuffle(rest)
    selected+=[list(p) for p in rest[:70]]
    randomizer.shuffle(selected)
    for p in selected:
        if randomizer.randrange(2):p.reverse()
    assert len(selected)==len({pair(*p) for p in selected})
    path=ROOT/'extra.txt'
    text='\n'.join(f'{i} {a} {b}' for i,(a,b) in enumerate(selected))+'\n'
    if path.exists() and path.read_text()!=text:raise ValueError('Exploratory set changed')
    path.write_text(text)
    save('extra.json',[dict(a=a,b=b,source='extra',ref='',found=None,ab=None,ba=None,cos=None) for a,b in selected])
    print(len(selected),digest(path))
if __name__=='__main__':build()
