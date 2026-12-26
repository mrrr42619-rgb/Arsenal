# -*- coding: utf-8 -*-
"""
Проверка закрытия приложений по голосу.

Раньше закрытие искало только имя процесса (taskmgr.exe, wps.exe), поэтому
«закрой диспетчер задач» и «закрой WPS Office» не работали, хотя открытие
тех же программ работало. Теперь, если по процессу не нашлось, поиск идёт
по ЗАГОЛОВКАМ ОКОН - там написано то же, что человек произносит.

Проверяем без Windows: подменяем список окон и отправку «закрыть».

Запуск:  python тест/закрытие_окон.py
"""

import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer  # noqa: E402


ОКНА = [
    # (hwnd, pid, заголовок)
    (101, 1000, "Диспетчер задач"),
    (102, 1001, "WPS Office - документ1.docx"),
    (103, 1002, "Арсенал - рабочее пространство"),
    (104, 1003, "Безымянный — Блокнот"),
    (105, 1004, "Steam"),
    (106, 1005, ""),                      # окно без заголовка - не наше дело
]

ПРОЦЕССЫ = {
    1000: "Taskmgr.exe",
    1001: "wps.exe",
    1002: "pythonw.exe",
    1003: "notepad.exe",
    1004: "steam.exe",
    1005: "svchost.exe",
}


class ЗакрытиеОкон(unittest.TestCase):
    def setUp(self):
        self.закрытые = []
        self.старое = (indexer.IS_WINDOWS, indexer._перечислить_окна,
                       indexer._имя_процесса, indexer._послать_закрытие,
                       indexer._request_window, indexer._завершить_процесс,
                       indexer.psutil)
        indexer.IS_WINDOWS = True
        indexer._перечислить_окна = lambda: list(ОКНА)
        indexer._имя_процесса = lambda pid: ПРОЦЕССЫ.get(pid, "")

        def послать(hwnd, minimize=False):
            self.закрытые.append((hwnd, minimize))
            return True
        indexer._послать_закрытие = послать
        indexer._request_window = lambda query, minimize=False: False

    def tearDown(self):
        (indexer.IS_WINDOWS, indexer._перечислить_окна, indexer._имя_процесса,
         indexer._послать_закрытие, indexer._request_window,
         indexer._завершить_процесс, indexer.psutil) = self.старое

    def test_диспетчер_задач_закрывается(self):
        self.assertTrue(indexer.close_application("закрой диспетчер задач"))
        self.assertEqual(self.закрытые, [(101, False)])

    def test_wps_office_закрывается_по_заголовку(self):
        self.assertTrue(indexer.close_application("закрой wps office"))
        self.assertEqual(self.закрытые, [(102, False)],
                         "должно закрыться окно WPS, а не диспетчер задач")

    def test_блокнот_закрывается(self):
        self.assertTrue(indexer.close_application("закрой блокнот"))
        self.assertEqual(self.закрытые, [(104, False)])

    def test_своё_окно_не_закрывается(self):
        self.assertFalse(indexer.close_application("закрой арсенал"))
        self.assertEqual(self.закрытые, [])

    def test_служебный_процесс_не_закрывается(self):
        # svchost и окна без заголовка не участвуют в поиске
        self.assertFalse(indexer.close_application("закрой svchost"))
        self.assertEqual(self.закрытые, [])

    def test_неизвестное_название(self):
        self.assertFalse(indexer.close_application("закрой фотошоп"))
        self.assertEqual(self.закрытые, [])
        self.assertIn("Не вижу", indexer.window_message())

    def test_свернуть_работает_тем_же_путём(self):
        self.assertTrue(indexer.minimize_application("сверни wps office"))
        self.assertEqual(self.закрытые, [(102, True)])

    def test_поиск_сначала_по_процессу(self):
        вызвано = []

        def по_процессу(query, minimize=False):
            вызвано.append(query)
            return True
        indexer._request_window = по_процессу
        self.assertTrue(indexer.close_application("закрой steam"))
        self.assertEqual(вызвано, ["закрой steam"])
        self.assertEqual(self.закрытые, [], "точный путь сработал - окна не трогаем")

    def test_несколько_окон_одного_приложения(self):
        окна = [(201, 2000, "Steam"), (202, 2000, "Steam - Библиотека")]
        indexer._перечислить_окна = lambda: окна
        indexer._имя_процесса = lambda pid: "steam.exe"
        self.assertTrue(indexer.close_application("закрой steam"))
        self.assertEqual(len(self.закрытые), 1, "закрываем одно окно, а не всё подряд")

    # ---------- окно не принимает команду (запущено от администратора) ----------

    def _запретить_окну(self, завершать):
        self.завершённые = []

        def послать(hwnd, minimize=False):
            print("[Окно] (5, 'PostMessage', 'Отказано в доступе.')")
            return False

        def завершить(pid, ждать=2.0):
            self.завершённые.append(pid)
            return завершать
        indexer._послать_закрытие = послать
        indexer._завершить_процесс = завершить

    def test_окно_отказало_программа_закрывается(self):
        """Диспетчер задач: окно не приняло «закрыть» - закрываем программу."""
        self._запретить_окну(завершать=True)
        self.assertTrue(indexer.close_application("закрой диспетчер задач"))
        self.assertEqual(self.завершённые, [1000])

    def test_окно_и_программа_не_поддались(self):
        """Оба способа не вышли - честно объясняем про администратора."""
        self._запретить_окну(завершать=False)
        self.assertFalse(indexer.close_application("закрой диспетчер задач"))
        self.assertIn("администратор", indexer.window_message())

    def test_проводник_не_завершается(self):
        """Оболочку Windows не завершаем даже если окно не отвечает."""
        убитые = []

        class ФейкПроцесс:
            def __init__(self, pid):
                self.pid = pid

            def name(self):
                return "explorer.exe"

            def terminate(self):
                убитые.append(self.pid)

            def wait(self, timeout=None):
                return 0

            def kill(self):
                убитые.append(self.pid)

        indexer.psutil = types.SimpleNamespace(Process=ФейкПроцесс)
        indexer._перечислить_окна = lambda: [(301, 3000, "Проводник")]
        indexer._имя_процесса = lambda pid: "explorer.exe"
        indexer._послать_закрытие = lambda hwnd, minimize=False: False
        self.assertFalse(indexer.close_application("закрой проводник"))
        self.assertEqual(убитые, [], "оболочку Windows не завершаем")


if __name__ == "__main__":
    unittest.main(verbosity=2)
