"""Rank residual annotation risk without using work identity or title."""
from collections import Counter
from quality_corpus import *
from precision_rules import why,reason
import re,math
def feature(r):
    t=r['term']
    bag=Counter()
    for line in r['lines']:
        x=line['text']; start=x.index(t);end=start+len(t)
        overlap=[z for z in line['tokens'] if z[2]<end and z[3]>start]
        suffix=x[end:end+9]
        text=x[start:end+9]
        window=x[max(0,start-7):end+9]
        bag['noun']+=any(w==t and p.startswith('NN') for w,p,u,v in overlap)
        bag['open']+=any(u<start and p.startswith(('NN','V','M','E','J')) for w,p,u,v in overlap)
        bag['close']+=any(v>end and p.startswith(('NN','V','M')) for w,p,u,v in overlap)
        bag['particle']+=any(u==end and p.startswith('J') for w,p,u,v in line['tokens'])
        bag['proper']+=any(p=='NNP' for w,p,u,v in overlap)
        bag['only']+=len(x.strip('!?.,~…· '))<=len(t)
        bag['long']+=len(x)>12
        bag['q']+='?' in text
        bag['noisy']+=bool(re.search('[ㄱ-ㅎㅏ-ㅣA-Za-z]',x))
        bag['rep']+=bool(why(t,r['category'],line))
        bag['uncertain']+=bool(re.search('겠|인가|니[?]|설마|라니|던가|일까|건가|려나|할까|그런|무슨|뭐야|혹시|[?]|있어[?]|있니',text))
        bag['maybe']+=bool(re.search('하고싶|싫|하고말|하지|같[은다아]|있으면|줄래|[를을]해|면|했으면|하려|해볼|줄게|라는|할|해라|해애|명령|고싶|시켜|하고싶|[주세]요|하면|말아|하자|할게|하고자|수있|주세요|해줘|한번|[가을]수|해서는|예정|도록|기만|하지마|해보|해줄|시킬|어줘|[해아]봐|해야|안돼|안해|해[!.~]|해$|줘|제발|처럼|취급|다니|[까니]요|계획',window))
        bag['neg']+=bool(re.search('아니|아닌|못|없|안하|없이|않|싫|말라|부정|아냐|안되|필요|금지|불가능|거절|하고자|이후로|반대|지마|지말|단순|별명|가정|만약|마치|대신',window))
        bag['past']+=bool(re.search('했다|했어|했지|하곤|하고있|였|던|했|갔|났|해준|었다|되었|됐다|줬|버렸다|한뒤|된지|이다|라고불|입니다|이에요|지금|입니다|에있|하고나|실제로|하는중|이었다',text))
        bag['meta']+=bool(re.search('후기|번역|식자|작가|역식|선생님께|작품|단행본|만화가|표지|편집|다음편|광고|오마케|협찬|감사드립니다|감사합니다',line['context']))
        bag['joined']+=bool(suffix and not re.match('^[^가-힣]|[을를의이가은는와과하해에도로한인들야라님씨적으만랑다한였나]',suffix))
        bag['predicate']+=any(p in ('EF','EC','ETM','EP','VX','VCN','JX') and w in ('면','다면','어야','어라','지','겠','ᆯ','ᆯ까','ᆯ게','으려고','자','시','나요','니','군','싶','말','아니','않','못','처럼','라도') for w,p,u,v in line['tokens'] if start<=u<=end+5)
    for k in list(bag):bag[k]/=len(r['lines'])
    bag.update({'class:'+r['category']:1,'src:'+r['origin']:1,'short':int(len(t)==2),'multiple':int(r['pages']>=2),'log_pages':math.log(r['pages']),'rank':math.log(r['rank']),'pending':int(r['pending']),'form':int(t!=r['lookup']),'ending':int(t.endswith(('하','해','할','시켜','시키','자','줘','되','고','면','아'))),'intercept':1})
    return bag

def train(rows,reg=2):
    import numpy as np
    labels=readings()
    feats=[feature(r) for r in rows]
    names=sorted(set().union(*feats))
    x=np.array([[f[k] for k in names] for f in feats])
    y=np.array([{0:.35,1:0,2:1,3:1,4:1}[labels.get(r['dev'],1)] for r in rows])
    penalty=np.eye(len(names))*reg
    penalty[names.index('intercept'),names.index('intercept')]=0
    w=np.zeros(len(names))
    for _ in range(15):
        prob=1/(1+np.exp(-(x@w)))
        delta=np.linalg.solve(x.T@((prob*(1-prob))[:,None]*x)+penalty,x.T@(prob-y)+penalty@w)
        w-=delta
        if np.max(abs(delta))<1e-7:break
    return dict(zip(names,map(float,w)))

def score(r,w):
    return 1/(1+math.exp(-sum(w.get(k,0)*v for k,v in feature(r).items())))
def fit():
    dev=subset('dev')
    labels=readings()
    oof=[]
    for i in range(5):
        model=train([r for r in dev if r['work_id']%5!=i])
        oof.extend((reason(r),score(r,model),labels.get(r['dev'],1)) for r in dev if r['work_id']%5==i)
    for level in (1,.6,.5,.45,.4,.35,.30,.25,.2,.15,.1):
        c=Counter(1 if label==1 else 0 if not label else 2 for excluded,p,label in oof if not excluded and p<level)
        print(level,c,round(c[1]/(c[1]+c[2]),4),round(c[1]/742,4))
    save(DEST/'weights.json',json.dumps(train(dev),ensure_ascii=False,indent=2))
if __name__=='__main__':fit()
