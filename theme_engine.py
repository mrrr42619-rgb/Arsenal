# -*- coding: utf-8 -*-
"""
theme_engine.py - движок оформления "Арсенала".

Отвечает за:
  * набор стилевых свойств (токенов) - каждое меняется отдельно:
    цвета, форма углов, толщина рамок, стиль кнопок, шрифты, отступы;
  * фон окна: сплошной цвет, картинка, GIF или видео (с размытием,
    затемнением и режимом вписывания);
  * готовые пресеты и сохранение своих тем в JSON.

Работает без сторонних библиотек, но с Pillow доступны картинки и GIF,
а с OpenCV - видео. Если их нет, движок молча падает обратно на цвет.
"""

import importlib.util
import json
import os
import threading

# Номер сборки оформления. Виден в окне (вкладка «Стиль», блок «СБРОС»)
# и в ПРОВЕРКА.py - чтобы сразу понять, обновлены файлы или нет.
VERSION = "9"

_HERE = os.path.dirname(os.path.abspath(__file__))
PRESETS_FILE = os.path.join(_HERE, "мои_темы.json")

# --- необязательные библиотеки ---
try:
    from PIL import Image, ImageTk, ImageFilter, ImageEnhance, ImageSequence
    PIL_OK = True
except Exception:
    PIL_OK = False

CV2_OK = None      # None = ещё не проверяли; True/False - результат


def cv2_module():
    """
    OpenCV подключается только когда действительно нужен видеофон.

    Он весит десятки мегабайт и грузится ~100 мс, а окно с обычной
    картинкой или сплошным цветом без него открывается быстрее.
    """
    global CV2_OK
    if CV2_OK is not None:
        return globals().get("cv2") if CV2_OK else None
    try:
        import cv2 as _cv2
    except Exception:
        CV2_OK = False
        return None
    globals()["cv2"] = _cv2
    CV2_OK = True
    return _cv2


# ============================ ТОКЕНЫ ============================
# Каждое свойство меняется независимо. Значения по умолчанию - тема "Ночная".

DEFAULT_STYLE = {
    # ---- цвета ----
    "bg":          "#0e1116",   # фон окна
    "panel":       "#161b22",   # карточки
    "border":      "#232a34",   # рамки
    "fg":          "#c9d1d9",   # основной текст
    "dim":         "#7d8590",   # подписи
    "accent":      "#2f81f7",   # акцент
    "accent_text": "#ffffff",   # текст на акценте
    "log_bg":      "#0b0e13",   # фон журнала
    "field":       "#0d1117",   # поля ввода
    "hover":       "#1f2630",   # подсветка при наведении
    # ---- цвета ролей в журнале ----
    "green":       "#3fb950",   # ответы ассистента
    "yellow":      "#d29922",   # настройки
    "red":         "#f85149",   # ошибки
    "purple":      "#bc8cff",   # мозг
    "cyan":        "#39c5cf",   # голос
    # ---- форма ----
    "card_radius":   10,        # скругление карточек   0-28
    "button_radius": 8,         # скругление кнопок     0-24
    "border_width":  1,         # толщина рамок         0-3
    # ---- кнопки ----
    "button_style": "flat",     # flat | outline | pill | glass | gradient
    "button_height": 34,        # высота кнопок 26-48
    # ---- шрифты ----
    "ui_font":    "Segoe UI",
    "mono_font":  "Consolas",
    "ui_size":    9,            # размер интерфейса 8-14
    "font_size":  10,           # размер журнала    8-18
    # ---- интервалы ----
    "pad":       12,            # внутренний отступ карточки 6-24
    "gap":        8,            # между элементами           2-18
    "card_gap":   9,            # между карточками           2-20
    "edge":      18,            # от края окна               6-32
    # ---- прозрачность поверх фона (0 - насквозь, 100 - сплошной) ----
    "panel_alpha": 100,         # карточки боковой панели 0-100
    "side_alpha":  100,         # вся боковая панель      0-100
    "log_alpha":   100,         # окно вывода (журнал)    0-100
    # ---- фон ----
    "bg_mode": "color",         # color | image | gif | video
    "bg_path": "",              # путь к файлу
    "bg_fit":  "fill",          # fill | fit | stretch | tile | center
    "bg_blur":  0,              # размытие   0-20
    "bg_dim":   35,             # затемнение 0-85
    "bg_fps":   20,             # кадров/с для GIF и видео 5-30
}

