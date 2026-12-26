# -*- coding: utf-8 -*-
"""
УСТАНОВЩИК АРСЕНАЛА.

Переносит программу на другой компьютер: копирует файлы, ставит библиотеки,
готовит офлайн-распознаватель, делает ярлыки и ярлык удаления.

Запуск (на новом компьютере):
    двойной щелчок по УСТАНОВИТЬ.bat

Или вручную:
    python установщик.py                 - обычная установка с вопросами
    python установщик.py --куда C:\\Арсенал - без вопроса о папке
    python установщик.py --тихо          - без вопросов, всё по умолчанию
    python установщик.py --проверка      - только проверить набор файлов

Что нужно на новом компьютере: Windows и Python 3.9 или новее.
Интернет нужен один раз - для библиотек и (по желанию) модели офлайн-речи.
"""
import argparse
import os
import shutil
import subprocess
import sys

ЗДЕСЬ = os.path.dirname(os.path.abspath(__file__))
# Откуда берём файлы программы. Обычно это папка «программа» рядом с
# установщиком. Но если установщик положили прямо в папку с Арсеналом
# (так удобно, когда файлы скачиваются по одному, без архива), берём их
# оттуда же, где лежит сам установщик.
ПРОГРАММА = os.path.join(ЗДЕСЬ, "программа")
if not os.path.isfile(os.path.join(ПРОГРАММА, "main.py")) and \
        os.path.isfile(os.path.join(ЗДЕСЬ, "main.py")):
    ПРОГРАММА = ЗДЕСЬ
ПО_УМОЛЧАНИЮ = os.path.join(os.environ.get("LOCALAPPDATA") or
                            os.path.expanduser("~"), "Programs", "Арсенал")

# Файлы, без которых Арсенал не запустится. Если чего-то нет - установку
# даже не начинаем: иначе человек получит «программу», которая молча падает.
def питон_окружения(окружение):
    """
    Путь к Python внутри отдельного окружения.

    На Windows это .venv\\Scripts\\python.exe, на Linux и macOS -
    .venv/bin/python. Проверяем оба, чтобы установщик не зависел от системы.
    """
    варианты = (
        os.path.join(окружение, "Scripts", "python.exe"),
        os.path.join(окружение, "Scripts", "pythonw.exe"),
        os.path.join(окружение, "bin", "python3"),
        os.path.join(окружение, "bin", "python"),
    )
    for путь in варианты:
        if os.path.isfile(путь):
            return путь
    return None


ОБЯЗАТЕЛЬНЫЕ = (
    "main.py", "listener.py", "console_ui.py", "indexer.py", "brain.py",
    "config.py", "skills.py", "music.py", "theme_engine.py", "requirements.txt",
)
ПОЛЕЗНЫЕ = (
    "local_ai.py", "gigachat_api.py", "silero_voice.py", "install_voice.py",
    "video.py", "weather.py", "yandex_music.py", "windows_actions.py",
    "russian_text.py", "check_voice.py", "ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py",
    "ЛЕЧУ_МИКРОФОН.py", "ПРОВЕРКА.py", "ЗВУК.py", "ЗВУК.bat", "ГОЛОС.bat",
    "создать_ярлык.py", "СОБЕРИ_СЛЕПОК.py", "arsenal.ico", "arsenal_icon.png",
    "apps_index.json", "ЧТО_ДЕЛАТЬ_СЕЙЧАС.txt", "ВОЗМОЖНОСТИ.txt",
)
КЛЮЧИ = ("gigachat_key.txt", "groq_key.txt")


# ------------------------------ вывод ------------------------------

def печать(текст=""):
    """Печать без падения на старой консоли Windows."""
    try:
        print(текст, flush=True)
    except UnicodeEncodeError:
        кодировка = sys.stdout.encoding or "cp866"
        print(str(текст).encode(кодировка, "replace").decode(кодировка),
              flush=True)


def шаг(текст):
    печать()
    печать("==> " + текст)


def ок(текст):
    печать("    [готово] " + текст)


def беда(текст):
    печать("    [ошибка] " + текст)


