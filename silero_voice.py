# -*- coding: utf-8 -*-
"""
silero_voice.py - красивый мужской русский голос для "Арсенала".
Работает ПОЛНОСТЬЮ офлайн: никаких VPN, прокси и облачных сервисов.
Сеть нужна ровно один раз - скачать файл модели.

Модель: Silero v5_5_ru (нейросетевой синтез, ударения, ё и вопросы).
Дикторы: eugene, aidar (мужские), baya, kseniya, xenia (женские).

Установка:
    pip install torch --index-url https://download.pytorch.org/whl/cpu

Настройка через переменные окружения:
    ARSENAL_SILERO_SPEAKER=eugene      диктор
    ARSENAL_SILERO_RATE=fast           скорость: x-slow|slow|medium|fast|x-fast
    ARSENAL_SILERO_SPEED=1.15          точное ускорение (1.0 = как есть)
"""

import os
import re
import threading
import unicodedata
import warnings

# Silero грузится через torch.package и печатает предупреждения -
# они безобидные, но засоряют консоль.
warnings.filterwarnings("ignore", message=".*TypedStorage is deprecated.*")
warnings.filterwarnings("ignore", category=UserWarning, module="torch.package.*")
# Внутри модели есть строка '\^', которую свежий Python считает
# неправильной записью. На работу голоса это не влияет, но в консоли
# появляется красное SyntaxWarning - убираем его.
warnings.filterwarnings("ignore", category=SyntaxWarning)
warnings.filterwarnings("ignore", message=".*invalid escape sequence.*")

try:
    import russian_text
except Exception:
    russian_text = None

_HERE = os.path.dirname(os.path.abspath(__file__))

# Метка сборки. По ней сразу видно, какой файл реально запущен -
# новый или старый, оставшийся от прошлой установки.
ВЕРСИЯ = "2026-10-03 (обход путей с русскими буквами)"

# v5_5_ru - самая свежая линейка (145 МБ): к ударениям и «ё» добавлена
# вопросительная интонация, речь звучит живее прежней v5_ru.
# Если нужен файл поменьше - поставьте ARSENAL_SILERO_MODEL=v4_ru (40 МБ).
MODEL_ID = os.environ.get("ARSENAL_SILERO_MODEL", "v5_5_ru")
MODEL_URL = f"https://models.silero.ai/models/tts/ru/{MODEL_ID}.pt"
MODEL_FILE = os.path.join(_HERE, f"silero_{MODEL_ID}.pt")

# Все голоса модели. Порядок - как в списке настроек: сначала мужские.
# Каждому дана понятная подпись, чтобы в окне было ясно, кого выбираешь.
VOICES = [
    ("eugene",  "Евгений - мужской, дикторский баритон"),
    ("aidar",   "Айдар - мужской, ниже и басовитее"),
    ("kseniya", "Ксения - женский, мягкий и тёплый"),
    ("xenia",   "Ксюша - женский, спокойный и ровный"),
    ("baya",    "Бая - женский, звонкий"),
]
SPEAKER_NAMES = [name for name, _title in VOICES]
VOICE_TITLES = dict(VOICES)

# ВЫБРАННЫЙ ГОЛОС: eugene - ровный "дикторский" мужской баритон.
# Альтернатива - aidar (ниже, басовитее): ARSENAL_SILERO_SPEAKER=aidar
def _диктор_из_настроек():
    """Голос, выбранный в окне, должен применяться и при запуске."""
    из_среды = os.environ.get("ARSENAL_SILERO_SPEAKER")
    if из_среды:
        return из_среды.strip().lower()
    try:
        import config
        сохранённый = str(config.get("speaker") or "").strip().lower()
        if сохранённый in SPEAKER_NAMES:
            return сохранённый
    except Exception:
        pass
    return "eugene"


SPEAKER = _диктор_из_настроек()

# Скорость речи. RATE - пресет SSML, SPEED - точная подстройка ресемплингом.
RATE = os.environ.get("ARSENAL_SILERO_RATE", "medium")
try:
    SPEED = float(os.environ.get("ARSENAL_SILERO_SPEED", "1.0"))
