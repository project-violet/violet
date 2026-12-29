"""Matched A/B/C comparison on local Qwen4. No application writes."""
from tag_abc import SYS, prompt, sample, DEFAULT, compact, read
from ocr_runtime import MODEL,memory,command,normal_pressure,stop,server_environment,OPENER
import socket,threading,subprocess,json
from contextlib import contextmanager
from urllib.request import Request
import itertools,hashlib,time,sys,signal
from pathlib import Path

ROOT=DEFAULT/'abc35_rows'
SYS=SYS.split('출력은')[0]+'''작품을 구별할 수 있는 핵심 소재를 우선하되 내용이 확실하면 짧은 대사도 근거로 쓴다. 태그별로 가장 명확한 OCR 행 번호 하나를 숫자로 쓴다. JSON의 tags 배열에 tag와 line을 담는다. 근거가 없으면 빈 배열을 쓴다.'''
item=dict(type='object',properties=dict(tag=dict(type='string'),line=dict(type='integer')),
          required=['tag','line'],additionalProperties=False)
schema=dict(type='object',properties=dict(tags=dict(type='array',items=item)),
            required=['tags'],additionalProperties=False)

@contextmanager
def split_server(log_root=ROOT, cpu_layers=24):
    # CPU expert weights remain pageable. Keep the same pressure/swap and
    # runtime reserve checks as the full Metal run. Reserve 6 GiB above weights.
    f,c,swap=memory()
    weights=sum(p.stat().st_size for p in MODEL.parent.glob('*.gguf'))/2**30
    for _ in range(60):
        f,c,s=memory()
        if not normal_pressure() or s>swap:raise RuntimeError('memory pressure')
        if f+c>=weights+6:break
        time.sleep(2)
    else:raise RuntimeError(('headroom',f,c))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    cmd=command(port,slots=1,mtp=0,ubatch=256,cache=True,checkpoints=4,guided=False)
    cmd[cmd.index('-c')+1]='6144'
    cmd+=['--n-cpu-moe',str(cpu_layers),'--threads','4','--threads-batch','6']
    url='http://127.0.0.1:'+str(port)
    with (log_root/'server.log').open('w') as log:
        proc=subprocess.Popen(cmd,env=server_environment(False),stdout=log,stderr=log)
    done=threading.Event()
    def watch():
        try:
            while not done.wait(.6):
                free,files,s=memory()
                if free+files<18 or s>swap or not normal_pressure():
                    print('guard',free,files,s-swap,flush=True)
                    break
        finally:
            if not done.is_set():stop(proc)
    monitor=threading.Thread(target=watch,daemon=True)
    monitor.start()
    def post(path,body):
        req=Request(url+path,compact(body).encode(),{'Content-Type':'application/json'})
        with OPENER.open(req,timeout=120) as res:return json.load(res)
    try:
        for _ in range(240):
            if proc.poll() is not None:raise RuntimeError('server stopped')
            try:
                with OPENER.open(url+'/health',timeout=1):break
            except OSError:time.sleep(.25)
        else:raise TimeoutError()
        yield post
    finally:
        done.set()
        monitor.join()
        stop(proc)

def run():
    ROOT.mkdir(exist_ok=True)
    rows=sample()
    assert rows==read(DEFAULT/'abc27/sample.json')
    (ROOT/'sample.json').write_text(compact(rows))
    jobs=[]
    for i,x in enumerate(rows):
        for k in list(itertools.permutations('ABC'))[i%6]:
            path=ROOT/f'{i:02}{k}.json'
            body=dict(messages=[dict(role='system',content=SYS),dict(role='user',content=prompt(x,k))],
                      temperature=0,seed=27,max_tokens=512,cache_prompt=True,
                      chat_template_kwargs={'enable_thinking':False},
                      response_format={'type':'json_schema','json_schema':{'name':'tags','schema':schema}})
            sig=hashlib.sha256(compact([MODEL.name,body]).encode()).hexdigest()
            if path.exists() and read(path)['signature']==sig:continue
            jobs.append((path,body,sig))
    print('pending',len(jobs),memory(),flush=True)
    if not jobs:return
    with split_server() as post:
        for path,body,sig in jobs:
            start=time.monotonic()
            r=post('/v1/chat/completions',body)
            sec=round(time.monotonic()-start,3)
            ch=r['choices'][0]
            usage=r['usage']
            rec=dict(text=ch['message']['content'],seconds=sec,tokens=usage['prompt_tokens'],
                     out=usage['completion_tokens'],finish=ch['finish_reason'],signature=sig,model=MODEL.name)
            tmp=path.with_suffix('.tmp')
            tmp.write_text(compact(rec))
            tmp.replace(path)
            print(path.stem,sec,rec['tokens'],rec['out'],rec['finish'],flush=True)
    print('released',memory())

if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
    run()
