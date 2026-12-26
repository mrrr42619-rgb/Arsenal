# -*- coding: utf-8 -*-
"""
config.py - живые настройки "Арсенала".

Настройки хранятся в arsenal_config.json рядом с программой и меняются
на лету из окна управления: слово активации, скорость речи, диктор и т.д.
Изменения применяются сразу, без перезапуска.
"""

import json
import os
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(_HERE, "arsenal_config.json")

# Значения по умолчанию
DEFAULTS = {
    "wake_word": "арсенал",
    "wake_variants": [],        # дополнительные варианты, задаёт пользователь
    "speaker": "eugene",        # eugene, aidar (муж.) / kseniya, xenia, baya (жен.)
    "address_style": "sir",     # sir | maam | none — обращение к пользователю
    "rate": "medium",           # x-slow | slow | medium | fast | x-fast
    "speed": 1.0,               # точная подстройка 0.85 - 1.30
    "volume": 1.0,              # громкость 0.2 - 1.0
    "answer_timeout": 12,       # сколько секунд ждать ответ
    "use_gigachat": True,       # использовать GigaChat
    # Нейросеть одна - облачный GigaChat. Локальную Qwen убрали: она висела
    # в памяти отдельным сервером и грузила процессор и видеокарту в фоне.
    "ai_provider": "gigachat",  # только gigachat
    "local_model_tier": "16gb",  # 16gb = Qwen3-8B, 32gb = Qwen3-14B
    "verified_answers": True,   # при включении ответы сначала сверяются с источниками
    "microphone_lock": {},      # название и аудиосистема закреплённого микрофона
    # Распознавание речи, переключает человек в настройках:
    # google - онлайн (как было всегда), offline - без интернета.
    "speech_engine": "google",
    "phrase_pause": 1.05,
    "speech_timing": False,
    "show_window_on_start": True,
    "window_locked": False,
    "voice_wave": True,
    "window_rect": None,  # ширина, высота и положение обычного окна
    "log_lines": 500,
    "app_match_mode": "normal",
    "app_nicknames": {},
    # --- внешний вид окна ---
    "theme": "night",           # см. THEMES ниже
    "accent": "",               # свой цвет акцента, например "#ff8800"; пусто = из темы
    "font_size": 10,            # размер шрифта лога
    "opacity": 1.0,             # прозрачность окна 0.6 - 1.0
    "always_on_top": False,     # окно поверх других
    "show_time": True,          # показывать время у строк лога
    "compact": False,           # скрыть правую панель настроек
    # --- Яндекс Музыка ---
    # Какой из двух программ управлять: "sun" - Солнышко (доработанный
    # клиент), "standard" - обычное приложение Яндекса.
    "music_app": "standard",
    # Пути к программам, чтобы узнавать их в следующий раз.
    "music_exe_sun": "",
    "music_exe_standard": "",
    # Приложения из Microsoft Store нельзя запустить по пути: Windows
    # не даёт открывать файлы внутри WindowsApps. Для них запоминаем
    # идентификатор приложения Application User Model ID.
    "music_aumid_sun": "",
    "music_aumid_standard": "",
    # «Жёсткий режим» для упрямых программ: окно на миг выводится
    # вперёд и команда подаётся медиа-клавишей.
    "music_hard_sun": False,
    "music_hard_standard": False,
    # свои слова активации: {"имя": ["вариант", ...]}
    "custom_words": {},
    # варианты, которые пользователь убрал: {"имя": ["вариант", ...]}
    "wake_variants_off": {},
    # полное оформление окна: цвета, форма, шрифты, отступы, фон.
    # Ключи описаны в theme_engine.DEFAULT_STYLE.
    "style": {},
}

