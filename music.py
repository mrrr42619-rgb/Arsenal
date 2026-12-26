# -*- coding: utf-8 -*-
"""
============================================================
 ЯНДЕКС МУЗЫКА - выбор приложения и управление им
============================================================

У вас установлены сразу две Яндекс Музыки:
  «Солнышко» - доработанный клиент (тот, что со значком солнца);
  «Стандарт» - обычное приложение Яндекса.

Обе называются почти одинаково, поэтому раньше ассистент управлял
той, которую находил первой, - и это не всегда была нужная.

Теперь в окне управления есть переключатель: вы выбираете, какой
из двух программ слушаться, и команды «следующий трек», «пауза»
и прочие уходят именно туда.

Как различаются программы:
  1. Если вы уже выбирали их раньше, запоминается путь к файлу
     программы - по нему и узнаём в следующий раз.
  2. Если путь ещё не сохранён, смотрим на приметы в названии/папке:
     например, PulseSync, Mod или Luna.
  3. Неоднозначный экземпляр не назначается случайно. Его можно
     закрепить кнопкой «Это и есть выбранная» в окне управления.

Проверить можно из консоли:
    python music.py              - что нашлось и чем управляем
    python music.py пауза        - проверить команду
    python music.py поменять     - поменять программы местами
"""

import os
import subprocess
import sys
import threading
import time

# Версия модуля. Печатается в журнал при запуске Арсенала - по ней сразу
# видно, обновился ли файл. Если версии main.py и music.py не совпадают,
# в журнале появится предупреждение.
ВЕРСИЯ = "2026-11-24-6"

IS_WINDOWS = os.name == "nt"

# Запуск без мелькающего окна консоли (как в остальных модулях Арсенала).
NO_WINDOW = 0x08000000 if IS_WINDOWS else 0
CREATE_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0

try:
    import ctypes
    from ctypes import wintypes
except Exception:
    ctypes = None
    wintypes = None

try:
    import psutil
except Exception:
    psutil = None

try:
    import config
except Exception:
    config = None


# ==================== НАСТРОЙКИ ====================

# Как называются варианты в окне управления.
APP_TITLES = {
    "sun": "Солнышко",
    "standard": "Стандарт",
}

# Процессы Windows, которые лишь ПОКАЗЫВАЮТ окно чужого приложения.
# Магазинные программы (в том числе Яндекс Музыка из Store) рисуют своё
# окно через ApplicationFrameHost.exe. Из-за этого Арсенал однажды принял
# его за «Стандарт» и запомнил путь C:\Windows\System32\
# applicationframehost.exe - а запуск системного файла, конечно, ничего
# не открывает. Теперь такие процессы исключены навсегда.
SYSTEM_HOSTS = (
    "applicationframehost.exe", "explorer.exe", "dllhost.exe",
    "runtimebroker.exe", "searchhost.exe", "shellexperiencehost.exe",
    "startmenuexperiencehost.exe", "textinputhost.exe", "svchost.exe",
    "systemsettings.exe", "backgroundtaskhost.exe", "wudfhost.exe",
    "lockapp.exe", "sihost.exe", "taskhostw.exe", "csrss.exe",
    "winlogon.exe", "services.exe", "lsass.exe", "conhost.exe",
)


# Не только точные имена: у Windows есть процессы с длинными именами
# вида WindowsInternal.ComposableShell.Experiences.TextInput.InputApp.exe.
# Их проще ловить по характерным кускам имени.
SYSTEM_HOST_PARTS = (
    "applicationframehost", "windowsinternal", "composableshell",
    "textinput", "inputapp", "searchhost", "startmenu",
    "shellexperience", "runtimebroker", "dllhost", "explorer.exe",
    "taskhost", "backgroundtaskhost", "svchost", "csrss", "winlogon",
    "conhost", "dwm.exe", "sihost", "lockapp", "systemsettings",
)


def is_system_host(путь_или_имя):
    """
    Это служебный процесс Windows, а не сама программа?

    Проверяем три вещи: известные имена (explorer, ApplicationFrameHost),
    характерные куски имён (Windowstinput, ComposableShell) и главное -
    расположение файла. Настоящая Яндекс Музыка НИКОГДА не лежит в
    папке Windows: там только системные программы и «рамки» для окон
    магазинных приложений.
    """
    низ = str(путь_или_имя or "").lower().replace("/", "\\").strip()
    if not низ:
        return False
    имя = низ.rsplit("\\", 1)[-1]
    if имя in SYSTEM_HOSTS or низ in SYSTEM_HOSTS:
        return True
    if any(кусок in имя for кусок in SYSTEM_HOST_PARTS):
        return True
    # всё, что внутри папки Windows, - не Яндекс Музыка
    корень = os.environ.get("SystemRoot", r"c:\windows").lower()
    return низ.startswith(корень + "\\") or низ.startswith("c:\\windows\\")


# По этим словам узнаём Яндекс Музыку среди прочих программ.
MUSIC_MARKERS = (
    "яндекс музык", "яндекс.музык", "yandexmusic", "yandex music",
    "yandex.music", "pulsesync", "музыка.exe",
)

# Приметы доработанных клиентов - у них обычно своя папка.
SUN_MARKERS = (
    "pulsesync", "pulse sync", "modclient", "yandexmusicmod",
    "musicmod", "luna", "sunshine", "solnce", "солнышко", "солнце",
    "beta", "patched", "mod",
)

# Приметы обычного приложения: ставится в стандартную папку.
STANDARD_MARKERS = (
    "\\programs\\yandexmusic",
    "\\yandexmusic\\яндекс музыка.exe",
    "\\windowsapps\\",
    "yandex.music",
    "y.music",
)

# Версия из Microsoft Store. Её нельзя запустить по пути - Windows не
# даёт открывать файлы внутри WindowsApps. Запускается только по
# идентификатору приложения (Application User Model ID).
STORE_MARKERS = ("\\windowsapps\\", "y.music.exe", "yandex.music.exe")

# Как называется приложение Яндекс Музыки в магазине, пока путь неизвестен.
# A025C540.Yandex.Music - так пакет называется у большинства пользователей;
# YandexMusic... - у новых сборок. Ищем по обоим вариантам.
STORE_FAMILIES = ("A025C540.Yandex.Music", "YandexMusic")

# Внутри магазинного пакета два файла: Y.Music.exe - это лаунчер (он
# показывает плашку загрузки и передаёт управление приложению), а само
# приложение - в подпапке. Поэтому путь к Y.Music.exe нам мало: нужен
# идентификатор приложения, его знает Windows.
STORE_LAUNCHERS = ("y.music.exe", "yandex.music.exe", "яндекс музыка.exe")


def _пакет_магазина(путь):
    """Имя папки пакета из пути вида ...\\WindowsApps\\A025C540.Yandex.Music_1.0_x64__vfvw9svesycw6\\..."""
    путь = путь or ""
    метка = "\\windowsapps\\"
    низ = путь.lower()
    место = низ.find(метка)
    if место < 0:
        return ""
    хвост = путь[место + len(метка):]
    return хвост.split("\\")[0] if хвост else ""

WM_APPCOMMAND = 0x319
APPCOMMANDS = {
    "play_pause": 14, "play": 46, "pause": 47,
    "next": 11, "prev": 12, "stop": 13,
    "vol_up": 10, "vol_down": 9, "mute": 8,
}


def _cfg_get(key, default=""):
    try:
        if config is not None:
            value = config.get(key)
            if value is not None:
                return value
    except Exception:
        pass
    return default


def _cfg_set(key, value):
    # В config.py функция называется set_value (set там нет).
    try:
        if config is not None:
            config.set_value(key, value)
            return True
    except Exception:
        pass
    return False


def chosen_app():
    """Какой программой управляем сейчас: "sun" или "standard"."""
    value = str(_cfg_get("music_app", "standard")).lower().strip()
    return value if value in APP_TITLES else "standard"


def set_app(kind):
    """Выбрать программу: "sun" (Солнышко) или "standard" (Стандарт)."""
    kind = str(kind).lower().strip()
    if kind not in APP_TITLES:
        return False
    return _cfg_set("music_app", kind)


# ==================== ПОИСК ПРОГРАММ ====================

def _window_title(hwnd):
    try:
        user32 = ctypes.windll.user32
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value or ""
    except Exception:
        return ""


# Заголовки окон проводника. На вашей машине Арсенал принял за музыку
# окно «YandexMusic — проводник» - это просто открытая ПАПКА с файлами
# Яндекс Музыки, а не сама программа.
EXPLORER_TITLES = ("проводник", "file explorer", "explorer", "этот компьютер",
                   "this pc", "корзина", "recycle bin")


def _window_is_explorer(title):
    """Окно принадлежит проводнику (открыта папка), а не программе?"""
    низ = str(title or "").lower()
    return any(слово in низ for слово in EXPLORER_TITLES)


def _looks_like_music(name, exe, title=""):
    # служебные процессы Windows музыкой не считаем, даже если в заголовке
    # их окна написано «Яндекс Музыка»
    if is_system_host(exe) or is_system_host(name):
        return False
    # окно проводника с папкой «YandexMusic» - это не плеер
    if exe and "explorer.exe" in str(exe).lower():
        return False
    if _window_is_explorer(title):
        return False
    haystack = f"{name} {exe} {title}".lower()
    return any(mark in haystack for mark in MUSIC_MARKERS)


def _music_processes():
    """Все запущенные процессы Яндекс Музыки: {pid: (имя, путь)}."""
    found = {}
    if psutil is None:
        return found
    try:
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                name = (proc.info.get("name") or "").lower()
                exe = (proc.info.get("exe") or "").lower()
                if _looks_like_music(name, exe):
                    found[proc.info["pid"]] = (name, exe)
            except Exception:
                continue
    except Exception:
        pass
    return found


def _all_windows():
    """Все видимые окна с заголовками: список (hwnd, pid, заголовок)."""
    result = []
    if not IS_WINDOWS or ctypes is None or wintypes is None:
        return result
    user32 = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            title = _window_title(hwnd)
            if not title:
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            result.append((hwnd, pid.value, title))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(collect, 0)
    except Exception:
        pass
    return result


