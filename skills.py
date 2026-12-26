# -*- coding: utf-8 -*-
"""
skills.py - руки Арсенала: файлы, корзина, время, погода, таймер, питание,
Яндекс Музыка, звонки и трансляция экрана в мессенджерах.
"""

import ctypes

try:
    import ctypes.wintypes as wintypes
except Exception:
    wintypes = None
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import webbrowser

try:
    import psutil
except Exception:
    psutil = None

try:
    import pyautogui

    pyautogui.PAUSE = 0
except Exception:
    pyautogui = None

IS_WINDOWS = sys.platform.startswith("win")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Arsenal/2.0"}
DEFAULT_CITY = "Сургут"

_geo_cache = {}

CITY_COORDS = {
    "сургут": (61.254, 73.396),
    "москва": (55.7558, 37.6173),
    "санкт-петербург": (59.9343, 30.3351),
    "екатеринбург": (56.8389, 60.6057),
    "новосибирск": (55.0084, 82.9357),
    "казань": (55.7879, 49.1233),
    "сочи": (43.5855, 39.7231),
    "тюмень": (57.1530, 65.5343),
}


def _speak(text):
    try:
        from listener import speak
        speak(text)
    except Exception:
        print(f"[Арсенал] {text}")


# ============================ КЛАВИШИ (WinAPI) ============================

VK = {
    "play_pause": 0xB3, "next": 0xB0, "prev": 0xB1, "stop": 0xB2,
    "mute": 0xAD, "vol_down": 0xAE, "vol_up": 0xAF,
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B,
    "enter": 0x0D, "esc": 0x1B, "tab": 0x09, "backspace": 0x08, "space": 0x20,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
}
for _index, _letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    VK[_letter.lower()] = 0x41 + _index

KEYEVENTF_KEYUP = 0x0002


def tap(key):
    code = VK.get(key)
    if IS_WINDOWS and code:
        try:
            ctypes.windll.user32.keybd_event(code, 0, 0, 0)
            ctypes.windll.user32.keybd_event(code, 0, KEYEVENTF_KEYUP, 0)
            return True
        except Exception:
            pass
    if pyautogui is not None:
        alias = {"play_pause": "playpause", "next": "nexttrack", "prev": "prevtrack",
                 "vol_up": "volumeup", "vol_down": "volumedown", "mute": "volumemute"}
        try:
            pyautogui.press(alias.get(key, key))
            return True
        except Exception:
            return False
    return False


def hotkey(*keys):
    codes = [VK.get(key) for key in keys]
    if IS_WINDOWS and all(codes):
        try:
            for code in codes:
                ctypes.windll.user32.keybd_event(code, 0, 0, 0)
            for code in reversed(codes):
                ctypes.windll.user32.keybd_event(code, 0, KEYEVENTF_KEYUP, 0)
            return True
        except Exception:
            pass
    if pyautogui is not None:
        try:
            pyautogui.hotkey(*keys)
            return True
        except Exception:
            return False
    return False


def type_text(text):
    if pyautogui is not None:
        try:
            pyautogui.typewrite(text, interval=0.01)
            return True
        except Exception:
            pass
    try:
        import pyperclip
        pyperclip.copy(text)
        return hotkey("ctrl", "v")
    except Exception:
        return False


# ============================ ОКНА ============================


def focus_window(keywords):
    if not IS_WINDOWS or wintypes is None:
        return False
    user32 = ctypes.windll.user32
    found = []
    keywords = [k.lower() for k in keywords if k]

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(handle, _param):
        if not user32.IsWindowVisible(handle):
            return True
        length = user32.GetWindowTextLengthW(handle)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(handle, buffer, length + 1)
        title = buffer.value.lower()
        if any(keyword in title for keyword in keywords):
            found.append(handle)
            return False
        return True

    try:
        user32.EnumWindows(callback, 0)
    except Exception:
        return False
    if not found:
        return False
    handle = found[0]
    try:
        user32.ShowWindow(handle, 9)
        user32.SetForegroundWindow(handle)
        time.sleep(0.35)
        return True
    except Exception:
        return False


# ============================ ФАЙЛЫ НА РАБОЧЕМ СТОЛЕ ============================


def desktop_path():
    if IS_WINDOWS:
        try:
            folder_id = ctypes.create_unicode_buffer("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}")
            guid = ctypes.create_string_buffer(16)
            ctypes.windll.ole32.CLSIDFromString(folder_id, guid)
            pointer = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(pointer)) == 0:
                path = pointer.value
                ctypes.windll.ole32.CoTaskMemFree(pointer)
                if path and os.path.isdir(path):
                    return path
        except Exception:
            pass
    profile = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    for candidate in (
            os.path.join(profile, "Desktop"),
            os.path.join(profile, "OneDrive", "Desktop"),
            os.path.join(profile, "OneDrive", "Рабочий стол"),
            os.path.join(profile, "Рабочий стол"),
    ):
        if os.path.isdir(candidate):
            return candidate
    return profile


_BAD_FILE_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _safe_name(name, fallback):
    name = _BAD_FILE_CHARS.sub("", name or "").strip(" .")
    name = re.sub(r"\s+", " ", name)
    return name[:120] or fallback


