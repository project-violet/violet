import json, socket, subprocess, time, hashlib
from urllib.request import Request
import numpy as np
from relation_prepare import OUT,read,compact
from ocr_runtime import GENERAL,OPENER,stop,server_environment
from tag_engine import digest

def embed():
    model=GENERAL.parent.parent/'Qwen3-Embedding-0.6B-Q8_0.gguf'
    assert digest(model)=='06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439'
    tags=[x[0] for x in read(OUT/'tags.json')]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    url=f'http://127.0.0.1:{port}'
    with (OUT/'embed.log').open('w') as log:
        p=subprocess.Popen([str(GENERAL),'-m',str(model),'--embedding','--pooling','last','-c','2048','-b','2048','-ub','2048','-np','1','--no-webui','--port',str(port),'--host','127.0.0.1'],stdout=log,stderr=log,env=server_environment(False))
    try:
        for _ in range(150):
            if p.poll()!=None:raise RuntimeError('see embed.log')
            try:
                with OPENER.open(url+'/health',timeout=1):break
            except OSError:time.sleep(.2)
        vec=[]
        start=time.monotonic()
        for j in range(0,len(tags),96):
            part=tags[j:j+96]
            req=Request(url+'/v1/embeddings',compact(dict(input=part,encoding_format='float')).encode(),{'Content-Type':'application/json'})
            with OPENER.open(req,timeout=60) as resp:batch=json.load(resp)['data']
            assert sorted(i['index'] for i in batch)==list(range(len(part)))
            vec.extend(i['embedding'] for i in sorted(batch,key=lambda x:x['index']))
            if not j%960:print(j,round(time.monotonic()-start,2),flush=True)
        x=np.asarray(vec,dtype='f')
        assert np.isfinite(x).all() and np.linalg.norm(x,axis=1).min()>0
        np.save(OUT/'vectors.npy',x/np.linalg.norm(x,axis=1,keepdims=True))
        print(x.shape,time.monotonic()-start)
    finally:stop(p)
if __name__=='__main__':embed()
