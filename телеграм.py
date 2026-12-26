# -*- coding: utf-8 -*-
"""
Проверка: «телеграмм» открывает Telegram - как ни назови.

Просили: «сделай так, чтобы телеграм и телеграм десктоп открывались при
команде телеграмм». Причина прежних промахов - поиск шёл по ПОДПИСИ ярлыка,
а у людей программа называется и «Telegram», и «Telegram Desktop», и
«Telegram Portable», рядом лежит прокси-скрипт с тем же словом, а в базе
есть ещё и сайт «Telegram Web».

Теперь известные программы ищутся по своему настоящему файлу, а все формы
слова сведены в синонимы. Проверяем на настоящей базе ярлыков Windows
(подставной, но собранной как на живом компьютере).

Запуск:  python тест/телеграм.py
"""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import indexer  # noqa: E402

ПУТЬ_ЯРЛЫКА = (r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs"
               r"\Telegram Desktop.lnk")
ПУТЬ_ПРОГРАММЫ = r"C:\Users\ivan0\AppData\Roaming\Telegram Desktop\Telegram.exe"

# База как на живом компьютере: ярлык из меню Пуск, сама программа, сайт
# «Telegram Web», прокси-скрипт с тем же словом и посторонняя программа.
БАЗА = {
    "telegram desktop": {"target": ПУТЬ_ЯРЛЫКА, "kind": "file", "priority": 50},
    "telegram": {"target": ПУТЬ_ПРОГРАММЫ, "kind": "file", "priority": 50},
    "telegram web": {"target": "https://web.telegram.org", "kind": "uri",
                     "priority": 50},
    "tgwsproxy": {"target": r"C:\Users\ivan0\Desktop\TgWsProxy\start.bat",
                  "kind": "cmd", "priority": 99},
    "openproject": {"target": r"C:\Program Files\OpenProject\openproject.exe",
                    "kind": "file", "priority": 50},
    "discord desktop": {"target": r"C:\Users\ivan0\AppData\Local\Discord\app"
                                  r"-1.0\Discord.exe", "kind": "file",
                        "priority": 50},
}


class Телеграм(unittest.TestCase):
    def setUp(self):
        self.было = indexer.apps_db, indexer._launch
        indexer.apps_db = dict(БАЗА)
        self.запущено = []
        indexer._launch = lambda entry: (self.запущено.append(entry["target"])
                                         or True)

    def tearDown(self):
        indexer.apps_db, indexer._launch = self.было

    def _телеграм_ли(self, цель):
        имя = str(цель).lower()
        return "telegram" in имя and "web.telegram" not in имя and ".bat" not in имя

    # ------------------------------------------------ узнавание программы

    def test_все_формы_слова_узнаются(self):
        формы = [
            "телеграм", "телеграмм", "телеграмма", "телеграмму", "телеграмка",
            "телеграммка", "телега", "телегу", "тг",
            "телеграм десктоп", "телеграм декстоп", "телеграмм десктоп",
            "телеграмм декстоп", "telegram desktop", "telegram dekstop",
            "открой телеграмм", "открой телеграм десктоп", "запусти телеграм",
        ]
        for фраза in формы:
            with self.subTest(фраза=фраза):
                self.assertEqual(indexer._бренд_запроса(фраза), "telegram",
                                 "не узнал «{}»".format(фраза))

    def test_посторонние_команды_не_путаются(self):
        for фраза in ("открой проект", "открой проводник", "открой стим",
                      "телевизор", "телефон"):
            with self.subTest(фраза=фраза):
                self.assertNotEqual(indexer._бренд_запроса(фраза), "telegram")

    # ------------------------------------------------ выбор записи

    def test_веб_и_прокси_не_выбираются(self):
        """Сайт и .bat с тем же словом - не то, что просили."""
        записи = indexer._записи_бренда("telegram")
        self.assertTrue(записи)
        цели = [entry["target"] for _ключ, entry in записи]
        for цель in цели:
            self.assertTrue(self._телеграм_ли(цель),
                            "в кандидаты попал не Telegram: " + цель)

    def test_голосовой_путь_сразу_даёт_телеграм(self):
        for фраза in ("телеграмм", "телеграм десктоп", "открой телеграмм"):
            with self.subTest(фраза=фраза):
                варианты = indexer.voice_apps(фраза)
                self.assertTrue(варианты, "ничего не найдено: " + фраза)
                ключ, балл, entry = варианты[0]
                self.assertEqual(балл, 100)
                self.assertTrue(self._телеграм_ли(entry["target"]),
                                "выбран не Telegram: " + entry["target"])

    def test_команда_открывает_телеграм(self):
        for фраза in ("открой телеграмм", "открой телеграм",
                      "открой телеграм десктоп", "открой телеграм декстоп",
                      "открой телеграмм десктоп", "телеграмм"):
            with self.subTest(фраза=фраза):
                self.запущено.clear()
                with redirect_stdout(io.StringIO()):
                    indexer.open_application(фраза, allow_sites=False)
                self.assertTrue(self.запущено, "ничего не открылось: " + фраза)
                self.assertTrue(self._телеграм_ли(self.запущено[0]),
                                "открылось не то: " + str(self.запущено[0]))

    def test_телеграм_веб_остаётся_сайтом(self):
        """«Телеграм веб» - это браузер, а не программа: не перехватываем."""
        self.assertIsNone(indexer._открыть_известную_программу("открой телеграм веб"))

    def test_если_телеграм_не_установлен_не_врём(self):
        indexer.apps_db = {"openproject": {"target": r"C:\Program Files"
                                                     r"\OpenProject\openproject.exe",
                                          "kind": "file", "priority": 50}}
        self.assertIsNone(indexer._открыть_известную_программу("открой телеграмм"))

    # ------------------------------------------------ другие названия

    def test_другие_программы_тоже_по_файлу(self):
        self.запущено.clear()
        with redirect_stdout(io.StringIO()):
            indexer.open_application("открой дискорд", allow_sites=False)
        self.assertTrue(self.запущено)
        self.assertIn("discord", self.запущено[0].lower())

    def test_ярлык_магазина_тоже_годится(self):
        """В базе может быть только запись вида shell:AppsFolder\\...!App."""
        indexer.apps_db = {
            "telegram desktop": {
                "target": r"shell:AppsFolder\TelegramMessengerLLP"
                          r".TelegramDesktop_t4vj0pshhgkwm!App",
                "kind": "shell", "priority": 50},
        }
        записи = indexer._записи_бренда("telegram")
        self.assertTrue(записи, "запись магазина не нашлась")

    def test_синонимы_не_сломали_веб_ссылку(self):
        """«телеграм веб» должно попасть в синонимы как сайт, а не как программа."""
        self.assertEqual(indexer.ALIASES.get("телеграм веб"), "telegram веб")


if __name__ == "__main__":
    unittest.main(verbosity=2)
