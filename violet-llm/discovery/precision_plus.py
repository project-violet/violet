from precision_final import *
# Require a stand-alone expression, even when the hit is part of a longer sentence.
BROKEN=re.compile('^(?:[을를의는은]|인[가-힣]{2,}|이랑|랑|[으]?로|에[게서]?|게|과|서|도|와|면|짱의|씨의|나는|하는|이[가-힣]|한[가-힣]|가[가-힣])')
OK=re.compile('^(의사$|의뢰|의무|의상|의식|의자$|의붓|의원|면접|면허|은신|은퇴|은발|은행|은밀|과거|과학|과외|과장|에로|에게$|서큐|서양|서비스|서점|서울|서로|서클|도서|도시|도쿄|도망|도전|도착|도움|도구|동|와이|와인|게이|게임|로리|로봇|로션|로맨|인간|인형|인기|인조|인생|인큐|한복|한국|한번|한달|이상|이웃|이름|이모|이야기|이세|이계|이혼|이성|이사|이종|이능|가슴|가족|가게|가정|가사|가까|가면|가루|가짜|가축|간)')
IDIOM=re.compile('뽑아내|쪼아내|빼내|잡아내|알아내|밀어내|깎아내|워스파이트|제안에|세탁바구니|바퀴벌레|군사력|기능[도가]내장|기사로쓰|짐승길|암부인|의식[을하이가]|바닷바람|바람이불|정액칵테일|팔씨름|가드나|도망칠수없|수인게|수인으|처녀막|안대요|최면술사|이기사|제자지|임신[할하]면|[가-힣]신음독')
VAGUE=re.compile('절대무리|[건은는이도]무리|무리야|싶|아니|아냐|않|안돼|안된다|불가능|[도가]못|못[가해하]|[한할]적없|[이가는은]없|[기을를]위해|어떤가|어때|목적|지않|처럼|같잖|것같|말이야[?]|해도|할때까지|할거|할수|시켜|시킬|시[키킬]려|한다면|하려|[가하]기로|[하가으려다]면(?!서)|지마|았으면|계획|예정|권유|금지|제발|실격|어떨|할게|해주|[해아어]줘|해랏|기대|할까|에가라|가자|줄래|줄게|줄거|해라|하자|[하가]야|겠|게해|하러|명령|[하가]기전|해볼|까지는|[하가]지않|주십시오|하세요|즐기렴|시켜|도돼|거야|라고[?!]|인가[?!]|건가요|해보|[하가]려고|어차피|가고싶|하길|[되될]면|용도로|하든|[하갈]래|[이하]라니|하지[?]|[는은]거[?]|[할될]테|이[라]면|할지|갈게|아직|[이을]라도|가야|받을수|하도록|하기로|해버려도|해버리면')
DONE=re.compile('했[어었지다던고네]|했다|하던|하고있|하는중|하는모습|당했|한적이|해버렸|했던|하곤|되었|됐다|끝났|시작했|시작됐다|시켰|당한|한뒤|해줬|당하고|중이|하면서|중인|하였|했던|하고말았|하고나서|해버리고말았|해준|해주고있|했던|[받당]았|받고있|[간갔]다|당해서|당하며|하네|하는데|하잖|해왔|했습|였어|체험했|해버린')
def plus(r,p):
    if p['gate']:return p['gate']
    t=r['term'];c=r['category']
    if len(t)>2 and BROKEN.match(t) and not OK.match(t):return '어절 앞부분 혼입'
    for l in r['lines']:
        if why(t,c,l) or extra(t,c,l):continue
        x=l['text']
        if re.search('사주셔서|팀원[을]?모집|[번식]역자|번역팀|역[/·]식|후원자|감사드립니다|해설음독|음독파생|응시레벨|N[1-5][|총]|중학[|]|작가코멘트|작가후기|역주|편집후기',l['context']):continue
        for m in re.finditer(re.escape(t),x):
            a,b=m.span()
            if any(z.start()<=a and z.end()>=b and z.group()!=t for z in IDIOM.finditer(x)):continue
            tail=x[b:b+12];s=t+tail
            if t=='거짓말' and not re.search('거짓말(?:을|하|한|했|인|쟁이[야다])',s):continue
            if t.startswith('임신') and not re.search('임신(?:[했한중된과]|시켰|해버렸|해버리다|하고있|해서|[0-9]|이었|검사|테스트.*두줄|확정|/|당했|당해버렸|이야[!.]|사실)',x[a:]):continue
            if t in ('거짓말','졸업','도망','지각','대머리','가면','바람','임신','의식','처녀','조교','항복','변태','짐승','아이돌','여우','괴물','지옥','부인','수인') and re.search('같[은아]|처럼|[이가는은]아니|실격|거짓말이지|[가-힣]길[?]|돼지|에가라|절대무리',s):continue
            if not DONE.search(s) and (c in EVENT or t.endswith(('화','퇴치','연습','술','촬영','여행','교미','지배','노예','축제'))):
                if VAGUE.search(s,max(0,len(t)-3)):continue
                if re.search('내일|만약|나중에|다음에|마치|비유|어쩌면|설마|앞으로|아직|바라|대신|어떻게든',x[max(0,a-8):a]):continue
                if c=='사건·상황' and (('?' in s or '？' in s) or len(x.strip('!?.~…√ '))<=len(t) or re.search('하고[가놀]|[를을]권|[로으]결정|는한편|라는게|나하[자고]|부터라|상대로인식|[하가]기로|준비|[할될]때|[해하]볼|[하가]고자|하기[로엔]|해버려[!~]?$|하자고|했으면|명령|간다면|하는법',s)):continue
                if re.search('어차피|[하해]자$|[해하]봐|[해하]주세요|[해하]줄|짱의|[은는이가]아니|시켜줘|어떨까',s):continue
            return ''
    return '실제 의미·발생 근거 부족'

def confirm():
    prev=evaluation()
    rows=[r for r in corpus() if not r['dev'] and not r['test'] and (r['work_id'],r['term']) not in prev]
    return random.Random(271231).sample(rows,500)
def display(a,b):
    for i,r in enumerate(confirm()[a-1:b],a):
        t=r['term']
        def view(l):
            x=l['text']
            if len(x)<len(t)+3:x=l['context']
            j=x.index(t)
            return x[max(0,j-5):j+len(t)+9]
        ls=r['lines']
        print(i,t,r['category'][0],'/'.join(view(l) for l in (ls if len(ls)<=3 else ls[:2]+ls[-1:])))
if __name__=='__main__':
    a=evaluation()
    rows=[(p,plus(r,p),a[(p['work_id'],p['term'])][1]) for r,p in run() if (p['work_id'],p['term']) in a]
    for level in (1,.3,.2,.15,.1):
        c=Counter(y for p,h,y in rows if not h and p['risk']<level)
        print(level,c,c[1]/(sum(c.values())-c[0]))
