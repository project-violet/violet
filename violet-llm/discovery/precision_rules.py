"""Context tests. Each hit is independent. Any supported use can rescue a term."""
import re
from quality_rules import META

EVENT=('사건·상황','취향·행동','관계')
PARTICLE=re.compile('^(?:[은는이가을를의에와과도만랑로한인들님씨]|하[는니지였고]|이[었고야]|해|할|했|죠|다|[!?,.…~]|$)')
REPORT=re.compile(r'역자후기|식자후기|역식후기|역식[:：]?슈퍼|식자가되|번역후기|작가후기|편집후기|인쇄소|읽어주셔서|발행처|무단전재|초판발행|역자[:：]|번역[:：]|식자[:：]|역식[:：]|편집[:：]')
MODAL=re.compile(r'고싶|해줘|해주[세라]|해주면|해주마|해쥐|시켜[줘주라]|주세요|해라|할리없|할거|할까|할래|할지|해야지|했으면|해서는안|하지마|하지않|지말|지못|하지못|했어야|한것처럼|이아니|도아니|가아니|이없|가없|은무리|주실래|줄게|시켜줄|시켜달|해줄|하게해|하자[!.?~]|할예정|하겠|시키려|하려고|하도록|처럼취급|취급[이당하]|못하|해도괜찮|해도될|하면(?!서)|한다면|하기싫|안해|해보고|해볼|한적없|할생각|하고나면|한다니깐|하고싶|해달|해버릴까|이될|같다고|했을텐데')
COLLOC=re.compile(r'구두약속|마사[지쥐]기|감시카메라|정글짐|구속영장|정액변소|보지변소|빨래바구니|유일한의사|한의사의사|정치공작|정치권공작|강제종료|안대[에엣앗]|[가-힣]아내[려렵리]|아내려|지옥상|초등학생이후|학교교사뒤|구교사|교사뒤|검사결과|임신검사|신체검사|건강검사|혈액검사|불임검사|의사소통|주인공|축제목|졸업식은커녕|내성처리|고교무실|아내[고서]싶|화가[나났]|만화가|작화가|전생[활]|바람[에이]불|의식[을이]잃|처형[이랑과]|배우[고는러면]|동정졸업|빨래바구니|안대[…!]|구두계약|의사표현|교사뒤편|작은입술|신체검사|자궁전|상인[가-힣]의관계')
def why(t,cat,line):
    x=line['text']
    ctx=line['context']
    if REPORT.search(x) or re.search('(?:식자|역자|작가|번역)?후기 / ',ctx.split(x)[0]):
        return '후기·제작 정보'
    if len(re.findall('[ㄱ-ㅎㅏ-ㅣ]',x))>max(2,len(x)//6):
        return '문자 깨짐'
    answers=[]
    for m in re.finditer(t,x):
        a,b=m.span()
        overlap=[(w,p,u,v) for w,p,u,v in line['tokens'] if v>a and u<b]
        left,right=x[:a],x[b:]
        phrase=t[-4:]+right[:9]
        if any(z.start()<=a and z.end()>=b and z.group()!=t for z in COLLOC.finditer(x)):
            answers.append('다른 단어')
        elif t=='바람' and right.startswith(('에','이불','을쐬','이분')) or t=='의식' and re.match('하|해|을[잃집선]|이[없흐]|감각',right):
            answers.append('다른 뜻')
        elif t.startswith('임신'):
            answers.append('가정·희망' if re.match(r'임신(?:하[면지겠]|할|안|해(?:[!랏줘라애엇]|보|야|$)|하고싶|시키(?:지|면|고싶|려)|시켜[줘주라쥐]|한것처럼|되[면어버]|한것처럼|하기싫|이아니|을피|하기는싫|했으면|이나|하면(?!서)|하지|시켜$|시킬|하는게|이될|해달)',x[a:]) else '')
        elif cat in EVENT and (any(hit.start()<=min(4,len(t))+2 for hit in MODAL.finditer(phrase)) or re.match('^(?:을|를|은|는|이|가|에|에서|이나|라도)?(?:안[하쓰되]|못[하해]|없|부족|해도|내일|좀와줘|받을예정|시키지|중지|금지|시켜라|할(?!때마다)|하자|할까|해[!~?]|하지않|하러갈|해주(?!며|고있|는|면서|었다|었어|셨)|줘|주세요|주라|면(?!서)|갈까|경험없|취급|부탁|해$|해봐)',right)):
            answers.append('가정·요청·부정')
        elif cat in EVENT and re.search('(?:해|해라|자|줘|주라|시켜|주세요|하자|해줘|해주라|줘요|합시다|죠|주세요)[!~.·?…]*$',x[a:]) and len(right)<6:
            answers.append('제안·요청')
        elif cat in EVENT and any(w in ('면','다면','ᆫ다면','려면','ᆯ까','ᆯ래','어라','ᆯ게요','ᆯ게','ᆯ까요','자','어야지','겠') and p in ('EC','EF','EP') for w,p,u,v in line['tokens'] if b-1<=u<b+3):
            answers.append('시제·조건')
        elif cat in EVENT and re.search('고나면|고싶|예정|한다면|간다면|가고싶|갈까|부려도|달라고|고싶어|하는게어때|주실|다고하면|하란|경험없|하지말|본적없|을못|하지않|라면|하고싶|바라|하고싶|해도괜찮|생각없|하자는|주세|할때까지|까지[0-9]+년|시켜주|해줘|시키지|해볼까|상상|약속|하기싫|부탁|면안|기대|해봐|말라고|해주라',phrase):
            answers.append('가정·요청·부정')
        elif re.search('한마터면|한마디로비유|한마디로말하자면|하마터면|만약|예를들면',left[-6:]) or re.search('^(?:해|하|을|를|좀)?(?:보여줘|해봐|해달|받아야지|와줘|가자|가지마|갈거|갈까|가고싶|가야지)',right):
            answers.append('제안·요청')
        elif overlap and morph_error(t,cat,overlap,a,b,left,right):
            answers.append('형태소 경계')
        elif len(t)==2 and cat in ('사건·상황','취향·행동') and not right.strip('~!?…·.') and x.endswith('?') and len(x)<9:
            answers.append('짧은 질문')
        else:
            return ''
    return answers[0] if answers and all(answers) else ''

def morph_error(t,cat,words,a,b,left,right):
    f,p,u,v=words[0]
    g,q,y,z=words[-1]
    if t=='의식' and re.match('감각|을선명|을유지|을집중|이돌|하지|해|하[는고]|이흐',right):return True
    if t in ('아내','화가','사관','내기','해지','기사','이혼','검사','하인','교사','고교','거인','위안','상인','안대','지각','공작','전생','의사','구두','배우','사장','미인','모자','궁전','형사','사촌','지옥','신전','사정','수사','의식','바람','성인','영웅','비서','임금','거실','기사','선생','오빠','소녀','소첩','치한','감시','거짓말','시체','처형','내성','부부') and not any(w==t and tag.startswith('NN') for w,tag,*_ in words):
        if v-u<=len(t)+2 or not PARTICLE.match(right):return True
    if not any(tag.startswith(('NN','NP','NR','VV','VA','XR','SL')) for _,tag,*_ in words):return True
    if len(t)==2:
        if u<a and v>=b and len(f)<=5 and f!=t and not PARTICLE.match(right) and left[-1:] not in '여남대소신':return True
        if z>b and y==b-1 and q.startswith(('NN','VA','VV')) and len(g)<=5:return True
        if len(words)>1 and (p.startswith(('J','E')) or q.startswith(('J','E'))) and cat not in EVENT:return True
        if u<a and v==a+1 and p in ('NNG','NP','MAG','NNB','MAJ','NNP') and g!=t and len(f)<=5:return True
        if u<a and z>b and len(words)>1:return True
        if u<a and v>b and not PARTICLE.match(right) and len(f)<7:return True
    if len(t)>2 and p in ('ETM','EF') and t[0] in '운은요':return True
    if len(t)>2 and u<a and v==b and p.startswith('NN') and len(f)==len(t)+1 and not t.endswith(('원','장','생','자','실','사','동','교','관','부','님','형','복')) and t[0] in '두나토요라은운이저':return True
    if len(t)>2 and u<a and v==a+1 and p=='NNG' and len(f)>=2 and t[0] not in '의에로는이가을를한인와과서게대':return True
    return False

def reason(r):
    reasons=[why(r['term'],r['category'],l) for l in r['lines']]
    return reasons[0] if all(reasons) else ''
