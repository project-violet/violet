"""Conservative OCR checks. Suppress only when all occurrences have a risk marker."""
import re
FRAGMENT=re.compile(r'구두약속|(?:예|이|종|기)전생활|전동마사지기|(?:과거|저거|그거|이거)인간|그리고교육|(?:좋|녹|몰|뽑|짜|찾|쫓|알|받|살|담|막|잡|참|긁|깎|빨|뿜|털|박|날|돌)아내|따위안|정치공작|야수요|유일한의사|(?:바보|미친놈|짐승)같은복장|감시카메라|안대[에엣앳앗]+|노예제[0-9]+화|약속한의사')
CROSS={'전생':r'전생활','의사':r'의사(정|진|타구니|라지|실|랑하는|람)',
       '아내':r'아내(려|린|고있|릴|서|리는|는것|면서|던|지못|겠|줬)',
       '의식':r'의식(을잃|하게|해서|하던|하고|해버|중에|이돌|을집중|이없)',
       '안대':r'안대[에애앳엣앗!V]','공작':r'공작(원|에사망)',
       '마수':r'마수(업|술)',
       '바람':r'바람(에|이불|이분|을쐬|을맞|이시원|이야|이차|이강|이지|을타)',
       '검사':r'검사(결과|를받|를하|를시작|해|할|하|받|중|에걸)',
       '기사':r'기사(를읽|를봤|를봐|가실|가나|에따르|에의|를쓰)'}
LEFT={'구속':'영장','마사지':'기','전생':'활','감시':'카메라'}
META=re.compile(r'식자후기|역자후기|역자[:：]|번역후기|편집후기|작가후기|읽어주셔서|인쇄소|무단전재|발행일|무단배포|번역[:：]|발행처|편집자후기')
FUTURE=re.compile(r'^(?:하|해|시켜|시키|할|을|이|가|는|를|하고|하기|하게|을하|을해|시켜주|를하|하고있|시킬|했|해주|해버리|게|어|아|고|해버릴|해버리면)?(?:하고싶|고싶|싶어|지않도|하면|면|하지마|할리없|지말|안해|하지않|하지못|없을|하는것처럼|한것처럼|해줘|해쥐|주세요|줘|해라|시켜줘|시켜주마|시킬거|할거|하자|하고싶|하겠|할래|할까|해볼|해주마|했으면|일리없|하고싶어|이아니|가아니|도아니|이될|이없|가없|하지말|하면안|하면어쩌|주세요)')
def marker(t,category,l):
    x=l['text']
    if META.search(x) or re.search(r'식자후기|역자후기|번역후기|작가후기',l['context'].split(x)[0]):return '후기·제작 정보'
    why=[]
    for m in re.finditer(re.escape(t),x):
        a,b=m.span();left=x[:a];right=x[b:]
        if (any(j.start()<=a and j.end()>=b and j.group()!=t for j in FRAGMENT.finditer(x))
            or t in CROSS and re.match(CROSS[t],x[a:])
            or t in LEFT and right.startswith(LEFT[t])
            or t=='검사' and re.search('불임|임신|신체|유전자|정액|정기|건강|혈액|DNA',left[-4:])
            or t=='치한' and left.endswith('파렴')
            or t=='기사' and left.endswith('전') and right.startswith('용')
            or t in ('아내','거인','고교','야수','전생','의사','기사','노인','위안','검사','마수') and left and not re.match(r'^(?:$|[^가-힣]|[은는이가을를의에와과도만랑로한인들님씨]|이다|이었|인데|하고|에게|처럼|하다|하[였고는]|했|중|부|해|할|당|부터|까지|님|씨|다|야)',right)
            or t=='라군' and left and left[-1].isalpha()):
            why.append('단어 경계·다른 뜻')
        elif ('임신' in t and re.match(r'임신(하[면지겠]|할|안|해[!랏줘라애]|하고싶|시키(?:지|면|고싶)|시켜[줘주라]|되[면어버]|한것처럼|하기싫|이아니|을피)',x[a:])):
            why.append('부정·가정·요청')
        elif (category in ('사건·상황','취향·행동','관계') and
              (FUTURE.match(right) or re.search('(?:하면|할리없|한것처럼|해라|하고싶|하기싫|시키고싶|해줘|해랏|시키지말|시켜주마|하지않|하겠|해주세요|을못하|할까|안해|해쥐|할거|부탁해)',t[-3:]+right[:5]))):
            why.append('부정·가정·요청')
        elif category in ('사건·상황','취향·행동','관계') and re.search(r'(?:인가요|인가[?]|일까|거야[?]|안할|안해|해야해|해야지|해야겠|할수도|할예정|못하|하지않|않으면|하고싶|해보고싶|할지도|하기전에|해주라|해달|하자|하면|싶다|할래|해볼까|인척|인줄|할지도|했으면|해줘|하고싶|하라고|주세요)',t[-2:]+right[:6]):
            why.append('부정·가정·요청')
        elif category in ('사건·상황','취향·행동') and (x.endswith('?') and len(x)<len(t)+6 or t.endswith(('해','시켜','하','할','해줘')) and not right):
            why.append('짧은 질문·요청')
        elif category in ('사건·상황','취향·행동','외형·특성') and len(x.strip(' !?.~·'))<=len(t) and len(l['context'])<28:
            why.append('독립된 짧은 표현')
        else:return ''
    return why[0] if why else ''
def rule(r):
    marks=[marker(r['term'],r['category'],l) for l in r['lines']]
    return marks[0] if all(marks) else ''
