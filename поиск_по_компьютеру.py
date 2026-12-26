# -*- coding: utf-8 -*-
"""
Проверка поиска программ по всему компьютеру.

Было две жалобы:
 1. приложение с английским названием не находится, хотя оно установлено;
 2. «закрой <название>» не срабатывает, если у окна чужой заголовок.

Теперь Арсенал при неудаче осматривает компьютер заново (ярлыки, меню Пуск,
установленные программы, лаунчеры) и сравнивает названия по написанию и по
русскому звучанию. При закрытии так же просматриваются запущенные программы.

Запуск:  python тест/поиск_по_компьютеру.py
"""

import io
import os
import sys
import types
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer  # noqa: E402


НАЙДЕНО_НА_КОМПЬЮТЕРЕ = {
    "Rockstar Games Launcher": {"target": r"C:\Program Files\Rockstar\Launcher.exe",
                                "kind": "file", "priority": 60},
    "Loader": {"target": r"C:\Tools\Loader\loader.exe",
               "kind": "file", "priority": 55},
    "MediaGet": {"target": r"C:\Program Files\MediaGet\mediaget.exe",
                 "kind": "file", "priority": 60},
    "Блокнот": {"target": r"C:\Windows\System32\notepad.exe",
                "kind": "file", "priority": 70},
    "Steam": {"target": r"C:\Steam\steam.exe", "kind": "file", "priority": 60},
}


class ПоискПоКомпьютеру(unittest.TestCase):
    def setUp(self):
        self.запуски = []
        self.сканирований = 0
        self.старое = (indexer._launch, indexer.apps_db, dict(indexer._скан_кэш),
                       indexer.psutil, indexer._завершить_процесс,
                       indexer.scan_start_menu, indexer.scan_uninstall_keys,
                       indexer.scan_start_apps, indexer.scan_app_paths,
                       indexer.scan_steam_games, indexer.scan_epic_games,
                       indexer.ПОДРОБНО)
        indexer._launch = self._запомнить_запуск
        indexer.apps_db = {}
        indexer._скан_кэш["база"] = {}
        indexer._скан_кэш["когда"] = 0.0
        indexer.ПОДРОБНО = False

        def источник():
            self.сканирований += 1
            return dict(НАЙДЕНО_НА_КОМПЬЮТЕРЕ)

        for имя in ("scan_start_menu", "scan_uninstall_keys", "scan_start_apps",
                    "scan_app_paths", "scan_steam_games", "scan_epic_games"):
            setattr(indexer, имя, источник)

    def tearDown(self):
        (indexer._launch, indexer.apps_db, кэш, indexer.psutil,
         indexer._завершить_процесс, indexer.scan_start_menu,
         indexer.scan_uninstall_keys, indexer.scan_start_apps,
         indexer.scan_app_paths, indexer.scan_steam_games,
         indexer.scan_epic_games, indexer.ПОДРОБНО) = self.старое
        indexer._скан_кэш.update(кэш)

    def _запомнить_запуск(self, entry):
        self.запуски.append(entry)
        return True

    # ---------- открытие ----------

    def test_английское_название_находится(self):
        self.assertTrue(indexer.открыть_по_свежему_скану("открой рокстар геймс лаунчер"))
        self.assertIn("Launcher.exe", self.запуски[0]["target"])

    def test_русское_звучание_латинского_названия(self):
        self.assertTrue(indexer.открыть_по_свежему_скану("открой медиа гет"))
        self.assertIn("mediaget", self.запуски[0]["target"].lower())

    def test_сканирование_один_раз_на_две_команды(self):
        indexer.открыть_по_свежему_скану("открой блокнот")
        было = self.сканирований
        indexer.открыть_по_свежему_скану("открой стим")
        self.assertEqual(self.сканирований, было,
                         "повторное сканирование ни к чему: база держится в памяти")

    def test_найденное_запоминается(self):
        indexer.открыть_по_свежему_скану("открой блокнот")
        self.assertIn("Блокнот", indexer.apps_db,
                      "находку надо запомнить, иначе каждый раз сканировать заново")

    def test_ничего_похожего(self):
        self.assertFalse(indexer.открыть_по_свежему_скану("открой квантовый ускоритель"))
        self.assertEqual(self.запуски, [])

    def test_команда_открой_осматривает_компьютер(self):
        """Полный путь: «открой …» - и, если база пуста, осмотр компьютера."""
        self.assertTrue(indexer.open_application("открой рокстар геймс лаунчер",
                                                 allow_sites=False))
        self.assertTrue(self.запуски)

    # ---------- закрытие ----------

    def _запущенное(self, имена):
        class ФейкПроцесс:
            def __init__(self, pid, имя):
                self.pid, self.имя = pid, имя

            def name(self):
                return self.имя

            def terminate(self):
                self.убит = True

            def wait(self, timeout=None):
                return 0

            def kill(self):
                pass

        процессы = [ФейкПроцесс(100 + номер, имя)
                    for номер, имя in enumerate(имена)]
        индекс = {пункт.pid: пункт for пункт in процессы}
        indexer.psutil = types.SimpleNamespace(
            Process=lambda pid: индекс[pid],
            process_iter=lambda поля: [types.SimpleNamespace(
                info={"pid": пункт.pid, "name": пункт.имя}) for пункт in процессы])
        return процессы

    def test_закрытие_по_запущенной_программе(self):
        """У окна чужой заголовок - программу всё равно находим и закрываем."""
        процессы = self._запущенное(["Loader.exe", "chrome.exe", "svchost.exe"])
        indexer._перечислить_окна = lambda: []
        indexer._request_window = lambda query, minimize=False: False
        self.assertTrue(indexer.close_application("закрой лоадер"))
        self.assertTrue(getattr(процессы[0], "убит", False))
        self.assertFalse(getattr(процессы[1], "убит", False))

    def test_служебные_не_трогаем(self):
        процессы = self._запущенное(["explorer.exe", "svchost.exe", "python.exe"])
        indexer._перечислить_окна = lambda: []
        indexer._request_window = lambda query, minimize=False: False
        self.assertFalse(indexer.close_application("закрой проводник"))
        self.assertFalse(any(getattr(пункт, "убит", False) for пункт in процессы))

    def test_слабого_совпадения_мало(self):
        self._запущенное(["Loader.exe"])
        indexer._перечислить_окна = lambda: []
        indexer._request_window = lambda query, minimize=False: False
        self.assertFalse(indexer.close_application("закрой квантовый ускоритель"))

    # ---------- тишина в журнале ----------

    def test_подробности_молчат(self):
        поток = io.StringIO()
        with redirect_stdout(поток):
            indexer._журнал("[Окно] служебная подробность")
        self.assertEqual(поток.getvalue(), "")

    def test_подробности_включаются_флагом(self):
        indexer.ПОДРОБНО = True
        поток = io.StringIO()
        with redirect_stdout(поток):
            indexer._журнал("[Окно] служебная подробность")
        self.assertIn("служебная подробность", поток.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
