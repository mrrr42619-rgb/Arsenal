# -*- coding: utf-8 -*-
"""
indexer.py - глаза Арсенала: находит и запускает ВСЁ, что есть на компьютере.

Что исправлено и добавлено:
  * сканируются все фиксированные диски (C, D, E...), а не только пара папок;
  * добавлены источники, которых не было: Get-StartApps (все UWP/Microsoft Store
     приложения), реестр Uninstall, Epic Games, ярлыки обоих меню "Пуск";
  * чёрный список мусора (unins000, setup, crashhandler, vcredist, помощники
     обновлений) - раньше он забивал базу и помощник открывал ерунду;
  * индекс кэшируется на диск с версией и TTL, мгновенно грузится при старте,
     а полное сканирование идёт в фоне;
  * матчинг: точное совпадение -> без пробелов -> алиасы -> подстрока ->
     нечёткий поиск в обе стороны транслитерации, плюс приоритеты источников,
     поэтому "стим", "steam", "купхед", "cuphead" находятся одинаково;
  * ПОЛНАЯ карта разделов "Параметров" Windows (блютуз, wi-fi, звук, экран,
     обновление и т.д.) с частичным совпадением - было всего 5 пунктов;
  * известные сайты открываются без слов "в браузере", поиск корректно
     кодируется в URL (раньше запрос с пробелами и кириллицей ломался);
  * закрытие приложений через реальный список процессов (psutil) с фильтром
     системных - раньше имя exe угадывалось из имени ярлыка и почти не работало.
"""

import ctypes
import tempfile
import config
import json
import os
import re
import shutil
import string
import socket
import subprocess
import sys
import threading
import ntpath
import time
import urllib.parse
import webbrowser

try:
    import winreg
except Exception:
    winreg = None

try:
    from thefuzz import fuzz
except Exception:
    fuzz = None

import difflib

try:
    import psutil
except Exception:
    psutil = None

IS_WINDOWS = sys.platform.startswith("win")

# Технические подробности («[Окно] ...», «[Запуск] ... -> ...») в журнал не
# пишем: человеку они не нужны, а журнал из-за них превращался в кашу.
# Включить обратно: переменная окружения ARSENAL_VERBOSE=1.
ПОДРОБНО = os.environ.get("ARSENAL_VERBOSE", "").strip().lower() in ("1", "да", "true", "yes")


_ФАЙЛ_ЖУРНАЛА = None


def _файл_журнала():
    """Куда писать строки запуска: %LOCALAPPDATA%\\Arsenal\\запуск.log."""
    global _ФАЙЛ_ЖУРНАЛА
    if _ФАЙЛ_ЖУРНАЛА is None:
        основа = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        папка = os.path.join(основа, "Arsenal")
        try:
            os.makedirs(папка, exist_ok=True)
            _ФАЙЛ_ЖУРНАЛА = os.path.join(папка, "запуск.log")
        except Exception:
            _ФАЙЛ_ЖУРНАЛА = ""
    return _ФАЙЛ_ЖУРНАЛА


def _журнал(сообщение, важно=False):
    """
    Пишет подробность в подробном режиме и ВСЕГДА - в файл запуска.

    Файл нужен для чужих машин: если программа не открылась, по нему видно,
    какие способы пробовались и что ответила Windows.
    """
    if ПОДРОБНО or важно:
        print(сообщение)
    if not (важно or сообщение.startswith(("[Запуск]", "[Окно]", "[Журнал]"))):
        return
    путь = _файл_журнала()
    if not путь:
        return
    try:
        with open(путь, "a", encoding="utf-8") as файл:
            файл.write(time.strftime("%d.%m.%Y %H:%M:%S  ") + сообщение + "\n")
    except Exception:
        pass
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
INDEX_FILE = os.path.join(BASE_DIR, "apps_index.json")
INDEX_VERSION = 4
INDEX_TTL = 24 * 3600
# Ниже этой схожести совпадение всё равно не примут: вместе с бонусом
# источника имя должно дотянуть до порога 72. Пары, которые заведомо
# не дотянут, не считаем - это и есть ускорение поиска.
FUZZ_FLOOR = 66

NO_WINDOW = subprocess.CREATE_NO_WINDOW if IS_WINDOWS and hasattr(subprocess, "CREATE_NO_WINDOW") else 0
# Отвязываем запускаемые программы от нашей консоли: иначе их служебные логи
# (например, Яндекс.Музыка на Electron) сыплются в наше окно и мешают читать.
_DETACHED = subprocess.DETACHED_PROCESS if IS_WINDOWS and hasattr(subprocess, "DETACHED_PROCESS") else 0


# Скрипты Windows открывает в консоли: при обычном запуске (двойной щелчок,
# os.startfile, Popen с shell=True) на экране появляется чёрное окно cmd.
# 23.08.2026 это и случилось: «открой Telegram» открывал чёрные консоли.
# Такие файлы Арсенал запускает скрыто.
СКРИПТОВЫЕ_РАСШИРЕНИЯ = (".bat", ".cmd", ".ps1", ".vbs", ".js")


def _это_скрипт(путь):
    return str(путь or "").lower().endswith(СКРИПТОВЫЕ_РАСШИРЕНИЯ)


def _параметры_ярлыка(путь):
    """
    Что Windows запустит на самом деле: (программа, аргументы).

    Ярлык .lnk может вести на .bat. Двойной щелчок по такому ярлыку
    показывает чёрное окно консоли, поэтому цель надо знать заранее.
    Аргументы тоже нужны: без них ярлык «Стим — библиотека» откроет
    просто Steam, а ярлык на скрипт вообще не запустится.
    """
    путь = str(путь or "")
    if not IS_WINDOWS or not путь.lower().endswith(".lnk"):
        return путь, ""
    try:
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        try:
            ярлык = win32com.client.Dispatch("WScript.Shell").CreateShortcut(путь)
            return str(ярлык.TargetPath or путь), str(ярлык.Arguments or "")
        finally:
            pythoncom.CoUninitialize()
    except Exception:
        return путь, ""


def _настоящая_цель(путь):
    """Программа, которую запускает ярлык (для .bat - сам .bat)."""
    return _параметры_ярлыка(путь)[0]


def _в_кавычки(путь):
    """Путь в кавычках для командной строки Windows."""
    return '"' + str(путь or "") + '"'


def _в_строку_vbs(команда):
    """Строковый литерал VBScript: кавычка внутри строки пишется дважды."""
    return '"' + str(команда or "").replace('"', '""') + '"'


def _командная_строка_скрипта(путь):
    """Как правильно запустить конкретный скрипт (одной строкой)."""
    нижний = путь.lower()
    if нижний.endswith((".vbs", ".js")):
        return "wscript.exe //B //NoLogo " + _в_кавычки(путь)
    if нижний.endswith(".ps1"):
        return ("powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass "
                "-WindowStyle Hidden -File " + _в_кавычки(путь))
    # .bat и .cmd оболочка запускает сама, без cmd.exe /c
    return _в_кавычки(путь)


def запустить_тихо(командная_строка):
    """
    Выполняет любую командную строку БЕЗ окна консоли.

    CREATE_NO_WINDOW сам по себе окно не гарантирует: если в Windows 11
    терминалом по умолчанию выбран «Терминал Windows», он открывает вкладку
    даже для скрытого процесса cmd.exe. Именно это пользователь и видел
    23.08.2026: «открой Telegram» - и чёрное окно консоли на экране.
    wscript.exe консоли не создаёт вообще, а WScript.Shell.Run с окном 0
    прячет и окно самой программы. Файл-скрипт удаляет себя сам.
    """
    командная_строка = str(командная_строка or "").strip()
    if not командная_строка:
        return False
    if not IS_WINDOWS:
        try:
            subprocess.Popen(командная_строка, shell=True, **_quiet())
            return True
        except Exception:
            return False
    текст = (
        'Set sh = CreateObject("WScript.Shell")\r\n'
        'sh.Run ' + _в_строку_vbs(командная_строка) + ', 0, False\r\n'
        'On Error Resume Next\r\n'
        'CreateObject("Scripting.FileSystemObject")'
        '.DeleteFile WScript.ScriptFullName\r\n'
    )
    файл = os.path.join(tempfile.gettempdir(), "arsenal_quiet.vbs")
    try:
        # UTF-16: в пути к программе может быть кириллица, ANSI её испортит.
        with open(файл, "w", encoding="utf-16") as поток:
            поток.write(текст)
        subprocess.Popen(["wscript.exe", "//B", "//NoLogo", файл], **_quiet())
        return True
    except Exception as сбой:
        _журнал("[Запуск] тихий запуск не удался: {} (пробую обычный)".format(сбой))
        return False


def запустить_скрипт_скрыто(путь):
    """
    Запускает .bat/.cmd/.ps1 БЕЗ окна консоли.

    Сначала пробуем wscript - при нём окна нет ни при каких настройках
    Windows. Если wscript недоступен, остаётся cmd.exe /c с CREATE_NO_WINDOW:
    лучше скрытая попытка, чем гарантированное чёрное окно на весь экран.
    """
    путь = str(путь or "")
    if not путь or not os.path.exists(путь):
        return False
    if запустить_тихо(_командная_строка_скрипта(путь)):
        return True
    нижний = путь.lower()
    if нижний.endswith((".vbs", ".js")):
        команда = ["wscript.exe", "//B", путь]
    elif нижний.endswith(".ps1"):
        команда = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                   "-WindowStyle", "Hidden", "-File", путь]
    else:
        команда = ["cmd.exe", "/c", путь]
    параметры = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                 "stdin": subprocess.DEVNULL,
                 "cwd": os.path.dirname(путь) or None}
    if IS_WINDOWS:
        параметры["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        параметры["close_fds"] = True
        try:
            старт = subprocess.STARTUPINFO()
            старт.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            старт.wShowWindow = 0        # SW_HIDE - окно не показывать
            параметры["startupinfo"] = старт
        except Exception:
            pass
    else:
        параметры["start_new_session"] = True
    try:
        subprocess.Popen(команда, **параметры)
        return True
    except Exception as сбой:
        _журнал("[Запуск] скрипт {} не запустился: {}".format(путь, сбой))
        return False


def _скрытый_старт():
    """
    STARTUPINFO со скрытым окном.

    CREATE_NO_WINDOW убирает окно консоли, но в Windows 11 с «Терминалом
    Windows» по умолчанию вкладка всё равно может показаться. Вторая
    страховка - явно попросить окно скрытым.
    """
    try:
        старт = subprocess.STARTUPINFO()
        старт.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        старт.wShowWindow = 0            # SW_HIDE
        return старт
    except Exception:
        return None


def спрятать_свою_консоль(имя_родителя=None):
    """
    Прячет ЧУЖОЕ чёрное окно - консоль самого Арсенала.

    Если программу запустить из Арсенал.bat, из командной строки или
    двойным щелчком по main.py, у процесса есть своя консоль: она висит
    поверх окон всю сессию, и кажется, что «Арсенал открывает чёрную
    командную строку». Ярлык с pythonw.exe такой консоли не создаёт.

    Консоль PyCharm и прочих сред разработки не трогаем: разработчику она
    нужна, а её исчезновение выглядит как поломка.

    Возвращает True, если окно действительно спрятали.
    """
    if not IS_WINDOWS:
        return False
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
    except Exception:
        return False
    if not hwnd:
        return False                    # консоли нет: запущено через pythonw
    # Кто запустил: оболочка (прятать) или среда разработки (не трогать).
    имя_родителя = имя_родителя or _имя_родителя_процесса()
    if имя_родителя and имя_родителя in _СРЕДЫ_РАЗРАБОТКИ:
        return False
    try:
        # SW_HIDE = 0: окно исчезает, процесс работает дальше.
        ctypes.windll.user32.ShowWindow(hwnd, 0)
        return True
    except Exception:
        return False


# Консоли этих программ Арсенал не трогает: в них печатается отладка.
_СРЕДЫ_РАЗРАБОТКИ = {
    "pycharm64.exe", "pycharm.exe", "idea64.exe", "idea.exe",
    "code.exe", "code - insiders.exe", "devenv.exe", "wing.exe",
    "sublime_text.exe", "notepad++.exe", "idle.exe", "python.exe.debug",
}


def _имя_родителя_процесса():
    """Имя программы, которая запустила Арсенал (в нижнем регистре)."""
    if psutil is None:
        return ""
    try:
        родитель = psutil.Process(os.getpid()).parent()
        if родитель is None:
            return ""
        return (родитель.name() or "").lower()
    except Exception:
        return ""


def _тихий_запуск():
    """
    Аргументы subprocess.run для служебных вызовов (powershell, where).

    Эти команды запускаются сами по себе, без вывода в наше окно, но окно
    консоли от них появиться не должно: CREATE_NO_WINDOW плюс явно скрытое
    окно через STARTUPINFO.
    """
    параметры = {"creationflags": NO_WINDOW}
    старт = _скрытый_старт()
    if старт is not None:
        параметры["startupinfo"] = старт
    return параметры


def _quiet(extra_flags=0, скрыть_окно=True):
    """Аргументы Popen: без окна консоли и без чужих логов у нас."""
    kwargs = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "stdin": subprocess.DEVNULL,
    }
    flags = NO_WINDOW | extra_flags
    if скрыть_окно:
        старт = _скрытый_старт()
        if старт is not None:
            kwargs["startupinfo"] = старт
    if IS_WINDOWS:
        flags |= _DETACHED
        kwargs["creationflags"] = flags
        kwargs["close_fds"] = True
    else:
        kwargs["start_new_session"] = True
    return kwargs

# После публикации словарь только читаем. Сканер заменяет его целиком.
apps_db = {}
_db_lock = threading.RLock()
scan_done = threading.Event()

# ============================ ТРАНСЛИТЕРАЦИЯ И АЛИАСЫ ============================

RU_TO_EN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}
EN_TO_RU = {
    "sch": "щ", "sh": "ш", "ch": "ч", "zh": "ж", "ts": "ц", "yu": "ю", "ya": "я",
    "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г",
    "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л", "m": "м", "n": "н",
    "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у",
    "v": "в", "w": "в", "x": "кс", "y": "й", "z": "з",
}

# Разговорные названия -> то, что реально записано в системе
ALIASES = {
    "медиа гет": "mediaget", "медиагет": "mediaget", "медиа гэт": "mediaget",
    "медиа гет два": "mediaget", "стима": "steam", "стим клиент": "steam",
    "телеграмму": "telegram",
    "стим": "steam", "вк": "vk", "вконтакте": "vk", "телега": "telegram",
    "тг": "telegram", "телеграм": "telegram", "телеграмм": "telegram",
    "дискорд": "discord", "диск": "discord",
    "лолка": "lolka", "lolka": "lolka", "гофкорд": "goofcord", "goofcord": "goofcord",
    "макс": "max", "max": "max", "гудкорд": "goofcord", "гофкорд": "goofcord", "гуфкорд": "goofcord",
    "скайп": "skype", "зум": "zoom", "сигнал": "signal", "вайбер": "viber",
    "майкрософт тимс": "microsoft teams", "тимс": "microsoft teams", "мессенджер": "messenger", "хром": "chrome", "гугл хром": "chrome",
    "яндекс браузер": "yandex", "ворд": "word", "эксель": "excel", "поверпоинт": "powerpoint",
    "фотошоп": "photoshop", "опера": "opera", "фаерфокс": "firefox", "файрфокс": "firefox",
    "эпик": "epic games launcher", "эпик геймс": "epic games launcher",
    "майнкрафт": "minecraft", "обс": "obs studio", "вс код": "visual studio code",
    "вскод": "visual studio code", "питон": "python", "пайтон": "python",
    "скайп": "skype", "зум": "zoom", "стим воркшоп": "steam",
    "пэинт": "paint", "пейнт": "paint", "калькулятор": "calculator",
    "ютуб": "youtube", "вотсап": "whatsapp", "ватсап": "whatsapp",
    "яндекс музыка": "яндекс музыка",
    # Частые огрехи офлайн-распознавания: Vosk слышит русское произношение,
    # а программа называется латиницей.
    "тим": "microsoft teams", "теамс": "microsoft teams",
    "тимс": "microsoft teams", "микрософт тимс": "microsoft teams",
    "фейсит": "faceit", "фейсид": "faceit", "фейсит": "faceit",
    "стим": "steam", "стум": "steam", "зум": "zoom", "зума": "zoom",
    "эксель": "excel", "эксэль": "excel", "ворд": "word", "ворда": "word",
    "телеграмма": "telegram", "телеграму": "telegram",
    # 23.08.2026: просили открывать Telegram и по «телеграм», и по
    # «телеграм десктоп». Люди и Vosk пишут это по-разному: с одной «м»,
    # с двумя, через «десктоп» и даже «декстоп» - всё это одна программа.
    "телеграм": "telegram", "телеграмм": "telegram",
    "телеграмка": "telegram", "телеграммка": "telegram",
    "телеграмку": "telegram", "телеграммку": "telegram",
    "телегу": "telegram", "телеге": "telegram", "телеги": "telegram",
    "телеграм десктоп": "telegram", "телеграм декстоп": "telegram",
    "телеграмм десктоп": "telegram", "телеграмм декстоп": "telegram",
    "телеграмма десктоп": "telegram", "тг десктоп": "telegram",
    "telegram desktop": "telegram", "telegram dekstop": "telegram",
    "telegramm": "telegram", "telergam": "telegram", "telegam": "telegram",
    "телеграмм веб": "telegram веб", "телеграм веб": "telegram веб",
    "хром": "chrome", "хроме": "chrome", "хрома": "chrome",
    "нотпад": "notepad", "блокнотик": "notepad",
    "калькулятор": "calculator", "проводник": "explorer",
}

JUNK_WORDS = {
    "открой", "открыть", "запусти", "запустить", "включи", "включить", "старт",
    "стартуй", "давай", "пожалуйста", "мне", "приложение", "программу", "программа",
    "игру", "игра", "папку", "утилиту", "арсенал", "закрой", "закрыть", "останови",
    "остановить", "заверши", "завершить", "убей", "выключи", "выключить", "вырубить",
}

BLACKLIST_PATTERNS = re.compile(
    r"(unins|uninstall|удал|setup|install|repair|crash|report|error|debug|"
    r"vcredist|vc_redist|redist|dxsetup|directx|dotnet|runtime|helper|updater|"
    r"update\b|readme|license|eula|manual|документац|support|diagnos|benchmark|"
    r"config\b|configurator|cleanup|activat|keygen|patch\b|launcher_helper|"
    r"webview|node\.exe|python\.exe|pythonw|cmd\.exe|regedit|msiexec)", re.IGNORECASE
)

SKIP_DIRS = {
    "windows", "$recycle.bin", "system volume information", "winsxs", "drivers",
    "driverstore", "assembly", "installer", "package cache", "packages", "temp",
    "tmp", "cache", "node_modules", "site-packages", "__pycache__", ".git",
    "appdata\\locallow", "microsoft shared", "windowsapps.old", "recovery",
    "perflogs", "intel", "amd", "nvidia corporation", "symbols",
}

# ============================ ВСТРОЕННОЕ В WINDOWS ============================