# ------------------------- темы оформления -------------------------
# bg - фон, panel - карточки, border - рамки, fg - текст, dim - подписи,
# accent - акцент, log_bg - фон лога, плюс цвета ролей в логе.
THEMES = {
    "night": {
        "title": "Ночная",
        "bg": "#0e1116", "panel": "#161b22", "border": "#232a34",
        "fg": "#c9d1d9", "dim": "#7d8590", "accent": "#2f81f7",
        "log_bg": "#0b0e13", "field": "#0d1117",
        "hover": "#1f2630", "accent_hi": "#4c9aff",
        "green": "#3fb950", "yellow": "#d29922", "red": "#f85149",
        "purple": "#bc8cff", "cyan": "#39c5cf",
    },
    "graphite": {
        "title": "Графит",
        "bg": "#1c1c1e", "panel": "#252528", "border": "#34343a",
        "fg": "#e4e4e7", "dim": "#8e8e93", "accent": "#0a84ff",
        "log_bg": "#161618", "field": "#161618",
        "hover": "#2f2f34", "accent_hi": "#3d9bff",
        "green": "#30d158", "yellow": "#ffd60a", "red": "#ff453a",
        "purple": "#bf5af2", "cyan": "#64d2ff",
    },
    "amoled": {
        "title": "Чёрная",
        "bg": "#000000", "panel": "#0a0a0a", "border": "#1f1f1f",
        "fg": "#e6e6e6", "dim": "#7a7a7a", "accent": "#1e90ff",
        "log_bg": "#000000", "field": "#0a0a0a",
        "hover": "#161616", "accent_hi": "#4aa3ff",
        "green": "#00e676", "yellow": "#ffc400", "red": "#ff5252",
        "purple": "#e040fb", "cyan": "#18ffff",
    },
    "matrix": {
        "title": "Матрица",
        "bg": "#04140a", "panel": "#08210f", "border": "#0f3d1d",
        "fg": "#4ade80", "dim": "#2f7d4f", "accent": "#22c55e",
        "log_bg": "#020e06", "field": "#08210f",
        "hover": "#0d3319", "accent_hi": "#3ee06a",
        "green": "#4ade80", "yellow": "#a3e635", "red": "#ef4444",
        "purple": "#34d399", "cyan": "#2dd4bf",
    },
    "ocean": {
        "title": "Океан",
        "bg": "#0b1a2b", "panel": "#122740", "border": "#1b3a5c",
        "fg": "#d6e6f5", "dim": "#7fa3c4", "accent": "#38bdf8",
        "log_bg": "#081522", "field": "#0f2136",
        "hover": "#183651", "accent_hi": "#5cc9fa",
        "green": "#4ade80", "yellow": "#fbbf24", "red": "#fb7185",
        "purple": "#a78bfa", "cyan": "#22d3ee",
    },
    "amber": {
        "title": "Терминал",
        "bg": "#17130b", "panel": "#221c10", "border": "#3a2f1a",
        "fg": "#f0c674", "dim": "#a08a5b", "accent": "#ffb700",
        "log_bg": "#100d07", "field": "#221c10",
        "hover": "#302614", "accent_hi": "#ffc633",
        "green": "#b5bd68", "yellow": "#f0c674", "red": "#cc6666",
        "purple": "#d3869b", "cyan": "#8ec07c",
    },
    "light": {
        "title": "Светлая",
        "bg": "#f2f4f7", "panel": "#ffffff", "border": "#d8dee6",
        "fg": "#1f2328", "dim": "#6b7280", "accent": "#0969da",
        "log_bg": "#ffffff", "field": "#f6f8fa",
        "hover": "#e9edf2", "accent_hi": "#2a7fe0",
        "green": "#1a7f37", "yellow": "#9a6700", "red": "#cf222e",
        "purple": "#8250df", "cyan": "#1b7c83",
    },
}


def theme():
    """Палитра текущей темы с учётом своего цвета акцента."""
    name = get("theme") or "night"
    palette = dict(THEMES.get(name) or THEMES["night"])
    custom = str(get("accent") or "").strip()
    if custom.startswith("#") and len(custom) in (4, 7):
        palette["accent"] = custom
    return palette

