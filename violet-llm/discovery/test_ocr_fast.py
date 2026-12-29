"""Run with python3 -B -m unittest test_ocr_fast. No server or model required."""
import io
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import classify
import ocr_runtime
from bench_formats import make_request
from refine import STRICT
from scale import destination, parse_mode, run_batch


class FakeServer:
    def __init__(self, path):
        self.cache = path
        self.calls = 0

    def url(self):
        return 'http://127.0.0.1:9999'

    def open(self, req, timeout):
        self.calls += 1
        self.request = json.loads(req.data)
        return io.BytesIO(json.dumps({'choices': [
            {'finish_reason':'stop','message':{'content':json.dumps(self.answer)}}]}).encode())

    def stopped(self):
        return False


class OcrTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.old=self.root/'cache'
        self.old.mkdir()
        self.local=FakeServer(self.root/'cache-fast')
        self.local.cache.mkdir()
        self.rows=[{'term':w} for w in ('역장','산책','정원')]
        self.local.answer = {k:[] for k in classify.CATEGORIES}
        self.local.answer[classify.CATEGORIES[1]]=[1,2,0,4]
        self.local.answer[classify.CATEGORIES[2]]=[2,3]
        self.patcher=patch.object(classify,'OUT',self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_old_keys(self):
        for prompt in (classify.PROMPT, STRICT):
            old=json.dumps(make_request(self.rows,prompt,'korean')).encode()
            self.assertEqual(old,json.dumps(classify.request_data(self.rows,prompt)).encode())
            (self.old/(hashlib.sha256(old).hexdigest()+'.json')).write_text(json.dumps(self.local.answer))
            normal=classify.classify(self.rows,prompt)
            self.assertEqual(normal,run_batch(self.rows,prompt,self.local))
            self.assertEqual([r['term'] for r in normal],['역장','정원'])
        self.assertEqual(self.local.calls,0)

    def test_isolation_and_repeat(self):
        first=run_batch(self.rows,STRICT,self.local)
        self.assertEqual(first,run_batch(self.rows,STRICT,self.local))
        self.assertEqual(self.local.calls,1)
        self.assertEqual(self.local.request,dict(classify.request_data(self.rows,STRICT),seed=27,cache_prompt=True))
        self.assertEqual(list(self.old.iterdir()),[])
        self.assertEqual(len(list(self.local.cache.glob('*.json'))),1)

    def test_invalid_output_not_cached(self):
        self.local.answer={}
        with self.assertRaises(ValueError):
            classify.classify(self.rows,local=self.local)
        self.assertFalse(any(self.local.cache.iterdir()))

    def test_no_start_on_hit(self):
        with patch('rank.OUT',self.root), patch.object(ocr_runtime, 'server') as launch:
            with ocr_runtime.local_classifier() as local:
                body=json.dumps(classify.request_data(self.rows)).encode()
                original=self.old/(hashlib.sha256(body).hexdigest()+'.json')
                original.write_text(json.dumps(self.local.answer))
                self.assertEqual(len(run_batch(self.rows,classify.PROMPT,local)),2)
                self.assertIsNone(local.endpoint)
            launch.assert_not_called()

    def test_start_guard(self):
        with patch.object(ocr_runtime,'memory',return_value=(10,42,0)), \
             patch.object(ocr_runtime.time,'sleep'), patch.object(ocr_runtime.subprocess,'Popen') as launch:
            with self.assertRaisesRegex(RuntimeError,'memory'):
                with ocr_runtime.server(ocr_runtime.fast_settings(),None):
                    self.fail()
            launch.assert_not_called()

    def test_no_retries_after_guard(self):
        with patch('rank.OUT',self.root), patch.object(ocr_runtime, 'server', side_effect=RuntimeError('guard')) as launch:
            with ocr_runtime.local_classifier() as local:
                with self.assertRaisesRegex(RuntimeError, 'guard'):
                    run_batch(self.rows,STRICT,local)
            launch.assert_called_once()

    def test_turbo_settings(self):
        with patch('sys.argv', ['scale.py', '--turbo']):
            self.assertEqual(parse_mode('test'), 'turbo')
        self.assertEqual(destination('turbo').name, '100k-turbo')
        settings=ocr_runtime.fast_settings('turbo')
        cmd=ocr_runtime.command(1234, **settings)
        self.assertEqual(cmd[0], str(ocr_runtime.LITERALS))
        self.assertEqual(cmd[cmd.index('--spec-draft-n-max')+1], '8')
        self.assertIn('--cache-prompt',cmd)
        self.assertEqual(cmd[cmd.index('-ub')+1], '256')
        with self.assertRaises(ValueError):
            ocr_runtime.command(1234, **dict(settings,slots=2))
        for mode,depth in [('fast',4),('reuse',2)]:
            cmd=ocr_runtime.command(1234, **ocr_runtime.fast_settings(mode))
            self.assertEqual(cmd[0],str(ocr_runtime.GENERAL))
            self.assertEqual(cmd[cmd.index('--spec-draft-n-max')+1],str(depth))

    def test_hints_are_schema_only(self):
        with patch.dict(os.environ, {'VIOLET_MTP_LITERALS':'outside', 'LLAMA_ARG_PORT':'0'}):
            self.assertNotIn('VIOLET_MTP_LITERALS', ocr_runtime.server_environment(False))
            env=ocr_runtime.server_environment(True)
            self.assertNotIn('LLAMA_ARG_PORT',env)
            self.assertEqual(env['VIOLET_MTP_LITERALS'].splitlines(),
                             [' "' + c + '":' for c in classify.CATEGORIES])

    def test_turbo_does_not_start_on_hit(self):
        with patch('rank.OUT',self.root), patch.object(ocr_runtime, 'server') as launch:
            with ocr_runtime.local_classifier('turbo') as local:
                self.assertEqual(local.cache,self.root/'cache-turbo')
                key=hashlib.sha256(json.dumps(classify.request_data(self.rows)).encode()).hexdigest()
                (self.old/(key+'.json')).write_text(json.dumps(self.local.answer))
                self.assertEqual(len(run_batch(self.rows,classify.PROMPT,local)),2)
            launch.assert_not_called()
