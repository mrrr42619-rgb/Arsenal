# -*- coding: utf-8 -*-
"""
Проверка: офлайн-режим работает без интернета.

Вопрос человека: «офлайн режим может полностью работать без интернета?»
Ответ программы должен быть не словами, а делом - здесь это и проверяется:
  * слух не обращается к сети;
  * озвучка по умолчанию идёт без облака (Silero или голос Windows);
  * программы открываются без сети;
  * честно сказано, что именно требует интернета (ответы и погода).
"""
import os
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer
import listener

КОРЕНЬ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _сеть_запрещена(*аргументы, **именованные):
    raise AssertionError("офлайн-режим полез в интернет")


def исходник(имя):
    with open(os.path.join(КОРЕНЬ, имя), encoding="utf-8") as файл:
        return файл.read()


class Tests(unittest.TestCase):
    def setUp(self):
        indexer.apps_db.clear()
        indexer.apps_db.update({
            "блокнот": {"target": "C:/Apps/notepad.exe", "kind": "file",
                        "priority": 60},
            "mediajet": {"target": "C:/Apps/mediajet.exe", "kind": "file",
                         "priority": 60},
        })
        indexer._squash_cache["count"] = -1
        indexer._compact_cache["count"] = -1
        indexer._звуковой_индекс["count"] = -1
        indexer._звук_результат.clear()

    # ---------- слух ----------
    def test_offline_hearing_does_not_touch_the_network(self):
        """
        Офлайн-распознавание не проверяет интернет и не ходит в сеть.

        Раньше можно было испугаться, что «раз выбрана модель, всё равно
        сначала спросят сеть». Здесь сеть запрещена совсем: если код к ней
        обратится, проверка упадёт.
        """
        with patch.object(listener, "режим_распознавания", lambda: "offline"), \
                patch.object(listener, "_recognize_offline",
                             lambda audio: "открой блокнот"), \
                patch.object(listener, "_интернет_есть", _сеть_запрещена), \
                patch.object(socket, "create_connection", _сеть_запрещена):
            текст = listener._recognize_bilingual(None, None)
        self.assertEqual(текст, "открой блокнот")

    def test_offline_models_are_local_folders(self):
        """Модели ищутся на диске рядом с программой, а не скачиваются."""
        папка_ру = listener.папка_модели_офлайн()
        папка_англ = listener.папка_модели_англ()
        for папка in (папка_ру, папка_англ):
            if папка:
                self.assertTrue(os.path.isdir(папка), папка)
        готов, причина = listener.офлайн_готов()
        self.assertIsInstance(готов, bool)
        self.assertIn(причина, ("готов", "не скачана модель русского языка",
                                "не установлена библиотека vosk"))

    # ---------- голос ----------
    def test_voice_works_without_internet_by_default(self):
        """
        По умолчанию озвучка идёт без облака: Silero или голос Windows.

        Облачный edge-tts включается только отдельной настройкой
        ARSENAL_TTS_MODE=edge - иначе без интернета Арсенал молчал бы.
        """
        self.assertEqual(listener.TTS_MODE, "offline")
        код = исходник("listener.py")
        self.assertIn('TTS_MODE == "offline"', код)
        self.assertIn("def _speak_offline", код)
        self.assertIn("def _сказать_через_sapi", код)
        self.assertIn("def _speak_silero", код)

    # ---------- открытие программ ----------
    def test_programs_open_without_network(self):
        """Открытие программы не требует сети: это работа с локальной базой."""
        запущено = []
        with patch.object(socket, "create_connection", _сеть_запрещена), \
                patch.object(indexer, "_launch",
                             side_effect=lambda entry: запущено.append(
                                 entry["target"]) or True):
            результат = indexer.open_application("mediajet", allow_sites=False)
        self.assertTrue(результат)
        self.assertEqual(запущено, ["C:/Apps/mediajet.exe"])

    def test_misheard_name_opens_without_network(self):
        """Русское звучание названия тоже ищется на диске, без сети."""
        with patch.object(socket, "create_connection", _сеть_запрещена), \
                patch.object(indexer, "_launch", lambda entry: True):
            self.assertTrue(indexer.open_application("медиа джет",
                                                     allow_sites=False))

    def test_browser_is_not_needed_for_offline_commands(self):
        """Браузер (а значит и сеть) для голосового «открой» запрещён."""
        вызовы = []
        with patch.object(indexer, "open_site",
                          side_effect=lambda цель: вызовы.append(цель) or True):
            результат = indexer.open_application("абракадабры нет такой",
                                                 allow_sites=False)
        self.assertFalse(результат)
        self.assertEqual(вызовы, [])

    # ---------- что требует сети ----------
    def test_program_says_what_still_needs_internet(self):
        """
        Арсенал не обещает лишнего: ответы на вопросы и погода - с сетью.

        В окне настроек это написано прямо, а в мозгах программа честно
        говорит «проверьте интернет», если Википедия недоступна.
        """
        окно = исходник("console_ui.py")
        self.assertIn("Без интернета офлайн-режим работает полностью", окно)
        мозг = исходник("brain.py")
        self.assertIn("проверьте интернет", мозг)


if __name__ == "__main__":
    unittest.main(verbosity=2)
