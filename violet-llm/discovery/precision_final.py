from precision_trial import LEVELS
from quality_corpus import *
import re

def refs():
    out={}
    for line in (DEST/'reference.txt').read_text().splitlines():
        code,*ids=map(int,line.split())
        out.update(dict.fromkeys(ids,code))
    return out

from precision_rules import why,EVENT
meta=re.compile('시험성적결과표|수험번호|실전모의고사|일본어실력향상|일본어능력시험|본강의|응시레벨|코믹마켓[0-9]|역주[:：]|역자주|무단복제|유료강의|이책을손에|작가의말|다운로드|번역자|식자후기')
wrong=re.compile('처녀막|오줌구멍|대역죄|환각통|분투기|보수금|함선소녀|도서위원회|공연인데|검사받|의식이|의식을차|의식하|의식해|아기방|조수가튀|기교미|사냥감|[귀기]저기졸업|내장춘|후타로|후타나리아|가면[서련]|[막닫]혀로|변태년')
conditional=re.compile('처럼|같은|같[아네]|취급|인척|행세|비유|마찬가지|역할|흉내|다며[?!]|아니|아냐|아닌|없[다어는죠지이]|말도안|못하|안[해했하돼되입가]|하지|지않|지못|지마|아닐|않으|않는|금지|싫|걱정|불가능|억제|막는|깜빡|요구|원하|하자|줘|갈래|갈까|할까|줄테|줄거|줄게|해주$|했으면|해줬으면|겠|싶|할수|할것|할테|할거|할게|시킬|가기로|하러|하기위|을위해|를위해|할때까지|보여줘|해봐|되라고|될거|할래|주렴|을까|려했|려고|치면|거라고|하실|라면|되면|가도|해도|면[?!]|[으시하리]면(?!서)|부탁|제발|어때|어떠|말이에요|바라|하시죠|해줄|[라랏]고[!]|해볼|까지해|도록|수있[는지]|수없|해야|삼을|지름길|기전에|할지|하는거[?]|할생각|할예정|가야|하려|하고서|신고하거나')
def extra(t,c,l):
    x=l['text']
    if meta.search(l['context']):return '본문 외 문구'
    if t=='거짓말' and not re.search('거짓말[을하했한쟁인해이었]',x):return '감탄 가능성'
    if len(t)>2 and re.match('^(?:[의을를는게면]|과의|이랑|랑|으로|하는)',t) and not t.startswith(('의사','의뢰','의무','의상','의식','의자','의붓','의원','면접','면허')):return '앞말과 연결된 조각'
    for m in re.finditer(re.escape(t),x):
        a,b=m.span()
        s=x[a:b+9]
        if any(z.start()<=a and z.end()>=b and z.group()!=t for z in wrong.finditer(x)):continue
        if t=='아기방' and not re.search('침대|꾸미|만들|준비',s):continue
        if len(t)>=3 and t[0] in '에로도이가은한과와' and not re.search('했|하는|하고있|버렸|면서|받았|했던',s) and any(u<=a and v==a+1 and (p.startswith(('J','E')) or u<a) for w,p,u,v in l['tokens']):continue
        if re.match('^(?:[이가을를는은도])?(?:아니|아닌|안입|안해|아냐|없어|인척|행세|가기로|처럼)',x[b:]):continue
        if t.startswith('임신') and re.search('시[키켜킬]|걱정|안|할|해[!이]|하도록|당합|모[듈들]|없|버리면|됩니다',s) and not re.search('시켰|시켜버렸',s):continue
        if re.search('했다|했어|했었|해봤|해버렸|하고있|되었|시작하|하러왔|하고말았|면서|중인|하러온|했던|이된지',s[:len(t)+6]):return ''
        if c=='관계' and not re.search('처럼|취급|역할|이되는|이된건|가되|가아니|이아니|마찬가지|말도안|지말|고싶|사귀|부탁|해줘|라면',s):return ''
        if c in EVENT or t in ('처녀','경찰','미남','노화','알몸','여우','지각'):
            if conditional.search(s,max(0,len(t)-2)) or re.search('내일|만약|다음주|으면|했다면|없었으면|이번주말',x[max(0,a-9):a]):continue
            if re.search('(?:안입|해줘|해주세요|하자|안돼|하고싶|해볼까|하고싶어)',l['context'].partition(x)[2][:14]) and b==len(x):continue
            if re.search('(?:해|하자|시켜|시켜랏|쳐봐|하고|쳐|하라고|해라|해봐|했으면|한다고|될까|할래|해야지|싶어|할게)[!~.…?]*$',s):continue
            if t=='도망' and len(s)<4:continue
        return ''
    return '문맥·어절 재검토'
def gate(r,p):
    if p['reason']:return p['reason']
    reasons=[why(r['term'],r['category'],l) or extra(r['term'],r['category'],l) for l in r['lines']]
    return reasons[0] if all(reasons) else ''
def run():
    for r,p in zip(corpus(),load_rows(DEST/'predictions.jsonl')):
        assert all(r[k]==p[k] for k in ('work_id','term','dev','test'))
        p['gate']=gate(r,p)
        yield r,p
if __name__=='__main__':
    rows=[p for r,p in run()]
    for key,d in [('dev',readings()),('test',refs())]:
        for level in [1,.4,.3,.25,.2,.18,.15]:
            c=Counter(d.get(p[key],1) for p in rows if p[key] and not p['gate'] and p['risk']<level)
            print(key,level,c,c[1]/(sum(c.values())-c[0]))

def fresh():
    return random.Random(271230).sample([r for r in corpus() if not r['dev'] and not r['test']], 500)

def display(a,b):
    for i,r in enumerate(fresh()[a-1:b],a):
        t=r['term']
        def view(l):
            x=l['text']
            if len(x)<len(t)+4:x=l['context']
            j=x.index(t)
            return x[max(0,j-6):j+len(t)+10]
        print(i,t,r['category'][0],'/'.join(view(l) for l in r['lines'][:3]))

def evaluation():
    d={}
    for line in (DEST/'final.txt').read_text().splitlines():
        code,*ids=map(int,line.split())
        d.update(dict.fromkeys(ids,code))
    return {(r['work_id'],r['term']):(i,d.get(i,1)) for i,r in enumerate(fresh(),1)}