def _proc_info(pid):
    """Имя и путь процесса по PID."""
    if psutil is None:
        return "", ""
    try:
        proc = psutil.Process(pid)
        return (proc.name() or "").lower(), (proc.exe() or "").lower()
    except Exception:
        return "", ""


def _family_root(pid, processes):
    """
    Главный процесс программы. Музыкальные клиенты, как и браузеры,
    работают несколькими процессами, а окно принадлежит главному.
    """
    if psutil is None:
        return pid
    try:
        proc = psutil.Process(pid)
        for _ in range(8):
            parent = proc.parent()
            if parent is None:
                break
            if processes and parent.pid not in processes:
                break
            if not processes:
                имя, путь = (parent.name() or "").lower(), ""
                try:
                    путь = (parent.exe() or "").lower()
                except Exception:
                    путь = ""
                if not _looks_like_music(имя, путь):
                    break
            proc = parent
        return proc.pid
    except Exception:
        return pid


# Сколько секунд подряд разрешено отдавать одинаковый ответ об
# обнаруженных клиентах. Окно настроек обновляет статус после каждого
# нажатия, а обход процессов и окон - самая дорогая часть здесь.
DETECT_TTL = 1.5
_detect_cache = {"key": None, "when": 0.0, "apps": []}
_detect_lock = threading.Lock()


def detect_apps(use_cache=False):
    """
    Находит запущенные Яндекс Музыки (с коротким кэшем: use_cache=True).

    Ищем двумя путями, потому что программы бывают очень разные:
      1) по процессу - обычное приложение и доработанные клиенты;
      2) по заголовку окна - так находится и вариант, открытый
         как приложение в браузере (значок с нотой), у которого
         процесс называется совсем иначе.

    Возвращает список словарей: kind (sun/standard), exe, name, pid,
    hwnd, title. Программы без окна тоже попадают в список - командой
    их всё равно можно управлять.
    """
    if use_cache:
        with _detect_lock:
            apps = _detect_cache["apps"]
            key = _detect_cache["key"]
        if key is not None and (time.time() - key) < DETECT_TTL:
            return [dict(app) for app in apps]
    apps = _detect_apps_live()
    with _detect_lock:
        _detect_cache["key"] = time.time()
        _detect_cache["apps"] = [dict(app) for app in apps]
    return apps


def forget_detect_cache():
    """Забывает кэш обнаружения (после запуска или привязки клиента)."""
    with _detect_lock:
        _detect_cache["key"] = None
        _detect_cache["apps"] = []


def _detect_apps_live():
    processes = _music_processes()
    окна = _all_windows()

    кандидаты = {}          # корневой pid -> данные о программе

    def добавить(pid, name, exe, hwnd=None, title=""):
        корень = _family_root(pid, processes)
        if корень != pid:
            имя_к, путь_к = _proc_info(корень)
            # Корень может оказаться служебным процессом Windows
            # (explorer, ApplicationFrameHost). Его имя и путь ничего не
            # говорят о программе - оставляем исходные данные, иначе в
            # настройках снова окажется путь к explorer.exe.
            if not (is_system_host(имя_к) or is_system_host(путь_к)):
                name, exe = имя_к or name, путь_к or exe
        if is_system_host(exe) or is_system_host(name):
            # Окно магазинного приложения показывает служебный процесс.
            # Держим такую запись только ради окна: путь и имя пустые,
            # чтобы они никуда не записались.
            место = кандидаты.setdefault(корень, {
                "exe": "", "name": "", "pid": корень,
                "hwnd": None, "title": "", "web": False, "host": True})
            if hwnd and место["hwnd"] is None:
                место["hwnd"], место["title"] = hwnd, title
            return
        место = кандидаты.setdefault(корень, {
            "exe": exe, "name": name, "pid": корень,
            "hwnd": None, "title": "", "web": False})
        if exe and not место["exe"]:
            место["exe"] = exe
        if name and not место["name"]:
            место["name"] = name
        if hwnd and место["hwnd"] is None:
            место["hwnd"], место["title"] = hwnd, title

    # 1) процессы, похожие на Яндекс Музыку
    for pid, (name, exe) in processes.items():
        добавить(pid, name, exe)

    # 2) окна с подходящим заголовком - даже если процесс чужой
    for hwnd, pid, title in окна:
        name, exe = _proc_info(pid)
        свой_процесс = _looks_like_music(name, exe)
        подходит_окно = _looks_like_music("", "", title)
        if not (свой_процесс or подходит_окно):
            continue
        добавить(pid, name, exe, hwnd, title)
        if подходит_окно and not свой_процесс:
            корень = _family_root(pid, processes)
            if корень in кандидаты:
                # приложение открыто внутри браузера - это обычная версия
                кандидаты[корень]["web"] = True
                кандидаты[корень]["title"] = title
                кандидаты[корень]["hwnd"] = hwnd

    found = list(кандидаты.values())
    _assign_kinds(found)
    return found


def _looks_like_sun(haystack):
    """Похож ли путь на доработанный клиент («Солнышко»)."""
    haystack = (haystack or "").lower()
    return any(mark in haystack for mark in SUN_MARKERS)


def _looks_like_standard(haystack):
    """Похож ли путь на обычное приложение Яндекс Музыки («Стандарт»)."""
    haystack = (haystack or "").lower()
    if _looks_like_sun(haystack):
        return False
    return any(mark in haystack for mark in STANDARD_MARKERS)


def _assign_kinds(apps):
    """Классифицирует оба клиента, не угадывая по сортировке путей.

    Приоритет: сохранённое назначение пользователя, затем признаки продукта.
    Нераспознанный экземпляр остаётся неизвестным, а не получает метку
    случайно по сортировке путей.
    """
    saved_sun = str(_cfg_get("music_exe_sun", "")).lower().strip()
    saved_std = str(_cfg_get("music_exe_standard", "")).lower().strip()
    for app in apps:
        app["kind"] = ""

    # Сохранённые назначения и явное «Это и есть выбранная» — источник
    # истины: переустановленная/переименованная сборка может иметь путь,
    # не совпадающий с её типичными признаками.
    for app in apps:
        exe = str(app.get("exe") or "").lower().strip()
        if not exe:
            continue
        if exe == saved_sun and exe != saved_std:
            app["kind"] = "sun"
        elif exe == saved_std and exe != saved_sun:
            app["kind"] = "standard"

    # Затем используем определённые признаки приложения.
    for app in apps:
        if app["kind"]:
            continue
        haystack = f"{app.get('exe', '')} {app.get('name', '')}".lower()
        if app.get("web"):
            app["kind"] = "standard"
        elif _looks_like_sun(haystack):
            app["kind"] = "sun"
        elif _looks_like_standard(haystack):
            app["kind"] = "standard"

    # Если достоверно определён один из ровно двух найденных клиентов,
    # второй можно отнести к оставшейся роли. Иначе не делаем алфавитную догадку.
    if len(apps) == 2:
        assigned = {app["kind"] for app in apps if app["kind"] in APP_TITLES}
        unknown = [app for app in apps if not app["kind"]]
        if len(assigned) == 1 and len(unknown) == 1:
            unknown[0]["kind"] = "standard" if "sun" in assigned else "sun"

    # Запоминаем только определённые экземпляры. Не закрепляем догадки.
    for app in apps:
        exe = str(app.get("exe") or "").lower().strip()
        kind = app.get("kind")
        if not exe or kind not in APP_TITLES:
            continue
        key = "music_exe_sun" if kind == "sun" else "music_exe_standard"
        if str(_cfg_get(key, "")).lower().strip() != exe:
            _cfg_set(key, exe)

    return apps


def swap_apps():
    """
    Меняет программы местами: то, что считалось «Солнышком», станет
    «Стандартом» и наоборот. Нужно, если угадали неправильно.
    """
    sun = _cfg_get("music_exe_sun", "")
    standard = _cfg_get("music_exe_standard", "")
    _cfg_set("music_exe_sun", standard)
    _cfg_set("music_exe_standard", sun)
    return True


def assign_running(kind=None, app=None):
    """
    «Это и есть выбранная программа».

    Берёт запущенную сейчас Яндекс Музыку и namертво закрепляет её за
    выбранным названием («Солнышко» или «Стандарт»).

    Нужно вот зачем: доработанный клиент часто ставится прямо поверх
    обычного приложения, в ту же папку и под тем же именем файла. Тогда
    по пути их не различить, и Арсенал может решить, что открыт
    «Стандарт», хотя на экране «Солнышко». Эта кнопка расставляет всё
    по местам за одно нажатие.

    Возвращает (получилось, сообщение).
    """
    global _последняя_причина
    kind = kind or chosen_app()
    if kind not in APP_TITLES:
        return False, "Непонятно, какую программу закреплять."

    запущенные = detect_apps()
    if not запущенные:
        return False, ("Сейчас не вижу ни одной Яндекс Музыки. "
                       "Откройте нужную программу и нажмите ещё раз.")

    if app is None:
        if len(запущенные) == 1:
            app = запущенные[0]
        else:
            # открыты обе - берём ту, что сейчас перед глазами
            app = _foreground_app(запущенные)
            if app is None:
                return False, ("Открыты обе программы. Щёлкните по нужной "
                               "мышкой, чтобы она была впереди, и нажмите "
                               "ещё раз.")

    путь = (app.get("exe") or "").lower()
    if not путь:
        return False, "У этой программы не удалось узнать путь к файлу."
    if is_system_host(путь):
        # Окно магазинного приложения показывает служебный процесс Windows.
        # Запоминать его путь нельзя - запуск такого файла ничего не даёт.
        return False, (
            f"Это служебный процесс Windows ({os.path.basename(путь)}), "
            f"а не сама программа. Окно магазинной Яндекс Музыки "
            f"показывает именно он. Путь запоминать бесполезно - "
            f"нажмите «Проверить режим музыки», Арсенал сам найдёт "
            f"идентификатор приложения.")

    другой = "standard" if kind == "sun" else "sun"
    ключ = "music_exe_sun" if kind == "sun" else "music_exe_standard"
    ключ_другого = "music_exe_standard" if kind == "sun" else "music_exe_sun"

    # если этот же путь был записан за другой программой - освобождаем
    if str(_cfg_get(ключ_другого, "")).lower() == путь:
        _cfg_set(ключ_другого, "")

    _cfg_set(ключ, путь)
    forget_detect_cache()
    _последняя_причина = ""
    имя = os.path.basename(app.get("exe") or app.get("name") or "программа")
    return True, (f"Запомнил: {имя} - это «{APP_TITLES[kind]}». "
                  f"Вторая программа останется «{APP_TITLES[другой]}».")


