# -*- coding: utf-8 -*-
"""
Проверка блока остановки видео в браузере (YouTube, Rutube, VK Видео и т.д.).

Две жалобы:
  1. видео останавливается долго;
  2. кажется, что сначала останавливается МУЗЫКА, а уже потом что-то
     происходит с видео.

Причина второй жалобы найдена: последним шагом жалась «глобальная»
мультимедийная кнопка клавиатуры, а Windows отдаёт её тому, кто реально
играет. Если играет Яндекс Музыка - на паузу вставала музыка, а не ролик.

Причина первой - полное сканирование (лента + процессы + звук) выполнялось
после каждого нажатия, до четырёх раз за одну команду, плюс фиксированные
паузы по 0,45 с.

Запуск:  python тест/видео_пауза.py
"""

import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import video  # noqa: E402


class ПаузаВидео(unittest.TestCase):
    def setUp(self):
        self.было_виндовс = video.IS_WINDOWS
        video.IS_WINDOWS = True
        self.звонки = []

        self.настоящие = {
            "find_video": video.find_video,
            "smtc_command": video._smtc_command,
            "appcommand": video._send_appcommand,
            "space": video._press_space,
            "media_key": video._tap_media_key,
            "музыка": video._музыка_играет,
            "смена": video._дождаться_смены,
            "сессии": video._smtc_sessions,
            "окна": video._browser_windows,
            "семейства": video._browser_families,
            "последнее": video.последнее,
        }

        # по умолчанию: видео играет, найдено по ленте, музыка молчит,
        # адресные способы срабатывают
        self.видео = {"found": True, "playing": True, "title": "Ролик",
                      "source": "лента", "hwnd": 111, "session": object(),
                      "sure": True}
        self.музыка_играет = False
        self.сработало = {"лента": True, "окно": True, "пробел": True,
                          "кнопка": True, "смена": True}

        video.find_video = lambda sessions=None: dict(self.видео)
        video._smtc_command = lambda session, action: (
            self.звонки.append("лента"), self.сработало["лента"])[1]
        video._send_appcommand = lambda hwnd, command: (
            self.звонки.append("окно"), self.сработало["окно"])[1]
        video._press_space = lambda hwnd: (
            self.звонки.append("пробел"), self.сработало["пробел"])[1]
        video._tap_media_key = lambda code=0xB3: (
            self.звонки.append("кнопка"), self.сработало["кнопка"])[1]
        video._музыка_играет = lambda: self.музыка_играет
        video._дождаться_смены = lambda session, было, предел=None, sure=True: (
            self.звонки.append("смена"), self.сработало["смена"])[1]

    def tearDown(self):
        video.IS_WINDOWS = self.было_виндовс
        video.find_video = self.настоящие["find_video"]
        video._smtc_command = self.настоящие["smtc_command"]
        video._send_appcommand = self.настоящие["appcommand"]
        video._press_space = self.настоящие["space"]
        video._tap_media_key = self.настоящие["media_key"]
        video._музыка_играет = self.настоящие["музыка"]
        video._дождаться_смены = self.настоящие["смена"]
        video._smtc_sessions = self.настоящие["сессии"]
        video._browser_windows = self.настоящие["окна"]
        video._browser_families = self.настоящие["семейства"]

    # ---------- музыка не должна страдать ----------

    def test_когда_музыка_играет_глобальную_кнопку_не_жмут(self):
        """Главная жалоба: останавливалась музыка вместо видео."""
        self.музыка_играет = True
        self.сработало.update({"лента": False, "окно": False,
                               "пробел": False, "смена": False})
        ответ = video.control("pause")
        self.assertNotIn("кнопка", self.звонки,
                         "глобальная кнопка ушла бы в музыку")
        self.assertFalse(ответ, "и честно говорим, что не вышло")

    def test_когда_музыка_молчит_кнопка_разрешена(self):
        self.музыка_играет = False
        self.сработало.update({"лента": False, "окно": False,
                               "пробел": False, "смена": False})
        video.control("pause")
        self.assertIn("кнопка", self.звонки,
                      "для Rutube это часто единственный способ")

    def test_музыка_определяется_по_ленте(self):
        ответы = [("яндекс музыка", 4, "трек"), ("chrome", 4, "ролик")]
        было = video._smtc_all_raw
        video._smtc_all_raw = lambda: ответы
        try:
            self.assertTrue(self.настоящие["музыка"]())
        finally:
            video._smtc_all_raw = было

    def test_музыка_на_паузе_не_мешает(self):
        было = video._smtc_all_raw
        video._smtc_all_raw = lambda: [("яндекс музыка", 5, "трек")]
        try:
            self.assertFalse(self.настоящие["музыка"]())
        finally:
            video._smtc_all_raw = было

    # ---------- скорость ----------

    def test_лента_сработала_дальше_ничего_не_пробуем(self):
        """Один адресный шаг вместо четырёх - отсюда и была задержка."""
        self.assertTrue(video.control("pause"))
        self.assertEqual(self.звонки, ["лента", "смена"])

    def test_если_лента_не_ответила_идём_в_окно(self):
        """Лента не приняла команду - сразу команда в окно, без ожиданий."""
        self.сработало["лента"] = False
        ожиданий = []

        def смена(session, было, предел=None, sure=True):
            ожиданий.append(1)
            return True

        self.звонки.clear()
        video._дождаться_смены = смена
        self.assertTrue(video.control("pause"))
        self.assertEqual(self.звонки, ["лента", "окно"])
        self.assertEqual(len(ожиданий), 1, "одно ожидание, а не по кругу")

    def test_дешёвая_проверка_состояния_без_сканирования(self):
        """
        _быстро_играет читает только ленту, если ролик найден через неё:
        никакого перебора процессов и звука.
        """
        class Сессия:
            def get_playback_info(self):
                class Инфо:
                    playback_status = 4
                return Инфо()

        видео_семейства = video._browser_families
        video._browser_families = lambda *а, **к: self.fail("не должно звать")
        try:
            self.assertTrue(video._быстро_играет(Сессия()))
        finally:
            video._browser_families = видео_семейства

    def test_ожидание_смены_выходит_быстро(self):
        """Раньше всегда ждали 0,45 с. Теперь выходим сразу, как изменилось."""
        настоящая = self.настоящие["смена"]
        было = video._быстро_играет
        ответы = [False, False, True]
        video._быстро_играет = lambda session=None: ответы.pop(0) if ответы else True
        try:
            начало = time.monotonic()
            итог = настоящая(None, True, предел=2.0, sure=True)
            заняло = time.monotonic() - начало
        finally:
            video._быстро_играет = было
        self.assertTrue(итог)
        self.assertLess(заняло, 0.5, "должно выходить на 3-м опросе")

    def test_неизвестное_состояние_не_тормозит(self):
        настоящая = self.настоящие["смена"]
        начало = time.monotonic()
        итог = настоящая(None, False, предел=2.0, sure=False)
        заняло = time.monotonic() - начало
        self.assertFalse(итог)
        self.assertLess(заняло, 0.4)

    # ---------- прежнее поведение на месте ----------

    def test_видео_уже_на_паузе_и_просят_паузу(self):
        self.видео.update({"playing": False, "sure": True})
        self.assertTrue(video.control("pause"))
        self.assertEqual(self.звонки, [], "ничего не нажимаем зря")

    def test_видео_играет_и_просят_продолжить(self):
        self.assertTrue(video.control("play"))
        self.assertEqual(self.звонки, [])

    def test_видео_не_найдено(self):
        self.видео.update({"found": False, "session": None, "hwnd": None})
        self.assertFalse(video.control("pause"))
        self.assertEqual(self.звонки, [])

    def test_состояние_неизвестно_но_действуем(self):
        """Найдено только по заголовку вкладки - нажимать всё равно надо."""
        self.видео.update({"session": None, "sure": False})
        self.сработало.update({"окно": False, "пробел": True})
        video.control("pause")
        self.assertIn("пробел", self.звонки)

    def test_окна_браузеров_собираются_один_раз(self):
        видео_окна = video._browser_windows
        видео_сессии = video._smtc_sessions
        видео_семейства = video._browser_families
        счётчик = {"окна": 0, "семейства": 0}

        def окна():
            счётчик["окна"] += 1
            return []

        def семейства(свежие=False):
            счётчик["семейства"] += 1
            return {}

        video._browser_windows = окна
        video._smtc_sessions = lambda: []
        video._browser_families = семейства
        video._sounding_pids = lambda: set()
        try:
            self.настоящие["find_video"]()
            self.настоящие["find_video"]()
        finally:
            video._browser_windows = видео_окна
            video._smtc_sessions = видео_сессии
            video._browser_families = видео_семейства
        self.assertEqual(счётчик["окна"], 2, "по одному сбору окон на вызов")

    def test_после_неудачи_видно_что_видео_было(self):
        """Чтобы честно ответить «видео нашёл, но не отозвалось»."""
        self.музыка_играет = True
        self.сработало.update({"лента": False, "окно": False,
                               "пробел": False, "смена": False})
        video.control("pause")
        было = self.настоящие["последнее"]()
        self.assertTrue(было.get("found"))
        self.assertEqual(было.get("title"), "Ролик")

    def test_семейства_процессов_кэшируются(self):
        """Перебор процессов дорогой: два вызова подряд - один пересчёт."""
        старое = (video._СЕМЕЙСТВА_ЗНАЧЕНИЕ, video._СЕМЕЙСТВА_КОГДА)
        video._СЕМЕЙСТВА_ЗНАЧЕНИЕ = {10: {10, 11}}
        video._СЕМЕЙСТВА_КОГДА = time.monotonic()
        try:
            self.assertEqual(video._browser_families(), {10: {10, 11}})
            self.assertEqual(video._browser_families(), {10: {10, 11}})
        finally:
            video._СЕМЕЙСТВА_ЗНАЧЕНИЕ, video._СЕМЕЙСТВА_КОГДА = старое


if __name__ == "__main__":
    unittest.main(verbosity=2)