def спросить(вопрос, по_умолчанию=True):
    """Да/нет. Пустой ответ - значит «да» (по умолчанию)."""
    хвост = " [Д/н]: " if по_умолчанию else " [д/Н]: "
    try:
        ответ = input(вопрос + хвост).strip().lower()
    except Exception:
        return по_умолчанию
    if not ответ:
        return по_умолчанию
    return ответ.startswith(("д", "y", "1"))


# ------------------------- проверка набора -------------------------

def проверить_набор():
    """Есть ли все файлы программы. Возвращает список проблем."""
    проблемы = []
    if not os.path.isdir(ПРОГРАММА):
        проблемы.append("нет папки «программа» рядом с установщиком "
                        "(или самого Арсенала рядом с установщиком)")
        return проблемы
    for имя in ОБЯЗАТЕЛЬНЫЕ:
        if not os.path.isfile(os.path.join(ПРОГРАММА, имя)):
            проблемы.append("не хватает важного файла: " + имя)
    return проблемы


# ----------------------------- Python -----------------------------

def найти_python():
    """
    Ищет подходящий Python на компьютере.

    Возвращает (путь, версия) или (None, причина). Проверяем не только
    наличие, но и версию: на Python 3.8 часть библиотек уже не ставится.
    """
    проверки = [
        [sys.executable] if sys.executable else [],
        ["py", "-3"],
        ["python"],
        ["python3"],
    ]
    for команда in проверки:
        if not команда:
            continue
        try:
            готово = subprocess.run(
                команда + ["-c",
                           "import sys;print(sys.version_info[0], "
                           "sys.version_info[1], sep='.')"],
                capture_output=True, text=True, timeout=30)
        except Exception:
            continue
        if готово.returncode != 0:
            continue
        версия = (готово.stdout or "").strip().splitlines()[-1] if готово.stdout else ""
        try:
            главная, младшая = (int(x) for x in версия.split(".")[:2])
        except Exception:
            continue
        if (главная, младшая) >= (3, 9):
            путь = команда[0]
            if os.path.basename(путь).lower() in ("py.exe", "py"):
                путь = "py -3"
            return путь, версия
    return None, "не найден Python 3.9 или новее"


def объяснить_про_python():
    печать()
    печать("=" * 62)
    печать("  НУЖЕН PYTHON 3.9 ИЛИ НОВЕЕ")
    печать("=" * 62)
    печать("  Без него Арсенал не запустится. Это разово.")
    печать()
    печать("  1) Откройте https://www.python.org/downloads/windows/")
    печать("  2) Скачайте «Windows installer (64-bit)» и запустите его.")
    печать("  3) ВАЖНО: на первом экране поставьте галочку")
    печать("     «Add python.exe to PATH» (Добавить в PATH).")
    печать("  4) Нажмите Install Now и дождитесь конца.")
    печать("  5) Запустите УСТАНОВИТЬ.bat снова.")
    печать()
    печать("  Если умеете через терминал, то достаточно одной команды:")
    печать("     winget install -e --id Python.Python.3.12")
    печать()
    try:
        import webbrowser
        webbrowser.open("https://www.python.org/downloads/windows/")
        печать("  Страница скачивания открыта в браузере.")
    except Exception:
        pass


# --------------------------- копирование ---------------------------

def скопировать_программу(куда):
    """Копирует файлы программы. Ничего у человека не удаляет."""
    os.makedirs(куда, exist_ok=True)
    проблем = 0
    for имя in ОБЯЗАТЕЛЬНЫЕ + ПОЛЕЗНЫЕ:
        источник = os.path.join(ПРОГРАММА, имя)
        if not os.path.isfile(источник):
            continue
        try:
            shutil.copy2(источник, os.path.join(куда, имя))
        except Exception as сбой:
            беда(имя + ": " + str(сбой))
            проблем += 1
    # Ключи переносим, только если они лежат в установщике рядом с программой.
    # Иначе придётся вписать ключ на новом компьютере самим.
    for имя in КЛЮЧИ:
        источник = os.path.join(ПРОГРАММА, имя)
        цель = os.path.join(куда, имя)
        if os.path.isfile(источник) and not os.path.isfile(цель):
            try:
                shutil.copy2(источник, цель)
                ок("перенесён файл " + имя)
            except Exception:
                pass
    # Настройки прошлого компьютера НЕ копируем: путь к музыке и модель
    # голоса там другие, и Арсенал запустился бы с чужими настройками.
    for имя in ("arsenal_config.json",):
        try:
            if os.path.isfile(os.path.join(куда, имя)):
                continue
        except Exception:
            pass
    return проблем == 0


