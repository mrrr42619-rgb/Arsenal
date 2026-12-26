# -*- coding: utf-8 -*-
import os, sys, time, types, unittest
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import listener, config

class FakeSD:
    default = types.SimpleNamespace(device=(1, -1))
    def __init__(self):
        self.devices = [
            {'name':'Microsoft Sound Mapper - Input','hostapi':0,'max_input_channels':2},
            {'name':'Микрофон A','hostapi':1,'max_input_channels':1},
            {'name':'Микрофон B','hostapi':1,'max_input_channels':1},
            {'name':'Динамики','hostapi':1,'max_input_channels':0}]
        self.args=[]
    def query_devices(self, index=None): return self.devices if index is None else self.devices[index]
    def query_hostapis(self, index): return {'name': {0:'MME', 1:'Windows WASAPI'}[index]}
    def InputStream(self, **kwargs):
        self.args.append(kwargs)
        class Stream:
            device=kwargs['device']
            started=False
            closed=False
            def start(self): self.started=True
            def stop(self): pass
            def close(self): self.closed=True
        return Stream()

class Tests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeSD()
        self.state = {'microphone_lock': {}}
        self.patches = [patch.object(listener,'sd',self.fake),
                        patch.object(config,'get',side_effect=lambda k,*a:self.state.get(k)),
                        patch.object(config,'set_value',side_effect=lambda k,v,**kw:self.state.__setitem__(k,v)),
                        patch.object(listener.os,'name','nt')]
        for p in self.patches:p.start()
        listener._stream=None
        listener._MIC_RESET_REQUEST.clear()
        listener._mic_system_id=None
        listener._mic_last_system_check=0
        listener._mic_last_warning=0
    def tearDown(self):
        listener.reset_microphone()
        listener._MIC_RESET_REQUEST.clear()
        for p in reversed(self.patches):p.stop()
    def test_system_selects_mapper_not_physical(self):
        self.assertEqual(listener._system_input_index(),0)
        with patch.object(listener,'_windows_default_microphone_id',return_value='win-A'):
            stream=listener._open_stream()
        self.assertTrue(stream.started)
        self.assertEqual(self.fake.args[-1]['device'],0)
        self.assertEqual(listener._mic_system_id,'win-A')
    def test_chosen_microphone_is_never_switched(self):
        """
        ГЛАВНОЕ ПРАВИЛО: выбранный пользователем вход Арсенал не меняет сам.

        Раньше Арсенал следовал за системным микрофоном Windows: в настройках
        стоял CABLE Output, а слушал он уже другое устройство, когда Windows
        меняла вход по умолчанию. Теперь при закреплённом микрофоне слежение
        за системой выключено полностью - даже обращаться к Windows нельзя.
        """
        listener.select_microphone({'name': 'Микрофон A', 'hostapi': 'Windows WASAPI'})
        with patch.object(listener, '_windows_default_microphone_id',
                          side_effect=AssertionError('к Windows не обращаемся')):
            self.assertFalse(listener._system_microphone_changed())
            self.assertFalse(listener._system_microphone_changed())
        # и поток открывается именно выбранный, а не системный
        stream = listener._open_stream()
        self.assertEqual(stream.device, 1)
    def test_manual_selection_and_disconnect(self):
        listener.select_microphone({'name':'Микрофон B','hostapi':'Windows WASAPI'})
        self.assertEqual(listener._locked_microphone_index(),2)
        self.fake.devices=self.fake.devices[:2]
        with self.assertRaisesRegex(RuntimeError,'не подменяет'):
            listener._locked_microphone_index()
        listener.unlock_microphone()
        self.assertEqual(listener._locked_microphone_index(),0)
    def test_reset_requested_but_stream_closed_on_listener_thread(self):
        with patch.object(listener,'_windows_default_microphone_id',return_value='A'):
            stream=listener._open_stream()
        listener.select_microphone({'name':'Микрофон B','hostapi':'Windows WASAPI'})
        self.assertFalse(stream.closed)
        self.assertTrue(listener._MIC_RESET_REQUEST.is_set())
        listener._refresh_stream_if_stale()
        self.assertTrue(stream.closed)
        new=listener._open_stream()
        self.assertEqual(new.device,2)
    def test_list_has_only_devices_that_exist_in_system(self):
        """
        В списке только то, что есть в системе.

        Microsoft Sound Mapper - служебная заглушка PortAudio: в параметрах
        Windows такого устройства нет, звука с него нет. Раньше он попадал в
        список, человек выбирал его - и Арсенал молчал.
        """
        names = [x['name'] for x in listener.list_microphones()]
        self.assertEqual(names, ['Микрофон A', 'Микрофон B'])
        # динамики (устройство вывода) в списке микрофонов не появляются
        self.assertNotIn('Динамики', names)
        for x in listener.list_microphones():
            self.assertTrue(x['title'])

    def test_one_line_per_device_even_if_portaudio_repeats_it(self):
        """
        Одно устройство - одна строка.

        PortAudio отдаёт один и тот же микрофон несколько раз (для MME,
        WASAPI, DirectSound) и с разными хвостами в названии. В параметрах
        Windows он один - значит и в списке должен быть один.
        """
        self.fake.devices = [
            {'name': 'Микрофон (Realtek(R) Audio)', 'hostapi': 0, 'max_input_channels': 1},
            {'name': 'Микрофон (Realtek(R) Audio)', 'hostapi': 1, 'max_input_channels': 1},
            {'name': 'Microsoft Sound Mapper - Input', 'hostapi': 0, 'max_input_channels': 1},
            {'name': 'CABLE Output (VB-Audio Virtual Cable)', 'hostapi': 1, 'max_input_channels': 1},
        ]
        with patch.object(listener, 'windows_microphone_names',
                          return_value=['Микрофон (Realtek(R) Audio)',
                                        'CABLE Output (VB-Audio Virtual Cable)']):
            items = listener.list_microphones()
        titles = [x['title'] for x in items]
        self.assertEqual(titles, ['Микрофон (Realtek(R) Audio)',
                                  'CABLE Output (VB-Audio Virtual Cable)'])
        # техническая запись тоже одна на устройство
        names = [x['name'] for x in items]
        self.assertEqual(names.count('Микрофон (Realtek(R) Audio)'), 1)

    def test_duplicate_identity_is_rejected(self):
        self.fake.devices.append(dict(self.fake.devices[1]))
        with self.assertRaisesRegex(RuntimeError,'несколько устройств'):
            listener.select_microphone({'name':'Микрофон A','hostapi':'Windows WASAPI'})
        self.assertEqual(self.state['microphone_lock'],{})
    def test_chosen_microphone_reopened_but_not_switched(self):
        """
        Состарившийся поток ОБНОВЛЯЕТСЯ, но устройство остаётся прежним.

        Это важное различие. Переоткрыть ТОТ ЖЕ вход нужно: поток PortAudio
        на Windows умирает молча, и без обновления Арсенал «перестаёт
        слышать» до перезапуска программы. А вот ПЕРЕКЛЮЧИТЬ устройство -
        нельзя ни при каких обстоятельствах.
        """
        listener.select_microphone({'name': 'Микрофон A', 'hostapi': 'Windows WASAPI'})
        stream = listener._open_stream()
        self.assertTrue(stream.started)
        self.assertEqual(stream.device, 1)
        listener._MIC_RESET_REQUEST.clear()     # смену выбора уже применили
        listener._stream_opened_at -= 1000     # поток «состарился»
        listener._refresh_stream_if_stale()
        # старый поток закрыт, новый открыт - но ТЕМ ЖЕ устройством
        self.assertTrue(stream.closed)
        новый = listener._open_stream()
        self.assertEqual(новый.device, 1)
        self.assertEqual(self.state['microphone_lock'],
                         {'name': 'Микрофон A', 'hostapi': 'Windows WASAPI'})

    def test_watchdog_does_not_close_stream_by_itself(self):
        """
        Сторож НЕ имеет права закрывать поток из своего потока.

        На Windows stop() ждёт окончания read(), а read() идёт постоянно.
        Если закрыть поток снаружи, чтение умирает и Арсенал перестаёт
        слышать совсем. Сторож только ставит флаг, а закрывает поток слуха.
        """
        listener.select_microphone({'name': 'Микрофон A', 'hostapi': 'Windows WASAPI'})
        поток = listener._open_stream()
        listener._MIC_RESET_REQUEST.clear()
        listener.MIC_WATCHDOG_SEC_БЫЛО = listener.MIC_WATCHDOG_SEC
        listener.MIC_WATCHDOG_SEC = 0.02
        listener.MIC_DEAD_SEC = 0.01
        # сторож читает эти значения как ГЛОБАЛЬНЫЕ внутри функции - передаём
        # их через модуль, поэтому имитируем «данные перестали приходить»
        listener._mic_last_chunk = time.monotonic() - 999
        try:
            сторож = listener.watch_microphone()
            time.sleep(0.12)
            # сторож сработал - но поток ещё ЦЕЛ, его никто не закрывал
            self.assertTrue(listener._просьба_обновить.is_set())
            self.assertFalse(поток.closed)
        finally:
            listener.MIC_WATCHDOG_SEC = listener.MIC_WATCHDOG_SEC_БЫЛО

    def test_sound_mapper_in_settings_is_ignored(self):
        """
        Виртуальная заглушка Windows в настройках не считается выбором.

        Прошлая сборка при первом запуске закрепляла «то, что открылось», а
        открывался Microsoft Sound Mapper - заглушка. После этого слух молчал
        совсем: устройство в настройках есть, а звука нет.
        """
        self.state['microphone_lock'] = {'name': 'Microsoft Sound Mapper - Input',
                                         'hostapi': 'MME'}
        # считается, что микрофон не выбран -> берётся системный вход
        self.assertEqual(listener._locked_microphone_index(), 0)

    def test_watchdog_revives_stream_with_same_device(self):
        """
        Сторож микрофона возвращает слух к работе, не меняя устройство.

        Отдельная проверка на «перестаёт слушать со временем»: если данные
        перестали приходить, поток обновляется тем же входом.
        """
        listener.select_microphone({'name': 'Микрофон B', 'hostapi': 'Windows WASAPI'})
        listener._open_stream()
        listener._MIC_RESET_REQUEST.clear()
        старый = listener._stream
        self.assertEqual(старый.device, 2)
        # имитируем «залипшее» чтение: сторож должен оживить поток
        listener._mic_read_started = time.monotonic() - 999
        listener._мягко_переоткрыть('проверка')
        listener._refresh_stream_if_stale()
        self.assertTrue(старый.closed)
        новый = listener._open_stream()
        self.assertEqual(новый.device, 2)      # то же устройство, не другое
        # поток оживлён (счётчик вырос); устройство при этом не изменилось
        self.assertGreaterEqual(listener._mic_reopen_count, 1)
    def test_recognition_network_failure_is_reported(self):
        class Unknown(Exception): pass
        class BadRecognizer:
            def recognize_google(self,*args,**kwargs):raise RuntimeError('нет соединения')
        listener._last_recognition_warning=0
        # Интернет есть (иначе Арсенал сразу уходит в офлайн и Google не
        # спрашивает). Офлайн не готов - значит остаёмся без текста, но
        # честно пишем в журнал, что именно случилось.
        with patch.object(listener,'sr',types.SimpleNamespace(UnknownValueError=Unknown)), \
             patch.object(listener,'_интернет_есть',return_value=True), \
             patch.object(listener,'офлайн_готов',return_value=(False,'нет модели')), \
             patch.object(listener,'_recognize_offline',return_value=''), \
             patch('builtins.print') as printer:
            self.assertEqual(listener._recognize_bilingual(BadRecognizer(),object()),'')
            self.assertTrue(any('Не удалось распознать речь через Google' in str(c)
                            for c in printer.call_args_list))

    def test_windows_com_default_api(self):
        log=[]
        class End:
            def GetId(self):return 'system-input-id'
        class Enum:
            def GetDefaultAudioEndpoint(self,a,b):log.append((a,b));return End()
        class Utilities:
            @staticmethod
            def GetDeviceEnumerator():return Enum()
        py=types.ModuleType('pythoncom');py.CoInitialize=lambda:log.append('init');py.CoUninitialize=lambda:log.append('done')
        package=types.ModuleType('pycaw');package.__path__=[]
        child=types.ModuleType('pycaw.pycaw');child.AudioUtilities=Utilities
        with patch.dict(sys.modules,{'pythoncom':py,'pycaw':package,'pycaw.pycaw':child}):
            self.assertEqual(listener._windows_default_microphone_id(),'system-input-id')
        self.assertEqual(log,['init',(1,1),'done'])

if __name__=='__main__': unittest.main(verbosity=2)
