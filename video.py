# -*- coding: utf-8 -*-
"""
============================================================
 ВИДЕО В БРАУЗЕРЕ - отдельный модуль управления
============================================================

Задача: понять, что где-то во вкладке играет видео (YouTube, VK Видео,
Rutube, Twitch, онлайн-кинотеатр или просто ролик на любом сайте),
и поставить его на паузу или снова запустить.

Работает, даже если браузер свёрнут или вы сейчас в другой программе.

Как устроено - три способа, от самого надёжного к запасному:

  1. ЛЕНТА ВОСПРОИЗВЕДЕНИЯ WINDOWS (SMTC).
     Это та самая панелька, которая всплывает при нажатии кнопки
     громкости: название ролика и кнопки «пауза/дальше». Браузеры сами
     сообщают туда, что играет. Отсюда мы точно узнаём и состояние
     («играет» или «пауза»), и название, и можем нажать паузу штатно.

  2. ЗВУК ПРОГРАММЫ.
     Если лента ничего не знает, смотрим, какая программа реально
     выводит звук. Тут важная тонкость: браузер работает несколькими
     процессами, и звук идёт из отдельного дочернего процесса, а окно
     принадлежит главному. Поэтому звук сопоставляем со всем семейством
     процессов браузера, а не с одним.

  3. ЗАГОЛОВОК ОКНА.
     Последний рубеж: если звука нет (например, ролик приглушён),
     ищем окно, в названии которого виден видеосайт или таймкод.

Нажатие тоже идёт лесенкой: сначала штатная кнопка ленты, затем
медиакоманда прямо в окно браузера, и лишь в крайнем случае - пробел.

Проверить работу можно прямо из консоли:
    python video.py            - показать, что нашлось
    python video.py пауза      - поставить на паузу
    python video.py играть     - продолжить
"""

import os
import re
import sys
import time

IS_WINDOWS = os.name == "nt"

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


# ==================== НАСТРОЙКИ ====================

# Браузеры, в которых ищем видео.
BROWSERS = {
    "chrome.exe", "msedge.exe", "browser.exe", "firefox.exe", "opera.exe",
    "opera_gx.exe", "brave.exe", "vivaldi.exe", "arc.exe", "zen.exe",
    "yandex.exe", "chromium.exe", "waterfox.exe", "librewolf.exe",
    "thorium.exe", "ungoogled-chromium.exe", "maxthon.exe", "tor.exe",
}

# По этим словам в названии вкладки видно, что открыто видео.
SITE_MARKERS = (
    "youtube", "ютуб", "youtu.be",
    "vk видео", "vk video", "vkvideo", "вконтакте", "vk.com", "vkplay",
    "rutube", "рутуб",
    "twitch", "твич",
    "кинопоиск", "kinopoisk", "okko", "окко", "ivi", "иви",
    "premier", "wink", "start.ru", "netflix", "нетфликс", "amediateka",
    "дзен", "dzen", "zen.yandex",
    "rumble", "dailymotion", "vimeo", "coub", "tiktok", "тикток",
    "плеер", "player", "смотреть онлайн", "трейлер", "серия", "сезон",
    "фильм", "аниме", "anime", "мультфильм", "видео", "video", "стрим",
)

# Приложения ленты воспроизведения, которые точно являются браузером.
# Внимание: сюда попадают не всегда понятные имена. Браузеры часто
# сообщают о себе кодом, например "Chrome.AI6Y5TE6AH3DDYXV66D2XOWVLA"
# или "308046B0AF4A39CB" (так представляется Firefox), а Яндекс Браузер
# может назваться совсем иначе. Поэтому список используется только для
# распознавания «своих», а не для отсева чужих.
SMTC_BROWSER_HINTS = (
    "chrome", "msedge", "edge", "firefox", "opera", "brave", "vivaldi",
    "yandex", "browser", "arc", "zen", "chromium", "tor", "308046b0af4a39cb",
)

