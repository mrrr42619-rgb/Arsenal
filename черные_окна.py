# -*- coding: utf-8 -*-
"""
Проверка: при запуске программ НЕ появляется чёрное окно консоли.

Была жалоба (23.08.2026): говоришь «открой Telegram» - Арсенал отвечает
«Сделано, сэр.», а поверх окон вылезает чёрное окно cmd.

Причина не в самом Telegram: окно cmd.exe / conhost создавал любой запуск
через оболочку, cmd /c или Popen с shell=True. а в Windows 11 с «Терминалом
Windows» по умолчанию даже CREATE_NO_WINDOW не помогает - терминал всё равно
показывает вкладку.

Поэтому запуск переведён на wscript.exe: он консоли не создаёт вообще, а
WScript.Shell.Run с окном 0 прячет и окно самой программы. Тест проверяет,
что ни один путь запуска не возвращает нас к консоли.

Запуск:  python тест/черные_окна.py
"""

import io
import os
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer  # noqa: E402
import skills     # noqa: E402

КОРЕНЬ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ЧерныеОкна(unittest.TestCase):
    def setUp(self):
        self.запуски = []
        self.было_windows = indexer.IS_WINDOWS
        self.было_skills_windows = skills.IS_WINDOWS
        self.старые = {
            "Popen": indexer.subprocess.Popen,
            "check": indexer._check_start,
            "ярлык": indexer._параметры_ярлыка,
            "файл": os.path.isfile,
            "окно": indexer._окно_появилось,
            "процессы": indexer._номера_процессов,
        }
        indexer.subprocess.Popen = self._запомнить
        indexer._check_start = lambda *а, **к: None
        # в песочнице мы не на Windows: включаем «windows-поведение» вручную
        indexer.IS_WINDOWS = True

    def tearDown(self):
        indexer.subprocess.Popen = self.старые["Popen"]
        indexer._check_start = self.старые["check"]
        indexer._параметры_ярлыка = self.старые["ярлык"]
        indexer._окно_появилось = self.старые["окно"]
        indexer._номера_процессов = self.старые["процессы"]
        os.path.isfile = self.старые["файл"]
        indexer.IS_WINDOWS = self.было_windows
        skills.IS_WINDOWS = self.было_skills_windows

    def _запомнить(self, команда, **параметры):
        """Вместо настоящего запуска - запоминаем, что и как запускали."""
        самодельный = type("Процесс", (), {
            "wait": lambda self, timeout=None: None,
            "pid": 4242,
        })()
        self.запуски.append((команда, параметры))
        return самодельный

    @staticmethod
    def _прочитать(путь):
        with io.open(путь, encoding="utf-16") as поток:
            return поток.read()

    def _временный_батник(self, имя="arsenal_quiet_test"):
        путь = os.path.join(tempfile.gettempdir(), имя + ".bat")
        with io.open(путь, "w", encoding="cp866", newline="\r\n") as поток:
            поток.write("@echo off\r\necho test\r\n")
        return путь

    # ------------------------------------------------ сам запуск скриптов

    def test_батник_идёт_через_wscript_а_не_cmd(self):
        путь = self._временный_батник()
        try:
            self.assertTrue(indexer.запустить_скрипт_скрыто(путь))
        finally:
            os.unlink(путь)
        команда, параметры = self.запуски[0]
        self.assertEqual(команда[0].lower(), "wscript.exe")
        self.assertNotIn("cmd.exe", [часть.lower() for часть in команда])
        self.assertNotEqual(параметры.get("shell"), True,
                            "shell=True - это и есть окно консоли")
        скрипт = команда[-1]
        self.assertTrue(скрипт.lower().endswith(".vbs"))
        текст = self._прочитать(скрипт)
        os.unlink(скрипт)
        self.assertIn("sh.Run", текст)
        self.assertIn(", 0, False", текст)      # окно 0 = скрыто
        self.assertIn(путь, текст)              # запускается именно наш файл
        self.assertIn("DeleteFile", текст)      # и скрипт убирает себя сам

    def test_пробел_в_пути_не_ломает_запуск(self):
        """«C:\\Program Files\\Моя программа\\start.bat» должен запуститься."""
        путь = self._временный_батник("arsenal quiet пробел")
        try:
            self.assertTrue(indexer.запустить_скрипт_скрыто(путь))
        finally:
            os.unlink(путь)
        скрипт = self.запуски[0][0][-1]
        текст = self._прочитать(скрипт)
        os.unlink(скрипт)
        self.assertIn('"' + путь + '"', текст,
                      "путь с пробелом обязан быть в кавычках")

    def test_powershell_запускается_скрыто(self):
        путь = os.path.join(tempfile.gettempdir(), "arsenal_test.ps1")
        with io.open(путь, "w", encoding="utf-8") as поток:
            поток.write("Write-Output test\n")
        try:
            self.assertTrue(indexer.запустить_скрипт_скрыто(путь))
        finally:
            os.unlink(путь)
        скрипт = self.запуски[0][0][-1]
        текст = self._прочитать(скрипт)
        os.unlink(скрипт)
        self.assertIn("WindowStyle Hidden", текст)
        self.assertIn(путь, текст)

    def test_пустая_команда_не_запускается(self):
        self.assertFalse(indexer.запустить_тихо(""))
        self.assertFalse(indexer.запустить_тихо("   "))
        self.assertFalse(self.запуски)

    # ------------------------------------------------ ярлыки и программы

    def test_ярлык_на_программу_запускает_саму_программу(self):
        """
        Ярлык Telegram ведёт на Telegram.exe - запускаем exe напрямую.
        Ни оболочки, ни explorer.exe: они и открывали окно консоли.
        """
        exe = r"C:\Program Files\Telegram Desktop\Telegram.exe"
        indexer._параметры_ярлыка = lambda путь: (exe, "")
        os.path.isfile = lambda путь: путь == exe
        оболочка = []
        было_startfile = getattr(os, "startfile", None)
        os.startfile = lambda цель: оболочка.append(цель)
        try:
            self.assertTrue(indexer._launch({
                "target": r"C:\ProgramData\Microsoft\Windows\Start Menu"
                          r"\Programs\Telegram.lnk",
                "kind": "file"}))
        finally:
            if было_startfile is None:
                del os.startfile
            else:
                os.startfile = было_startfile
        self.assertFalse(оболочка, "ярлык не должен идти через оболочку")
        команда = self.запуски[0][0]
        self.assertEqual(команда, [exe])

    def test_аргументы_ярлыка_не_теряются(self):
        exe = r"C:\Games\Steam\steam.exe"
        indexer._параметры_ярлыка = lambda путь: (exe, '-login "Мой вход"')
        os.path.isfile = lambda путь: путь == exe
        self.assertTrue(indexer._launch({"target": r"C:\Users\ivan\Desktop\Steam.lnk",
                                         "kind": "file"}))
        команда = self.запуски[0][0]
        self.assertEqual(команда[0], exe)
        self.assertIn("-login", команда)
        self.assertIn("Мой вход", команда)

    def test_ярлык_на_батник_не_открывает_окно(self):
        записано = []
        indexer._параметры_ярлыка = lambda путь: (r"C:\progs\zapret.bat", "")
        indexer.запустить_скрипт_скрыто = lambda путь: (записано.append(путь)
                                                        or True)
        try:
            self.assertTrue(indexer._launch({
                "target": r"C:\Users\ivan\Desktop\zapret.lnk", "kind": "file"}))
        finally:
            del indexer.запустить_скрипт_скрыто
        self.assertEqual(записано, [r"C:\progs\zapret.bat"])

    def test_системные_программы_без_shell(self):
        """Кнопка «тихий запуск» в _запустить_наверняка не должна включать shell."""
        indexer._номера_процессов = lambda признак: set()
        indexer._окно_появилось = lambda признак, было, секунды=1.5: True
        indexer._путь_системной_программы = lambda имя: ""
        indexer._запустить_наверняка("notepad", "")
        self.assertTrue(self.запуски, "ни одна попытка запуска не сделана")
        for команда, параметры in self.запуски:
            self.assertNotEqual(параметры.get("shell"), True,
                                "shell=True показывает окно консоли")

    # ------------------------------------------------ питание компьютера

    def test_выключение_без_shell(self):
        записано = []
        было_popen = skills.subprocess.Popen
        skills.subprocess.Popen = lambda команда, **параметры: (
            записано.append((команда, параметры))
            or type("Процесс", (), {})())
        skills.IS_WINDOWS = True
        try:
            self.assertTrue(skills.manage_power("shutdown"))
            self.assertTrue(skills.manage_power("lock"))
        finally:
            skills.subprocess.Popen = было_popen
        for команда, параметры in записано:
            self.assertIsInstance(команда, list, "команда должна быть списком")
            self.assertNotEqual(параметры.get("shell"), True)
        self.assertEqual(записано[0][0], ["shutdown", "/s", "/t", "3"])

    # ------------------------------------------------ своя консоль Арсенала

    def test_своя_консоль_прячется(self):
        """
        Запуск из Арсенал.bat (python.exe) оставлял свою консоль на весь
        сеанс - она и выглядела как «Арсенал открыл чёрную командную строку».
        """
        self.было_консоль = indexer.ctypes
        показать = []
        indexer.ctypes = types.SimpleNamespace(
            windll=types.SimpleNamespace(
                kernel32=types.SimpleNamespace(GetConsoleWindow=lambda: 55),
                user32=types.SimpleNamespace(
                    ShowWindow=lambda hwnd, режим: показать.append((hwnd, режим)))))
        было_windows = indexer.IS_WINDOWS
        indexer.IS_WINDOWS = True
        try:
            self.assertTrue(indexer.спрятать_свою_консоль("cmd.exe"))
        finally:
            indexer.IS_WINDOWS = было_windows
            indexer.ctypes = self.было_консоль
        self.assertEqual(показать, [(55, 0)], "окно должно уйти в SW_HIDE")

    def test_консоль_pycharm_не_прячем(self):
        """В консоли PyCharm печатается отладка - её трогать нельзя."""
        показать = []
        было_ctypes = indexer.ctypes
        indexer.ctypes = types.SimpleNamespace(
            windll=types.SimpleNamespace(
                kernel32=types.SimpleNamespace(GetConsoleWindow=lambda: 55),
                user32=types.SimpleNamespace(
                    ShowWindow=lambda hwnd, режим: показать.append((hwnd, режим)))))
        было_windows = indexer.IS_WINDOWS
        indexer.IS_WINDOWS = True
        try:
            self.assertFalse(indexer.спрятать_свою_консоль("pycharm64.exe"))
        finally:
            indexer.IS_WINDOWS = было_windows
            indexer.ctypes = было_ctypes
        self.assertFalse(показать, "консоль среды разработки прятать нельзя")

    def test_запуск_через_pythonw_нечего_прятать(self):
        """Ярлык запускает pythonw.exe - консоли нет, и трогать нечего."""
        было_ctypes = indexer.ctypes
        indexer.ctypes = types.SimpleNamespace(
            windll=types.SimpleNamespace(
                kernel32=types.SimpleNamespace(GetConsoleWindow=lambda: 0)))
        было_windows = indexer.IS_WINDOWS
        indexer.IS_WINDOWS = True
        try:
            self.assertFalse(indexer.спрятать_свою_консоль("explorer.exe"))
        finally:
            indexer.IS_WINDOWS = было_windows
            indexer.ctypes = было_ctypes

    # ------------------------------------------------ разбор «чья консоль»

    def test_разбор_консоли_называет_виновника(self):
        """
        ЧЬЯ_КОНСОЛЬ.py должен объяснять причину, а не просто перечислять окна.
        """
        import importlib.util
        путь = os.path.join(КОРЕНЬ, "ЧЬЯ_КОНСОЛЬ.py")
        self.assertTrue(os.path.isfile(путь), "нет файла ЧЬЯ_КОНСОЛЬ.py")
        описание = importlib.util.spec_from_file_location("чья_консоль", путь)
        модуль = importlib.util.module_from_spec(описание)
        описание.loader.exec_module(модуль)

        батник = {"имя": "cmd.exe", "родитель": "python.exe",
                  "команда": 'cmd.exe /c "C:\\progs\\start.bat"'}
        self.assertIn("wscript", модуль._вывод(батник))

        своя = {"имя": "python.exe", "родитель": "explorer.exe", "команда": ""}
        self.assertIn("своя консоль", модуль._вывод(своя).lower())

        остаток = {"имя": "cmd.exe", "родитель": "завершён", "команда": ""}
        self.assertIn("закрыть", модуль._вывод(остаток).lower())

    # ------------------------------------------------ страховка по исходнику

    def test_в_коде_нет_запуска_через_консоль(self):
        """
        Оболочка Windows с shell=True и cmd.exe /c - главные виновники
        чёрного окна. В коде остаётся ровно одно место с shell=True:
        ветка для не-Windows (Linux/macOS), где консоль не всплывает.
        """
        for имя in ("indexer.py", "skills.py"):
            with io.open(os.path.join(КОРЕНЬ, имя), encoding="utf-8") as поток:
                строки = [с.strip() for с in поток
                          if "shell=True" in с and not с.strip().startswith("#")]
            предел = 1 if имя == "indexer.py" else 0
            self.assertLessEqual(len(строки), предел,
                                 "shell=True снова вернулся в " + имя)
        with io.open(os.path.join(КОРЕНЬ, "indexer.py"), encoding="utf-8") as поток:
            весь = поток.read()
        # `start ""` через shell - тот же самый cmd в консоли
        self.assertNotIn('\'start "" {}\'.format', весь)
        self.assertNotIn('"start", lambda', весь)


if __name__ == "__main__":
    unittest.main(verbosity=2)
