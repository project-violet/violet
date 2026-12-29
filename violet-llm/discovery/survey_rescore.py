"""Retry only the noun stratum, with the original candidate prompt."""
from survey_sample import ROOT,load,save
from classify import request_data,CATEGORIES
from tag_abc35 import split_server
from tag_engine import compact
from ocr_runtime import MODEL,memory
import json,time,hashlib,signal,sys

def run():
    nouns=load('nouns.json')['sample']
    rows=[r for r in load('sample.json') if nouns[r['term']]]
    out=ROOT/'nouns'
    out.mkdir(exist_ok=True)
    jobs=[]
    for j in range(0,len(rows),80):
        batch=rows[j:j+80]
        body=dict(request_data(batch),cache_prompt=True,seed=27)
        sig=hashlib.sha256(compact([MODEL.name,body]).encode()).hexdigest()
        path=f'nouns/batch{j:04}.json'
        if (ROOT/path).exists() and load(path)['sig']==sig:continue
        jobs.append((path,body,sig,batch))
    if not jobs:return
    with split_server(out) as post:
        for path,body,sig,batch in jobs:
            start=time.monotonic()
            r=post('/v1/chat/completions',body)
            ch=r['choices'][0]
            assert ch['finish_reason']=='stop'
            result=json.loads(ch['message']['content'])
            assert set(result)==set(CATEGORIES)
            sec=round(time.monotonic()-start,3)
            save(path,dict(sig=sig,ids=[x['id'] for x in batch],result=result,seconds=sec,usage=r['usage']))
            print(path,sec,flush=True)
    print('released',memory())
if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    run()
