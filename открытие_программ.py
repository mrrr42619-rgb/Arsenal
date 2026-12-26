# -*- coding: utf-8 -*-
"""
Проверка открытия программ: «Сделано, сэр.» теперь значит «открылось».

Была жалоба: просишь открыть блокнот - Арсенал отвечает «Сделано», а окно
не появляется. Причина: в Windows 11 notepad.exe в System32 - заглушка,
которая молча завершается, а запуск считался удачным просто потому, что
команда не выдала ошибку.

Теперь запуск проверяется по появлению процесса, и если способ не сработал,
пробуется следующий: оболочка, прямой запуск, проводник, start, магазинная
версия. Проверяем без Windows: подменяем запуск и список процессов.

Запуск:  python тест/открытие_программ.py
"""

import os
import sys
import types
import unittest
from contextlib import redirect_stdout
import io

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer  # noqa: E402


class ОткрытиеПрограмм(unittest.TestCase):
    def setUp(self):
        self.запуски = []
        # что «видит» проверка запуска: окно / процесс / процесс не заглушка
        self.окно = True
        self.процесс = True
        self.прожил = True
        self.открывается = True       # общий переключатель для простых проверок
        # сначала запоминаем настоящее, только потом подменяем - иначе
        # в «старое» попадёт уже подмена и она останется навсегда
        self.старое = {
            "Popen": indexer.subprocess.Popen,
            "окно": indexer._окно_появилось,
            "процесс": indexer._дождаться_процесса,
            "номер": indexer._номер_процесса,
            "прожил": indexer._прожил,
            "путь": indexer._путь_системной_программы,
            "база": indexer.apps_db,
            "окна": indexer.видимые_окна,
            "впереди": indexer._окно_впереди,
            "имя": indexer._имя_по_pid,
            "стартфайл": getattr(os, "startfile", None),
        }
        indexer.subprocess.Popen = self._запомнить
        indexer._окно_появилось = lambda признак, было, секунды=2.5: self.окно
        indexer._дождаться_процесса = lambda признак, было, секунды=3.0: self.процесс
        indexer._номер_процесса = lambda признак, было: 777 if self.процесс else None
        indexer._прожил = lambda pid, секунды=1.2: self.прожил
        self.впереди = False
        indexer._окно_впереди = lambda признак: self.впереди
        indexer._путь_системной_программы = lambda command: r"C:\Windows\System32\notepad.exe"
        indexer.apps_db = {}

    def tearDown(self):
        indexer.subprocess.Popen = self.старое["Popen"]
        indexer._окно_появилось = self.старое["окно"]
        indexer._дождаться_процесса = self.старое["процесс"]
        indexer._номер_процесса = self.старое["номер"]
        indexer._прожил = self.старое["прожил"]
        indexer._путь_системной_программы = self.старое["путь"]
        indexer.apps_db = self.старое["база"]
        indexer.видимые_окна = self.старое["окна"]
        indexer._имя_по_pid = self.старое["имя"]
        indexer._окно_впереди = self.старое["впереди"]
        if self.старое["стартфайл"] is not None:
            os.startfile = self.старое["стартфайл"]

    def _считать_открытым(self, да):
        self.окно = да
        self.процесс = да
        self.прожил = да
        self.открывается = да

    def _запомнить(self, команда, **прочее):
        self.запуски.append(команда if isinstance(команда, str) else list(команда))
        return types.SimpleNamespace(pid=1, wait=lambda timeout=None: 0)

    def test_блокнот_открывается_и_подтверждается(self):
        self._считать_открытым(True)
        self.assertTrue(indexer.open_builtin("блокнот"))
        self.assertTrue(self.запуски, "ни одной попытки запуска")

    def test_если_не_открылось_ответ_честный(self):
        """Ни один способ не дал окна - говорим правду, а не «Сделано»."""
        self._считать_открытым(False)
        поток = io.StringIO()
        with redirect_stdout(поток):
            получилось = indexer.open_builtin("блокнот")
        self.assertFalse(получилось)
        self.assertIn("Не удалось открыть", поток.getvalue())

    def test_пробуются_разные_способы(self):
        self._считать_открытым(False)
        with redirect_stdout(io.StringIO()):
            indexer.open_builtin("блокнот")
        способы = " ".join(str(запуск) for запуск in self.запуски)
        # Раньше здесь был способ «start» через shell=True - именно он и
        # открывал чёрное окно консоли. Теперь тот же шаг идёт тихо.
        self.assertNotIn('start ""', способы)
        self.assertTrue(any(isinstance(запуск, str) for запуск in self.запуски),
                        "должна быть попытка тихого запуска команды")
        self.assertIn("shell:AppsFolder", способы,
                      "магазинная версия - последний шанс для Блокнота Windows 11")

    def test_быстрое_открытие_различает_три_случая(self):
        self.assertIsNone(indexer.быстрое_открытие("открой стим"),
                          "обычная программа - пусть ищет обычный путь")
        self._считать_открытым(True)
        self.assertTrue(indexer.быстрое_открытие("открой блокнот"))
        self._считать_открытым(False)
        with redirect_stdout(io.StringIO()):
            self.assertFalse(indexer.быстрое_открытие("открой блокнот"))

    def test_поиск_по_базе_не_выполняется_для_блокнота(self):
        """Ответ известен сразу: перебор сотен ярлыков не нужен."""
        вызовов = []
        исходная = indexer.оценка_имени
        indexer.оценка_имени = lambda запрос, ключ: (вызовов.append(ключ), 0)[1]
        try:
            indexer.apps_db = {"стим": {"target": "c:/steam.exe", "kind": "file",
                                        "priority": 60}}
            итог = indexer.близкие_приложения("открой блокнот")
        finally:
            indexer.оценка_имени = исходная
        self.assertTrue(итог)
        self.assertEqual(итог[0]["key"], "блокнот")
        self.assertEqual(вызовов, [], "базу перебирать не должны")

    def test_магазинный_идентификатор_есть_у_основных(self):
        for имя in ("notepad", "calc", "mspaint"):
            self.assertIn(имя, indexer.МАГАЗИННЫЕ_ПРОГРАММЫ)

    def test_признак_процесса_для_проверки(self):
        for имя in ("notepad", "calc", "mspaint", "taskmgr"):
            self.assertIn(имя, indexer._ПРИЗНАКИ_ПРОЦЕССА)

    # ---------- главное: заглушка не должна считаться открытием ----------

    def test_заглушка_windows_не_считается_открытием(self):
        """
        notepad.exe из System32 в Windows 11 - пусковая заглушка: процесс
        на миг появляется и умирает, окна нет. Раньше это давало «Сделано»,
        а блокнот не открывался.
        """
        self.окно = False             # окна нет
        self.процесс = True           # пусковая заглушка на миг появилась
        self.прожил = False           # и сразу умерла
        поток = io.StringIO()
        with redirect_stdout(поток):
            получилось = indexer.open_builtin("блокнот")
        self.assertFalse(получилось, "заглушка - это не открытый блокнот")
        self.assertIn("Не удалось открыть", поток.getvalue())

    def test_процесс_который_живёт_считается_открытием(self):
        """Окна не видно, но процесс не заглушка - считаем, что открылось."""
        self.окно = False
        self.процесс = True
        self.прожил = True
        self.assertTrue(indexer.open_builtin("блокнот"))

    def test_окно_главный_признак(self):
        self.окно = True
        self.процесс = False
        self.прожил = False
        self.assertTrue(indexer.open_builtin("блокнот"),
                        "окно появилось - программа открыта")

    def test_блокнот_с_вкладками_тоже_успех(self):
        """
        Блокнот Windows 11 умеет вкладки: если он уже открыт, команда
        добавляет вкладку в старое окно. Нового окна нет, но программа
        на переднем плане - это открылось, а не сбой.
        """
        self.окно = False
        self.процесс = False
        self.прожил = False
        self.впереди = True
        self.assertTrue(indexer.open_builtin("блокнот"))

    def test_окно_ищется_по_заголовку(self):
        """Новое окно «... — Блокнот» = блокнот открылся."""
        indexer.видимые_окна = lambda: [(500, 42, "Безымянный — Блокнот")]
        indexer._имя_по_pid = lambda pid, кэш=None: "notepad.exe"
        indexer._окно_появилось = self.старое["окно"]
        self.assertTrue(indexer._окно_появилось("notepad", set(), секунды=0.4))
        self.assertFalse(indexer._окно_появилось("notepad", {500}, секунды=0.4),
                         "то же окно - это не новое окно")

    def test_чужое_окно_не_подходит(self):
        indexer.видимые_окна = lambda: [(501, 43, "Диспетчер задач")]
        indexer._имя_по_pid = lambda pid, кэш=None: "taskmgr.exe"
        indexer._окно_появилось = self.старое["окно"]
        self.assertFalse(indexer._окно_появилось("notepad", set(), секунды=0.4))

    # ---------- чёрные окна консоли (жалоба 23.08.2026) ----------

    def _временный_батник(self):
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".bat", delete=False) as файл:
            файл.write(b"@echo off\n")
            return файл.name

    def test_скрипт_узнаётся_по_расширению(self):
        self.assertTrue(indexer._это_скрипт(r"C:\progs\start.BAT"))
        self.assertTrue(indexer._это_скрипт(r"C:\progs\start.cmd"))
        self.assertTrue(indexer._это_скрипт(r"C:\progs\start.ps1"))
        self.assertFalse(indexer._это_скрипт(r"C:\progs\Telegram.exe"))
        self.assertFalse(indexer._это_скрипт(""))

    def test_батник_запускается_без_окна_консоли(self):
        """
        .bat раньше открывался как двойным щелчком - на весь экран
        появлялось чёрное окно cmd. Теперь его запускает wscript: он
        консоли не создаёт вообще, окна не будет ни при каких настройках.
        """
        путь = self._временный_батник()
        было_windows = indexer.IS_WINDOWS
        indexer.IS_WINDOWS = True          # ведём себя как на Windows
        try:
            self.assertTrue(indexer.запустить_скрипт_скрыто(путь))
        finally:
            indexer.IS_WINDOWS = было_windows
            os.unlink(путь)
        self.assertEqual(len(self.запуски), 1, "должна быть одна попытка запуска")
        команда = self.запуски[0]
        self.assertEqual(команда[0].lower(), "wscript.exe")
        self.assertIn("//B", [часть.upper() for часть in команда])
        скрипт = команда[-1]
        self.assertTrue(скрипт.lower().endswith(".vbs"))
        текст = io.open(скрипт, encoding="utf-16").read()
        self.assertIn("sh.Run", текст)
        self.assertIn(", 0, False", текст)
        self.assertIn(путь, текст)
        os.unlink(скрипт)

    def test_открыть_файл_для_батника_не_зовёт_оболочку(self):
        """os.startfile для .bat - это и есть чёрное окно, его быть не должно."""
        путь = self._временный_батник()
        было = getattr(os, "startfile", None)
        вызовы = []
        os.startfile = lambda цель: вызовы.append(цель)
        try:
            self.assertTrue(indexer.открыть_файл(путь))
        finally:
            if было is None:
                del os.startfile
            else:
                os.startfile = было
            os.unlink(путь)
        self.assertFalse(вызовы, "оболочка для .bat показывает чёрное окно")
        self.assertTrue(self.запуски)

    def test_ярлык_на_батник_запускается_скрыто(self):
        """Ярлык может вести на .bat - читаем цель и запускаем без окна."""
        записано = []
        старые = (indexer._параметры_ярлыка, indexer.запустить_скрипт_скрыто)
        indexer._параметры_ярлыка = lambda путь: (r"C:\progs\zapret.bat", "")
        indexer.запустить_скрипт_скрыто = lambda путь: (записано.append(путь)
                                                        or True)
        try:
            indexer._launch({"target": r"C:\Users\ivan\Desktop\zapret.lnk",
                             "kind": "file"})
        finally:
            (indexer._параметры_ярлыка,
             indexer.запустить_скрипт_скрыто) = старые
        self.assertEqual(записано, [r"C:\progs\zapret.bat"])
        self.assertFalse(self.запуски,
                         "ярлык на .bat не должен открываться через оболочку")

    def test_настоящая_программа_важнее_скрипта(self):
        """
        «Открой Telegram» должно открывать Telegram.exe, а не первый
        попавшийся .bat с похожим названием.
        """
        программа = {"target": r"C:\Program Files\Telegram\Telegram.exe",
                     "kind": "file", "priority": 50}
        скрипт = {"target": r"C:\Users\ivan\Desktop\TgWsProxy\start.bat",
                  "kind": "cmd", "priority": 99}
        self.assertGreater(indexer._вес_записи(программа),
                           indexer._вес_записи(скрипт))
        ярлык = {"target": r"C:\ProgramData\Microsoft\Windows\Start Menu\Telegram.lnk",
                 "kind": "file", "priority": 50}
        self.assertGreater(indexer._вес_записи(ярлык),
                           indexer._вес_записи(скрипт))


if __name__ == "__main__":
    unittest.main(verbosity=2)
