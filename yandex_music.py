# -*- coding: utf-8 -*-
"""
yandex_music.py - управление приложением "Яндекс Музыка" на Windows.

Умеет:
  * громкость именно приложения в процентах (микшер Windows), с откатом
    на общую громкость системы, если приложение не найдено;
  * поиск трека/исполнителя прямо в приложении (Ctrl+K);
  * запуск своих плейлистов: сначала по сохранённому списку, потом поиском;
  * play / pause / next / prev / like / repeat / shuffle;
  * "что играет" - читает название из заголовка окна.

Точная громкость приложения требует библиотеку pycaw:
    pip install pycaw comtypes
Без неё модуль работает, но громкость меняется общая (системная).
"""

import ctypes
import os
import re
import subprocess
import time
import urllib.parse
import webbrowser

IS_WINDOWS = os.name == "nt"

try:
    import psutil
except Exception:
    psutil = None

try:
    from ctypes import wintypes
except Exception:
    wintypes = None

# --- pycaw: громкость отдельного приложения ---
_PYCAW = None


def _pycaw():
    """Ленивая загрузка pycaw - чтобы отсутствие библиотеки не роняло импорт."""
    global _PYCAW
    if _PYCAW is not None:
        return _PYCAW or None
    if not IS_WINDOWS:
        _PYCAW = False
        return None
    try:
        from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume
        _PYCAW = (AudioUtilities, ISimpleAudioVolume)
    except Exception:
        _PYCAW = False
        return None
    return _PYCAW


# Имя процесса у приложения бывает разным в зависимости от версии установки:
# "Яндекс Музыка.exe", "YandexMusic.exe", "Yandex Music.exe", а у сборок на
# Electron дополнительные процессы могут называться иначе.
PROCESS_HINTS = ("яндекс музык", "yandexmusic", "yandex music", "yandex_music",
                 "яндексмузык", "ya music", "yamusic", "music.exe")
# Заголовок окна - самый надёжный признак: его видно даже когда имя процесса
# нестандартное.
WINDOW_HINTS = ("яндекс музыка", "yandex music", "яндекс музыку", "яндексмузыка")

# Горячие клавиши приложения Яндекс Музыка
HOTKEYS = {
    "play_pause": ("space",),
    "next": ("ctrl", "right"),
    "prev": ("ctrl", "left"),
    "like": ("ctrl", "l"),
    "search": ("ctrl", "k"),
    "repeat": ("ctrl", "r"),
    "shuffle": ("ctrl", "s"),
    "mute": ("ctrl", "m"),
}

_last_error = ""


def last_error():
    return _last_error


# ===================== КАКОЙ ИМЕННО ЯНДЕКС МУЗЫКОЙ УПРАВЛЯЕМ =====================
# У пользователя могут быть установлены сразу две программы: доработанный
# клиент («Солнышко») и обычное приложение («Стандарт»). Какой из них
# слушаться - решает модуль music.py и переключатель в окне управления.
# Если модуль music.py недоступен либо выбранный клиент не распознан,
# не переключаемся молча на другой музыкальный процесс.

def _music_module():
    try:
        import music
        return music
    except Exception:
        return None


def current_app_title():
    """Название выбранной программы: «Солнышко» или «Стандарт»."""
    module = _music_module()
    if module is None:
        return ""
    try:
        return module.APP_TITLES.get(module.chosen_app(), "")
    except Exception:
        return ""


def _chosen_app():
    """
    Выбранная программа как словарь music.py (pid, exe, hwnd, kind)
    либо None, если выбирать не из чего.
    """
    module = _music_module()
    if module is None:
        return None
    try:
        apps = module.detect_apps()
    except Exception:
        return None
    try:
        kind = module.chosen_app()
    except Exception:
        return None
    for app in apps:
        if app.get("kind") == kind:
            return app
    return None


def _chosen_pid():
    app = _chosen_app()
    return app.get("pid") if app else None


def _chosen_hwnd():
    app = _chosen_app()
    return app.get("hwnd") if app else None


def _chosen_exe():
    """Путь к файлу выбранной программы - из памяти настроек."""
    module = _music_module()
    if module is None:
        return ""
    try:
        import config
        kind = module.chosen_app()
        ключ = "music_exe_sun" if kind == "sun" else "music_exe_standard"
        return str(config.get(ключ) or "")
    except Exception:
        return ""