def создать_ярлыки(куда, python_путь):
    """
    Ярлыки на рабочем столе и в меню Пуск.

    Делаем через PowerShell: он есть на любой Windows, ничего ставить не
    нужно. Если не вышло - не беда, скажем как запустить вручную.
    """
    pythonw = os.path.join(куда, ".venv", "Scripts", "pythonw.exe")
    if not os.path.isfile(pythonw):
        pythonw = питон_окружения(os.path.join(куда, ".venv")) or "pythonw.exe"
    main_py = os.path.join(куда, "main.py")
    иконка = os.path.join(куда, "arsenal.ico")
    рабочий = os.path.join(os.path.expanduser("~"), "Desktop")
    if not os.path.isdir(рабочий):
        рабочий = os.path.join(os.path.expanduser("~"), "Рабочий стол")
    пуск = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows",
                        "Start Menu", "Programs")
    сделано = []
    for папка in (рабочий, пуск):
        if not os.path.isdir(папка):
            continue
        ярлык = os.path.join(папка, "Арсенал.lnk")
        скрипт = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{ярлык}');"
            "$s.TargetPath='{python}';"
            "$s.Arguments='\"{main}\"';"
            "$s.WorkingDirectory='{куда}';"
            "$s.IconLocation='{иконка}';"
            "$s.Description='Арсенал - голосовой помощник';"
            "$s.Save()"
        ).format(ярлык=ярлык, python=pythonw, main=main_py, куда=куда,
                 иконка=иконка if os.path.isfile(иконка) else pythonw)
        try:
            subprocess.run(["powershell", "-NoProfile", "-Command", скрипт],
                           capture_output=True, text=True, timeout=120)
            if os.path.isfile(ярлык):
                сделано.append(ярлык)
        except Exception:
            continue
    return сделано


def написать_удалитель(куда):
    """Кладёт рядом с программой файл удаления - чтобы всё было честно."""
    путь = os.path.join(куда, "УДАЛИТЬ_АРСЕНАЛ.bat")
    текст = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "title Арсенал - удаление\r\n"
        "echo.\r\n"
        "echo Удаляем Арсенал из папки:\r\n"
        "echo   %~dp0\r\n"
        "echo.\r\n"
        "echo Настройки, ключи и модель голоса тоже будут удалены.\r\n"
        "choice /c ДН /n /m \"Продолжить? [Д/Н]: \"\r\n"
        "if errorlevel 2 goto ОТМЕНА\r\n"
        "cd /d \"%~dp0..\"\r\n"
        "rmdir /s /q \"%~dp0\"\r\n"
        "echo Готово. Ярлык с рабочего стола удалите правой кнопкой.\r\n"
        "pause\r\n"
        "exit /b\r\n"
        ":ОТМЕНА\r\n"
        "echo Отменено.\r\n"
        "pause\r\n"
    )
    try:
        with open(путь, "w", encoding="utf-8") as файл:
            файл.write(текст)
        return путь
    except Exception:
        return None


# ------------------------ библиотеки Python ------------------------