# Подсказки для окна настроек: (заголовок, ключ, тип, минимум, максимум)
COLOR_FIELDS = [
    ("Фон окна",        "bg"),
    ("Карточки",        "panel"),
    ("Рамки",           "border"),
    ("Текст",           "fg"),
    ("Подписи",         "dim"),
    ("Акцент",          "accent"),
    ("Фон журнала",     "log_bg"),
    ("Поля ввода",      "field"),
    ("Ответы",          "green"),
    ("Настройки",       "yellow"),
    ("Ошибки",          "red"),
    ("Мозг",            "purple"),
    ("Голос",           "cyan"),
]

SHAPE_FIELDS = [
    ("Углы карточек", "card_radius",   0, 28),
    ("Углы кнопок",   "button_radius", 0, 24),
    ("Толщина рамок", "border_width",  0, 3),
    ("Высота кнопок", "button_height", 26, 48),
]

# Прозрачность работает только поверх картинки/GIF/видео.
ALPHA_FIELDS = [
    ("Панель справа", "side_alpha",  0, 100),
    ("Окно вывода",   "log_alpha",   0, 100),
    ("Карточки",      "panel_alpha", 0, 100),
]

SPACING_FIELDS = [
    ("Внутри карточки", "pad",      6, 24),
    ("Между карточек",  "card_gap", 2, 20),
    ("От края окна",    "edge",     6, 32),
]

BG_MODES = {
    "color": "Цвет",
    "image": "Картинка",
    "gif":   "GIF",
    "video": "Видео",
}

BUTTON_STYLES = {
    "flat":     "Плоские",
    "outline":  "Контурные",
    "pill":     "Скруглённые",
    "glass":    "Стеклянные",
    "gradient": "С градиентом",
}

FIT_MODES = {
    "fill":    "Заполнить",
    "fit":     "Вписать",
    "stretch": "Растянуть",
    "tile":    "Замостить",
    "center":  "По центру",
}

FONT_CHOICES = ["Segoe UI", "Arial", "Calibri", "Tahoma", "Verdana",
                "Georgia", "Times New Roman", "Trebuchet MS"]
MONO_CHOICES = ["Consolas", "Cascadia Mono", "Courier New", "Lucida Console",
                "DejaVu Sans Mono", "Fira Code"]


# ============================ ПРЕСЕТЫ ============================

def _preset(title, **changes):
    style = dict(DEFAULT_STYLE)
    style.update(changes)
    style["title"] = title
    return style