def _unique_path(folder, name, extension=""):
    candidate = os.path.join(folder, name + extension)
    index = 2
    while os.path.exists(candidate):
        candidate = os.path.join(folder, f"{name} {index}{extension}")
        index += 1
    return candidate


def create_desktop_item(cmd):
    desktop = desktop_path()
    text = " ".join(str(cmd or "").split())
    text = re.sub("(?i)(на рабочем столе|на рабочий стол|пожалуйста|арсенал)", " ", text)
    text = " ".join(text.split())
    lowered = text.lower()

    def extract(after_words):
        pattern = r"(?:" + "|".join(after_words) + r")\s+(?:с именем\s+|под названием\s+|названием\s+)?(.+)$"
        match = re.search(pattern, text, re.IGNORECASE)
        if not match:
            return ""
        return match.group(1).strip(" .,")

    if re.search(r"\bпапк", lowered):
        name = _safe_name(extract([r"папк\w*"]), "Новая папка")
        path = _unique_path(desktop, name)
        try:
            os.makedirs(path)
            return f"Создал папку {os.path.basename(path)} на рабочем столе, сэр."
        except Exception as exc:
            print(f"[Файлы] {exc}")
            return "Не удалось создать папку, сэр."

    if re.search(r"текстов|документ|файл|заметк|блокнот", lowered):
        name = _safe_name(extract([r"документ\w*", r"файл\w*", r"заметк\w*", r"блокнот"]), "Новый документ")
        name = re.sub(r"\.txt$", "", name, flags=re.IGNORECASE)
        if name.lower() in ("текстовый", "текстовый документ", ""):
            name = "Новый документ"
        path = _unique_path(desktop, name, ".txt")
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("")
            return f"Создал документ {os.path.basename(path)} на рабочем столе, сэр."
        except Exception as exc:
            print(f"[Файлы] {exc}")
            return "Не удалось создать документ, сэр."

    return "Не понял, что создать, сэр. Скажите: создай папку или создай текстовый документ."


# ============================ КОРЗИНА ============================


def empty_recycle_bin():
    if not IS_WINDOWS:
        return False
    try:
        result = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x07)
        return result in (0, -2147418113)
    except Exception as exc:
        print(f"[Корзина] {exc}")
        return False


# ============================ ГОРОД, ВРЕМЯ, ПОГОДА ============================

CITY_STOP_WORDS = [
    "сколько сейчас времени в городе", "сколько сейчас времени в", "сколько времени в городе",
    "сколько времени в", "который час в городе", "который час в", "какое время в городе",
    "какое время в", "текущее время в", "время в городе", "время в", "время во",
    "какое сегодня число в городе", "какое сегодня число в", "какое число в", "какая дата в",
    "какое сегодня число", "какой сегодня день", "какая сегодня дата", "сегодня число",
    "какая сейчас погода в городе", "какая сейчас погода в", "какая погода в городе",
    "какая погода в", "какая погода во", "какая сейчас погода во", "какая погода во",
    "погода в городе", "погода в", "погода во", "погоду в", "погоду во",
    "какая температура в городе", "какая температура в", "какая температура во",
    "температура в городе", "температура в", "температуру в",
    "сколько градусов в городе", "сколько градусов в", "сколько градусов во",
    "погода на улице", "какая температура на улице", "температура на улице",
    "погода", "температура", "погоду", "температуру", "время", "дата", "число", "сейчас",
    "сегодня", "город", "городе", "пожалуйста", "скажи", "подскажи", "расскажи",
]
CITY_STOP_WORDS.sort(key=len, reverse=True)

CITY_FORMS = {
    "москве": "Москва", "москва": "Москва", "питере": "Санкт-Петербург",
    "питер": "Санкт-Петербург", "санкт-петербурге": "Санкт-Петербург",
    "сургуте": "Сургут", "сургут": "Сургут", "екатеринбурге": "Екатеринбург",
    "новосибирске": "Новосибирск", "казани": "Казань", "сочи": "Сочи",
    "владивостоке": "Владивосток", "тюмени": "Тюмень", "челябинске": "Челябинск",
    "краснодаре": "Краснодар", "перми": "Пермь", "омске": "Омск", "уфе": "Уфа",
    "самаре": "Самара", "воронеже": "Воронеж", "волгограде": "Волгоград",
    "красноярске": "Красноярск", "иркутске": "Иркутск", "хабаровске": "Хабаровск",
    "якутске": "Якутск", "калининграде": "Калининград", "апшеронске": "Апшеронск",
    "нижнем новгороде": "Нижний Новгород", "ростове": "Ростов-на-Дону",
    "ростове-на-дону": "Ростов-на-Дону", "нью-йорке": "New York", "лондоне": "London",
    "париже": "Paris", "токио": "Tokyo", "берлине": "Berlin", "дубае": "Dubai",
    "пекине": "Beijing", "минске": "Minsk", "киеве": "Kyiv", "астане": "Astana",
    "алматы": "Almaty", "ташкенте": "Tashkent", "тбилиси": "Tbilisi",
    "ереване": "Yerevan", "баку": "Baku", "стамбуле": "Istanbul", "риме": "Rome",
    "мадриде": "Madrid", "лос-анджелесе": "Los Angeles", "чикаго": "Chicago",
}