def _tree_of(pid):
    """PID вместе со всеми дочерними процессами."""
    собрано = {pid}
    if psutil is None:
        return собрано
    try:
        for child in psutil.Process(pid).children(recursive=True):
            собрано.add(child.pid)
    except Exception:
        pass
    return собрано


def _note(text):
    global _last_error
    _last_error = text
    return False


# ============================ ПРОЦЕСС И ОКНО ============================

def is_running():
    """
    Запущено ли приложение Яндекс Музыка.
    Проверяем тремя способами: имя процесса, путь к файлу и заголовок окна -
    у разных версий приложения процесс называется по-разному.
    """
    if not IS_WINDOWS:
        return False
    if _pids():
        return True
    # Заголовок без PID-разбора допустим только если музыкальный модуль
    # отсутствует. При наличии выбора нельзя принять чужой клиент за нужный.
    if _music_module() is None:
        return bool(_find_window_by_title())
    return False


def _find_window_by_title():
    """Ищет окно по заголовку - работает независимо от имени процесса."""
    if not IS_WINDOWS or wintypes is None:
        return None
    user32 = ctypes.windll.user32
    result = [None]

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = (buffer.value or "").lower()
        if any(hint in title for hint in WINDOW_HINTS):
            result[0] = hwnd
            return False
        return True

    try:
        user32.EnumWindows(callback, 0)
    except Exception:
        pass
    return result[0]


def _pids():
    """
    PID-ы приложения, которым сейчас командуем.

    Если запущены обе Яндекс Музыки, берём только выбранную
    переключателем - тогда громкость и поиск уходят точно туда.
    """
    модуль = _music_module()
    if модуль is not None:
        выбранный = _chosen_pid()
        return _tree_of(выбранный) if выбранный else set()
    return _all_pids()


def _all_pids():
    """Все найденные PID-ы любой Яндекс Музыки."""
    found = set()
    if psutil is None:
        return found
    for process in psutil.process_iter(["pid", "name", "exe"]):
        try:
            info = process.info
            name = (info.get("name") or "").lower()
            if any(hint in name for hint in PROCESS_HINTS):
                found.add(info["pid"])
                continue
            path = (info.get("exe") or "").lower()
            if path and ("yandexmusic" in path or "яндекс музык" in path
                         or "yandex music" in path):
                found.add(info["pid"])
        except Exception:
            continue
    return found


def find_window():
    """HWND главного окна выбранной программы (или None)."""
    if not IS_WINDOWS or wintypes is None:
        return None
    свой = _chosen_hwnd()
    if свой:
        return свой
    pids = _pids()
    if not pids:
        return None
    user32 = ctypes.windll.user32
    best = [None, None]

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            if user32.GetWindowTextLengthW(hwnd) > 0:
                best[0] = hwnd
                return False
            if best[1] is None:
                best[1] = hwnd
        return True

    try:
        user32.EnumWindows(callback, 0)
    except Exception:
        pass
    if best[0] or best[1]:
        return best[0] or best[1]
    return _find_window_by_title() if _music_module() is None else None


def window_title():
    """Заголовок окна - в нём Яндекс Музыка держит 'Трек - Исполнитель'."""
    hwnd = find_window()
    if not hwnd:
        return ""
    try:
        user32 = ctypes.windll.user32
        length = user32.GetWindowTextLengthW(hwnd)
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        return buffer.value or ""
    except Exception:
        return ""


def now_playing():
    """Что сейчас играет. Возвращает строку или ''."""
    title = window_title().strip()
    if not title:
        return ""
    for junk in ("Яндекс Музыка", "Yandex Music", "—", " - Яндекс Музыка"):
        title = title.replace(junk, " ")
    title = re.sub(r"\s{2,}", " ", title).strip(" -–—|")
    if len(title) < 2 or title.lower() in ("яндекс музыка", "yandex music"):
        return ""
    return title


def focus():
    """Выводит окно приложения на передний план."""
    hwnd = find_window()
    if not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        else:
            user32.ShowWindow(hwnd, 5)          # SW_SHOW
        # Windows не отдаёт фокус чужому процессу просто так -
        # приём с присоединением к потоку активного окна
        try:
            current = user32.GetWindowThreadProcessId(
                user32.GetForegroundWindow(), None)
            target = user32.GetWindowThreadProcessId(hwnd, None)
            if current != target:
                user32.AttachThreadInput(current, target, True)
                user32.SetForegroundWindow(hwnd)
                user32.AttachThreadInput(current, target, False)
            else:
                user32.SetForegroundWindow(hwnd)
        except Exception:
            user32.SetForegroundWindow(hwnd)
        time.sleep(0.35)
        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