def _foreground_app(apps):
    """Какая из найденных программ сейчас впереди на экране."""
    переднее = _foreground()
    if not переднее:
        return None
    for app in apps:
        if app.get("hwnd") == переднее:
            return app
        for hwnd, _видимое, _заголовок in _windows_of(app["pid"]):
            if hwnd == переднее:
                return app
    return None


def find_app(kind=None):
    """Находит выбранную программу. Возвращает словарь или None."""
    kind = kind or chosen_app()
    for app in detect_apps():
        if app["kind"] == kind:
            return app
    return None


def describe():
    """Понятная строка о том, что найдено - для окна и проверки."""
    apps = detect_apps()
    if not apps:
        return "Яндекс Музыка не запущена."
    выбран = chosen_app()
    куда = APP_TITLES[выбран]
    части = []
    for kind in ("sun", "standard"):
        свои = [a for a in apps if a["kind"] == kind]
        if свои:
            имя = os.path.basename(свои[0]["exe"] or свои[0]["name"])
            если_веб = " (в браузере)" if свои[0].get("web") else ""
            части.append(f"{APP_TITLES[kind]}: {имя}{если_веб}")
        else:
            части.append(f"{APP_TITLES[kind]}: не запущено")
    # Если у найденных программ нет пути (окно показывает служебный
    # процесс Windows), пишем это прямо, а не «Выбран: explorer.exe».
    неопознанные = [a for a in apps if not str(a.get("exe") or "").strip()]
    if неопознанные:
        части.append("запущена Яндекс Музыка, но Windows не отдаёт её "
                     "путь (у магазинных приложений так бывает)")

    итог = f"Управляю: {куда}. " + ", ".join(части)
    if not any(a["kind"] == выбран for a in apps):
        итог += (f" ВНИМАНИЕ: «{куда}» не найдена, команды никуда не уйдут. "
                 f"Если нужная программа открыта прямо сейчас - нажмите "
                 f"«Это и есть выбранная».")
    return итог


# ==================== УПРАВЛЕНИЕ ====================

# Медиа-клавиши клавиатуры - запасной способ, когда окно не отвечает
# на обычное сообщение. Нужен для программ, которые ведут себя как
# браузер: они слушают именно клавиши.
MEDIA_KEYS = {
    "play_pause": 0xB3, "play": 0xB3, "pause": 0xB3,
    "next": 0xB0, "prev": 0xB1, "stop": 0xB2,
    "vol_up": 0xAF, "vol_down": 0xAE, "mute": 0xAD,
}

_последняя_причина = ""
_последний_отчёт = ""


def last_reason():
    """Почему команда не сработала - человеческими словами."""
    return _последняя_причина


def last_report():
    """Куда и каким способом ушла последняя команда."""
    return _последний_отчёт


def anything_running():
    """Найдена ли вообще хоть одна Яндекс Музыка."""
    try:
        return bool(detect_apps())
    except Exception:
        return False


def _send(hwnd, action):
    """Сообщение медиа-команды прямо в окно (работает и у свёрнутого)."""
    command = APPCOMMANDS.get(action)
    if command is None or not hwnd:
        return False
    try:
        lparam = (command & 0xFFFF) << 16
        ctypes.windll.user32.PostMessageW(hwnd, WM_APPCOMMAND, hwnd, lparam)
        return True
    except Exception:
        return False


def _tree_pids(pid):
    """PID программы вместе со всеми её дочерними процессами."""
    собрано = {pid}
    if psutil is None:
        return собрано
    try:
        for ребёнок in psutil.Process(pid).children(recursive=True):
            собрано.add(ребёнок.pid)
    except Exception:
        pass
    return собрано


def _windows_of(pid):
    """
    ВСЕ окна верхнего уровня этой программы - и видимые, и скрытые,
    и без заголовка. Нужный обработчик медиа-команд иногда висит
    на служебном окне, а не на том, которое мы видим.
    """
    окна = []
    if not IS_WINDOWS or ctypes is None or wintypes is None:
        return окна
    родня = _tree_pids(pid)
    user32 = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def собрать(hwnd, _):
        try:
            свой = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(свой))
            if свой.value in родня:
                видимое = bool(user32.IsWindowVisible(hwnd))
                окна.append((hwnd, видимое, _window_title(hwnd)))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(собрать, 0)
    except Exception:
        pass
    # сначала видимые окна с заголовком - они самые вероятные
    окна.sort(key=lambda п: (not п[1], not bool(п[2])))
    return окна


def _foreground():
    try:
        return ctypes.windll.user32.GetForegroundWindow()
    except Exception:
        return None


def _raise_window(hwnd):
    """Выводит окно вперёд (Windows не отдаёт фокус чужому окну просто так)."""
    try:
        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)        # SW_RESTORE
        мой = ctypes.windll.kernel32.GetCurrentThreadId()
        чужой = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(),
                                                None)
        if мой != чужой:
            user32.AttachThreadInput(мой, чужой, True)
            user32.SetForegroundWindow(hwnd)
            user32.AttachThreadInput(мой, чужой, False)
        else:
            user32.SetForegroundWindow(hwnd)
        time.sleep(0.25)
        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


def _press_media_key(action):
    """Нажимает медиа-клавишу клавиатуры."""
    код = MEDIA_KEYS.get(action)
    if код is None or not IS_WINDOWS or ctypes is None:
        return False
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(код, 0, 0, 0)
        user32.keybd_event(код, 0, 2, 0)
        return True
    except Exception:
        return False


def _focus_and_key(hwnd, action):
    """
    Запасной способ: на мгновение переводим окно вперёд, нажимаем
    медиа-клавишу и возвращаем фокус туда, где он был. Так слушаются
    даже программы, которые игнорируют обычные сообщения.
    """
    было = _foreground()
    if not _raise_window(hwnd):
        return False
    ок = _press_media_key(action)
    time.sleep(0.15)
    if было and было != hwnd:
        try:
            _raise_window(было)
        except Exception:
            pass
    return ок


def _audio_state(pid, длительность=0.45):
    """
    Играет ли сейчас эта программа: True / False / None (неизвестно).

    Раньше смотрели «состояние сессии» в микшере Windows - и ошибались:
    у приложений на движке браузера сессия числится активной даже на
    паузе. Поэтому Арсенал говорил «музыка и так играет», хотя она
    стояла. Теперь слушаем САМ ЗВУК: измеритель уровня показывает, идёт
    ли из программы сигнал прямо сейчас.
    """
    if not IS_WINDOWS:
        return None
    try:
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    except Exception:
        return None

    родня = _tree_pids(pid)
    измерители = []
    try:
        for сессия in AudioUtilities.GetAllSessions():
            процесс = getattr(сессия, "Process", None)
            if процесс is None:
                continue
            try:
                if процесс.pid not in родня:
                    continue
            except Exception:
                continue
            try:
                измерители.append(
                    сессия._ctl.QueryInterface(IAudioMeterInformation))
            except Exception:
                continue
    except Exception:
        return None

    if not измерители:
        return None                      # программа звук не открывала

    # Несколько замеров подряд: в музыке бывают тихие доли секунды.
    шагов = max(3, int(длительность / 0.05))
    for _ in range(шагов):
        for измеритель in измерители:
            try:
                if измеритель.GetPeakValue() > 0.0008:
                    return True
            except Exception:
                continue
        time.sleep(0.05)
    return False


def is_playing(kind=None):
    """Играет ли сейчас выбранная программа (True/False/None)."""
    app = find_app(kind)
    if app is None:
        return None
    return _audio_state(app["pid"])


def _best_window(app):
    """
    Одно-единственное окно, куда отправлять команду.

    Раньше команда уходила сразу во все окна программы - и «пауза»
    срабатывала дважды, то есть не срабатывала вовсе. Теперь окно
    выбирается одно: сначала главное видимое с заголовком.
    """
    окна = _windows_of(app["pid"])
    if app.get("hwnd"):
        for hwnd, видимое, заголовок in окна:
            if hwnd == app["hwnd"]:
                return hwnd, видимое, заголовок
        return app["hwnd"], True, app.get("title", "")
    for hwnd, видимое, заголовок in окна:
        if видимое and заголовок:
            return hwnd, видимое, заголовок
    for hwnd, видимое, заголовок in окна:
        if видимое:
            return hwnd, видимое, заголовок
    return окна[0] if окна else (None, False, "")


def _real_action(action, app):
    """
    Превращает «пауза»/«плей» в команду, которую программа понимает.

    Приложения на движке браузера знают только переключатель
    «играть/пауза» с кодом 14. Отдельные коды «пауза» (47) и
    «играть» (46) они пропускают мимо - и тогда Windows отдаёт
    команду другой программе, которая сейчас играет.
    """
    if action in ("pause", "play", "play_pause"):
        return "play_pause", ""
    return action, ""


