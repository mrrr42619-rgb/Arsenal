# -*- coding: utf-8 -*-
"""Безопасные тесты загрузки и выбора локальной модели без сети и Windows."""
import hashlib, io, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import local_ai as ai, brain, config

class Response:
    status=206
    def __init__(self, data, content_range):
        self.file=io.BytesIO(data); self.headers={'Content-Range':content_range}
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def read(self,n):return self.file.read(n)
class Open:
    def __init__(self, r):self.r=r
    def open(self,req,timeout):return self.r
class Tests(unittest.TestCase):
    def test_download_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            path=os.path.join(d,'model'); data=b'abcdef'; Path(path+'.part').write_bytes(data[:3])
            response=Response(data[3:],'bytes 3-5/6')
            with patch.object(ai.urllib.request,'build_opener',return_value=Open(response)):
                ai._download('https://example.com/model',path,hashlib.sha256(data).hexdigest(),lambda x:None,'модель',6)
            self.assertEqual(Path(path).read_bytes(),data)
    def test_download_rejects_wrong_range(self):
        with tempfile.TemporaryDirectory() as d:
            path=os.path.join(d,'model'); Path(path+'.part').write_bytes(b'abc')
            with patch.object(ai.urllib.request,'build_opener',return_value=Open(Response(b'bad','bytes 0-2/6'))):
                with self.assertRaisesRegex(RuntimeError,'диапазон'):
                    ai._download('https://example.com',path,'0'*64,lambda x:None,'модель',6)
    def test_bad_hash_removed(self):
        with tempfile.TemporaryDirectory() as d:
            path=os.path.join(d,'model')
            with patch.object(ai.urllib.request,'build_opener',return_value=Open(Response(b'abc','bytes 0-2/3'))):
                with self.assertRaisesRegex(RuntimeError,'Контрольная сумма'):
                    ai._download('https://example.com',path,'0'*64,lambda x:None,'модель',3)
            self.assertFalse(os.path.exists(path))
            self.assertFalse(os.path.exists(path+'.part'))
    def test_model_fallback_resumes_after_reset(self):
        data = b'abcdef'
        class Broken:
            status = 200
            headers = {'Content-Length':'6'}
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self, n):
                if not getattr(self, 'done', False):
                    self.done = True
                    return b'abc'
                raise ConnectionResetError(10054, 'reset')
        requests = []
        class Both:
            def open(self, req, timeout):
                requests.append((req.full_url, req.get_header('Range')))
                return Broken() if len(requests) == 1 else Response(b'def', 'bytes 3-5/6')
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'model')
            sources = (('first', 'https://example.com/1'), ('second', 'https://example.com/2'))
            messages = []
            with patch.object(ai, 'MODEL', path), patch.object(ai, 'MODEL_SIZE', 6), \
                 patch.object(ai, 'MODEL_SHA', hashlib.sha256(data).hexdigest()), \
                 patch.object(ai, 'MODEL_SOURCES', sources), \
                 patch.object(ai.urllib.request, 'build_opener', return_value=Both()):
                ai._download_model(messages.append)
            self.assertEqual(Path(path).read_bytes(), data)
            self.assertEqual(requests[1][1], 'bytes=3-')
            self.assertTrue(any('first не сработал' in m for m in messages))

    def test_model_sources_all_fail_are_reported(self):
        logs = []
        with patch.object(ai, 'MODEL_SOURCES', (('a','https://a'),('b','https://b'))), \
             patch.object(ai, '_download', side_effect=ConnectionResetError('reset')):
            with self.assertRaisesRegex(RuntimeError, 'a:.*b:'):
                ai._download_model(logs.append)
        self.assertEqual(len([s for s in logs if 'не сработал' in s]), 2)
        self.assertNotIn('Пробую следующий', logs[-1])

    def test_local_selected_no_network_reference(self):
        brain._cache.clear()
        question='Какое краткое приветствие мог бы сказать мой персональный помощник?'
        with patch.object(brain,'_strict_answers_enabled',return_value=False), patch.object(config,'get',return_value='local'), patch.object(ai,'ask',return_value='Привет, сэр!') as model, patch.object(brain,'_ask_reference',side_effect=AssertionError('СЕТЬ')):
            self.assertEqual(''.join(brain.ask_llm_stream(question)),
                             'Ответ от нейросети: Привет, сэр!')
            self.assertEqual(model.call_count,1)
    def test_missing_model_does_not_fallback(self):
        brain._cache.clear()
        with patch.object(brain,'_strict_answers_enabled',return_value=False), patch.object(config,'get',return_value='local'), patch.object(ai,'available',return_value=False), patch.object(brain,'_ask_reference',side_effect=AssertionError('СЕТЬ')):
            answer=brain.ask_llm('Придумай совершенно новую загадку')
            self.assertIn('Не удалось',answer)
    def test_two_local_memory_tiers_select_different_qwen3_models(self):
        profile_16 = ai.set_model_tier('16gb')
        self.assertEqual(profile_16['name'], 'Qwen3-8B Q4_K_M')
        self.assertEqual(ai.MODEL_SIZE, 5027783488)
        self.assertIn('Qwen3-8B-Q4_K_M.gguf', ai.MODEL)
        profile_32 = ai.set_model_tier('32gb')
        self.assertEqual(profile_32['name'], 'Qwen3-14B Q4_K_M')
        self.assertEqual(ai.MODEL_SIZE, 9001752960)
        self.assertIn('Qwen3-14B-Q4_K_M.gguf', ai.MODEL)
        self.assertEqual(len(ai.MODEL_SHA), 64)
        ai.set_model_tier('16gb')
    def test_existing_small_model_is_used_until_new_model_downloads(self):
        import subprocess
        from types import SimpleNamespace
        with patch.object(ai, 'available', return_value=True), \
             patch.object(ai, 'selected_model_available', return_value=False), \
             patch.object(ai, 'ENGINE', '/tmp/engine/llama-cli'), \
             patch.object(subprocess, 'run', return_value=SimpleNamespace(
                 returncode=0, stdout=b'Fallback answer.', stderr=b'')) as run:
            ai.ask([{'role': 'user', 'content': 'Тест'}])
        self.assertEqual(run.call_args.args[0][2], ai.LEGACY_MODEL)
    def test_install_real_windows_zip_layout(self):
        archive='/tmp/arsenal-ai-test/win.zip'
        if not os.path.exists(archive):self.skipTest('тестовый архив Windows отсутствует')
        import shutil
        with tempfile.TemporaryDirectory() as d:
            data=os.path.join(d,'local'); engine=os.path.join(data,'engine','llama-cli.exe'); model=os.path.join(data,'model.gguf')
            def fake_download(url,target,hash_,progress,title,expected_size=None):
                if title=='движок': shutil.copyfile(archive,target)
                else:
                    with open(target,'wb') as f: f.write(b'gguf')
            with patch.object(ai,'DATA',data), patch.object(ai,'ENGINE',engine), patch.object(ai,'MODEL',model), patch.object(ai,'MODEL_SIZE',4), patch.object(ai.os,'name','nt'), patch.object(ai.platform,'machine',return_value='AMD64'), patch.object(ai,'_download',side_effect=fake_download):
                ai.install(lambda msg:None)
                self.assertTrue(os.path.isfile(engine))
                self.assertTrue(os.path.isfile(os.path.join(data,'engine','ggml-base.dll')))
                self.assertTrue(os.path.isfile(model))

if __name__=='__main__':unittest.main(verbosity=2)