# Плееры, которые НЕ являются браузером: их трогать не надо.
# Именно по этому списку идёт отсев - всё остальное считаем видео
# в браузере. Так Яндекс Браузер и прочие с непонятным именем
# больше не теряются.
SMTC_SKIP = (
    "spotify", "yandexmusic", "yandex music", "яндекс музыка",
    "vlc", "aimp", "foobar", "winamp", "musicbee", "itunes", "zune",
    "groove", "zunemusic", "mediaplayer", "wmplayer", "potplayer",
    "mpc-hc", "mpc-be", "kmplayer", "deezer", "tidal", "soundcloud",
    "telegram", "discord", "steam", "vkmusic", "vk music",
)

# Время в заголовке окна: «(12:34)» или «1:02 / 5:00».
TIME_IN_TITLE = re.compile(r"\(\d+:\d+\)|\d+:\d+\s*/\s*\d+:\d+|▶|►")

WM_APPCOMMAND = 0x319
APPCOMMAND_PLAY_PAUSE = 14
APPCOMMAND_PLAY = 46
APPCOMMAND_PAUSE = 47

# Сколько ждать, пока браузер отреагирует на команду.
REACTION_DELAY = 0.45


# ==================== 1. ЛЕНТА ВОСПРОИЗВЕДЕНИЯ WINDOWS ====================

def _load_smtc():
    """
    Подключает системную ленту воспроизведения.

    Библиотека существует в двух видах, поэтому пробуем оба:
      winrt.*  - современная, поддерживает Python 3.13/3.14 (рекомендуется);
      winsdk.* - старая, заброшена, работает только до Python 3.12.
    Если не установлена ни одна - вернём None, и модуль перейдёт
    к определению по звуку.
    """
    for module in ("winrt.windows.media.control",
                   "winsdk.windows.media.control"):
        try:
            imported = __import__(module, fromlist=["x"])
            manager = getattr(
                imported,
                "GlobalSystemMediaTransportControlsSessionManager", None)
            if manager is not None:
                _init_winrt_apartment()
                return manager
        except Exception:
            continue
    return None


def _init_winrt_apartment():
    """
    Новая библиотека winrt требует, чтобы поток был подготовлен для
    работы с системными объектами. Делается один раз и молча.
    """
    if getattr(_init_winrt_apartment, "_done", False):
        return
    try:
        from winrt import system as winrt_system
        winrt_system.init_apartment()
    except Exception:
        pass
    _init_winrt_apartment._done = True


def _run_async(coroutine, timeout=3.0):
    """
    Системные вызовы асинхронные, а ассистент работает обычным кодом.
    Выполняем и ждём результат, не мешая остальной программе.
    """
    import asyncio
    try:
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(
                asyncio.wait_for(coroutine, timeout=timeout))
        finally:
            try:
                loop.close()
            except Exception:
                pass
    except Exception:
        return None


def _smtc_sessions():
    """
    Все записи ленты воспроизведения, относящиеся к браузерам.
    Возвращает список словарей: приложение, состояние, название, сама запись.
    """
    manager_class = _load_smtc()
    if manager_class is None:
        return []

    async def collect():
        manager = await manager_class.request_async()
        found = []
        try:
            sessions = manager.get_sessions()
        except Exception:
            return found
        for session in sessions:
            try:
                app = (session.source_app_user_model_id or "").lower()
                # Отсеиваем только музыкальные плееры. Всё остальное
                # считаем браузером: имена там бывают нечитаемые
                # (коды вида "Chrome.AI6Y5..."), и по ним браузер
                # опознать нельзя - так терялся Яндекс Браузер.
                if any(skip in app for skip in SMTC_SKIP):
                    continue
                info = session.get_playback_info()
                status = int(getattr(info, "playback_status", 0))
                title = ""
                try:
                    props = await session.try_get_media_properties_async()
                    title = (getattr(props, "title", "") or "")
                except Exception:
                    pass
                found.append({
                    "app": app,
                    # 4 - играет, 5 - пауза (так их нумерует Windows)
                    "playing": status == 4,
                    "status": status,
                    "title": title,
                    "session": session,
                })
            except Exception:
                continue
        return found

    result = _run_async(collect())
    return result or []