def control(action, kind=None, hard=None):
    """
    Шлёт команду выбранной Яндекс Музыке.

    action: play_pause, play, pause, next, prev, stop, vol_up, vol_down, mute.

    Порядок попыток:
      1) сообщение во все окна этой программы - тихо и без фокуса,
         работает даже у свёрнутой;
      2) если программа упрямая (настройка «жёсткий режим») - окно
         на миг выводится вперёд и нажимается медиа-клавиша, после
         чего фокус возвращается обратно.
    """
    global _последняя_причина, _последний_отчёт
    _последняя_причина = ""
    _последний_отчёт = ""
    if action not in APPCOMMANDS:
        _последняя_причина = f"Команда «{action}» мне неизвестна."
        return False
    if not IS_WINDOWS:
        _последняя_причина = "Управление музыкой работает только на Windows."
        return False

    нужный = kind or chosen_app()
    все = detect_apps()
    app = None
    for найденный in все:
        if найденный["kind"] == нужный:
            app = найденный
            break

    if app is None:
        # ВАЖНО: в чужую программу команду не отправляем, даже если она
        # рядом и откликнулась бы. Иначе переключатель был бы бесполезен.
        if все:
            _последняя_причина = (
                f"Программа «{APP_TITLES[нужный]}» не запущена. "
                f"Сейчас найдена только «{APP_TITLES[все[0]['kind']]}». "
                f"Если это она и есть - нажмите «Поменять местами».")
        else:
            _последняя_причина = "Яндекс Музыка не запущена."
        return False

    if hard is None:
        hard = bool(_cfg_get(f"music_hard_{нужный}", False))

    hwnd, видимое, заголовок = _best_window(app)
    if hwnd is None:
        _последняя_причина = (f"«{APP_TITLES[нужный]}» найдена, но у неё нет "
                              f"окна, которое принимает команды.")
        return False

    окно_словами = f"окно {hwnd} «{заголовок or 'без заголовка'}»"

    # ---------- «пауза» и «продолжи» ----------
    # Просто нажимаем кнопку «играть/пауза» в окне программы - ровно то
    # же самое, что нажать её мышкой. Никаких догадок о том, играет
    # музыка или нет: раньше Арсенал пытался это определить и ошибался,
    # отвечая «музыка и так играет», когда она стояла на паузе.
    if action in ("pause", "play", "play_pause"):
        if not hard and _send(hwnd, "play_pause"):
            _последний_отчёт = (f"«{APP_TITLES[нужный]}»: нажал "
                                f"«играть/пауза» -> {окно_словами}.")
            return True
        if видимое and _focus_and_key(hwnd, "play_pause"):
            _последний_отчёт = (f"«{APP_TITLES[нужный]}»: нажал "
                                f"«играть/пауза» медиа-клавишей "
                                f"(жёсткий режим).")
            return True
        if _send(hwnd, "play_pause"):
            _последний_отчёт = (f"«{APP_TITLES[нужный]}»: нажал "
                                f"«играть/пауза» -> {окно_словами}.")
            return True
        _последняя_причина = (f"«{APP_TITLES[нужный]}» найдена, но её окно "
                              f"не приняло нажатие.")
        return False

    # ---------- остальные команды ----------
    настоящее, пояснение = _real_action(action, app)
    if not настоящее:
        _последний_отчёт = f"«{APP_TITLES[нужный]}»: {пояснение}, ничего не делаю."
        return True
    хвост = f" ({пояснение})" if пояснение else ""

    # 1) тихий способ - одно сообщение в одно окно программы
    if not hard and _send(hwnd, настоящее):
        _последний_отчёт = (f"«{APP_TITLES[нужный]}»: «{action}» -> "
                            f"{окно_словами}{хвост}.")
        return True

    # 2) жёсткий способ - окно вперёд и медиа-клавиша
    if видимое and _focus_and_key(hwnd, настоящее):
        _последний_отчёт = (f"«{APP_TITLES[нужный]}»: «{action}» подана "
                            f"медиа-клавишей (жёсткий режим){хвост}.")
        return True

    if _send(hwnd, настоящее):
        _последний_отчёт = (f"«{APP_TITLES[нужный]}»: «{action}» отправлена "
                            f"в {окно_словами}{хвост}.")
        return True

    _последняя_причина = (f"«{APP_TITLES[нужный]}» найдена, но её окно "
                          f"не приняло команду.")
    return False


# ==================== ЗАПУСК НУЖНОЙ ПРОГРАММЫ ====================

# Где обычно лежит обычное приложение Яндекс Музыки.
STANDARD_PLACES = (
    ("LOCALAPPDATA", "Programs\\YandexMusic\\Яндекс Музыка.exe"),
    ("LOCALAPPDATA", "Programs\\YandexMusic\\Yandex Music.exe"),
    ("LOCALAPPDATA", "YandexMusic\\Яндекс Музыка.exe"),
    ("ProgramFiles", "Yandex\\YandexMusic\\Яндекс Музыка.exe"),
    ("ProgramFiles(x86)", "Yandex\\YandexMusic\\Яндекс Музыка.exe"),
)


def _путь_из_индексатора():
    """
    Что за Яндекс Музыка установлена на самом деле.

    Индексатор уже обошёл компьютер (меню «Пуск», ярлыки, папки программ),
    поэтому берём путь оттуда, а не гадаем по стандартным папкам.
    Поиска по диску здесь нет - только готовый список, иначе команда
    «открой музыку» снова начала бы думать.
    """
    try:
        import indexer
    except Exception:
        return ""
    try:
        entry, _score = indexer.resolve_app("яндекс музыка", threshold=78)
    except Exception:
        return ""
    if not entry:
        return ""
    цель = str(entry.get("target") or "")
    if not цель:
        return ""
    if os.path.isfile(цель):
        return цель
    return ""


# Где обычно лежит доработанный клиент («Солнышко»). Точный путь всё
# равно уточняется кнопкой «Привязать открытую сейчас программу».
SUN_PLACES = (
    ("LOCALAPPDATA", "Programs\\PulseSync\\PulseSync.exe"),
    ("LOCALAPPDATA", "Programs\\YandexMusicModClient\\Яндекс Музыка.exe"),
    ("ProgramFiles", "PulseSync\\PulseSync.exe"),
)


def app_path(kind=None):
    """Путь к файлу программы: запомненный, обычные места, потом индекс."""
    kind = kind or chosen_app()
    запомненный = str(_cfg_get(
        "music_exe_sun" if kind == "sun" else "music_exe_standard", ""))
    if запомненный and os.path.isfile(запомненный):
        return запомненный
    if kind == "standard":
        for переменная, хвост in STANDARD_PLACES:
            корень = os.environ.get(переменная, "")
            if not корень:
                continue
            путь = os.path.join(корень, хвост)
            if os.path.isfile(путь):
                return путь
    elif kind == "sun":
        for переменная, хвост in SUN_PLACES:
            корень = os.environ.get(переменная, "")
            if not корень:
                continue
            путь = os.path.join(корень, хвост)
            if os.path.isfile(путь):
                return путь
    найденный = _путь_из_индексатора()
    if найденный:
        return найденный
    return запомненный or ""


# Сколько секунд проводник может искать ярлык, прежде чем мы махнём рукой.
EXPLORER_START_TIMEOUT = 12.0


def _открыть_через_windows(kind=None):
    """
    Открыть Яндекс Музыку без известного пути.

    1) ссылка yandexmusic: - её регистрирует установленный клиент;
    2) ярлык из меню «Пуск» (обычное место установки).
    Оба способа мгновенные: если ничего не вышло, возвращаем False сразу
    и говорим об этом пользователю, а не молчим.
    """
    if not IS_WINDOWS:
        return False
    try:
        os.startfile("yandexmusic:")
        return True
    except Exception:
        pass
    try:
        import glob
        корни = [
            os.path.join(os.environ.get("APPDATA", ""),
                         r"Microsoft\Windows\Start Menu\Programs"),
            os.path.join(os.environ.get("PROGRAMDATA", ""),
                         r"Microsoft\Windows\Start Menu\Programs"),
        ]
        for корень in корни:
            if not корень or not os.path.isdir(корень):
                continue
            for шаблон in ("**/*Яндекс*Музыка*.lnk", "**/*Yandex*Music*.lnk"):
                for ярлык in glob.iglob(os.path.join(корень, шаблон),
                                        recursive=True):
                    os.startfile(ярлык)
                    return True
    except Exception:
        pass
    return False
# Отдельная защёлка: две команды «открой музыку» подряд не должны
# запускать два проводника и два клиента.
_launch_lock = threading.Lock()


def _открыть_программу(путь):
    """
    Запуск клиента музыки.

    Рабочий каталог - папка, из которой запущен Арсенал (это делает
    Popen по умолчанию). Менять его на папку клиента нельзя: иначе
    Windows создаст ярлык рядом с музыкальным клиентом вместо папки
    программы.
    """
    try:
        import subprocess
        флаги = 0
        for имя in ("CREATE_NO_WINDOW", "DETACHED_PROCESS"):
            флаги |= getattr(subprocess, имя, 0)
        subprocess.Popen([путь],
                         creationflags=флаги,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL, close_fds=True)
        return True
    except Exception as ошибка:
        global _последняя_ошибка_запуска
        _последняя_ошибка_запуска = str(ошибка)
        return False


_последняя_ошибка_запуска = ""


def _путь_в_магазине(путь):
    """Файл лежит внутри WindowsApps (значит, приложение из магазина)."""
    путь = (путь or "").lower()
    return any(mark in путь for mark in STORE_MARKERS)


# В отчёте с реальной машины видно: идентификаторы магазинных приложений
# бывают двух видов, и это важно:
#   A025C540.Yandex.Music_vfvw9svesycw6!App  - "пакет!приложение"
#       (так у Яндекс Музыки: имя приложения внутри пакета - App)
#   Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic - приложение
#       названо так же, как пакет
# Поэтому при сборке идентификатора пробуем оба варианта, а не только App.
_АЙДИ_ИЗ_ОТЧЁТА = "A025C540.Yandex.Music_vfvw9svesycw6!App"


def _имена_приложений_пакета(семейство):
    """Варианты второй половины идентификатора для этого семейства."""
    короткое = семейство.split(".")[-1] if "." in семейство else семейство
    варианты = ["App", семейство, короткое]
    for имя in APP_ID_ВАРИАНТЫ:
        if имя not in варианты:
            варианты.append(имя)
    return варианты


def is_store_app(kind=None):
    """Версия из Microsoft Store? Такую нельзя открыть по пути."""
    kind = kind or chosen_app()
    путь = str(_cfg_get(
        "music_exe_sun" if kind == "sun" else "music_exe_standard", "")).lower()
    return any(mark in путь for mark in STORE_MARKERS)


def _powershell(скрипт, ждать=15):
    """
    Короткий запрос к Windows: возвращает вывод или пустую строку.

    Нужен только для магазинных приложений - там ответ знает сама
    Windows. Окно консоли не появляется, время ограничено, поэтому
    Арсенал не может зависнуть из-за этого запроса.
    """
    if not IS_WINDOWS:
        return ""
    try:
        готово = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-WindowStyle", "Hidden", "-Command", скрипт],
            capture_output=True, text=True, timeout=ждать,
            creationflags=CREATE_NO_WINDOW)
        return (готово.stdout or "").strip()
    except Exception:
        return ""