BUILTIN_APPS = {
    "блокнот": "notepad", "notepad": "notepad",
    "калькулятор": "calc", "calculator": "calc",
    "paint": "mspaint", "пэинт": "mspaint", "пейнт": "mspaint", "графический редактор": "mspaint",
    "диспетчер задач": "taskmgr", "task manager": "taskmgr",
    "проводник": "explorer", "explorer": "explorer", "мой компьютер": "explorer",
    "этот компьютер": "explorer", "файлы": "explorer",
    "терминал": "wt", "командная строка": "cmd", "cmd": "cmd",
    "powershell": "powershell", "пауэршелл": "powershell",
    "панель управления": "control", "диспетчер устройств": "devmgmt.msc",
    "управление дисками": "diskmgmt.msc", "управление компьютером": "compmgmt.msc",
    "просмотр событий": "eventvwr.msc", "службы": "services.msc",
    "сетевые подключения": "ncpa.cpl", "монитор ресурсов": "resmon",
    "редактор реестра": "regedit", "планировщик заданий": "taskschd.msc",
    "очистка диска": "cleanmgr", "экранная клавиатура": "osk",
    "ножницы": "snippingtool", "часы": "ms-clock:", "будильник": "ms-clock:",
    "таймер": "ms-clock:", "календарь": "outlookcal:", "почта": "outlookmail:",
    "камера": "microsoft.windows.camera:", "фотографии": "ms-photos:",
    "карты": "bingmaps:", "погода": "bingweather:", "магазин": "ms-windows-store:",
    "microsoft store": "ms-windows-store:", "корзина": "shell:RecycleBinFolder",
    "рабочий стол": "shell:Desktop", "загрузки": "shell:Downloads",
    "документы": "shell:Personal",
}

SETTINGS_PAGES = {
    "параметры": "ms-settings:", "настройки": "ms-settings:",
    "bluetooth и устройства": "ms-settings:bluetooth", "блютуз": "ms-settings:bluetooth",
    "блютус": "ms-settings:bluetooth", "bluetooth": "ms-settings:bluetooth",
    "устройства": "ms-settings:connecteddevices", "принтеры": "ms-settings:printers",
    "мышь": "ms-settings:mousetouchpad", "тачпад": "ms-settings:devices-touchpad",
    "клавиатура": "ms-settings:easeofaccess-keyboard",
    "сеть и интернет": "ms-settings:network", "сеть": "ms-settings:network",
    "wi-fi": "ms-settings:network-wifi", "вай фай": "ms-settings:network-wifi",
    "вайфай": "ms-settings:network-wifi", "vpn": "ms-settings:network-vpn",
    "мобильная точка доступа": "ms-settings:network-mobilehotspot",
    "режим полёта": "ms-settings:network-airplanemode",
    "прокси": "ms-settings:network-proxy",
    "персонализация": "ms-settings:personalization", "обои": "ms-settings:personalization-background",
    "фон": "ms-settings:personalization-background", "темы": "ms-settings:themes",
    "цвета": "ms-settings:colors", "экран блокировки": "ms-settings:lockscreen",
    "панель задач": "ms-settings:taskbar", "меню пуск": "ms-settings:personalization-start",
    "шрифты": "ms-settings:fonts",
    "приложения": "ms-settings:appsfeatures", "установленные приложения": "ms-settings:appsfeatures",
    "приложения по умолчанию": "ms-settings:defaultapps",
    "автозагрузка": "ms-settings:startupapps",
    "учётные записи": "ms-settings:accounts", "аккаунты": "ms-settings:accounts",
    "вход": "ms-settings:signinoptions", "пароль": "ms-settings:signinoptions",
    "время и язык": "ms-settings:dateandtime", "дата и время": "ms-settings:dateandtime",
    "язык": "ms-settings:regionlanguage", "регион": "ms-settings:regionformatting",
    "распознавание речи": "ms-settings:speech",
    "игры": "ms-settings:gaming-gamebar", "игровой режим": "ms-settings:gaming-gamemode",
    "специальные возможности": "ms-settings:easeofaccess",
    "конфиденциальность": "ms-settings:privacy", "микрофон": "ms-settings:privacy-microphone",
    "камера доступ": "ms-settings:privacy-webcam",
    "центр обновления": "ms-settings:windowsupdate", "обновление windows": "ms-settings:windowsupdate",
    "обновления": "ms-settings:windowsupdate",
    "система": "ms-settings:about", "о системе": "ms-settings:about",
    "дисплей": "ms-settings:display", "экран": "ms-settings:display",
    "яркость": "ms-settings:display", "звук": "ms-settings:sound",
    "громкость": "ms-settings:apps-volume", "уведомления": "ms-settings:notifications",
    "фокусировка": "ms-settings:quiethours", "питание": "ms-settings:powersleep",
    "электропитание": "ms-settings:powersleep", "батарея": "ms-settings:batterysaver",
    "память": "ms-settings:storagesense", "хранилище": "ms-settings:storagesense",
    "буфер обмена": "ms-settings:clipboard", "удалённый рабочий стол": "ms-settings:remotedesktop",
    "восстановление": "ms-settings:recovery", "активация": "ms-settings:activation",
    "устранение неполадок": "ms-settings:troubleshoot",
    "безопасность windows": "windowsdefender:", "защитник": "windowsdefender:",
}

KNOWN_SITES = {
    "youtube": "https://www.youtube.com", "ютуб": "https://www.youtube.com",
    "вк": "https://vk.com", "вконтакте": "https://vk.com", "vk": "https://vk.com",
    "гугл": "https://www.google.com", "google": "https://www.google.com",
    "яндекс": "https://ya.ru", "yandex": "https://ya.ru",
    "почта": "https://mail.yandex.ru", "gmail": "https://mail.google.com",
    "википедия": "https://ru.wikipedia.org", "wikipedia": "https://ru.wikipedia.org",
    "гитхаб": "https://github.com", "github": "https://github.com",
    "чат гпт": "https://chatgpt.com", "чатгпт": "https://chatgpt.com", "chatgpt": "https://chatgpt.com",
    "твич": "https://www.twitch.tv", "twitch": "https://www.twitch.tv",
    "телеграм веб": "https://web.telegram.org", "авито": "https://www.avito.ru",
    "озон": "https://www.ozon.ru", "алиэкспресс": "https://aliexpress.ru",
    "вайлдберриз": "https://www.wildberries.ru", "кинопоиск": "https://www.kinopoisk.ru",
    "яндекс музыка": "https://music.yandex.ru", "музыка": "https://music.yandex.ru",
    "стим": "https://store.steampowered.com", "хабр": "https://habr.com/ru/",
    "погода сайт": "https://yandex.ru/pogoda", "переводчик": "https://translate.yandex.ru",
    "дискорд веб": "https://discord.com/app", "рутуб": "https://rutube.ru",
    "clickup": "https://app.clickup.com", "кликап": "https://app.clickup.com",
}

PROTECTED_PROCESSES = {
    "system", "system idle process", "csrss.exe", "wininit.exe", "services.exe",
    "lsass.exe", "smss.exe", "winlogon.exe", "svchost.exe", "dwm.exe",
    "fontdrvhost.exe", "registry", "memory compression", "python.exe", "pythonw.exe",
}


# ============================ УТИЛИТЫ ============================


def transliterate(text):
    return "".join(RU_TO_EN.get(char, char) for char in text.lower())


def reverse_transliterate(text):
    result = text.lower()
    for latin, cyrillic in EN_TO_RU.items():
        result = result.replace(latin, cyrillic)
    return result