PRESETS = {
    "night": _preset("Ночная"),
    "graphite": _preset(
        "Графит", bg="#1c1c1e", panel="#252528", border="#34343a",
        fg="#e4e4e7", dim="#8e8e93", accent="#0a84ff", log_bg="#161618",
        field="#161618", hover="#2f2f34", green="#30d158", yellow="#ffd60a",
        red="#ff453a", purple="#bf5af2", cyan="#64d2ff"),
    "amoled": _preset(
        "Чёрная", bg="#000000", panel="#0a0a0a", border="#1f1f1f",
        fg="#e6e6e6", dim="#7a7a7a", accent="#1e90ff", log_bg="#000000",
        field="#0a0a0a", hover="#161616", green="#00e676", yellow="#ffc400",
        red="#ff5252", purple="#e040fb", cyan="#18ffff",
        card_radius=6, button_radius=4),
    "matrix": _preset(
        "Матрица", bg="#04140a", panel="#08210f", border="#0f3d1d",
        fg="#4ade80", dim="#2f7d4f", accent="#22c55e", log_bg="#020e06",
        field="#08210f", hover="#0d3319", green="#4ade80", yellow="#a3e635",
        red="#ef4444", purple="#34d399", cyan="#2dd4bf",
        button_style="outline", mono_font="Consolas"),
    "ocean": _preset(
        "Океан", bg="#0b1a2b", panel="#122740", border="#1b3a5c",
        fg="#d6e6f5", dim="#7fa3c4", accent="#38bdf8", log_bg="#081522",
        field="#0f2136", hover="#183651", green="#4ade80", yellow="#fbbf24",
        red="#fb7185", purple="#a78bfa", cyan="#22d3ee",
        card_radius=14, button_radius=12),
    "amber": _preset(
        "Терминал", bg="#17130b", panel="#221c10", border="#3a2f1a",
        fg="#f0c674", dim="#a08a5b", accent="#ffb700", accent_text="#1a1206",
        log_bg="#100d07", field="#221c10", hover="#302614", green="#b5bd68",
        yellow="#f0c674", red="#cc6666", purple="#d3869b", cyan="#8ec07c",
        button_style="outline", card_radius=4, button_radius=3),
    "light": _preset(
        "Светлая", bg="#f2f4f7", panel="#ffffff", border="#d8dee6",
        fg="#1f2328", dim="#6b7280", accent="#0969da", log_bg="#ffffff",
        field="#f6f8fa", hover="#e9edf2", green="#1a7f37", yellow="#9a6700",
        red="#cf222e", purple="#8250df", cyan="#1b7c83"),
    "purple": _preset(
        "Аметист", bg="#140f1f", panel="#1e1730", border="#302447",
        fg="#e2d9f3", dim="#9b8bb4", accent="#a855f7", log_bg="#0f0b18",
        field="#191228", hover="#2a2040", green="#4ade80", yellow="#fbbf24",
        red="#fb7185", purple="#c084fc", cyan="#22d3ee",
        card_radius=16, button_radius=14, button_style="pill"),
    "rose": _preset(
        "Закат", bg="#1a1015", panel="#261720", border="#3d2432",
        fg="#f5dde6", dim="#b58ea0", accent="#f43f5e", log_bg="#140b10",
        field="#20131b", hover="#33202c", green="#4ade80", yellow="#fbbf24",
        red="#fb7185", purple="#e879f9", cyan="#2dd4bf",
        card_radius=14, button_radius=20, button_style="pill"),
    "nord": _preset(
        "Север", bg="#2e3440", panel="#3b4252", border="#4c566a",
        fg="#eceff4", dim="#9aa5b8", accent="#88c0d0", accent_text="#2e3440",
        log_bg="#272c36", field="#353c4a", hover="#48505f", green="#a3be8c",
        yellow="#ebcb8b", red="#bf616a", purple="#b48ead", cyan="#8fbcbb",
        card_radius=8, button_radius=6),
}


# ============================ ХРАНИЛИЩЕ ============================

_style = dict(DEFAULT_STYLE)
_listeners = []
_lock = threading.RLock()


def style():
    """Текущий стиль целиком."""
    with _lock:
        return dict(_style)


def get(key, default=None):
    with _lock:
        return _style.get(key, DEFAULT_STYLE.get(key, default))


def set_token(key, value, notify=True):
    """Меняет одно свойство. Возвращает True, если значение изменилось."""
    with _lock:
        if key not in DEFAULT_STYLE and key != "title":
            return False
        if _style.get(key) == value:
            return False
        _style[key] = value
    _save_current()
    if notify:
        _notify()
    return True