except Exception:
    SPEED = 1.0

SAMPLE_RATE = 24000
_VALID_RATES = ("x-slow", "slow", "medium", "fast", "x-fast")

_model = None
_lock = threading.Lock()
_failed = False


def available():
    if _failed:
        return False
    try:
        __import__("torch")      # только проверка наличия движка
        return True
    except Exception:
        return False


# Состояние движка - чтобы программа могла сказать, что происходит,
# а не молчать. "нет" | "качаю" | "гружу" | "готов" | "сломан"
СОСТОЯНИЕ = "нет"
ПРОГРЕСС = 0.0          # 0..100, пока идёт скачивание
ПОСЛЕДНЯЯ_БЕДА = ""

# Откуда брать модель. Сначала официальный сайт, затем запасная
# модель поменьше - она звучит чуть проще, но лучше простая речь,
# чем немой ассистент.
ЗАПАСНАЯ_МОДЕЛЬ = "v4_ru"


def состояние():
    """Что сейчас с голосом: ('качаю', 37.5) или ('готов', 100.0)."""
    return СОСТОЯНИЕ, ПРОГРЕСС


def последняя_беда():
    return ПОСЛЕДНЯЯ_БЕДА


def _скачать_файл(ссылка, куда, попыток=3):
    """Скачивание с докачкой и понятным прогрессом.

    Качаем во временный файл рядом: если связь оборвётся, следующая
    попытка продолжит с того же места, а не начнёт всё заново.
    """
    global ПРОГРЕСС, ПОСЛЕДНЯЯ_БЕДА
    import urllib.request
    import urllib.error

    временный = куда + ".part"
    for попытка in range(1, попыток + 1):
        уже_есть = os.path.getsize(временный) if os.path.isfile(временный) else 0
        запрос = urllib.request.Request(
            ссылка, headers={"User-Agent": "Arsenal-Assistant/1.0"})
        if уже_есть:
            запрос.add_header("Range", f"bytes={уже_есть}-")
        try:
            with urllib.request.urlopen(запрос, timeout=60) as ответ:
                длина = int(ответ.headers.get("Content-Length") or 0)
                # Сервер Silero докачку не поддерживает: на запрос куска
                # он отдаёт весь файл заново (ответ 200 вместо 206).
                # Тогда честно начинаем файл с нуля, а не дописываем
                # в хвост - иначе получится склейка-обрубок.
                докачка = (getattr(ответ, "status", 200) == 206 and уже_есть > 0)
                if докачка:
                    всего = длина + уже_есть
                    режим = "ab"
                else:
                    всего = длина
                    уже_есть = 0
                    режим = "wb"
                показано = -1
                with open(временный, режим) as файл:
                    while True:
                        кусок = ответ.read(262144)
                        if not кусок:
                            break
                        файл.write(кусок)
                        уже_есть += len(кусок)
                        if всего:
                            ПРОГРЕСС = уже_есть * 100.0 / всего
                            шаг = int(ПРОГРЕСС // 10) * 10
                            if шаг > показано:
                                показано = шаг
                                print(f"[Голос] Скачиваю модель: {шаг}% "
                                      f"({уже_есть // 1048576} из "
                                      f"{всего // 1048576} МБ)")
            if всего and os.path.getsize(временный) < всего * 0.99:
                raise IOError("файл скачался не полностью")
            os.replace(временный, куда)
            ПРОГРЕСС = 100.0
            return True
        except Exception as сбой:
            ПОСЛЕДНЯЯ_БЕДА = str(сбой)
            print(f"[Голос] Попытка {попытка} из {попыток} не удалась: {сбой}")
            if попытка < попыток:
                import time as _время
                _время.sleep(2.0 * попытка)
    return False


def _download():
    """Доставляем файл модели. Возвращает True, если он на месте."""
    global СОСТОЯНИЕ, MODEL_ID, MODEL_URL, MODEL_FILE
    if os.path.isfile(MODEL_FILE) and os.path.getsize(MODEL_FILE) > 1_000_000:
        return True

    СОСТОЯНИЕ = "качаю"
    print(f"[Голос] Качаю голосовую модель {MODEL_ID} - это разово, "
          f"около 145 МБ.")
    if _скачать_файл(MODEL_URL, MODEL_FILE):
        print("[Голос] Модель загружена.")
        return True

    # Основная не пошла - берём модель поменьше, лишь бы голос был.
    if MODEL_ID != ЗАПАСНАЯ_МОДЕЛЬ:
        print(f"[Голос] Пробую запасную модель {ЗАПАСНАЯ_МОДЕЛЬ} "
              f"(меньше размером).")
        запасной_путь = os.path.join(_HERE, f"silero_{ЗАПАСНАЯ_МОДЕЛЬ}.pt")
        запасная_ссылка = (
            f"https://models.silero.ai/models/tts/ru/{ЗАПАСНАЯ_МОДЕЛЬ}.pt")
        if _скачать_файл(запасная_ссылка, запасной_путь):
            MODEL_ID = ЗАПАСНАЯ_МОДЕЛЬ
            MODEL_URL = запасная_ссылка
            MODEL_FILE = запасной_путь
            print("[Голос] Запасная модель загружена.")
            return True

    СОСТОЯНИЕ = "сломан"
    print("[Голос] Не удалось скачать модель голоса.")
    print(f"        Причина: {ПОСЛЕДНЯЯ_БЕДА}")
    print("        Проверьте интернет и запустите ЗВУК.bat ещё раз -")
    print("        скачивание продолжится с того места, где оборвалось.")
    for мусор in (MODEL_FILE + ".part",):
        try:
            if os.path.isfile(мусор) and os.path.getsize(мусор) < 1_000_000:
                os.remove(мусор)
        except Exception:
            pass
    return False


def _путь_без_кириллицы():
    """Папка с простым латинским путём для копии модели.

    Нужна потому, что внутренности torch написаны на C++ и открывают
    файлы по пути в однобайтовой кодировке. Если программа лежит в
    папке с русскими буквами (например, Рабочий стол\\Арсенал),
    torch её файл просто "не видит": errno 2, No such file.
    """
    import tempfile
    кандидаты = []
    местная = os.environ.get("LOCALAPPDATA")
    if местная:
        кандидаты.append(os.path.join(местная, "Arsenal", "voice"))
    кандидаты.append(os.path.join(tempfile.gettempdir(), "arsenal_voice"))
    for папка in кандидаты:
        try:
            папка.encode("ascii")
        except UnicodeEncodeError:
            continue              # у самой папки тоже русский путь - не годится
        try:
            os.makedirs(папка, exist_ok=True)
            return папка
        except Exception:
            continue
    return None


def _распаковать_модель(torch):
    """Открывает файл модели так, чтобы путь не мешал.

    Порядок: сначала отдаём torch уже открытый файл (тогда путь ему
    вообще не нужен), затем обычный способ, затем копия в папке с
    латинским путём.
    """
    попытки = []

    def из_файла():
        # Самый надёжный способ: Python сам открывает файл, torch
        # получает готовый поток и с путями не связывается.
        with open(MODEL_FILE, "rb") as поток:
            return torch.package.PackageImporter(поток).load_pickle(
                "tts_models", "model")

    def по_пути():
        return torch.package.PackageImporter(MODEL_FILE).load_pickle(
            "tts_models", "model")

    def через_копию():
        папка = _путь_без_кириллицы()
        if not папка:
            raise RuntimeError("не нашлось папки с латинским путём")
        копия = os.path.join(папка, os.path.basename(MODEL_FILE))
        нужен_размер = os.path.getsize(MODEL_FILE)
        if (not os.path.isfile(копия)
                or os.path.getsize(копия) != нужен_размер):
            import shutil
            print(f"[Голос] Копирую модель в путь без русских букв: {папка}")
            shutil.copy2(MODEL_FILE, копия)
        return torch.package.PackageImporter(копия).load_pickle(
            "tts_models", "model")

    for название, способ in (("открытый файл", из_файла),
                             ("обычный путь", по_пути),
                             ("копия в латинской папке", через_копию)):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                модель = способ()
            if попытки:
                print(f"[Голос] Модель открыта способом «{название}».")
            return модель
        except Exception as сбой:
            попытки.append(f"{название}: {сбой}")

    global ПОСЛЕДНЯЯ_БЕДА
    ПОСЛЕДНЯЯ_БЕДА = попытки[-1] if попытки else "неизвестно"
    print("[Голос] Не удалось открыть файл модели ни одним способом:")
    for строка in попытки:
        print(f"        - {строка}")
    return None


def _load():
    global _model, _failed
    if _model is not None:
        return _model
    with _lock:
        if _model is not None:
            return _model
        if _failed:
            return None
        try:
            globals()["СОСТОЯНИЕ"] = "гружу"
            import torch
            if not _download():
                _failed = True
                return None
            torch.set_num_threads(max(1, min(4, os.cpu_count() or 2)))
            # Глушим предупреждения именно на время распаковки модели:
            # внутри неё есть строки, которые свежий Python ругает,
            # хотя голос от этого не страдает.
            model = _распаковать_модель(torch)
            if model is None:
                _failed = True
                return None
            model.to(torch.device("cpu"))
            _model = model
            globals()["СОСТОЯНИЕ"] = "готов"
            globals()["ПРОГРЕСС"] = 100.0
            speakers = getattr(model, "speakers", [])
            if SPEAKER not in speakers:
                print(f"[Голос] Диктор '{SPEAKER}' не найден. Доступны: {speakers}")
            print(f"[Голос] Офлайн-голос готов: {SPEAKER}, скорость {RATE}"
                  + (f" x{SPEED:g}" if abs(SPEED - 1.0) > 0.01 else ""))
        except Exception as exc:
            print(f"[Голос] Silero не запустился: {exc}")
            globals()["СОСТОЯНИЕ"] = "сломан"
            globals()["ПОСЛЕДНЯЯ_БЕДА"] = str(exc)
            _failed = True
            return None
    return _model


def сбросить_ошибку():
    """Разрешить новую попытку после сбоя (сеть могла просто пропасть)."""
    global _failed, СОСТОЯНИЕ
    _failed = False
    if СОСТОЯНИЕ == "сломан":
        СОСТОЯНИЕ = "нет"


def set_speaker(name):
    """Смена диктора на лету (eugene / aidar). Модель уже загружена - перезагрузка не нужна."""
    global SPEAKER
    name = str(name or "").strip().lower()
    if name:
        SPEAKER = name
    return SPEAKER


def set_rate(rate=None, speed=None):
    """Смена скорости на лету: пресет и/или точный коэффициент."""
    global RATE
    rate = str(rate or "").strip().lower()
    if rate in _VALID_RATES:
        RATE = rate
    if speed is not None:
        set_speed(speed)
    return RATE


def set_speed(value):
    """Точная подстройка скорости (0.85 - 1.30)."""
    global SPEED
    try:
        value = float(value)
    except (TypeError, ValueError):
        return SPEED
    SPEED = max(0.5, min(2.0, value))
    return SPEED


def current_settings():
    return {"speaker": SPEAKER, "rate": RATE, "speed": SPEED}


def _escape(text):
    """SSML требует экранирования спецсимволов, иначе синтез падает."""
    return (str(text).replace("&", " и ").replace("<", " ").replace(">", " "))



# Английские слова транслитерируются для диктора, а в журнале остаются
# исходными. Это приблизительное произношение, а не перевод смысла.
_LATIN_KNOWN = {
    "youtube": "ютуб", "windows": "виндоус", "marmok": "мармок",
    "gta": "джи ти эй", "grand": "гранд", "theft": "тефт", "auto": "авто",
    "playstation": "плейстейшен", "xbox": "иксбокс", "rockstar": "рокстар",
    "qwen": "квен", "gigachat": "гигачат", "openai": "опен эй ай",
    "chatgpt": "чат джи пи ти", "python": "пайтон", "telegram": "телеграм",
    "discord": "дискорд", "google": "гугл", "chrome": "хром", "live": "лайв",
    "marin": "марин", "mocanu": "мокану", "pterodactylus": "птеродактилус",
}
_LATIN_LETTERS = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "а", "б", "к", "д", "е", "ф", "г", "х", "и", "дж", "к", "л", "м",
    "н", "о", "п", "к", "р", "с", "т", "у", "в", "в", "кс", "и", "з")))