def normalize(text):
    text = (text or "").lower().replace("ё", "е")
    text = re.sub(r"[_\-\.,!?:;\"'()\[\]]+", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# ==================== РУССКОЕ ЗВУЧАНИЕ ЛАТИНСКИХ НАЗВАНИЙ ====================
#
# Русская модель распознавания пишет только кириллицей и латиницу выдать не
# может в принципе: «MediaJet» она слышит как «мине держит». Поэтому каждое
# латинское название надо ЗАРАНЕЕ озвучить по-русски - и не одним способом:
# человек говорит «медиа джет», «мидиаджет», «медиажет», «рокстар геймс
# лаунчер». Чем больше вариантов звучания мы знаем, тем чаще программа
# узнаётся с первого раза, как бы её ни назвали.

_ЛАТ_В_РУС = {
    "a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г",
    "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л", "m": "м", "n": "н",
    "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у",
    "v": "в", "w": "в", "x": "кс", "y": "и", "z": "з",
}

# Сочетания букв, которые звучат не по одной букве.
_СОЧЕТАНИЯ = (
    ("tion", "шн"), ("sion", "жн"), ("ture", "чер"), ("cc", "кс"),
    ("ck", "к"), ("sch", "ш"), ("sh", "ш"), ("ch", "ч"), ("ph", "ф"),
    ("th", "т"), ("gh", "г"), ("wh", "в"), ("qu", "кв"), ("kn", "н"),
    ("wr", "р"), ("oo", "у"), ("ee", "и"), ("ea", "и"), ("ie", "и"),
    ("ei", "эй"), ("ai", "эй"), ("ay", "эй"), ("ey", "ей"), ("oy", "ой"),
    ("oa", "оу"), ("ou", "ау"), ("au", "ау"), ("ue", "ью"),
)


def _озвучить_слово(слово, ай=True, конечное_е=False, мягкое_дж=False,
                     ч_как_х=False):
    """
    Один вариант русского звучания латинского слова.

    ай=True       - буква «y» читается как «ай» (skype -> скайп).
    конечное_е=True - не глотать «e» на конце (chrome -> хроме).
    мягкое_дж=True - «j» звучит как «ж» (mediajet -> медиажет).
    ч_как_х=True  - «ch» звучит как «х» (chrome -> хром).
    """
    слово = (слово or "").lower()
    if not слово:
        return ""
    if not re.search(r"[a-z]", слово):
        return слово                      # кириллица - озвучивать нечего
    итог = []
    позиция = 0
    длина = len(слово)
    while позиция < длина:
        кусок = None
        for лат, рус in _СОЧЕТАНИЯ:
            if слово.startswith(лат, позиция):
                if ч_как_х and лат == "ch":
                    рус = "х"
                кусок = рус
                позиция += len(лат)
                break
        if кусок is not None:
            итог.append(кусок)
            continue
        символ = слово[позиция]
        следующий = слово[позиция + 1] if позиция + 1 < длина else ""
        позиция += 1
        if символ == "c":
            итог.append("с" if следующий in "eiy" else "к")
        elif символ == "g":
            итог.append("дж" if следующий in "ey" else "г")
        elif символ == "y":
            if ай and (позиция == длина or следующий not in "aeiouy"):
                итог.append("ай")
            else:
                итог.append("и")
        elif символ == "j":
            итог.append("ж" if мягкое_дж else "дж")
        elif символ == "e":
            if позиция == длина and not конечное_е and длина > 3:
                continue                  # немое «е»: chrome -> хром
            итог.append("е")
        elif символ == "w":
            итог.append("в")
        elif символ in _ЛАТ_В_РУС:
            итог.append(_ЛАТ_В_РУС[символ])
        # цифры, точки, скобки просто выбрасываем
    звук = "".join(итог)
    звук = re.sub(r"(.)\1+", r"\1", звук)  # двойные буквы не тянутся
    return звук


_звук_кэш = {}
_звук_кэш_lock = threading.Lock()


def варианты_произношения(название, предел=12, с_отдельными_словами=True):
    """
    Как это название звучит по-русски - несколько вариантов.

    Для «MediaJet» вернёт «медиаджет», «медиа джет», «медиажет» и родственные
    написания. Именно по ним узнаётся услышанная фраза: сравниваем русское
    звучание с русским звучанием, а не кириллицу с латиницей (такое сравнение
    никогда не даёт совпадения - в этом и была причина «не нашёл»).
    """
    основа = normalize(str(название))
    if not основа:
        return []
    ключ_кэша = (основа, предел, bool(с_отдельными_словами))
    with _звук_кэш_lock:
        готово = _звук_кэш.get(ключ_кэша)
    if готово is not None:
        return list(готово)

    слова = [слово for слово in основа.split() if слово]
    варианты = []

    def добавить(значение):
        значение = re.sub(r"\s+", " ", str(значение)).strip()
        if len(значение) < 3 or значение in варианты:
            return
        варианты.append(значение)
        # «плэйер» и «плеер» - одно и то же слово: слух пишет по-разному.
        простое = значение.replace("эй", "е").replace("йе", "е")
        if простое != значение and len(простое) >= 3 and простое not in варианты:
            варианты.append(простое)

    режимы = (
        {"ай": True},                                  # самый частый случай
        {"ай": False},
        {"ай": True, "ч_как_х": True},
        {"ай": True, "конечное_е": True},
        {"ай": True, "мягкое_дж": True},
        {"ай": False, "мягкое_дж": True},
    )
    for режим in режимы:
        по_словам = [_озвучить_слово(слово, **режим) for слово in слова]
        по_словам = [звук for звук in по_словам if звук]
        if not по_словам:
            continue
        добавить(" ".join(по_словам))                  # «медиа джет»
        добавить("".join(по_словам))                   # «медиаджет»
        if len(варианты) >= предел:
            break

    # Отдельные слова длинного названия: «google chrome» человек часто
    # называет просто «хром», а «windows media player» - «плеер». Ставим их
    # до редких вариантов, чтобы они не отсекались пределом.
    if с_отдельными_словами and len(слова) > 1:
        for слово in sorted(слова, key=len, reverse=True):
            if len(слово) < 5:
                continue
            добавить(_озвучить_слово(слово))
            добавить(_озвучить_слово(слово, ч_как_х=True))

    # Побуквенный вариант: он грубее, но иногда совпадает лучше
    # («faceit» -> «фацеит»).
    try:
        побуквенно = re.sub(r"(.)\1+", r"\1", reverse_transliterate(основа))
        добавить(побуквенно)
        добавить(побуквенно.replace(" ", ""))
    except Exception:
        pass
    # Название без пробелов - тоже отдельное звучание.
    добавить(основа.replace(" ", ""))

    варианты = варианты[:предел]
    with _звук_кэш_lock:
        _звук_кэш[ключ_кэша] = list(варианты)
    return варианты


def _звуковые_формы(текст):
    """
    Во что может превратиться услышанная фраза.

    Берём куски по 4, 3, 2 и 1 слову и приводим каждый к русскому звучанию.
    Лишние слова («открой», «пожалуйста», «у меня») так не мешают: нужное
    название всё равно попадёт в один из кусков.
    """
    слова = [слово for слово in normalize(текст).split() if слово]
    if not слова:
        return []
    формы = []
    for длина in range(min(4, len(слова)), 0, -1):
        for начало in range(0, len(слова) - длина + 1):
            кусок = " ".join(слова[начало:начало + длина])
            if len(кусок) < 3:
                continue
            if re.search(r"[a-z]", кусок):
                # услышано латиницей - сравнивать надо с русским звучанием
                источники = варианты_произношения(кусок, предел=4)
            else:
                источники = [кусок]
            for форма in источники:
                for вид in (форма, форма.replace(" ", "")):
                    if len(вид) >= 4 and вид not in формы:
                        формы.append(вид)
    return формы


_звуковой_индекс = {"count": -1, "items": [], "по_буквам": {}, "точные": {}}
_звуковой_индекс_lock = threading.Lock()


def _построить_звуковой_индекс(database, cache=True):
    """Список «русское звучание -> название» - считается один раз на базу."""
    count = len(database)
    global _звуковой_индекс
    with _звуковой_индекс_lock:
        if (_звуковой_индекс.get("source") is database
                and _звуковой_индекс["count"] == count):
            return _звуковой_индекс
        items = []
        по_буквам = {}
        точные = {}
        for key, entry in database.items():
            приоритет = int((entry or {}).get("priority", 50))
            полные = {вариант.replace(" ", "") for вариант in
                      варианты_произношения(key, предел=10,
                                             с_отдельными_словами=False)}
            for вариант in варианты_произношения(key, предел=10):
                компакт = вариант.replace(" ", "")
                if len(компакт) < 3:
                    continue
                номер = len(items)
                items.append((компакт, key, приоритет,
                              компакт not in полные))
                # ключ ведра: первая буква и примерная длина. Так поиск
                # смотрит сотни записей вместо десятков тысяч.
                по_буквам.setdefault((компакт[0], len(компакт) // 2),
                                     []).append(номер)
                прошлое = точные.get(компакт)
                if прошлое is None or прошлое[1] < приоритет:
                    точные[компакт] = (key, приоритет)
        # Уже начатый поиск продолжает читать прежний снимок.
        result = dict(source=database, count=count, items=items,
                                по_буквам=по_буквам, точные=точные, token=object())
        if cache:
            _звуковой_индекс = result
        return result


_скелет_кэш = {}
_скелет_lock = threading.Lock()


def _скелет(слово):
    """
    Слово без гласных: «фэйсэд» -> «фсд», «faceit» -> «фст».

    Слух чаще всего путает именно гласные, а согласные слышит верно.
    Поэтому совпадение согласных - сильный признак того же названия.
    """
    слово = str(слово).lower()
    with _скелет_lock:
        готово = _скелет_кэш.get(слово)
    if готово is not None:
        return готово
    гласные = "аеёиоуыэюяйaeiouy"
    звонкие = {"д": "т", "б": "п", "з": "с", "ж": "ш", "г": "к", "в": "ф"}
    итог = "".join(звонкие.get(символ, символ) for символ in слово
                   if символ not in гласные)
    with _скелет_lock:
        if len(_скелет_кэш) > 300000:
            _скелет_кэш.clear()
        _скелет_кэш[слово] = итог
    return итог


def _похожи_буквы(левое, правое, порог=0.5):
    """
    Дешёвая проверка перед сравнением: есть ли у строк общие буквы.

    Настоящее сравнение (difflib) на паре длинных слов стоит около 0.1 мс,
    и на компьютере с десятком тысяч программ это секунды. Проверка по
    набору букв отсекает заведомо разные слова в сто раз быстрее.
    """
    набор_л = set(левое)
    набор_п = set(правое)
    if not набор_л or not набор_п:
        return False
    общих = len(набор_л & набор_п)
    return общих >= порог * max(len(набор_л), len(набор_п))


def _балл_звучания(форма, компакт, приоритет, скелет_формы=None, слабое=False):
    """
    Насколько услышанное похоже на конкретное звучание названия.

    Вхождение короткого куска в длинное название засчитываем только при
    сравнимой длине: иначе «мине» находило бы «Minecraft» вместо MediaJet.
    """
    if форма == компакт:
        return 100.0
    if not _ratio_possible(форма, компакт, len(компакт), FUZZ_FLOOR):
        return 0.0
    if not _похожи_буквы(форма, компакт):
        return 0.0
    короткая = min(len(форма), len(компакт))
    длинная = max(len(форма), len(компакт))
    вхождение = (форма.startswith(компакт) or компакт.startswith(форма)
                 or форма in компакт or компакт in форма)
    if вхождение and короткая >= 4 and короткая / длинная >= 0.5:
        балл = 92.0 if (форма.startswith(компакт) or компакт.startswith(форма)) else 89.0
    else:
        балл = float(_ratio(форма, компакт))
        # гласные расслышаны неверно, согласные - верно: «фэйсэд» и «фейсит»
        if скелет_формы is None:
            скелет_формы = _скелет(форма)
        скелет_ключа = _скелет(компакт)
        if len(скелет_формы) >= 3 and len(скелет_ключа) >= 3:
            if скелет_формы == скелет_ключа and балл >= 45:
                балл = max(балл, 88.0)
            elif (len(скелет_формы) >= 5 and len(скелет_ключа) >= 5
                    and балл >= 55
                    and _ratio(скелет_формы, скелет_ключа) >= 80):
                балл = max(балл, 84.0)
    if слабое:
        # Отдельное слово длинного названия («нвидиа» из «nvidia control
        # panel») засчитываем только при почти точном совпадении, иначе оно
        # перетягивает на себя чужие команды.
        if балл < 94:
            return 0.0
    if балл < 78:
        return 0.0
    return балл + min(приоритет, 95) / 20.0


_звук_результат = {}
_звук_результат_lock = threading.Lock()


def найти_по_звучанию(текст, порог=78, *, database=None):
    """
    Ищет программу по русскому звучанию услышанной фразы.

    Возвращает (название в базе, схожесть). Это главный путь для названий
    латиницей: «медиа джет», «рокстар геймс лаунчер», «фейсит», «хром».
    """
    цель = clean_target_name(текст)
    if not цель:
        return None, 0
    if database is None:
        with _db_lock:
            database = apps_db
    if not database:
        return None, 0
    индекс = _построить_звуковой_индекс(database)
    ключ_кэша = (индекс["token"], цель, порог)
    with _звук_результат_lock:
        готово = _звук_результат.get(ключ_кэша)
    if готово is not None:
        return готово
    items = индекс["items"]
    формы = _звуковые_формы(цель)
    if not items or not формы:
        return None, 0

    # Точное совпадение звучания - самый частый и самый быстрый случай:
    # словарь распознавания состоит из этих же вариантов.
    for форма in формы:
        точное = индекс["точные"].get(форма)
        if точное:
            итог = (точное[0], 100)
            _запомнить_звук(ключ_кэша, итог)
            return итог

    лучший_ключ, лучший_балл = None, 0.0
    ведра = индекс["по_буквам"]
    # Ограничение на объём сравнений: на компьютере с десятком тысяч программ
    # полный перебор занимал бы секунды. Как только нашли уверенное
    # совпадение - выходим, а на «непонятном» слове укладываемся в бюджет.
    бюджет = 6000
    потрачено = 0
    for форма in формы[:16]:
        скелет_формы = _скелет(форма)
        полоса = len(форма) // 2
        номера = []
        for соседняя in (полоса, полоса - 1, полоса + 1):
            номера.extend(ведра.get((форма[0], соседняя), ()))
        for номер in номера:
            потрачено += 1
            if потрачено > бюджет:
                break
            компакт, ключ, приоритет, слабое = items[номер]
            балл = _балл_звучания(форма, компакт, приоритет, скелет_формы,
                                  слабое)
            if балл > лучший_балл:
                лучший_ключ, лучший_балл = ключ, балл
                if лучший_балл >= 96:
                    break
        if лучший_балл >= 96 or потрачено > бюджет:
            break
    if лучший_ключ and лучший_балл >= порог:
        итог = (лучший_ключ, int(min(лучший_балл, 100)))
        _запомнить_звук(ключ_кэша, итог)
        return итог

    # Не нашли по первой букве (её как раз чаще всего и путает слух) -
    # один проход по всему списку с дешёвым отсечением по длине.
    if len(items) <= 15000 and лучший_балл < порог:
        for форма in формы[:6]:
            скелет_формы = _скелет(форма)
            for компакт, ключ, приоритет, слабое in items:
                if not _ratio_possible(форма, компакт, len(компакт), FUZZ_FLOOR):
                    continue
                балл = _балл_звучания(форма, компакт, приоритет, скелет_формы,
                                      слабое)
                if балл > лучший_балл:
                    лучший_ключ, лучший_балл = ключ, балл
    итог = ((лучший_ключ, int(min(лучший_балл, 100)))
            if лучший_ключ and лучший_балл >= порог else (None, 0))
    _запомнить_звук(ключ_кэша, итог)
    return итог


def _запомнить_звук(ключ, итог):
    with _звук_результат_lock:
        if len(_звук_результат) > 400:
            _звук_результат.clear()
        _звук_результат[ключ] = итог


def имена_для_словаря(предел=2000):
    """
    Слова для офлайн-распознавания: названия программ с этого компьютера.

    Нужны Vosk как подсказка: со списком знакомых слов он ошибается в разы
    реже. Берём только слова длиной от трёх букв, без цифр и мусора.
    """
    слова = set()
    try:
        with _db_lock:
            ключи = list(apps_db)
    except Exception:
        ключи = []
    for ключ in ключи:
        for слово in re.split(r"[^\wа-яё]+", str(ключ).lower()):
            if len(слово) < 3 or слово.isdigit():
                continue
            if слово in ("exe", "lnk", "msi", "app", "програм", "файл"):
                continue
            слова.add(слово)
            if len(слова) >= предел:
                return sorted(слова)
    return sorted(слова)


# Слова, которые человек говорит перед названием программы. С ними Vosk
# слышит фразу целиком, а не отдельные слова.
# Только два самых частых глагола: каждый лишний глагол умножает словарь
# в разы и замедляет распознавание. Остальные глаголы Vosk и так знает.
ГЛАГОЛЫ_ДЛЯ_СЛОВАРЯ = ("открой", "закрой")


def названия_латиницей(предел=600):
    """
    Названия программ так, как они записаны на диске: MediaJet, Steam.

    Нужны английской модели распознавания: она слышит английские слова и
    узнаёт названия точно, без русских искажений.
    """
    имена = set()
    try:
        with _db_lock:
            ключи = sorted(apps_db, key=lambda k: -int(
                (apps_db.get(k) or {}).get("priority", 50)))
    except Exception:
        ключи = []
    for ключ in ключи:
        имя = normalize(str(ключ))
        if len(имя) < 2:
            continue
        имена.add(имя)
        for слово in имя.split():
            if len(слово) >= 3:
                имена.add(слово)
        if len(имена) >= предел:
            break
    return sorted(имена)


def фразы_для_словаря(предел=6000, программ=1000, вариантов=3):
    """
    Готовые фразы для офлайн-распознавания: «открой медиа джет» и подобные.

    Зачем именно фразы. Vosk с русской моделью не умеет писать латиницей:
    «MediaJet» он слышит как «мине держит», «Promoutil» - как «промоутил».
    Если дать ему такие названия ЗАРАНЕЕ (русскими буквами, в нескольких
    вариантах звучания и вместе с глаголом), он узнаёт их точно - и
    программа находится с первого раза.
    """
    фразы = set()
    try:
        with _db_lock:
            все_ключи = list(apps_db)

        def важность(ключ):
            # Названия латиницей - в первую очередь: именно их русская
            # модель не может написать и путает. Русские названия она и так
            # знает, поэтому они в конце очереди.
            латиница = 1 if re.search(r"[a-z]", str(ключ)) else 0
            приоритет = int((apps_db.get(ключ) or {}).get("priority", 50))
            return (-латиница, -приоритет, len(str(ключ)))

        ключи = sorted(все_ключи, key=важность)[:программ]
    except Exception:
        ключи = []
    for ключ in ключи:
        имя = normalize(str(ключ))
        if len(имя) < 3:
            continue
        варианты = варианты_произношения(имя, предел=вариантов)
        if имя not in варианты:
            варианты.append(имя)
        for вариант in варианты:
            if len(вариант) < 3:
                continue
            фразы.add(вариант)
            for глагол in ГЛАГОЛЫ_ДЛЯ_СЛОВАРЯ:
                фразы.add(глагол + " " + вариант)
            if len(фразы) >= предел:
                return sorted(фразы)
    return sorted(фразы)


def подсказать_приложение(текст, порог=60):
    """
    Есть ли во фразе название программы с этого компьютера.

    Возвращает (имя, схожесть). Сначала сравниваем русское звучание фразы с
    русским звучанием названий («медиа джет» и «мине держит» -> MediaJet),
    потом обычный поиск по базе. Нужно распознаванию: из двух вариантов
    услышанного выбираем тот, где название программы узнаётся лучше.
    """
    if not текст:
        return None, 0
    try:
        цель = clean_target_name(текст)
    except Exception:
        цель = str(текст).strip().lower()
    if not цель:
        return None, 0
    звук_имя, звук_схожесть = None, 0
    try:
        звук_имя, звук_схожесть = найти_по_звучанию(цель, порог=max(70, порог))
    except Exception:
        звук_имя, звук_схожесть = None, 0
    if звук_имя and звук_схожесть >= 84:
        # Уверенно узнали по русскому звучанию - дальше перебирать куски
        # фразы незачем, это только время.
        return звук_имя, int(звук_схожесть)
    кандидаты = list(цель.split())
    try:
        with _db_lock:
            размер_базы = len(apps_db)
    except Exception:
        размер_базы = 0
    # На компьютере с тысячами программ перебирать все куски фразы долго:
    # длинные куски информативнее, поэтому на большой базе смотрим первые.
    предел_кусков = 6 if размер_базы > 4000 else 200
    просмотрено = 0
    # «открой яндекс музыку» - проверяем и всю фразу, и слова по отдельности
    for длина in range(len(кандидаты), 0, -1):
        for начало in range(0, len(кандидаты) - длина + 1):
            if просмотрено >= предел_кусков:
                break
            просмотрено += 1
            кусок = " ".join(кандидаты[начало:начало + длина])
            if len(кусок) < 3:
                continue
            try:
                entry, score = resolve_app(кусок, threshold=порог,
                                           по_звучанию=False)
            except Exception:
                continue
            if entry:
                # Возвращаем название программы так, как она записана в базе
                # («блокнот», «teams»), а не кусок фразы и не имя файла:
                # человеку надо услышать понятное слово.
                имя = None
                with _db_lock:
                    for ключ, значение in apps_db.items():
                        if значение is entry:
                            имя = ключ
                            break
                if not имя:
                    имя = os.path.splitext(os.path.basename(
                        str(entry.get("target", ""))))[0]
                if звук_имя and звук_схожесть > int(score):
                    return звук_имя, int(звук_схожесть)
                return (имя or кусок), int(score)
    if звук_имя:
        return звук_имя, int(звук_схожесть)
    return None, 0


def исправить_названия(текст):
    """
    Приводит услышанные слова к именам программ с этого компьютера.

    Умеет три вещи:
      * «телеграмму» -> telegram (падежи и огрехи слуха);
      * «медиаджет» / «медиа джет» / «мине держит» -> mediajet (русское
        звучание латинского названия);
      * «рокстар геймс лаунчер» -> Rockstar Games Launcher (составные имена).

    Меняем только то, что уверенно узнаётся как название программы, иначе
    можно испортить живую фразу.
    """
    if not текст:
        return текст
    try:
        with _db_lock:
            есть_база = bool(apps_db)
    except Exception:
        есть_база = False
    if not есть_база:
        return текст

    слова = str(текст).split()
    готовые = []
    позиция = 0
    while позиция < len(слова):
        найдено = False
        # Глаголы и служебные слова не трогаем и не склеиваем с названием:
        # иначе «открой медиа джет» превращалось просто в «mediajet» и
        # команда теряла смысл.
        if normalize(re.sub(r"[^\wа-яё-]", "", слова[позиция].lower())) in JUNK_WORDS:
            готовые.append(слова[позиция])
            позиция += 1
            continue
        # Пробуем куски из трёх, двух и одного слова: названия программ
        # бывают составными («microsoft teams», «rockstar games launcher»).
        for длина in (3, 2, 1):
            if позиция + длина > len(слова):
                continue
            кусок = " ".join(слова[позиция:позиция + длина])
            чистое = normalize(re.sub(r"[^\wа-яё\s-]", "", кусок.lower()))
            if len(чистое.replace(" ", "")) < 4:
                continue
            замена = None
            try:
                порог = config.app_threshold("correct")
                имя, схожесть = найти_по_звучанию(чистое, порог=порог)
                if имя and схожесть >= порог:
                    замена = имя
            except Exception:
                замена = None
            if замена:
                готовые.append(замена)
                позиция += длина
                найдено = True
                break
        if найдено:
            continue
        слово = слова[позиция]
        позиция += 1
        чистое = normalize(re.sub(r"[^\wа-яё-]", "", слово.lower()))
        if len(чистое) < 3:
            готовые.append(слово)
            continue
        # голосовые огрехи: «телеграмму» -> «телеграм» -> telegram
        замена = None
        for вариант in (чистое, _stem(чистое)):
            if вариант in ALIASES:
                замена = ALIASES[вариант]
                break
        готовые.append(замена or слово)
    return " ".join(готовые)


def clean_target_name(query):
    words = [w for w in normalize(query).split() if w not in JUNK_WORDS]
    return " ".join(words).strip()


# для совместимости со старым кодом
clean_close_target_name = clean_target_name


def _ratio(left, right):
    if fuzz is not None:
        return max(fuzz.token_set_ratio(left, right), fuzz.ratio(left, right))
    left_sorted = " ".join(sorted(left.split()))
    right_sorted = " ".join(sorted(right.split()))
    return int(max(
        difflib.SequenceMatcher(None, left, right).ratio(),
        difflib.SequenceMatcher(None, left_sorted, right_sorted).ratio(),
    ) * 100)


def _ratio_possible(left, right, left_len=None, floor=FUZZ_FLOOR):
    """
    Дешёвая проверка: может ли эта пара вообще дать нужную схожесть.

    Посимвольная схожесть не бывает выше 2*min/(сумма), но token_set_ratio
    сравнивает ещё и «лишнее» из более длинной строки с собой - а это
    всегда 100. Значит, если короткая строка целиком входит в длинную,
    пара может дать любой балл и её обязательно надо посчитать.
    Иначе пары с очень разной длиной отбрасываем: результат поиска
    не меняется, а самая дорогая операция не выполняется.
    """
    left_len = len(left) if left_len is None else left_len
    right_len = len(right)
    if not left_len or not right_len:
        return False
    if left_len > right_len:
        left, right, left_len, right_len = right, left, right_len, left_len
    if left in right:
        return True
    return (200.0 * left_len / (left_len + right_len)) >= floor


def _is_junk(name):
    return bool(BLACKLIST_PATTERNS.search(name)) or len(name) < 2


def _register(db, name, target, kind="file", priority=50):
    key = normalize(name)
    if not key or _is_junk(key):
        return
    existing = db.get(key)
    if existing and existing.get("priority", 0) >= priority:
        return
    db[key] = {"target": target, "kind": kind, "priority": priority}


# ============================ СКАНЕРЫ ============================


def _fixed_drives():
    if not IS_WINDOWS:
        return []
    drives = []
    try:
        get_type = ctypes.windll.kernel32.GetDriveTypeW
    except Exception:
        get_type = None
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if not os.path.exists(root):
            continue
        if get_type is not None:
            try:
                if get_type(ctypes.c_wchar_p(root)) != 3:   # 3 = DRIVE_FIXED
                    continue
            except Exception:
                pass
        drives.append(root)
    return drives


def scan_start_apps():
    """Все приложения меню Пуск, включая UWP из Microsoft Store."""
    found = {}
    if not IS_WINDOWS:
        return found
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=45,
            **_тихий_запуск(),
        )
        data = json.loads(completed.stdout or "[]")
        if isinstance(data, dict):
            data = [data]
        for item in data:
            name = (item.get("Name") or "").strip()
            app_id = (item.get("AppID") or "").strip()
            if not name or not app_id:
                continue
            _register(found, name, f"shell:AppsFolder\\{app_id}", "shell", 95)
    except Exception:
        pass
    return found


def scan_start_menu():
    found = {}
    roots = [
        os.path.join(os.environ.get("ProgramData", ""), r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs"),
    ]
    for root_dir in roots:
        if not root_dir or not os.path.isdir(root_dir):
            continue
        for root, _dirs, files in os.walk(root_dir):
            for file_name in files:
                if file_name.lower().endswith((".lnk", ".url", ".appref-ms")):
                    base = os.path.splitext(file_name)[0]
                    _register(found, base, os.path.join(root, file_name), "file", 90)
    return found


def scan_app_paths():
    found = {}
    if winreg is None:
        return found
    accesses = (
        winreg.KEY_READ,
        winreg.KEY_READ | getattr(winreg, "KEY_WOW64_32KEY", 0),
        winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0),
    )
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for access in accesses:
            try:
                key = winreg.OpenKey(
                    hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths", 0, access
                )
            except OSError:
                continue
            index = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(key, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(key, subkey_name, 0, access) as subkey:
                        value, _type = winreg.QueryValueEx(subkey, None)
                    if value:
                        name = re.sub(r"\.exe$", "", subkey_name, flags=re.IGNORECASE)
                        _register(found, name, value.strip('"'), "file", 80)
                except OSError:
                    continue
    return found


def scan_uninstall_keys():
    found = {}
    if winreg is None:
        return found
    locations = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, path in locations:
        try:
            key = winreg.OpenKey(hive, path)
        except OSError:
            continue
        index = 0
        while True:
            try:
                subkey_name = winreg.EnumKey(key, index)
            except OSError:
                break
            index += 1
            try:
                with winreg.OpenKey(key, subkey_name) as subkey:
                    def read(field):
                        try:
                            return winreg.QueryValueEx(subkey, field)[0]
                        except OSError:
                            return ""
                    display_name = str(read("DisplayName") or "").strip()
                    if not display_name:
                        continue
                    icon = str(read("DisplayIcon") or "").split(",")[0].strip('" ')
                    location = str(read("InstallLocation") or "").strip('" ')
                    exe_path = ""
                    if icon.lower().endswith(".exe") and os.path.isfile(icon):
                        exe_path = icon
                    elif location and os.path.isdir(location):
                        exe_path = _best_exe_in(location)
                    if exe_path:
                        _register(found, display_name, exe_path, "file", 70)
            except OSError:
                continue
    return found


def _best_exe_in(folder):
    best, best_size = "", 0
    try:
        for entry in os.scandir(folder):
            if entry.is_file() and entry.name.lower().endswith(".exe"):
                if _is_junk(entry.name.lower()):
                    continue
                try:
                    size = entry.stat().st_size
                except OSError:
                    size = 0
                if size > best_size:
                    best, best_size = entry.path, size
    except OSError:
        pass
    return best


def _steam_roots():
    roots = []
    if winreg is not None:
        for hive, path, field in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        ):
            try:
                with winreg.OpenKey(hive, path) as key:
                    value = winreg.QueryValueEx(key, field)[0]
                if value:
                    value = value.replace("/", "\\")
                    if value not in roots:
                        roots.append(value)
            except OSError:
                continue
    for drive in _fixed_drives() or ["C:\\"]:
        for candidate in (
            os.path.join(drive, "Program Files (x86)", "Steam"),
            os.path.join(drive, "Program Files", "Steam"),
            os.path.join(drive, "Steam"),
            os.path.join(drive, "Games", "Steam"),
        ):
            if os.path.isdir(candidate) and candidate not in roots:
                roots.append(candidate)
    return roots


def scan_steam_games():
    found = {}
    libraries = list(_steam_roots())
    for root in list(libraries):
        vdf = os.path.join(root, "steamapps", "libraryfolders.vdf")
        if not os.path.isfile(vdf):
            continue
        try:
            with open(vdf, "r", encoding="utf-8", errors="ignore") as handle:
                content = handle.read()
            for path in re.findall(r'"path"\s+"([^"]+)"', content, re.IGNORECASE):
                clean = path.replace("\\\\", "\\")
                if clean not in libraries:
                    libraries.append(clean)
        except OSError:
            pass
    for library in libraries:
        apps_dir = os.path.join(library, "steamapps")
        if not os.path.isdir(apps_dir):
            continue
        try:
            entries = os.listdir(apps_dir)
        except OSError:
            continue
        for file_name in entries:
            if not (file_name.startswith("appmanifest_") and file_name.endswith(".acf")):
                continue
            try:
                with open(os.path.join(apps_dir, file_name), "r", encoding="utf-8", errors="ignore") as handle:
                    content = handle.read()
                name_match = re.search(r'"name"\s+"([^"]+)"', content, re.IGNORECASE)
                id_match = re.search(r'"appid"\s+"(\d+)"', content, re.IGNORECASE)
                if not (name_match and id_match):
                    continue
                game = name_match.group(1)
                uri = f"steam://rungameid/{id_match.group(1)}"
                key = normalize(game)
                if key:
                    db_entry = {"target": uri, "kind": "uri", "priority": 92}
                    found[key] = db_entry
                    found.setdefault(normalize(reverse_transliterate(game)), db_entry)
            except OSError:
                continue
    _register(found, "steam", "steam://open/main", "uri", 60)
    return found


def scan_epic_games():
    found = {}
    manifests = os.path.join(
        os.environ.get("ProgramData", "C:\\ProgramData"),
        r"Epic\EpicGamesLauncher\Data\Manifests",
    )
    if not os.path.isdir(manifests):
        return found
    try:
        files = [f for f in os.listdir(manifests) if f.endswith(".item")]
    except OSError:
        return found
    for file_name in files:
        try:
            with open(os.path.join(manifests, file_name), "r", encoding="utf-8", errors="ignore") as handle:
                data = json.load(handle)
            name = data.get("DisplayName")
            app_name = data.get("AppName")
            namespace = data.get("CatalogNamespace", "")
            item = data.get("CatalogItemId", "")
            if name and app_name:
                uri = (
                    "com.epicgames.launcher://apps/"
                    f"{namespace}%3A{item}%3A{app_name}?action=launch&silent=true"
                )
                _register(found, name, uri, "uri", 88)
        except Exception:
            continue
    return found


def scan_drives(deep=True):
    """Обход всех фиксированных дисков в поисках exe и ярлыков."""
    found = {}
    user_profile = os.environ.get("USERPROFILE", "")
    local_appdata = os.environ.get("LOCALAPPDATA", "")

    program_files = [os.environ.get("PROGRAMFILES", ""),
                     os.environ.get("PROGRAMFILES(X86)", ""),
                     os.environ.get("PROGRAMW6432", "")]
    priority_roots = [
        (os.path.join(user_profile, "Desktop"), 6, 85),
        (os.path.join(user_profile, "OneDrive", "Desktop"), 6, 85),
        (os.path.join(user_profile, "OneDrive", "Рабочий стол"), 6, 85),
        (os.path.join(user_profile, "Рабочий стол"), 6, 85),
        (os.path.join(user_profile, "Downloads"), 4, 55),
        (os.path.join(user_profile, "Загрузки"), 4, 55),
        (os.path.join(local_appdata, "Programs"), 6, 75),
        (os.path.join(local_appdata, r"Microsoft\WindowsApps"), 2, 75),
        (os.path.join(os.environ.get("APPDATA", ""), "Programs"), 4, 70),
        (os.path.join(os.environ.get("PUBLIC", r"C:\Users\Public"), "Desktop"), 4, 70),
        (os.path.join(os.environ.get("ProgramData", ""), "Microsoft",
                      "Windows", "Start Menu", "Programs"), 6, 80),
    ]
    # Стандартные папки программ: их адрес на другом компьютере может быть
    # другим (диск D, своя папка), поэтому берём из переменных Windows.
    for корень in program_files:
        if корень and os.path.isdir(корень):
            priority_roots.append((корень, 5, 65))
    for root_dir, depth, priority in priority_roots:
        if root_dir and os.path.isdir(root_dir):
            found.update(_walk(root_dir, depth, priority))

    if not deep:
        return found

    for drive in _fixed_drives():
        for folder in ("Program Files", "Program Files (x86)", "Games", "Игры",
                       "Apps", "Programs", "Portable", "Soft", "Софт",
                       "My Games", "XboxGames", "SteamLibrary", "Launchers",
                       "Установленные программы"):
            path = os.path.join(drive, folder)
            if os.path.isdir(path):
                found.update(_walk(path, 5, 60))
        # второй проход по диску целиком: игры и портативные программы
        # лежат где угодно, в том числе в корне
        found.update(_walk(drive, 3, 45, root_only_dirs=True))
    return found


def _walk(start, max_depth, priority, root_only_dirs=False):
    found = {}
    start = os.path.abspath(start)
    base_depth = start.rstrip(os.sep).count(os.sep)
    for root, dirs, files in os.walk(start, topdown=True):
        lowered = root.lower()
        if any(skip in lowered for skip in SKIP_DIRS):
            dirs[:] = []
            continue
        if root.rstrip(os.sep).count(os.sep) - base_depth >= max_depth:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and not d.startswith("$")]
        if root_only_dirs and root == start:
            files = []
        for file_name in files:
            lower_name = file_name.lower()
            if not lower_name.endswith((".exe", ".lnk")):
                continue
            base = os.path.splitext(file_name)[0]
            if _is_junk(base.lower()):
                continue
            _register(found, base, os.path.join(root, file_name), "file", priority)
    return found