def update(values, notify=True):
    """Меняет сразу несколько свойств."""
    changed = False
    with _lock:
        for key, value in (values or {}).items():
            if key in DEFAULT_STYLE or key == "title":
                if _style.get(key) != value:
                    _style[key] = value
                    changed = True
    if changed:
        _save_current()
        if notify:
            _notify()
    return changed


def apply_preset(name):
    """Применяет готовую тему (свою или встроенную)."""
    preset = PRESETS.get(name) or custom_presets().get(name)
    if not preset:
        return False
    with _lock:
        _style.clear()
        _style.update(DEFAULT_STYLE)
        _style.update(preset)
        _style["preset"] = name
    _save_current()
    _notify()
    return True


def reset():
    apply_preset("night")


def on_change(callback):
    _listeners.append(callback)
    return callback


def _notify():
    for callback in list(_listeners):
        try:
            callback()
        except Exception as exc:
            print(f"[Стиль] Ошибка обработчика: {exc}")


def _save_current():
    try:
        import config
        config.set_value("style", style(), notify=False)
    except Exception:
        pass


def load_from_config():
    """Читает сохранённый стиль при запуске."""
    try:
        import config
        stored = config.get("style") or {}
        if isinstance(stored, dict) and stored:
            with _lock:
                _style.clear()
                _style.update(DEFAULT_STYLE)
                for key, value in stored.items():
                    if key in DEFAULT_STYLE or key in ("title", "preset"):
                        _style[key] = value
    except Exception:
        pass
    return style()


# ---- свои сохранённые темы ----

def custom_presets():
    if not os.path.isfile(PRESETS_FILE):
        return {}
    try:
        with open(PRESETS_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_preset(name):
    """Сохраняет текущий стиль как свою тему."""
    name = (name or "").strip()
    if not name:
        return False, "Введите название темы."
    if name in PRESETS:
        return False, "Такое название занято встроенной темой."
    data = custom_presets()
    current = style()
    current["title"] = name
    data[name] = current
    try:
        with open(PRESETS_FILE, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        return True, f"Тема «{name}» сохранена."
    except Exception as exc:
        return False, f"Не удалось сохранить: {exc}"


def delete_preset(name):
    data = custom_presets()
    if name not in data:
        return False, "Это встроенная тема, её нельзя удалить."
    data.pop(name)
    try:
        with open(PRESETS_FILE, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
        return True, f"Тема «{name}» удалена."
    except Exception as exc:
        return False, f"Не удалось удалить: {exc}"


def all_presets():
    """{ключ: название} - встроенные и свои."""
    names = {key: value.get("title", key) for key, value in PRESETS.items()}
    for key, value in custom_presets().items():
        names[key] = value.get("title", key)
    return names


# ============================ ЦВЕТА ============================

def hex_to_rgb(value):
    value = str(value or "").strip().lstrip("#")
    if len(value) == 3:
        value = "".join(char * 2 for char in value)
    if len(value) != 6:
        return (0, 0, 0)
    try:
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return (0, 0, 0)


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(c))) for c in rgb)


def mix(color_a, color_b, ratio):
    """Смешивает два цвета: ratio=0 - первый, ratio=1 - второй."""
    first, second = hex_to_rgb(color_a), hex_to_rgb(color_b)
    return rgb_to_hex(tuple(first[i] + (second[i] - first[i]) * ratio
                            for i in range(3)))


def lighten(color, amount=0.12):
    return mix(color, "#ffffff", amount)


def darken(color, amount=0.12):
    return mix(color, "#000000", amount)


def is_light(color):
    red, green, blue = hex_to_rgb(color)
    return (red * 299 + green * 587 + blue * 114) / 1000 > 140


def readable_on(color):
    """Чёрный или белый текст - смотря что читается на фоне."""
    return "#111111" if is_light(color) else "#ffffff"


# ============================ ФОН ============================