# Готовые наборы вариантов произношения для популярных имён.
# Нужны, чтобы новое слово активации распознавалось так же чётко,
# как и "арсенал": Vosk часто слышит имя неточно.
KNOWN_WAKE_VARIANTS = {
    "арсенал": [
        "арсенал", "арсенл", "орсенал", "арсенало", "арсеналь", "арсенай",
        "арсений", "арсен", "арсенала", "арсеню", "арсенел", "арсенкл",
        "оригинал", "арсена", "arsenal", "маргинал", "кардинал", "терминал",
        "арс", "арсюха",
    ],
    "джарвис": [
        "джарвис", "джарвиз", "джарвес", "джарвист", "жарвис", "джарвик",
        "джарис", "чарвис", "дарвис", "джавис", "джарв", "жарвиз",
        "джарвиса", "джарвису", "джервис", "jarvis", "драйвис", "джарвес",
        "стартовис", "шарвиз",
    ],
    "пятница": [
        "пятница", "пятницу", "пятниц", "пятнице", "пятничка", "птица",
        "пятниса", "пятниза", "пятнеца", "friday", "пятнича",
    ],
    "алиса": [
        "алиса", "алису", "алисе", "алис", "элиса", "алиска", "олиса",
        "лиса", "алисия", "alisa", "алисс",
    ],
    "компьютер": [
        "компьютер", "компьютор", "компютер", "компьютера", "компьютеру",
        "компутер", "комп", "камплюхтер", "computer",
    ],
    "макс": [
        "макс", "максь", "макса", "максу", "маркс", "макс", "max",
        "максим", "мах", "бакс",
    ],
    "феликс": [
        "феликс", "феликса", "феликсу", "фелекс", "феникс", "фликс",
        "фелик", "felix", "феликз",
    ],
    "сократ": [
        "сократ", "сократа", "сократу", "сакрат", "сократе", "сократь",
        "socrat", "сакрать",
    ],
}

_lock = threading.RLock()
_data = dict(DEFAULTS)
_listeners = []


def _atomic_write(path, payload):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def load():
    """Читает настройки с диска. Недостающие ключи берутся из DEFAULTS."""
    global _data
    with _lock:
        merged = dict(DEFAULTS)
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
                    stored = json.load(handle)
                if isinstance(stored, dict):
                    for key, value in stored.items():
                        if key in DEFAULTS:
                            merged[key] = value
            except Exception as exc:
                print(f"[Настройки] Файл повреждён, беру значения по умолчанию: {exc}")
        if merged.get("ai_provider") in ("local", "hybrid"):
            # Старый файл настроек мог помнить Qwen или гибрид. Локальной
            # модели больше нет - молча переводим на GigaChat, иначе Арсенал
            # полез бы поднимать сервер с моделью и грузить компьютер.
            merged["ai_provider"] = "gigachat"
            merged["use_gigachat"] = True
            print("[Настройки] Локальная Qwen убрана из Арсенала; выбран "
                  "облачный GigaChat.")
        elif merged.get("ai_provider") != "gigachat":
            merged["ai_provider"] = "gigachat"
        _data = merged
        return dict(_data)


def save():
    with _lock:
        try:
            _atomic_write(CONFIG_FILE, _data)
            return True
        except Exception as exc:
            print(f"[Настройки] Не удалось сохранить: {exc}")
            return False


def get(key, default=None):
    with _lock:
        if default is None:
            default = DEFAULTS.get(key)
        return _data.get(key, default)


def set_value(key, value, notify=True, persist=True):
    """Меняет настройку и уведомляет подписчиков (применение на лету)."""
    if key == "ai_provider":
        if value in ("local", "hybrid"):
            # Локальной модели больше нет: такие значения не принимаем,
            # чтобы старый код не включил загрузку Qwen обратно.
            print("[Настройки] Локальная Qwen убрана: остаётся облачный GigaChat.")
            value = "gigachat"
        elif value != "gigachat":
            raise ValueError("Доступна одна нейросеть: облачный GigaChat.")
    if key == "local_model_tier" and value not in ("16gb", "32gb"):
        raise ValueError("Доступны профили для 16 и 32 ГБ ОЗУ.")
    with _lock:
        old = _data.get(key)
        if old == value:
            return False
        _data[key] = value
        if persist:
            save()
    if notify:
        for callback in list(_listeners):
            try:
                callback(key, value)
            except Exception as exc:
                print(f"[Настройки] Ошибка обработчика {key}: {exc}")
    return True


# Поиск, повторная попытка, исправление слов, английская модель, псевдонимы.
_APP_THRESHOLDS = {
    "normal": dict(search=72, retry=66, correct=86, english=60, alias=88),
    "strict": dict(search=90, retry=90, correct=92, english=90, alias=94),
}


PAUSE_OPTIONS = {"Очень быстро · 0,50 с": 0.50, "Быстро · 0,75 с": 0.75,
                 "Обычно · 1,05 с": 1.05,
                 "С паузами · 1,50 с": 1.50}