# ============================ ИНДЕКС ============================


def _build_index(deep=True):
    database = {}
    for source in (
        scan_uninstall_keys, scan_app_paths, scan_start_menu,
        scan_epic_games, scan_start_apps, scan_steam_games,
    ):
        try:
            partial = source()
        except Exception as exc:
            print(f"[Индексатор] {source.__name__}: {exc}")
            continue
        for key, value in partial.items():
            if key not in database or database[key]["priority"] < value["priority"]:
                database[key] = value
    try:
        for key, value in scan_drives(deep=deep).items():
            if key not in database or database[key]["priority"] < value["priority"]:
                database[key] = value
    except Exception as exc:
        print(f"[Индексатор] обход диска: {exc}")
    return database


def _метка_компьютера():
    """
    «Подпись» этого компьютера: имя и список дисков.

    База приложений лежит рядом с программой, поэтому её легко перенести на
    другой компьютер вместе с папкой. Но там база будет врать: на новом ПК
    других программ. По подписи мы это замечаем и сканируем заново.
    """
    имя = ""
    try:
        имя = os.environ.get("COMPUTERNAME") or socket.gethostname() or ""
    except Exception:
        имя = ""
    try:
        диски = ",".join(_fixed_drives())
    except Exception:
        диски = ""
    return f"{имя}|{диски}"


def _кэш_ещё_живой(database):
    """Существуют ли ещё файлы из кэша (программу могли удалить или перенести)."""
    if not database:
        return False
    образцы = [запись for запись in list(database.values())[:200]
               if str(запись.get("kind", "")) == "file"]
    if not образцы:
        return True
    проверено = 0
    живо = 0
    for запись in образцы:
        путь = str(запись.get("target", ""))
        if len(путь) < 4 or not os.path.isabs(путь):
            continue
        проверено += 1
        if os.path.exists(путь):
            живо += 1
        if проверено >= 8:
            break
    if not проверено:
        return True
    return живо * 2 >= проверено


def _load_cache():
    try:
        with open(INDEX_FILE, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return None
    if not isinstance(payload, dict) or payload.get("version") != INDEX_VERSION:
        return None
    apps = payload.get("apps")
    if not isinstance(apps, dict) or any(
            not isinstance(entry, dict) or not isinstance(entry.get("target"), str)
            or not entry["target"] or not isinstance(entry.get("priority", 50), int)
            for entry in apps.values()):
        return None
    метка = payload.get("machine")
    if метка and метка != _метка_компьютера():
        print("[Индексатор] База собрана на другом компьютере - "
              "сканирую этот заново.")
        return None
    if not _кэш_ещё_живой(payload.get("apps") or {}):
        print("[Индексатор] База устарела (файлы программ не найдены) - "
              "сканирую заново.")
        return None
    return payload


def _save_cache(database):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                         dir=os.path.dirname(os.path.abspath(INDEX_FILE))) as handle:
            tmp = handle.name
            json.dump(
                {"version": INDEX_VERSION, "created": time.time(),
                 "machine": _метка_компьютера(), "apps": database},
                handle, ensure_ascii=False,
            )
        os.replace(tmp, INDEX_FILE)
        tmp = None
    except (OSError, ValueError, TypeError) as exc:
        print(f"[Индексатор] Не удалось сохранить базу: {exc}")
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


_scan_lock = threading.Lock()


def scan_drives_background(force=False):
    """
    Поднимает базу приложений: сразу - из кэша, потом - полное сканирование.

    Кэш нужен только для того, чтобы программы открывались с первой секунды.
    Само сканирование идёт ПРИ КАЖДОМ запуске и всегда полное: человек
    поставил новую игру - она должна открываться голосом без лишних команд.
    """
    if not _scan_lock.acquire(blocking=False):
        return
    scan_done.clear()

    def _scan():
        global apps_db
        try:
            cached = None if force else _load_cache()
        except Exception as exc:
            print(f"[Индексатор] Пропускаю повреждённую базу: {exc}")
            cached = None
        if cached:
            with _db_lock:
                apps_db = cached.get("apps", {})
            print(f"[Индексатор] Загружена база: {len(apps_db)} приложений.")
            scan_done.set()
        print("[Индексатор] Полное сканирование компьютера...")
        started = time.time()
        database = _build_index(deep=True)
        if database:
            with _db_lock:
                apps_db = database
            # Русские варианты названий готовим сразу после сканирования:
            # тогда первая же голосовая команда не ждёт построения.
            try:
                _построить_звуковой_индекс(database)
            except Exception as сбой:
                print(f"[Индексатор] звучание названий: {сбой}")
            _save_cache(database)
            print(
                f"[Индексатор] Готово: {len(database)} приложений, "
                f"вариантов названий {len(_звуковой_индекс['items'])} "
                f"за {time.time() - started:.1f} сек."
            )

    def _worker():
        try:
            _scan()
        except Exception as exc:
            print(f"[Индексатор] Сбой сканирования: {exc}")
        finally:
            scan_done.set()
            _scan_lock.release()

    try:
        threading.Thread(target=_worker, name="indexer", daemon=True).start()
    except Exception:
        _scan_lock.release()
        scan_done.set()
        raise


def rescan_now():
    scan_drives_background(force=True)


# ============================ ПОИСК ============================


def _stem(word):
    """Грубое отсечение русских падежных окончаний: "телегу" -> "телег"."""
    if len(word) > 4:
        return re.sub(r"(ами|ями|ого|его|ую|юю|ой|ей|ом|ем|ах|ях|ов|ев|ы|и|у|ю|а|я|е|о)$", "", word)
    return word


def _candidates(target):
    variants = [target]
    if target in ALIASES:
        variants.append(ALIASES[target])
    for alias, real in ALIASES.items():
        if len(alias) >= 3 and alias in target and real not in variants:
            variants.append(target.replace(alias, real))
    # склонения: "телегу", "дискорда", "фотошопе" -> находим алиас по основе
    stemmed = " ".join(_stem(word) for word in target.split())
    if stemmed != target:
        variants.append(stemmed)
    alias_threshold = config.app_threshold("alias")
    for alias, real in ALIASES.items():
        alias_stem = " ".join(_stem(word) for word in alias.split())
        if not alias_stem:
            continue
        if stemmed == alias_stem or (len(alias_stem) >= 4 and _ratio(stemmed, alias_stem) >= alias_threshold):
            if real not in variants:
                variants.append(real)
    variants.append(transliterate(target))
    variants.append(reverse_transliterate(target))
    seen, result = set(), []
    for variant in variants:
        variant = normalize(variant)
        if variant and variant not in seen:
            seen.add(variant)
            result.append(variant)
    return result


_squash_cache = {"count": -1, "map": {}}


def _squashed_index(database):
    """Карта «ключ без пробелов -> ключ базы». Считается один раз на базу."""
    with _db_lock:
        if _squash_cache.get("source") is database and _squash_cache["count"] == len(database):
            return _squash_cache["map"]
        squashed = {key.replace(" ", ""): key for key in database}
        _squash_cache.update(source=database, count=len(database), map=squashed)
        return squashed


_compact_cache = {"count": -1, "items": []}


def _compact_items(database):
    """Список (ключ, запись, ключ без пробелов) - считается один раз на базу."""
    with _db_lock:
        if _compact_cache.get("source") is database and _compact_cache["count"] == len(database):
            return _compact_cache["items"]
        items = [(key, entry, key.replace(" ", "")) for key, entry in database.items()]
        _compact_cache.update(source=database, count=len(database), items=items)
        return items


def resolve_app(target, threshold=72, по_звучанию=True):
    """Ищет приложение в базе. Возвращает (entry, score) или (None, 0)."""
    target = normalize(target)
    if not target:
        return None, 0
    with _db_lock:
        database = apps_db
    if not database:
        return None, 0

    if target in database:
        return database[target], 100
    variants = _candidates(target)

    for variant in variants:
        if variant in database:
            return database[variant], 100

    squashed = _squashed_index(database)
    for variant in variants:
        compact = variant.replace(" ", "")
        if compact in squashed:
            return database[squashed[compact]], 98

    # Русское звучание: «медиа джет», «мине держит», «рокстар геймс лаунчер»
    # одинаково хорошо находят MediaJet и Rockstar Games Launcher. Без этого
    # шага кириллица сравнивалась с латиницей и совпадений почти не было.
    if по_звучанию:
        try:
            ключ, схожесть = найти_по_звучанию(target, порог=threshold, database=database)
        except Exception:
            ключ, схожесть = None, 0
        if ключ and ключ in database:
            return database[ключ], int(схожесть)

    # компактные варианты считаем один раз, а не для каждого ключа базы
    compact_variants = [(variant, variant.replace(" ", "")) for variant in variants]
    compact_variants = [(variant, compact) for variant, compact in compact_variants
                        if len(compact) >= 3]

    best_entry, best_score = None, 0
    for key, entry, key_compact in _compact_items(database):
        bonus = min(entry.get("priority", 50), 95) / 20.0
        key_len = len(key_compact)
        for variant, compact in compact_variants:
            # слишком разные по длине имена всё равно не дадут совпадения,
            # а token_set_ratio на них - самая дорогая операция поиска
            if not _ratio_possible(compact, key_compact, key_len, FUZZ_FLOOR):
                continue
            if not _похожи_буквы(compact, key_compact):
                continue
            score = 0
            # Вхождение засчитываем только при сравнимой длине: иначе
            # «мине» открывало бы Minecraft вместо MediaJet.
            короткая = min(len(compact), key_len)
            сравнимые = короткая >= 4 and короткая / max(len(compact), key_len) >= 0.5
            if сравнимые and key_compact.startswith(compact):
                score = 94
            elif сравнимые and compact in key_compact:
                score = 88
            elif сравнимые and key_compact in compact:
                score = 84
            else:
                score = _ratio(variant, key)
            score += bonus                                        # источник как бонус
            if score > best_score:
                best_entry, best_score = entry, score
    if best_entry is not None and best_score >= threshold:
        return best_entry, int(best_score)
    return None, int(best_score)


def _match_dictionary(target, mapping, threshold=80):
    target = normalize(target)
    if not target:
        return None
    if target in mapping:
        return mapping[target]
    compact = target.replace(" ", "")
    best, best_score = None, 0
    for name, value in mapping.items():
        name_norm = normalize(name)
        name_compact = name_norm.replace(" ", "")
        if compact == name_compact:
            return value
        if len(compact) >= 3 and (compact in name_compact or name_compact in compact):
            score = 92
        else:
            score = _ratio(target, name_norm)
        if score > best_score:
            best, best_score = value, score
    return best if best_score >= threshold else None


# ============================ ЗАПУСК ============================


def _launch_as_admin(target):
    """
    Запуск программы, которая требует прав администратора (WinError 740).
    Windows покажет обычное окно «Разрешить внести изменения?»; если
    пользователь откажется, вернём False и скажем об этом вслух.
    """
    if not IS_WINDOWS:
        return False
    try:
        import ctypes
        # 1 = SW_SHOWNORMAL; результат больше 32 означает успешный запуск
        code = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", target, None,
            os.path.dirname(target) or None, 1)
        return int(code) > 32
    except Exception as exc:
        print(f"[Запуск] Не удалось запросить права администратора: {exc}")
        return False


def _check_start(process, target, запасные=()):
    """Раннее аварийное завершение EXE. Выход с 0 обычен для лаунчеров."""
    try:
        code = process.wait(timeout=2)
    except (subprocess.TimeoutExpired, OSError):
        return
    if code:
        print(f"[Запуск] Ошибка запуска {os.path.basename(target)}. "
              f"Процесс завершился с кодом {code}.")
        # Тот же ярлык, открытый по-другому (AppsFolder вместо exe), обычно
        # запускает программу правильно. Бывает у fifine Control Deck и
        # подобных утилит: сам exe без оболочки сразу выходит с кодом 1.
        for запасной in запасные:
            путь = str(запасной.get("target", ""))
            if not путь or путь == target:
                continue
            print(f"[Запуск] Пробую другой способ открыть то же приложение: {путь}")
            if _launch({"target": путь, "kind": запасной.get("kind", "file"),
                        "priority": запасной.get("priority", 50)}):
                return


def _запустить_exe_и_проверить(target, entry=None, аргументы=""):
    """
    Прямой запуск .exe: без оболочки, без консоли, с проверкой старта.

    Оболочка (os.startfile, explorer.exe) для программы не нужна, а проверка
    нужна: так «Сделано, сэр.» не звучит зря, если файл - пусковая заглушка.
    """
    команда = [target]
    for кусок in re.findall(r'"[^"]*"|\S+', str(аргументы or "")):
        кусок = кусок.strip('"')
        if кусок:
            команда.append(кусок)
    process = subprocess.Popen(команда, cwd=os.path.dirname(target) or None,
                               **_quiet())
    запасные = tuple((entry or {}).get("запасные") or ())
    try:
        threading.Thread(target=_check_start, args=(process, target, запасные),
                         name="check-start", daemon=True).start()
    except RuntimeError:
        pass  # Уже запущенный EXE нельзя запускать повторно.
    return True