_LATIN_NAMES = dict(zip("abcdefghijklmnopqrstuvwxyz", (
    "эй", "би", "си", "ди", "и", "эф", "джи", "эйч", "ай", "джей", "кей", "эл", "эм",
    "эн", "оу", "пи", "кью", "ар", "эс", "ти", "ю", "ви", "дабл ю", "икс", "уай", "зет")))
_LATIN_CLUSTERS = (("tion", "шн"), ("tch", "ч"), ("sch", "ш"), ("sh", "ш"),
                   ("ch", "ч"), ("ph", "ф"), ("th", "с"), ("wh", "в"),
                   ("qu", "кв"), ("ck", "к"), ("oo", "у"), ("ee", "и"),
                   ("ai", "эй"), ("ay", "эй"), ("ou", "ау"))
_GREEK = dict(zip("αβγδεζηθικλμνξοπρσςτυφχψω", (
    "а", "в", "г", "д", "е", "з", "и", "т", "и", "к", "л", "м", "н", "кс",
    "о", "п", "р", "с", "с", "т", "и", "ф", "х", "пс", "о")))


def _latin_for_voice(match):
    word = match.group(0)
    lower = word.lower()
    if lower in _LATIN_KNOWN:
        return _LATIN_KNOWN[lower]
    if word.isupper() and len(word) <= 5:
        return " ".join(_LATIN_NAMES[ch] for ch in lower)
    out, i = [], 0
    while i < len(lower):
        for cluster, value in _LATIN_CLUSTERS:
            if lower.startswith(cluster, i):
                out.append(value)
                i += len(cluster)
                break
        else:
            out.append(_LATIN_LETTERS.get(lower[i], ""))
            i += 1
    return "".join(out)