def _shell_execute(что):
    """Открывает «shell:...»-адрес штатным способом Windows."""
    if ctypes is None:
        return False
    try:
        код = ctypes.windll.shell32.ShellExecuteW(
            None, "open", что, None, None, 1)
        return int(код) > 32
    except Exception:
        return False


# Идентификаторы, которые встречаются у Яндекс Музыки на реальных
# машинах (получены из отчёта о проверке). Пробуем их первыми - это
# мгновенно и работает даже когда Windows не отдаёт список приложений.
ИЗВЕСТНЫЕ_АЙДИ = (
    "A025C540.Yandex.Music_vfvw9svesycw6!App",
)


def _aumid_магазинной():
    """
    Идентификатор приложения Яндекс Музыки из Microsoft Store.

    Магазинное приложение лежит в WindowsApps, и открыть его файл
    напрямую Windows не разрешает: «Это приложение не может быть
    открыто». Открывать нужно по идентификатору (AUMID). Windows
    знает его и отдаёт списком установленных приложений.
    """
    запомненный = _чистый_aumid(_cfg_get("music_aumid_standard", ""))
    if запомненный:
        return запомненный

    # 1) Самый точный способ: путь уже известен, значит известно и имя
    #    пакета. Спрашиваем у Windows идентификатор именно этого пакета.
    пакет = _пакет_магазина(app_path("standard"))
    if пакет:
        хвост = пакет.split("_")[0]
        вывод = _powershell(
            "Get-StartApps | Where-Object { $_.AppID -like '"
            + хвост + "*' } | ForEach-Object { $_.AppID }")
        айди = _первый_aumid(вывод)
        if айди:
            _cfg_set("music_aumid_standard", айди)
            return айди

    # 2) Иначе ищем по названию - любое приложение, где есть «Музыка»
    #    и «Яндекс» (или имя пакета похоже на музыку Яндекса).
    вывод = _powershell(
        "Get-StartApps | Where-Object { $_.AppID -like '*YandexMusic*' -or "
        "$_.AppID -like '*Yandex.Music*' -or "
        "($_.Name -like '*Музыка*' -and $_.Name -like '*Яндекс*') } | "
        "ForEach-Object { $_.AppID }")
    айди = _первый_aumid(вывод)
    if айди:
        _cfg_set("music_aumid_standard", айди)
        return айди
    return ""


def _чистый_aumid(значение):
    """Приводит запомненный идентификатор в порядок (без лишних слов)."""
    текст = str(значение or "").strip()
    if "!" not in текст:
        return ""
    for разделитель in (" ", "\t", "[", "(", ",", ";", "|"):
        текст = текст.split(разделитель)[0]
    текст = текст.strip('"\'')
    пакет, _, приложение = текст.partition("!")
    return текст if пакет and приложение else ""


def _первый_aumid(вывод):
    """
    Первая подходящая строка вида «Пакет_хвост!Приложение».

    Из строки берём ТОЛЬКО идентификатор: PowerShell и разные способы
    запроса любят добавлять рядом название приложения, скобки, пробелы.
    Если записать такую строку в настройки целиком - запуск сломается
    («не удалось найти файл»), поэтому чистим жёстко.
    """
    for строка in (вывод or "").splitlines():
        айди = строка.strip()
        if "!" not in айди:
            continue
        # отрезаем всё после первого пробела или скобки
        for разделитель in (" ", "\t", "[", "(", ",", ";", "|"):
            айди = айди.split(разделитель)[0]
        айди = айди.strip('"\'')
        пакет, _, приложение = айди.partition("!")
        if not пакет or not приложение or " " in айди:
            continue
        return айди
    return ""


def _лаунчер_магазинной():
    """
    Файл-лаунчер магазинной Яндекс Музыки (Y.Music.exe).

    Windows не даёт открыть его напрямую - и это правильно: сам по себе
    он показывает заставку «загрузка» и ничего больше. Но как последняя
    попытка он годится: иногда Windows всё же принимает такой запуск.
    """
    путь = app_path("standard")
    if путь and os.path.isfile(путь):
        return путь
    # Путь не запомнен - ищем пакет Яндекс Музыки в WindowsApps.
    корень = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                          "WindowsApps")
    if not os.path.isdir(корень):
        return ""
    try:
        for имя in os.listdir(корень):
            низ = имя.lower()
            if "yandex" not in низ or "music" not in низ:
                continue
            for лаунчер in STORE_LAUNCHERS:
                for файл in os.listdir(os.path.join(корень, имя)):
                    if файл.lower() == лаунчер:
                        return os.path.join(корень, имя, файл)
    except Exception:
        pass
    return ""


# Возможные имена приложения внутри пакета. У Яндекса встречались
# разные, поэтому пробуем по очереди и проверяем результат запуском.
APP_ID_ВАРИАНТЫ = ("App", "YandexMusicMusicApp", "Application",
                   "YandexMusicApp", "MusicApp", "YandexMusic")

_поиск_идентификатора_идёт = False


def _семейство_из_папки(путь):
    """
    Имя семейства пакета из папки WindowsApps.

    Папка называется «Имя_Версия_Разрядность__ХешИздателя», а семейство
    пакета - «Имя_ХешИздателя». Из него и складывается идентификатор
    приложения: «Семейство!ИмяПриложения». Так можно обойтись без
    PowerShell, даже если он недоступен.
    """
    пакет = _пакет_магазина(путь)
    if not пакет or "__" not in пакет:
        return ""
    имя_часть, _, хеш = пакет.partition("__")
    имя = имя_часть.split("_")[0]
    if not имя or not хеш:
        return ""
    return f"{имя}_{хеш}"


def подобрать_идентификатор(путь=None, ждать_каждого=6.0):
    """
    Подбирает идентификатор приложения перебором имён внутри пакета.

    Нужно, когда Windows не отдала список приложений (Get-StartApps
    пуст или PowerShell недоступен). Каждый вариант проверяется делом:
    открываем и смотрим, появился ли процесс. Работает медленно,
    поэтому вызывать только в фоне или из проверки.
    """
    global _поиск_идентификатора_идёт
    путь = путь or app_path("standard")
    семейство = _семейство_из_папки(путь)
    if not семейство:
        return ""
    if _поиск_идентификатора_идёт:
        return ""
    _поиск_идентификатора_идёт = True
    try:
        for имя in APP_ID_ВАРИАНТЫ:
            айди = f"{семейство}!{имя}"
            адрес = "shell:AppsFolder\\" + айди
            if not _shell_execute(адрес):
                continue
            предел = time.monotonic() + ждать_каждого
            while time.monotonic() < предел:
                time.sleep(0.5)
                forget_detect_cache()
                try:
                    if detect_apps():
                        _cfg_set("music_aumid_standard", айди)
                        print(f"[Музыка] Нашёл идентификатор приложения: {айди}")
                        return айди
                except Exception:
                    break
        print("[Музыка] Подобрать идентификатор не удалось. "
              "Пришлите отчёт проверки музыки.")
        return ""
    finally:
        _поиск_идентификатора_идёт = False


def _пакеты_в_windowsapps():
    """
    Имена папок Яндекс Музыки в WindowsApps - напрямую.

    Иногда Windows не отдаёт список приложений (Get-StartApps пуст), но
    папку пакета всё же видно. Из её имени складывается идентификатор
    приложения, и его можно попробовать без всякого PowerShell.
    """
    корни = [os.environ.get("ProgramW6432") or r"C:\Program Files",
             os.environ.get("ProgramFiles") or r"C:\Program Files"]
    найдено = []
    for корень in корни:
        папка = os.path.join(корень, "WindowsApps")
        try:
            имена = os.listdir(папка)
        except Exception:
            continue
        for имя in имена:
            низ = имя.lower()
            if "yandex" not in низ and "музык" not in низ:
                continue
            if "music" not in низ and "музык" not in низ:
                continue
            путь = os.path.join(папка, имя)
            if путь not in найдено:
                найдено.append(путь)
    return найдено


def _запустить_магазинную():
    """Открывает Яндекс Музыку из Microsoft Store."""
    if not IS_WINDOWS:
        return False

    # 0) Уже известные идентификаторы - самый быстрый путь.
    запомненный = _чистый_aumid(_cfg_get("music_aumid_standard", ""))
    for айди in ([запомненный] if запомненный else []) + list(ИЗВЕСТНЫЕ_АЙДИ):
        if not айди or "!" not in айди:
            continue
        if _shell_execute("shell:AppsFolder\\" + айди):
            forget_detect_cache()
            if запомненный != айди:
                _cfg_set("music_aumid_standard", айди)
            return True

    # 1) Папка пакета видна - значит имя пакета известно, и
    #    идентификатор можно собрать без опроса Windows.
    for путь_пакета in _пакеты_в_windowsapps():
        хвост = _семейство_из_папки(путь_пакета + "\\x")
        if not хвост:
            continue
        for имя_приложения in _имена_приложений_пакета(хвост):
            адрес = "shell:AppsFolder\\" + f"{хвост}!{имя_приложения}"
            if _shell_execute(адрес):
                forget_detect_cache()
                _cfg_set("music_aumid_standard",
                         f"{хвост}!{имя_приложения}")
                return True

    айди = _aumid_магазинной()
    if айди:
        адрес = "shell:AppsFolder\\" + айди
        # Три равнозначных способа: если Windows откажет в одном,
        # пробуем следующий - молча ничего не оставляем.
        if _shell_execute(адрес):
            forget_detect_cache()
            return True
        try:
            subprocess.Popen(["explorer.exe", адрес],
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL,
                             creationflags=NO_WINDOW)
            forget_detect_cache()
            return True
        except Exception:
            pass
        if "OK" in _powershell(f"Start-Process '{адрес}'; 'OK'"):
            forget_detect_cache()
            return True
    # Идентификатор не узнали - просим Windows открыть по названию.
    if "OK" in _powershell(
            "$a = Get-StartApps | Where-Object { $_.Name -like '*Музыка*' } "
            "| Select-Object -First 1; "
            "if ($a) { Start-Process ('shell:AppsFolder\\' + $a.AppID); "
            "'OK' }"):
        forget_detect_cache()
        return True
    # Самая последняя попытка - лаунчер пакета.
    лаунчер = _лаунчер_магазинной()
    if лаунчер and os.path.isfile(лаунчер):
        try:
            os.startfile(лаунчер)
            forget_detect_cache()
            return True
        except Exception:
            pass
    return False


