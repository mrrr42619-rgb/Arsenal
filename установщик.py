# -*- coding: utf-8 -*-
"""
Проверка установщика: набор для переноса на другой компьютер цел.

Тут важно именно то, из-за чего установка обычно и срывается: не хватает
файла программы, нет УСТАНОВИТЬ.bat, установщик не запускается.
"""
import os
import subprocess
import sys
import unittest

КОРЕНЬ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
УСТАНОВЩИК = os.path.join(КОРЕНЬ, "Арсенал_Установщик")
ПРОГРАММА = os.path.join(УСТАНОВЩИК, "программа")


def _есть(папка, имя):
    return os.path.isfile(os.path.join(папка, имя))


class Tests(unittest.TestCase):
    def test_installer_folder_exists(self):
        self.assertTrue(os.path.isdir(УСТАНОВЩИК),
                        "нет папки Арсенал_Установщик")
        self.assertTrue(_есть(УСТАНОВЩИК, "setup_arsenal.py"))
        self.assertTrue(_есть(УСТАНОВЩИК, "УСТАНОВИТЬ.bat"))
        self.assertTrue(_есть(УСТАНОВЩИК, "ЧИТАТЬ_ПЕРЕД_УСТАНОВКОЙ.txt"))

    def test_program_is_complete(self):
        """Все файлы, без которых Арсенал не запустится, лежат в наборе."""
        важные = ("main.py", "listener.py", "console_ui.py", "indexer.py",
                  "brain.py", "config.py", "skills.py", "music.py",
                  "theme_engine.py", "requirements.txt", "Арсенал.bat",
                  "ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py", "arsenal.ico")
        for имя in важные:
            self.assertTrue(_есть(ПРОГРАММА, имя), "нет файла: " + имя)

    def test_bat_is_ready_for_windows_cmd(self):
        """
        .bat должен быть в кодировке cp866 с переводами строк CRLF.

        Иначе в консоли Windows русский текст превращается в кракозябры,
        и человек не понимает, что от него хотят.
        """
        путь = os.path.join(УСТАНОВЩИК, "УСТАНОВИТЬ.bat")
        сырое = open(путь, "rb").read()
        self.assertIn(b"\r\n", сырое)
        текст = сырое.decode("cp866")
        self.assertIn("АРСЕНАЛ", текст)
        self.assertIn("setup_arsenal.py", текст)

    def test_installer_checks_itself(self):
        """Команда --проверка подтверждает, что набор полный."""
        готово = subprocess.run(
            [sys.executable, os.path.join(УСТАНОВЩИК, "setup_arsenal.py"),
             "--проверка"],
            capture_output=True, text=True, timeout=180)
        self.assertEqual(готово.returncode, 0, готово.stdout + готово.stderr)
        self.assertIn("Набор полный", готово.stdout)

    def test_installer_does_not_touch_user_settings(self):
        """
        Настройки прошлого компьютера не переносятся.

        Пути к музыке, выбранный микрофон и размер окна на другом
        компьютере другие - программа завелась бы с чужими настройками.
        """
        исходник = open(os.path.join(УСТАНОВЩИК, "setup_arsenal.py"),
                        encoding="utf-8").read()
        self.assertIn("arsenal_config.json", исходник)
        self.assertIn("НЕ копируем", исходник)

    def test_installer_creates_uninstaller_and_shortcuts(self):
        исходник = open(os.path.join(УСТАНОВЩИК, "setup_arsenal.py"),
                        encoding="utf-8").read()
        self.assertIn("УДАЛИТЬ_АРСЕНАЛ.bat", исходник)
        self.assertIn("Арсенал.lnk", исходник)
        self.assertIn("WScript.Shell", исходник)

    def test_installer_separates_own_python_environment(self):
        """
        Библиотеки ставятся в отдельное окружение.

        Иначе установка ломает Python человека и другие его программы.
        """
        исходник = open(os.path.join(УСТАНОВЩИК, "setup_arsenal.py"),
                        encoding="utf-8").read()
        self.assertIn('"-m", "venv"', исходник)
        self.assertIn("питон_окружения", исходник)

    def test_installer_explains_missing_python(self):
        исходник = open(os.path.join(УСТАНОВЩИК, "setup_arsenal.py"),
                        encoding="utf-8").read()
        self.assertIn("python.org/downloads", исходник)
        self.assertIn("Add python.exe to PATH", исходник)

    def test_keys_are_not_shipped_by_default(self):
        """Личный ключ GigaChat не лежит внутри установщика."""
        self.assertFalse(_есть(ПРОГРАММА, "gigachat_key.txt"),
                         "ключ не должен лежать в наборе для переноса")


if __name__ == "__main__":
    unittest.main(verbosity=2)