def launch(wait=True):
    """Запускает только клиент, выбранный в настройках.

    Не используем общий URI или стандартные пути как запасной вариант:
    это могло бы незаметно подменить выбранное «Солнышко».
    """
    модуль = _music_module()
    if модуль is None:
        return False
    try:
        return bool(модуль.launch(wait=wait))
    except Exception as exc:
        return _note(f"Не удалось запустить выбранное приложение: {exc}")


# ============================ ГРОМКОСТЬ ============================

def _related_pids():
    """
    PID-ы приложения вместе с дочерними и родительскими процессами.
    Яндекс Музыка построена на Electron: звук воспроизводит не главный
    процесс, а дочерний рендерер, поэтому искать надо по всему дереву.
    """
    pids = set(_pids())
    if psutil is None or not pids:
        return pids
    extended = set(pids)
    for pid in list(pids):
        try:
            process = psutil.Process(pid)
        except Exception:
            continue
        try:
            for child in process.children(recursive=True):
                extended.add(child.pid)
        except Exception:
            pass
        try:
            parent = process.parent()
            if parent:
                name = (parent.name() or "").lower()
                # поднимаемся к родителю, только если он тоже "музыкальный"
                if any(hint in name for hint in PROCESS_HINTS):
                    extended.add(parent.pid)
                    for child in parent.children(recursive=True):
                        extended.add(child.pid)
        except Exception:
            pass
    return extended


def _sessions():
    """
    Аудиосессии Яндекс Музыки в микшере Windows.
    Ищем по всему дереву процессов: у Electron-приложений звуковая сессия
    обычно принадлежит дочернему процессу, а не главному окну.
    """
    loaded = _pycaw()
    if not loaded:
        return []
    # если пользователь закрепил приложение в настройках - работаем с ним
    chosen = target_app()
    if chosen:
        picked = _sessions_for(chosen)
        if picked:
            return picked
    AudioUtilities, ISimpleAudioVolume = loaded
    pids = _related_pids()
    # Если запущены обе Яндекс Музыки, по имени процесса их не различить
    # (доработанный клиент носит то же имя). Тогда доверяем только дереву
    # процессов выбранной программы, иначе громкость уедет не туда.
    строго = _chosen_pid() is not None
    found = []
    try:
        sessions = AudioUtilities.GetAllSessions()
    except Exception:
        return []

    for session in sessions:
        process = getattr(session, "Process", None)
        matched = False
        # 1) по дереву процессов
        try:
            if process is not None and process.pid in pids:
                matched = True
        except Exception:
            pass
        if строго and not matched:
            continue
        # 2) по имени процесса
        if not matched and process is not None:
            try:
                name = (process.name() or "").lower()
                if any(hint in name for hint in PROCESS_HINTS):
                    matched = True
            except Exception:
                pass
        # 3) по названию сессии в микшере
        if not matched:
            try:
                title = (session.DisplayName or "").lower()
                if any(hint in title for hint in WINDOW_HINTS):
                    matched = True
            except Exception:
                pass
        if matched:
            try:
                found.append(session._ctl.QueryInterface(ISimpleAudioVolume))
            except Exception:
                continue
    return found


def get_volume():
    """Текущая громкость приложения в процентах или None."""
    for control in _sessions():
        try:
            return int(round(control.GetMasterVolume() * 100))
        except Exception:
            continue
    return None


def set_volume(percent):
    """
    Ставит громкость приложения в процентах (0-100).
    Возвращает (успех, фактический_процент, режим),
    режим: "app" - приложение, "system" - общая громкость.
    """
    try:
        percent = int(round(float(percent)))
    except (TypeError, ValueError):
        return False, None, ""
    percent = max(0, min(100, percent))

    controls = _sessions()
    if controls:
        ok = False
        for control in controls:
            try:
                control.SetMasterVolume(percent / 100.0, None)
                if percent > 0:
                    control.SetMute(0, None)
                ok = True
            except Exception:
                continue
        if ok:
            return True, percent, "app"

    if set_system_volume(percent):
        return True, percent, "system"
    return False, None, ""