# Заголовки окна, по которым видно: программа ещё грузится и до неё
# не дошли команды. У магазинной Яндекс Музыки это окно «загрузка».
SPLASH_TITLES = ("загрузка", "loading", "подождите", "please wait",
                 "starting", "запуск")


def is_splash(app):
    """
    Окно найдено, но это ещё заставка, а не сама программа?

    Магазинная Яндекс Музыка сначала показывает окно «загрузка» и лишь
    потом открывает настоящее. Если в этот момент посчитать её открытой,
    Арсенал решит «уже запущено» и ничего не сделает - а на экране так
    и будет висеть загрузка.
    """
    if not app:
        return False
    заголовок = str(app.get("title") or "").strip().lower()
    if not заголовок:
        return False
    if not any(слово in заголовок for слово in SPLASH_TITLES):
        return False
    # «Загрузка трека», «Загрузка музыки» - это уже работающее приложение.
    return not any(слово in заголовок
                   for слово in ("трек", "песн", "музык", "плейлист",
                                 "исполнител", "альбом"))


def починить_настройки():
    """
    Убирает из настроек мусор, который там оказался по ошибке.

    Главный случай - путь к applicationframehost.exe в папке System32,
    записанный за «Стандартом»: это служебный процесс Windows, который
    лишь показывает окно магазинного приложения. Запуск такого файла
    ничего не открывает, зато сбивает всё определение.

    Возвращает список исправлений - его показываем в журнале.
    """
    исправления = []
    sun_путь = str(_cfg_get("music_exe_sun", "") or "").lower().strip()
    for kind in ("sun", "standard"):
        ключ = "music_exe_sun" if kind == "sun" else "music_exe_standard"
        текущий = str(_cfg_get(ключ, "") or "")
        if not текущий:
            continue
        низкий = текущий.lower().strip()
        if is_system_host(текущий):
            _cfg_set(ключ, "")
            исправления.append(
                f"«{APP_TITLES[kind]}»: убран путь к служебному процессу "
                f"Windows ({os.path.basename(текущий)})")
            continue
        # Один и тот же файл не может быть двумя разными программами.
        # На вашей машине за «Стандартом» оказался путь «Солнышка» -
        # значит выбор был сбит и запускалось не то приложение.
        if kind == "standard" and sun_путь and низкий == sun_путь:
            _cfg_set(ключ, "")
            исправления.append(
                "«Стандарт»: убран путь, совпадающий с «Солнышком» "
                "(это две разные программы)")
            continue
        if not os.path.isfile(текущий):
            # путь мог устареть после обновления приложения
            if not any(п in текущий.lower()
                       for п in ("\\windowsapps\\", "\\program files\\")):
                continue
            _cfg_set(ключ, "")
            исправления.append(
                f"«{APP_TITLES[kind]}»: убран устаревший путь "
                f"({os.path.basename(текущий)})")
    if исправления:
        forget_detect_cache()
    return исправления


def _запомнить_появившуюся(kind, ждать=30.0):
    """Ждёт появления клиента и запоминает его путь - на будущее."""
    предел = time.monotonic() + ждать
    while time.monotonic() < предел:
        time.sleep(1.0)
        try:
            app = find_app(kind)
            if app is None:
                continue
            путь = str(app.get("exe") or "")
            if путь and os.path.isfile(путь):
                _cfg_set("music_exe_sun" if kind == "sun"
                         else "music_exe_standard", путь)
                print(f"[Музыка] Запомнил, где лежит «{APP_TITLES[kind]}»: {путь}")
                return путь
        except Exception:
            continue
    return ""


def записать_отчёт(папка=None):
    """
    Собирает отчёт о музыке в файл - без отдельного .bat и без консоли.

    Нужно, когда запускать bat-файл неудобно: отчёт делает сам Арсенал
    по кнопке, а пользователь просто присылает готовый файл.
    Возвращает путь к файлу (или "" если не вышло).
    """
    папка = папка or os.path.dirname(os.path.abspath(__file__))
    файл = os.path.join(папка, "MUSIC_REPORT.txt")
    строки = ["ОТЧЁТ О ЯНДЕКС МУЗЫКЕ (собран из Арсенала)",
              time.strftime("Собран: %d.%m.%Y %H:%M:%S"), ""]

    строки.append("[1] ПРИЛОЖЕНИЯ, КОТОРЫЕ ЗНАЕТ WINDOWS")
    вывод = _powershell(
        "Get-StartApps | Where-Object { $_.AppID -like '*usic*' -or "
        "$_.AppID -like '*andex*' } | ForEach-Object { $_.AppID + '   [' + "
        "$_.Name + ']' }")
    строки.extend((вывод or "[[пусто или PowerShell недоступен]]").splitlines())
    строки.append("")

    строки.append("[2] ПАКЕТЫ ЯНДЕКС МУЗЫКИ")
    вывод = _powershell(
        "Get-AppxPackage | Where-Object { $_.Name -like '*usic*' } | "
        "ForEach-Object { $_.PackageFamilyName + ' | ' + $_.InstallLocation "
        "+ ' | ' + $_.Status }")
    строки.extend((вывод or "[[пусто]]").splitlines())
    строки.append("")

    строки.append("[3] ПАПКИ В WINDOWSAPPS")
    папки = _пакеты_в_windowsapps()
    строки.extend(папки or ["[[папку прочитать не удалось]]"])
    строки.append("")

    строки.append("[4] ЧТО ВИДИТ АРСЕНАЛ")
    try:
        запущенные = detect_apps()
    except Exception as exc:
        запущенные = []
        строки.append(f"[[ошибка: {exc}]]")
    if not запущенные:
        строки.append("запущенных программ не видно")
    for app in запущенные:
        строки.append(f"  вид={app.get('kind') or '?'}  "
                      f"exe={app.get('exe') or 'нет'}  "
                      f"окно={app.get('title') or 'нет'}  "
                      f"служебный процесс={bool(app.get('host'))}")
    строки.append("")
    строки.append("[5] ПОДРОБНЫЙ ОТЧЁТ ПО ВЫБРАННОЙ ПРОГРАММЕ")
    строки.extend(check_report().splitlines())
    строки.append("")

    строки.append("[6] НАСТРОЙКИ")
    for ключ in ("music_app", "music_exe_sun", "music_exe_standard",
                 "music_aumid_sun", "music_aumid_standard"):
        строки.append(f"  {ключ} = {_cfg_get(ключ, '')!r}")
    строки.append("")
    строки.append("ГОТОВО")

    try:
        with open(файл, "w", encoding="utf-8") as f:
            f.write("\n".join(строки))
        print(f"[Проверка] Отчёт сохранён: {файл}")
        return файл
    except Exception as exc:
        print(f"[Проверка] Не удалось сохранить отчёт: {exc}")
        return ""


def check_report(kind=None):
    """
    Подробный отчёт о выбранной программе - для кнопки «Проверить режим».

    Отвечает на вопрос «почему не открывается» словами, а не догадками:
    какая это версия (обычная или из Microsoft Store), где лежит, знает
    ли Windows её идентификатор, запущена ли она и не висит ли на
    заставке.
    """
    kind = kind or chosen_app()
    строки = [f"Программа: «{APP_TITLES[kind]}»"]

    путь = app_path(kind)
    if путь and is_system_host(путь):
        строки.append(f"Путь: {путь} - это СЛУЖЕБНЫЙ процесс Windows, "
                      f"а не Яндекс Музыка. Арсенал сам уберёт его из "
                      f"настроек при следующей команде.")
        путь = ""
    elif путь:
        строки.append(f"Путь: {путь}")
    else:
        строки.append("Путь: не найден ни в настройках, ни в обычных папках, "
                      "ни в списке установленных программ")

    способ = способ_запуска(kind)
    понятно = {"aumid": "по идентификатору приложения (Microsoft Store)",
               "exe": "по пути к файлу программы",
               "link": "по ссылке yandexmusic: (путь неизвестен)",
               "нет": "неизвестно - нужен отчёт"}.get(способ, способ)
    строки.append(f"Как открывать: {понятно}")

    if not путь:
        строки.append("Версия: определить не удалось (путь неизвестен)")
    elif _путь_в_магазине(путь) or is_store_app(kind):
        строки.append("Версия: из Microsoft Store (открывать можно только "
                      "по идентификатору приложения)")
        пакет = _пакет_магазина(путь)
        if not пакет:
            # путь мог быть записан в другом виде - покажем хотя бы папку
            пакет = ""
        if пакет:
            строки.append(f"Пакет: {пакет}")
        айди = _aumid_магазинной()
        строки.append(f"Идентификатор приложения: {айди}" if айди
                      else "Идентификатор приложения: Windows его не отдала - "
                           "это и есть причина, почему не открывается")
    else:
        строки.append("Версия: обычная программа (открывается по пути)")

    try:
        запущенные = detect_apps()
    except Exception:
        запущенные = []
    свои = [a for a in запущенные if a.get("kind") == kind]
    if not свои:
        строки.append("Сейчас: не запущена")
    for app in свои:
        заголовок = app.get("title") or "(без заголовка)"
        if is_splash(app):
            строки.append(f"Сейчас: висит на заставке «{заголовок}» - "
                          f"до программы она не дошла")
        else:
            строки.append(f"Сейчас: работает, окно «{заголовок}»")
    if not IS_WINDOWS:
        строки.append("Проверка выполнена не на Windows: часть данных "
                      "недоступна.")
    return "\n".join(строки)