def поставить_библиотеки(куда, python_путь):
    """
    Создаёт отдельное окружение программы и ставит в него библиотеки.

    Отдельное окружение - чтобы не трогать Python человека и не ломать
    другие его программы.
    """
    окружение = os.path.join(куда, ".venv")
    питон = питон_окружения(окружение)
    if not питон:
        шаг("Создаю отдельное окружение программы (это разово, ~1 минута)...")
        try:
            готово = subprocess.run([python_путь, "-m", "venv", окружение],
                                    capture_output=True, text=True, timeout=900)
        except Exception as сбой:
            беда("не удалось создать окружение: " + str(сбой))
            return False, None
        питон = питон_окружения(окружение)
        if not питон:
            причина = (готово.stderr or готово.stdout or "").strip()
            беда(причина[-300:] if причина else
                 "окружение не создалось (проверьте права на папку)")
            return False, None
    ок("окружение готово: " + окружение)

    шаг("Ставлю библиотеки (интернет нужен только сейчас)...")
    требования = os.path.join(куда, "requirements.txt")
    команды = [
        [питон, "-m", "pip", "install", "--upgrade", "pip"],
        [питон, "-m", "pip", "install", "-r", требования],
    ]
    for команда in команды:
        try:
            готово = subprocess.run(команда, capture_output=True, text=True,
                                    timeout=3600)
        except Exception as сбой:
            беда(str(сбой))
            return False, питон
        if готово.returncode != 0:
            хвост = (готово.stderr or готово.stdout or "").strip().splitlines()
            беда("pip: " + (хвост[-1][:200] if хвост else "неизвестная ошибка"))
            if "-r" in команда:
                return False, питон
    ок("библиотеки установлены")
    return True, питон


def поставить_голос(питон):
    """Необязательный движок голоса Silero (torch). Тяжёлый - по желанию."""
    шаг("Ставлю движок голоса (torch, около 200 МБ)...")
    try:
        готово = subprocess.run(
            [питон, "-m", "pip", "install", "torch", "--index-url",
             "https://download.pytorch.org/whl/cpu"],
            capture_output=True, text=True, timeout=3600)
    except Exception as сбой:
        беда(str(сбой))
        return False
    if готово.returncode != 0:
        хвост = (готово.stderr or готово.stdout or "").strip().splitlines()
        беда("torch: " + (хвост[-1][:200] if хвост else "неизвестная ошибка"))
        печать("    Голос можно поставить позже: запустите ГОЛОС.bat")
        return False
    ок("движок голоса установлен")
    return True


def подготовить_офлайн(питон, куда):
    """Скачивает модель офлайн-распознавания (около 45 МБ)."""
    скрипт = os.path.join(куда, "ОФЛАЙН_РАСПОЗНАТЕЛЬ.py")
    if not os.path.isfile(скрипт):
        скрипт = os.path.join(куда, "ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py")
    if not os.path.isfile(скрипт):
        беда("в наборе нет ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py")
        return False
    шаг("Готовлю офлайн-распознаватель речи (около 45 МБ)...")
    try:
        готово = subprocess.run([питон, "-u", скрипт], cwd=куда,
                                capture_output=True, text=True, timeout=3600)
    except Exception as сбой:
        беда(str(сбой))
        return False
    for строка in (готово.stdout or "").splitlines():
        if строка.startswith("==>") or строка.startswith("ОШИБКА"):
            печать("    " + строка)
    if готово.returncode == 0:
        ок("офлайн-распознаватель готов")
        return True
    беда("модель не скачалась. Позже запустите в папке программы:")
    печать("    " + скрипт)
    return False


def проверить_запуск(куда, питон):
    """Пробует загрузить основные модули: ловим поломку до запуска."""
    шаг("Проверяю, что программа собралась правильно...")
    проверка = (
        "import sys;"
        "sys.path.insert(0, r'{куда}');"
        "import config, listener, indexer, brain;"
        "print(getattr(listener, 'MIC_VERSION', 'ok'))"
    ).format(куда=куда)
    try:
        готово = subprocess.run([питон, "-c", проверка], cwd=куда,
                                capture_output=True, text=True, timeout=300)
    except Exception as сбой:
        беда(str(сбой))
        return False
    if готово.returncode == 0:
        ок("программа загружается")
        return True
    хвост = (готово.stderr or готово.stdout or "").strip().splitlines()
    беда("не загрузилась: " + (хвост[-1][:250] if хвост else "неизвестно"))
    return False


# ------------------------------ главное ------------------------------

