"""Secondary diagnostic on existing controls only. No new pairs."""
import time,signal,sys,json,random
from relation_prepare import OUT,read,compact,save,Counter
from tag_abc35 import split_server
from ocr_runtime import memory
def run():
    test=[(p['a'],p['b'],p['truth']) for p in read(OUT/'pilot.json') if p['truth'] in ('B','D','R')]
    random.Random(145).shuffle(test)
    diag=OUT/'direction'
    diag.mkdir(exist_ok=True)
    system="""태그 두 개의 분류 관계만 판정한다. 각 행은 [번호,왼쪽,오른쪽]이다. 모든 왼쪽이 오른쪽의 한 종류라면 '왼쪽이하위', 모든 오른쪽이 왼쪽의 한 종류라면 '오른쪽이하위', 그 외에는 '기타'를 쓴다. 동의어, 동시 등장, 연관성만으로는 종류에 해당하지 않는다. 각 쌍은 독립적이다."""
    options=['왼쪽이하위','오른쪽이하위','기타']
    jobs=[]
    for i in range(0,len(test),9):
        batch=test[i:i+9]
        for flip in [0,1]:
            rows=[[j,*([b,a] if flip else [a,b])] for j,(a,b,_) in enumerate(batch)]
            props={str(j):dict(type='string',enum=options) for j in range(len(rows))}
            schema=dict(type='object',properties=props,required=list(props),additionalProperties=False)
            body=dict(messages=[dict(role='system',content=system),dict(role='user',content=compact(rows))],
                  temperature=0,seed=27,max_tokens=192,cache_prompt=True,chat_template_kwargs={'enable_thinking':False},
                  response_format={'type':'json_schema','json_schema':{'name':'direction','schema':schema}})
            jobs.append((flip,batch,body))
    results={}
    with split_server(diag) as post:
        for flip,batch,body in jobs:
            r=post('/v1/chat/completions',body)
            response=json.loads(r['choices'][0]['message']['content'])
            for j,(a,b,t) in enumerate(batch):
                x=options.index(response[str(j)])
                label='other' if x==2 else 'BA'[x^flip]
                results.setdefault((a,b,t),[]).append(label)
    save('direction/results.json',[[a,b,t,*v] for (a,b,t),v in results.items()])
    print(Counter((k[2],*v) for k,v in results.items()),memory())
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    run()