def _окно_музыки(kind=None):
    """
    Главное окно выбранной программы: (hwnd, данные о программе).

    Ищем двумя путями: по процессу (обычный случай) и по заголовку окна.
    Второй нужен для магазинной версии: её окно называется просто
    «Яндекс.Музыка», и такой заголовок находится, даже если опознать
    процесс не удалось.
    """
    kind = kind or chosen_app()
    app = find_app(kind)
    if app and app.get("hwnd"):
        return app["hwnd"], app

    # по заголовкам видимых окон
    try:
        окна = _all_windows()
    except Exception:
        окна = []
    for hwnd, pid, title in окна:
        if not _looks_like_music("", "", title):
            continue
        имя, путь = _proc_info(pid)
        низ = f"{имя} {путь}".lower()
        # чужой клиент не трогаем: выбрано «Солнышко» - «Стандарт» не поднимаем
        if kind == "sun" and _looks_like_standard(низ):
            continue
        if kind == "standard" and _looks_like_sun(низ):
            continue
        return hwnd, {"hwnd": hwnd, "pid": pid, "exe": путь, "name": имя,
                      "title": title, "kind": kind, "web": False}
    return None, app


def _активировать_после_запуска(kind):
    """Поднимает окно уже работающей программы (для команды «открой»)."""
    if activate(kind):
        return True
    # окно поднять не удалось - пробуем обычный путь запуска: для
    # магазинной версии он активирует уже работающий экземпляр
    if kind == "standard" and _запустить_магазинную():
        return True
    return False


def _активировать_магазинную():
    """
    Выводит вперёд уже запущенную магазинную Яндекс Музыку.

    Для приложений из Microsoft Store это делает сама Windows: открытие
    по идентификатору приложения активирует уже работающий экземпляр и
    показывает его окно. Поэтому это надёжнее, чем искать окно руками.
    """
    if not IS_WINDOWS:
        return False
    айди = _aumid_магазинной()
    if not айди:
        return False
    адрес = "shell:AppsFolder\\" + айди
    if _shell_execute(адрес):
        return True
    # PowerShell активирует приложение и ждёт, что оно отзовётся окном
    вывод = _powershell(
        "(New-Object -ComObject Shell.Application).ShellExecute('"
        + адрес + "'); 'OK'", ждать=10)
    return "OK" in вывод


def activate(kind=None):
    """
    Показать уже запущенную музыку: развернуть и вывести на передний план.

    Нужно для команды «открой музыку», когда программа уже работает, но
    её окна не видно (свёрнуто, спрятано за другими окнами). Возвращает
    True, если есть признаки, что окно подняли.
    """
    global _последняя_причина
    kind = kind or chosen_app()
    hwnd, app = _окно_музыки(kind)

    if hwnd:
        # у магазинной версии окно поднимает Windows - так надёжнее
        if kind == "standard" and is_store_app(kind):
            if _активировать_магазинную():
                return True
        if _raise_window(hwnd):
            return True
        # окно нашлось, но не поднялось (бывает со свёрнутыми) - пробуем
        # ещё раз, уже без сверки с текущим активным окном
        try:
            user32 = ctypes.windll.user32
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            return True
        except Exception:
            pass

    # окна нет, но программа может висеть в трее - активируем её
    if kind == "standard" and _активировать_магазинную():
        return True
    _последняя_причина = (
        f"«{APP_TITLES[kind]}» не отвечает: окно не найдено. "
        f"Проверьте кнопкой «Проверить режим музыки», что видит Windows.")
    return False


def задать_путь(kind, путь):
    """
    Запомнить путь к программе вручную (для проверки и настроек).

    Нужно, когда автоматика не справляется: пользователь находит файл
    сам, а Арсенал дальше открывает его без поисков.
    """
    путь = str(путь or "").strip().strip('"')
    if not путь or not os.path.isfile(путь):
        return False, "Такого файла нет. Проверьте путь."
    ключ = "music_exe_sun" if kind == "sun" else "music_exe_standard"
    _cfg_set(ключ, путь)
    forget_detect_cache()
    # если это файл из магазина - сразу подберём идентификатор
    if kind == "standard" and _путь_в_магазине(путь):
        threading.Thread(target=подобрать_идентификатор, args=(путь,),
                         name="music-aumid", daemon=True).start()
    return True, f"Запомнил путь: {путь}"


def _процессы_музыки():
    """
    Все процессы, которые принадлежат Яндекс Музыке: [(pid, имя, путь)].

    Ищем тремя путями, потому что названия у версий разные:
      1) файл программы лежит в папке пакета Яндекс Музыки
         (магазинная версия) - самый надёжный признак;
      2) имя процесса похоже на Яндекс Музыку;
      3) имя y.music.exe / yandex.music.exe - так называется лаунчер
         магазинной версии.
    Служебные процессы Windows (ApplicationFrameHost, explorer) сюда НЕ
    попадают: в ApplicationFrameHost живут и другие приложения, убивать
    его нельзя.
    """
    найдено = []
    if psutil is None:
        return найдено
    папки_пакетов = [п.lower() for п in _пакеты_в_windowsapps()]
    try:
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                имя = (proc.info.get("name") or "").strip()
                путь = (proc.info.get("exe") or "").strip()
                низ_путь = путь.lower()
                низ_имя = имя.lower()
                if is_system_host(путь) or is_system_host(имя):
                    continue
                в_пакете = any(низ_путь.startswith(п)
                               for п in папки_пакетов if п)
                своё_имя = низ_имя in ("y.music.exe", "yandex.music.exe",
                                       "музыка.exe")
                похоже = _looks_like_music(имя, путь)
                if в_пакете or своё_имя or похоже:
                    найдено.append((proc.info["pid"], имя, путь))
            except Exception:
                continue
    except Exception:
        pass
    return найдено


def запущена_ли(kind=None):
    """Есть ли хотя бы один живой процесс Яндекс Музыки."""
    return bool(_процессы_музыки())


def close(kind=None, ждать=4.0):
    """
    Закрывает Яндекс Музыку. Возвращает (получилось, причина).

    Порядок: сначала просим окно закрыться по-хорошему (как крестик),
    потом завершаем процессы. Если не закрылось - честно говорим.
    """
    global _последняя_причина
    _последняя_причина = ""

    процессы = _процессы_музыки()

    # 1) просим закрыться по-хорошему: так приложение успевает сохранить
    #    настройки и не оставляет за собой «битый» следующий запуск
    ласково = False
    hwnd, _app = _окно_музыки(kind)
    if hwnd:
        try:
            user32 = ctypes.windll.user32
            ласково = bool(user32.PostMessageW(hwnd, 0x0010, 0, 0))  # WM_CLOSE
        except Exception:
            ласково = False
    if ласково:
        предел = time.monotonic() + 3.0
        while time.monotonic() < предел:
            time.sleep(0.3)
            if not _процессы_музыки():
                forget_detect_cache()
                return True, "Закрыл Яндекс Музыку."

    # 2) остались процессы - завершаем их
    if not процессы:
        процессы = _процессы_музыки()
    if not процессы:
        _последняя_причина = "Яндекс Музыка и так не запущена."
        return False, _последняя_причина

    if psutil is None:
        _последняя_причина = ("Не могу закрыть: нет библиотеки psutil. "
                             "Установите: pip install psutil")
        return False, _последняя_причина

    закрыто = 0
    for pid, имя, _путь in процессы:
        try:
            proc = psutil.Process(pid)
            proc.terminate()
            закрыто += 1
        except Exception:
            continue

    # даём время завершиться, потом добиваем оставшиеся
    предел = time.monotonic() + ждать
    while time.monotonic() < предел:
        time.sleep(0.3)
        if not _процессы_музыки():
            break
    for pid, имя, _путь in _процессы_музыки():
        try:
            psutil.Process(pid).kill()
            закрыто += 1
        except Exception:
            continue

    time.sleep(0.3)
    forget_detect_cache()
    остались = _процессы_музыки()
    if остались:
        имена = ", ".join(имя for _pid, имя, _путь in остались[:3])
        _последняя_причина = (f"Не удалось закрыть: остались процессы "
                             f"{имена}. Возможно, они запущены от "
                             f"администратора.")
        return False, _последняя_причина

    if закрыто:
        return True, "Закрыл Яндекс Музыку."
    _последняя_причина = "Нечего закрывать: Яндекс Музыка не запущена."
    return False, _последняя_причина


def способ_запуска(kind=None):
    """
    Как именно открывать выбранную программу.

    Возвращает одно из:
      "aumid"  - приложение из Microsoft Store: открываем по идентификатору
                 (файл внутри WindowsApps запускать нельзя);
      "exe"    - обычная программа: открываем по пути к файлу;
      "link"   - путь неизвестен, но есть ссылка yandexmusic:;
      "нет"    - ничего не известно.

    Нужно, чтобы правило было в одном месте: и запуск, и показ окна, и
    отчёт пользуются им, а не догадываются каждый по-своему.
    """
    kind = kind or chosen_app()
    айди = _чистый_aumid(_cfg_get(
        "music_aumid_sun" if kind == "sun" else "music_aumid_standard", ""))
    if айди:
        return "aumid"
    if kind == "standard" and _aumid_магазинной():
        return "aumid"
    путь = app_path(kind)
    if путь and _путь_в_магазине(путь):
        return "aumid"
    if путь and not is_system_host(путь):
        # путь известен - открываем файл; проверять его наличие здесь
        # не нужно, это сделает сам запуск (и скажет, если файла нет)
        return "exe"
    if kind == "standard":
        return "link"
    return "нет"


def обеспечить_стандарт():
    """
    Приводит «Стандарт» в рабочее состояние без участия пользователя.

    Что делает:
      * убирает мусор из настроек (пути к explorer.exe и прочим
        служебным процессам);
      * если идентификатор приложения ещё не запомнен, но приложение
        из Microsoft Store установлено - находит и запоминает его.

    Возвращает список того, что изменилось (для журнала).
    """
    сделано = починить_настройки()

    if not _чистый_aumid(_cfg_get("music_aumid_standard", "")):
        айди = _aumid_магазинной()
        if not айди:
            # не вышло спросить Windows - пробуем собрать из папки пакета
            for путь_пакета in _пакеты_в_windowsapps():
                семейство = _семейство_из_папки(путь_пакета + "\\x")
                if семейство:
                    айди = f"{семейство}!App"
                    break
        if айди:
            _cfg_set("music_aumid_standard", айди)
            сделано.append(
                f"«Стандарт»: запомнил идентификатор приложения {айди}")
    return сделано