def _prepare_for_speech(text):
    """Готовит формулы и иностранные буквы только для озвучки."""
    text = str(text)
    def _degree(match):
        n = match.group(1)
        if n == "2":
            return " в квадрате "
        if n == "3":
            return " в кубе "
        return " в степени " + n + " "
    text = re.sub(r"\^\s*\{?\s*([0-9]+)\s*\}?", _degree, text)
    text = text.replace("²", " в квадрате ").replace("³", " в кубе ")
    text = text.replace("\\(", " ").replace("\\)", " ")
    text = text.replace("\\[", " ").replace("\\]", " ")
    text = text.replace("^", " в степени ").replace("\\", " ")
    # Иначе модуль чисел может принять «ч.» в «греч.» за часы.
    for short, spoken in (("греч.", "греческий"), ("лат.", "латинский"),
                          ("рум.", "румынский"), ("рус.", "русский"),
                          ("англ.", "английский")):
        text = re.sub(r"(?<!\w)" + re.escape(short), spoken, text, flags=re.IGNORECASE)
    text = re.sub(r"[A-Za-z]+", _latin_for_voice, text)
    converted = []
    unknown = False
    for ch in text:
        if ch.isalpha() and not ("а" <= ch.lower() <= "я" or ch.lower() == "ё"):
            # Снимаем греческое ударение с буквы, не меняя русскую «ё».
            base = unicodedata.normalize("NFD", ch.lower())[0]
            if base in _GREEK:
                converted.append(_GREEK[base])
                unknown = False
            elif not unknown:
                converted.append(" слово на другом языке ")
                unknown = True
        elif unicodedata.combining(ch):
            continue
        else:
            converted.append(ch)
            unknown = False
    return "".join(converted)