# Пауза конца фразы по умолчанию. 0,75 с вместо 1,05 с: слух отпускает
# фразу быстрее, а слово всё равно успевает договориться. Кому нужно
# иначе - в окне «Распознавание речи» есть все варианты от 0,5 до 1,5 с.
ПАУЗА_ПО_УМОЛЧАНИЮ = 0.75


def phrase_pause():
    value = get("phrase_pause")
    return value if value in PAUSE_OPTIONS.values() else ПАУЗА_ПО_УМОЛЧАНИЮ


def app_threshold(stage):
    mode = "strict" if get("app_match_mode") == "strict" else "normal"
    return _APP_THRESHOLDS[mode][stage]


def app_nicknames():
    """Копия сохранённых имён. Произвольные команды из файла не исполняются."""
    stored = get("app_nicknames")
    if not isinstance(stored, dict):
        return {}
    return {key: value for key, value in stored.items()
            if isinstance(key, str) and isinstance(value, str)
            and value.startswith(("builtin:", "index:", "file:"))}


def save_app_nicknames(names):
    """Публикуем новый набор только после успешной записи на диск."""
    with _lock:
        updated = dict(_data, app_nicknames=dict(names))
        try:
            _atomic_write(CONFIG_FILE, updated)
        except (OSError, ValueError, TypeError) as exc:
            print(f"[Имена] Ошибка сохранения. {exc}")
            return False
        _data["app_nicknames"] = updated["app_nicknames"]
        return True


def all_settings():
    with _lock:
        return dict(_data)


def on_change(callback):
    """Подписаться на изменения настроек: callback(key, value)."""
    _listeners.append(callback)
    return callback


# ------------------------- слово активации -------------------------

def _mutations(word):
    """Генерирует правдоподобные ошибки распознавания для произвольного имени."""
    word = (word or "").strip().lower().replace("ё", "е")
    if not word:
        return []
    out = {word}
    # окончания, которые дописывает распознаватель
    for suffix in ("а", "у", "е", "ы", "ом", "ка"):
        out.add(word + suffix)
    # потеря последней буквы и удвоение
    if len(word) > 3:
        out.add(word[:-1])
    # частые замены звуков
    pairs = (("о", "а"), ("а", "о"), ("е", "и"), ("и", "е"),
             ("с", "з"), ("з", "с"), ("д", "т"), ("т", "д"),
             ("б", "п"), ("в", "ф"), ("г", "к"))
    for src, dst in pairs:
        if src in word:
            out.add(word.replace(src, dst, 1))
    return sorted(out)


# ------------------------- свои слова активации -------------------------

def custom_words():
    """Словарь своих слов: {"имя": [варианты]}."""
    data = get("custom_words") or {}
    return {str(k): list(v or []) for k, v in data.items()} if isinstance(data, dict) else {}


def all_words():
    """Все доступные слова активации: готовые + свои."""
    names = set(KNOWN_WAKE_VARIANTS.keys()) | set(custom_words().keys())
    return sorted(names)


def hidden_variants():
    """Варианты, которые пользователь убрал из списка: {слово: [вариант]}."""
    data = get("wake_variants_off") or {}
    if isinstance(data, dict):
        return {_clean(k): [_clean(v) for v in (vals or [])]
                for k, vals in data.items()}
    return {}


def variants_for(word):
    """Варианты произношения конкретного слова (готовые, свои и автоматические)."""
    word = _clean(word)
    if not word:
        return ()
    out = set(KNOWN_WAKE_VARIANTS.get(word, []))
    out.update(custom_words().get(word, []))
    out.add(word)
    out.update(_mutations(word))
    # убранные пользователем варианты больше не слушаем
    out -= set(hidden_variants().get(word, []))
    out.add(word)              # само слово убрать нельзя
    return tuple(sorted(out))


def add_custom_word(word, variants=None, make_active=False):
    """Добавляет своё слово активации. Возвращает (успех, сообщение)."""
    word = _clean(word)
    ok, message = _validate(word)
    if not ok:
        return False, message
    extra = []
    for item in (variants or []):
        item = _clean(item)
        if item and item != word:
            extra.append(item)
    store = custom_words()
    store[word] = sorted(set(store.get(word, []) + extra))
    set_value("custom_words", store)
    if make_active:
        set_value("wake_word", word)
    total = len(variants_for(word))
    return True, f"Слово «{word}» добавлено ({total} вариантов произношения)."


