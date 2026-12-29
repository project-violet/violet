"""Single-slot MTP timings on macOS. Record counters and digests only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'discovery'))

BINARY = ROOT / '.runtime/llama-violet-b13729-hc/llama-server'
MODEL = Path.home() / 'models/Qwen4-35B-A3B-GGUF/Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf'
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
PROMPTS = {
    'ko': '비가 내리기 직전 지하철역에서 우연히 같은 우산을 고른 두 사람의 이야기를 한국어 단편 소설로 써 줘. 구체적인 풍경과 대화를 넣어 1500자 이상 길게 써 줘.',
    'code': 'Write a complete Python implementation of a fixed-capacity LRU cache using a dictionary and a doubly linked list. Include type hints, explanatory comments and at least five unit tests. Start with the code.',
    'explain': 'Explain how memory bandwidth, arithmetic intensity, and batching affect a GPU running a language model. Give several concrete numerical examples and worked calculations in at least 600 words.',
}


def workloads():
    from bench_formats import cases, make_request
    tests = []
    for name, prompt in PROMPTS.items():
        tests.append((name, dict(messages=[dict(role='user', content=prompt)],
                                 max_tokens=192, ignore_eos=True)))
    for name, rows, prompt in cases()[:2]:
        tests.append((name, make_request(rows, prompt, 'korean')))
    return tests


def send(url, name, payload):
    body = dict(payload)
    body.update(stream=True, stream_options={'include_usage': True},
                cache_prompt=False, seed=27, temperature=0,
                chat_template_kwargs={'enable_thinking':False})
    encoded = json.dumps(body, sort_keys=True).encode()
    req = urllib.request.Request(url + '/v1/chat/completions', encoded,
                                 {'Content-Type': 'application/json'})
    finish = first = stats = usage = None
    parts = []
    start = time.perf_counter()
    with OPENER.open(req, timeout=20) as stream:
        for line in stream:
            if not line.startswith(b'data:'):
                continue
            data = line[5:].strip()
            if data == b'[DONE]':
                break
            item = json.loads(data)
            if 'error' in item:
                raise RuntimeError('Server returned an error')
            if item.get('timings'):
                stats = item['timings']
            if item.get('usage'):
                usage = item['usage']
            for choice in item.get('choices', []):
                piece = choice.get('delta', {}).get('content')
                if piece:
                    if first is None:
                        first = time.perf_counter()
                    parts.append(piece)
                if choice.get('finish_reason'):
                    finish = choice['finish_reason']
    end = time.perf_counter()
    if first is None or not stats or not usage or not finish:
        raise RuntimeError(f'Incomplete {name} timings')
    n = stats['predicted_n']
    if n != usage['completion_tokens'] or stats['cache_n'] != 0:
        raise RuntimeError(f'Unexpected token counts for {name}: {stats}, {usage}')
    if not name.startswith('first') and n != body['max_tokens']:
        raise RuntimeError(f'Wrong reply length for {name}: {n}')
    output = ''.join(parts).encode()
    row = dict(case=name, finish=finish, input_hash=hashlib.sha256(encoded).hexdigest(),
               output_hash=hashlib.sha256(output).hexdigest(), ttft_ms=round((first-start)*1000,3),
               elapsed_ms=round((end-start)*1000,3), **stats)
    if name.startswith('first'):
        from bench_formats import resolve
        if finish != 'stop':
            raise RuntimeError('OCR response incomplete')
        labels, bad, dup, ambiguous = resolve(json.loads(output), 'korean', 80)
        row.update(label_hash=hashlib.sha256(bytes(labels)).hexdigest(),
                   selected=sum(x>0 for x in labels), bad=bad, dup=dup, ambiguous=ambiguous)
    return row


def memory():
    vm = subprocess.check_output(['/usr/bin/vm_stat'], text=True)
    page = int(re.search(r'page size of (\d+)', vm)[1]) / (2**30)
    fields = {k:int(n) for k,n in re.findall(r'^([^:]+):\s+(\d+)\.', vm, re.M)}
    return fields['Pages free']*page, fields['File-backed pages']*page, fields['Swapouts']


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def bench(out, order, mtp, tests, *, strict_guard=False):
    free, file, swap = memory()
    print(f'Run {order} MTP={mtp} free={free:.1f} GiB file={file:.1f} GiB', flush=True)
    min_total, min_free = (48, 13) if strict_guard else (44, 10)
    if free+file < min_total or free < min_free:
        raise RuntimeError('Too little memory before startup')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    cmd = [str(BINARY),'-m',str(MODEL),'--host','127.0.0.1','--port',str(port),
           '-np','1','-c','2048','-b','512','-ub','256','--lazy-mode','on',
           '--cache-ram','0','--no-cache-prompt','--no-webui','--no-warmup','--no-slots',
           '--spec-type','draft-mtp' if mtp else 'none']
    if mtp:
        cmd += ['--spec-draft-n-max', str(mtp)]
    env = {k:v for k,v in os.environ.items() if not k.startswith(('VIOLET_', 'LLAMA_ARG_'))}
    begin = time.monotonic()
    event = threading.Event()
    record = dict(order=order, mtp=mtp, free_start=free, min_free=free, min_free_file=free+file)
    def guard():
        try:
            while not event.wait(.20 if strict_guard else .35):
                f, c, s = memory()
                record['min_free'] = min(f,record['min_free'])
                record['min_free_file'] = min(f+c,record['min_free_file'])
                elapsed = time.monotonic()-begin
                if strict_guard:
                    stop_now = s > swap or f+c < 22 or f < 6 or elapsed > 42
                else:
                    stop_now = s > swap + 16 or f+c < 14 or (f<4 and f+c<20) or elapsed > 60
                if stop_now:
                    raise RuntimeError('Memory or time limit')
        except Exception as exc:
            record['guard'] = str(exc)
            print('Stopping server:', exc, flush=True)
            stop(proc)
    with (out / f'{order}.jsonl').open('x') as stream, (out / f'{order}.log').open('x') as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=log, env=env)
        watcher = threading.Thread(target=guard,daemon=True)
        watcher.start()
        try:
            while proc.poll() is None:
                try:
                    with OPENER.open(url+'/health',timeout=.6) as r:
                        if r.status == 200:
                            break
                except OSError:
                    time.sleep(.25)
            else:
                raise RuntimeError('Server failed to initialize')
            warm = dict(messages=[dict(role='user',content='Describe in detail how to sort a very large list of numbers on a modern computer.')],max_tokens=80,ignore_eos=True)
            for name,payload in [('warmup',warm)] + tests:
                row = send(url,name,payload)
                row.update(order=order,mtp=mtp)
                if bool(row.get('draft_n')) != bool(mtp):
                    raise RuntimeError(f'MTP mode mismatch in {name}')
                stream.write(json.dumps(row)+'\n')
                stream.flush()
                print(name, row['predicted_n'], 'tok', round(row['predicted_per_second'],2),
                      't/s TTFT', round(row['ttft_ms']), 'ms accept',
                      row.get('draft_n_accepted',0), '/', row.get('draft_n',0), flush=True)
        finally:
            event.set()
            watcher.join()
            stop(proc)
            record.update(seconds=round(time.monotonic()-begin,2), swapouts=memory()[2]-swap,
                          exit_code=proc.returncode)
            print(record,flush=True)
            (out/f'{order}.json').write_text(json.dumps(record,indent=2)+'\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    parser.add_argument('orders', type=int, nargs='+', choices=range(1,7))
    args = parser.parse_args()
    args.out.mkdir(exist_ok=True)
    tests = workloads()
    for order in args.orders:
        bench(args.out,order,(0,1,2,2,1,0)[order-1],tests if order<=3 else tests[::-1])
        if order != args.orders[-1]:
            time.sleep(2)


if __name__=='__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()