def _smtc_all_raw():
    """
    Все записи ленты воспроизведения без отбора - для диагностики.
    Возвращает список: (имя приложения, код состояния, название).
    """
    manager_class = _load_smtc()
    if manager_class is None:
        return []

    async def collect():
        manager = await manager_class.request_async()
        rows = []
        try:
            sessions = manager.get_sessions()
        except Exception:
            return rows
        for session in sessions:
            try:
                app = (session.source_app_user_model_id or "").lower()
                status = int(getattr(session.get_playback_info(),
                                     "playback_status", 0))
                title = ""
                try:
                    props = await session.try_get_media_properties_async()
                    title = getattr(props, "title", "") or ""
                except Exception:
                    pass
                rows.append((app, status, title))
            except Exception:
                continue
        return rows

    return _run_async(collect()) or []


def _smtc_command(session, action):
    """Нажимает штатную кнопку ленты: пауза, играть или переключить."""
    async def press():
        if action == "pause":
            return await session.try_pause_async()
        if action == "play":
            return await session.try_play_async()
        return await session.try_toggle_play_pause_async()
    return bool(_run_async(press()))


# ==================== 2. ЗВУК ПРОГРАММЫ ====================

def _sounding_pids():
    """
    Какие процессы прямо сейчас реально выводят звук.

    Windows ведёт список звуковых сессий. У играющей сессия активна,
    а счётчик громкости показывает ненулевой уровень - значит звук идёт
    на самом деле, а не просто программа держит устройство открытым.
    """
    if not IS_WINDOWS:
        return set()
    loud = set()
    try:
        from comtypes import CoInitialize, CoUninitialize
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
    except Exception:
        return loud
    try:
        CoInitialize()
    except Exception:
        pass
    try:
        for session in AudioUtilities.GetAllSessions():
            try:
                if session.Process is None:
                    continue
                if getattr(session, "State", 0) != 1:
                    continue
                meter = session._ctl.QueryInterface(IAudioMeterInformation)
                if meter.GetPeakValue() > 0.0005:
                    loud.add(session.Process.pid)
            except Exception:
                continue
    except Exception:
        pass
    finally:
        try:
            CoUninitialize()
        except Exception:
            pass
    return loud


# Перебор всех процессов Windows занимает заметное время (десятки
# миллисекунд, а на слабом ноутбуке - сотни). За одну команду «пауза» он
# раньше вызывался по три-четыре раза, и видео останавливалось с задержкой.
# Держим результат секунду: за это время состав процессов не меняется.
_СЕМЕЙСТВА_КОГДА = -1e9
_СЕМЕЙСТВА_ЗНАЧЕНИЕ = {}
_СЕМЕЙСТВА_ЖИЗНЬ = 1.0


def _browser_families(свежие=False):
    """
    Собирает браузеры целиком, со всеми служебными процессами.

    Это ключевой момент. Браузер работает не одним процессом: отдельно
    вкладки, отдельно звук. Окно принадлежит главному процессу, а звук
    идёт из дочернего. Если сравнивать их напрямую, совпадений не будет
    никогда и видео всегда будет выглядеть остановленным.

    Возвращает: {номер главного процесса: множество номеров всей семьи}.
    Результат запоминается на секунду (свежие=True - пересчитать сразу).
    """
    global _СЕМЕЙСТВА_КОГДА, _СЕМЕЙСТВА_ЗНАЧЕНИЕ
    сейчас = time.monotonic()
    if (not свежие and _СЕМЕЙСТВА_ЗНАЧЕНИЕ
            and сейчас - _СЕМЕЙСТВА_КОГДА < _СЕМЕЙСТВА_ЖИЗНЬ):
        return _СЕМЕЙСТВА_ЗНАЧЕНИЕ
    families = {}
    if psutil is None:
        return families
    try:
        processes = {}
        for proc in psutil.process_iter(["pid", "name", "ppid"]):
            try:
                processes[proc.info["pid"]] = (
                    (proc.info["name"] or "").lower(), proc.info["ppid"])
            except Exception:
                continue
    except Exception:
        return families

    def root_of(pid, depth=0):
        """Поднимаемся к главному процессу браузера."""
        name, parent = processes.get(pid, ("", None))
        if depth > 12 or parent is None:
            return pid if name in BROWSERS else None
        parent_name = processes.get(parent, ("", None))[0]
        if parent_name in BROWSERS:
            return root_of(parent, depth + 1)
        return pid if name in BROWSERS else None

    for pid, (name, _) in processes.items():
        if name not in BROWSERS:
            continue
        root = root_of(pid) or pid
        families.setdefault(root, set()).add(pid)
        families[root].add(root)
    _СЕМЕЙСТВА_ЗНАЧЕНИЕ = families
    _СЕМЕЙСТВА_КОГДА = time.monotonic()
    return families


