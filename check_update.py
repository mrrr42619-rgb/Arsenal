"""Проверка обновления Арсенала. Запускать отдельно через python check_update.py.
Действия с окнами, питанием, корзиной, запуск программ и озвучка заменены имитацией.
"""
import contextlib
import sys
import unittest
from unittest.mock import patch, Mock
from types import SimpleNamespace

import main as m
import indexer as idx
import listener as mic
import config


_real_open=idx.open_application


class Checks(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.use = stack.enter_context
        import os
        import tempfile
        folder = self.use(tempfile.TemporaryDirectory())
        self.use(patch.object(config, "CONFIG_FILE", os.path.join(folder, "settings.json")))
        self.use(patch.object(config, "_data", dict(config.DEFAULTS)))
        for key, value in dict(_dialog=None, _dialog_id=0, _math_context=None, pending_confirmation=None, _pending_windows=None, _pending_app=None,
                               _REPLY_BUFFER=[], followup_until=0, AUTOMATION_MODE=False,
                               WAKE_WORD="арсенал", WAKE_VARIANTS=("арсенал",)).items():
            self.use(patch.object(m, key, value))
        self.use(patch.object(config, "wake_variants", return_value=("арсенал",)))
        self.use(patch.object(idx, "apps_db", {}))
        self.use(patch.object(m.windows_actions, "execute", return_value=(False, "test")))
        self.use(patch.object(m.console_ui, "show", return_value=True))
        self.use(patch.object(m.console_ui, "hide", return_value=True))
        self.use(patch.object(m, "wait_speech_complete"))
        self.say = self.use(patch.object(m, "voice_speak"))
        self.stream = self.use(patch.object(m, "voice_speak_stream"))
        self.power = self.use(patch.object(m.skills, "manage_power", return_value=True))
        self.empty = self.use(patch.object(m.skills, "empty_recycle_bin", return_value=True))
        self.launch = self.use(patch.object(idx, "open_application", return_value=True))
        self.use(patch.object(idx, "_launch", return_value=False))
        self.use(patch.object(mic, "_интернет_есть", return_value=False))

    def _catalog(self):
        idx.apps_db={key:dict(kind="file",target=key+".exe") for key in
                     ("fifine control deck","tgwsproxy 1","telegram desktop","google chrome","skydim")}
        idx._launch.return_value=True
        return self.use(patch.object(idx,"close_application",return_value=True))

    def test_english_actions(self):
        close=self._catalog()
        m.handle_input("Arsenal open Telegram")
        idx._launch.assert_called_once_with(idx.apps_db["telegram desktop"])
        m.handle_input("Арсенал close FIFINE Control Deck")
        close.assert_called_once_with("fifine control deck")

    def test_mixed_names(self):
        close=self._catalog()
        for word,key in [("фифин contro","fifine control deck"),("wi-fi Control Deck","fifine control deck"),
                         ("ТК vs прокси","tgwsproxy 1"),("скайден","skydim"),("Sky Дима","skydim")]:
            with self.subTest(word=word):
                m.handle_input("Арсенал закрой "+word)
                close.assert_not_called()
                m.handle_input("подтверждаю")
                close.assert_called_once_with(key)
                close.reset_mock()

    def test_approx_open(self):
        self._catalog()
        m.handle_input("Арсенал открой ТК vs прокси")
        idx._launch.assert_not_called()
        m.handle_input("подтверждаю")
        idx._launch.assert_called_once_with(idx.apps_db["tgwsproxy 1"])

    def test_changed_target(self):
        close=self._catalog()
        m.handle_input("Арсенал закрой Sky Дима")
        idx.apps_db["skydim"]["target"]="other.exe"
        m.handle_input("подтверждаю")
        close.assert_not_called()

    def test_cancel_app(self):
        close=self._catalog()
        m.handle_input("Арсенал закрой фифин contro")
        m.handle_input("нет")
        close.assert_not_called()
        self.assertIsNone(m._pending_app)

    def test_block_web_shortcuts(self):
        self._catalog()
        for kind,target in [("file","chrome.exe"),("file","test.url"),("uri","https://example.org"),
                            ("shell",r"shell:AppsFolder\Chrome.xyz"),("file","msedge_proxy.exe")]:
            idx.apps_db={"tgwsproxy":dict(kind=kind,target=target)}
            m.handle_input("Арсенал открой TgWsProxy")
        with patch.object(idx,"_exe_from_entry",return_value=r"C:\Google\Chrome\chrome.exe"):
            self.assertFalse(idx.local_allowed(dict(kind="file",target="Telegram.lnk"),"telegram"))
        idx._launch.assert_not_called()

    def test_ambiguous_names(self):
        close=self._catalog()
        idx.apps_db={"fifine control deck "+x:dict(kind="file",target=x+".exe") for x in ("a","b")}
        m.handle_input("Арсенал закрой фифин contro")
        self.assertIsNone(m._pending_app)
        close.assert_not_called()

    def test_running_only_phonetic(self):
        gui=self.fake_desktop([(310,"FifineControlDeck.exe","FIFINE"),(311,"chrome.exe","Google")])
        m.handle_input("Арсенал закрой фифин contro")
        gui.PostMessage.assert_not_called()
        m.handle_input("подтверждаю")
        gui.PostMessage.assert_called_once_with(1,16,0,0)

    def test_second_voice_pass(self):
        self._catalog()
        recognizer=Mock()
        recognizer.recognize_google.side_effect=["Арсенал закрой вифин контрол дек","Arsenal close Fifine Control Deck"]
        self.assertEqual(mic._recognize_google_phrase(recognizer,object()).lower(),"арсенал закрой fifine control deck")
        self.assertEqual([x.kwargs["language"] for x in recognizer.recognize_google.call_args_list],["ru-RU","en-US"])

    def test_second_voice_opposite(self):
        self._catalog()
        recognizer=Mock()
        first="Арсенал закрой вифин контрол дек"
        recognizer.recognize_google.side_effect=[first,"Arsenal open Fifine Control Deck"]
        self.assertEqual(mic._recognize_google_phrase(recognizer,object()),first)

    def test_no_web_fallback(self):
        self._catalog()
        web=self.use(patch.object(idx,"search_web"))
        self.launch.return_value=False
        m.handle_input("Арсенал открой несуществующую программу")
        idx._launch.assert_not_called()
        web.assert_not_called()
        m.handle_input("Арсенал открой сайт example.com")
        web.assert_called_once()

    def test_direct_web_filter(self):
        for name,path in [("telegram","chrome.exe"),("tgwsproxy","msedge.exe"),("steam","steam.url")]:
            idx.apps_db={name:dict(kind="file",target=path)}
            self.assertFalse(_real_open("открой "+name,allow_sites=False))
        idx._launch.assert_not_called()
        idx.apps_db={"google chrome":dict(kind="file",target="chrome.exe")}
        idx._launch.return_value=True
        self.assertTrue(_real_open("открой хром",allow_sites=False))

    def test_wake(self):
        m.handle_input("Арсенал")
        self.say.assert_called_once_with("Слушаю, сэр.")
        m.handle_input("открой блокнот")
        self.launch.assert_called_once()
        self.assertFalse(m._REPLY_BUFFER)

    def test_notepad(self):
        m.handle_text_input("Арсенал, открой блокнот")
        self.launch.assert_called_once_with("открой блокнот", allow_sites=False)
        m.console_ui.show.assert_not_called()

    def test_minimize(self):
        with patch.object(idx, "minimize_application") as small, patch.object(idx, "close_application") as close:
            m.handle_text_input("сверни блокнот")
            small.assert_called_once_with("блокнот")
            close.assert_not_called()

    def test_power_cancel(self):
        for phrase in ("да не надо", "нет", "да", "не подтверждаю", "отмена", "подтверждаю и выключи"):
            m.handle_text_input("выключи компьютер")
            self.assertTrue(m.pending_confirmation)
            m.handle_input(phrase)
            self.assertFalse(m.pending_confirmation)
            self.assertIn("отмен", self.say.call_args[0][0].lower())
        self.power.assert_not_called()

    def test_timeout(self):
        m.handle_text_input("перезагрузи компьютер")
        m.pending_confirmation = ("restart", -1)
        m.handle_text_input("подтверждаю")
        self.power.assert_not_called()
        self.assertIn("истекло", self.say.call_args[0][0])

    def test_power_confirm(self):
        m.handle_text_input("выключи компьютер")
        m.handle_input("подтверждаю")
        self.power.assert_called_once_with("shutdown")
        self.assertIsNone(m.pending_confirmation)
        self.assertFalse(m._REPLY_BUFFER)

    def test_bin(self):
        m.handle_text_input("очисти корзину")
        self.empty.assert_not_called()
        m.handle_text_input("отмена")
        self.empty.assert_not_called()
        m.handle_text_input("очисти корзину")
        m.handle_text_input("подтверждаю")
        self.empty.assert_called_once()

    def test_math_offline(self):
        m.handle_text_input("52 в квадрате сколько будет")
        mic._интернет_есть.assert_not_called()
        self.assertEqual("".join(self.stream.call_args[0][0]), "Получается 2704.")

    def recognize(self, text):
        self.use(patch.dict(sys.modules, {"vosk": Mock()}))
        self.use(patch.object(mic, "_загрузить_модель_офлайн", return_value=object()))
        self.use(patch.object(mic, "_загрузить_модель_англ", return_value=object()))
        self.use(patch.object(mic, "словарь_распознавания", return_value=["открой"]))
        self.use(patch.object(mic, "_похоже_на_программу", return_value=False))
        self.use(patch.object(mic, "_распознать_с_грамматикой", side_effect=[text, "", "open mediajet"]))
        return mic._recognize_offline(object())

    def test_fast(self):
        self.assertEqual(self.recognize("арсенал который час"), "арсенал который час")
        mic._загрузить_модель_англ.assert_not_called()
        self.assertEqual(mic._распознать_с_грамматикой.call_count, 1)

    def test_negative(self):
        self.assertEqual(self.recognize("не открывай"), "не открывай")
        mic._загрузить_модель_англ.assert_not_called()

    def test_bilingual(self):
        with patch.object(mic, "_собрать_фразу", return_value="открой mediajet"):
            self.assertEqual(self.recognize("арсенал открой медиаджет"), "арсенал открой mediajet")

    def test_window(self):
        process = Mock(pid=999999)
        process.is_running.return_value = True
        other = Mock(pid=999997)
        records = [(process, "notepad.exe", ""), (other, "notepadplusplus.exe", "")]
        gui = Mock()
        gui.GetWindowText.return_value = "Блокнот"
        gui.EnumWindows.side_effect = lambda cb, arg: cb(123, arg)
        api = Mock()
        api.GetWindowThreadProcessId.return_value = (1, process.pid)
        codes = SimpleNamespace(WM_CLOSE=16, WM_SYSCOMMAND=274, SC_MINIMIZE=61472)
        self.use(patch.dict(sys.modules, dict(win32gui=gui, win32process=api, win32con=codes)))
        self.use(patch.object(idx, "IS_WINDOWS", True))
        self.use(patch.object(idx, "_running_processes", return_value=records))
        self.assertEqual(set(idx._window_processes("блокнот")), {process.pid})
        self.assertTrue(idx.minimize_application("блокнот"))
        gui.PostMessage.assert_called_once_with(123, 274, 61472, 0)
        self.assertTrue(idx.close_application("закрой блокнот"))
        gui.PostMessage.assert_called_with(123, 16, 0, 0)
        gui.EnumWindows.side_effect = lambda cb, arg: [cb(i, arg) for i in (123, 456)]
        self.assertFalse(idx.close_application("блокнот"))
        self.assertEqual(gui.PostMessage.call_count, 2)
        process.terminate.assert_not_called()
        other.terminate.assert_not_called()

    def test_exe_exit(self):
        proc = Mock()
        with patch("builtins.print") as log:
            proc.wait.return_value = 0
            idx._check_start(proc, "example.exe")
            log.assert_not_called()
            proc.wait.return_value = 7
            idx._check_start(proc, "example.exe")
            self.assertIn("7", log.call_args[0][0])


    def test_local_clock(self):
        import datetime
        instant = datetime.datetime(2026, 12, 16, 14, 37)
        with patch.object(m.skills.datetime, "datetime", wraps=datetime.datetime) as clock, \
                patch.object(m.skills, "geocode") as geo, patch.object(m, "_handle_question") as cloud:
            clock.now.return_value = instant
            for phrase in ("который час", "сколько время", "сколько сейчас времени",
                           "скажи пожалуйста, который сейчас час", "какое сейчас время"):
                with self.subTest(phrase=phrase):
                    self.say.reset_mock()
                    m.handle_input("Арсенал " + phrase)
                    self.say.assert_called_once()
                    self.assertIn("14 часов 37 минут", self.say.call_args[0][0])
            m.handle_text_input("какое сегодня число")
            self.assertIn("16 декабря", self.say.call_args[0][0])
            geo.assert_not_called()
            cloud.assert_not_called()
            mic._интернет_есть.assert_not_called()

    def test_city_clock(self):
        with patch.object(m.skills, "geocode", return_value=(0, 0, "Москва", "auto")) as geo, \
                patch.object(m.skills, "_fetch_current", return_value={"utc_offset_seconds": 10800}):
            m.handle_input("Арсенал который час в Москве")
            geo.assert_called_once_with("Москва")
            self.assertIn("Москва", self.say.call_args[0][0])

    def test_other_questions(self):
        for phrase in ("сколько времени нужно на дорогу", "что такое время",
                       "найди в браузере который час", "какое число больше 3 или 4"):
            self.assertFalse(m.skills.is_clock_request(phrase))

    def test_selected_input(self):
        ui = m.console_ui.ArsenalWindow
        win = object.__new__(ui)
        win.mic_box, win.mic_status, win.mic_hearing, win.mic_var = Mock(), Mock(), Mock(), Mock()
        saved = dict(name="Микрофон (fifine SC3)", hostapi="MME")
        devices = [dict(saved, hostapi="Windows WASAPI", index=2)]
        with patch.object(config, "get", return_value=saved), \
                patch.object(mic, "list_microphones", return_value=devices), \
                patch.object(mic, "_matching_microphones", return_value=[0]) as matches, \
                patch.object(mic, "select_microphone") as switch:
            win._refresh_mic_list()
            label = win.mic_var.set.call_args[0][0]
            self.assertEqual(win._mic_choices[label], saved)
            self.assertNotIn("Недоступен", label)
            self.assertIn("MME", label)
            matches.return_value = []
            win._refresh_mic_list()
            self.assertIn("Недоступен", win.mic_var.set.call_args[0][0])
            matches.return_value = [0, 3]
            win._refresh_mic_list()
            self.assertIn("Несколько совпадений", win.mic_var.set.call_args[0][0])
            switch.assert_not_called()


    def capture(self, levels, pause=1.05, limit=4, timing=False):
        """Синтетические блоки по 30 мс, без устройств и внешних запросов."""
        import numpy as np
        import threading
        blocks = iter(levels)
        reader = Mock()

        def read(timeout):
            value = next(blocks, 0)
            if value is None:
                return None
            return np.full((mic.CHUNK, 1), value, dtype=np.int16)

        reader.получить.side_effect = read
        sr = SimpleNamespace(Recognizer=Mock(), AudioData=lambda data, rate, width: data)
        with patch.multiple(mic, sd=object(), sr=sr, _ambient=40.0,
                            _mic_silence_run=0.0, _listen_banner_shown=True,
                            SPEAKING=threading.Event(), _MIC_RESET_REQUEST=threading.Event(),
                            _refresh_stream_if_stale=Mock(), _стартовать_читателя=lambda: reader,
                            _system_microphone_changed=lambda: False,
                            _recognize_bilingual=lambda r, data: data), \
                patch.object(mic.time, "sleep"), \
                patch.dict(config._data, phrase_pause=pause, speech_timing=timing):
            data = mic.listen_command(max_duration=limit, quiet=not timing)
        return np.frombuffer(data or b"", dtype="<i2")[::mic.CHUNK].tolist()

    def test_onset_once(self):
        samples = self.capture([0, 0, 3000] + [300] * 10)
        self.assertEqual(samples, [0, 0, 3000] + [300] * 10 + [0] * 8)

    def test_quiet_ending(self):
        samples = self.capture([800] * 10 + [0] * 20 + [150] * 12)
        self.assertEqual(samples.count(150), 12)

    def test_wait_separate(self):
        samples = self.capture([0] * 62 + [700] * 12, limit=2)
        self.assertEqual(samples.count(700), 12)

    def test_adjustable_pause(self):
        levels = [800] * 12 + [0] * 40 + [600] * 12
        self.assertEqual(self.capture(levels, 1.50).count(600), 12)
        self.assertNotIn(600, self.capture(levels, 1.05))
        self.assertNotIn(600, self.capture(levels, 0.75))

    def test_fast_boundary(self):
        levels = [800] * 12 + [0] * 27 + [600] * 12
        self.assertNotIn(600, self.capture(levels, 0.75))
        self.assertIn(600, self.capture(levels, 1.05))

    def test_noise_and_dropout(self):
        self.assertFalse(self.capture([3000] * 3))
        self.assertFalse(self.capture([800] * 12 + [None, None]))
        self.assertFalse(self.capture([800] * 90, limit=2))

    def test_timing(self):
        with patch("builtins.print") as log:
            self.capture([800] * 12 + [0] * 20 + [700] * 9, timing=True)
            line = log.call_args[0][0]
            self.assertIn("0.60 с", line)
            self.assertIn("конец 1.05 с", line)


    def test_half_second(self):
        self.assertIn(0.5, config.PAUSE_OPTIONS.values())
        first = [700] * 12
        second = [600] * 12
        self.assertIn(600, self.capture(first + [0] * 16 + second, pause=0.5))
        self.assertNotIn(600, self.capture(first + [0] * 17 + second, pause=0.5))
        self.assertIn(600, self.capture(first + [0] * 17 + second, pause=0.75))

    def fake_silero(self):
        import threading
        from unittest.mock import MagicMock
        engine = Mock(_failed=False)
        engine.available.return_value = True
        engine.synthesize_pcm.return_value = (b"\\x10\\x01" * 100, 24000)
        output = MagicMock()
        self.use(patch.multiple(mic, TTS_MODE="offline", silero_voice=engine,
                                sd=output, VOLUME=1.0, _stop_playback=threading.Event()))
        self.use(patch.object(mic, "_сказать_через_sapi", return_value=True))
        self.use(patch.object(mic, "_сказать_через_powershell", return_value=True))
        return engine, output

    def test_weather_continuous(self):
        engine, output = self.fake_silero()
        phrase = ("В городе Сургут сейчас пасмурно, температура минус 14 градусов, "
                  "ветер 5\nметров в секунду, сэр.")
        mic._speak_pipeline(phrase)
        engine.synthesize_pcm.assert_called_once()
        self.assertIn("ветер 5 метров в секунду", engine.synthesize_pcm.call_args[0][0])
        output.RawOutputStream.assert_called_once()

    def test_long_continuous(self):
        engine, output = self.fake_silero()
        text = "Ветер пять метров в секунду. " * 22
        mic._speak_pipeline(text)
        parts = [call.args[0] for call in engine.synthesize_pcm.call_args_list]
        self.assertGreater(len(parts), 1)
        self.assertEqual(" ".join(parts), mic.clean_for_speech(text))
        output.RawOutputStream.assert_called_once()
        stream = output.RawOutputStream.return_value.__enter__.return_value
        self.assertEqual(stream.write.call_count, len(parts))

    def test_stop_continuous(self):
        engine, output = self.fake_silero()
        stream = output.RawOutputStream.return_value.__enter__.return_value
        stream.write.side_effect = lambda _: mic._stop_playback.set()
        mic._speak_pipeline("Сегодня идёт снег. " * 44)
        stream.write.assert_called_once()
        output.RawOutputStream.return_value.__exit__.assert_called_once()

    def test_join_padding(self):
        import numpy as np
        samples = np.array([0] * 100 + [500, 0, 0, 500] + [0] * 100, dtype="<i2")
        trimmed = mic._trim_join(samples.tobytes(), 1000, False, False)
        self.assertEqual(len(trimmed), 54 * 2)
        self.assertEqual(trimmed[50:58], samples[100:104].tobytes())


    def test_weather_city_names(self):
        import weather
        for city in weather.RU_CITIES:
            with self.subTest(city=city):
                self.assertEqual(weather.extract_city("погода в " + city), city)
        self.assertEqual(weather.extract_city("погода в Сургу"), "Сургут")
        self.assertEqual(weather.extract_city("погода в Ивангороде"), "Ивангороде")
        self.assertEqual(weather.extract_city("погода в Варне"), "Варне")
        self.assertEqual(weather.extract_city("погода в Варна"), "Варна")
        self.assertEqual(weather.extract_city("погода в Сургуте"), "Сургут")
        self.assertEqual(weather.extract_city("какая погода сегодня"), "")

    def test_weather_voice(self):
        import weather
        with patch.object(weather, "describe", return_value="Прогноз") as forecast:
            m.handle_input("Арсенал погода в сургу")
            forecast.assert_called_once_with("Сургут")

    def test_continue_number(self):
        with patch.object(m, "_handle_question") as cloud:
            m.handle_input("Арсенал 64")
            self.assertIn("64", self.say.call_args.args[0])
            m.handle_input("в квадрате")
            self.assertEqual("".join(self.stream.call_args.args[0]), "Получается 4096.")
            m.handle_input("Арсенал раздели на два")
            self.assertEqual("".join(self.stream.call_args.args[0]), "Получается 2048.")
            cloud.assert_not_called()
            mic._интернет_есть.assert_not_called()

    def test_math_scope(self):
        m.handle_input("Арсенал 64")
        m.handle_input("открой блокнот")
        m.handle_input("умножь на 2 и открой блокнот")
        self.launch.assert_not_called()
        self.stream.assert_not_called()
        m.handle_input("отмена")
        m.handle_input("в квадрате")
        self.stream.assert_not_called()
        self.assertIsNone(m._math_context)

    def test_math_expiry(self):
        m.handle_input("Арсенал 50")
        with patch.object(m.time, "monotonic", return_value=m._math_context[1] + 1):
            m.handle_input("плюс 10")
        self.stream.assert_not_called()

    def test_no_context_after_change(self):
        m.handle_input("Арсенал шестьдесят четыре")
        m.handle_input("Арсенал который час")
        self.assertIsNone(m._math_context)
        m.handle_input("в квадрате")
        self.stream.assert_not_called()

    def test_math_text(self):
        m.handle_text_input("64")
        m.handle_text_input("корень")
        self.assertEqual("".join(self.stream.call_args.args[0]), "Получается 8.")
        m.handle_text_input("раздели на 0")
        self.assertIn("ноль", "".join(self.stream.call_args.args[0]))
        self.assertIsNone(m._math_context)


    def dialogue(self):
        mic._интернет_есть.return_value = True
        self.answers = []
        self.stream.side_effect = lambda chunks: self.answers.append("".join(chunks))
        self.base = self.use(patch.object(m, "ask_llm_stream",
            side_effect=lambda q: iter(["Ответ на ", q])))
        self.model = self.use(patch.object(m.brain, "_model_fallback", return_value="Пояснение."))

    def test_dialog_chain(self):
        self.dialogue()
        m.handle_input("Арсенал расскажи про Марс")
        m.handle_input("Арсенал а сколько у него спутников")
        msg = self.model.call_args.kwargs["messages"]
        self.assertEqual([x["role"] for x in msg], ["system", "user", "assistant", "user"])
        self.assertEqual(msg[1]["content"], "расскажи про марс")
        self.assertEqual(msg[2]["content"], "Ответ на расскажи про марс")
        self.assertEqual(msg[3]["content"], "а сколько у него спутников")
        m.handle_text_input("объясни проще")
        msg = self.model.call_args.kwargs["messages"]
        self.assertIn("марс", msg[1]["content"])
        self.assertIn("спутников", msg[1]["content"])
        self.assertEqual(msg[2]["content"], "Пояснение.")

    def test_repeat_without_network(self):
        self.dialogue()
        m.handle_text_input("что такое фотосинтез")
        mic._интернет_есть.reset_mock()
        mic._интернет_есть.return_value = False
        m.handle_input("Арсенал повтори ответ")
        self.say.assert_called_once_with("Ответ на что такое фотосинтез")
        mic._интернет_есть.assert_not_called()
        self.model.assert_not_called()

    def test_dialog_expire(self):
        self.dialogue()
        m.handle_text_input("что такое фотосинтез")
        with patch.object(m.time, "monotonic", return_value=m._dialog[0] + 1):
            m.handle_text_input("объясни проще")
        self.assertIsNone(m._dialog)
        self.model.assert_not_called()
        self.assertIn("Уточните", self.say.call_args.args[0])

    def test_dialog_reset(self):
        self.dialogue()
        m.handle_text_input("что такое гравитация")
        m.handle_text_input("забудь тему")
        m.handle_text_input("приведи пример")
        self.assertIsNone(m._dialog)
        self.model.assert_not_called()

    def test_dialog_change(self):
        self.dialogue()
        m.handle_text_input("что такое гравитация")
        m.handle_text_input("что такое свет")
        m.handle_text_input("приведи пример")
        msg = self.model.call_args.kwargs["messages"]
        self.assertNotIn("гравитация", str(msg))
        self.assertIn("свет", str(msg))
        m.handle_text_input("открой блокнот")
        self.launch.assert_called_once()
        self.assertIsNone(m._dialog)

    def test_dialog_detail(self):
        self.dialogue()
        m.handle_text_input("что такое фотосинтез")
        m.handle_text_input("расскажи подробнее")
        self.assertIn("фотосинтез", self.base.call_args.args[0])
        m.handle_text_input("расскажи подробнее про Марс")
        self.assertNotIn("фотосинтез", self.base.call_args.args[0])

    def test_dialog_failure(self):
        self.dialogue()
        m.handle_text_input("что такое фотосинтез")
        self.model.return_value = "Не удалось получить ответ от выбранной нейросети."
        m.handle_text_input("приведи пример")
        m.handle_text_input("повтори ответ")
        self.say.assert_called_with("Ответ на что такое фотосинтез")

    def test_dialog_delayed(self):
        self.dialogue()
        old = m._record_answer("что такое марс", None, m._dialog_id)
        m.handle_text_input("забудь тему")
        list(old)
        self.assertIsNone(m._dialog)

    def test_dialog_wake(self):
        self.dialogue()
        m.handle_input("Арсенал что такое луна")
        m.handle_input("где она")
        self.model.assert_not_called()
        m.handle_input("Арсенал сколько времени")
        self.assertIsNone(m._dialog)
        self.launch.assert_not_called()


    def test_nickname_roundtrip(self):
        m.handle_input("Арсенал, запомни программу Блокнот как Черновик")
        self.assertEqual(config.app_nicknames(), {"черновик": "builtin:блокнот"})
        idx._launch.assert_not_called()
        config.load()
        idx._launch.return_value = True
        m.handle_input("Арсенал открой черновик")
        idx._launch.assert_called_once_with({"target": 'start "" notepad', "kind": "cmd"})
        m.handle_text_input("что открывает ярлык черновик")
        self.assertIn("блокнот", self.say.call_args.args[0])
        m.handle_input("Арсенал забудь ярлык черновик")
        config.load()
        self.assertFalse(config.app_nicknames())
        m.handle_text_input("открой ярлык черновик")
        self.assertEqual(idx._launch.call_count, 1)
        self.launch.assert_not_called()

    def test_nickname_index(self):
        entry = {"target": "C:/Apps/MediaJet.exe", "kind": "file"}
        idx.apps_db = {"mediajet": entry}
        m.handle_text_input("запомни программу Media Jet как мой плеер")
        self.assertEqual(config.app_nicknames().get("мой плеер"), "index:mediajet")
        m.handle_input("Арсенал запусти мой плеер")
        idx._launch.assert_called_once_with(entry)
        idx.apps_db = {"mediajet pro": entry}
        m.handle_input("Арсенал открой мой плеер")
        self.assertIn("нет в базе", self.say.call_args.args[0])
        self.assertEqual(idx._launch.call_count, 1)
        self.launch.assert_not_called()

    def test_nickname_no_overwrite(self):
        m.handle_text_input("запомни программу блокнот как черновик")
        m.handle_text_input("запомни программу калькулятор как черновик")
        self.assertIn("занято", self.say.call_args.args[0])
        m.handle_text_input("мои ярлыки")
        self.assertIn("черновик — блокнот", self.say.call_args.args[0])
        idx._launch.assert_not_called()

    def test_nickname_reserved(self):
        for key in ("таймер", "блокнот", "арсенал", "погода", "выключи компьютер", "123"):
            m.handle_text_input("запомни программу калькулятор как " + key)
        self.assertFalse(config.app_nicknames())
        idx._launch.assert_not_called()
        self.power.assert_not_called()

    def test_nickname_missing(self):
        idx.apps_db = {"mediajet": {"target": "test", "kind": "file"}}
        m.handle_text_input("запомни программу mediaje как черновик")
        self.assertIn("Точного совпадения нет", self.say.call_args.args[0])
        self.assertFalse(config.app_nicknames())

    def test_nickname_write_failure(self):
        with patch.object(config, "_atomic_write", side_effect=PermissionError("test")):
            m.handle_text_input("запомни программу блокнот как черновик")
        self.assertIn("Не удалось сохранить", self.say.call_args.args[0])
        self.assertFalse(config.app_nicknames())

    def test_nickname_offline(self):
        m.handle_text_input("запомни программу блокнот как черновик")
        self.assertEqual(self.recognize("арсенал открой черновик"), "арсенал открой черновик")
        mic._загрузить_модель_англ.assert_not_called()

    def test_nickname_confirmation_priority(self):
        m.handle_text_input("выключи компьютер")
        m.handle_text_input("запомни программу блокнот как черновик")
        self.assertFalse(config.app_nicknames())
        self.power.assert_not_called()


    def test_ui_names(self):
        win = object.__new__(m.console_ui.ArsenalWindow)
        win.app_query, win.app_list, win.app_info = Mock(), Mock(), Mock()
        win.app_query.get.return_value = "V2 Ray"
        idx.apps_db = {"v2rayn": {"kind": "file"}, "прочее": {}}
        win._refresh_apps()
        win.app_list.insert.assert_called_once_with("end", "v2rayn")
        win.app_list.get.return_value = "v2rayn"
        win.app_list.curselection.return_value = (0,)
        win.name_info, win.name_list, win.alias_var = Mock(), Mock(), Mock()
        win.alias_var.get.return_value = "Мой ВПН"
        win._save_name()
        self.assertEqual(config.app_nicknames(), {"мой впн": "index:v2rayn"})
        win.name_list.curselection.return_value = (0,)
        win.root, win.remove_info = Mock(), Mock()
        with patch("tkinter.messagebox.askyesno", side_effect=[False, True]):
            win._remove_name()
            self.assertTrue(config.app_nicknames())
            win._remove_name()
        self.assertFalse(config.app_nicknames())
        idx._launch.assert_not_called()

    def test_ui_exact_target(self):
        idx.apps_db = {"игра как игра": {}, "игра": {}}
        idx.save_nickname("игра как игра", "vpn")
        self.assertFalse(config.app_nicknames())
        idx.save_nickname("игра как игра", "песочница")
        self.assertEqual(config.app_nicknames(), {"песочница": "index:игра как игра"})

    def test_ui_copy(self):
        win = object.__new__(m.console_ui.ArsenalWindow)
        win.root, win.copy_btn = Mock(), Mock()
        win.text = SimpleNamespace(lines=[("СЛУШАЮ: Сейчас 12:34", "assistant", ""),
                                          ("[Арсенал] Сборка", "assistant", "")])
        win._copy_reply()
        win.root.clipboard_append.assert_called_once_with("Сейчас 12:34")
        self.assertTrue(m.console_ui._важная_строка("СЛУШАЮ: Почти всё (95%)"))

    def test_ui_dialog(self):
        view = object.__new__(m.console_ui.LogView)
        view.owner = SimpleNamespace(dialog_mode=True, C=dict(fg="white", green="lime", dim="grey"),
                                     _ui=lambda *a, **k: ("Arial", 9), _mono=lambda *a: ("Mono", 10))
        view.pad_x = 10
        view.winfo_width = lambda: 340
        view.create_text, view.create_line = Mock(), Mock()
        view.bbox = lambda item: (1, 2, 45, 28)
        timing = "[Мозг] Ответ от GigaChat за 8.7 с"
        self.assertEqual(view._draw_line(timing, "brain", "", 0), 0)
        view.create_text.assert_not_called()
        view._draw_line("СЛУШАЮ: Время 10:11", "assistant", "10:11", 0)
        self.assertEqual(view.create_text.call_args.kwargs["text"], "Время 10:11")
        view.owner.dialog_mode = False
        view._draw_line(timing, "brain", "", 0)
        self.assertEqual(view.create_text.call_args.kwargs["text"], timing)

    def test_ui_jump(self):
        win = object.__new__(m.console_ui.ArsenalWindow)
        win.tab_main, card, event = Mock(), Mock(), Mock()
        win.tab_main.winfo_height.return_value = 1200
        win.tab_main.master.winfo_height.return_value = 500
        win._fold_button, win._refresh_glass = Mock(), Mock()
        card.section_open, card.section_name = False, "Голос"
        win._sections = {"Голос": card}
        card.winfo_y.return_value = 300
        event.widget.get.return_value = "Голос"
        win._jump_section(event)
        self.assertTrue(card.section_open)
        card.section_body.pack.assert_called_once_with(fill="x")
        win.tab_main.master.yview.assert_called_once_with("moveto", 0.25)


    def panel_window(self):
        win = object.__new__(m.console_ui.ArsenalWindow)
        for key in ("right", "_left", "panel_btn", "root", "entry", "text",
                    "_fit_labels", "_fit_buttons", "_refresh_glass", "_select_tab"):
            setattr(win, key, Mock())
        win._label_geom = {}
        win.text.yview.return_value = (0.6, 1.0)
        return win

    def test_ui_hide_show(self):
        win = self.panel_window()
        win._toggle_panel()
        win.right.pack_forget.assert_called_once()
        win.entry.focus_set.assert_called_once()
        win.text.yview.assert_called_with("moveto", 1.0)
        config.load()
        self.assertTrue(config.get("compact"))
        win._toggle_panel()
        self.assertEqual(win.right.pack.call_args.kwargs["before"], win._left)
        config.load()
        self.assertFalse(config.get("compact"))

    def test_ui_open_hidden_tab(self):
        win = self.panel_window()
        win.text.yview.return_value = (0.25, 0.62)
        win._toggle_panel()
        win._open_tab(4)
        win._select_tab.assert_called_once_with(4)
        win.text.yview.assert_called_with("moveto", 0.25)
        self.assertFalse(config.get("compact"))

    def test_ui_resize_hidden(self):
        win = self.panel_window()
        win._toggle_panel()
        win._apply_panel_ratio(1080)
        win.right.configure.assert_called_once()
        win.right.place_configure.assert_not_called()
        win.right.pack.assert_not_called()

    def test_ui_log_buttons(self):
        win = self.panel_window()
        win.dialog_mode = True
        win._mode_buttons = {True: Mock(), False: Mock()}
        win._switch_log(False)
        win._switch_log(False)
        win.text.render.assert_called_once()
        self.assertTrue(win._mode_buttons[False].accent)
        win._switch_log(True)
        self.assertFalse(win._mode_buttons[False].accent)
        self.assertTrue(win.dialog_mode)

    def test_ui_rewrap(self):
        view = object.__new__(m.console_ui.LogView)
        view.owner = SimpleNamespace(dialog_mode=True, C=dict(fg="white", green="lime", dim="grey"),
                                     _ui=lambda *a, **k: ("Arial", 9), _mono=lambda *a: ("Mono", 10))
        view.pad_x = 14
        view.winfo_width = Mock()
        view.create_text, view.create_line = Mock(), Mock()
        view.bbox = lambda item: (1, 2, 45, 28)
        for width in (646, 1044, 646):
            view.winfo_width.return_value = width
            view._draw_line("СЛУШАЮ: " + "слово " * 120, "assistant", "", 0)
            self.assertEqual(view.create_text.call_args.kwargs["width"], width - 40)


    def input_window(self):
        import tkinter as tk
        win = self.panel_window()
        win.C = {k:k for k in ("accent", "border", "green", "cyan", "yellow")}
        win.command_var = tk.StringVar(master=tk.Tcl())
        win.entry_hint, win.entry_border = Mock(), Mock()
        win.entry.get.side_effect = win.command_var.get
        win._history, win._history_pos, win._draft = ["раз", "два"], 2, ""
        win._shown_status = win._thinking_since = None
        win._set_status = Mock()
        return win

    def test_ui_placeholder(self):
        win = self.input_window()
        win.root.focus_get.return_value = win.entry
        win._update_input()
        win.entry_hint.place.assert_called_once()
        win.entry_border.configure.assert_called_with(bg="accent")
        win.on_command = Mock()
        win._send()
        win.on_command.assert_not_called()
        self.assertEqual(win.command_var.get(), "")
        win.command_var.set("погода")
        win._update_input()
        win.entry_hint.place_forget.assert_called_once()

    def test_ui_restore_draft(self):
        win = self.input_window()
        win.command_var.set("мой черновик")
        win._history_down()
        for step, expected in [(win._history_up, "два"), (win._history_up, "раз"),
                               (win._history_down, "два"), (win._history_down, "мой черновик")]:
            step()
            self.assertEqual(win.command_var.get(), expected)

    def test_ui_escape(self):
        win = self.input_window()
        win.command_var.set("привет")
        win._history_up()
        win._clear_input()
        win._history_down()
        self.assertEqual(win.command_var.get(), "")
        self.assertEqual(win._history, ["раз", "два"])

    def test_ui_send_twice(self):
        win = self.input_window()
        win.on_command = Mock()
        with patch("threading.Thread") as thread:
            for i in range(2):
                win.command_var.set("новый запрос")
                win._send()
            self.assertEqual(thread.call_count, 2)
        self.assertEqual(win._history, ["раз", "два", "новый запрос"])
        self.assertFalse(win.command_var.get())

    def test_ui_voice_state(self):
        win = self.input_window()
        with patch.object(mic, "SPEAKING") as flag:
            flag.is_set.return_value = False
            win._append("[Арсенал] Сборка окна управления: 1")
            win._sync_status()
            win._set_status.assert_called_once_with("Слушаю", "green")
            flag.is_set.return_value = True
            win._append("Думаю...")
            win._sync_status()
            win._set_status.assert_called_with("Думаю", "yellow")
            win._append("СЛУШАЮ: К работе готов, сэр.")
            win._sync_status()
            win._set_status.assert_called_with("Говорю", "cyan")
            flag.is_set.return_value = False
            win._sync_status()
            win._sync_status()
            win._set_status.assert_called_with("Слушаю", "green")
            self.assertEqual(win._set_status.call_count, 4)

    def test_ui_empty_reply(self):
        win = self.input_window()
        with patch.object(mic, "SPEAKING") as flag:
            flag.is_set.return_value = False
            win._append("Думаю...")
            win._thinking_since -= 2
            win._sync_status()
            win._set_status.assert_called_with("Слушаю", "green")


    def test_icon_file(self):
        from pathlib import Path
        import struct
        path = Path(m.console_ui.__file__).with_name("arsenal.ico")
        data = path.read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", data)
        self.assertEqual((reserved, kind), (0, 1))
        sizes = set()
        for i in range(count):
            w, h, _, _, _, _, length, start = struct.unpack_from("<BBBBHHII", data, 6 + 16*i)
            self.assertEqual(w, h)
            self.assertGreater(length, 0)
            self.assertLessEqual(start + length, len(data))
            sizes.add(w or 256)
        self.assertTrue({16, 32, 48, 256}.issubset(sizes))

    def test_icon_native(self):
        cls = m.console_ui._TaskbarIcon
        icon = object.__new__(cls)
        icon.root, icon.api, icon.handles, icon.filename = Mock(), Mock(), {}, "Арсенал.ico"
        icon.originals = {}
        classes = {-14: 97, -34: 98}
        icon.read_class = lambda hwnd, idx: classes[idx]
        def write_class(hwnd, idx, handle):
            old = classes[idx]
            classes[idx] = handle
            return old
        icon.write_class = write_class
        api = icon.api
        api.GetAncestor.return_value = 2**35
        api.GetSystemMetrics.side_effect = lambda n: {49:16, 11:32}[n]
        api.LoadImageW.side_effect = [2**34, 2**33]
        stored = {}
        def send(hwnd, msg, kind, arg):
            self.assertEqual(hwnd, 2**35)
            if msg == 0x80:
                stored[kind] = arg
            elif msg == 0x7F:
                return stored[kind]
        api.SendMessageW.side_effect = send
        self.assertTrue(icon.apply())
        self.assertEqual(stored, {0:2**34, 1:2**33})
        self.assertEqual(classes, {-34:2**34, -14:2**33})
        icon._mapped(SimpleNamespace(widget=icon.root))
        icon.root.after_idle.assert_called_once_with(icon.apply)
        self.assertTrue(icon.apply())
        self.assertEqual(api.LoadImageW.call_count, 2)
        icon._release(SimpleNamespace(widget=icon.root))
        self.assertEqual(api.DestroyIcon.call_count, 2)
        self.assertFalse(icon.handles)
        self.assertEqual(classes, {-14:97, -34:98})

    def test_icon_windows_first(self):
        root = Mock()
        ui = m.console_ui
        with patch.object(sys, "platform", "win32"), patch.object(ui, "_TaskbarIcon") as native:
            ui._install_icon(root)
            path = root.iconbitmap.call_args.args[0]
            root.iconbitmap.assert_any_call(default=path)
            self.assertTrue(path.endswith("arsenal.ico"))
            native.assert_called_once_with(root, path)
            root.iconphoto.assert_not_called()

    def test_icon_png_fallback(self):
        ui = m.console_ui
        root = Mock()
        with patch.object(sys, "platform", "win32"), patch.object(ui.tk, "PhotoImage") as image, \
                patch.object(ui.os.path, "isfile", side_effect=lambda p: p.endswith(".png")):
            ui._install_icon(root)
            root.iconphoto.assert_called_once_with(True, image.return_value)
            root.iconbitmap.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Нужна Windows")
    def test_real_windows_icons(self):
        ui = m.console_ui
        ui._windows_identity()
        root = ui.tk.Tk()
        try:
            root.withdraw()
            root.geometry("100x60+50+50")
            ui._install_icon(root)
            root.deiconify()
            root.update()
            self.assertTrue(root._arsenal_icon.apply())
            root.withdraw()
            root.deiconify()
            root.update()
            self.assertTrue(root._arsenal_icon.apply())
        finally:
            root.destroy()

    def test_caption_palette(self):
        ui = m.console_ui
        self.assertEqual(ui._colorref("#123456"), 0x563412)
        dark, fg = ui._caption_colors("#281820")
        self.assertEqual(fg, "#ffffff")
        self.assertGreater(int(dark[1:3], 16), 40)
        light, fg = ui._caption_colors("#fafafa")
        self.assertEqual(fg, "#111111")
        self.assertLess(int(light[1:3], 16), 250)

    def test_caption_api(self):
        import ctypes as ct
        ui = m.console_ui
        root, api = Mock(), Mock()
        api.user32.GetAncestor.return_value = 2**35
        calls = {}
        def set_value(hwnd, key, data, size):
            self.assertEqual(hwnd, 2**35)
            calls[key] = data._obj.value
            return 0
        api.dwmapi.DwmSetWindowAttribute.side_effect = set_value
        with patch.object(sys, "platform", "win32"), patch.object(ct, "windll", api, create=True):
            for panel, mode in [("#281820", 1), ("#ffffff", 0)]:
                self.assertTrue(ui._apply_caption(root, panel))
                bg, fg = ui._caption_colors(panel)
                self.assertEqual(calls, {20:mode, 35:ui._colorref(bg), 36:ui._colorref(fg)})
            api.dwmapi.DwmSetWindowAttribute.side_effect = lambda *a: -1
            self.assertFalse(ui._apply_caption(root, "#000000"))

    def test_caption_restore(self):
        win = self.panel_window()
        win.C = {"panel":"#123456"}
        win._caption_on_map(SimpleNamespace(widget=win.entry))
        win.root.after_idle.assert_not_called()
        win._caption_on_map(SimpleNamespace(widget=win.root))
        with patch.object(m.console_ui, "_apply_caption") as apply:
            win.root.after_idle.call_args.args[0]()
            apply.assert_called_once_with(win.root, "#123456")

    @unittest.skipUnless(sys.platform == "win32" and sys.getwindowsversion().build >= 22000,
                         "Нужна Windows 11")
    def test_windows_caption(self):
        import ctypes as ct
        from ctypes import wintypes as wt
        ui = m.console_ui
        root = ui.tk.Tk()
        try:
            root.geometry("100x60+50+50")
            root.update()
            read = ct.windll.dwmapi.DwmGetWindowAttribute
            read.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
            read.restype = ct.c_long
            for panel in ("#26151d", "#fafafa"):
                self.assertTrue(ui._apply_caption(root, panel))
                hwnd = ct.windll.user32.GetAncestor(root.winfo_id(), 2)
                color = wt.DWORD()
                self.assertEqual(read(hwnd, 35, ct.byref(color), ct.sizeof(color)), 0)
                self.assertEqual(color.value, ui._colorref(ui._caption_colors(panel)[0]))
        finally:
            root.destroy()


    def test_clear_dialog(self):
        win = self.panel_window()
        win.text.lines = ["ответ"]
        with patch("tkinter.messagebox.askyesno", side_effect=[False, True]):
            win._clear()
            win.text.clear.assert_not_called()
            win._clear()
            win.text.clear.assert_called_once()


    def folding_window(self):
        win = self.panel_window()
        win._fold_button, win.tab_main = Mock(), Mock()
        win.tab_main.winfo_height.return_value = 380
        win.tab_main.master.winfo_height.return_value = 570
        win._sections = {}
        for name in ("Голос", "Микрофон", "Действия"):
            card = Mock()
            card.section_name = name
            win._set_section(card, not win._sections)
            win._sections[name] = card
        return win

    def test_section_independent(self):
        win = self.folding_window()
        voice, mic_card, actions = win._sections.values()
        self.assertTrue(voice.section_open)
        self.assertFalse(mic_card.section_open)
        body = mic_card.section_body
        win._toggle_section(mic_card)
        self.assertTrue(voice.section_open and mic_card.section_open)
        self.assertFalse(actions.section_open)
        win._toggle_section(mic_card)
        self.assertFalse(mic_card.section_open)
        self.assertIs(body, mic_card.section_body)
        body.destroy.assert_not_called()
        win.tab_main.master.yview.assert_called_with("moveto", 0)

    def test_sections_all(self):
        win = self.folding_window()
        win._toggle_sections()
        self.assertFalse(any(c.section_open for c in win._sections.values()))
        win._fold_button.configure_text.assert_called_with("Раскрыть всё")
        win._toggle_sections()
        self.assertTrue(all(c.section_open for c in win._sections.values()))
        win._fold_button.configure_text.assert_called_with("Свернуть всё")
        self.assertEqual(win._refresh_glass.call_count, 2)

    def test_section_jump_again(self):
        win = self.folding_window()
        event = Mock()
        event.widget.get.return_value = "Голос"
        card = win._sections["Голос"]
        win._jump_section(event)
        win._jump_section(event)
        self.assertTrue(card.section_open)
        card.section_body.pack.assert_called_once()
        event.widget.set.assert_called_with("Перейти к разделу…")

    def test_section_missing(self):
        win = self.folding_window()
        event = Mock()
        event.widget.get.return_value = ""
        win._jump_section(event)
        win.tab_main.master.yview.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "Нужна Windows")
    def test_real_section_input(self):
        ui = m.console_ui
        root = ui.tk.Tk()
        try:
            root.withdraw()
            win = object.__new__(ui.ArsenalWindow)
            win.C, win.tab_main = ui.te.style(), ui.tk.Frame(root)
            win._rounded, win._flat_cards, win._painted = [], [], []
            win._sections = {}
            win._card(win.tab_main, "ГОЛОС")
            inner = win._card(win.tab_main, "МИКРОФОН")
            entry = ui.tk.Entry(inner)
            entry.pack()
            entry.insert(0, "пробный текст")
            card = win._sections["Микрофон"]
            for opened in (True, False, True):
                win._set_section(card, opened)
                self.assertEqual(bool(inner.winfo_manager()), opened)
                self.assertEqual(entry.get(), "пробный текст")
        finally:
            root.destroy()


    def test_window_data(self):
        ui = m.console_ui
        for bad in (None, {}, [1, 2, 3], [0, 400, 0, 0], ["x", 1, 1, 1], [1, 1, True, 2]):
            self.assertIsNone(ui._saved_rect(bad))
        self.assertEqual(ui._saved_rect([900, 600, -950, 30]), (900, 600, -950, 30))

    def test_window_other_screen(self):
        rect = (1050, 720, -1400, 110)
        self.assertEqual(m.console_ui._fit_window(rect, (-1600, 0, 0, 960))[1], rect)
        w, h, x, y = m.console_ui._fit_window(rect, (0, 0, 1366, 728))[1]
        self.assertGreaterEqual(min(x, y), 0)
        self.assertLessEqual(y+h+54, 728)
        self.assertLessEqual(x+w+20, 1366)

    def test_window_bounds(self):
        ui = m.console_ui
        for area in [(50, 20, 1000, 610), (0, 0, 800, 480), (0, -900, 1600, 0)]:
            for rect in (None, (1234, 824, 950, 203), (300, 300, -1030, -230)):
                minimum, (w, h, x, y) = ui._fit_window(rect, area)
                self.assertGreaterEqual(w, minimum[0])
                self.assertGreaterEqual(h, minimum[1])
                self.assertTrue(area[0] <= x < x+w <= area[2])
                self.assertTrue(area[1] <= y < y+h <= area[3])

    def window_mock(self):
        win = self.panel_window()
        win._fullscreen = win._was_zoomed = False
        win._save_job = win._resize_job = win._last_size = win._preview = None
        win._тянут_окно = False
        win.full_button = Mock()
        win.root.state.return_value = "normal"
        win.root.winfo_width.return_value = 1100
        win.root.winfo_height.return_value = 660
        win.root.winfo_x.return_value = 140
        win.root.winfo_y.return_value = 50
        return win

    def test_window_persistence(self):
        win = self.window_mock()
        win._save_window()
        config.load()
        with patch.object(m.console_ui, "_work_area", return_value=(0, 0, 1500, 890)):
            win._restore_window()
            win.root.geometry.assert_called_with("1100x660+140+50")
            win._restore_window(reset=True)
            win.root.geometry.assert_called_with("1080x780+200+28")

    def test_window_ignore_temporary(self):
        win = self.window_mock()
        for state in ("withdrawn", "iconic", "zoomed"):
            win.root.state.return_value = state
            win._save_window()
        self.assertIsNone(config.get("window_rect"))

    def test_window_escape(self):
        win = self.window_mock()
        win._clear_input = Mock(return_value="break")
        win._toggle_fullscreen()
        win.root.attributes.assert_called_with("-fullscreen", True)
        win.root.winfo_width.return_value = 1920
        win._save_window()
        self.assertEqual(config.get("window_rect")[0], 1100)
        event = SimpleNamespace(widget=win.entry)
        win._escape_window(event)
        win.root.attributes.assert_called_with("-fullscreen", False)
        win._clear_input.assert_not_called()
        win._escape_window(event)
        win._clear_input.assert_called_once()

    def test_window_zoomed(self):
        win = self.window_mock()
        win.root.state.return_value = "zoomed"
        win._toggle_fullscreen()
        win._toggle_fullscreen()
        win.root.state.assert_called_with("zoomed")

    def test_window_move_only(self):
        win = self.window_mock()
        win._last_size = (1100, 660)
        win._on_resize(SimpleNamespace(widget=win.entry))
        win.root.after.assert_not_called()
        win._on_resize(SimpleNamespace(widget=win.root, width=1100, height=660))
        win.root.after.assert_called_once_with(500, win._save_window)
        win.right.configure.assert_not_called()

    def test_resize_background(self):
        win = self.window_mock()
        win._bg_label, win._bg_job = Mock(), "old"
        win._draw_background = Mock()
        win._тянут_окно = False
        win._on_resize(SimpleNamespace(widget=win.root, width=1200, height=720))
        win.root.after_cancel.assert_called_once_with("old")
        win._finish_resize()
        win._draw_background.assert_called_once()
        self.assertFalse(win._тянут_окно)

    @unittest.skipUnless(sys.platform == "win32", "Нужна Windows")
    def test_native_window_resize(self):
        ui = m.console_ui
        win = self.window_mock()
        win.root = ui.tk.Tk()
        try:
            win.root.resizable(True, True)
            win._restore_window()
            win.root.update()
            win.root.geometry("860x530")
            win.root.update()
            win._save_window()
            self.assertEqual(config.get("window_rect")[:2], [860, 530])
            win._toggle_fullscreen()
            win.root.update()
            self.assertTrue(win.root.attributes("-fullscreen"))
            win._toggle_fullscreen()
            win.root.update()
            self.assertFalse(win.root.attributes("-fullscreen"))
        finally:
            win.root.destroy()


    def test_drag_many_events(self):
        win = self.window_mock()
        win._тянут_окно = False
        win._bg_label, win._bg_job, win._draw_background = Mock(), None, Mock()
        for width in range(900, 1300):
            win._on_resize(SimpleNamespace(widget=win.root, width=width, height=680))
        win._draw_background.assert_not_called()
        win._fit_labels.assert_not_called()
        win.right.configure.assert_not_called()
        win._finish_resize()
        win.right.configure.assert_called_once_with(width=455)
        win._fit_labels.assert_called_once()
        win.text._reflow.assert_called_once()
        win._draw_background.assert_called_once()

    def test_drag_no_panel_repaint(self):
        win = self.window_mock()
        win._тянут_окно = True
        win._bg_label, win._bg = Mock(), Mock()
        win._paint_glass()
        win._paint_scroll_glass(Mock())
        win._draw_background()
        win._on_right_resized(SimpleNamespace(width=1050))
        win._fit_labels.assert_not_called()
        win._bg.frame.assert_not_called()
        win.root.after.assert_not_called()

    def test_log_wall_keeps_text(self):
        view = object.__new__(m.console_ui.LogView)
        view.render, view.create_image, view.tag_lower = Mock(), Mock(), Mock()
        view.itemconfigure, view.delete, view.keep_wall, view.canvasy = Mock(), Mock(), Mock(), Mock()
        view.set_wall("first")
        view.set_wall("second")
        view.set_wall(None)
        view.render.assert_not_called()
        view.itemconfigure.assert_called_once_with(view.create_image.return_value, image="second")
        view.delete.assert_called_once_with(view.create_image.return_value)

    def test_log_resize_batch(self):
        view = object.__new__(m.console_ui.LogView)
        view.owner = SimpleNamespace(_тянут_окно=True)
        view.winfo_width, view.render, view.yview = Mock(return_value=910), Mock(), Mock(return_value=(0.5, 1))
        view._width = 560
        for _ in range(250):
            view._on_resize()
        view.render.assert_not_called()
        view.owner._тянут_окно = False
        view._reflow()
        view.render.assert_called_once()
        view.yview.assert_called_with("moveto", 1.0)

    def test_balance_models(self):
        import arsenal_balance as b
        data = {"balance":[{"usage":"GigaChat-2-Pro", "value":100},
                           {"usage":"GigaChat-2", "value":891342},
                           {"usage":"GigaChat-Max", "value":0}]}
        self.assertEqual(b.remaining(data, "GigaChat"), 891342)
        self.assertEqual(b.remaining(data, "GigaChat-Pro"), 100)
        self.assertEqual(b.remaining(data, "GigaChat-2-Max"), 0)
        self.assertIsNone(b.remaining(data, "embeddings"))
        self.assertNotIn("%", b.label(891342, 9000))

    def test_balance_ambiguous(self):
        import arsenal_balance as b
        record = {"usage":"GigaChat", "value":110}
        for data in (None, {}, {"balance":[]}, {"balance":[record,record]},
                     {"balance":[dict(record,value=-1)]}, {"balance":[dict(record,value=True)]}):
            self.assertIsNone(b.remaining(data, "GigaChat"))

    def test_balance_fallback(self):
        import arsenal_balance as b
        with patch.object(b, "_started", 8900):
            self.assertIn("за запуск 100", b.label(None, 9000))
            self.assertNotIn("осталось", b.label(None, 9000))

    def test_balance_cache(self):
        import arsenal_balance as b
        with patch.object(b, "_snapshot", None), patch.object(b.api, "AUTH_KEY", "test"), \
                patch.object(b, "_request", return_value=891234) as request:
            self.assertEqual(b.read(), (891234, ""))
            self.assertIn("891234", b.voice())
            request.assert_called_once()

    def test_balance_error(self):
        import arsenal_balance as b
        with patch.object(b, "_snapshot", None), patch.object(b.api, "AUTH_KEY", "test"), \
                patch.object(b, "_request", side_effect=OSError("test")):
            self.assertIsNone(b.read()[0])
            self.assertIn("неизвестен", b.voice())

    def test_balance_voice_command(self):
        import arsenal_balance as b
        with patch.object(b.api, "AUTH_KEY", "test"), patch.object(b, "read", return_value=(555555, "")):
            m.handle_text_input("сколько токенов осталось")
            self.assertIn("555555", self.say.call_args.args[0])

    def test_api_uses_verified_get(self):
        import arsenal_balance as b
        from io import BytesIO
        opener = Mock()
        opener.open.return_value = BytesIO(b'{"balance":[{"usage":"GigaChat-2","value":1234567}]}')
        with patch.object(b.api, "MODEL", "GigaChat"), patch.object(b.api, "_token", "example"), \
                patch.object(b.api, "_token_expires", float("inf")), \
                patch.object(b.urllib.request, "build_opener", return_value=opener):
            self.assertEqual(b._request(), 1234567)
        request = opener.open.call_args.args[0]
        self.assertEqual(request.get_method(), "GET")
        self.assertEqual(request.full_url, "https://api.giga.chat/v1/balance")

    def test_balance_header(self):
        import arsenal_balance as b
        win = self.window_mock()
        win._balance_spent, win._balance_pending = None, False
        win.C = {"dim":"grey", "red":"red"}
        win.tokens_label, win.balance_hint = Mock(), Mock()
        win.call = lambda callback: callback()
        def execute(**kw):
            return SimpleNamespace(start=kw["target"])
        with patch("threading.Thread", side_effect=execute), patch.object(b.api, "AUTH_KEY", "demo"), \
                patch.object(b, "read", side_effect=[(891233, ""), (None, "HTTP 403")]) as read:
            win._refresh_tokens_label()
            self.assertIn("891 233", win.tokens_label.config.call_args.kwargs["text"])
            win._refresh_tokens_label()
            self.assertEqual(read.call_count, 1)
            win._refresh_tokens_label(force=True)
            self.assertIn("остаток неизвестен", win.tokens_label.config.call_args.kwargs["text"])
            self.assertIn("за запуск", win.balance_hint.config.call_args.kwargs["text"])
            self.assertIn("403", win.balance_hint.config.call_args.kwargs["text"])

    def preview_window(self):
        win = self.window_mock()
        win._surface, win._preview = Mock(), Mock()
        win._surface.winfo_width.return_value = 1080
        win._surface.winfo_height.return_value = 780
        win._bg_label, win._bg_job, win._draw_background = Mock(), None, Mock()
        win._preview.overlay = None
        def start(*args):
            win._preview.overlay = 555
            return True
        win._preview.begin.side_effect = start
        win._preview.dragging.return_value = True
        win._preview.draw.return_value = True
        return win

    def test_drag_preview_continuous(self):
        win = self.preview_window()
        for w in range(1080, 1380):
            win._on_resize(SimpleNamespace(widget=win.root, width=w, height=800))
        win._preview.begin.assert_called_once()
        self.assertEqual(win._preview.draw.call_count, 300)
        win._surface.place_configure.assert_called_once_with(relwidth=0, relheight=0, width=1080, height=780)
        win.root.after.assert_called_once_with(20, win._finish_resize)
        win._finish_resize()  # Пауза с зажатой кнопкой
        win._draw_background.assert_not_called()
        win._fit_labels.assert_not_called()
        win._preview.close.assert_not_called()
        win._preview.dragging.return_value = False
        win._finish_resize()
        win._surface.place_configure.assert_called_with(relwidth=1, relheight=1, width=0, height=0)
        win._preview.close.assert_called_once()
        win._draw_background.assert_called_once()
        win.text._reflow.assert_called_once()
        self.assertFalse(win._тянут_окно)

    def test_drag_preview_failure(self):
        win = self.preview_window()
        win._preview.draw.return_value = False
        self.assertFalse(win._show_preview((1110, 830)))
        win._preview.close.assert_called_once()
        win._surface.place_configure.assert_called_with(relwidth=1, relheight=1, width=0, height=0)

    def test_drag_preview_programmatic(self):
        win = self.preview_window()
        win._preview.dragging.return_value = False
        self.assertFalse(win._show_preview((920, 600)))
        win._preview.dragging.return_value = True
        win._fullscreen = True
        self.assertFalse(win._show_preview((1920, 1080)))
        win._preview.begin.assert_not_called()

    def test_lock_size_and_unlock(self):
        win = self.window_mock()
        win.lock_var = Mock()
        for locked in (True, False):
            win.lock_var.get.return_value = locked
            win._set_size_lock()
            win.root.resizable.assert_called_with(not locked, not locked)
            config.load()
            self.assertEqual(config.get("window_locked"), locked)
            self.assertEqual(config.get("window_rect")[:2], [1100, 660])

    def test_preview_gdi_release(self):
        import resize_preview as rp
        preview = object.__new__(rp.WindowPreview)
        for key in ("get_dc", "release_dc", "create_dc", "create_bitmap", "select", "copy",
                    "create", "destroy", "delete_object", "delete_dc", "position", "mode",
                    "stretch", "validate"):
            setattr(preview, key, Mock())
        preview.overlay = preview.dc = preview.bitmap = preview.old = None
        self.assertTrue(preview.begin(12, 1080, 780))
        self.assertTrue(preview.draw(1200, 800))
        preview.close()
        preview.close()
        preview.delete_object.assert_called_once()
        preview.delete_dc.assert_called_once()
        preview.destroy.assert_called_once()
        self.assertEqual(preview.release_dc.call_count, 2)
        preview.copy.return_value = False
        self.assertFalse(preview.begin(12, 1080, 780))
        self.assertEqual(preview.delete_object.call_count, 2)
        self.assertEqual(preview.delete_dc.call_count, 2)
        self.assertIsNone(preview.overlay)

    @unittest.skipUnless(sys.platform == "win32", "Нужна Windows")
    def test_native_preview(self):
        import resize_preview
        root = m.console_ui.tk.Tk()
        preview = resize_preview.create_preview()
        try:
            root.geometry("340x150")
            root.update()
            self.assertIsNotNone(preview)
            self.assertIsInstance(preview.dragging(), bool)
            self.assertTrue(preview.begin(root.winfo_id(), 340, 150))
            for w in (310, 280, 320, 340):
                self.assertTrue(preview.draw(w, 145))
            preview.close()
            self.assertIsNone(preview.overlay)
            root.resizable(False, False)
            root.update()
            self.assertFalse(any(map(int, root.resizable())))
        finally:
            if preview:
                preview.close()
            root.destroy()


    def test_bad_statistics_remote_balance(self):
        import arsenal_balance as b
        with patch.object(b.api, "usage_report", side_effect=ValueError), \
                patch.object(b.api, "AUTH_KEY", "demo"), patch.object(b, "_snapshot", None), \
                patch.object(b, "_request", return_value=12345):
            self.assertIsNone(b.spent_total())
            self.assertIn("12345", b.voice())
            self.assertIn("12 345", b.label(12345, None))
            self.assertNotIn("за запуск", b.label(None, None))

    def test_balance_missing_module(self):
        win = self.window_mock()
        win._balance_pending = False
        win.tokens_label, win.balance_hint = Mock(), Mock()
        win.C = {"red":"red"}
        with patch.dict(sys.modules, {"arsenal_balance":None}):
            win._refresh_tokens_label()
        self.assertIn("arsenal_balance.py", win.balance_hint.config.call_args.kwargs["text"])

    def test_balance_bad_local_header(self):
        import arsenal_balance as b
        win = self.window_mock()
        win._balance_pending, win._balance_spent = False, None
        win.tokens_label, win.balance_hint = Mock(), Mock()
        win.C = {"dim":"grey", "red":"red"}
        win.call = lambda cb: cb()
        with patch("threading.Thread", side_effect=lambda **kw: SimpleNamespace(start=kw["target"])), \
                patch.object(b.api, "AUTH_KEY", "test"), patch.object(b.api, "usage_report", side_effect=TypeError), \
                patch.object(b, "read", side_effect=[(10500, ""), (None, "Ошибка сети")]) as read:
            win._refresh_tokens_label()
            self.assertIn("10 500", win.tokens_label.config.call_args.kwargs["text"])
            win._refresh_tokens_label()
            self.assertEqual(read.call_count, 1)
            win._refresh_tokens_label(force=True)
            self.assertIn("gigachat_usage.json", win.balance_hint.config.call_args.kwargs["text"])


    def test_root_is_local_and_checked(self):
        import arsenal_balance as b
        import ssl, hashlib
        ctx = b._context()
        self.assertTrue(ctx.check_hostname)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        cert = ssl.PEM_cert_to_DER_cert(b._ROOT_CA)
        self.assertEqual(hashlib.sha256(cert).hexdigest(),
                         "d26d2d0231b7c39f92cc738512ba54103519e4405d68b5bd703e9788ca8ecf31")
        self.assertIn(cert, ctx.get_ca_certs(binary_form=True))

    def test_network_diagnostics(self):
        import arsenal_balance as b
        for error, part in [(b.ssl.SSLCertVerificationError("private"), "сертификат"),
                            (b.socket.gaierror("private"), "DNS"), (TimeoutError("private"), "вовремя")]:
            message = b._explain("Авторизация", b.urllib.error.URLError(error))
            self.assertIn("Авторизация", message)
            self.assertIn(part, message)
            self.assertNotIn("private", message)

    def test_balance_retry_after_failure(self):
        import arsenal_balance as b
        with patch.object(b, "_snapshot", None), patch.object(b.api, "AUTH_KEY", "demo"), \
                patch.object(b, "_request", side_effect=[TimeoutError(), 0]) as fetch:
            self.assertIsNone(b.read()[0])
            self.assertEqual(b.read(force=True)[0], 0)
            self.assertEqual(fetch.call_count, 2)

    def test_balance_oauth_then_get(self):
        import arsenal_balance as b
        from io import BytesIO
        opener = Mock()
        opener.open.side_effect = [BytesIO(b'{"access_token":"example"}'),
                                   BytesIO(b'{"balance":[{"usage":"GigaChat","value":14600}]}')]
        with patch.object(b.api, "_token", None), patch.object(b.api, "AUTH_KEY", "demo"), \
                patch.object(b.api, "MODEL", "GigaChat"), patch.object(b.urllib.request, "build_opener", return_value=opener):
            self.assertEqual(b._request(), 14600)
            self.assertEqual([x.args[0].get_method() for x in opener.open.call_args_list], ["POST","GET"])

    def test_balance_access(self):
        import arsenal_balance as b
        error = b.urllib.error.HTTPError(b.URL, 403, "private", {}, None)
        self.assertIn("пакет", b._explain("Баланс", error))
        self.assertNotIn("пакет", b._explain("Авторизация", error))

    def test_wave_pcm(self):
        import struct
        self.use(patch.object(mic, "_wave_enabled", True))
        self.use(patch.object(mic, "_wave_samples", {False: (0, 0), True: (0, 0)}))
        clock = self.use(patch.object(mic, "time", SimpleNamespace(monotonic=lambda: 5)))
        stream = Mock()
        raw = struct.pack("<hh", -3000, 3000) * 1024
        mic._write_wave_block(stream, raw)
        stream.write.assert_called_once_with(raw)
        self.assertGreater(mic.wave_level(True), 0.5)
        self.assertEqual(mic.wave_level(False), 0)
        clock.monotonic = lambda: 5.3
        self.assertEqual(mic.wave_level(True), 0)
        mic.set_wave_enabled(False)
        with patch.object(mic, "_rms") as measure:
            mic._write_wave_block(stream, raw)
            measure.assert_not_called()

    def test_wave_input(self):
        self.use(patch.object(mic, "_wave_enabled", True))
        self.use(patch.object(mic, "_wave_samples", {}))
        for value, expected in [(40, 0), (1350, 1), (32000, 1)]:
            mic._wave_samples[False] = (mic.time.monotonic(), value)
            self.assertEqual(mic.wave_level(False), expected)

    def test_wave_bars(self):
        wave = object.__new__(m.console_ui.VoiceWave)
        wave.bars = list(range(27))
        wave.last = [1] * 27
        wave.mode = wave.color = None
        wave.coords, wave.itemconfigure = Mock(), Mock()
        wave.draw("green", "#ffffff", 0)
        wave.coords.assert_not_called()
        wave.draw("green", "#ffffff", 1)
        self.assertEqual(wave.last[-1], 12)
        wave.draw("yellow", "#ffff00", 0)
        self.assertGreater(max(wave.last), 1)
        wave.draw("cyan", "#00ffff", 0)
        self.assertEqual(max(wave.last), 1)

    def test_wave_visibility(self):
        win = self.window_mock()
        win.wave, win.wave_var = Mock(), Mock()
        win.C = {"cyan": "#00ffff"}
        win._shown_status = ("Говорю", "cyan")
        win.visible = True
        win.wave_var.get.return_value = True
        with patch.object(mic, "set_wave_enabled") as enable, patch.object(mic, "wave_level", return_value=.7) as level:
            win._update_wave()
            enable.assert_called_with(True)
            level.assert_called_with(True)
            win.wave.draw.assert_called_once_with("cyan", "#00ffff", .7)
            win._тянут_окно = True
            win._update_wave()
            enable.assert_called_with(False)
            win._тянут_окно = False
            win.visible = False
            win._update_wave()
            win.wave_var.get.return_value = False
            win._toggle_wave()
            self.assertFalse(config.get("voice_wave"))
            win.wave.pack_forget.assert_called_once()
            self.assertEqual(win.wave.draw.call_count, 1)


    def search_view(self):
        v = object.__new__(m.console_ui.LogView)
        v.owner = SimpleNamespace(dialog_mode=True, C={"accent":"red"}, find_count=Mock())
        v.lines = [("Вы: Марс", "user", "10:00"), ("[Мозг] Марс", "brain", ""),
                   ("СЛУШАЮ: Планета МАРС", "assistant", "10:01")]
        v._rows, v._hits = [(12, 72), (72, 72), (72, 132)], []
        v.pad_y, v._next_y, v._ready, v._wall = 12, 132, True, None
        v.winfo_width, v.winfo_height = lambda: 420, lambda: 90
        v.delete, v.create_rectangle, v.yview = Mock(), Mock(), Mock()
        v.configure, v.see_end = Mock(), Mock()
        v._draw_line = lambda line, tag, stamp, y: y+60
        return v

    def test_find_dialog(self):
        v = self.search_view()
        v.find_message("  мАрС ")
        self.assertEqual(v._hits, [0,2])
        self.assertEqual(v._selected, 2)
        v.find_message("марс", -1)
        self.assertEqual(v._selected, 0)
        v.find_message("марс", -1)
        self.assertEqual(v._selected, 2)
        v.find_message("марс", 1)
        self.assertEqual(v._selected, 0)
        v.owner.dialog_mode = False
        v.render()
        self.assertEqual(v._hits, [0,1,2])

    def test_find_hidden(self):
        v = self.search_view()
        v.find_message("слушаю")
        self.assertFalse(v._hits)
        v.find_message("арсенал")
        self.assertEqual(v._hits, [2])
        v.find_message("10:00")
        self.assertEqual(v._hits, [0])
        v.find_message(".*")
        self.assertIsNone(v._selected)

    def test_find_append(self):
        v = self.search_view()
        v.find_message("марс")
        v.yview.reset_mock()
        v.append("Вы: Марс", "user")
        self.assertEqual(v._hits, [0,2,3])
        self.assertEqual(v._selected, 2)
        v.yview.assert_not_called()
        v.see_end.assert_not_called()
        v.find_message("")
        v.append("Вы: Земля", "user")
        v.see_end.assert_called_once()

    def test_find_clear(self):
        v = self.search_view()
        v.find_message("")
        v.find_message("луна")
        v.clear()
        self.assertFalse(v._hits)
        v.append("Вы: Луна", "user")
        self.assertEqual(v._selected, 0)
        v.clear()
        self.assertIsNone(v._selected)

    def fake_desktop(self, rows):
        records = [(Mock(pid=pid),exe,"") for pid,exe,title in rows]
        gui, api = Mock(),Mock()
        gui.GetWindowText.side_effect = lambda h: rows[h-1][2]
        gui.GetWindow.return_value = gui.GetWindowLong.return_value = 0
        gui.GetClassName.return_value = "Main"
        gui.EnumWindows.side_effect = lambda cb,arg: [cb(h,arg) for h in range(1,len(rows)+1)]
        api.GetWindowThreadProcessId.side_effect = lambda h:(1,rows[h-1][0])
        codes = SimpleNamespace(WM_CLOSE=16,WM_SYSCOMMAND=274,SC_MINIMIZE=61472,GW_OWNER=4,GWL_EXSTYLE=-20)
        self.use(patch.dict(sys.modules,dict(win32gui=gui,win32process=api,win32con=codes)))
        self.use(patch.object(idx,"IS_WINDOWS",True))
        self.use(patch.object(idx,"_running_processes",return_value=records))
        return gui

    def test_close_steam_helper(self):
        gui=self.fake_desktop([(310,"steamwebhelper.exe","Друзья"),(311,"steamwebhelper.exe","Steam"),
                               (312,"chrome.exe","Steam")])
        for cmd in ("Арсенал закрой Steam","Арсенал, закрой Стим","Арсенал пожалуйста закрой окно Стима"):
            gui.PostMessage.reset_mock()
            m.handle_input(cmd)
            gui.PostMessage.assert_called_once_with(2,16,0,0)

    def test_close_for_short_or_negative(self):
        gui=self.fake_desktop([(310,"steam.exe","Steam")])
        for cmd in ("закрой ST","не закрывай Steam","закрой стим отмена","закрой ст"):
            m.handle_text_input(cmd)
        gui.PostMessage.assert_not_called()

    def test_close_mediaget(self):
        gui=self.fake_desktop([(111,"MediaGet.exe","Загрузки"),(222,"MediaGet.exe","Подсказка")])
        gui.GetWindow.side_effect=lambda h,code: 1 if h==2 else 0
        m.handle_input("Арсенал закрой медиа гет")
        gui.PostMessage.assert_called_once_with(1,16,0,0)

    def test_close_nickname(self):
        gui=self.fake_desktop([(310,"OtherName.exe","Моё окно")])
        idx.apps_db["редактор"] = dict(kind="file",target=r"C:\Apps\OtherName.exe")
        self.use(patch.object(config,"app_nicknames",return_value={"черновик":"index:редактор"}))
        m.handle_input("Арсенал закрой черновик")
        gui.PostMessage.assert_called_once_with(1,16,0,0)

    def test_close_ambiguous(self):
        gui=self.fake_desktop([(300,"chrome.exe","Почта"),(301,"chrome.exe","Страница")])
        self.assertFalse(idx.close_application("закрой хром"))
        gui.PostMessage.assert_not_called()

    def test_google_full_name(self):
        first = {"transcript":"Арсенал закрой ST","confidence":.87}
        second = {"transcript":"Арсенал закрой Steam"}
        choose=mic._best_google_transcript
        self.assertEqual(choose([first,second]),second["transcript"])
        self.assertEqual(choose([first,dict(second,confidence=.3)]),first["transcript"])
        self.assertEqual(choose([first,"Арсенал открой Steam"]),first["transcript"])
        self.assertEqual(choose(["Арсенал не закрывай Стим",second]),"Арсенал не закрывай Стим")
        self.assertEqual(choose([first]), first["transcript"])

    def test_voice_amplitude(self):
        import numpy as np
        for amplitude in (0,15,16000,32768):
            data=np.array([-amplitude,0,1],dtype=np.int16)
            self.assertIs(mic._level_phrase(data),data)
        quiet=np.array([-700,0,700],dtype=np.int16)
        np.testing.assert_array_equal(mic._level_phrase(quiet),[-2100,0,2100])
        self.assertEqual(quiet[0],-700)

    def test_vosk_close_alias(self):
        self.use(patch.object(config,"app_nicknames",return_value={"черновик":"builtin:блокнот"}))
        self.assertEqual(self.recognize("арсенал закрой черновик"), "арсенал закрой черновик")

    def test_close_default_browser(self):
        gui=self.fake_desktop([(310,"chrome.exe","Chrome"),(311,"msedge.exe","Edge")])
        self.use(patch.object(idx,"браузер_по_умолчанию",return_value=r"C:\Browser\msedge.exe"))
        m.handle_input("Арсенал закрой браузер")
        gui.PostMessage.assert_called_once_with(2,16,0,0)

    def test_close_changed_title(self):
        gui=self.fake_desktop([(310,"notepad.exe","Документ")])
        gui.GetWindowText.side_effect=["Документ","Другое окно"]
        self.assertFalse(idx.close_application("блокнот"))
        gui.PostMessage.assert_not_called()

    def test_voice_quiet_google(self):
        import numpy as np
        sample=lambda data,rate,width: SimpleNamespace(frame_data=data,sample_rate=rate,sample_width=width)
        audio=sample(np.array([-900,0,900],dtype="<i2").tobytes(),16000,2)
        self.use(patch.object(mic,"sr",SimpleNamespace(AudioData=sample)))
        self.use(patch.object(mic,"режим_распознавания",return_value="google"))
        self.use(patch.object(mic,"_интернет_есть", return_value=True))
        recognize=self.use(patch.object(mic,"_recognize_google_phrase",return_value="тест"))
        self.assertEqual(mic._recognize_bilingual(None,audio),"тест")
        sent=recognize.call_args.args[1]
        np.testing.assert_array_equal(np.frombuffer(sent.frame_data,dtype="<i2"),[-2700,0,2700])
        self.assertEqual(sent.sample_rate,16000)

if __name__ == "__main__":
    if not hasattr(config, "app_threshold") or not hasattr(m, "_confirm_sensitive"):
        sys.exit("Обновление неполное. Проверьте config.py и main.py.")
    result = unittest.main(verbosity=2, exit=False).result
    if not result.wasSuccessful():
        sys.exit("Есть ошибки. Скопируйте вывод проверки.")
    print(f"OK — пройдено проверок: {result.testsRun-len(result.skipped)}, пропущено: {len(result.skipped)}")
