# -*- coding: utf-8 -*-
"""
Проверка запуска системных программ Windows.

Была ошибка: «открой блокнот» отвечало «Сделано, сэр», а блокнот не
появлялся. Команда уходила в оболочку строкой «start notepad», а такой
запуск у программ-псевдонимов (Блокнот, Калькулятор, Paint в Windows 11)
молча ничего не делает.

Теперь сначала ищется настоящий exe, и только потом пробуется оболочка.
Проверяем без Windows: подменяем папку Windows и сам запуск.

Запуск:  python тест/системные_программы.py
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer  # noqa: E402


class СистемныеПрограммы(unittest.TestCase):
    def setUp(self):
        # Похожая на Windows папка: в ней есть блокнот, калькулятор и paint.
        self.ветка = tempfile.mkdtemp()
        system32 = os.path.join(self.ветка, "system32")
        os.makedirs(system32)
        for имя in ("notepad.exe", "calc.exe", "mspaint.exe", "taskmgr.exe"):
            open(os.path.join(system32, имя), "wb").close()
        self.старое_окружение = dict(os.environ)
        os.environ["windir"] = self.ветка
        os.environ.pop("LOCALAPPDATA", None)
        self.запуски = []
        self.старое_launch = indexer._запустить_наверняка
        self.старое_запуск = indexer._launch
        indexer._запустить_наверняка = self._запомнить
        indexer._launch = self._запомнить

    def tearDown(self):
        indexer._запустить_наверняка = self.старое_launch
        indexer._launch = self.старое_запуск
        os.environ.clear()
        os.environ.update(self.старое_окружение)

    def _запомнить(self, команда, путь="", подпись=""):
        """Годится и для _запустить_наверняка, и для _launch(entry)."""
        if isinstance(команда, dict):
            self.запуски.append(dict(команда))
            return True
        self.запуски.append({"target": путь or команда, "kind": "file",
                             "команда": команда})
        return True

    def test_блокнот_запускается_настоящим_путём(self):
        self.assertTrue(indexer.open_builtin("блокнот"))
        self.assertTrue(self.запуски, "запуск не вызван")
        цель = self.запуски[0]["target"].lower()
        self.assertIn("notepad.exe", цель)
        self.assertNotIn("start ", цель, "оболочка - только запасной способ")
        self.assertTrue(os.path.isfile(self.запуски[0]["target"]))

    def test_калькулятор_и_paint(self):
        for слово, exe in (("калькулятор", "calc.exe"), ("paint", "mspaint.exe")):
            self.запуски.clear()
            self.assertTrue(indexer.open_builtin(слово), слово)
            self.assertIn(exe, self.запуски[0]["target"].lower(), слово)

    def test_диспетчер_задач(self):
        self.assertTrue(indexer.open_builtin("диспетчер задач"))
        self.assertIn("taskmgr", self.запуски[0]["target"].lower())

    def test_форма_слова_корзина(self):
        """«открой корзину» - та же корзина, что и «корзина»."""
        self.запуски.clear()
        self.assertTrue(indexer.open_builtin("корзину"))
        self.assertEqual(self.запуски[0]["target"], "shell:RecycleBinFolder")

    def test_форма_слова_блокнот(self):
        for слово in ("блокнота", "блокноте", "Блокнот"):
            self.запуски.clear()
            self.assertTrue(indexer.open_builtin(слово), слово)
            self.assertIn("notepad", self.запуски[0]["target"].lower(), слово)

    def test_неизвестное_название_не_запускает_ничего(self):
        self.assertFalse(indexer.open_builtin("фотошоп"))
        self.assertEqual(self.запуски, [])

    def test_оболочка_как_запасной_способ(self):
        """Если настоящего exe нет, пробуем оболочку - и это видно в журнале."""
        for имя in os.listdir(os.path.join(self.ветка, "system32")):
            if имя.startswith("notepad"):
                os.remove(os.path.join(self.ветка, "system32", имя))
        настоящее = indexer._путь_системной_программы
        indexer._путь_системной_программы = lambda command: ""
        try:
            self.assertTrue(indexer.open_builtin("блокнот"))
            self.assertEqual(self.запуски[0].get("команда"), "notepad",
                             "без файла программы запускаем по имени")
            self.assertEqual(self.запуски[0]["target"], "notepad")
        finally:
            indexer._путь_системной_программы = настоящее

    def test_команда_открой_идёт_системным_путём(self):
        """«открой блокнот» целиком - тем же надёжным путём."""
        self.запуски.clear()
        indexer.open_application("открой блокнот", allow_sites=False)
        self.assertTrue(self.запуски, "ничего не запущено")
        self.assertIn("notepad", self.запуски[0]["target"].lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