# ==================== 3. ОКНА БРАУЗЕРА ====================

def _window_title(hwnd):
    """Название окна по его номеру."""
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


def _looks_like_video(title):
    """Похоже ли название вкладки на видео."""
    low = (title or "").lower()
    return (any(mark in low for mark in SITE_MARKERS)
            or bool(TIME_IN_TITLE.search(title or "")))


def _browser_windows():
    """
    Все видимые окна браузеров.
    Возвращает список: (номер окна, номер процесса, название, поверх_ли_всех).
    """
    if not IS_WINDOWS or ctypes is None or wintypes is None:
        return []
    user32 = ctypes.windll.user32
    foreground = user32.GetForegroundWindow()
    families = _browser_families()
    all_pids = set()
    for family in families.values():
        all_pids |= family
    if not all_pids:
        return []

    windows = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def collect(hwnd, _):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in all_pids:
                return True
            title = _window_title(hwnd)
            if not title:
                return True
            windows.append((hwnd, pid.value, title, hwnd == foreground))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(collect, 0)
    except Exception:
        return []
    return windows


def _family_of(pid, families):
    """Всё семейство процессов браузера, которому принадлежит окно."""
    for root, family in families.items():
        if pid in family:
            return family
    return {pid}


# ==================== ГЛАВНОЕ: ЧТО СЕЙЧАС С ВИДЕО ====================

def find_video(sessions=None):
    """
    Ищет видео в браузере и рассказывает, что с ним.

    Возвращает словарь:
        found   - нашли ли видео вообще
        playing - играет ли прямо сейчас
        title   - название ролика или вкладки
        source  - каким способом определили ("лента", "звук", "заголовок")
        hwnd    - окно браузера (для нажатия команд)
        session - запись ленты воспроизведения, если есть
    """
    empty = {"found": False, "playing": False, "title": "",
             "source": "", "hwnd": None, "session": None, "sure": False}
    if not IS_WINDOWS:
        return empty

    # --- способ 1: лента воспроизведения ---
    # Окна собираем ОДИН раз: раньше список окон перебирался дважды за
    # вызов, а вызывался find_video по несколько раз на одну команду.
    if sessions is None:
        sessions = _smtc_sessions()
    windows = _browser_windows()
    # Если браузеров на экране нет вовсе, лента наверняка рассказывает
    # про какую-то другую программу - лучше ей не верить.
    if sessions and not windows:
        sessions = [s for s in sessions
                    if any(hint in s["app"] for hint in SMTC_BROWSER_HINTS)]
    if sessions:
        # играющая запись важнее, чем стоящая на паузе
        sessions.sort(key=lambda item: 0 if item["playing"] else 1)
        best = sessions[0]
        hwnd = None
        # ищем окно с тем же названием, чтобы было куда слать запасные команды
        title_low = (best["title"] or "").lower()
        for window_hwnd, _pid, title, _front in windows:
            if title_low and title_low[:24] in title.lower():
                hwnd = window_hwnd
                break
        if hwnd is None and windows:
            video_windows = [w for w in windows if _looks_like_video(w[2])]
            pick = video_windows or windows
            pick.sort(key=lambda w: 0 if w[3] else 1)
            hwnd = pick[0][0]
        return {"found": True, "playing": best["playing"],
                "title": best["title"], "source": "лента",
                "hwnd": hwnd, "session": best["session"], "sure": True}

    # --- способ 2: по звуку ---
    if not windows:
        return empty
    families = _browser_families()
    loud = _sounding_pids()
    if loud:
        for hwnd, pid, title, front in sorted(
                windows, key=lambda w: 0 if w[3] else 1):
            if _family_of(pid, families) & loud:
                return {"found": True, "playing": True, "title": title,
                        "source": "звук", "hwnd": hwnd, "session": None,
                        "sure": True}

    # --- способ 3: по названию вкладки ---
    video_windows = [w for w in windows if _looks_like_video(w[2])]
    if video_windows:
        video_windows.sort(key=lambda w: 0 if w[3] else 1)
        hwnd, _pid, title, _front = video_windows[0]
        # Состояние по заголовку определить нельзя: у играющего и
        # поставленного на паузу ролика название вкладки одинаковое.
        # Поэтому честно помечаем "sure": False - точно не знаем.
        return {"found": True, "playing": False, "title": title,
                "source": "заголовок", "hwnd": hwnd, "session": None,
                "sure": False}

    return empty