def extract_city(cmd):
    text = (cmd or "").lower().replace("ё", "е").strip(" ?!.,")
    text = re.sub(r"^арсенал\s+", "", text)

    for stop_word in CITY_STOP_WORDS:
        text = text.replace(stop_word, " ")

    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^(в|во|на)\s+", "", text).strip()

    if not text or len(text) < 3:
        return ""

    if text in CITY_FORMS:
        return CITY_FORMS[text]
    for form, canonical in CITY_FORMS.items():
        if text == form or text.rstrip("еиуяа") == form.rstrip("еиуяа"):
            return canonical
    return text.title()


def geocode(city):
    key = city.lower().strip()
    if key in _geo_cache:
        return _geo_cache[key]

    # Сначала смотрим свой список городов России: он хранится прямо
    # в программе, поэтому работает всегда и мгновенно, даже когда
    # поиск городов в интернете недоступен.
    try:
        import weather
        found = weather.find_city(city)
        if found and found[1] is not None:
            name, latitude, longitude, _ = found
            result = (latitude, longitude, name, "auto")
            _geo_cache[key] = result
            return result
    except Exception:
        pass
    attempts = [city]
    if city.lower().endswith(("е", "и")):
        attempts.append(city[:-1])
    for attempt in attempts:
        try:
            url = (
                    "https://geocoding-api.open-meteo.com/v1/search?name="
                    + urllib.parse.quote(attempt)
                    + "&count=10&language=ru&format=json"
            )
            request = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(request, timeout=2) as response:
                data = json.loads(response.read().decode("utf-8"))
            results = data.get("results") or []
            if not results:
                continue
            best = None
            for item in results:
                if (item.get("name", "").lower() == attempt.lower()
                        and item.get("country_code", "").upper() == "RU"):
                    best = item
                    break
            if best is None:
                for item in results:
                    if item.get("country_code", "").upper() == "RU":
                        best = item
                        break
            if best is None:
                best = results[0]
            value = (
                best["latitude"], best["longitude"],
                best.get("name", city), best.get("timezone", "auto"),
            )
            _geo_cache[key] = value
            return value
        except Exception:
            continue
    _geo_cache[key] = None
    return None


def _fetch_current(latitude, longitude):
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={latitude}&longitude={longitude}"
        "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m"
        "&timezone=auto"
    )
    request = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(request, timeout=3) as response:
        return json.loads(response.read().decode("utf-8"))


WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
MONTHS = [
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]


def _plural(number, one, few, many):
    number = abs(int(number))
    if number % 10 == 1 and number % 100 != 11:
        return one
    if 2 <= number % 10 <= 4 and not 12 <= number % 100 <= 14:
        return few
    return many


_CLOCK = re.compile(
    r"(?P<time>который час|сколько (?:времени|время|часов)|какое время|"
    r"текущее время|точное время|время|время на часах|время на компьютере)"
    r"|(?P<date>какое число|число|какая дата|дата|сегодняшняя дата|"
    r"какой день(?: недели)?|день недели|какая сегодня дата)"
    r"|(?P<both>дата и время|время и дата|какая дата и время)"
)


def _clock_request(cmd):
    """Только целый вопрос о часах или дате. Город требует явного предлога."""
    text = re.sub(r"[.,?!:]+", " ", (cmd or "").lower().replace("ё", "е"))
    text = re.sub(r"\b(?:сейчас|сегодня|пожалуйста|у нас|у меня)\b", " ", text)
    text = " ".join(text.split())
    text = re.sub(r"^(?:арсенал )?(?:(?:подскажи|скажи|назови|покажи)(?: мне)? )?", "", text)
    direct = _CLOCK.fullmatch(text)
    if direct:
        return direct.lastgroup, ""
    parts = re.fullmatch(r"(.+?) (?:в|во) (?:городе )?([а-яa-z-]+(?: [а-яa-z-]+){0,3})", text)
    if not parts:
        return None
    match = _CLOCK.fullmatch(parts[1])
    if not match or parts[2].startswith(("интернете", "браузере", "поиске")):
        return None
    return match.lastgroup, CITY_FORMS.get(parts[2], parts[2].title())


def is_clock_request(cmd):
    return _clock_request(cmd) is not None


