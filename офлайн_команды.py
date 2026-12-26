# -*- coding: utf-8 -*-
"""
Проверка офлайн-режима: слух точнее, открываем только то, что на ПК.

Здесь то, на что жаловался человек:
  * офлайн-распознавание слышало команды редко и неправильно;
  * «открой тим» открывало браузер вместо программы с компьютера.
"""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer
import listener


ПРОГРАММЫ = {
    "microsoft teams": {"target": "C:/Apps/teams.exe", "kind": "file",
                        "priority": 60},
    "блокнот": {"target": "C:/Apps/notepad.exe", "kind": "file",
                "priority": 60},
    "faceit": {"target": "C:/Apps/faceit.exe", "kind": "file", "priority": 60},
    "google chrome": {"target": "C:/Apps/chrome.exe", "kind": "file",
                      "priority": 60},
    "telegram": {"target": "C:/Apps/telegram.exe", "kind": "file",
                 "priority": 60},
    "яндекс музыка": {"target": "C:/Apps/music.exe", "kind": "file",
                      "priority": 60},
    # Латинские названия - те, что русская модель слышит с ошибками
    "mediajet": {"target": "C:/Apps/mediajet.exe", "kind": "file",
                 "priority": 60},
    "promoutil": {"target": "C:/Apps/promoutil.exe", "kind": "file",
                  "priority": 60},
}


