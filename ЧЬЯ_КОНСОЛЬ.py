# -*- coding: utf-8 -*-
"""
ЧЬЯ_КОНСОЛЬ.py - показывает, откуда взялось чёрное окно командной строки.

Спор «Арсенал открывает консоль или это Telegram» решается за один запуск:
скрипт перечисляет все видимые окна консоли и для каждого пишет, какой
процесс его создал, кто родитель и какая была командная строка. Сразу
видно: это Арсенал запускал .bat, это своя консоль Арсенала, а это окно
осталось от закрытой программы.

    python ЧЬЯ_КОНСОЛЬ.py              - показать отчёт
    python ЧЬЯ_КОНСОЛЬ.py --закрыть    - закрыть ОСТАТКИ (спросит подтверждение)

Отчёт сохраняется в  %LOCALAPPDATA%\\Arsenal\\консоли.txt
"""

import os
import sys
import time


def _не_windows():
    print("Эта проверка нужна только на Windows.")
    return 1


if not sys.platform.startswith("win"):
    if __name__ == "__main__":
        sys.exit(_не_windows())

try:
    import ctypes
    from ctypes import wintypes
except Exception:                                  # pragma: no cover
    ctypes = None

try:
    import psutil
except Exception:
    psutil = None


# Классы окон, которые Windows считает консолью.
КЛАССЫ_КОНСОЛИ = {
    "consolewindowclass": "консоль Windows",
    "cascadia_hosting_window_class": "Терминал Windows",
    "pseudoconsolewindow": "псевдоконсоль",
    "windowsterminal": "Терминал Windows",
}

# Программы, которые сами являются консолью.
ПРОЦЕССЫ_КОНСОЛИ = {
    "cmd.exe", "powershell.exe", "pwsh.exe", "conhost.exe",
    "windowsterminal.exe", "wt.exe", "openconsole.exe", "bash.exe",
    "wsl.exe", "python.exe", "pythonw.exe", "py.exe",
}


def _окна():
    """Все видимые окна верхнего уровня: (hwnd, заголовок, класс, pid)."""
    if ctypes is None:
        return []
    user32 = ctypes.windll.user32
    найдено = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def обработать(hwnd, _параметр):
        if not user32.IsWindowVisible(hwnd):
            return True
        длина = user32.GetWindowTextLengthW(hwnd)
        заголовок = ""
        if длина > 0:
            буфер = ctypes.create_unicode_buffer(длина + 1)
            user32.GetWindowTextW(hwnd, буфер, длина + 1)
            заголовок = буфер.value or ""
        класс = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, класс, 256)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        найдено.append((hwnd, заголовок, (класс.value or "").lower(), pid.value))
        return True

    user32.EnumWindows(обработать, 0)
    return найдено


def _процесс(pid):
    """Что за процесс: имя, родитель, командная строка, время запуска."""
    сведения = {"имя": "?", "pid": pid, "родитель": "?", "родитель_pid": 0,
                "команда": "", "запущен": ""}
    if psutil is None or not pid:
        return сведения
    try:
        процесс = psutil.Process(pid)
        сведения["имя"] = (процесс.name() or "?").lower()
        try:
            сведения["команда"] = (процесс.cmdline() or [])
            сведения["команда"] = " ".join(сведения["команда"])
        except Exception:
            pass
        try:
            сведения["запущен"] = time.strftime(
                "%H:%M:%S", time.localtime(процесс.create_time()))
        except Exception:
            pass
        try:
            родитель = процесс.parent()
            if родитель is not None:
                сведения["родитель"] = (родитель.name() or "?").lower()
                сведения["родитель_pid"] = родитель.pid
        except Exception:
            сведения["родитель"] = "завершён"
    except Exception:
        сведения["имя"] = "завершён"
    return сведения


def _своя_консоль():
    """Есть ли консоль у самого Арсенала (и этого скрипта)."""
    if ctypes is None:
        return 0, ""
    try:
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
    except Exception:
        return 0, ""
    заголовок = ""
    if hwnd:
        длина = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
        if длина > 0:
            буфер = ctypes.create_unicode_buffer(длина + 1)
            ctypes.windll.user32.GetWindowTextW(hwnd, буфер, длина + 1)
            заголовок = буфер.value or ""
    return hwnd, заголовок


