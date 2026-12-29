from survey_sample import ROOT,load,save
from tag_abc35 import split_server
from ocr_runtime import MODEL,memory
from tag_engine import compact
from classify import CATEGORIES
import hashlib,time,sys,signal,json
PROMPT="""한국어 만화 검색용 소재 태그를 발굴한다. 입력은 번호와 OCR에서 나온 한글 표현이다. 번호는 각 목록에서 한 번만 사용한다.
문맥 없이도 독립적으로 검색할 만한 구체적인 명사, 명사구, 사건과 행동을 골라 가장 적합한 범주에 번호를 넣는다. 인명, 특정 작품명, 단순 호칭, 대명사, 흔한 일상어, 대사 조각은 제외한다. 다른 단어를 상상해서 채우지 않는다.
조사, 활용, 오타 하나를 교정하면 명백한 검색 태그가 되는 경우에 한해 9번으로 분류하고 다른 범주에서는 뺀다. 판단이 어려우면 제외한다.
"""+' '.join(f'{i}={c}' for i,c in enumerate(CATEGORIES+['교정후보'],1))+'. 번호 목록은 오름차순으로 출력하고 비면 빈 배열로 둔다.'
props={str(i):dict(type='array',items=dict(type='integer')) for i in range(1,10)}
schema=dict(type='object',properties=props,required=list(props),additionalProperties=False)
def run():
    rows=load('sample.json')
    jobs=[]
    for j in range(0,len(rows),100):
        group=rows[j:j+100]
        text='\n'.join(f"{i} {r['term']}" for i,r in enumerate(group,1))
        body=dict(messages=[dict(role='system',content=PROMPT),dict(role='user',content=text)],
                  temperature=0,seed=27,max_tokens=480,cache_prompt=True,chat_template_kwargs={'enable_thinking':False},
                  response_format={'type':'json_schema','json_schema':{'name':'tags','schema':schema}})
        sig=hashlib.sha256(compact([MODEL.name,body]).encode()).hexdigest()
        file=f'batch{j:04}.json'
        if (ROOT/file).exists() and load(file)['sig']==sig:continue
        jobs.append((file,sig,body))
    if not jobs:return
    print(len(jobs),memory(),flush=True)
    with split_server(ROOT) as post:
        for file,sig,body in jobs:
            start=time.monotonic()
            r=post('/v1/chat/completions',body)
            ch=r['choices'][0]
            assert ch['finish_reason']=='stop'
            result=json.loads(ch['message']['content'])
            assert set(result)==set(props)
            sec=round(time.monotonic()-start,3)
            save(file,dict(sig=sig,result=result,model=MODEL.name,usage=r['usage'],seconds=sec))
            print(file,sec,r['usage']['completion_tokens'],flush=True)
    print('released',memory())
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    run()
