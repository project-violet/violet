"""A single local model process with memory limits for OCR classification."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'metal'))
from bench_mtp_single import memory, stop, OPENER, MODEL

GENERAL = ROOT / '.runtime/llama-violet-b13729-general/llama-server'
GUIDED = ROOT / '.runtime/llama-violet-b13729-guided/llama-server'
LITERALS = ROOT / '.runtime/llama-violet-b13729-literals/llama-server'


def command(port, *, slots, mtp, ubatch, cache, checkpoints, guided, literals=False):
    if literals and (guided or slots != 1 or not mtp):
        raise ValueError('Literal proposals require one MTP slot and the literals build')
    binary = LITERALS if literals else GUIDED if guided else GENERAL
    cmd = [str(binary), '-m', str(MODEL),
           '--host', '127.0.0.1', '--port', str(port), '-np', str(slots),
           '-c', str(2048*slots), '-b', str(max(512, ubatch)), '-ub', str(ubatch),
           '--lazy-mode', 'on', '--cache-ram', '0', '--no-webui', '--no-warmup', '--no-slots',
           '--spec-type', 'draft-mtp' if mtp else 'none']
    if cache:
        cmd += ['--cache-prompt', '--ctx-checkpoints', str(checkpoints)]
    else:
        cmd.append('--no-cache-prompt')
    if mtp:
        cmd += ['--spec-draft-n-max', str(mtp)]
    return cmd


def server_environment(literals, literal_keys=None):
    env = {k:v for k,v in os.environ.items() if not k.startswith(('VIOLET_', 'LLAMA_ARG_'))}
    if literals:
        import json
        from classify import CATEGORIES
        # Match the common space before a key. Only schema names enter the hint vocabulary.
        keys = CATEGORIES if literal_keys is None else literal_keys
        env['VIOLET_MTP_LITERALS'] = '\n'.join(' ' + json.dumps(c, ensure_ascii=False) + ':' for c in keys)
    return env


def normal_pressure():
    try:
        return subprocess.check_output(['/usr/sbin/sysctl','-n','kern.memorystatus_vm_pressure_level'],
                                       stderr=subprocess.DEVNULL,timeout=2).strip()==b'1'
    except (OSError,subprocess.SubprocessError):
        return False


def missing_model_gib():
    """Darwin mincore checks existing file residency without reading model weights."""
    import mmap
    import ctypes as ct
    if sys.platform!='darwin':
        return float('inf')
    try:
        mincore=ct.CDLL(None).mincore
        mincore.argtypes=[ct.c_void_p,ct.c_size_t,ct.c_void_p]
        mincore.restype=ct.c_int
        missing=0
        for path in (MODEL, MODEL.with_name(MODEL.name.replace('-00001-of-', '-00002-of-'))):
            with path.open('rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_COPY) as view:
                count=(len(view)+mmap.PAGESIZE-1)//mmap.PAGESIZE
                flags=ct.create_string_buffer(count)
                addr=ct.addressof(ct.c_char.from_buffer(view))
                if mincore(addr,len(view),flags):
                    return float('inf')
                missing+=sum(1 for x in flags.raw if not x & 1)
        return missing*mmap.PAGESIZE/(2**30)
    except (AttributeError,BufferError,OSError,ValueError):
        return float('inf')


def warm_headroom(free,total):
    return free>=10.75 and total>=52 and normal_pressure() and free-missing_model_gib()>=8


@contextmanager
def server(record, log, *, seconds_limit=None, literal_keys=None):
    stable = 0
    warm = record.get('check_residency',False)
    warm_samples = 0
    last_swap = None
    for _ in range(26):
        free, file, swap = memory()
        if free >= 16.75 and free + file >= 50 and (not warm or normal_pressure()):
            stable += 1
            if stable >= 2:
                break
        else:
            stable = 0
        if warm and warm_headroom(free,free+file):
            warm_samples = warm_samples+1 if swap==last_swap else 1
            if warm_samples>=11:
                print('Stable resident model cache, combined GiB',round(free+file,2),flush=True)
                break
        else:
            warm_samples = 0
        last_swap=swap
        time.sleep(3)
    else:
        raise RuntimeError('Insufficient memory for model startup')
    record.update(free_start=free, min_free=free, min_total=free+file)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    literals = record.get('literals', False)
    cmd = command(port, literals=literals, **{k:record[k] for k in ('slots','mtp','ubatch','cache','checkpoints','guided')})
    env = server_environment(literals, literal_keys)
    print('Starting local server, free GiB', round(free,2), flush=True)
    done = threading.Event()
    start = time.monotonic()

    def guard():
        try:
            next_pressure=start
            while not done.wait(.20):
                f, c, s = memory()
                record['min_free'] = min(f, record['min_free'])
                record['min_total'] = min(f+c, record['min_total'])
                if f < 6 or f+c < 22 or s > swap:
                    raise RuntimeError('memory limit')
                if warm and time.monotonic()>=next_pressure:
                    if not normal_pressure():
                        raise RuntimeError('memory limit')
                    next_pressure=time.monotonic()+1
                if seconds_limit and time.monotonic()-start > seconds_limit:
                    raise RuntimeError('time limit')
        except Exception as exc:
            record['guard'] = str(exc)
            print('Stopping local server', record['guard'], file=sys.stderr, flush=True)
            stop(proc)

    proc = subprocess.Popen(cmd, stdout=log, stderr=log, env=env)
    watcher = threading.Thread(target=guard, daemon=True)
    watcher.start()
    try:
        while proc.poll() is None and time.monotonic()-start < 35:
            try:
                with OPENER.open(url+'/health', timeout=.5) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(.20)
        else:
            raise RuntimeError('Server initialization failed')
        yield url
    finally:
        done.set()
        watcher.join()
        stop(proc)
        record.update(runtime=time.monotonic()-start, swapouts=memory()[2]-swap, exit_code=proc.returncode)
    if 'guard' in record or record['swapouts'] or record['exit_code']:
        raise RuntimeError('Interrupted local server run')


def fast_settings(mode='fast'):
    depth = {'fast': 4, 'reuse': 2, 'turbo': 8}[mode]
    return dict(slots=1, mtp=depth, ubatch=256, cache=True, checkpoints=4, guided=False,
                literals=mode == 'turbo')


@contextmanager
def local_classifier(mode='fast', *, stats=None):
    """Launch the server on the first miss. Use from the main thread only."""
    from rank import OUT

    class Local:
        open = staticmethod(OPENER.open)
        endpoint = None

        def url(self):
            if self.stopped():
                raise RuntimeError('Local inference stopped')
            if self.endpoint is None:
                try:
                    self.endpoint = stack.enter_context(server(record, log))
                except Exception:
                    record.setdefault('guard', 'server unavailable')
                    raise
            return self.endpoint

        def stopped(self):
            return 'guard' in record or 'exit_code' in record

    record = stats if stats is not None else {}
    record.update(fast_settings(mode))
    local = Local()
    local.mode = mode
    local.cache = OUT / ('cache-' + mode)
    local.cache.mkdir(exist_ok=True)
    with ExitStack() as stack:
        log = stack.enter_context((local.cache/'server.log').open('a'))
        old = signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
        stack.callback(signal.signal, signal.SIGTERM, old)
        yield local