def launch(kind=None, wait=True, activate=False):
    """
    Открывает выбранную программу (или выводит её окно вперёд,
    если она уже запущена). Возвращает True, если получилось.

    wait=False - не ждать появления окна. Голосовая команда «открой
    музыку» ждать не должна: клиент запускается 5-15 секунд, и всё это
    время Арсенал не слышал бы следующие команды.
    """
    global _последняя_причина, _последняя_ошибка_запуска
    _последняя_причина = ""
    _последняя_ошибка_запуска = ""
    kind = kind or chosen_app()

    # 0) чистим настройки и запоминаем идентификатор магазинного
    #    приложения - чтобы дальше всё работало без ручных шагов
    for _исправление in обеспечить_стандарт():
        print(f"[Музыка] {_исправление}")

    # 0) та же музыка могла остаться от прошлого запуска - свою команду
    #    не запускаем, но и окно не трогаем: музыка не должна прыгать
    #    на передний план посреди работы.
    уже = find_app(kind)
    if уже is not None and not is_splash(уже):
        # Программа уже работает. Окно поднимаем только когда об этом
        # прямо попросили (команда «открой музыку»): обычные проверки
        # не должны выдёргивать музыку на передний план.
        if activate:
            return _активировать_после_запуска(kind)
        return True
    висит_заставка = уже is not None and is_splash(уже)
    if висит_заставка:
        # Программа есть, но застряла на заставке. Открывать по пути
        # магазинную нельзя, поэтому для неё сразу идём правильным путём
        # (Windows сама выведет приложение на передний план).
        _последняя_причина = ""
        if kind == "standard" and _запустить_магазинную():
            forget_detect_cache()
            return True

    путь = app_path(kind)

    # Магазинную Яндекс Музыку нельзя открыть по пути: Windows не даёт
    # запускать файлы из WindowsApps. Именно из-за этого «Стандарт» и
    # не открывался. Для неё нужен идентификатор приложения.
    способ = способ_запуска(kind)
    if способ == "aumid":
        if _запустить_магазинную():
            forget_detect_cache()
            _последняя_причина = ""
            threading.Thread(target=_запомнить_появившуюся, args=(kind,),
                             name="music-remember", daemon=True).start()
            return True
        # Все способы испробованы. Пробовать ещё и путь к файлу внутри
        # WindowsApps бессмысленно: Windows его не откроет - только
        # собьёт понятное объяснение.
        _последняя_причина = (
            "Не удалось открыть «Стандарт» из Microsoft Store. "
            "Проверьте кнопкой «Проверить режим музыки» в карточке "
            "музыки, что видит Windows, и запустите ПРОВЕРКА_МУЗЫКИ.bat - "
            "он соберёт отчёт для меня.")
        # Идентификатор мог не найтись из-за того, что Windows его не
        # отдала. Тогда подбираем перебором в фоне - следующая команда
        # уже сработает.
        threading.Thread(target=подобрать_идентификатор,
                         name="music-aumid", daemon=True).start()
        return False

    if not путь or not os.path.isfile(путь):
        # Путь не нашли - но это не повод молчать. Пробуем открыть музыку
        # так, как это сделал бы пользователь: ярлыком Windows или через
        # ссылку приложения (её ставит сама Яндекс Музыка).
        if _открыть_через_windows():
            forget_detect_cache()
            _последняя_причина = ""
            # Запоминаем путь, когда клиент появится: в следующий раз
            # запустим сразу, без поиска по ярлыкам.
            threading.Thread(target=_запомнить_появившуюся, args=(kind,),
                             name="music-remember", daemon=True).start()
            return True
        _последняя_причина = (
            f"Не знаю, где лежит «{APP_TITLES[kind]}» и Windows не открыл её "
            f"сам. Откройте программу один раз руками - Арсенал запомнит её "
            f"и дальше будет открывать сам.")
        return False

    with _launch_lock:
        if not _открыть_программу(путь):
            _последняя_причина = (
                f"Не удалось открыть «{APP_TITLES[kind]}»"
                + (f": {_последняя_ошибка_запуска}" if _последняя_ошибка_запуска else "."))
            return False
        forget_detect_cache()

    if not wait:
        return True

    # Ожидание - только когда оно действительно нужно: ждём не дольше
    # EXPLORER_START_TIMEOUT и выходим сразу, как появилось окно.
    предел = time.monotonic() + EXPLORER_START_TIMEOUT
    while time.monotonic() < предел:
        time.sleep(0.4)
        if find_app(kind) is not None:
            return True
    return True


def hard_mode(kind=None):
    """Включён ли жёсткий режим для программы."""
    kind = kind or chosen_app()
    return bool(_cfg_get(f"music_hard_{kind}", False))


def set_hard_mode(value, kind=None):
    """Включает/выключает жёсткий режим для выбранной программы."""
    kind = kind or chosen_app()
    return _cfg_set(f"music_hard_{kind}", bool(value))


def forget_apps():
    """
    Забывает, какая программа «Солнышко», а какая «Стандарт».
    В следующий раз Арсенал определит их заново.
    """
    _cfg_set("music_exe_sun", "")
    _cfg_set("music_exe_standard", "")
    forget_detect_cache()
    return True


def is_running(kind=None):
    """Запущена ли выбранная программа."""
    return find_app(kind) is not None


# ==================== ПРОВЕРКА ИЗ КОНСОЛИ ====================

def diagnose():
    print("=" * 58)
    print("  ЯНДЕКС МУЗЫКА: ЧТО НАЙДЕНО")
    print("=" * 58)
    print(f"Сейчас управляем: {APP_TITLES[chosen_app()]}")
    apps = detect_apps()
    if not apps:
        print("\nЗапущенных программ не найдено.")
        print("Откройте Яндекс Музыку и повторите проверку.")
    else:
        print(f"\nНайдено программ: {len(apps)}")
        for app in apps:
            окно = app["title"] or "окно свёрнуто"
            print(f"  [{APP_TITLES.get(app['kind'], '?'):9s}] "
                  f"{os.path.basename(app['exe'] or app['name'])}")
            print(f"              путь: {app['exe'] or 'неизвестен'}")
            print(f"              окно: {окно}")
        print("\nЕсли программы перепутаны местами, выполните:")
        print("    python music.py поменять")
    print("\n" + describe())
    print("=" * 58)


def diagnose_full():
    """
    Полный список: все окна и все процессы, похожие на музыку.
    Нужен, когда программа не находит одну из двух Яндекс Музык.
    """
    print("=" * 70)
    print("  ПОДРОБНО: ЧТО ВИДНО НА ЭТОМ КОМПЬЮТЕРЕ")
    print("=" * 70)

    print("\n--- ВИДИМЫЕ ОКНА (все) ---")
    окна = _all_windows()
    for hwnd, pid, title in окна:
        имя, путь = _proc_info(pid)
        метка = " <-- похоже на музыку" if (
            _looks_like_music(имя, путь, title)) else ""
        print(f"  [{hwnd}] pid {pid:<7} {title}{метка}")
        print(f"            процесс: {имя or '?'}")
        if путь:
            print(f"            путь:    {путь}")
    if not окна:
        print("  окон не видно")

    print("\n--- ПРОЦЕССЫ СО СЛОВАМИ MUSIC / МУЗЫК / YANDEX / ЯНДЕКС ---")
    if psutil is None:
        print("  psutil не установлен:  pip install psutil")
    else:
        сколько = 0
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                имя = (proc.info.get("name") or "")
                путь = (proc.info.get("exe") or "")
                стог = f"{имя} {путь}".lower()
                if any(сл in стог for сл in
                       ("music", "музык", "yandex", "яндекс")):
                    сколько += 1
                    print(f"  pid {proc.info['pid']:<7} {имя}")
                    if путь:
                        print(f"            {путь}")
            except Exception:
                continue
        if not сколько:
            print("  ничего похожего не запущено")

    print("\n--- ЧТО ИЗ ЭТОГО ПОЛУЧИЛОСЬ ---")
    for app in detect_apps():
        print(f"  [{APP_TITLES.get(app['kind'], '?')}] pid {app['pid']} "
              f"окно {app['hwnd']} - {app['title'] or 'без заголовка'}")
        print(f"            {app['exe'] or app['name']}")
    print("\n" + describe())
    print("=" * 70)


if __name__ == "__main__":
    аргумент = " ".join(sys.argv[1:]).strip().lower()
    if not аргумент:
        diagnose()
    elif аргумент in ("подробно", "всё", "все", "full"):
        diagnose_full()
    elif аргумент in ("поменять", "swap"):
        swap_apps()
        print("Поменял местами.")
        print(describe())
    elif аргумент in ("солнышко", "sun"):
        set_app("sun")
        print("Теперь управляю: Солнышко")
    elif аргумент in ("стандарт", "standard"):
        set_app("standard")
        print("Теперь управляю: Стандарт")
    elif аргумент in ("это", "эта", "закрепить", "это она"):
        получилось, сообщение = assign_running()
        print(сообщение)
        print(describe())
    elif аргумент in ("открой", "открыть", "запусти", "запустить"):
        print("Открываю:", APP_TITLES[chosen_app()])
        print("Готово." if launch() else (last_reason() or "Не удалось."))
    elif аргумент in ("сброс", "заново", "забыть"):
        forget_apps()
        print("Распознавание сброшено, определю программы заново.")
        print(describe())
    elif аргумент in ("жёстко", "жестко", "hard"):
        set_hard_mode(not hard_mode())
        print(f"Жёсткий режим для «{APP_TITLES[chosen_app()]}»: "
              f"{'включён' if hard_mode() else 'выключен'}.")
    else:
        жёстко = None
        for слово in ("жёстко", "жестко", "hard"):
            if аргумент.startswith(слово + " "):
                жёстко = True
                аргумент = аргумент[len(слово):].strip()
                break
        действие = {"пауза": "play_pause", "плей": "play_pause",
                    "дальше": "next", "назад": "prev",
                    "стоп": "stop", "громче": "vol_up", "тише": "vol_down"
                    }.get(аргумент, аргумент)
        получилось = control(действие, hard=жёстко)
        print("Готово." if получилось else "Не удалось.")
        if last_report():
            print(last_report())
        if last_reason():
            print(last_reason())