class Tests(unittest.TestCase):
    def setUp(self):
        indexer.apps_db.clear()
        indexer.apps_db.update(ПРОГРАММЫ)
        indexer._squash_cache["count"] = -1
        indexer._compact_cache["count"] = -1
        indexer._звуковой_индекс["count"] = -1
        indexer._звук_результат.clear()

    # ---------- слух ----------
    def test_dictionary_contains_commands_and_apps(self):
        """
        У распознавания есть словарь: команды и названия программ.

        Без словаря Vosk путал команды, потому что выбирал любые слова
        русского языка.
        """
        слова = listener.словарь_распознавания()
        self.assertIn("арсенал", слова)
        self.assertIn("открой", слова)
        self.assertIn("блокнот", слова)

    def test_dictionary_updates_when_programs_appear(self):
        """Появилась новая программа - попадает в словарь без перезапуска."""
        listener._словарь_кэш["когда"] = 0.0
        indexer.apps_db["зум для работы"] = {"target": "C:/Apps/zoom.exe",
                                             "kind": "file", "priority": 60}
        self.assertIn("зум", listener.словарь_распознавания())

    def test_verb_detection_helps_choose_variant(self):
        """Глагол команды распознаётся в обоих вариантах записи."""
        self.assertTrue(listener._есть_глагол("арсенал открой тим"))
        self.assertTrue(listener._есть_глагол("закрой хром"))
        self.assertFalse(listener._есть_глагол("сегодня хорошая погода"))
        self.assertFalse(listener._есть_глагол(""))

    def test_command_score_prefers_real_command(self):
        команда = listener._оценка_фразы("арсенал открой блокнот")
        болтовня = listener._оценка_фразы("сегодня хорошая погода")
        self.assertGreater(команда, болтовня)

    def test_offline_recognizer_reports_missing_engine(self):
        """Нет vosk - не падаем, а честно говорим причину."""
        with patch.dict(sys.modules, {"vosk": None}):
            текст = listener._recognize_offline(object())
        self.assertEqual(текст, "")

    def test_vosk_logs_are_silenced(self):
        """
        Служебные LOG-строки Vosk не должны попадать в журнал.

        В журнале они выглядели как ромбики и пугали человека.
        """
        исходник = open(listener.__file__, encoding="utf-8").read()
        self.assertIn("SetLogLevel(-1)", исходник)

    # ---------- открытие только того, что на компьютере ----------
    def test_voice_sound_alias_finds_program(self):
        """«тим», «телеграмму», «фейсит» узнаются как установленные программы."""
        for фраза, ожидание in (("арсенал открой тим", "microsoft teams"),
                                ("арсенал открой телеграмму", "telegram"),
                                ("арсенал открой фейсит", "faceit"),
                                ("арсенал открой блокнот", "блокнот")):
            имя, схожесть = indexer.подсказать_приложение(фраза)
            self.assertEqual(имя, ожидание, фраза)
            self.assertGreaterEqual(схожесть, 60)

    def test_latin_app_names_are_spoken_in_russian(self):
        """
        Латинские названия слышатся по-русски: «медиаджет» -> MediaJet.

        Русская модель Vosk не умеет писать латиницей. Раньше из-за этого
        офлайн «не находил» установленные программы, хотя они есть.
        """
        indexer.apps_db.clear()
        indexer.apps_db.update({
            "mediajet": {"target": "C:/Apps/mediajet.exe", "kind": "file",
                         "priority": 70},
            "promoutil": {"target": "C:/Apps/promoutil.exe", "kind": "file",
                          "priority": 70},
        })
        indexer._squash_cache["count"] = -1
        indexer._compact_cache["count"] = -1
        self.assertEqual(indexer.исправить_названия("открой медиаджет"),
                         "открой mediajet")
        self.assertEqual(indexer.исправить_названия("открой промоутил"),
                         "открой promoutil")

    def test_split_name_is_glued_back(self):
        """«медиа джет» — это тоже MediaJet: склеиваем слова обратно."""
        indexer.apps_db.clear()
        indexer.apps_db.update({
            "mediajet": {"target": "C:/Apps/mediajet.exe", "kind": "file",
                         "priority": 70},
        })
        indexer._squash_cache["count"] = -1
        indexer._compact_cache["count"] = -1
        self.assertEqual(indexer.исправить_названия("арсенал открой медиа джет"),
                         "арсенал открой mediajet")

    def test_grammar_has_phrases_for_installed_apps(self):
        """
        Словарь распознавания содержит названия программ по-русски.

        Это то, чего не хватало: Vosk узнавал команду, но не название.
        """
        indexer.apps_db.clear()
        indexer.apps_db.update({
            "mediajet": {"target": "C:/Apps/mediajet.exe", "kind": "file",
                         "priority": 70},
        })
        фразы = indexer.фразы_для_словаря()
        self.assertTrue(any("медиаджет" in ф for ф in фразы), фразы[:5])
        self.assertTrue(any(ф.startswith("открой ") for ф in фразы))

    def test_english_model_names_the_program(self):
        """
        Две модели: русская слышит команду, английская - название.

        Русская модель не может написать «MediaJet»: она слышит «мине
        держит». Английская слышит правильно. Поэтому Арсенал слушает
        обеими и склеивает: глагол из русской, название из английской.
        """
        итог = listener._собрать_фразу("арсенал открой мине держит",
                                       "открой", "open mediajet")
        self.assertEqual(итог, "открой mediajet")
        имя, схожесть = indexer.подсказать_приложение(итог)
        self.assertEqual(имя, "mediajet")

    def test_english_model_used_without_verb(self):
        """Название узнано, глагола не слышно - считаем, что просят открыть."""
        итог = listener._собрать_фразу("", "", "mediajet")
        self.assertEqual(итог, "открой mediajet")

    def test_russian_result_wins_when_it_is_better(self):
        """Если русская модель узнала программу лучше, её и оставляем."""
        итог = listener._собрать_фразу("открой блокнот", "открой блокнот", "")
        self.assertIn("блокнот", итог)

    def test_two_models_are_used(self):
        """В коде действительно две модели, а не одна."""
        исходник = open(listener.__file__, encoding="utf-8").read()
        self.assertIn("def _загрузить_модель_англ", исходник)
        self.assertIn("model-en", исходник)
        self.assertIn("def словарь_распознавания_англ", исходник)
        self.assertIn("def названия_латиницей",
                      open(indexer.__file__, encoding="utf-8").read())

    def test_unknown_thing_is_not_a_program(self):
        имя, схожесть = indexer.подсказать_приложение("арсенал открой украины")
        self.assertIsNone(имя)

    # ---------- русское звучание названий (сборка pron-39) ----------
    def _база(self, программы):
        indexer.apps_db.clear()
        indexer.apps_db.update({
            имя: {"target": "C:/Apps/" + имя + ".exe", "kind": "file",
                  "priority": 70} for имя in программы})
        indexer._squash_cache["count"] = -1
        indexer._compact_cache["count"] = -1
        indexer._звуковой_индекс["count"] = -1
        indexer._звук_результат.clear()

    def test_pronunciation_variants_are_generated(self):
        """
        Для латинского названия сразу готово несколько русских звучаний.

        Человек может сказать «медиа джет», «медиаджет», «гугл хром»,
        «просто хром» - программа обязана узнать любое из них.
        """
        варианты = indexer.варианты_произношения("mediajet")
        self.assertIn("медиаджет", варианты)
        хром = indexer.варианты_произношения("google chrome")
        self.assertIn("гугл хром", хром)
        self.assertIn("хром", хром)
        self.assertIn("скайп", indexer.варианты_произношения("skype"))
        плеер = indexer.варианты_произношения("windows media player legacy")
        self.assertIn("виндовс медиа плеер легаси", плеер)

    def test_any_russian_spelling_finds_the_program(self):
        """Любое произношение находит нужную программу, а не соседнюю."""
        self._база(["mediajet", "rockstar games launcher",
                    "windows media player legacy", "minecraft"])
        случаи = [
            ("открой медиа джет", "mediajet"),
            ("открой медиаджет", "mediajet"),
            ("открой мидиа джет", "mediajet"),
            ("открой рокстар геймс лаунчер", "rockstar games launcher"),
            ("открой виндовс медиа плеер легейси",
             "windows media player legacy"),
        ]
        for фраза, ждём in случаи:
            имя, схожесть = indexer.подсказать_приложение(фраза, порог=60)
            self.assertEqual(имя, ждём, фраза)
            self.assertGreaterEqual(схожесть, 72)

    def test_extra_words_do_not_break_search(self):
        """Лишние слова во фразе не мешают: название всё равно узнаётся."""
        self._база(["windows media player legacy", "mediajet"])
        имя, схожесть = indexer.подсказать_приложение(
            "арсенал открой пожалуйста windows player", порог=60)
        self.assertEqual(имя, "windows media player legacy")
        self.assertGreaterEqual(схожесть, 72)

    def test_short_piece_does_not_grab_a_long_name(self):
        """Короткий обрывок слуха не должен открывать чужую программу."""
        self._база(["minecraft", "mediajet"])
        имя, _ = indexer.подсказать_приложение("мине держит", порог=72)
        self.assertIsNone(имя)

    def test_verb_stays_when_names_are_fixed(self):
        """Исправление названия не съедает глагол команды."""
        self._база(["mediajet"])
        self.assertEqual(indexer.исправить_названия("открой медиа джет"),
                         "открой mediajet")

    def test_player_word_opens_the_program_not_video(self):
        """
        «открой windows media player legacy» - это программа, а не видео.

        Раньше слово «player» перехватывало команду, и Арсенал отвечал
        «Не нашёл видео в браузере».
        """
        self._база(["windows media player legacy"])
        import main
        self.assertFalse(main._handle_media_or_music(
            "открой windows media player legacy"))
        self.assertTrue(main._просит_открыть_программу(
            "открой windows media player legacy"))
        # Просто «включи видео» по-прежнему про видео.
        self.assertFalse(main._просит_открыть_программу("включи видео"))

    # ---------- полное сканирование и любой ПК (сборка scan-40) ----------
    def test_full_scan_runs_at_every_startup(self):
        """
        При запуске Арсенал всегда сканирует компьютер целиком.

        Кэш нужен только для того, чтобы программы открывались сразу. Если
        положиться на кэш, поставленная вчера игра не открывается голосом.
        """
        import threading
        import time as _time
        вызвано = []
        готово = threading.Event()

        def мок_скана(deep=True):
            вызвано.append(deep)
            готово.set()
            return {"новая игра": {"target": "C:/Games/new.exe",
                                   "kind": "file", "priority": 60}}

        with patch.object(indexer, "_build_index", мок_скана), \
                patch.object(indexer, "_save_cache", lambda db: None), \
                patch.object(indexer, "_load_cache",
                             lambda: {"version": 4, "created": _time.time(),
                                      "apps": dict(ПРОГРАММЫ)}):
            индекс_до = len(indexer._звуковой_индекс["items"])
            indexer.scan_drives_background()
            готово.wait(5)
            _time.sleep(0.2)
        self.assertEqual(вызвано, [True])
        self.assertIn("новая игра", indexer.apps_db)
        indexer._звуковой_индекс["count"] = -1
        indexer._звук_результат.clear()
        self.assertIsNotNone(индекс_до)

    def test_cache_from_another_computer_is_ignored(self):
        """
        База, собранная на другом ПК, не используется - сканируем заново.

        Папку Арсенала легко перенести на другой компьютер, а база там будет
        врать: на новом ПК другие программы.
        """
        import json
        import tempfile
        import time as _time
        папка = tempfile.mkdtemp()
        путь = os.path.join(папка, "apps_index.json")
        исходный = indexer.INDEX_FILE
        indexer.INDEX_FILE = путь
        try:
            with open(путь, "w", encoding="utf-8") as f:
                json.dump({"version": indexer.INDEX_VERSION,
                           "created": _time.time(),
                           "machine": "СОВСЕМ-ДРУГОЙ-ПК|C:\\",
                           "apps": {"чужая программа": {
                               "target": "C:/x.exe", "kind": "file",
                               "priority": 50}}}, f, ensure_ascii=False)
            self.assertIsNone(indexer._load_cache())
            indexer._save_cache({"моя программа": {
                "target": "C:/y.exe", "kind": "file", "priority": 50}})
            свой = indexer._load_cache()
            self.assertIsNotNone(свой)
            self.assertIn("моя программа", свой["apps"])
        finally:
            indexer.INDEX_FILE = исходный

    def test_every_program_gets_its_own_pronunciation(self):
        """Варианты звучания строятся для ВСЕХ программ, а не для избранных."""
        программы = ["mediajet", "some game 2024", "портативная утилита",
                     "rockstar games launcher", "утилита обновления"]
        self._база(программы)
        индекс = indexer._построить_звуковой_индекс(dict(indexer.apps_db))
        ключи = {запись[1] for запись in индекс["items"]}
        for имя in программы:
            self.assertIn(имя, ключи, имя)

    def test_dictionary_prefers_latin_names(self):
        """
        В словарь слуха латинские названия попадают первыми.

        Именно их русская модель не может написать сама, а русские названия
        она и так знает.
        """
        индексер_база = {
            "простая программа": {"target": "C:/a.exe", "kind": "file",
                                  "priority": 99},
            "zebra utility": {"target": "C:/z.exe", "kind": "file",
                              "priority": 10},
        }
        indexer.apps_db.clear()
        indexer.apps_db.update(индексер_база)
        indexer._squash_cache["count"] = -1
        indexer._compact_cache["count"] = -1
        фразы = indexer.фразы_для_словаря(предел=40, программ=1)
        self.assertTrue(any("зебра" in фраза or "zebra" in фраза
                            for фраза in фразы), фразы)

    def test_misheard_name_still_finds_its_program(self):
        """
        Неверно расслышанные гласные не мешают: «фэй сэд» -> FACEIT.

        Сравниваются согласные: слух путает гласные, а согласные слышит верно.
        """
        self._база(["faceit", "event viewer", "get help"])
        имя, схожесть = indexer.подсказать_приложение("открой фэй сэд", порог=60)
        self.assertEqual(имя, "faceit")
        self.assertGreaterEqual(схожесть, 72)
        имя, _ = indexer.подсказать_приложение("открой эн видео эп", порог=60)
        self.assertEqual(имя, "event viewer")

    def test_short_words_do_not_steal_a_long_name(self):
        """Часть длинного названия не перетягивает чужие команды."""
        self._база(["nvidia control panel", "event viewer"])
        имя, _ = indexer.подсказать_приложение("открой эн видео эп", порог=60)
        self.assertEqual(имя, "event viewer")

    def test_open_application_can_refuse_sites(self):
        """
        Для голосовой команды «открой ...» браузер запрещён.

        Раньше «открой тим» открывало браузер: программа не нашлась, и
        срабатывал поиск сайтов. Человек просил программу - получал браузер.
        """
        вызовы = []
        with patch.object(indexer, "open_site",
                          side_effect=lambda цель: вызовы.append(цель) or True):
            результат = indexer.open_application("абракадабра",
                                                 allow_sites=False)
        self.assertFalse(результат)
        self.assertEqual(вызовы, [])

    def test_open_application_allows_site_when_asked(self):
        with patch.object(indexer, "open_site", return_value=True) as сайт:
            результат = indexer.open_application("абракадабра", allow_sites=True)
        self.assertTrue(результат)
        self.assertEqual(сайт.call_count, 1)

    def test_main_does_not_open_browser_for_open_command(self):
        """В main.py голосовое «открой» не уходит в браузер."""
        исходник = open(os.path.join(os.path.dirname(indexer.__file__),
                                     "main.py"), encoding="utf-8").read()
        self.assertIn("allow_sites=про_сайт", исходник)
        self.assertIn("про_сайт = bool(", исходник)


if __name__ == "__main__":
    unittest.main(verbosity=2)