def _silero_safe_text(text):
    # Набор символов ограничен; служебный плюс внутри русского слова —
    # ударение, добавленное russian_text.put_accents.
    text = text.replace(";", ",").replace(":", ",")
    text = re.sub(r"[^А-Яа-яЁё0-9\s.,!?+\-]", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def _speed_up(samples, factor):
    """Точное ускорение: линейный ресемплинг. Тон почти не меняется при 0.9-1.3."""
    import numpy as np
    if abs(factor - 1.0) < 0.01 or samples.size == 0:
        return samples
    factor = max(0.5, min(2.0, factor))
    n = int(len(samples) / factor)
    if n < 2:
        return samples
    idx = np.linspace(0, len(samples) - 1, n)
    return np.interp(idx, np.arange(len(samples)), samples).astype(np.float32)


def synthesize_pcm(text, rate=None, speed=None):
    """Возвращает (pcm_int16_bytes, sample_rate) или (None, 0)."""
    if not text or not str(text).strip():
        return None, 0
    model = _load()
    if model is None:
        return None, 0

    rate = (rate or RATE).strip()
    speed = SPEED if speed is None else speed
    # Цифры -> словами, плюс ударения: без этого модель читает числа неверно
    spoken = _prepare_for_speech(text)
    prepared = russian_text.normalize(spoken) if russian_text else spoken
    clean = _silero_safe_text(_escape(prepared))
    if not clean or not re.search(r"[А-Яа-яЁё0-9]", clean):
        print("[Голос] В ответе нет текста, который можно озвучить русским голосом.")
        return None, 0

    try:
        import numpy as np
        if rate in _VALID_RATES and rate != "medium":
            ssml = f'<speak><prosody rate="{rate}">{clean}</prosody></speak>'
            audio = model.apply_tts(ssml_text=ssml, speaker=SPEAKER,
                                    sample_rate=SAMPLE_RATE,
                                    put_accent=True, put_yo=True)
        else:
            audio = model.apply_tts(text=clean, speaker=SPEAKER,
                                    sample_rate=SAMPLE_RATE,
                                    put_accent=True, put_yo=True)
        samples = audio.numpy() if hasattr(audio, "numpy") else np.asarray(audio)
        samples = _speed_up(samples, speed)
        samples = np.clip(samples, -1.0, 1.0)
        return (samples * 32767).astype(np.int16).tobytes(), SAMPLE_RATE
    except Exception as exc:
        # SSML мог не понравиться - пробуем обычным текстом
        try:
            import numpy as np
            audio = model.apply_tts(text=clean, speaker=SPEAKER,
                                    sample_rate=SAMPLE_RATE,
                                    put_accent=True, put_yo=True)
            samples = audio.numpy() if hasattr(audio, "numpy") else np.asarray(audio)
            samples = _speed_up(samples, speed)
            samples = np.clip(samples, -1.0, 1.0)
            return (samples * 32767).astype(np.int16).tobytes(), SAMPLE_RATE
        except Exception as fallback_exc:
            print(f"[Голос] Ошибка синтеза Silero: {type(exc).__name__}: {exc}; "
                  f"повтор без SSML: {type(fallback_exc).__name__}: {fallback_exc}")
            return None, 0


def warmup():
    def run():
        try:
            synthesize_pcm("Готов")
        except Exception:
            pass
    threading.Thread(target=run, name="silero-warmup", daemon=True).start()


if __name__ == "__main__":
    import wave
    text = "Здравствуйте, сэр. Система Арсенал к работе готова. Все модули запущены."
    print(f"Модель: {MODEL_ID} | диктор: {SPEAKER} | скорость: {RATE} x{SPEED:g}")
    pcm, sr = synthesize_pcm(text)
    if pcm:
        with wave.open("silero_test.wav", "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(sr)
            f.writeframes(pcm)
        print(f"OK -> silero_test.wav ({len(pcm) / 2 / sr:.1f} сек)")
    else:
        print("Не удалось синтезировать.")