def change_volume(delta):
    """Меняет громкость приложения на delta процентов."""
    current = get_volume()
    if current is None:
        current = get_system_volume()
        if current is None:
            return False, None, ""
    return set_volume(current + delta)


def mute(state=True):
    controls = _sessions()
    if controls:
        for control in controls:
            try:
                control.SetMute(1 if state else 0, None)
            except Exception:
                continue
        return True
    return False


# --- общая громкость системы (запасной путь) ---

def _endpoint():
    if not IS_WINDOWS:
        return None
    try:
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        speakers = AudioUtilities.GetSpeakers()
        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        return cast(interface, POINTER(IAudioEndpointVolume))
    except Exception:
        return None


def get_system_volume():
    device = _endpoint()
    if device is None:
        return None
    try:
        return int(round(device.GetMasterVolumeLevelScalar() * 100))
    except Exception:
        return None


def set_system_volume(percent):
    percent = max(0, min(100, int(percent)))
    device = _endpoint()
    if device is not None:
        try:
            device.SetMasterVolumeLevelScalar(percent / 100.0, None)
            return True
        except Exception:
            pass
    return _system_volume_by_keys(percent)


def _system_volume_by_keys(percent):
    """Без pycaw: сбрасываем звук в 0 и добираем шагами по 2% (медиа-клавиши)."""
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        VK_UP, VK_DOWN = 0xAF, 0xAE
        for _ in range(50):                       # гарантированно до нуля
            user32.keybd_event(VK_DOWN, 0, 0, 0)
            user32.keybd_event(VK_DOWN, 0, 2, 0)
        for _ in range(int(round(percent / 2.0))):
            user32.keybd_event(VK_UP, 0, 0, 0)
            user32.keybd_event(VK_UP, 0, 2, 0)
        return True
    except Exception:
        return False


# ============================ УПРАВЛЕНИЕ ============================

def _tap(keys):
    """Нажимает сочетание клавиш в окне приложения."""
    try:
        import skills
        if len(keys) == 1:
            return bool(skills.tap(keys[0]))
        return bool(skills.hotkey(*keys))
    except Exception as exc:
        return _note(f"клавиши недоступны: {exc}")


def _appcommand(action):
    """Медиа-команда прямо в окно - работает даже без фокуса."""
    hwnd = find_window()
    if not hwnd:
        return False
    codes = {"play_pause": 14, "play": 46, "pause": 47,
             "next": 11, "prev": 12, "stop": 13}
    code = codes.get(action)
    if code is None:
        return False
    try:
        ctypes.windll.user32.PostMessageW(hwnd, 0x0319, hwnd, (code & 0xFFFF) << 16)
        return True
    except Exception:
        return False


def play_pause():
    return _appcommand("play_pause") or (focus() and _tap(HOTKEYS["play_pause"]))


def play():
    return _appcommand("play") or play_pause()


def pause():
    return _appcommand("pause") or play_pause()


def next_track():
    return _appcommand("next") or (focus() and _tap(HOTKEYS["next"]))


def prev_track():
    return _appcommand("prev") or (focus() and _tap(HOTKEYS["prev"]))


def like():
    return focus() and _tap(HOTKEYS["like"])


def toggle_repeat():
    return focus() and _tap(HOTKEYS["repeat"])


def toggle_shuffle():
    return focus() and _tap(HOTKEYS["shuffle"])


# ============================ ПОИСК И ПЛЕЙЛИСТЫ ============================

def _type(text):
    try:
        import skills
        skills.type_text(text)
        return True
    except Exception as exc:
        return _note(f"ввод текста не удался: {exc}")


def search(query, autoplay=True, in_browser=False):
    """
    Ищет трек/исполнителя. По умолчанию - в приложении.
    Браузер используется, только если явно попросили (in_browser=True)
    или приложение вообще не удалось запустить.
    """
    query = (query or "").strip()
    if not query:
        return False

    if in_browser:
        return _open_web("https://music.yandex.ru/search?text="
                         f"{urllib.parse.quote_plus(query)}")

    if not is_running():
        if not launch():
            return _note("приложение не найдено")
    if not focus():
        return _note("не удалось вывести окно приложения")

    if not _tap(HOTKEYS["search"]):
        return False
    time.sleep(0.6)                    # ждём открытия поля поиска
    _clear_and_type(query)
    time.sleep(1.5)                    # ждём подсказки поиска
    _tap(("enter",))
    if autoplay:
        time.sleep(1.8)                # ждём загрузку результатов
        _play_first_result()
    return True