def get_time_and_date(cmd):
    mode, city = _clock_request(cmd) or ("time", "")
    wants_date = mode in ("date", "both")
    wants_time = mode in ("time", "both")

    moment = datetime.datetime.now()
    place = ""
    if city:
        location = geocode(city)
        if location is None:
            return f"Не смог найти город {city}, сэр."
        latitude, longitude, name, _timezone = location
        try:
            data = _fetch_current(latitude, longitude)
            # Время погодного наблюдения может отставать от часов.
            if "utc_offset_seconds" in data:
                offset = datetime.timedelta(seconds=int(data["utc_offset_seconds"]))
                moment = datetime.datetime.now(datetime.timezone(offset))
            else:
                moment = datetime.datetime.fromisoformat(data["current"]["time"])
            place = name
        except Exception:
            return f"Не удалось узнать время в городе {city}, сэр."

    prefix = f"В городе {place} " if place else ""
    hours = moment.hour
    minutes = moment.minute
    time_text = (
        f"{hours} {_plural(hours, 'час', 'часа', 'часов')} "
        f"{minutes} {_plural(minutes, 'минута', 'минуты', 'минут')}"
        if minutes else f"{hours} {_plural(hours, 'час', 'часа', 'часов')} ровно"
    )
    date_text = (
        f"{WEEKDAYS[moment.weekday()]}, {moment.day} {MONTHS[moment.month - 1]} "
        f"{moment.year} года"
    )

    # Большую букву ставим только в начале: capitalize() испортил бы
    # название города, написав его со строчной.
    def _начать_с_большой(text):
        return text[:1].upper() + text[1:] if text else text

    if wants_date and wants_time:
        return _начать_с_большой(f"{prefix}сейчас {time_text}, {date_text}, сэр.")
    if wants_date:
        return _начать_с_большой(f"{prefix}сегодня {date_text}, сэр.")
    return _начать_с_большой(f"{prefix}сейчас {time_text}, сэр.")


WEATHER_CODES = {
    0: "ясно", 1: "преимущественно ясно", 2: "переменная облачность", 3: "пасмурно",
    45: "туман", 48: "изморозь", 51: "слабая морось", 53: "морось", 55: "сильная морось",
    56: "ледяная морось", 57: "сильная ледяная морось", 61: "небольшой дождь",
    63: "дождь", 65: "сильный дождь", 66: "ледяной дождь", 67: "сильной ледяной дождь",
    71: "небольшой снег", 73: "снег", 75: "сильный снег", 77: "снежная крупа",
    80: "кратковременный дождь", 81: "ливень", 82: "сильный ливень",
    85: "снежный ливень", 86: "сильный снежный ливень", 95: "гроза",
    96: "гроза с градом", 99: "сильная гроза с градом",
}


def get_weather(cmd):
    """
    Погода. Вся работа - в отдельном модуле weather.py: там свой
    список городов России и три источника погоды на случай, если
    какой-то из них недоступен.
    """
    try:
        import weather
        return weather.get_weather(cmd)
    except Exception as exc:
        return f"Не удалось получить данные о погоде, сэр. ({exc})"


def manage_power(action):
    commands = {
        "shutdown": "shutdown /s /t 3",
        "restart": "shutdown /r /t 3",
        "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
        "hibernate": "shutdown /h",
        "lock": "rundll32.exe user32.dll,LockWorkStation",
        "logoff": "shutdown /l",
    }
    command = commands.get(action)
    if not command:
        return False
    try:
        # CREATE_NO_WINDOW: без него Windows на миг показывает чёрное окно
        # консоли - этого не должно быть видно вообще.
        флаги = getattr(subprocess, "CREATE_NO_WINDOW", 0) if IS_WINDOWS else 0
        # shell=True не нужен: он запускает лишний cmd.exe, а тот и рисует
        # окно консоли (а в Windows 11 ещё и вкладку в Терминале Windows).
        части = command.split()
        subprocess.Popen(части, shell=False, creationflags=флаги,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdin=subprocess.DEVNULL)
        return True
    except Exception as exc:
        print(f"[Питание] {exc}")
        return False


# ============================ ТАЙМЕР ============================

NUMBER_WORDS = {
    "ноль": 0, "один": 1, "одну": 1, "одна": 1, "полторы": 1.5, "полтора": 1.5,
    "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5, "шесть": 6, "семь": 7,
    "восемь": 8, "девять": 9, "десять": 10, "одиннадцать": 11, "двенадцать": 12,
    "тринадцать": 13, "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16,
    "семнадцать": 17, "восемнадцать": 18, "девятнадцать": 19, "двадцать": 20,
    "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
    "семьдесят": 70, "восемьдесят": 80, "девяносто": 90,
    "сто": 100, "двести": 200, "триста": 300, "четыреста": 400,
    "пятьсот": 500, "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900,
}


def _words_to_digits(text):
    """Числа словами до 999, в том числе двадцать пять и сто двадцать."""
    names = "|".join(sorted((re.escape(w) for w in NUMBER_WORDS), key=len, reverse=True))
    pattern = re.compile(r"\b(?:" + names + r")(?:\s+(?:" + names + r"))*\b")
    def replace(match):
        words = match.group(0).split()
        vals = [NUMBER_WORDS[word] for word in words]
        # Допустимы только убывающие разряды и одна дробная форма.
        if len(vals) > 1 and (any(not isinstance(v, int) for v in vals) or
                             any(a <= b for a, b in zip(vals, vals[1:])) or
                             any(a < 20 for a in vals[:-1])):
            return match.group(0)
        return str(sum(vals))
    return pattern.sub(replace, text)