def add_variant(word, variant):
    """Добавляет один вариант произношения к слову."""
    word, variant = _clean(word), _clean(variant)
    if not word or not variant:
        return False, "Пустое значение."
    if len(variant) < 2:
        return False, "Слишком короткий вариант."
    store = custom_words()
    items = set(store.get(word, []))
    if variant in items or variant in KNOWN_WAKE_VARIANTS.get(word, []):
        return False, f"«{variant}» уже есть в списке."
    items.add(variant)
    store[word] = sorted(items)
    set_value("custom_words", store)
    # если этот вариант раньше прятали - возвращаем его
    спрятанные = hidden_variants()
    if variant in спрятанные.get(word, []):
        спрятанные[word] = [v for v in спрятанные[word] if v != variant]
        set_value("wake_variants_off", спрятанные)
    return True, f"Добавлен вариант «{variant}» для слова «{word}»."


def remove_variant(word, variant):
    """
    Убирает вариант произношения.

    Удалять можно любой вариант - и добавленный вручную, и подобранный
    автоматически. Само слово активации убрать нельзя: без него
    ассистента не позвать.
    """
    word, variant = _clean(word), _clean(variant)
    if not word or not variant:
        return False, "Пустое значение."
    if variant == word:
        return False, ("Это само слово активации - его убрать нельзя. "
                       "Можно удалить слово целиком или выбрать другое.")

    store = custom_words()
    items = set(store.get(word, []))
    if variant in items:
        items.discard(variant)
        store[word] = sorted(items)
        set_value("custom_words", store)
        return True, f"Вариант «{variant}» удалён."

    if variant not in variants_for(word):
        return False, f"«{variant}» нет в списке вариантов."

    # автоматический или встроенный вариант - прячем его
    спрятанные = hidden_variants()
    свои = set(спрятанные.get(word, []))
    свои.add(variant)
    спрятанные[word] = sorted(свои)
    set_value("wake_variants_off", спрятанные)
    return True, f"Вариант «{variant}» удалён."


DEFAULT_WAKE_WORD = "арсенал"


def remove_custom_word(word):
    """
    Удаляет своё слово активации.

    Если удаляют слово, которым сейчас пользуются, Арсенал не
    отказывает, а сам возвращается к обычному имени «арсенал» -
    иначе придуманное слово нельзя было бы убрать вообще.
    """
    word = _clean(word)
    store = custom_words()
    if word not in store:
        return False, "Это не своё слово - встроенные удалить нельзя."

    было_активным = _clean(get("wake_word")) == word
    store.pop(word, None)
    set_value("custom_words", store)

    спрятанные = hidden_variants()
    if word in спрятанные:
        спрятанные.pop(word, None)
        set_value("wake_variants_off", спрятанные)

    if было_активным:
        set_value("wake_word", DEFAULT_WAKE_WORD)
        return True, (f"Слово «{word}» удалено. "
                      f"Теперь отзываюсь на «{DEFAULT_WAKE_WORD}».")
    return True, f"Слово «{word}» удалено."


def wake_variants():
    """Полный список слов, по которым срабатывает ассистент."""
    variants = set(variants_for(get("wake_word") or "арсенал"))
    for extra in (get("wake_variants") or []):
        extra = _clean(extra)
        if extra:
            variants.add(extra)
    return tuple(sorted(variants))


def _clean(word):
    word = str(word or "").strip().lower().replace("ё", "е")
    return " ".join(word.split())


def _validate(word):
    if not word:
        return False, "Слово не может быть пустым."
    if len(word) < 3:
        return False, "Слишком короткое слово - будут ложные срабатывания."
    if len(word) > 20:
        return False, "Слишком длинное слово."
    if not all(char.isalpha() or char.isspace() for char in word):
        return False, "Только буквы, без цифр и знаков."
    return True, ""


def set_wake_word(word):
    """Меняет слово активации. Возвращает (успех, сообщение)."""
    word = _clean(word)
    ok, message = _validate(word)
    if not ok:
        return False, message
    set_value("wake_word", word)
    count = len(wake_variants())
    if word in KNOWN_WAKE_VARIANTS:
        tail = "с подобранными вариантами произношения"
    elif word in custom_words():
        tail = "своё слово"
    else:
        tail = "с автовариантами"
    return True, f"Слово активации: «{word}» ({count} вариантов, {tail})."


load()

