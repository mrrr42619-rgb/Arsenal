# -*- coding: utf-8 -*-
"""
Проверка своих ярлыков на ЛЮБЫЕ файлы: бат, тхт, документ, картинку, папку.

Была просьба: во вкладке «Ярлыки» нужна кнопка, где просто указываешь путь
к файлу и имя команды - чтобы «открой дела» открывало не только программу,
но и любой файл.

Запуск:  python тест/свои_ярлыки.py
"""

import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
import io

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import indexer  # noqa: E402


class СвоиЯрлыки(unittest.TestCase):
    def setUp(self):
        self.папка = tempfile.mkdtemp(prefix="arsenal_ярлыки_")
        self.файл = os.path.join(self.папка, "список дел.txt")
        with open(self.файл, "w", encoding="utf-8") as ф:
            ф.write("купить хлеб")
        self.бат = os.path.join(self.папка, "уборка.bat")
        with open(self.бат, "w", encoding="utf-8") as ф:
            ф.write("@echo off\necho привет\n")

        # ярлыки храним в памяти: настоящий файл настроек не трогаем
        self.ярлыки = {}
        self.настоящие = (config.app_nicknames, config.save_app_nicknames,
                          indexer.открыть_файл)
        config.app_nicknames = lambda: dict(self.ярлыки)

        def сохранить(имена):
            self.ярлыки.clear()
            self.ярлыки.update(имена)
            return True

        config.save_app_nicknames = сохранить
        self.открытые = []
        indexer.открыть_файл = lambda путь, подпись="": (
            self.открытые.append(путь), True)[1]

    def tearDown(self):
        (config.app_nicknames, config.save_app_nicknames,
         indexer.открыть_файл) = self.настоящие
        for имя in os.listdir(self.папка):
            os.remove(os.path.join(self.папка, имя))
        os.rmdir(self.папка)

    # ---------- путь против названия программы ----------

    def test_путь_отличается_от_названия(self):
        self.assertTrue(indexer.похоже_на_путь(self.файл))
        self.assertTrue(indexer.похоже_на_путь(r"C:\Windows\notepad.exe"))
        self.assertTrue(indexer.похоже_на_путь("файл: " + self.файл))
        self.assertFalse(indexer.похоже_на_путь("блокнот"))
        self.assertFalse(indexer.похоже_на_путь(""))

    def test_сохраняется_любой_файл(self):
        ответ = indexer.save_file_nickname(self.файл, "дела")
        self.assertIn("Запомнил", ответ)
        self.assertEqual(self.ярлыки["дела"],
                         "file:" + os.path.abspath(self.файл))

    def test_сохраняется_бат_и_папка(self):
        self.assertIn("Запомнил", indexer.save_file_nickname(self.бат, "уборка"))
        self.assertIn("Запомнил", indexer.save_file_nickname(self.папка, "мои бумаги"))
        self.assertTrue(self.ярлыки["уборка"].endswith("уборка.bat"))
        self.assertTrue(self.ярлыки["мои бумаги"].startswith("file:"))

    def test_общая_функция_ярлыков_понимает_путь(self):
        """Вкладка ярлыков зовёт save_nickname - путь должен идти туда же."""
        ответ = indexer.save_nickname(self.файл, "дела")
        self.assertIn("Запомнил", ответ)
        self.assertIn("file:", self.ярлыки["дела"])

    def test_нет_файла_честный_отказ(self):
        ответ = indexer.save_file_nickname(
            os.path.join(self.папка, "нет такого.txt"), "дела")
        self.assertIn("ничего нет", ответ)
        self.assertNotIn("дела", self.ярлыки)

    def test_пустой_путь_просит_путь(self):
        ответ = indexer.save_file_nickname("   ", "дела")
        self.assertIn("Укажите путь", ответ)

    # ---------- команда «открой <имя>» ----------

    def test_открой_открывает_файл(self):
        indexer.save_file_nickname(self.файл, "дела")
        ответ = indexer.nickname_request("открой дела")
        self.assertEqual(ответ, "Сделано, сэр.")
        self.assertEqual(self.открытые, [self.файл])

    def test_запусти_тоже_работает(self):
        indexer.save_file_nickname(self.бат, "уборка")
        indexer.nickname_request("запусти уборка")
        self.assertEqual(self.открытые, [self.бат])

    def test_команда_с_путём_не_портит_путь(self):
        """«запомни программу C:\\Мои дела\\список.txt как дела» - путь цел."""
        ответ = indexer.nickname_request(
            "запомни программу " + self.файл + " как дела")
        self.assertIn("Запомнил", ответ)
        self.assertEqual(self.ярлыки["дела"],
                         "file:" + os.path.abspath(self.файл))

    def test_что_открывает_показывает_путь(self):
        indexer.save_file_nickname(self.файл, "дела")
        ответ = indexer.nickname_request("что открывает ярлык дела")
        self.assertIn("список дел.txt", ответ)

    def test_мои_ярлыки_показывают_файл(self):
        indexer.save_file_nickname(self.файл, "дела")
        поток = io.StringIO()
        with redirect_stdout(поток):
            ответ = indexer.nickname_request("мои ярлыки")
        self.assertIn("дела", ответ)
        self.assertIn("список дел.txt", поток.getvalue())

    def test_забудь_ярлык_убирает_файл(self):
        indexer.save_file_nickname(self.файл, "дела")
        ответ = indexer.nickname_request("забудь ярлык дела")
        self.assertIn("Забыл", ответ)
        self.assertEqual(self.ярлыки, {})
        # ярлыка больше нет - команда уходит обычному поиску программ
        self.assertIsNone(indexer.nickname_request("открой дела"))

    # ---------- имя команды ----------

    def test_занятое_имя_не_перезаписывается(self):
        indexer.save_file_nickname(self.файл, "дела")
        ответ = indexer.save_file_nickname(self.бат, "дела")
        self.assertIn("занято", ответ)

    def test_плохое_имя_отклоняется(self):
        for имя in ("123", "выключи компьютер", "а"):
            ответ = indexer.save_file_nickname(self.файл, имя)
            self.assertNotIn("Запомнил", ответ, имя)
        self.assertEqual(self.ярлыки, {})

    # ---------- само открытие ----------

    def test_нет_файла_не_открывается(self):
        настоящая = self.настоящие[2]      # в setUp она подменена
        with redirect_stdout(io.StringIO()):
            итог = настоящая(os.path.join(self.папка, "нет файла.txt"))
        self.assertFalse(итог, "несуществующий файл нельзя открыть")

    # ---------- вкладка «Ярлыки» ----------

    def test_кнопка_сохраняет_выбранный_файл(self):
        """Кнопка «Сохранить ярлык» берёт путь из поля, а не список программ."""
        import types
        import console_ui

        class Фейк:
            pass

        окно = Фейк()
        окно.file_var = types.SimpleNamespace(get=lambda: self.файл,
                                              set=lambda значение: None)
        окно.alias_var = types.SimpleNamespace(get=lambda: "дела")
        окно.name_info = types.SimpleNamespace(configure=lambda **к: None)
        окно.file_info = types.SimpleNamespace(configure=lambda **к: None)
        окно._refresh_names = lambda: None
        console_ui.ArsenalWindow._save_name(окно)
        self.assertIn("дела", self.ярлыки)
        self.assertEqual(self.ярлыки["дела"],
                         "file:" + os.path.abspath(self.файл))

    def test_в_вкладке_есть_кнопки_файла_и_папки(self):
        import inspect
        import console_ui
        код = inspect.getsource(console_ui.ArsenalWindow._build_names_tab)
        self.assertIn("Файл…", код)
        self.assertIn("Папка…", код)
        self.assertIn("_pick_file", код)
        self.assertIn("_pick_folder", код)

    def test_config_хранит_файловые_ярлыки(self):
        """
        Раньше настройки оставляли только builtin: и index: - ярлык на файл
        пропадал при следующем запуске. Теперь file: тоже сохраняется.
        """
        было = config.app_nicknames()
        self.assertTrue(config.save_app_nicknames(
            {"дела": "file:C:\\Мои дела\\список.txt"}))
        try:
            self.assertIn("дела", config.app_nicknames())
        finally:
            config.save_app_nicknames(было)


if __name__ == "__main__":
    unittest.main(verbosity=2)
