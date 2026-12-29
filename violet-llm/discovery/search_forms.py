"""Extra Korean lookup keys. No model selection or quoted evidence is overwritten."""
from collections import Counter

# Only propose shorter, still-attested entries from the same two-pass dictionary.
LEFT = ('에서','에게','의','는','은','을','를','한','에','도')
RIGHT = ('하러','하자','하던','하다','하면','하는','했다','하고','한다','해야','해도','해줘','해요','했다가',
         '당하','시키','시켜','시킨','하기','한뒤','로서','으로','에서','에게','이랑','들과','들도',
         '들은','들이','들의','으로서','이야','이네','인가','이라','인데','입니다','일까','를받',
         '하','해','을','를','은','는','들','의','에','와','과','이','가','로')
# The last syllable of a lexical noun can also look like a case particle.
KEEP = frozenset('피부과 체격차이 모험가 격투가 해변가 슬럼가 주택가 호색가 한의사 한복도 한쪽눈 도전장 은여우 통학로 후타로 대전하'.split())
RECHECK = frozenset('엘프라 저주받 한자궁 콘돔없 조인다 꼬추가 핥아 싸버리'.split())
ENDING = ('는데','인데','하자','하러','시키','시켜','하는','한다','당하','하면','해줘','주세요','를받','이랑','일까','하는데')


def form(term, vocab):
    if term in KEEP or term.endswith('마을'):
        return term,'원문'
    if term in RECHECK:
        return term,'표기 검토'
    bases=set()
    for suffix in RIGHT:
        if term.endswith(suffix) and term[:-len(suffix)] in vocab:
            bases.add(term[:-len(suffix)])
    for prefix in LEFT:
        if term.startswith(prefix) and term[len(prefix):] in vocab:
            bases.add(term[len(prefix):])
    if len(bases)==1:
        base=bases.pop()
        if base not in RECHECK:
            return base,'표기 정리'
    if bases or term.endswith(ENDING):
        return term,'표기 검토'
    return term,'원문'


def catalogue(terms,vocab):
    lookup={}
    for term in terms:
        current,status=form(term,vocab)
        while current!=term:
            next_term,note=form(current,vocab)
            if note=='표기 검토':
                current,status=term,'표기 검토'
                break
            if next_term==current:
                break
            current=next_term
        lookup[term]=(current,status)
    return lookup


if __name__=='__main__':
    from scale import TURBO_DEST
    from work_candidates import vocabulary
    vocab=vocabulary(TURBO_DEST/'shortlist.csv')
    aliases=catalogue(vocab,vocab)
    print(Counter(s for term,s in aliases.values()))
