"""Run only the existing 35B model. No trial-specific VM thresholds or fallback."""
from contextlib import contextmanager
import json
import socket
import subprocess
import time
from urllib.request import Request

from ocr_runtime import MODEL as LOCAL_MODEL, OPENER, command, server_environment, stop
from tag_engine import compact

MODEL = LOCAL_MODEL.name
PROFILE = 'qwen4-35b-metal-single-v1'
CACHE = 'cache35'


@contextmanager
def mapped_server(root, *, checkpoints=1, slots=1):
    if not MODEL.startswith('Qwen4-35B-A3B-') or not LOCAL_MODEL.is_file():
        raise RuntimeError('Existing Qwen4 35B model unavailable')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}'
    cmd = command(port, slots=slots, mtp=0, ubatch=256, cache=True, checkpoints=checkpoints, guided=False)
    if slots>1:
        cmd += ['-lv','1']
    with (root/'qwen35.log').open('w') as log:
        proc = subprocess.Popen(cmd, env=server_environment(False), stdout=log, stderr=log)

    def post(path, body):
        req = Request(url+path, compact(body).encode(), {'Content-Type':'application/json'})
        with OPENER.open(req, timeout=180) as res:
            return json.load(res)

    try:
        for _ in range(600):
            if proc.poll() is not None:
                raise RuntimeError('Qwen server stopped. See qwen35.log')
            try:
                with OPENER.open(url+'/health', timeout=1):
                    break
            except OSError:
                time.sleep(.25)
        else:
            raise TimeoutError('Qwen startup timed out')
        yield post
    finally:
        stop(proc)