def _clear_and_type(text):
    """
    Очищает поле поиска и вводит запрос.
    Ctrl+A здесь применять НЕЛЬЗЯ: если фокус не попал в поле ввода,
    приложение выделяет весь список треков на странице. Поэтому чистим
    поле безопасно - клавишей Delete с зажатым Shift+End, а если поле
    пустое, эти нажатия просто ничего не делают.
    """
    try:
        import skills
        skills.tap("end")                 # курсор в конец строки
        time.sleep(0.1)
        skills.hotkey("shift", "home")    # выделить только текст поля
        time.sleep(0.1)
        skills.tap("delete")              # удалить выделенное
        time.sleep(0.15)
    except Exception:
        pass
    _type(text)


def _play_first_result():
    """Enter в результатах открывает первый трек; пробуем его запустить."""
    try:
        import skills
        time.sleep(0.3)
        skills.tap("enter")
        return True
    except Exception:
        return False


def play_track(query, in_browser=False):
    """«Найди трек Кольщик» - ищет и включает."""
    return search(query, autoplay=True, in_browser=in_browser)


def _open_web(url):
    try:
        webbrowser.open(url)
        return True
    except Exception:
        return False


# --- свои плейлисты ---

BUILTIN_PLAYLISTS = {
    "моя волна": "https://music.yandex.ru/my-wave",
    "волна": "https://music.yandex.ru/my-wave",
    "мне нравится": "https://music.yandex.ru/users/me/playlists/3",
    "любимое": "https://music.yandex.ru/users/me/playlists/3",
    "любимые": "https://music.yandex.ru/users/me/playlists/3",
    "мои плейлисты": "https://music.yandex.ru/users/me/playlists",
    "плейлист дня": "https://music.yandex.ru/users/me/playlists/1003",
    "дежавю": "https://music.yandex.ru/users/me/playlists/1004",
    "премьера": "https://music.yandex.ru/users/me/playlists/1001",
    "тайник": "https://music.yandex.ru/users/me/playlists/1005",
}


def saved_playlists():
    """Плейлисты, сохранённые пользователем в настройках."""
    try:
        import config
        data = config.get("playlists") or {}
        if isinstance(data, dict):
            return {str(k).lower().strip(): str(v) for k, v in data.items()}
    except Exception:
        pass
    return {}


def find_playlist_url(name):
    """Ищет ссылку на плейлист: сначала свои, потом встроенные."""
    key = (name or "").lower().strip()
    if not key:
        return None
    saved = saved_playlists()
    if key in saved:
        return saved[key]
    if key in BUILTIN_PLAYLISTS:
        return BUILTIN_PLAYLISTS[key]
    # частичное совпадение среди своих
    for stored, url in saved.items():
        if key in stored or stored in key:
            return url
    for stored, url in BUILTIN_PLAYLISTS.items():
        if key in stored or stored in key:
            return url
    return None


def open_playlist(name, in_browser=False):
    """
    Запускает плейлист.
    Порядок: сохранённая ссылка (в приложении) -> поиск в приложении.
    В браузер уходим, только если попросили явно.
    Возвращает (успех, способ): "link" | "search" | "browser".
    """
    name = (name or "").strip()
    if not name:
        return False, ""

    url = find_playlist_url(name)

    if in_browser:
        target = url or ("https://music.yandex.ru/search?text="
                         f"{urllib.parse.quote_plus(name)}&type=playlists")
        return (_open_web(target), "browser")

    if url:
        # Ссылку отдаём самому приложению: оно зарегистрировано как
        # обработчик своих ссылок и откроет плейлист внутри себя.
        if _open_in_app(url):
            return True, "link"
        if _open_web(url):
            return True, "browser"
        return False, ""

    # своей ссылки нет - ищем плейлист внутри приложения
    if search(name, autoplay=True):
        return True, "search"
    return False, ""


