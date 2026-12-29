"""Additional candidates between screened endpoints. Matches do not grant permission."""
from contextlib import closing
from lex_scale import ROOT, BASE, readonly, read
from lex_graph import pair

def accepted(rows,data):
    from lex_scale_review import reviewed
    from lex_scale_export import editorial
    labels={w:v[0] for w,v in editorial(rows)[0].items()}
    labels.update(reviewed())
    return {w for w,label in labels.items() if label=='T' and data[w]['pred']=='T' and not rows[w][4]}

def expanded(active,new):
    nodes=active|new
    with closing(readonly(BASE)) as db:
        changes=list(db.execute('select word,tag from synonyms'))
    changes += [('여자','여성'),('남자','남성'),('아빠','아버지'),('엄마','어머니'),
                ('교사','선생님'),('교사','선생'),('남자','남'),('여자','여'),
                ('학생','생'),('남성','남'),('여성','여'),('고등학생','고교생'),
                ('누나','누님'),('오빠','오라버니'),('신부','새색시'),
                ('여자아이','여아'),('남자아이','남아'),('아기','아이'),('배우','연기자'),
                ('게임','오락'),('새','신'),('가슴','유방'),('가슴','젖가슴'),('기억','추억'),
                ('라이트노벨','라노벨'),('고등학생','고딩'),('학생','딩'),
                ('러브레터','연애편지'),('피부','살결'),('애완','반려'),('엔드','엔딩'),
                ('여친','여자친구'),('남친','남자친구'),('사람','인'),('사람','인간'),
                ('고양이','네코'),('부모','양친'),('자식','자녀'),('초딩','초등학생'),
                ('오타쿠','오덕'),('글래머','풍만'),('짧은머리','단발'),('헬기','헬리콥터')]
    pool={}
    for w in nodes:
        terms={w.replace(a,b) for a,b in changes if a in w}
        if '의' in w[1:-1]:terms.add(w.replace('의',''))
        if w.endswith(('들','님')):terms.add(w[:-1])
        for t in terms&nodes:
            if w!=t and (w in new or t in new):pool[pair(w,t)]='extra'
        for i in range(1,len(w)-1):
            t=w[i:]
            if t in nodes and (w in new or t in new):pool.setdefault(pair(w,t),'suffix')
    return pool

if __name__=='__main__':
    from collections import Counter
    new=accepted(read(ROOT/'ranked.json'),read(ROOT/'stage3.json'))
    with closing(readonly(BASE)) as db:
        active={t for t, in db.execute('select tag from concept where active')}
    pairs=expanded(active,new)
    print(len(new),Counter(pairs.values()))
    print(' '.join(a+'/'+b for (a,b),k in sorted(pairs.items()) if k=='extra')[:780])