class Background:
    """
    Готовит кадры фона: картинка, GIF или видео.
    Кадры отдаются как PhotoImage нужного размера.
    """

    def __init__(self):
        self.frames = []          # список PIL-кадров (для GIF)
        self.index = 0
        self.video = None
        self.size = (0, 0)
        self.mode = "color"
        self.path = ""
        self.error = ""
        self._cache_key = None
        self._cache_photo = None
        self._scale_key = None    # какой ресайз уже посчитан
        self._scaled = None       # результат ресайза (до размытия/затемнения)
        self.last_pil = None      # последний готовый кадр (PIL) под размер окна

    # ---------- загрузка ----------

    def load(self, mode, path, size):
        """Готовит источник. Возвращает True, если фон доступен."""
        self.close()
        self.mode, self.path, self.size = mode, path, size
        self.error = ""
        if mode == "color" or not path:
            return False
        if not os.path.isfile(path):
            self.error = "файл не найден"
            return False
        if not PIL_OK:
            self.error = "нужна библиотека Pillow"
            return False

        try:
            if mode == "video":
                cv = cv2_module()
                if cv is None:
                    self.error = "для видео нужна библиотека opencv-python"
                    return False
                self.video = cv.VideoCapture(path)
                if not self.video.isOpened():
                    self.error = "не удалось открыть видео"
                    self.video = None
                    return False
                return True

            image = Image.open(path)
            if mode == "gif" or getattr(image, "is_animated", False):
                self.frames = []
                for frame in ImageSequence.Iterator(image):
                    self.frames.append(frame.convert("RGB").copy())
                    if len(self.frames) >= 240:      # ограничение по памяти
                        break
                return bool(self.frames)
            self.frames = [image.convert("RGB")]
            return True
        except Exception as exc:
            self.error = str(exc)[:80]
            return False

    def close(self):
        if self.video is not None:
            try:
                self.video.release()
            except Exception:
                pass
        self.video = None
        self.frames = []
        self.index = 0
        self._cache_key = None
        self._cache_photo = None
        self._scale_key = None
        self._scaled = None

    def reset_cache(self, resize_too=False):
        """
        Сбрасывает кэш кадра. Ресайз трогаем только когда изменился
        размер окна или режим вписывания - он самый дорогой.
        """
        self._cache_key = None
        if resize_too:
            self._scale_key = None
            self._scaled = None

    @property
    def animated(self):
        return self.video is not None or len(self.frames) > 1

    # ---------- выдача кадра ----------

    def _next_pil(self):
        if self.video is not None:
            cv = cv2_module()
            if cv is None:
                return None
            ok, frame = self.video.read()
            if not ok:
                self.video.set(cv.CAP_PROP_POS_FRAMES, 0)
                ok, frame = self.video.read()
                if not ok:
                    return None
            frame = cv.cvtColor(frame, cv.COLOR_BGR2RGB)
            return Image.fromarray(frame)
        if not self.frames:
            return None
        image = self.frames[self.index % len(self.frames)]
        self.index += 1
        return image

    # Быстрый пересчёт картинки: включается, пока тянут край окна. LANCZOS
    # на полноэкранных обоях занимает сотни миллисекунд - окно «залипает».
    # BILINEAR в разы дешевле, а разница на глаз почти незаметна.
    def поставить_быстрый(self, быстро=True):
        """Включает/выключает быстрый пересчёт картинки (для перетаскивания)."""
        self._быстро = bool(быстро)

    def frame(self, size, fit="fill", blur=0, dim=0, быстро=None):
        """Возвращает PhotoImage под текущий размер окна."""
        if not PIL_OK:
            return None
        if быстро is None:
            быстро = getattr(self, "_быстро", False)
        width, height = max(1, int(size[0])), max(1, int(size[1]))
        image = self._next_pil()
        if image is None:
            return None

        # статичную картинку не пересобираем зря
        key = (width, height, fit, blur, dim, self.path, self.index
               if self.animated else 0)
        if not self.animated and key == self._cache_key:
            return self._cache_photo

        try:
            # Масштабирование - самая дорогая операция, а при движении
            # ползунков размытия/затемнения размер не меняется. Поэтому
            # результат ресайза держим отдельно и переиспользуем.
            scale_key = (width, height, fit, self.path,
                         self.index if self.animated else 0)
            if scale_key == self._scale_key and self._scaled is not None:
                image = self._scaled
            else:
                if быстро and fit == "stretch":
                    image = image.resize((width, height), Image.BILINEAR)
                else:
                    image = self._resize(image, (width, height), fit)
                self._scale_key = scale_key
                self._scaled = image

            # Размытие полноэкранной картинки - тоже дорого; пока тянут окно,
            # его пропускаем: картинка всё равно перерисуется после отпускания.
            if blur and not быстро:
                image = image.filter(ImageFilter.GaussianBlur(radius=blur))
            if dim:
                image = ImageEnhance.Brightness(image).enhance(
                    max(0.05, 1.0 - dim / 100.0))
            self.last_pil = image
            # перерисовываем в готовый PhotoImage, если размер совпал
            photo = self._cache_photo
            if photo is not None and (photo.width(), photo.height()) == \
                    image.size:
                photo.paste(image)
            else:
                photo = ImageTk.PhotoImage(image)
        except Exception as exc:
            self.error = str(exc)[:80]
            return None

        self._cache_key = key
        self._cache_photo = photo
        return photo

    @staticmethod
    def _resize(image, size, fit):
        width, height = size
        source_w, source_h = image.size
        if source_w <= 0 or source_h <= 0:
            return image

        if fit == "stretch":
            return image.resize((width, height), Image.LANCZOS)

        if fit == "tile":
            canvas = Image.new("RGB", (width, height))
            for x in range(0, width, source_w):
                for y in range(0, height, source_h):
                    canvas.paste(image, (x, y))
            return canvas

        if fit == "center":
            canvas = Image.new("RGB", (width, height), (0, 0, 0))
            canvas.paste(image, ((width - source_w) // 2,
                                 (height - source_h) // 2))
            return canvas

        # fill - заполнить с обрезкой; fit - вписать целиком
        scale = (max if fit == "fill" else min)(width / source_w,
                                                height / source_h)
        new_size = (max(1, int(source_w * scale)), max(1, int(source_h * scale)))
        image = image.resize(new_size, Image.LANCZOS)
        if fit == "fill":
            left = (new_size[0] - width) // 2
            top = (new_size[1] - height) // 2
            return image.crop((left, top, left + width, top + height))
        canvas = Image.new("RGB", (width, height), (0, 0, 0))
        canvas.paste(image, ((width - new_size[0]) // 2,
                             (height - new_size[1]) // 2))
        return canvas


def crop_photo(image, box, reuse=None):
    """Вырезает кусок кадра под конкретный виджет -> PhotoImage.

    Если подходит ранее созданная PhotoImage, обновляем её на месте — это
    сокращает мерцание при прокрутке стеклянных карточек.
    """
    if not PIL_OK or image is None:
        return None
    x, y, width, height = [int(v) for v in box]
    if width < 1 or height < 1:
        return None
    base = image.getpixel((0, 0)) if image.size[0] and image.size[1] else (0, 0, 0)
    part = crop_pil(image, (x, y, width, height), rgb_to_hex(base))
    try:
        if reuse is not None and (reuse.width(), reuse.height()) == (width, height):
            reuse.paste(part)
            return reuse
        return ImageTk.PhotoImage(part)
    except Exception:
        try:
            return ImageTk.PhotoImage(part)
        except Exception:
            return None


def crop_pil(image, box, color):
    """Просто вырезает кусок кадра, ничего не смешивая."""
    if not PIL_OK or image is None:
        return None
    x, y, width, height = [int(v) for v in box]
    if width < 1 or height < 1:
        return None
    full_w, full_h = image.size
    left, top = max(0, x), max(0, y)
    right, bottom = min(x + width, full_w), min(y + height, full_h)
    if right <= left or bottom <= top:
        return Image.new("RGB", (width, height), hex_to_rgb(color))
    part = image.crop((left, top, right, bottom))
    if part.size != (width, height):
        canvas = Image.new("RGB", (width, height), hex_to_rgb(color))
        canvas.paste(part, (left - x, top - y))
        part = canvas
    return part


def blend_pil(image, box, color, alpha):
    """Готовит кусок обоев, смешанный с цветом панели (PIL-картинка)."""
    if not PIL_OK or image is None:
        return None
    x, y, width, height = [int(v) for v in box]
    if width < 1 or height < 1:
        return None
    alpha = max(0, min(100, int(alpha)))
    full_w, full_h = image.size
    # виджет может частично уехать за край кадра (например при прокрутке):
    # берём пересечение и кладём его на своё место, иначе рисунок «съедет»
    left, top = max(0, x), max(0, y)
    right, bottom = min(x + width, full_w), min(y + height, full_h)
    if right <= left or bottom <= top:
        part = Image.new("RGB", (width, height), hex_to_rgb(color))
    else:
        part = image.crop((left, top, right, bottom))
        if part.size != (width, height):
            canvas = Image.new("RGB", (width, height), hex_to_rgb(color))
            canvas.paste(part, (left - x, top - y))
            part = canvas
    if alpha:
        overlay = Image.new("RGB", part.size, hex_to_rgb(color))
        part = Image.blend(part, overlay, alpha / 100.0)
    return part


_LAYERS = {}


def layer_for(image, color, alpha, gen):
    """
    Целый кадр, уже смешанный с цветом панели. Раньше смешивание считалось
    для каждого кусочка отдельно (полсотни раз за перерисовку) - теперь
    один раз на кадр, а кусочки просто вырезаются. Это и даёт плавность.
    """
    if not PIL_OK or image is None:
        return None
    alpha = max(0, min(100, int(alpha)))
    key = (str(color), alpha, gen, image.size)
    ready = _LAYERS.get(key)
    if ready is not None:
        return ready
    # держим только слои текущего кадра, иначе память растёт
    for old_key in [k for k in _LAYERS if k[2] != gen]:
        _LAYERS.pop(old_key, None)
    if len(_LAYERS) > 12:
        _LAYERS.clear()
    if alpha <= 0:
        ready = image
    else:
        overlay = Image.new("RGB", image.size, hex_to_rgb(color))
        ready = Image.blend(image, overlay, alpha / 100.0)
    _LAYERS[key] = ready
    return ready


def blend_crop(image, box, color, alpha, reuse=None, gen=None):
    """
    Кусок обоев как PhotoImage. Если передать `reuse` - готовый PhotoImage
    того же размера, - картинка перерисуется в него: это в разы быстрее,
    чем создавать новый объект на каждое движение ползунка.
    """
    if gen is not None:
        # быстрый путь: берём кусок из уже смешанного кадра
        layer = layer_for(image, color, alpha, gen)
        part = crop_pil(layer, box, color) if layer is not None else None
    else:
        part = blend_pil(image, box, color, alpha)
    if part is None:
        return None
    try:
        if reuse is not None and (reuse.width(), reuse.height()) == part.size:
            reuse.paste(part)
            return reuse
        return ImageTk.PhotoImage(part)
    except Exception:
        try:
            return ImageTk.PhotoImage(part)
        except Exception:
            return None


_TONES = {}


def region_tone(image, box, gen=None):
    """Средний цвет куска кадра - для подмешивания в цвет панели."""
    if not PIL_OK or image is None:
        return None
    x, y, width, height = [int(v) for v in box]
    if width < 1 or height < 1:
        return None
    if gen is not None:
        key = (gen, x, y, width, height)
        ready = _TONES.get(key)
        if ready is not None:
            return ready
        if len(_TONES) > 400:
            _TONES.clear()
    full_w, full_h = image.size
    part = image.crop((max(0, x), max(0, y),
                       min(x + width, full_w), min(y + height, full_h)))
    if not part.size[0] or not part.size[1]:
        return None
    try:
        # BOX - это обычное усреднение: результат тот же, что у LANCZOS,
        # но считается в разы быстрее (важно при прокрутке)
        tone = rgb_to_hex(part.resize((1, 1), Image.BOX).getpixel((0, 0)))
        if gen is not None:
            _TONES[key] = tone
        return tone
    except Exception:
        return None


def blend_panel(tone, style_dict=None, alpha=None):
    """Цвет панели поверх конкретного участка фона с учётом непрозрачности."""
    data = style_dict or style()
    panel = data.get("panel", "#161b22")
    if not tone:
        return panel
    if alpha is None:
        alpha = data.get("panel_alpha", 100)
    alpha = max(0, min(100, int(alpha)))
    if alpha >= 99:
        return panel
    return mix(tone, panel, alpha / 100.0)


def average_color(path, mode="image"):
    """
    Средний цвет фонового файла. Нужен, чтобы панели «сливались» с фоном
    при полупрозрачности: настоящей альфы у виджетов Tk нет, поэтому
    подмешиваем к цвету панели усреднённый тон картинки.
    """
    if not PIL_OK or not path or not os.path.isfile(path):
        return None
    try:
        if mode == "video":
            cv = cv2_module()
            if cv is None:
                return None
            capture = cv.VideoCapture(path)
            ok, frame = capture.read()
            capture.release()
            if not ok:
                return None
            frame = cv.cvtColor(frame, cv.COLOR_BGR2RGB)
            image = Image.fromarray(frame)
        else:
            image = Image.open(path).convert("RGB")
        small = image.resize((1, 1), Image.LANCZOS)
        return rgb_to_hex(small.getpixel((0, 0)))
    except Exception:
        return None


def effective_panel(style_dict=None):
    """
    Цвет панели с учётом фона и непрозрачности.
    При сплошном фоне возвращает обычный цвет панели.
    """
    data = style_dict or style()
    panel = data.get("panel", "#161b22")
    if data.get("bg_mode", "color") == "color" or not data.get("bg_path"):
        return panel
    alpha = max(0, min(100, int(data.get("panel_alpha", 100))))
    if alpha >= 99:
        return panel
    tone = average_color(data.get("bg_path"), data.get("bg_mode", "image"))
    if not tone:
        return panel
    # затемнение фона учитываем, иначе панель окажется светлее подложки
    dim = max(0, min(85, int(data.get("bg_dim", 35))))
    tone = mix(tone, "#000000", dim / 100.0)
    return mix(tone, panel, alpha / 100.0)


def detect_mode(path):
    """Определяет тип файла по расширению."""
    ext = os.path.splitext(str(path or ""))[1].lower()
    if ext == ".gif":
        return "gif"
    if ext in (".mp4", ".avi", ".mkv", ".mov", ".webm", ".m4v", ".wmv"):
        return "video"
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tiff"):
        return "image"
    return "image"


def has_opencv():
    """
    Есть ли OpenCV - без его загрузки.

    Проверяем наличие модуля, но не импортируем: сам импорт стоит ~100 мс
    и нужен только для видеофона. Так окно со картинкой открывается быстро.
    """
    if CV2_OK is not None:
        return bool(CV2_OK)
    try:
        return importlib.util.find_spec("cv2") is not None
    except Exception:
        return False


def capabilities():
    """Что доступно на этом компьютере (без тяжёлых импортов)."""
    opencv = has_opencv()
    return {
        "image": PIL_OK,
        "gif": PIL_OK,
        "video": PIL_OK and opencv,
        "pillow": PIL_OK,
        "opencv": opencv,
    }


load_from_config()