def _open_in_app(url):
    """
    Открывает ссылку Яндекс Музыки внутри приложения, а не в браузере.
    Приложение регистрирует протокол yandexmusic:// - через него ссылка
    уходит в уже запущенное окно.
    """
    if not IS_WINDOWS:
        return False
    if not is_running():
        launch()
    deep = _to_deeplink(url)
    for target in ([deep] if deep else []):
        try:
            os.startfile(target)
            time.sleep(1.0)
            return True
        except Exception:
            continue
    return False


def _to_deeplink(url):
    """https://music.yandex.ru/users/me/playlists/3 -> yandexmusic://..."""
    url = (url or "").strip()
    if url.startswith("yandexmusic:"):
        return url
    match = re.search(r"music\.yandex\.[a-z]+/(.+)$", url, re.IGNORECASE)
    if not match:
        return None
    return "yandexmusic://" + match.group(1)


def add_playlist(name, url):
    """Сохраняет плейлист пользователя."""
    name = (name or "").lower().strip()
    url = (url or "").strip()
    if not name:
        return False, "Нужно название плейлиста."
    if not url.startswith("http"):
        return False, "Ссылка должна начинаться с http."
    try:
        import config
        data = dict(config.get("playlists") or {})
        data[name] = url
        config.set_value("playlists", data)
        return True, f"Плейлист «{name}» сохранён."
    except Exception as exc:
        return False, f"Не удалось сохранить: {exc}"


def remove_playlist(name):
    name = (name or "").lower().strip()
    try:
        import config
        data = dict(config.get("playlists") or {})
        if name not in data:
            return False, "Такого плейлиста нет в списке."
        data.pop(name)
        config.set_value("playlists", data)
        return True, f"Плейлист «{name}» удалён."
    except Exception as exc:
        return False, f"Не удалось удалить: {exc}"


# ============================ ВЫБОР ПРИЛОЖЕНИЯ ============================

def list_audio_apps():
    """
    Все приложения, которые сейчас есть в микшере громкости Windows.
    Возвращает список словарей: name, pid, volume, muted, active, is_music.
    """
    loaded = _pycaw()
    if not loaded:
        return []
    AudioUtilities, ISimpleAudioVolume = loaded
    music_pids = _related_pids()
    apps = []
    seen = set()
    try:
        sessions = AudioUtilities.GetAllSessions()
    except Exception:
        return []

    for session in sessions:
        process = getattr(session, "Process", None)
        name, pid = "", None
        try:
            if process is not None:
                name = process.name() or ""
                pid = process.pid
        except Exception:
            pass
        if not name:
            try:
                name = session.DisplayName or ""
            except Exception:
                name = ""
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)

        volume, muted = None, False
        try:
            control = session._ctl.QueryInterface(ISimpleAudioVolume)
            volume = int(round(control.GetMasterVolume() * 100))
            muted = bool(control.GetMute())
        except Exception:
            pass
        active = False
        try:
            active = session.State == 1          # AudioSessionStateActive
        except Exception:
            pass
        apps.append({
            "name": name,
            "pid": pid,
            "volume": volume,
            "muted": muted,
            "active": active,
            "is_music": (pid in music_pids) or any(
                hint in key for hint in PROCESS_HINTS),
        })
    apps.sort(key=lambda item: (not item["is_music"], not item["active"],
                                item["name"].lower()))
    return apps


def target_app():
    """Имя приложения, которым управляем. Пусто = автоопределение."""
    try:
        import config
        return str(config.get("audio_target") or "").strip()
    except Exception:
        return ""


def set_target_app(name):
    """Закрепляет приложение для управления громкостью."""
    name = (name or "").strip()
    try:
        import config
        config.set_value("audio_target", name)
        return True, (f"Управляю громкостью «{name}»." if name
                      else "Приложение определяется автоматически.")
    except Exception as exc:
        return False, f"Не удалось сохранить: {exc}"


def _sessions_for(name):
    """Сессии микшера по точному имени приложения."""
    loaded = _pycaw()
    if not loaded or not name:
        return []
    AudioUtilities, ISimpleAudioVolume = loaded
    wanted = name.lower().strip()
    found = []
    try:
        for session in AudioUtilities.GetAllSessions():
            label = ""
            try:
                process = session.Process
                label = (process.name() if process else "") or ""
            except Exception:
                pass
            if not label:
                try:
                    label = session.DisplayName or ""
                except Exception:
                    label = ""
            if label.lower().strip() == wanted:
                try:
                    found.append(session._ctl.QueryInterface(ISimpleAudioVolume))
                except Exception:
                    continue
    except Exception:
        return []
    return found