def parse_duration(cmd):
    text = (cmd or "").lower().replace("ё", "е")
    text = text.replace("полчаса", "30 минут").replace("пол часа", "30 минут")
    text = text.replace("полминуты", "30 секунд").replace("пол минуты", "30 секунд")
    text = _words_to_digits(text)
    text = re.sub(r"\bна\s+час\b", "на 1 час", text)
    text = re.sub(r"\bна\s+минуту\b", "на 1 минуту", text)
    text = re.sub(r"\bна\s+сутки\b", "на 1 сутки", text)
    text = re.sub(r"\bна\s+неделю\b", "на 1 неделю", text)
    if re.search(r"(?:\bминус\s*|-\s*)\d", text):
        return 0
    # Запись 1:30 — минуты:секунды; 1:30:00 — часы:минуты:секунды.
    clocks = list(re.finditer(r"(?<![\d:])(\d+):(\d{1,2})(?::(\d{1,2}))?(?![\d:])", text))
    if clocks:
        if len(clocks) != 1:
            return 0
        m = clocks[0]
        first, second = int(m.group(1)), int(m.group(2))
        third = int(m.group(3)) if m.group(3) is not None else None
        if second >= 60 or (third is not None and third >= 60):
            return 0
        # Нельзя одновременно смешивать 1:30 с отдельными часами/минутами.
        remainder = text[:m.start()] + text[m.end():]
        if re.search(r"\d\s*(?:час|мин|сек|ч\b|м\b|с\b)", remainder):
            return 0
        return first * (3600 if third is not None else 60) + second * (60 if third is not None else 1) + (third or 0)
    if ":" in text:
        return 0
    total = 0.0
    consumed = []
    for pattern, multiplier in (
            (r"(\d+(?:[.,]\d+)?)\s*(?:недел)", 7 * 86400),
            (r"(\d+(?:[.,]\d+)?)\s*(?:день|дня|дней|суток|сутки)", 86400),
            (r"(\d+(?:[.,]\d+)?)\s*(?:час|ч\b)", 3600),
            (r"(\d+(?:[.,]\d+)?)\s*(?:мин|м\b)", 60),
            (r"(\d+(?:[.,]\d+)?)\s*(?:сек|с\b)", 1),
    ):
        for match in re.finditer(pattern, text):
            total += float(match.group(1).replace(",", ".")) * multiplier
            consumed.append(match.span())
    if consumed:
        remainder = list(text)
        for start, end in consumed:
            remainder[start:end] = " " * (end - start)
        if re.search(r"\d", "".join(remainder)):
            return 0
    if total == 0:
        bare = re.search(r"на\s+(\d+(?:[.,]\d+)?)\b", text)
        if bare:
            total = float(bare.group(1).replace(",", ".")) * 60
    return int(round(total))


def _duration_words(seconds):
    hours, remainder = divmod(int(seconds), 3600)
    minutes, secs = divmod(remainder, 60)
    chunks = []
    if hours:
        chunks.append(f"{hours} {_plural(hours, 'час', 'часа', 'часов')}")
    if minutes:
        chunks.append(f"{minutes} {_plural(minutes, 'минуту', 'минуты', 'минут')}")
    if secs:
        chunks.append(f"{secs} {_plural(secs, 'секунду', 'секунды', 'секунд')}")
    return " ".join(chunks) or "минуту"


_active_timers = []
_timers_lock = threading.Lock()


def open_clock_app():
    if not IS_WINDOWS:
        return False
    for target in ("ms-clock:", "ms-clock:timer"):
        try:
            os.startfile(target)
            return True
        except Exception:
            continue
    try:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\Microsoft.WindowsAlarms_8wekyb3d8bbwe!App"])
        return True
    except Exception:
        return False


def cancel_timers():
    """Без номера отменяем все текущие таймеры; уже истёкшие не считаем."""
    with _timers_lock:
        items = list(_active_timers)
        _active_timers.clear()
        for timer in items:
            timer["cancel"].set()
    if not items:
        return "Активных таймеров нет, сэр."
    if len(items) == 1:
        return "Таймер отменён, сэр."
    return f"Отменил все таймеры: {len(items)}, сэр."


def set_timer(cmd, announce=True):
    if "будильник" in (cmd or "").lower():
        return "Будильник на время суток пока не поддерживается. Могу поставить таймер на нужную длительность."
    try:
        seconds = parse_duration(cmd)
    except (OverflowError, ValueError):
        return "Не удалось разобрать длительность таймера, сэр."
    if seconds <= 0:
        return "Не понял длительность. Скажите, например: таймер на 2 часа 30 минут, сэр."
    if seconds > 7 * 24 * 3600:
        return "Слишком долгий таймер, сэр. Максимум неделя."

    timer = {"cancel": threading.Event(), "deadline": time.monotonic() + seconds}
    with _timers_lock:
        _active_timers.append(timer)

    def _run():
        try:
            warning = max(1, int(round(seconds * 0.10)))
            warning_wait = max(0.0, timer["deadline"] - warning - time.monotonic())
            if timer["cancel"].wait(warning_wait):
                return
            with _timers_lock:
                if timer["cancel"].is_set() or timer not in _active_timers:
                    return
                _speak(f"До окончания таймера осталось {_duration_words(warning)}, сэр.")
            if timer["cancel"].wait(max(0.0, timer["deadline"] - time.monotonic())):
                return
            with _timers_lock:
                if timer["cancel"].is_set() or timer not in _active_timers:
                    return
                _active_timers.remove(timer)
                _speak("Время истекло, сэр.")
        finally:
            with _timers_lock:
                if timer in _active_timers:
                    _active_timers.remove(timer)

    try:
        thread = threading.Thread(target=_run, name="arsenal-timer", daemon=True)
        thread.start()
    except Exception as exc:
        with _timers_lock:
            if timer in _active_timers:
                _active_timers.remove(timer)
        print(f"[Таймер] Не удалось запустить: {exc}")
        return "Не удалось запустить таймер, сэр."
    return f"Поставил таймер на {_duration_words(seconds)}, сэр." if announce else ""