def _launch(entry):
    target = entry["target"]
    kind = entry.get("kind", "file")
    try:
        # Ярлык или файл может вести на .bat/.cmd/.ps1: такой запуск Windows
        # делает в консоли, и на экране появляется чёрное окно. Запускаем
        # скрыто - программа работает, а окна нет.
        if kind in ("file", "shell", "cmd"):
            цель, аргументы = _параметры_ярлыка(target)
            if _это_скрипт(цель) and запустить_скрипт_скрыто(цель):
                _журнал("[Запуск] {} (скрипт запущен без окна консоли)".format(
                    os.path.basename(цель)))
                return True
            # Ярлык ведёт на программу: запускаем саму программу. Оболочка и
            # cmd.exe тут не участвуют вовсе - значит окна консоли быть не может.
            if (IS_WINDOWS and str(target).lower().endswith(".lnk")
                    and цель.lower().endswith(".exe") and os.path.isfile(цель)):
                return _запустить_exe_и_проверить(цель, entry, аргументы)
        if kind == "shell":
            subprocess.Popen(["explorer.exe", target], **_quiet())
            return True
        if kind == "uri":
            # Ссылка — всегда в браузере по умолчанию: запасной путь через
            # модуль webbrowser мог открыть не тот браузер.
            if str(target).lower().startswith(("http://", "https://")):
                return открыть_в_браузере(target)
            if IS_WINDOWS:
                os.startfile(target)
            else:
                webbrowser.open(target)
            return True
        if kind == "cmd":
            # Ни shell=True, ни cmd.exe /c: и то и другое показывает чёрное
            # окно консоли. Запускаем тихо, через wscript.
            if _это_скрипт(target) and запустить_скрипт_скрыто(target):
                return True
            return запустить_тихо(str(target))
        if IS_WINDOWS:
            # Системные программы (блокнот, калькулятор, paint, диспетчер
            # задач) открываем с проверкой: если окно не появилось, Арсенал
            # пробует другой способ и не говорит «Сделано» зря.
            основа = os.path.splitext(os.path.basename(str(target)))[0].lower()
            if kind == "file" and основа in _ПРИЗНАКИ_ПРОЦЕССА:
                return _запустить_наверняка(основа, str(target), подпись=основа)
            # Программы-псевдонимы из WindowsApps (Блокнот, Калькулятор,
            # Paint в Windows 11) запускаются только через оболочку: прямой
            # запуск молча ничего не делает.
            if "\\windowsapps\\" in target.lower():
                os.startfile(target)
                return True
            # Для .exe запускаем отвязанным процессом: приложения на Electron
            # (Яндекс.Музыка, Discord и пр.) иначе печатают свои логи в нашу консоль.
            if target.lower().endswith(".exe") and os.path.isfile(target):
                return _запустить_exe_и_проверить(target, entry)
            os.startfile(target)
        else:
            subprocess.Popen([target], **_quiet())
        return True
    except OSError as exc:
        # WinError 740 - программа требует прав администратора.
        # Обычный Popen так запустить не может, нужен ShellExecute с "runas":
        # Windows сам покажет привычное окно подтверждения.
        if getattr(exc, "winerror", None) == 740 and IS_WINDOWS:
            if _launch_as_admin(target):
                return True
            print(f"[Запуск] {os.path.basename(target)} требует прав "
                  f"администратора, а подтверждение не получено.")
            return False
        print(f"[Запуск] Не удалось открыть {target}: {exc}")
        return False
    except Exception as exc:
        print(f"[Запуск] Не удалось открыть {target}: {exc}")
        return False


def open_settings(query):
    """Открывает нужный раздел Параметров Windows."""
    target = clean_target_name(query)
    target = re.sub(r"\b(в|во)\s+(параметрах|настройках|параметры|настройки)\b", " ", target)
    target = re.sub(r"\b(параметры|настройки|раздел|пункт)\b", " ", target).strip()
    if not target:
        return _launch({"target": "ms-settings:", "kind": "uri"})
    page = _match_dictionary(target, SETTINGS_PAGES, threshold=78)
    if page:
        return _launch({"target": page, "kind": "uri"})
    return False


# Программы из Microsoft Store (Блокнот, Калькулятор, Paint в Windows 11)
# запускаются через оболочку по своему идентификатору. Прямой запуск
# notepad.exe из System32 в новых сборках Windows 11 окно не открывает:
# файл-заглушка молча завершается. Поэтому у нас есть второй путь.
МАГАЗИННЫЕ_ПРОГРАММЫ = {
    "notepad": "Microsoft.WindowsNotepad_8wekyb3d8bbwe!App",
    "calc": "Microsoft.WindowsCalculator_8wekyb3d8bbwe!App",
    "mspaint": "Microsoft.Paint_8wekyb3d8bbwe!App",
    "ms-photos:": "Microsoft.Windows.Photos_8wekyb3d8bbwe!App",
    "ms-clock:": "Microsoft.WindowsAlarms_8wekyb3d8bbwe!App",
    "snippingtool": "Microsoft.ScreenSketch_8wekyb3d8bbwe!App",
    "bingweather:": "Microsoft.BingWeather_8wekyb3d8bbwe!App",
    "ms-windows-store:": "Microsoft.WindowsStore_8wekyb3d8bbwe!App",
    "outlookcal:": "Microsoft.WindowsCommunicationsApps_8wekyb3d8bbwe!App",
}

# Как узнать, что программа действительно открылась: по части имени процесса.
_ПРИЗНАКИ_ПРОЦЕССА = {
    "notepad": "notepad",
    "calc": "calc",
    "mspaint": "paint",
    "taskmgr": "taskmgr",
    "explorer": "explorer",
    "wt": "windowsterminal",
    "cmd": "cmd",
    "snippingtool": "snipping",
    "control": "control",
}


def _номера_процессов(признак):
    """Какие процессы сейчас есть, в имени которых встречается признак."""
    if psutil is None:
        return set()
    найдено = set()
    try:
        for процесс in psutil.process_iter(["pid", "name"]):
            имя = (процесс.info.get("name") or "").lower()
            if признак in имя:
                найдено.add(процесс.info.get("pid"))
    except Exception:
        return set()
    return найдено


def _номер_процесса(признак, было):
    """Номер нового процесса нужного имени (или None)."""
    свежие = _номера_процессов(признак) - было
    return next(iter(свежие)) if свежие else None


def _прожил(pid, секунды=1.2):
    """Процесс не пусковая заглушка: он всё ещё работает через секунду."""
    if psutil is None or not pid:
        return False
    предел = time.monotonic() + секунды
    while time.monotonic() < предел:
        try:
            процесс = psutil.Process(pid)
            if not процесс.is_running():
                return False
        except Exception:
            return False
        time.sleep(0.2)
    return True


def _дождаться_процесса(признак, было, секунды=3.0):
    """Открылась ли программа: появился ли новый процесс с таким именем."""
    if not признак or psutil is None:
        return True          # проверить нечем - не мешаем
    предел = time.monotonic() + секунды
    while time.monotonic() < предел:
        if _номера_процессов(признак) - было:
            return True
        time.sleep(0.15)
    return False


# Заголовки окон, по которым видно, что программа действительно открылась.
# Процесса мало: в Windows 11 notepad.exe из System32 - это пусковая
# заглушка, она появляется на мгновение и сразу завершается. Окна у неё нет,
# поэтому смотрим именно на окно.
_ЗАГОЛОВКИ_ОКОН = {
    "notepad": ("блокнот", "notepad", "безымянный", "untitled"),
    "calc": ("калькулятор", "calculator"),
    "mspaint": ("paint", "пэйнт"),
    "taskmgr": ("диспетчер задач", "task manager"),
    "explorer": ("проводник", "explorer"),
    "wt": ("терминал", "terminal"),
    "cmd": ("командная строка", "command prompt"),
    "snippingtool": ("ножницы", "snipping"),
}


def видимые_окна():
    """
    Все видимые окна: [(hwnd, pid, заголовок)].

    Через ctypes, без сторонних библиотек: проверка запуска должна работать
    даже если pywin32 сломан.
    """
    if not IS_WINDOWS:
        return []
    try:
        user32 = ctypes.windll.user32
    except Exception:
        return []
    окна = []
    try:
        тип = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def обработать(hwnd, _):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                длина = user32.GetWindowTextLengthW(hwnd)
                if длина <= 0:
                    return True
                буфер = ctypes.create_unicode_buffer(длина + 1)
                user32.GetWindowTextW(hwnd, буфер, длина + 1)
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                окна.append((int(hwnd), int(pid.value), буфер.value))
            except Exception:
                pass
            return True

        user32.EnumWindows(тип(обработать), 0)
    except Exception:
        return окна
    return окна


def _имя_по_pid(pid, кэш=None):
    if psutil is None or not pid:
        return ""
    if кэш is not None and pid in кэш:
        return кэш[pid]
    try:
        имя = str(psutil.Process(pid).name() or "").lower()
    except Exception:
        имя = ""
    if кэш is not None:
        кэш[pid] = имя
    return имя


def _окно_появилось(признак, было_окон, секунды=2.5):
    """
    Дождаться НОВОГО окна нужной программы.

    True - окно есть. False - окно не появилось (или проверить нечем:
    тогда решает проверка по процессу, см. _запустить_наверняка).
    """
    заголовки = _ЗАГОЛОВКИ_ОКОН.get(признак, (признак,))
    предел = time.monotonic() + секунды
    кэш = {}
    while time.monotonic() < предел:
        for hwnd, pid, заголовок in видимые_окна():
            if hwnd in было_окон:
                continue
            низ = (заголовок or "").lower()
            if any(слово in низ for слово in заголовки):
                return True
            имя = _имя_по_pid(pid, кэш)
            if признак and признак in имя:
                return True
        time.sleep(0.15)
    return False


def _окно_впереди(признак):
    """
    Окно нужной программы сейчас на переднем плане.

    Зачем: у Блокнота Windows 11 есть вкладки. Если он уже открыт, команда
    добавляет вкладку в старое окно - новое окно не появляется, и проверка
    «новое окно» ошибочно говорила бы «не открылось».
    """
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        длина = user32.GetWindowTextLengthW(hwnd)
        if длина <= 0:
            return False
        буфер = ctypes.create_unicode_buffer(длина + 1)
        user32.GetWindowTextW(hwnd, буфер, длина + 1)
        заголовок = (буфер.value or "").lower()
        if not заголовок:
            return False
        заголовки = _ЗАГОЛОВКИ_ОКОН.get(признак, (признак,))
        return any(слово in заголовок for слово in заголовки)
    except Exception:
        return False


def _запустить_наверняка(команда, путь="", подпись=""):
    """
    Открывает системную программу и ПРОВЕРЯЕТ, что она открылась.

    Способов несколько, и они идут от простого к запасному: оболочка
    (как двойной щелчок), прямой запуск, проводник, команда start и,
    наконец, магазинный идентификатор. Это и лечит «Сделано, сэр.» при
    пустом экране: раньше ответ был успешным, даже если ничего не открылось.
    """
    признак = _ПРИЗНАКИ_ПРОЦЕССА.get(команда, os.path.splitext(
        os.path.basename(путь))[0] if путь else команда)
    было = _номера_процессов(признак)
    попытки = []
    if путь:
        попытки.append(("оболочка", lambda: os.startfile(путь)))
        попытки.append(("прямой запуск", lambda: subprocess.Popen(
            [путь], cwd=os.path.dirname(путь) or None, **_quiet())))
        попытки.append(("проводник", lambda: subprocess.Popen(
            ["explorer.exe", путь], **_quiet())))
    if команда:
        # Раньше здесь был shell=True со start: именно он и открывал чёрное
        # окно консоли. Запускаем ту же команду тихо, через wscript.
        попытки.append(("тихий запуск", lambda: запустить_тихо(команда)))
        идентификатор = МАГАЗИННЫЕ_ПРОГРАММЫ.get(команда)
        if идентификатор:
            попытки.append(("магазинная версия", lambda: subprocess.Popen(
                ["explorer.exe", "shell:AppsFolder\\" + идентификатор],
                **_quiet())))

    # Общий предел ожидания: даже если не вышло ничем, человек не должен
    # смотреть на замершее окно. Обычно первая же попытка даёт окно за 0,3 с.
    предел = time.monotonic() + 5.0
    for название, запуск in попытки:
        if time.monotonic() > предел:
            break
        окна_до = set(hwnd for hwnd, _pid, _заголовок in видимые_окна())
        try:
            запуск()
        except Exception as сбой:
            _журнал("[Запуск] {} не сработал: {}".format(название, сбой))
            continue
        осталось = max(0.7, min(1.6, предел - time.monotonic()))
        if _окно_появилось(признак, окна_до, секунды=осталось):
            _журнал("[Запуск] {} открыт способом «{}»".format(подпись or команда,
                                                              название))
            return True
        # Окна нет. Проверяем по процессу: он должен ПРОЖИТЬ, иначе это была
        # пусковая заглушка, которая молча завершилась.
        if _дождаться_процесса(признак, было, секунды=осталось):
            живёт = _номер_процесса(признак, было)
            if живёт and _прожил(живёт, 1.2):
                _журнал("[Запуск] {} открыт способом «{}» (процесс живёт)"
                        .format(подпись or команда, название))
                return True
        # Блокнот уже был открыт, команда добавила в него вкладку: нового
        # окна нет, но программа на переднем плане - это успех.
        if _окно_впереди(признак):
            _журнал("[Запуск] {} уже открыт, окно поднято способом «{}»"
                    .format(подпись or команда, название))
            return True
        _журнал("[Запуск] способ «{}» не открыл {}".format(название,
                                                           подпись or команда))
    _журнал("[Запуск] Не удалось открыть {}: окно не появилось ни одним способом."
            .format(подпись or команда), важно=True)
    if путь:
        _журнал("[Запуск] Пробовал файл: " + путь, важно=True)
    _журнал("[Запуск] Проверьте вручную: Пуск -> " + (подпись or команда)
            + ". Если открывается - пришлите строки «[Запуск]» из журнала.",
            важно=True)
    return False


def _путь_системной_программы(command):
    """
    Настоящий путь к системной программе Windows.

    Раньше «открой блокнот» уходило в оболочку строкой «start notepad»:
    программа запускалась не всегда, а ответ всё равно был «Сделано, сэр».
    Теперь сначала находим настоящий exe и запускаем его напрямую.
    """
    command = (command or "").strip().strip('"')
    if not command:
        return ""
    низ = command.lower()
    if низ.endswith((".msc", ".cpl")) or низ.startswith(("ms-", "shell:", "http")):
        return ""
    имя = низ if низ.endswith(".exe") else низ + ".exe"
    windir = os.environ.get("windir") or os.environ.get("SystemRoot") or r"C:\Windows"
    ветки = [os.path.join(windir, "system32"), windir,
             os.path.join(windir, "syswow64")]
    свой = os.environ.get("LOCALAPPDATA", "")
    if свой:
        ветки.append(os.path.join(свой, "Microsoft", "WindowsApps"))
    for ветка in ветки:
        путь = os.path.join(ветка, имя)
        if os.path.isfile(путь):
            return путь
    return shutil.which(command) or shutil.which(имя) or ""


def open_builtin(target):
    command = _match_dictionary(target, BUILTIN_APPS, threshold=82)
    if not command:
        return False
    if command.endswith(":") or command.startswith("shell:"):
        return _launch({"target": command, "kind": "uri"})
    путь = _путь_системной_программы(command)
    _журнал(f"[Запуск] {target} -> {путь or command}")
    return _запустить_наверняка(command, путь, подпись=target)


def open_site(target):
    url = _match_dictionary(target, KNOWN_SITES, threshold=85)
    if url:
        return открыть_в_браузере(url)
    # домен, названный голосом: "открой clickup точка com"
    domain = normalize(target).replace(" точка ", ".").replace(" ", "")
    if re.fullmatch(r"[a-z0-9\-\.]+\.(ru|com|net|org|io|dev|me|tv|рф)", domain):
        return открыть_в_браузере(f"https://{domain}")
    return False