def state():
    """
    Коротко о том, что с видео:
        "playing" - точно играет;
        "paused"  - точно на паузе;
        "unknown" - видео открыто, но играет оно или нет, не видно;
        ""        - видео не нашлось.
    """
    info = find_video()
    if not info["found"]:
        return ""
    if not info.get("sure"):
        return "unknown"
    return "playing" if info["playing"] else "paused"


def is_playing():
    """Играет ли сейчас видео в браузере."""
    return state() == "playing"


def describe():
    """Понятная строка о том, что нашлось - для журнала и проверки."""
    info = find_video()
    if not info["found"]:
        return "Видео в браузере не найдено."
    if info.get("sure"):
        what = "играет" if info["playing"] else "на паузе"
    else:
        what = "найдено (играет или нет - точно не видно)"
    title = info["title"] or "без названия"
    return f"Видео {what}: {title} (определено по: {info['source']})"


# ==================== НАЖАТИЕ ====================

def _send_appcommand(hwnd, command):
    """Шлёт медиакоманду прямо в окно браузера - работает и свёрнутым."""
    try:
        lparam = (command & 0xFFFF) << 16
        ctypes.windll.user32.PostMessageW(hwnd, WM_APPCOMMAND, hwnd, lparam)
        return True
    except Exception:
        return False


VK_MEDIA_PLAY_PAUSE = 0xB3
VK_MEDIA_STOP = 0xB2
KEYEVENTF_KEYUP = 0x0002


def _tap_media_key(code=VK_MEDIA_PLAY_PAUSE):
    """
    Нажимает настоящую кнопку «пауза» на клавиатуре (ту, что есть на
    мультимедийных клавишах). Windows сама доставит её тому, кто сейчас
    играет - это выручает на сайтах вроде Rutube, которые не отвечают
    на команду, посланную прямо в окно.

    Фокус при этом никуда не переводится: вы можете работать в другой
    программе, видео всё равно остановится.
    """
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(code, 0, 0, 0)
        time.sleep(0.05)
        user32.keybd_event(code, 0, KEYEVENTF_KEYUP, 0)
        return True
    except Exception:
        return False


def _press_space(hwnd):
    """
    Крайний случай: пробел в окне браузера.
    Фокус возвращаем туда, где он был, чтобы не мешать работе.
    """
    try:
        import skills
    except Exception:
        return False
    try:
        user32 = ctypes.windll.user32
        previous = user32.GetForegroundWindow()
        if hwnd != previous:
            if not skills._force_focus(hwnd):
                return False
            time.sleep(0.15)
        ok = skills.tap("space")
        if hwnd != previous and previous:
            time.sleep(0.15)
            skills._force_focus(previous)
        return bool(ok)
    except Exception:
        return False


def _музыка_играет():
    """
    Играет ли сейчас музыка в отдельном плеере (Яндекс Музыка, Spotify...).

    Это защита от главной беды: Windows отдаёт «глобальную» мультимедийную
    кнопку тому, кто реально выводит звук. Если в этот момент играет музыка,
    кнопка ставила на паузу МУЗЫКУ, а не видео - со стороны это выглядело
    так: «сначала остановилась музыка, а потом кое-что произошло с видео».
    """
    for app, status, _title in _smtc_all_raw():
        if status == 4 and any(skip in app for skip in SMTC_SKIP):
            return True
    return False


def _быстро_играет(session=None):
    """
    Дешёвая проверка «ролик сейчас играет?» - без полного поиска видео.

    Нужна сразу после нажатия: ждать фиксированные полсекунды и каждый раз
    заново сканировать процессы и звук - это и была основная задержка.
    Возвращает True/False или None, если понять не удалось.
    """
    if session is not None:
        try:
            status = int(getattr(session.get_playback_info(),
                                 "playback_status", 0))
            return status == 4
        except Exception:
            pass
    loud = _sounding_pids()
    if not loud:
        return False
    families = _browser_families()
    все = set()
    for family in families.values():
        все |= family
    if not все:
        return None
    return bool(все & loud)