# ============================ БРАУЗЕРНОЕ ВИДЕО ============================

BROWSER_PROCESS_NAMES = {
    "chrome.exe", "msedge.exe", "browser.exe", "firefox.exe", "opera.exe",
    "brave.exe", "vivaldi.exe", "arc.exe", "zen.exe",
}


def active_process_name():
    if not IS_WINDOWS or psutil is None:
        return ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return (psutil.Process(pid.value).name() or "").lower()
    except Exception:
        return ""


# Управление видео в браузере живёт в отдельном модуле video.py.
# Здесь оставлены только две функции-переходника, чтобы остальная
# программа обращалась к нему привычным способом.


def browser_video_state():
    """
    Что сейчас с видео в браузере: "playing", "paused" или "" (не найдено).
    Вся работа вынесена в отдельный модуль video.py.
    """
    try:
        import video
        return video.state()
    except Exception:
        return ""


def control_browser_video(action="play_pause"):
    """
    Пауза и продолжение видео в браузере: YouTube, VK Видео, Rutube,
    Twitch, онлайн-кинотеатры и просто ролик на сайте.

    Настоящая работа - в модуле video.py, здесь только вызов, чтобы
    старые части программы продолжали работать по-прежнему.
    """
    try:
        import video
    except Exception:
        return False
    action = {"play_pause": "toggle"}.get(action, action)
    if action not in ("pause", "play", "toggle"):
        return False
    return video.control(action)


# ============================ ЯНДЕКС МУЗЫКА ============================

MUSIC_PROCESS_NAMES = {
    "yandexmusic.exe", "yandex music.exe", "яндекс музыка.exe", "яндекс.музыка.exe",
    "music.exe", "yandex.exe", "yandexmusicapp.exe", "yandexmusicapp",
    "яндекс музыка.exe", "yandex music.exe"
}
MUSIC_SITE_PROCESS_NAMES = {"browser.exe", "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "brave.exe",
                            "vivaldi.exe"}

WM_APPCOMMAND = 0x319
APPCOMMAND_MEDIA_PLAY_PAUSE = 14
APPCOMMAND_MEDIA_PLAY = 46
APPCOMMAND_MEDIA_PAUSE = 47
APPCOMMAND_MEDIA_NEXTTRACK = 11
APPCOMMAND_MEDIA_PREVIOUSTRACK = 12
APPCOMMAND_MEDIA_STOP = 13
APPCOMMAND_MEDIA_VOLUME_UP = 10
APPCOMMAND_MEDIA_VOLUME_DOWN = 9
APPCOMMAND_MEDIA_MUTE = 8

MUSIC_APPCOMMANDS = {
    "play_pause": APPCOMMAND_MEDIA_PLAY_PAUSE,
    "play": APPCOMMAND_MEDIA_PLAY,
    "pause": APPCOMMAND_MEDIA_PAUSE,
    "next": APPCOMMAND_MEDIA_NEXTTRACK,
    "prev": APPCOMMAND_MEDIA_PREVIOUSTRACK,
    "stop": APPCOMMAND_MEDIA_STOP,
    "vol_up": APPCOMMAND_MEDIA_VOLUME_UP,
    "vol_down": APPCOMMAND_MEDIA_VOLUME_DOWN,
    "mute": APPCOMMAND_MEDIA_MUTE,
}


def _find_yandex_music_hwnd():
    # Сначала спрашиваем модуль выбора: он знает, какая из двух
    # Яндекс Музык выбрана, и вернёт окно именно её.
    try:
        import music
        выбранная = music.find_app()
        if выбранная is not None:
            окно = выбранная.get("hwnd")
            if окно:
                return окно
            if music.anything_running():
                return None        # выбранная есть, но без окна - чужую не трогаем
        elif music.anything_running():
            return None            # запущена только не та программа
    except Exception:
        pass

    if not IS_WINDOWS or wintypes is None or psutil is None:
        return None
    user32 = ctypes.windll.user32
    best_hwnd = None
    fallback_hwnd = None
    yandex_pids = set()

    try:
        for p in psutil.process_iter(['pid', 'name']):
            try:
                name = p.info['name'].lower()
                if 'яндекс музык' in name or 'yandexmusic' in name:
                    yandex_pids.add(p.info['pid'])
            except Exception:
                pass
    except Exception:
        pass

    if not yandex_pids:
        return None

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        nonlocal best_hwnd, fallback_hwnd
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in yandex_pids:
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    best_hwnd = hwnd
                    return False
                elif not fallback_hwnd:
                    fallback_hwnd = hwnd
        return True

    try:
        user32.EnumWindows(callback, 0)
    except Exception:
        pass

    return best_hwnd or fallback_hwnd