def установить(куда, тихо=False):
    печать("=" * 62)
    печать("  УСТАНОВКА АРСЕНАЛА НА ЭТОТ КОМПЬЮТЕР")
    печать("=" * 62)
    печать("  Папка установки: " + куда)

    проблемы = проверить_набор()
    if проблемы:
        печать()
        беда("набор файлов неполный:")
        for строка in проблемы:
            печать("      - " + строка)
        печать()
        печать("  Скачайте архив установщика заново: в нём повреждён или")
        печать("  потерян файл программы.")
        return 1

    python_путь, версия = найти_python()
    if not python_путь:
        объяснить_про_python()
        return 1
    ок("Python " + версия)

    if not скопировать_программу(куда):
        беда("часть файлов не скопировалась. Проверьте права на папку.")
        return 1
    ок("файлы программы на месте: " + куда)

    удалитель = написать_удалитель(куда)
    if удалитель:
        ок("рядом лежит УДАЛИТЬ_АРСЕНАЛ.bat")

    получилось, питон = поставить_библиотеки(куда, python_путь)
    if not получилось:
        печать()
        беда("библиотеки не установились.")
        печать("  Частые причины: нет интернета, антивирус блокирует pip,")
        печать("  или Python установлен без галочки «Add to PATH».")
        печать("  Попробуйте запустить УСТАНОВИТЬ.bat ещё раз.")
        return 1

    if not тихо:
        if спросить("Поставить движок голоса (torch, ~200 МБ)?", True):
            поставить_голос(питон)
        if спросить("Скачать офлайн-распознаватель речи (~45 МБ)?", True):
            подготовить_офлайн(питон, куда)
    else:
        # Тихая установка: тяжёлое и необязательное не тянем без спроса.
        печать("    (тихая установка: движок голоса и модель речи можно "
               "поставить позже)")
        печать("     ГОЛОС.bat - голос, ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py - модель")

    ярлыки = создать_ярлыки(куда, python_путь)
    if ярлыки:
        ок("ярлык «Арсенал»: " + ярлыки[0])
    else:
        печать("    ярлык не создался - запускайте Арсенал.bat из папки:")
        печать("    " + куда)

    проверить_запуск(куда, питон)

    печать()
    печать("=" * 62)
    печать("  ГОТОВО: АРСЕНАЛ УСТАНОВЛЕН")
    печать("=" * 62)
    печать("  Запуск: ярлык «Арсенал» на рабочем столе")
    печать("          или файл Арсенал.bat в папке " + куда)
    печать()
    печать("  Если ярлыка нет - в папке установки дважды щёлкните main.py")
    печать("  (или запустите: python main.py).")
    печать()
    печать("  Микрофон и распознавание речи настраиваются в окне Арсенала:")
    печать("  Настройки -> Основное -> «МИКРОФОН» и «РАСПОЗНАВАНИЕ РЕЧИ».")
    return 0


def main():
    разбор = argparse.ArgumentParser(add_help=True)
    разбор.add_argument("--куда", default="")
    разбор.add_argument("--тихо", action="store_true")
    разбор.add_argument("--проверка", action="store_true")
    try:
        аргументы = разбор.parse_args()
    except SystemExit:
        аргументы = argparse.Namespace(куда="", тихо=False, проверка=False)

    if аргументы.проверка:
        проблемы = проверить_набор()
        if проблемы:
            печать("НАБОР НЕПОЛНЫЙ:")
            for строка in проблемы:
                печать("  - " + строка)
            return 1
        печать("Набор полный: все файлы программы на месте.")
        return 0

    куда = аргументы.куда.strip() or ПО_УМОЛЧАНИЮ
    try:
        куда = os.path.abspath(os.path.expandvars(os.path.expanduser(куда)))
    except Exception:
        pass

    if os.path.isdir(куда) and os.listdir(куда) and not аргументы.тихо:
        печать()
        печать("В папке " + куда + " уже что-то есть.")
        if not спросить("Устанавливать туда же (файлы Арсенала заменятся)?",
                        True):
            печать("Установка отменена. Запустите установщик с другим путём.")
            return 1

    try:
        return установить(куда, тихо=аргументы.тихо)
    except KeyboardInterrupt:
        печать()
        печать("Установка прервана. Запустите УСТАНОВИТЬ.bat снова -")
        печать("уже сделанное повторить не придётся ожиданием, оно пропускается.")
        return 1
    except Exception as сбой:
        печать()
        беда("непредвиденная ошибка: " + str(сбой))
        печать("Покажите этот текст разработчику - по нему видно причину.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