def _вывод(сведения):
    """Кто виноват и что с этим делать - простыми словами."""
    имя = сведения["имя"]
    родитель = сведения["родитель"]
    команда = сведения["команда"].lower()
    if имя in ("python.exe", "pythonw.exe", "py.exe"):
        return ("Это своя консоль Арсенала: его запустили из Арсенал.bat или "
                "из командной строки. Новый Арсенал прячет её сам, а пока - "
                "запускайте Арсенал с рабочего стола (ярлык идёт через "
                "pythonw.exe) или скажите «Арсенал».")
    if имя == "cmd.exe" and (".bat" in команда or ".cmd" in команда):
        return ("Арсенал запускал .bat-скрипт (старая версия). Обновите "
                "indexer.py из ЗАМЕНА_ПОСЛЕДНЯЯ.zip - там запуск идёт через "
                "wscript, без окна.")
    if имя == "cmd.exe" and родитель in ("завершён", "explorer.exe", "?"):
        return ("Окно осталось от закрытой программы: cmd уже ничего не "
                "делает. Его можно просто закрыть - на Арсенал это не влияет.")
    if имя in ("windowsterminal.exe", "wt.exe", "openconsole.exe"):
        return ("Это окно «Терминала Windows». Проверьте вкладки внутри него: "
                "если вкладка называется так же, как ваша проблема, - она и "
                "есть виновник (см. вкладку выше в отчёте).")
    if имя == "conhost.exe":
        return "Служебный узел консоли: окно принадлежит одной из вкладок выше."
    if not имя or имя == "завершён":
        return "Процесс уже завершён - окно висит впустую, его можно закрыть."
    return "Окно консоли чужой программы: Арсенал к нему отношения не имеет."


def собрать_отчёт():
    строки = []
    добавить = строки.append
    добавить("=" * 78)
    добавить("ЧЬЯ КОНСОЛЬ - отчёт о чёрных окнах командной строки")
    добавить("Время: " + time.strftime("%d.%m.%Y %H:%M:%S"))
    добавить("Арсенал (этот процесс): PID " + str(os.getpid()) +
             ", запущен как " + os.path.basename(sys.executable or "?"))
    hwnd_своя, заголовок_своя = _своя_консоль()
    добавить("Своя консоль Арсенала: " +
             ("есть, заголовок «" + заголовок_своя + "»" if hwnd_своя
              else "нет (запущен pythonw.exe - правильно)"))
    добавить("=" * 78)
    добавить("")

    консоли = []
    for hwnd, заголовок, класс, pid in _окна():
        сведения = _процесс(pid)
        if (класс in КЛАССЫ_КОНСОЛИ or сведения["имя"] in ПРОЦЕССЫ_КОНСОЛИ
                or "console" in класс or "terminal" in класс):
            сведения["hwnd"] = hwnd
            сведения["заголовок"] = заголовок or "(без названия)"
            сведения["класс"] = класс
            консоли.append(сведения)

    if not консоли:
        добавить("Окон консоли не найдено вообще.")
    for номер, сведения in enumerate(консоли, 1):
        добавить("--- окно {} ---".format(номер))
        добавить("  заголовок : " + сведения["заголовок"])
        добавить("  класс окна: " + сведения["класс"])
        добавить("  процесс   : {} (PID {})".format(сведения["имя"],
                                                    сведения["pid"]))
        добавить("  родитель  : {} (PID {})".format(сведения["родитель"],
                                                    сведения["родитель_pid"]))
        добавить("  запущен   : " + (сведения["запущен"] or "?"))
        команда = сведения["команда"] or "(недоступна)"
        добавить("  команда   : " + команда[:400])
        добавить("  вывод     : " + _вывод(сведения))
        добавить("")
    return строки, консоли


def закрыть_остатки(консоли):
    """
    Закрывает ТОЛЬКО окна-остатки: cmd.exe, внутри которого ничего не
    работает (родитель завершён или это проводник) и нет живого дела.

    Окно, из которого скрипт сейчас запущен, и окна с работающими .bat не
    трогаем: это может быть нужная человеку работа.
    """
    if ctypes is None:
        return 0
    своя, _ = _своя_консоль()
    закрыто = 0
    for сведения in консоли:
        if сведения["имя"] != "cmd.exe" or сведения["hwnd"] == своя:
            continue
        if сведения["родитель"] not in ("завершён", "explorer.exe", "?"):
            continue
        try:
            # WM_CLOSE = 0x0010: вежливое закрытие, как крестиком.
            ctypes.windll.user32.PostMessageW(сведения["hwnd"], 0x0010, 0, 0)
            закрыто += 1
        except Exception:
            pass
    return закрыто


def main():
    if not sys.platform.startswith("win"):
        return _не_windows()
    строки, консоли = собрать_отчёт()
    текст = "\n".join(строки)
    print(текст)
    try:
        папка = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
                             "Arsenal")
        os.makedirs(папка, exist_ok=True)
        путь = os.path.join(папка, "консоли.txt")
        with open(путь, "w", encoding="utf-8") as поток:
            поток.write(текст + "\n")
        print("\nОтчёт сохранён: " + путь)
    except Exception as сбой:
        print("\nОтчёт не сохранился: {}".format(сбой))

    if "--закрыть" in sys.argv:
        print()
        ответ = input("Закрыть окна-остатки (только пустые cmd)? [д/н] ").strip().lower()
        if ответ in ("д", "да", "y", "yes"):
            print("Закрыто окон: {}".format(закрыть_остатки(консоли)))
        else:
            print("Ничего не закрываю.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