def _force_focus(hwnd):
    user32 = ctypes.windll.user32
    try:
        user32.ShowWindow(hwnd, 9)
        user32.keybd_event(VK["alt"], 0, 0, 0)
        user32.SetForegroundWindow(hwnd)
        user32.keybd_event(VK["alt"], 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.3)
        return user32.GetForegroundWindow() == hwnd
    except Exception:
        return False


def _music_site_is_foreground():
    if not IS_WINDOWS or psutil is None:
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        length = user32.GetWindowTextLengthW(hwnd)
        title_buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title_buf, length + 1)
        process_name = active_process_name()
        title = title_buf.value.lower()
        return process_name in MUSIC_SITE_PROCESS_NAMES and any(
            marker in title for marker in ("music.yandex", "music.yandex.ru", "music.yandex.com")
        )
    except Exception:
        return False


def _send_media_appcommand(hwnd, action):
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    cmd = MUSIC_APPCOMMANDS.get(action)
    if cmd is None:
        return False
    lparam = (cmd & 0xFFFF) << 16
    user32.PostMessageW(hwnd, WM_APPCOMMAND, hwnd, lparam)
    return True


def _set_yandex_music_volume(argument):
    """
    Громкость именно выбранной Яндекс Музыки (Солнышко или Стандарт).
    Считает проценты через микшер Windows, за это отвечает yandex_music.py.
    """
    try:
        percent = int(round(float(argument)))
    except (TypeError, ValueError):
        return False
    percent = max(0, min(100, percent))
    try:
        import yandex_music
        ok, факт, режим = yandex_music.set_volume(percent)
        if ok:
            куда = yandex_music.current_app_title() or "Яндекс Музыка"
            где = "в приложении" if режим == "app" else "общая громкость"
            print(f"[Музыка] {куда}: громкость {факт}% ({где}).")
        return bool(ok)
    except Exception as exc:
        print(f"[Музыка] громкость не изменена: {exc}")
        return False


def control_yandex_music(action, argument=None):
    if action == "volume" and argument is not None:
        return _set_yandex_music_volume(argument)

    if action in MUSIC_APPCOMMANDS:
        # Управляем только экземпляром, распознанным как выбранный.
        # Никакого поиска произвольного окна/вкладки после ошибки: он мог
        # бы обойти переключатель «Солнышко» / «Стандарт».
        try:
            import music
            if music.control(action):
                отчёт = music.last_report()
                if отчёт:
                    print(f"[Музыка] {отчёт}")
                return True
            причина = music.last_reason()
            if причина:
                print(f"[Музыка] {причина}")
        except Exception as exc:
            print(f"[Музыка] {exc}")
        return False

    if action == "search" and argument:
        hwnd = _find_yandex_music_hwnd()
        if hwnd:
            if _force_focus(hwnd):
                if hotkey("ctrl", "k"):
                    time.sleep(0.4)
                    type_text(argument)
                    time.sleep(0.2)
                    tap("enter")
                    return True

        query = urllib.parse.quote_plus(argument)
        webbrowser.open(f"https://music.yandex.ru/search?text={query}")
        return True

    if action == "playlist" and argument:
        query = urllib.parse.quote_plus(argument)
        aliases = {
            "мне нравится": "https://music.yandex.ru/users/me/playlists/3",
            "любимое": "https://music.yandex.ru/users/me/playlists/3",
            "мои плейлисты": "https://music.yandex.ru/users/me/playlists",
            "моя волна": "https://music.yandex.ru/my-wave",
            "волна": "https://music.yandex.ru/my-wave",
        }
        url = aliases.get(argument.lower().strip())
        webbrowser.open(url or f"https://music.yandex.ru/search?text={query}&type=playlists")
        return True

    return False


# ============================ СОЦСЕТИ, ЗВОНКИ, ЭКРАН ============================