def _дождаться_смены(session, было, предел=None, sure=True):
    """
    Ждёт, пока состояние ролика правда изменится.

    Опрос каждые 80 мс вместо «поспать полсекунды и поверить на слово»:
    обычно ответ приходит за 0.1-0.2 с, а не за 0.45 с.
    Если состояние определить нечем (видео нашли только по заголовку
    вкладки), сравнивать нечего - просто короткая пауза.
    """
    предел = REACTION_DELAY if предел is None else предел
    if not sure:
        time.sleep(min(предел, 0.15))
        return False
    конец = time.monotonic() + предел
    while True:
        сейчас = _быстро_играет(session)
        if сейчас is not None and сейчас != было:
            return True
        if time.monotonic() >= конец:
            return False
        time.sleep(0.08)


# Что модуль видел в последний раз. Нужно, чтобы главный модуль мог честно
# объяснить неудачу, не сканируя всё заново (это ещё полторы секунды).
_ПОСЛЕДНЕЕ = {}


def последнее():
    """Сведения о последнем поиске видео, без нового сканирования."""
    return dict(_ПОСЛЕДНЕЕ)


def control(action="toggle"):
    """
    Пауза, продолжение или переключение видео в браузере.

    action: "pause", "play" или "toggle".
    Возвращает True, если видео найдено и команда выполнена.

    Порядок нажатий - от самого адресного к самому общему, потому что общий
    достаётся тому, кто громче: сначала штатная кнопка ленты у этого самого
    ролика, потом команда в окно этого браузера, потом пробел в это окно,
    и только последним - глобальная мультимедийная кнопка, да и то лишь
    когда музыка молчит.
    """
    if action not in ("pause", "play", "toggle"):
        return False
    if not IS_WINDOWS:
        return False

    info = find_video()
    _ПОСЛЕДНЕЕ.clear()
    _ПОСЛЕДНЕЕ.update(info)
    if not info["found"]:
        return False

    было = info["playing"]
    # Точно ли мы знаем, что сейчас с роликом. Если состояние определено
    # только по названию вкладки, оно неизвестно: у играющего и стоящего
    # видео заголовок одинаковый.
    sure = info.get("sure", False)

    # Если состояние известно и нас просят то, что и так происходит -
    # ничего не трогаем. А вот когда состояние неизвестно, обязательно
    # действуем: молча отвечать "готово" нельзя.
    if sure:
        if action == "play" and было:
            return True
        if action == "pause" and not было:
            return True

    session = info["session"]

    # 1. Штатная кнопка ленты воспроизведения - адресно, только этому ролику.
    if session is not None and _smtc_command(session, action):
        if _дождаться_смены(session, было, sure=sure):
            return True
        # команда принята, но ролик не отозвался - пробуем дальше

    hwnd = info["hwnd"]

    # 2. Медиакоманда в окно этого браузера. Музыку не задевает.
    if hwnd:
        command = {"pause": APPCOMMAND_PAUSE,
                   "play": APPCOMMAND_PLAY,
                   "toggle": APPCOMMAND_PLAY_PAUSE}[action]
        if _send_appcommand(hwnd, command):
            if _дождаться_смены(session, было, sure=sure):
                return True
            # некоторые браузеры понимают только переключатель
            if action in ("pause", "play"):
                _send_appcommand(hwnd, APPCOMMAND_PLAY_PAUSE)
                if _дождаться_смены(session, было, sure=sure):
                    return True

    # 3. Пробел в окне браузера. Фокус возвращается на место.
    if hwnd and _press_space(hwnd):
        if _дождаться_смены(session, было, sure=sure):
            return True
        if not sure:
            # состояние неизвестно - нажатие и есть результат
            return True

    # 4. Глобальная мультимедийная кнопка. Windows доставит её тому, кто
    #    играет, поэтому жмём только если музыка молчит - иначе остановим
    #    музыку вместо видео. На сайтах вроде Rutube это часто единственный
    #    способ, который вообще срабатывает.
    if not _музыка_играет():
        if _tap_media_key():
            if _дождаться_смены(session, было, sure=sure):
                return True
            if not sure:
                return True

    return False