def status():
    """Короткая сводка для окна и отладки."""
    return {
        "running": is_running(),
        "window": bool(find_window()),
        "volume": get_volume(),
        "system_volume": get_system_volume(),
        "pycaw": bool(_pycaw()),
        "track": now_playing(),
        "playlists": len(saved_playlists()),
        "target": target_app(),
        "sessions": len(_sessions()),
        "app": current_app_title() or "(переключатель не задействован)",
    }


def diagnose():
    """Подробная диагностика: что видит программа на этом компьютере."""
    print("=" * 58)
    print("  ЯНДЕКС МУЗЫКА - ДИАГНОСТИКА")
    print("=" * 58)

    if not IS_WINDOWS:
        print("Это не Windows - управление недоступно.")
        return

    print(f"\n0) Переключатель программ: {current_app_title() or 'не задействован'}")
    выбор = _chosen_app()
    if выбор:
        print(f"   Командую этой: PID {выбор.get('pid')} "
              f"{выбор.get('exe') or выбор.get('name')}")
    else:
        print("   Запущена одна Яндекс Музыка - командую ей.")
        print("   Переключатель нужен, только когда открыты обе.")

    print("\n1) Процессы:")
    if psutil is None:
        print("   psutil не установлен:  pip install psutil")
    else:
        rows = []
        for process in psutil.process_iter(["pid", "name", "exe"]):
            try:
                name = (process.info.get("name") or "")
                path = (process.info.get("exe") or "")
                haystack = f"{name} {path}".lower()
                if "music" in haystack or "музык" in haystack:
                    rows.append((process.info["pid"], name, path))
            except Exception:
                continue
        if rows:
            for pid, name, path in rows[:12]:
                print(f"   PID {pid:<7} {name}")
                if path:
                    print(f"              {path}")
        else:
            print("   Похожих процессов не найдено.")
    print(f"   Опознано моих PID: {sorted(_pids()) or 'нет'}")
    print(f"   С дочерними:       {sorted(_related_pids()) or 'нет'}")

    print("\n2) Окно:")
    hwnd = find_window()
    print(f"   HWND: {hwnd or 'не найдено'}")
    print(f"   Заголовок: {window_title() or '(пусто)'}")
    print(f"   Сейчас играет: {now_playing() or '(не определено)'}")

    print("\n3) Микшер громкости:")
    if not _pycaw():
        print("   pycaw не установлен:  pip install pycaw comtypes")
    else:
        try:
            from pycaw.pycaw import AudioUtilities
            names = []
            for session in AudioUtilities.GetAllSessions():
                try:
                    process = session.Process
                    label = process.name() if process else (session.DisplayName or "?")
                    names.append(f"{label} (pid {getattr(process, 'pid', '-')})")
                except Exception:
                    continue
            print(f"   Всего сессий: {len(names)}")
            for item in names[:15]:
                print(f"     - {item}")
        except Exception as exc:
            print(f"   Ошибка чтения микшера: {exc}")
        found = _sessions()
        print(f"   Сессий Яндекс Музыки найдено: {len(found)}")
        volume = get_volume()
        print(f"   Громкость приложения: "
              f"{str(volume) + '%' if volume is not None else 'недоступна'}")
    print(f"   Общая громкость системы: {get_system_volume()}")

    print("\n4) Итог:")
    print(f"   Приложение запущено: {'да' if is_running() else 'НЕТ'}")
    if is_running() and _pycaw() and not _sessions():
        print("   Приложение найдено, но звуковой сессии нет.")
        print("   Включите воспроизведение - Windows создаёт сессию,")
        print("   только когда приложение реально играет звук.")
    print("=" * 58)


if __name__ == "__main__":
    import sys
    if "--full" in sys.argv or "-f" in sys.argv:
        diagnose()
    else:
        print("Яндекс Музыка - проверка")
        info = status()
        for key, value in info.items():
            print(f"  {key:14} {value}")
        if not info["pycaw"]:
            print("\n  Точная громкость приложения недоступна.")
            print("  Установите:  pip install pycaw comtypes")
        print("\n  Подробная диагностика:  python yandex_music.py --full")