SOCIAL_PROFILES = {
    "discord": {"names": ("дискорд", "discord"), "windows": ("discord",), "answer": ("ctrl", "enter"),
                "decline": ("esc",), "mute": ("ctrl", "shift", "m"), "deafen": ("ctrl", "shift", "d"),
                "search": ("ctrl", "k"), "screen": ("ctrl", "shift", "e"), "hangup": ("esc",)},
    "telegram": {"names": ("телеграм", "телеграмм", "телега", "тг", "telegram"), "windows": ("telegram",),
                 "answer": None, "decline": ("esc",), "mute": ("ctrl", "m"), "search": ("ctrl", "f"), "screen": None,
                 "hangup": ("esc",)},
    "lolka": {"names": ("лолка", "lolka"), "windows": ("lolka", "com.lolka",), "answer": None, "decline": ("esc",),
              "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "k"), "screen": None, "hangup": ("esc",)},
    "goofcord": {"names": ("goofcord", "гофкорд"), "windows": ("goofcord",), "answer": None, "decline": ("esc",),
                 "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "k"), "screen": ("ctrl", "shift", "e"),
                 "hangup": ("esc",)},
    "max": {"names": ("max", "макс"), "windows": ("max",), "answer": None, "decline": ("esc",),
            "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "f"), "screen": None, "hangup": ("esc",)},
    "whatsapp": {"names": ("вотсап", "ватсап", "whatsapp"), "windows": ("whatsapp",), "answer": None,
                 "decline": ("esc",), "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "f"), "screen": None,
                 "hangup": ("esc",)},
    "vk": {"names": ("вк", "вконтакте", "vk"), "windows": ("вконтакте", "vk "), "answer": None, "decline": ("esc",),
           "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "f"), "screen": None, "hangup": ("esc",)},
    "skype": {"names": ("скайп", "skype"), "windows": ("skype",), "answer": None, "decline": ("esc",),
              "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "f"), "screen": None, "hangup": ("esc",)},
    "zoom": {"names": ("зум", "zoom"), "windows": ("zoom",), "answer": None, "decline": ("esc",), "mute": ("alt", "a"),
             "search": ("ctrl", "f"), "screen": ("alt", "s"), "hangup": ("alt", "q")},
    "signal": {"names": ("сигнал", "signal"), "windows": ("signal",), "answer": None, "decline": ("esc",),
               "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "k"), "screen": None, "hangup": ("esc",)},
    "viber": {"names": ("вайбер", "viber"), "windows": ("viber",), "answer": None, "decline": ("esc",),
              "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "f"), "screen": None, "hangup": ("esc",)},
    "teams": {"names": ("тимс", "microsoft teams", "teams"), "windows": ("teams",), "answer": None, "decline": ("esc",),
              "mute": ("ctrl", "shift", "m"), "search": ("ctrl", "e"), "screen": ("ctrl", "shift", "e"),
              "hangup": ("ctrl", "shift", "h")},
}


def detect_social(cmd=""):
    lowered = (cmd or "").lower()
    for key, profile in SOCIAL_PROFILES.items():
        if any(name in lowered for name in profile["names"]):
            return key
    try:
        from indexer import foreground_process
        process_name, title = foreground_process()
        haystack = f"{process_name} {title}".lower()
        for key, profile in SOCIAL_PROFILES.items():
            tokens = profile["names"] + profile["windows"]
            if any(token.lower() in haystack for token in tokens):
                return key
    except Exception:
        pass
    return ""


def _extract_nickname(cmd):
    match = re.search(
        r"(?:позвони|набери|вызови|созвонись с|напиши|найди)\s+(?:в\s+\w+\s+)?(?:контакт\w*\s+)?(.+)$",
        cmd or "", re.IGNORECASE,
    )
    if not match:
        return ""
    nickname = match.group(1)
    for junk in ("в дискорде", "в телеграме", "в телеге", "в вк", "в вотсапе",
                 "по нику", "нику", "пожалуйста"):
        nickname = re.sub(junk, "", nickname, flags=re.IGNORECASE)
    return nickname.strip(" .,")


def social_action(cmd):
    lowered = (cmd or "").lower()
    app = detect_social(lowered)
    if not app:
        return "Не вижу открытого мессенджера, сэр."
    profile = SOCIAL_PROFILES[app]
    title = app.capitalize()
    focus_window(profile["windows"])

    if re.search(r"ответь|прими|принять|возьми трубку", lowered):
        keys = profile.get("answer")
        if keys and hotkey(*keys):
            return f"Принял вызов в {title}, сделано, сэр."
        return f"В {title} нет горячей клавиши для ответа, сэр. Назначьте её в настройках приложения."

    if re.search(r"отклони|сбрось|заверши звонок|положи трубку|отбой", lowered):
        keys = profile.get("decline") or profile.get("hangup")
        if keys and hotkey(*keys):
            return f"Звонок сброшен в {title}, сделано, сэр."
        return f"Не удалось сбросить звонок в {title}, сэр."

    if re.search(r"микрофон|замьють|мьют|заглуши", lowered):
        keys = profile.get("mute")
        if keys and hotkey(*keys):
            return f"Переключил микрофон в {title}, сделано, сэр."
        return f"Не удалось переключить микрофон в {title}, сэр."

    if re.search(r"экран|трансл|стрим|демонстрац|шар", lowered):
        keys = profile.get("screen")
        if keys and hotkey(*keys):
            what = "рабочий стол" if "рабоч" in lowered else "выбранное окно"
            return f"Включил трансляцию ({what}) в {title}, сделано, сэр."
        return (
            f"В {title} трансляция экрана не имеет горячей клавиши по умолчанию, сэр. "
            "Назначьте её в настройках приложения, и я буду её нажимать."
        )

    if re.search(r"позвони|набери|вызови|созвонись", lowered):
        nickname = _extract_nickname(cmd)
        if not nickname:
            return "Кому звонить, сэр?"
        keys = profile.get("search")
        if keys and hotkey(*keys):
            time.sleep(0.25)
            type_text(nickname)
            time.sleep(0.6)
            tap("enter")
            if app == "discord":
                return f"Открыл диалог с {nickname} в {title}, начинаю вызов, сэр."
            return f"Открыл диалог с {nickname} в {title}, сэр."
        return f"Не удалось найти {nickname} в {title}, сэр."

    return ""


if __name__ == "__main__":
    print(desktop_path())
    print(parse_duration("таймер на 5 минут 30 секунд"), parse_duration("таймер на полчаса"))
    print(extract_city("какая погода в москве"), "|", extract_city("сколько времени в нью-йорке"))