def pause():
    """Поставить видео на паузу."""
    return control("pause")


def play():
    """Продолжить видео."""
    return control("play")


def toggle():
    """Переключить: играет - остановить, стоит - запустить."""
    return control("toggle")


# ==================== ПРОВЕРКА ИЗ КОНСОЛИ ====================

def diagnose():
    """Показывает, что модуль видит. Помогает понять, чего не хватает."""
    print("=" * 58)
    print("  ПРОВЕРКА УПРАВЛЕНИЯ ВИДЕО")
    print("=" * 58)
    print(f"Windows: {'да' if IS_WINDOWS else 'нет (модуль работает только в Windows)'}")

    print("\n1. Лента воспроизведения Windows")
    if _load_smtc() is None:
        print("   НЕ ПОДКЛЮЧЕНА. Установите:")
        print("     pip install winrt-Windows.Media.Control")
        print("   (winsdk ставить НЕ нужно - он заброшен и требует")
        print("    Visual Studio для сборки)")
        print("   Без неё состояние определяется по звуку - менее точно.")
    else:
        сырые = _smtc_all_raw()
        if сырые:
            print("   все записи, что видит Windows:")
            for имя, статус, название in сырые:
                отсеян = any(skip in имя for skip in SMTC_SKIP)
                состояние = {4: "играет", 5: "пауза"}.get(статус, f"код {статус}")
                пометка = "  (это плеер, пропускаем)" if отсеян else ""
                print(f"     [{состояние}] {имя} - "
                      f"{название or 'без названия'}{пометка}")
        sessions = _smtc_sessions()
        if not sessions:
            print("   подходящих записей нет.")
            print("   Браузер сообщает о видео в ленту не всегда: некоторые")
            print("   сайты этого не делают. Тогда состояние определяется")
            print("   по звуку - это тоже надёжно.")
        else:
            print(f"   принято к работе записей: {len(sessions)}")

    print("\n2. Звук программ")
    try:
        loud = _sounding_pids()
        print(f"   pycaw подключён, звучащих процессов: {len(loud)}")
    except Exception:
        print("   pycaw НЕ подключён. Установите:  pip install pycaw comtypes")

    print("\n3. Окна браузеров")
    windows = _browser_windows()
    if not windows:
        print("   окон браузера не найдено")
    for hwnd, pid, title, front in windows:
        mark = " <- активное" if front else ""
        video = " [похоже на видео]" if _looks_like_video(title) else ""
        print(f"   {title[:58]}{video}{mark}")

    print("\n4. Скорость и музыка")
    начало = time.monotonic()
    find_video()
    print(f"   поиск видео: {time.monotonic() - начало:.2f} с")
    начало = time.monotonic()
    try:
        играет = _музыка_играет()
        print(f"   музыка: {'ИГРАЕТ (глобальную кнопку не жмём)' if играет else 'молчит'}"
              f"  ({time.monotonic() - начало:.2f} с)")
    except Exception as сбой:
        print(f"   музыка: не определить ({сбой})")

    print("\nИТОГ:", describe())
    print("=" * 58)


if __name__ == "__main__":
    argument = " ".join(sys.argv[1:]).strip().lower()
    if not argument:
        diagnose()
    elif argument in ("пауза", "стоп", "pause"):
        начало = time.monotonic()
        итог = pause()
        print(("Готово." if итог else "Видео не найдено.")
              + f"  ({time.monotonic() - начало:.2f} с)")
    elif argument in ("играть", "плей", "play", "продолжить"):
        начало = time.monotonic()
        итог = play()
        print(("Готово." if итог else "Видео не найдено.")
              + f"  ({time.monotonic() - начало:.2f} с)")
    elif argument in ("переключить", "toggle"):
        начало = time.monotonic()
        итог = toggle()
        print(("Готово." if итог else "Видео не найдено.")
              + f"  ({time.monotonic() - начало:.2f} с)")
    else:
        print("Как пользоваться:  python video.py [пауза|играть|переключить]")