def open_yandex_music_app():
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    program_files = os.environ.get("ProgramFiles", "")
    program_files_x86 = os.environ.get("ProgramFiles(x86)", "")
    candidates = [
        os.path.join(local_appdata, "Programs", "YandexMusic", "Яндекс Музыка.exe"),
        os.path.join(local_appdata, "YandexMusic", "Яндекс Музыка.exe"),
        os.path.join(local_appdata, "Programs", "YandexMusic", "Yandex Music.exe"),
        os.path.join(program_files, "Yandex", "YandexMusic", "Яндекс Музыка.exe"),
        os.path.join(program_files_x86, "Yandex", "YandexMusic", "Яндекс Музыка.exe"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return _launch({"target": path, "kind": "file"})
    entry, score = resolve_app("яндекс музыка", threshold=80)
    if entry:
        return _launch(entry)
    try:
        os.startfile("yandexmusic:")
        return True
    except Exception:
        return открыть_в_браузере("https://music.yandex.ru")


# Пользовательские имена работают только через явное «открой» или «запусти».
# Храним ключ источника. Строку из настроек никогда не передаём ОС как команду.
_NICK_RESERVED = set("""
музыку музыка музыку видео браузер сайт интернет погода погоду настройки
параметры громкость звук таймер компьютер систему окно окна интерфейс консоль
арсенал корзину панель микрофон экран поиск режим стол рабочий команду ответ
отмена подтверди подтверждаю выключи включи останови закрой открой запусти
перезагрузи сверни удали забудь запомни не и затем потом плюс
""".split())


def _nick_target(name):
    """Принимаем только точное имя, штатный псевдоним или однозначное написание слитно."""
    if name in BUILTIN_APPS:
        return "builtin:" + name
    with _db_lock:
        db = apps_db
    if name in db:
        return "index:" + name
    canonical = normalize(ALIASES.get(name, name))
    if canonical in BUILTIN_APPS:
        return "builtin:" + canonical
    if canonical in db:
        return "index:" + canonical
    compact = canonical.replace(" ", "")
    matches = [key for key in db if key.replace(" ", "") == compact]
    if len(matches) == 1:
        return "index:" + matches[0]
    return None


def _путь_ярлыка(target):
    """Путь из строки, которую ввели руками, голосом или выбрали в окне."""
    строка = (target or "").strip().strip('"').strip("'")
    for префикс in ("файл:", "file:", "путь:", "path:"):
        if строка.lower().startswith(префикс):
            строка = строка[len(префикс):].strip().strip('"')
            break
    if not строка:
        return ""
    return os.path.abspath(os.path.expanduser(строка))


def похоже_на_путь(target):
    """
    Похоже ли это на путь к файлу, а не на название программы.

    Нужно, чтобы «запомни программу C:\\Мои дела\\список.txt как дела» и выбор
    файла кнопкой шли одним и тем же путём.
    """
    строка = (target or "").strip().strip('"').strip("'")
    if not строка:
        return False
    if строка.lower().startswith(("файл:", "file:", "путь:", "path:")):
        return True
    if re.search(r"[:\\/]", строка):
        return True
    return os.path.exists(строка)


def открыть_файл(путь, подпись=""):
    """
    Открывает ЛЮБОЙ файл или папку так же, как двойной щелчок в проводнике.

    Годится для .bat, .txt, .docx, картинок, музыки, ярлыков .lnk и папок:
    Windows сама выбирает, чем открыть. Окно при этом появляется не всегда
    (например, .bat работает в консоли), поэтому успех - это отсутствие
    ошибки запуска, а не новое окно.
    """
    путь = _путь_ярлыка(путь)
    if not путь:
        _журнал("[Запуск] пустой путь к файлу", важно=True)
        return False
    if not os.path.exists(путь):
        _журнал("[Запуск] файл не найден: " + путь, важно=True)
        return False
    # .bat и подобные файлы Windows открывает в консоли - вместо двойного
    # щелчка запускаем их скрыто, чтобы не было чёрного окна.
    цель = _настоящая_цель(путь)
    if _это_скрипт(цель) and запустить_скрипт_скрыто(цель):
        _журнал("[Запуск] {} запущен без окна консоли".format(
            подпись or os.path.basename(цель)))
        return True
    попытки = []
    if hasattr(os, "startfile"):
        попытки.append(("оболочка", lambda: os.startfile(путь)))
    попытки.append(("проводник", lambda: subprocess.Popen(
        ["explorer.exe", путь], **_quiet())))
    for название, запуск in попытки:
        try:
            запуск()
        except Exception as сбой:
            _журнал("[Запуск] файл {} способом «{}» не открылся: {}".format(
                путь, название, сбой))
            continue
        _журнал("[Запуск] {} открыт способом «{}»".format(подпись or путь,
                                                          название))
        return True
    _журнал("[Запуск] не удалось открыть файл " + путь, важно=True)
    return False


def _nick_launch(ref):
    source, _, name = ref.partition(":")
    if source in ("file", "файл", "путь", "path"):
        return открыть_файл(name, подпись=os.path.basename(name) or name)
    if source == "builtin" and name in BUILTIN_APPS:
        return open_builtin(name)
    if source == "index":
        with _db_lock:
            entry = apps_db.get(name)
        if local_allowed(entry,name):
            return _launch(entry)
    return None


def проверить_имя_ярлыка(key, names=None):
    """Годится ли имя для команды «открой ...». Пустая строка - годится."""
    key = normalize(key or "")
    if (not 3 <= len(key) <= 40 or len(key.split()) > 4
            or not re.fullmatch(r"[а-яa-z0-9 ]+", key) or not re.search("[а-яa-z]", key)
            or set(key.split()) & (_NICK_RESERVED | set(config.wake_variants()))):
        return "Выберите короткое имя без команд и слова активации."
    names = config.app_nicknames() if names is None else names
    if key in names:
        return f"Имя «{key}» занято. Чтобы заменить, скажите «забудь ярлык {key}»."
    if key in ALIASES or key in KNOWN_SITES or key in SETTINGS_PAGES or _nick_target(key):
        return "Это имя уже используется. Выберите другое."
    return ""


def save_file_nickname(target, key):
    """
    Свой ярлык на ЛЮБОЙ файл или папку.

    Годится всё, что открывается двойным щелчком: .bat, .cmd, .txt, .docx,
    .pdf, картинка, музыка, .lnk и просто папка. Ничего не копируется и не
    переносится - запоминается только путь.
    """
    key = normalize(key or "")
    путь = _путь_ярлыка(target)
    if not путь:
        return "Укажите путь к файлу: выберите его кнопкой «Файл…» или впишите руками."
    if not os.path.exists(путь):
        return f"По пути «{путь}» ничего нет. Проверьте путь к файлу."
    names = config.app_nicknames()
    ошибка = проверить_имя_ярлыка(key, names)
    if ошибка:
        return ошибка
    names[key] = "file:" + путь
    if not config.save_app_nicknames(names):
        return "Не удалось сохранить ярлык. Проверьте доступ к файлу настроек."
    return ("Запомнил. По команде «открой {}» открою файл «{}». "
            "Он останется на своём месте.".format(key, os.path.basename(путь) or путь))


def save_nickname(target, key):
    """Общая проверка для голосового ввода и вкладки ярлыков."""
    if похоже_на_путь(target):
        return save_file_nickname(target, key)
    target, key = normalize(target), normalize(key)
    names = config.app_nicknames()
    ошибка = проверить_имя_ярлыка(key, names)
    if ошибка:
        return ошибка
    ref = _nick_target(target)
    if not ref:
        return "Точного совпадения нет. Введите название программы из меню Пуск в строке Арсенала."
    names[key] = ref
    if not config.save_app_nicknames(names):
        return "Не удалось сохранить ярлык. Проверьте доступ к файлу настроек."
    return f"Запомнил. По команде «открой {key}» открою «{ref.partition(':')[2]}»."


def nickname_request(cmd):
    """Ответ или None, если команда предназначена обычному маршрутизатору."""
    text = normalize(cmd)
    if not text.startswith(("запомни ", "забудь ", "покажи ", "список ",
                            "мои ", "открой ", "запусти ", "что открывает ")):
        return None
    names = config.app_nicknames()
    if text in ("мои ярлыки", "покажи мои ярлыки", "список ярлыков"):
        if not names:
            return "Пока нет своих ярлыков. Скажите «запомни программу блокнот как черновик»."
        pairs = [f"{key} — {value.partition(':')[2]}" for key, value in sorted(names.items())]
        for pair in pairs:
            print("[Ярлыки] " + pair)
        return ". ".join(pairs[:5]) + (". Остальные в журнале." if len(pairs) > 5 else ".")
    check = re.fullmatch(r"(?:что открывает|покажи) ярлык (.+)", text)
    if check:
        ref = names.get(check[1])
        return (f"Ярлык «{check[1]}» открывает «{ref.partition(':')[2]}»."
                if ref else "Такого ярлыка нет.")
    remove = re.fullmatch(r"забудь ярлык (.+)", text)
    if remove:
        key = remove[1]
        if key not in names:
            return "Такого ярлыка нет."
        del names[key]
        if not config.save_app_nicknames(names):
            return "Не удалось сохранить изменения. Ярлык остался."
        return f"Забыл ярлык «{key}»."
    if text.startswith("запомни программу"):
        # Цель берём из ИСХОДНОЙ строки, а не из нормализованной: normalize
        # съедает двоеточие и точку, и путь вида C:\Мои дела\список.txt
        # превращался бы в «c \\мои дела\\список txt».
        match = re.fullmatch(r"запомни программу (.+?) как (.+)",
                             (cmd or "").strip().strip(" .,!?"),
                             flags=re.IGNORECASE)
        if not match:
            return ("Скажите, например, «запомни программу блокнот как черновик» "
                    "или впишите путь к файлу во вкладке «Ярлыки».")
        target, key = match.group(1).strip().strip('"'), match.group(2)
        return save_nickname(target, key)
    launch = re.fullmatch(r"(?:открой|запусти) (?:ярлык )?(.+)", text)
    if launch and launch[1] in names:
        ref = names[launch[1]]
        ok = _nick_launch(ref)
        if ok is None:
            return "Программы сейчас нет в базе. Скажите «обнови базу»."
        return "Сделано, сэр." if ok else "Не удалось открыть программу по ярлыку."
    if text.startswith(("открой ярлык ", "запусти ярлык ")):
        return "Такого ярлыка нет."
    return None



_BROWSER_NAMES = {"браузер","chrome","хром","гугл хром","google chrome","mozilla firefox",
                  "firefox","фаерфокс","файрфокс","opera","опера","opera gx","edge",
                  "microsoft edge","эдж","яндекс браузер","yandex browser","brave","vivaldi"}
_BROWSER_FILES = {"chrome","chrome_proxy","msedge","msedge_proxy","browser","browser_proxy",
                  "opera","opera_gx","firefox","brave","vivaldi","iexplore","chromium","waterfox"}

def local_allowed(entry, requested):
    if not entry:
        return False
    path = str(entry.get("target","")).lower().strip()
    browser = normalize(requested) in _BROWSER_NAMES
    kind = entry.get("kind","file")
    if kind == "uri":
        return path.startswith(("steam://run/","steam://rungameid/","steam://open/","com.epicgames.launcher://apps/"))
    if kind == "shell":
        return (path.startswith("shell:appsfolder\\") and
                (browser or not re.search(r"chrome|firefox|edge|browser|opera\.|brave|vivaldi",path)))
    if kind != "file" or "://" in path:
        return False
    if path.endswith(".lnk"):
        path = _exe_from_entry(entry).lower()
    if not path.endswith(".exe"):
        return False
    leaf = ntpath.basename(path)[:-4]
    if leaf in {"cmd","powershell","pwsh","rundll32","wscript","cscript","mshta","explorer"}:
        return False
    return browser or (leaf not in _BROWSER_FILES and not re.search(
        r"\\(?:google\\chrome|yandex\\yandexbrowser|opera(?: gx)?|microsoft\\edge)\\",path))


def running_names():
    result = {}
    if IS_WINDOWS:
        for proc,name,path in _running_processes():
            if proc.pid==os.getpid() or not name.lower().endswith(".exe"):
                continue
            key = normalize(re.sub(r"(?<=[a-z])(?=[A-Z])"," ",ntpath.splitext(name)[0]))
            if not _is_junk(key):
                result[key]=dict(kind="file",target=path or name,running=True)
    return result


def voice_apps(query, running=None):
    """Имена из одного снимка индекса. Неточные совпадения только для уточнения."""
    raw = window_target(query)
    alias = normalize(ALIASES.get(raw,raw))
    with _db_lock:
        db = apps_db if running is None else running
    if not raw or raw in {"st","ст","эс ти","активное окно","окно","браузер"}:
        return []
    # Знакомую программу ищем по её настоящему файлу. Это и есть ответ на
    # «телеграмм»: откроется Telegram.exe, даже если ярлык называется
    # «Telegram Desktop», а рядом лежит прокси-скрипт с тем же словом.
    if alias in БРЕНДЫ:
        записи = _записи_бренда(alias, db)
        if записи:
            ключ, entry = записи[0]
            return [(ключ, 100, entry)]
    canonical = {"chrome":"google chrome","firefox":"mozilla firefox","edge":"microsoft edge",
                 "telegram":"telegram desktop","discord":"discord desktop"}.get(alias,alias)
    for key in (raw,alias,canonical):
        if key in db:
            return [(key,100,db[key])]
        if key in BUILTIN_APPS:
            return []
    if len(raw.replace(" ","")) < 3 or not db:
        return []
    forms = {}
    def add(text,limit):
        for phrase in варианты_произношения(text,предел=10,с_отдельными_словами=False):
            word = phrase.replace(" ","")
            if len(word)>=3:
                forms[word] = max(limit,forms.get(word,0))
    add(raw,99)
    if alias!=raw:
        add(alias,99)
    # Ошибка распознавания марки допустима только перед названием продукта.
    alt = re.sub(r"^(?:wi fi|wifi|вай фай|фи фай н|фифайн) (?=control\b|контрол)", "fifine ", raw)
    if alt!=raw:
        add(alt,94)
    index = _построить_звуковой_индекс(db,cache=running is None)
    scores = {}
    for word,limit in forms.items():
        n = len(word)
        for size in range(max(1,n*2//5-1),n+2):
            for pos in index["по_буквам"].get((word[0],size),()):
                sound,key,_,weak = index["items"][pos]
                if weak or scores.get(key,0)>=limit:
                    continue
                if word==sound:
                    score=limit
                elif min(n,len(sound))<5:
                    continue
                elif sound.startswith(word) and n*2>=len(sound):
                    score=min(limit,90 if len(sound)-n<=2 else 84)
                elif abs(len(sound)-n)<=max(2,n//3):
                    score=min(limit,97,int(_ratio(word,sound)))
                    if score>=68 and _скелет(sound)==_скелет(word):
                        score=max(score,86)
                else:
                    continue
                if score >= (90 if config.get("app_match_mode")=="strict" else 71 if n>=7 else 80):
                    scores[key]=max(score,scores.get(key,0))
    return [(key,scores[key],db[key]) for key in sorted(scores,key=lambda k:(-scores[k],k))[:4]]


# ============ БЛИЖАЙШИЕ ПРИЛОЖЕНИЯ: НАПИСАНИЕ И ЗВУЧАНИЕ ============
#
# Раньше побеждал первый, кто набрал порог: «Free Fire Control Deck»
# превращалось в fifine Control Deck только потому, что совпали слова
# «control deck». Теперь название из базы сравнивается с услышанным целиком:
#   * написание (как слова выглядят),
#   * русское звучание (как слово звучит: «телеграм» = telegram),
#   * покрытие слов (сколько СЛОВ запроса вообще отозвалось в названии).
# Покрытие весит больше всего - именно оно не даёт «free fire» уехать в
# «fifine», если на компьютере есть настоящее Free Fire.
#
# Записи одного приложения склеиваются: «fifine control deck» и «fifine
# control deck exe» - это одна программа, и для запуска берётся та запись,
# которая действительно её открывает (ярлык AppsFolder), а не exe, который
# сразу завершается с кодом 1.
#
# Возвращаем список словарей {"key", "score", "entry", "ещё"} по убыванию
# балла. Если первые два почти равны, main спросит «первый или второй».

_СТОП_СЛОВА_СРАВНЕНИЯ = JUNK_WORDS | {"exe", "lnk", "dll", "unins", "uninst",
                                      "setup", "install", "installer", "app"}


def _слова_сравнения(текст):
    return [слово for слово in normalize(текст).split()
            if len(слово) >= 2 and слово not in _СТОП_СЛОВА_СРАВНЕНИЯ]


_ЗВУК_ДИГРАФЫ = (("shch", "щ"), ("sch", "щ"), ("sh", "ш"), ("ch", "ч"), ("ph", "ф"),
                  ("th", "т"), ("ck", "к"), ("zh", "ж"), ("kh", "х"), ("ya", "я"),
                  ("yu", "ю"), ("yo", "ё"), ("oo", "у"), ("ee", "и"), ("ai", "ай"),
                  ("ei", "ей"), ("qu", "кв"), ("gh", "г"), ("wh", "в"))

_ЗВУК_БУКВЫ = {"a": "а", "b": "б", "c": "к", "d": "д", "e": "е", "f": "ф", "g": "г",
               "h": "х", "i": "и", "j": "дж", "k": "к", "l": "л", "m": "м", "n": "н",
               "o": "о", "p": "п", "q": "к", "r": "р", "s": "с", "t": "т", "u": "у",
               "v": "в", "w": "в", "x": "кс", "y": "и", "z": "з"}

_звук_кэш = {}
_звук_кэш_lock = threading.Lock()


def в_русский_звук(текст):
    """
    Читает латиницу по-русски: «fifine» -> «фифине», «wi-fi» -> «ви фи».

    Нужно, чтобы услышанное по-русски сравнивалось с латинским названием не
    побуквенно (там совпадений не бывает), а по звучанию.
    """
    текст = str(текст).lower().replace("ё", "е")
    with _звук_кэш_lock:
        готово = _звук_кэш.get(текст)
    if готово is not None:
        return готово
    итог = []
    позиция = 0
    while позиция < len(текст):
        символ = текст[позиция]
        if символ in "-_.":
            итог.append(" ")
            позиция += 1
            continue
        for диграф, звук in _ЗВУК_ДИГРАФЫ:
            if текст.startswith(диграф, позиция):
                итог.append(звук)
                позиция += len(диграф)
                break
        else:
            итог.append(_ЗВУК_БУКВЫ.get(символ, символ))
            позиция += 1
    готово = re.sub(r"\s+", " ", "".join(итог)).strip()
    with _звук_кэш_lock:
        if len(_звук_кэш) > 30000:
            _звук_кэш.clear()
        _звук_кэш[текст] = готово
    return готово


def скелет_звучания(текст):
    """Согласные русского звучания: «fifine control deck» -> «ффн кнтрл дк»."""
    return _скелет(в_русский_звук(текст)).replace(" ", "") or _скелет(в_русский_звук(текст))


def _скелет_слов(текст):
    return "".join(_скелет(слово) for слово in в_русский_звук(текст).split())


def _слово_похоже(слово, чужое):
    """0..100: насколько одно слово похоже на другое (написание + звучание)."""
    if слово == чужое:
        return 100
    if len(слово) >= 3 and len(чужое) >= 3 and _скелет(слово) == _скелет(чужое):
        return 92
    балл = _ratio(слово, чужое)
    try:
        # «телеграм» должно совпасть с «telegram», а не считаться чужим словом.
        # Сравниваем в обе стороны: варианты произношения бывают и у русского
        # слова, и у латинского.
        for вариант in варианты_произношения(чужое, предел=3, с_отдельными_словами=False):
            балл = max(балл, _ratio(слово, вариант.replace(" ", "")))
        for вариант in варианты_произношения(слово, предел=3, с_отдельными_словами=False):
            балл = max(балл, _ratio(вариант.replace(" ", ""), чужое))
    except Exception:
        pass
    if len(слово) >= 4 and чужое.startswith(слово[:4]):
        балл = max(балл, 84)
    # Сравнение по русскому звучанию: «wi-fi» и «fifine» - это одно и то же,
    # «dead» и «deck» слышатся почти одинаково.
    try:
        левый, правый = _скелет_слов(слово), _скелет_слов(чужое)
        if left_ok := (len(левый) >= 2 and len(правый) >= 2):
            балл = max(балл, _ratio(левый, правый))
    except Exception:
        pass
    return балл


def покрытие_слов(запрос, ключ):
    """Сколько слов запроса нашлось в названии (0..100)."""
    слова_запроса = _слова_сравнения(запрос)
    слова_ключа = _слова_сравнения(ключ)
    if not слова_запроса or not слова_ключа:
        return 0.0
    сумма = 0.0
    for слово in слова_запроса:
        сумма += max([_слово_похоже(слово, чужое) for чужое in слова_ключа] or [0])
    return сумма / len(слова_запроса)


def оценка_имени(запрос, ключ):
    """
    0..100: насколько название из базы похоже на услышанное.

    Три слагаемых: написание, русское звучание и покрытие слов.
    """
    з, к = normalize(запрос), normalize(ключ)
    if not з or not к:
        return 0
    зк, кк = з.replace(" ", ""), к.replace(" ", "")
    if з == к or зк == кк:
        return 100
    написание = _ratio(з, к)
    звучание = 0.0
    try:
        for вариант in варианты_произношения(к, предел=6, с_отдельными_словами=True):
            звучание = max(звучание, _ratio(з, вариант))
    except Exception:
        звучание = 0.0
    if len(зк) >= 3 and _скелет(зк) == _скелет(кк):
        звучание = 100.0
    одинаковый_звук = False
    try:
        левый, правый = _скелет_слов(з), _скелет_слов(к)
        одинаковый_звук = len(левый) >= 4 and левый == правый
    except Exception:
        одинаковый_звук = False
    # Покрытие считаем в обе стороны: сколько слов запроса отозвалось в
    # названии и сколько слов названия есть в запросе. Одностороннее
    # покрытие путало «дискорд» и «дискорд ptb».
    прямое = покрытие_слов(з, к)
    обратное = покрытие_слов(к, з)
    if прямое <= 0 or обратное <= 0:
        покрытие = 0.0
    else:
        покрытие = 2 * прямое * обратное / (прямое + обратное)
    балл = 0.34 * написание + 0.26 * звучание + 0.40 * покрытие
    if одинаковый_звук:
        # Согласные всей фразы совпали («медиа гет» = mediaget): это самый
        # надёжный признак того же названия, слышимость важнее написания.
        балл = max(балл, 95)
    return int(round(min(100.0, балл)))


_ШУМ_В_ИМЕНИ = ("desktop", "app", "apps", "x64", "x86", "win64", "win32", "64", "32",
                "update", "updater", "setup", "helper", "launcher", "exe")


def _ядро_имени(entry):
    """
    «Ядро» названия приложения: telegram и telegram desktop - это одно и то же.

    Убираем служебные хвосты (desktop, x64, helper...) и оболочку AppsFolder,
    но НЕ трогаем значимые слова: discord canary и discord ptb остаются
    разными программами.
    """
    путь = str(entry.get("target", "")).replace("/", "\\")
    часть = [кусок for кусок in путь.split("\\") if кусок.strip()]
    имя = часть[-1] if часть else путь
    if "!" in имя:
        # shell:AppsFolder\TelegramMessengerLLP.TelegramDesktop_t4vj0pshhgkwm!App
        имя = имя.split("!")[0]
        имя = имя.split("_")[0]
    имя = имя.split(".")[-1] if ("." in имя and not имя.lower().endswith((".exe", ".lnk"))) else имя
    имя = os.path.splitext(имя)[0]
    ядро = normalize(имя).replace(" ", "")
    изменилось = True
    while изменилось and len(ядро) > 4:
        изменилось = False
        for хвост in _ШУМ_В_ИМЕНИ:
            if ядро.endswith(хвост) and len(ядро) - len(хвост) >= 4:
                ядро = ядро[:-len(хвост)]
                изменилось = True
                break
    return ядро


def _семейство(entry):
    """Ключ «это одно и то же приложение» (по ядру названия)."""
    return _ядро_имени(entry) or normalize(str(entry.get("target", ""))).replace(" ", "")


def _вес_записи(entry):
    """Какую запись одного приложения лучше запускать."""
    # Настоящая программа важнее скрипта: .bat/.cmd запускает консоль и часто
    # это вообще не то приложение (прокси, разблокировщик). «Открой Telegram»
    # должно открывать Telegram.exe, а не первый попавшийся .bat.
    порядок = {"shell": 55, "file": 40, "uri": 30, "cmd": 8}
    вес = порядок.get(entry.get("kind", "file"), 40)
    путь = str(entry.get("target", "")).lower()
    if _это_скрипт(путь):
        вес -= 25
    if путь.endswith(".exe"):
        вес += 6
    if путь.endswith(".lnk"):
        вес += 8
    if any(плохое in путь for плохое in ("unins", "uninst", "setup", "installer", "readme")):
        вес -= 30
    return вес + int(entry.get("priority", 50)) / 100.0


def _имя_записи(entry):
    return os.path.splitext(os.path.basename(str(entry.get("target", ""))))[0]


# Известные программы, которые люди называют по-разному. Ключ - то, что
# получается после синонимов (ALIASES), значения - части имени файла.
# «Телеграмм», «телеграм декстоп», «тг» - всё это Telegram.exe, а не сайт
# и не прокси-скрипт, который лежит рядом.
БРЕНДЫ = {
    "telegram": ("telegram",),
    "discord": ("discord",),
    "steam": ("steam",),
    "whatsapp": ("whatsapp",),
    "viber": ("viber",),
    "skype": ("skype",),
    "zoom": ("zoom",),
    "lolka": ("lolka",),
    "teams": ("teams",),
}

# Слова в команде, которые означают «мне нужен сайт, а не программа».
_ПРОСИТ_САЙТ = ("веб", "web", "сайт", "браузер", "онлайн", "online")


def _бренд_запроса(query):
    """Какую известную программу просят (пусто, если это не про них)."""
    raw = normalize(window_target(query) or clean_target_name(query) or "")
    if not raw:
        return ""
    alias = normalize(ALIASES.get(raw, raw))
    for ключ in (alias, raw):
        if ключ in БРЕНДЫ:
            return ключ
        for бренд in БРЕНДЫ:
            if ключ.startswith(бренд + " ") or ключ == бренд:
                return бренд
    return ""


def _записи_бренда(бренд, база=None):
    """
    Все записи базы, которые ДЕЙСТВИТЕЛЬНО являются этой программой.

    Смотрим на путь к файлу, а не на подпись ярлыка: у людей Telegram
    называется и «Telegram», и «Telegram Desktop», и «Telegram Portable»,
    а рядом может лежать скрипт-разблокировщик с тем же словом в названии.
    Сайты (kind="uri") не подставляем: просили программу.
    """
    части = БРЕНДЫ.get(бренд, ())
    if not части:
        return []
    with _db_lock:
        база = apps_db if база is None else база
    найдено = []
    for ключ, entry in (база or {}).items():
        if str(entry.get("kind", "file")) == "uri":
            continue
        путь = str(entry.get("target", "")).lower().replace("/", "\\")
        имя = путь.rsplit("\\", 1)[-1]
        ядро = _ядро_имени(entry)
        if not any(часть in имя or ядро.startswith(часть) for часть in части):
            continue
        # «Telegram.exe» и «Telegram Desktop» - самое точное попадание.
        точность = 1 if ядро in (бренд, бренд + "desktop") else 0
        найдено.append((точность, _вес_записи(entry), ключ, entry))
    найдено.sort(key=lambda пункт: (пункт[0], пункт[1]), reverse=True)
    return [(ключ, entry) for _точность, _вес, ключ, entry in найдено]


def _открыть_известную_программу(query):
    """
    Открывает известную программу по её настоящему файлу.

    Возвращает True/False, если программа узнана, и None, если это не про
    неё - тогда работает обычный поиск по базе.
    """
    бренд = _бренд_запроса(query)
    if not бренд:
        return None
    текст = normalize(clean_target_name(query) or "")
    if any(слово in текст for слово in _ПРОСИТ_САЙТ):
        return None                    # «телеграм веб» - это сайт, не трогаем
    записи = _записи_бренда(бренд)
    if not записи:
        return None                    # не установлено - пусть ищет дальше
    ключ, entry = записи[0]
    _журнал("[Запуск] {} -> {} ({})".format(бренд, entry.get("target"), ключ))
    return _launch(entry)


def близкие_приложения(query, предел=3, running=None):
    """
    Самые близкие приложения к услышанному названию.

    Возвращает [{"key", "score", "entry", "ещё"}] по убыванию балла.
    «ещё» - другие записи того же приложения (запасной способ запуска).
    """
    запрос = window_target(query)
    if not запрос or len(запрос.replace(" ", "")) < 3:
        return []
    with _db_lock:
        база = apps_db if running is None else running
    if not база:
        return []

    # Знакомые программы Windows («блокнот», «калькулятор», «paint») ставим
    # первыми: их надёжный путь - настоящий exe, а не ярлык из Store, который
    # мог открываться молча. Ссылки и разделы настроек сюда не подставляем -
    # их открывает обычный поиск по базе.
    системная = _match_dictionary(запрос, BUILTIN_APPS, threshold=85)
    база_ответ = []
    if системная:
        путь = _путь_системной_программы(системная)
        if путь:
            # Знакомая программа Windows: дальше базу не перебираем. Это и
            # правильный ответ, и заметно быстрее - не тратим время на поиск
            # по сотням ярлыков, когда ответ уже известен.
            return [{"key": запрос, "score": 100,
                     "entry": {"target": путь, "kind": "file",
                               "priority": 60},
                     "ещё": ()}]

    # 1. Кандидаты: поиск по звучанию, поиск по написанию и точные варианты.
    кандидаты = {}
    try:
        for ключ, _балл, запись in voice_apps(query, running):
            if ключ in база:
                кандидаты[ключ] = база[ключ]
    except Exception:
        pass
    try:
        запись, _балл = resolve_app(запрос, threshold=config.app_threshold("retry"))
        if запись:
            for ключ, значение in база.items():
                if значение is запись and ключ not in кандидаты:
                    кандидаты[ключ] = значение
                    break
    except Exception:
        pass
    for вариант in _candidates(запрос):
        if вариант in база:
            кандидаты[вариант] = база[вариант]
    # Соседи по названию: без них Арсенал не замечал, что рядом есть второе
    # похожее приложение, и молча выбирал одно.
    if len(база) <= 8000:
        for ключ, запись in база.items():
            if ключ in кандидаты or _is_junk(ключ):
                continue
            if покрытие_слов(запрос, ключ) >= 60:
                кандидаты[ключ] = запись
    if not кандидаты:
        return база_ответ[:предел]

    # 2. Добираем остальные записи тех же приложений - чтобы выбрать ту,
    #    которая реально запускает программу, а не упавший exe.
    семьи = {_семейство(запись) for запись in кандидаты.values()}
    if семьи and len(база) <= 8000:
        for ключ, запись in база.items():
            if ключ not in кандидаты and _семейство(запись) in семьи:
                кандидаты[ключ] = запись

    # 3. Сильный сигнал от проверенного поиска по звучанию.
    try:
        звонкий_ключ, звонкий_балл = найти_по_звучанию(
            запрос, порог=config.app_threshold("retry"), database=база)
    except Exception:
        звонкий_ключ, звонкий_балл = None, 0
    звонкая_семья = None
    if звонкий_ключ and звонкий_ключ in база:
        звонкая_семья = _семейство(база[звонкий_ключ])

    # 4. Оценка по семействам: одно приложение - одна строка результата.
    группы = {}
    for ключ, запись in кандидаты.items():
        группы.setdefault(_семейство(запись), []).append((ключ, запись))

    итоги = []
    for семья, записи in группы.items():
        лучший_балл, лучшее_имя, лучшая_запись, запасные = 0, "", None, []
        for ключ, запись in записи:
            балл = оценка_имени(запрос, ключ)
            # Поиск по звучанию подтверждает кандидата, но не поднимает его
            # выше соседей: иначе «дискорд канарейка» открывал обычный Discord.
            if звонкая_семья == семья and покрытие_слов(запрос, ключ) >= 85:
                балл = max(балл, int(звонкий_балл * 0.95))
            if балл > лучший_балл:
                лучший_балл, лучшее_имя = балл, ключ
            if лучшая_запись is None or _вес_записи(запись) > _вес_записи(лучшая_запись):
                if лучшая_запись is not None:
                    запасные.append(лучшая_запись)
                лучшая_запись = запись
            else:
                запасные.append(запись)
        if not лучшая_запись or лучший_балл < 45:
            continue
        запасные = [запись for запись in запасные if запись is not лучшая_запись]
        запасные.sort(key=_вес_записи, reverse=True)
        итоги.append({"key": лучшее_имя or _имя_записи(лучшая_запись),
                      "score": лучший_балл,
                      "entry": лучшая_запись,
                      "ещё": запасные[:2]})

    итоги.sort(key=lambda пункт: (-пункт["score"], пункт["key"]))
    итоги = итоги[:предел]
    if база_ответ:
        итоги = база_ответ + [пункт for пункт in итоги
                              if пункт["key"] != запрос]
        итоги = итоги[:предел]
    return итоги


_скан_кэш = {"когда": 0.0, "база": {}}


def _быстрый_скан_программ(свежесть=120.0):
    """
    Свежий взгляд на компьютер: ярлыки меню Пуск, установленные программы,
    папки программ и лаунчеры.

    Нужен, когда в старой базе программы нет или название в ней записано
    иначе: «найди похожее на компьютере». Результат держим две минуты,
    чтобы повторная команда не сканировала заново.
    """
    сейчас = time.monotonic()
    if _скан_кэш["база"] and сейчас - _скан_кэш["когда"] < свежесть:
        return _скан_кэш["база"]
    база = {}
    for источник in (scan_start_apps, scan_start_menu, scan_uninstall_keys,
                     scan_app_paths, scan_steam_games, scan_epic_games):
        try:
            часть = источник() or {}
        except Exception as exc:
            _журнал(f"[Поиск] {источник.__name__}: {exc}")
            continue
        for ключ, запись in часть.items():
            старая = база.get(ключ)
            if старая is None or старая.get("priority", 0) < запись.get("priority", 0):
                база[ключ] = запись
    if база:
        _скан_кэш["база"] = база
        _скан_кэш["когда"] = сейчас
        _журнал(f"[Поиск] осмотрел компьютер: {len(база)} программ.")
    return база


def открыть_по_свежему_скану(query, порог=74):
    """
    Ищет самую похожую программу по свежему сканированию компьютера.

    Сравнивается так же, как обычный поиск: написание, русское звучание
    латинского названия и покрытие слов. Поэтому подходит любое приложение,
    даже если его нет в базе или оно названо по-английски.
    """
    запрос = window_target(query)
    if not запрос or len(запрос.replace(" ", "")) < 3:
        return False
    база = _быстрый_скан_программ()
    if not база:
        return False
    оценки = []
    for ключ, запись in база.items():
        if _is_junk(ключ):
            continue
        балл = оценка_имени(запрос, ключ)
        if балл >= 45:
            оценки.append((балл, ключ, запись))
    оценки.sort(key=lambda пункт: -пункт[0])
    for балл, ключ, запись in оценки[:3]:
        if балл < порог:
            break
        if not local_allowed(запись, запрос):
            continue
        _журнал(f"[Поиск] {запрос} -> {ключ} ({балл})")
        if _launch(запись):
            try:
                with _db_lock:
                    apps_db[ключ] = запись
            except Exception:
                pass
            return True
    if оценки:
        _журнал(f"[Поиск] «{запрос}»: самое похожее - "
                f"{оценки[0][1]} ({оценки[0][0]}%), этого мало.")
    return False


def быстрое_открытие(query):
    """
    Мгновенное открытие знакомой программы Windows.

    Возвращает:
        None  - это не про системную программу, пусть ищет обычный путь;
        True  - открыл;
        False - программа узнана, но открыть не удалось (скажем честно).
    """
    запрос = window_target(query)
    if not запрос:
        return None
    системная = _match_dictionary(запрос, BUILTIN_APPS, threshold=85)
    if not системная:
        return None
    return open_builtin(запрос)


def open_application(query, allow_sites=True):
    """
    Главная точка входа: открывает приложение, раздел параметров или сайт.

    allow_sites=False - браузер не открывать ни при каких условиях. Это для
    голосовой команды «открой ...»: человек просит то, что есть на его
    компьютере, а не сайт. Раньше «открой тим» (Microsoft Teams) открывало
    браузер, и выглядело это как ошибка.
    """
    target = clean_target_name(query)
    if not target:
        return False

    # Знакомые программы Windows (блокнот, калькулятор, paint, корзина,
    # диспетчер задач) запускаем своим путём и раньше базы ярлыков: ярлык
    # Store-программы мог открываться молча и ничего не делать.
    системная = _match_dictionary(window_target(query) or target,
                                 BUILTIN_APPS, threshold=82)
    if системная and open_builtin(window_target(query) or target):
        return True

    if "параметр" in target or "настройк" in target:
        if open_settings(target):
            return True

    if "яндекс" in target and "музык" in target:
        return open_yandex_music_app()

    # Известные программы (Telegram, Discord, Steam...) открываем по их
    # собственному файлу: «телеграмм», «телеграм декстоп», «тг», «телега» -
    # всё это одна и та же программа, как её ни назови.
    известная = _открыть_известную_программу(query)
    if известная is not None:
        return известная

    if not allow_sites:
        raw = window_target(query)
        alias = normalize(ALIASES.get(raw,raw))
        if alias in BUILTIN_APPS or raw in BUILTIN_APPS:
            return open_builtin(raw if raw in BUILTIN_APPS else alias)
        choices = voice_apps(query)
        if len(choices)==1 and choices[0][1]>=99:
            entry = choices[0][2]
            return local_allowed(entry,raw) and _launch(entry)
        if raw in SETTINGS_PAGES:
            return _launch({"target":SETTINGS_PAGES[raw],"kind":"uri"})
        # В базе ничего подходящего не нашлось - осматриваем компьютер:
        # программа может быть установлена, но записана иначе.
        return открыть_по_свежему_скану(query)

    if open_builtin(target):
        return True

    entry, score = resolve_app(target, threshold=config.app_threshold("search"))
    if entry:
        _журнал(f"[Запуск] {target} -> {entry['target']} ({score})")
        if _launch(entry):
            return True

    if allow_sites and open_site(target):
        return True

    page = _match_dictionary(target, SETTINGS_PAGES, threshold=88)
    if page:
        return _launch({"target": page, "kind": "uri"})

    # Ни ярлык, ни сайт не подошли - осматриваем компьютер заново.
    return открыть_по_свежему_скану(query)


# ============================ ЗАКРЫТИЕ ============================


def _running_processes():
    processes = []
    if psutil is None:
        return processes
    for process in psutil.process_iter(["pid", "name", "exe"]):
        try:
            info = process.info
            name = (info.get("name") or "").strip()
            if not name or name.lower() in PROTECTED_PROCESSES:
                continue
            processes.append((process, name, info.get("exe") or ""))
        except Exception:
            continue
    return processes


_window_result = threading.local()


def window_message():
    return getattr(_window_result, "message", "") or "Не удалось выбрать одно окно."


def window_target(query):
    text = normalize(query)
    text = re.sub(r"^(?:закройте|откройте|сверните|сверни|закрой|закрыть|открой|запусти)\s+", "", text)
    text = re.sub(r"^(?:окно|клиент|приложение|программу|ярлык)\s+", "", text)
    text = re.sub(r"\s+exe$", "", text)
    target = clean_target_name(text)
    if target and config is not None:
        ref = config.app_nicknames().get(target, "")
        if ref.startswith(("builtin:", "index:")):
            return ref.partition(":")[2]
    return target


def _exe_from_entry(entry):
    if not entry or entry.get("kind") != "file":
        return ""
    path = str(entry.get("target", ""))
    if path.lower().endswith(".lnk") and IS_WINDOWS:
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                path = win32com.client.Dispatch("WScript.Shell").CreateShortcut(path).TargetPath
            finally:
                pythoncom.CoUninitialize()
        except Exception:
            return ""
    return path if path and path.lower().endswith(".exe") else ""


def _window_processes(query):
    """Точное имя, ярлык или известный процесс приложения. Без поиска по подстроке."""
    target = window_target(query)
    if not target or target in ("st", "ст", "эс ти"):
        return {}
    alias = normalize(ALIASES.get(target, target))
    with _db_lock:
        entry = apps_db.get(target) or apps_db.get(alias)
        if not entry:
            keys = [k for k in apps_db if k.replace(" ","") == alias.replace(" ","")]
            if len(keys)==1:
                entry = apps_db[keys[0]]
    path = _exe_from_entry(entry)
    base = normalize(BUILTIN_APPS.get(alias, alias)).replace(" ", "")
    names = {base}
    if target in ("браузер","браузер по умолчанию"):
        path = браузер_по_умолчанию()
        if not path:
            return {}
        names.clear()
    if path and target not in _BROWSER_NAMES and not target.startswith("браузер") and not local_allowed(dict(kind="file",target=path),target):
        path = ""
    if path:
        leaf = normalize(ntpath.splitext(ntpath.basename(path))[0]).replace(" ", "")
        if leaf not in ("update","launcher","rundll32","cmd","powershell","explorer","msiexec"):
            names.add(leaf)
    for key, helpers in (("steam", ("steamwebhelper",)), ("mediaget", ("mediaget2",)),
                         ("calc", ("calculatorapp","calculator")), ("wt", ("windowsterminal",)),
                         ("microsoftteams", ("msteams","teams")), ("word", ("winword",)),
                         ("powerpoint", ("powerpnt",)), ("obsstudio", ("obs64","obs32")),
                         ("visualstudiocode", ("code",)), ("googlechrome", ("chrome",)),
                         ("microsoftedge", ("msedge",)), ("yandex", ("browser",)),
                         ("pycharm", ("pycharm64",)), ("telegramdesktop", ("telegram",))):
        if key in names:
            names.update(helpers)
    matches = {}
    for process, name, exe in _running_processes():
        if process.pid == os.getpid() or name.lower() in PROTECTED_PROCESSES:
            continue
        stem = normalize(ntpath.splitext(name)[0]).replace(" ", "")
        if base == "yandex" and stem == "browser" and "yandex" not in exe.lower():
            continue
        if stem in names:
            matches[process.pid] = process
    return matches


def _request_window(query, minimize):
    """Выбираем основное окно и отправляем штатный запрос без завершения процесса."""
    _window_result.message = ""
    if not IS_WINDOWS:
        return False
    try:
        import win32gui as gui
        import win32process as api
        import win32con as codes
        target = window_target(query)
        if target in ("st", "ст", "эс ти"):
            _window_result.message = "Расслышал только эс ти. Если это Стим, скажите название полностью."
            return False
        matches = _window_processes(query)
        if not matches:
            _window_result.message = "Не нашёл запущенную программу с таким именем."
            return False
        windows = []
        def collect(hwnd, _):
            try:
                if not gui.IsWindowVisible(hwnd):
                    return True
                pid = api.GetWindowThreadProcessId(hwnd)[1]
                if pid not in matches:
                    return True
                title = gui.GetWindowText(hwnd).strip()
                if not title:
                    return True
                if hasattr(codes, "GW_OWNER") and gui.GetWindow(hwnd, codes.GW_OWNER):
                    return True
                if hasattr(codes, "GWL_EXSTYLE") and gui.GetWindowLong(hwnd, codes.GWL_EXSTYLE) & 0x80:
                    return True
                if gui.GetClassName(hwnd) in ("Shell_TrayWnd","Progman","WorkerW","#32770"):
                    return True
                windows.append((hwnd, pid, title))
            except Exception:
                pass
            return True

        gui.EnumWindows(collect, None)
        if not windows:
            _window_result.message = "Программа запущена, но не вижу её окна. Возможно, она в трее."
            return False
        if ALIASES.get(target, target) == "steam":
            primary = [w for w in windows if w[2].casefold() == "steam"]
            if primary:
                windows = primary
            else:
                windows = [w for w in windows if re.match(r"^steam\s*[-–—|:]",w[2],re.I)]
        if len(windows) != 1:
            _window_result.message = ("Несколько окон. Выберите нужное и скажите «закрой активное окно»."
                                      if windows else "Не вижу главного окна Steam. Откройте библиотеку.")
            return False
        hwnd, pid, title = windows[0]
        if (not matches[pid].is_running() or api.GetWindowThreadProcessId(hwnd)[1] != pid
                or gui.GetWindowText(hwnd).strip() != title):
            _window_result.message = "Окно изменилось. Повторите команду."
            return False
        if minimize:
            gui.PostMessage(hwnd, codes.WM_SYSCOMMAND, codes.SC_MINIMIZE, 0)
        else:
            gui.PostMessage(hwnd, codes.WM_CLOSE, 0, 0)
        return True
    except Exception as exc:
        _window_result.message = "Windows не приняла команду для этого окна."
        _журнал(f"[Окно] Не удалось передать команду: {exc}")
        return False


# ================= ЗАКРЫТИЕ ПО ЗАГОЛОВКУ ОКНА =================
#
# Раньше закрытие искало программу только по имени процесса: taskmgr.exe,
# wps.exe, Code.exe. Из-за этого «закрой диспетчер задач» и «закрой WPS
# Office» не срабатывали, хотя открытие тех же программ работало: в базе
# они записаны ярлыками. Теперь, если по процессу не нашлось, ищем по
# ЗАГОЛОВКАМ ОКОН - там написано ровно то, что человек произносит.
#
# Процесс не убиваем: посылаем окну обычное «закрыть», как крестиком.

def _имя_процесса(pid):
    """Имя exe по номеру процесса (taskmgr.exe и т. п.)."""
    if psutil is None:
        return ""
    try:
        return str(psutil.Process(pid).name() or "")
    except Exception:
        return ""


def _перечислить_окна():
    """
    Все видимые окна с заголовком: [(hwnd, pid, заголовок)].

    Отдельная функция, чтобы её можно было проверить без Windows.
    """
    if not IS_WINDOWS:
        return []
    try:
        import win32gui
        import win32process
    except Exception:
        return []
    окна = []

    def собрать(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            заголовок = win32gui.GetWindowText(hwnd).strip()
            if not заголовок:
                return True
            if win32gui.GetClassName(hwnd) in ("Shell_TrayWnd", "Progman", "WorkerW"):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if not pid or pid == os.getpid():
                return True
            окна.append((hwnd, int(pid), заголовок))
        except Exception:
            pass
        return True

    try:
        win32gui.EnumWindows(собрать, None)
    except Exception:
        return окна
    return окна


def _послать_закрытие(hwnd, minimize=False):
    """Обычное «закрыть» (или «свернуть») для окна. Процесс не убиваем."""
    if not IS_WINDOWS:
        return False
    try:
        import win32con
        import win32gui
        if minimize:
            win32gui.PostMessage(hwnd, win32con.WM_SYSCOMMAND, win32con.SC_MINIMIZE, 0)
        else:
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        return True
    except Exception as exc:
        _журнал(f"[Окно] Не удалось передать команду в окно: {exc}")
        return False


# Эти процессы закрываем только «по-хорошему»: их завершение означает
# перезапуск оболочки Windows или потерю несохранённой работы.
НЕ_ЗАВЕРШАТЬ = {"explorer.exe", "sihost.exe", "ctfmon.exe", "dwm.exe"}


def _завершить_процесс(pid, ждать=2.0):
    """
    Запасной способ: завершить программу.

    Нужен, когда окно не принимает команду «закрыть»: так ведут себя окна,
    запущенные от имени администратора (диспетчер задач). Сначала просим
    программу закрыться обычным образом, и только потом завершаем.
    """
    if psutil is None or not pid:
        return False
    try:
        process = psutil.Process(pid)
        имя = (process.name() or "").lower()
        if имя in PROTECTED_PROCESSES or имя in НЕ_ЗАВЕРШАТЬ:
            _журнал(f"[Окно] {имя} не завершаю: это часть Windows.")
            return False
        process.terminate()
        try:
            process.wait(timeout=ждать)
        except Exception:
            process.kill()
        _журнал(f"[Окно] Программа {имя} завершена (окно не приняло команду).")
        return True
    except Exception as exc:
        _журнал(f"[Окно] Не удалось завершить программу: {exc}")
        return False


def _своё_окно(заголовок, процесс):
    """Окно самого Арсенала и служебные окна Windows закрывать нельзя."""
    низ = str(заголовок).lower()
    if "арсенал" in низ and ("рабочее пространство" in низ or "консоль" in низ):
        return True
    return str(процесс).lower() in PROTECTED_PROCESSES


def окна_приложения(query):
    """
    Окна, похожие на услышанное название: [(балл, hwnd, pid, заголовок, процесс)].

    Сравниваем запрос и с заголовком окна, и с именем программы: «закрой
    WPS Office» находит окно «WPS Office - документ» и процесс wps.exe.
    """
    запрос = window_target(query)
    if not запрос or len(запрос.replace(" ", "")) < 3:
        return []
    найдено = []
    for hwnd, pid, заголовок in _перечислить_окна():
        процесс = _имя_процесса(pid)
        if _своё_окно(заголовок, процесс):
            continue
        балл = max(оценка_имени(запрос, заголовок),
                   оценка_имени(запрос, os.path.splitext(процесс)[0]))
        if балл >= 60:
            найдено.append((балл, hwnd, pid, заголовок, процесс))
    найдено.sort(key=lambda пункт: -пункт[0])
    return найдено


def _запущенные_программы():
    """
    Все запущенные программы: [(pid, имя без .exe)].

    Служебные процессы Windows и оболочку пропускаем: их закрывать нельзя.
    """
    if psutil is None:
        return []
    try:
        процессы = psutil.process_iter(["pid", "name"])
    except Exception:
        return []
    итог = []
    for процесс in процессы:
        try:
            инфо = процесс.info
            имя = (инфо.get("name") or "").strip()
            if not имя:
                continue
            низ = имя.lower()
            if низ in PROTECTED_PROCESSES or низ in НЕ_ЗАВЕРШАТЬ:
                continue
            итог.append((инфо.get("pid"), os.path.splitext(имя)[0]))
        except Exception:
            continue
    return итог


def закрыть_по_процессам(query, порог=62):
    """
    Последняя попытка закрытия: ищем похожее название среди ЗАПУЩЕННЫХ программ.

    Окна бывают без заголовка (или заголовок чужой), а программа при этом
    работает. Тогда сравниваем услышанное название с именами запущенных
    программ тем же сравнением - написание плюс русское звучание, - поэтому
    «закрой лоадер» находит loader.exe, а «закрой медиагет» - mediaget.exe.
    """
    запрос = window_target(query)
    if not запрос or len(запрос.replace(" ", "")) < 3:
        return False
    оценки = []
    for pid, имя in _запущенные_программы():
        балл = оценка_имени(запрос, имя)
        if балл:
            оценки.append((балл, pid, имя))
    if not оценки:
        return False
    оценки.sort(key=lambda пункт: -пункт[0])
    лучший = оценки[0]
    if лучший[0] < порог:
        _журнал(f"[Окно] «{запрос}»: ближайшее среди запущенных - "
                f"{лучший[2]} ({лучший[0]}%), мало.")
        return False
    # Два почти одинаковых названия - не угадываем, чтобы не закрыть чужое.
    for балл, pid, имя in оценки[1:]:
        if балл >= лучший[0] - 2 and имя.lower() != лучший[2].lower():
            _журнал(f"[Окно] «{запрос}»: подходят и {лучший[2]}, и {имя} - не угадываю.")
            return False
    _журнал(f"[Окно] «{запрос}» -> программа {лучший[2]} ({лучший[0]}%).")
    if _завершить_процесс(лучший[1]):
        _window_result.message = ""
        return True
    return False


def закрыть_по_заголовку(query, minimize=False):
    """Закрывает (или сворачивает) окно, найденное по названию."""
    if not IS_WINDOWS:
        return False
    окна = окна_приложения(query)
    if not окна:
        return False
    лучший = окна[0]
    if best_same := [пункт for пункт in окна if пункт[0] >= лучший[0] - 2]:
        # если несколько окон одного процесса - закрываем самое похожее
        лучший = best_same[0]
    if _послать_закрытие(лучший[1], minimize=minimize):
        _журнал(f"[Окно] {'Свернул' if minimize else 'Закрываю'} «{лучший[3]}» "
              f"({лучший[4] or 'процесс ' + str(лучший[2])}, "
              f"совпадение {лучший[0]}%).")
        _window_result.message = ""
        return True
    if minimize:
        _window_result.message = (f"Не смог свернуть «{лучший[3]}»: окно запущено "
                                  f"от имени администратора.")
        return False
    # Окно не приняло команду - закрываем саму программу.
    if _завершить_процесс(лучший[2]):
        _window_result.message = ""
        return True
    _window_result.message = (
        f"Не смог закрыть «{лучший[3]}»: программа запущена от имени "
        f"администратора. Закройте её вручную или запустите Арсенал "
        f"от имени администратора.")
    return False


def minimize_application(query):
    if _request_window(query, minimize=True):
        return True
    return закрыть_по_заголовку(query, minimize=True)


def close_application(query):
    if _request_window(query, minimize=False):
        return True
    if закрыть_по_заголовку(query, minimize=False):
        return True
    # Окна с подходящим заголовком нет - смотрим, что вообще запущено.
    if закрыть_по_процессам(query):
        return True
    if not getattr(_window_result, "message", ""):
        _window_result.message = (f"Не вижу запущенного окна «{window_target(query)}». "
                                  f"Проверьте название или скажите «сверни …».")
    return False


def foreground_process():
    """Какое приложение сейчас в фокусе: (имя процесса, заголовок окна)."""
    if not IS_WINDOWS:
        return "", ""
    try:
        user32 = ctypes.windll.user32
        handle = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(handle)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        title = buffer.value
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        name = ""
        if psutil is not None:
            try:
                name = psutil.Process(pid.value).name()
            except Exception:
                name = ""
        return name, title
    except Exception:
        return "", ""


# ============================ БРАУЗЕР ============================


# ============================ БРАУЗЕР ПО УМОЛЧАНИЮ ============================
# Раньше ссылки открывались через модуль webbrowser: он берёт первый браузер,
# который найдёт, а не тот, что выбран в системе. Из-за этого «найди в
# браузере» могло открыться в старом или нежелательном браузере, а иногда и
# вовсе не открыться. Теперь путь один и надёжный: спрашиваем Windows, какой
# браузер назначен по умолчанию, и запускаем ссылку им.


def браузер_по_умолчанию():
    """
    Путь к браузеру по умолчанию. Пустая строка, если узнать не удалось.

    Смотрим так же, как это делает Windows: настройку пользователя
    (UserChoice) для http, затем для https. Это надёжнее, чем перебор
    известных браузеров по списку.
    """
    if os.name != 'nt':
        return ''
    try:
        import winreg
    except Exception:
        return ''
    ключ = (r"Software\Microsoft\Windows\Shell\Associations"
            r"\UrlAssociations\{}\UserChoice")
    for схема in ('https', 'http'):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ключ.format(схема)) as к:
                prog_id, _ = winreg.QueryValueEx(к, "ProgId")
        except Exception:
            continue
        prog_id = str(prog_id or '')
        if not prog_id:
            continue
        # ProgId вида ChromeHTML.Dq8yd1hfqs1do / MSEdgeHTM / FirefoxURL-...
        if prog_id.lower().startswith('msedge'):
            return _найти_по_имени('msedge.exe')
        if prog_id.lower().startswith('chrome'):
            return _найти_по_имени('chrome.exe')
        if prog_id.lower().startswith('firefox'):
            return _найти_по_имени('firefox.exe')
        if prog_id.lower().startswith('brave'):
            return _найти_по_имени('brave.exe')
        if prog_id.lower().startswith('opera'):
            return _найти_по_имени('opera.exe')
        if prog_id.lower().startswith('vivaldi'):
            return _найти_по_имени('vivaldi.exe')
        if prog_id.lower().startswith('yandex'):
            return _найти_по_имени('browser.exe')
        # общий случай: в реестре у ProgId есть путь к программе
        for корень in (r"Software\Classes\{}\shell\open\command",
                       r"{}\shell\open\command"):
            try:
                with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                                    корень.format(prog_id)) as к:
                    команда, _ = winreg.QueryValueEx(к, "")
                путь = _путь_из_команды(str(команда or ''))
                if путь and os.path.isfile(путь):
                    return путь
            except Exception:
                continue
    return ''


def _путь_из_команды(команда):
    """Из строки запуска вынимает путь к программе."""
    команда = команда.strip()
    if not команда:
        return ''
    if команда.startswith('"'):
        конец = команда.find('"', 1)
        return команда[1:конец] if конец > 0 else ''
    первое = команда.split()[0]
    return первое if первое.lower().endswith('.exe') else ''


def _найти_по_имени(имя):
    """Ищет файл браузера в обычных местах установки."""
    if not имя:
        return ''
    try:
        результат = subprocess.run(['where', имя], capture_output=True,
                                   text=True, timeout=10, **_тихий_запуск())
        строки = [с.strip() for с in (результат.stdout or '').splitlines()
                  if с.strip().lower().endswith('.exe')]
        if строки:
            return строки[0]
    except Exception:
        pass
    корни = [
        os.environ.get('PROGRAMFILES', r'C:\Program Files'),
        os.environ.get('PROGRAMFILES(X86)', r'C:\Program Files (x86)'),
        os.environ.get('LOCALAPPDATA', ''),
    ]
    варианты = {
        'chrome.exe': [r'Google\Chrome\Application\chrome.exe'],
        'msedge.exe': [r'Microsoft\Edge\Application\msedge.exe'],
        'firefox.exe': [r'Mozilla Firefox\firefox.exe'],
        'brave.exe': [r'BraveSoftware\Brave-Browser\Application\brave.exe'],
        'opera.exe': [r'Opera\launcher.exe', r'Opera\opera.exe'],
        'browser.exe': [r'Yandex\YandexBrowser\Application\browser.exe'],
    }
    for корень in корни:
        if not корень:
            continue
        for часть in варианты.get(имя, []):
            путь = os.path.join(корень, часть)
            if os.path.isfile(путь):
                return путь
    return ''


def открыть_в_браузере(ссылка, тихо=False):
    """
    Открывает ссылку в браузере по умолчанию. Возвращает True при успехе.

    Сначала - браузер из настроек Windows. Если узнать не удалось, просим
    Windows открыть ссылку саму (os.startfile) - тогда выбор браузера делает
    система. Модуль webbrowser оставлен последним средством: он может взять
    не тот браузер.
    """
    if not ссылка:
        return False
    if not ссылка.lower().startswith(('http://', 'https://')):
        ссылка = 'https://' + ссылка
    браузер = браузер_по_умолчанию()
    if браузер:
        try:
            subprocess.Popen([браузер, ссылка], close_fds=True,
                             **_quiet())
            if not тихо:
                print(f"[Браузер] Открываю в браузере по умолчанию "
                      f"({os.path.basename(браузер)}).")
            return True
        except Exception as exc:
            print(f"[Браузер] Не удалось запустить {браузер}: {exc}")
    if os.name == 'nt':
        try:
            # Самый надёжный способ: пусть Windows сама выберет браузер.
            os.startfile(ссылка)          # noqa: S606 - это Windows-путь
            if not тихо:
                print("[Браузер] Открываю через Windows (браузер по умолчанию).")
            return True
        except Exception as exc:
            print(f"[Браузер] Windows не открыла ссылку: {exc}")
    try:
        webbrowser.open(ссылка)
        return True
    except Exception as exc:
        print(f"[Браузер] Открыть ссылку не удалось: {exc}")
        return False


def ссылка_поиска(запрос):
    """Ссылка на поиск фразы в Яндексе."""
    запрос = (запрос or '').strip()
    return "https://yandex.ru/search/?text=" + urllib.parse.quote_plus(запрос)


def search_web(query):
    """Открывает сайт по названию или ищет фразу в Яндексе."""
    text = normalize(query)
    for junk in (
        "открой в браузере", "открой сайт", "в браузере", "в интернете", "в инете",
        "найди в интернете", "найди в инете", "загугли", "поищи", "найди", "поиск",
        "открой", "сайт",
    ):
        text = text.replace(junk, " ")
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return открыть_в_браузере("https://ya.ru")
    if open_site(text):
        return True
    # Не нашли готовый сайт - значит ищем фразу в поиске, но только в
    # браузере по умолчанию.
    return открыть_в_браузере(ссылка_поиска(text))


if __name__ == "__main__":
    scan_drives_background(force=True)
    scan_done.wait(timeout=300)
    print(f"Найдено записей: {len(apps_db)}")
    for name in list(apps_db)[:40]:
        print(" -", name, "->", apps_db[name]["target"])

