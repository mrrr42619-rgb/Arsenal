# -*- coding: utf-8 -*-
"""
console_ui.py - окно управления "Арсеналом".

Красивая консоль вместо чёрного окна: живой лог, настройки на лету
(слово активации, голос, скорость, громкость), поле ручного ввода,
свои слова активации и оформление (темы, акцент, шрифт, прозрачность).

Окно можно закрыть крестиком - ассистент продолжит работать в фоне.
Вернуть окно: команда "открой консоль" / "открой рабочее пространство".
"""

import os
import queue
import sys
import threading
import time

import config
import theme_engine as te

# Список голосов держим в одном месте - в модуле озвучки.
try:
    from silero_voice import VOICE_TITLES
except Exception:      # torch может быть не установлен - окно всё равно нужно
    VOICE_TITLES = {"eugene": "Евгений - мужской, дикторский баритон",
                    "aidar": "Айдар - мужской, ниже и басовитее",
                    "kseniya": "Ксения - женский, мягкий и тёплый",
                    "xenia": "Ксюша - женский, спокойный и ровный",
                    "baya": "Бая - женский, звонкий"}

try:
    import tkinter as tk
    from tkinter import ttk, colorchooser, filedialog
    TK_OK = True
except Exception:
    TK_OK = False

UI_FONT = ("Segoe UI", 9)
UI_BOLD = ("Segoe UI", 9, "bold")
UI_SMALL = ("Segoe UI", 8)
CAPTION = ("Segoe UI", 8, "bold")
TITLE_FONT = ("Segoe UI Semibold", 16)

# Единая шкала отступов: всё оформление считается от неё, поэтому
# элементы выравниваются между собой без ручной подгонки.
# Отступы задаются стилем и обновляются при каждой перерисовке.
PAD, GAP, CARD_GAP, EDGE = 12, 8, 9, 18
SIDE_W = 296


def _sync_spacing():
    """Подтягивает отступы из движка оформления."""
    global PAD, GAP, CARD_GAP, EDGE, SIDE_W
    PAD = int(te.get("pad", 12))
    GAP = int(te.get("gap", 8))
    CARD_GAP = int(te.get("card_gap", 9))
    EDGE = int(te.get("edge", 18))
    SIDE_W = side_width()


def side_width():
    """Ширина правой панели: крупный шрифт требует больше места."""
    ui_size = int(te.get("ui_size", 9))
    pad = int(te.get("pad", 12))
    return max(290, min(460, int(250 + (ui_size - 9) * 30 + pad * 2)))

# роль в логе -> ключ цвета в палитре темы
ROLES = (
    # Озвученная фраза Арсенала: «СЛУШАЮ: К работе готов, сэр.» Так её
    # печатает listener.py, и так она видна в журнале зелёным - как ответ
    # ассистента, без служебной метки «[Арсенал]».
    ("СЛУШАЮ:", "assistant", "green"),
    ("[Арсенал]", "assistant", "green"),
    ("Вы:", "user", "accent"),
    ("[Мозг]", "brain", "purple"),
    ("[Голос]", "voice", "cyan"),
    ("[Индексатор]", "index", "dim"),
    ("[Настройки]", "cfg", "yellow"),
    ("[Запуск]", "cfg", "yellow"),
    ("[Ошибка", "err", "red"),
    ("Слушаю", "listen", "dim"),
    ("Думаю", "think", "dim"),
)

# Журнал показывает только важное: команды, ответы, ошибки, состояние модели
# и музыки. Служебная возня (загрузка модели по процентам, внутренние шаги
# проверки, служебные пометки) в окно не попадает - она остаётся в консоли,
# если её запустить из терминала.
ВАЖНЫЕ_СЛОВА = (
    "ошибк", "не удалось", "не сработал", "внимание", "итог", "не запустил",
    "готово", "установлен", "сборка", "скорость", "память", "модель",
    "микрофон", "запущен", "к работе готов", "слушаю", "думаю", "вы:",
    "выбран", "музык", "диспетчер", "закры", "откры", "пауз", "громкост",
    "трек", "видеокарт", "драйвер", "слоёв", "токена", "за ", "секунд",
    "медленно", "журнал", "ключ", "браузер",
)


def _важная_строка(line):
    """Нужно ли показывать эту строку в окне Арсенала."""
    if not isinstance(line, str) or not line.strip():
        return False
    низ = line.lower()
    if line.startswith(("Вы:", "СЛУШАЮ:")):
        return True
    # проценты загрузки и длинные служебные простыни не нужны
    if "%)" in line or "%" in line and "скачиваю" in низ:
        return False
    # внутренние шаги полной проверки - только итоговые строки проверки
    # Служебное сообщение «[Мозг] Нейросеть: облачный GigaChat...» из журнала
    # убираем всегда: про облако и так написано в карточке «МОЗГ». Оставляем
    # только настоящие беды и проверки связи.
    if line.startswith("[Мозг]") and any(
            с in низ for с in ("нейросеть:", "нейросеть ", "переключается",
                              "модель не используется")):
        return False
    if line.startswith("[Мозг]") and not any(с in низ for с in ВАЖНЫЕ_СЛОВА):
        return False
    if line.startswith("[Источник]") or line.startswith("[Индексатор]"):
        return False
    if "рассуждения модели" in низ:
        return False
    # Многострочная простыня «Внимание: с голосом есть проблемы» с пунктами
    # 1., 2. и путём к Python - это подсказка для установки, а не событие
    # журнала. В окне от неё рябит, поэтому оставляем только первую строку
    # предупреждения, а подробности - в консоли и в файле подсказок.
    if низ.startswith(("   ", "\t")) or "проверить подробно:" in низ:
        return False
    # «Слушаю...» в журнале не нужно: состояние и так видно в шапке окна
    # («Слушаю»), а строка повторялась после каждой команды.
    if низ.strip(" .") == "слушаю":
        return False
    # При запуске в журнале должны быть ровно три строки:
    #   «Система запущена. Ожидание ключевого слова...»
    #   «[Арсенал] Сборка окна управления: <версия>»
    #   «СЛУШАЮ: К работе готов, сэр.»
    # Поэтому служебные строки сборок (голос, микрофон, музыка, настройки
    # нейросети) в окно не идут - они остаются в консоли разработчика.
    СЛУЖЕБНЫЕ_ПРИ_ЗАПУСКЕ = {
        "[голос]", "[слух]", "[музыка]", "[настройки]", "[запуск]",
        "[индексатор]", "[источник]", "[видеокарта]", "[драйвер]",
    }
    метка = низ.split("]", 1)[0] + "]" if низ.startswith("[") and "]" in низ else ""
    if метка in СЛУЖЕБНЫЕ_ПРИ_ЗАПУСКЕ:
        # Ошибки и важное всё равно показываем - в них есть эти слова.
        if not any(с in низ for с in ("ошибк", "не удалось", "внимание",
                                      "не сработал", "не запустил", "не найден",
                                      "сломан", "не получилось", "не работает")):
            return False
    return True


_ui = None
_log_queue = queue.Queue(maxsize=4000)


# ------------------------- перехват печати -------------------------

class _Tee:
    """Дублирует вывод: в настоящую консоль и в окно."""

    def __init__(self, original):
        self.original = original
        self._buffer = ""
        self.encoding = getattr(original, "encoding", "utf-8") or "utf-8"

    def write(self, text):
        try:
            if self.original is not None:
                self.original.write(text)
        except Exception:
            pass
        try:
            self._buffer += text
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                if line.strip():
                    _log_queue.put_nowait(line.rstrip())
        except queue.Full:
            pass
        except Exception:
            pass

    def flush(self):
        try:
            if self.original is not None:
                self.original.flush()
        except Exception:
            pass

    def isatty(self):
        return False


def capture_output():
    if not isinstance(sys.stdout, _Tee):
        sys.stdout = _Tee(sys.__stdout__)
    if not isinstance(sys.stderr, _Tee):
        sys.stderr = _Tee(sys.__stderr__)


def _в_консоль(text):
    """
    Служебная строка только в консоль разработчика, минуя журнал окна.

    Нужно для версий и внутренних пометок: они полезны при разборе беды,
    но при запуске человеку в окне нужны только три строки - «Система
    запущена...», «Сборка окна управления...» и ответ голосом.
    output-перехватчик (capture_output) такие строки видит, а список
    «что показывать в журнале» их не отбирает.
    """
    try:
        sys.__stdout__.write(str(text).rstrip() + "\n")
        sys.__stdout__.flush()
    except Exception:
        pass


def log(text):
    try:
        _log_queue.put_nowait(str(text))
    except Exception:
        pass


class RoundBox(tk.Frame):
    """
    Прямоугольник со скруглёнными углами. Внутрь кладётся обычный Frame,
    поэтому остальной код работает как с обычной карточкой.
    """

    def __init__(self, parent, radius=10, fill="#161b22", outline="#232a34",
                 border=1, bg="#0e1116", **kwargs):
        super().__init__(parent, bg=bg, bd=0, highlightthickness=0, **kwargs)
        self.radius = radius
        self.fill = fill
        self.outline = outline
        self.border = border
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self._wall_photo = None
        self._wall_item = None
        self.alpha = 100          # 100 - сплошная карточка, 0 - одни обои
        self.body = tk.Frame(self, bg=fill, bd=0)
        pad = max(2, radius // 3)
        self.body.pack(fill="both", expand=True, padx=pad, pady=pad)
        self.bind("<Configure>", self._redraw)

    def recolor(self, fill=None, outline=None, bg=None, radius=None,
                alpha=None):
        if alpha is not None:
            self.alpha = max(0, min(100, int(alpha)))
        if fill:
            self.fill = fill
            self.body.configure(bg=fill)
        if outline:
            self.outline = outline
        if bg:
            self.configure(bg=bg)
            self.canvas.configure(bg=bg)
        if radius is not None:
            self.radius = radius
        self._redraw()

    def set_wall(self, photo):
        """Кусок обоев под карточкой: видны скруглённые углы, а не квадрат."""
        canvas = self.canvas
        self._wall_photo = photo
        if photo is None:
            if self._wall_item is not None:
                canvas.delete(self._wall_item)
                self._wall_item = None
            return
        if self._wall_item is None:
            self._wall_item = canvas.create_image(
                0, 0, anchor="nw", image=photo, tags="wall")
        else:
            canvas.itemconfigure(self._wall_item, image=photo)
            canvas.coords(self._wall_item, 0, 0)
        canvas.tag_lower(self._wall_item)

    def _redraw(self, _=None):
        canvas = self.canvas
        canvas.delete("shape")
        width = self.winfo_width()
        height = self.winfo_height()
        if width < 4 or height < 4:
            return
        radius = max(0, min(self.radius, width // 2 - 1, height // 2 - 1))
        points = self._round_points(0, 0, width - 1, height - 1, radius)
        if self.alpha <= 12 and self._wall_photo is not None:
            # карточка полностью прозрачна - только контур
            canvas.create_polygon(points, fill="",
                                  outline=self.outline if self.border else "",
                                  width=self.border or 1, smooth=True,
                                  splinesteps=24, tags="shape")
        else:
            canvas.create_polygon(
                points, fill=self.fill,
                outline=self.outline if self.border else self.fill,
                width=self.border or 1, smooth=True,
                splinesteps=24, tags="shape")
        canvas.tag_lower("shape")
        canvas.tag_lower("wall")

    @staticmethod
    def _round_points(x1, y1, x2, y2, r):
        return [
            x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
            x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
            x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
        ]


class ShapeButton(tk.Canvas):
    """
    Кнопка, нарисованная вручную. Обычная ttk.Button не умеет ни скругления,
    ни заданную высоту, поэтому блок «ФОРМА» на неё не действовал.
    """

    def __init__(self, parent, text, command=None, accent=False,
                 owner=None, **kwargs):
        self.owner = owner
        self.text = text
        self.command = command
        self.accent = accent
        # Отметка «выбрано»: у одинаковых на вид кнопок выбор показывает
        # галочка и цвет текста, а не заливка акцентом.
        self.marked = False
        self.state = "normal"
        height = int(kwargs.pop("height", None) or te.get("button_height", 34))
        self.min_height = height
        super().__init__(parent, height=height, bd=0, highlightthickness=0,
                         cursor="hand2", takefocus=0, **kwargs)
        self.bind("<Configure>", lambda e: self.redraw())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Button-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)

    # --- состояния ---
    def _enter(self, _=None):
        self.state = "hover"
        self.redraw()

    def _leave(self, _=None):
        self.state = "normal"
        self.redraw()

    def _press(self, _=None):
        self.state = "pressed"
        self.redraw()

    def _release(self, event=None):
        was = self.state
        self.state = "hover"
        self.redraw()
        if was == "pressed" and self.command:
            inside = (0 <= event.x <= self.winfo_width() and
                      0 <= event.y <= self.winfo_height())
            if inside:
                self.command()

    def configure_text(self, text):
        self.text = text
        self.redraw()

    # --- отрисовка ---
    def colors(self):
        C = self.owner.C if self.owner else te.style()
        accent = C["accent"]
        kind = te.get("button_style", "flat")
        panel = C["panel"]

        if self.accent:
            if kind == "outline":
                fill, line, text = panel, accent, accent
            elif kind == "glass":
                fill, line, text = (te.mix(panel, accent, 0.55), "",
                                    C.get("accent_text", "#ffffff"))
            else:
                fill, line, text = accent, "", C.get("accent_text", "#ffffff")
        else:
            if kind == "outline":
                fill, line, text = panel, C["border"], C["fg"]
            elif kind == "glass":
                fill, line, text = te.mix(panel, C["fg"], 0.10), "", C["fg"]
            elif kind == "gradient":
                fill, line, text = te.lighten(C["border"], 0.05), "", C["fg"]
            else:
                fill, line, text = C["border"], "", C["fg"]

        if self.state == "hover":
            fill = te.lighten(fill, 0.10) if not self.accent \
                else te.lighten(fill, 0.12)
            if kind == "outline":
                line = accent
        elif self.state == "pressed":
            fill = te.darken(fill, 0.12)
        if self.marked and not self.accent:
            # выбранная кнопка выглядит так же, как соседняя, но текст
            # и рамка подсвечены акцентом
            text = accent
            if kind == "outline":
                line = accent
        return fill, line, text

    def redraw(self):
        self.delete("all")
        width = self.winfo_width()
        height = self.winfo_height()
        if width < 4 or height < 4:
            return

        kind = te.get("button_style", "flat")
        radius = int(te.get("button_radius", 8))
        if kind == "pill":
            radius = height // 2          # «скруглённые» - всегда капсула
        radius = max(0, min(radius, width // 2 - 1, height // 2 - 1))

        fill, line, text_color = self.colors()
        parent_bg = self.owner.C["panel"] if self.owner else fill
        try:
            parent_bg = self.master.cget("bg")
        except Exception:
            pass
        self.configure(bg=parent_bg)

        border = int(te.get("border_width", 1)) if line else 0
        points = RoundBox._round_points(1, 1, width - 2, height - 2, radius)
        self.create_polygon(points, fill=fill,
                            outline=line or fill,
                            width=max(1, border), smooth=True, splinesteps=24)

        if kind == "gradient" and not line:
            # мягкий блик сверху: имитация градиента полосками
            top = te.lighten(fill, 0.16)
            steps = max(3, height // 4)
            for i in range(steps):
                shade = te.mix(top, fill, i / steps)
                self.create_line(radius // 2, 2 + i, width - radius // 2, 2 + i,
                                 fill=shade)

        font = self.owner._ui(self.accent) if self.owner \
            else (te.get("ui_font", "Segoe UI"), int(te.get("ui_size", 9)))
        self.create_text(width // 2, height // 2, text=self.text,
                         fill=text_color, font=font, justify="center",
                         width=max(20, width - 16))


class VoiceWave(tk.Canvas):
    """История громкости в шапке. Все линии создаются один раз."""
    def __init__(self, header, bg):
        super().__init__(header, width=138, height=30, bg=bg, bd=0,
                         highlightthickness=0, takefocus=False)
        self.bars = [self.create_line(x, 14, x, 16, width=3, capstyle="round", fill=bg)
                     for x in range(4, 135, 5)]
        self.last = [1] * len(self.bars)
        self.mode = self.color = None

    def draw(self, mode, color, level):
        if color != self.color:
            self.itemconfigure("all", fill=color)
            self.color = color
        if mode != self.mode:
            self.mode = mode
            self.history = [0.0] * len(self.bars)
        if mode == "yellow":
            from math import sin
            phase = time.monotonic() * 5
            heights = [round(4 + 3 * sin(phase - i * .45)) for i in range(len(self.bars))]
        else:
            self.history.pop(0)
            self.history.append(max(level, self.history[-1] * .60))
            heights = [1 + round(11 * h) for h in self.history]
        for i, h in enumerate(heights):
            if h != self.last[i]:
                x = 4 + 5 * i
                self.coords(self.bars[i], x, 15 - h, x, 15 + h)
        self.last = heights


class LogView(tk.Canvas):
    """
    Журнал сообщений на холсте. Обычный tk.Text непрозрачен, поэтому
    сквозь него не видно обоев - а на холст можно положить картинку
    и писать текст поверх неё.
    """

    def __init__(self, parent, owner, **kwargs):
        super().__init__(parent, bd=0, highlightthickness=0,
                         takefocus=0, **kwargs)
        self.owner = owner
        self.lines = []            # (текст, тег, время)
        self._rows, self._hits = [], []
        self.pad_x = 14
        self.pad_y = 12
        self._wall = None
        self._width = 0
        self._next_y = self.pad_y
        self._ready = False        # False -> нужна полная перерисовка
        self.bind("<Configure>", self._on_resize)

    # ---------- содержимое ----------

    _query = ""
    _selected = None

    def _matches(self, index):
        start, end = self._rows[index]
        if start == end:
            return False
        line, tag, stamp = self.lines[index]
        if self.owner.dialog_mode and line.startswith(("СЛУШАЮ:", "Вы:")):
            author = "ВЫ" if tag == "user" else "АРСЕНАЛ"
            line = author + " " + line.partition(":")[2].strip()
        return self._query in (stamp + " " + line).casefold()

    def find_message(self, query, step=0):
        query = query.strip().casefold()
        if query != self._query:
            self._query = query
            self._selected = None
            self._hits = [i for i in range(len(self._rows)) if self._matches(i)] if query else []
        self._mark_hit(step, scroll=True)

    def _mark_hit(self, step=0, scroll=False):
        self.delete("search_frame")
        hits = self._hits
        label = self.owner.find_count
        if not hits:
            self._selected = None
            label.configure(text="Нет совпадений" if self._query else "Поиск")
            return
        pos = (hits.index(self._selected) + step) % len(hits) if self._selected in hits else len(hits)-1
        self._selected = hits[pos]
        label.configure(text=f"{pos + 1} из {len(hits)}")
        top, bottom = self._rows[self._selected]
        self.create_rectangle(4, top-1, max(8, self.winfo_width()-5), bottom,
                              outline=self.owner.C["accent"], width=2, tags="search_frame")
        if scroll:
            offset = max(6, (self.winfo_height() - (bottom-top)) // 2)
            self.yview("moveto", max(0, top-offset) / max(1, self._next_y+self.pad_y))

    def append(self, line, tag, stamp=""):
        self.lines.append((line, tag, stamp))
        limit = int(config.get("log_lines") or 500)
        обрезали = False
        if len(self.lines) > limit + 100:
            if self._selected is not None:
                self._selected -= len(self.lines) - limit
            del self.lines[:len(self.lines) - limit]
            обрезали = True
        # Дописываем одну строку, а не перерисовываем весь журнал:
        # раньше каждая новая строка пересоздавала до пятисот надписей.
        if обрезали or not self._ready:
            self.render()
        else:
            self._append_drawn(line, tag, stamp)
            index = len(self.lines)-1
            if self._query and self._matches(index):
                self._hits.append(index)
                self._mark_hit(scroll=self._selected is None)
        if not self._query:
            self.see_end()

    def clear(self):
        self.lines.clear()
        self._ready = False
        self.render()

    def keep_wall(self):
        """
        Ставит обои по текущему положению прокрутки. Дёшево: двигаем
        готовую картинку, а не перерисовываем весь журнал заново.
        """
        item = getattr(self, "_wall_item", None)
        if item is None or self._wall is None:
            return
        try:
            top = self.canvasy(0)
            now = self.coords(item)
            if now and abs(now[1] - top) > 0.5:
                self.coords(item, 0, top)
        except Exception:
            pass

    def see_end(self):
        try:
            self.update_idletasks()
            box = self.bbox("all")
            if box and box[3] > self.winfo_height():
                self.yview_moveto(1.0)
            self.keep_wall()
        except Exception:
            pass

    def yview(self, *args):
        """Прокрутка полосой сбоку - обои при этом тоже держим на месте."""
        result = super().yview(*args)
        self.keep_wall()
        return result

    # ---------- отрисовка ----------

    def set_wall(self, photo):
        """Обновление фона не должно пересоздавать весь текст."""
        item = getattr(self, "_wall_item", None)
        self._wall = photo
        if photo is None:
            if item is not None:
                self.delete(item)
                self._wall_item = None
        elif item is None:
            self._wall_item = self.create_image(0, self.canvasy(0), anchor="nw", image=photo)
            self.tag_lower(self._wall_item)
        else:
            self.itemconfigure(item, image=photo)
            self.keep_wall()

    def _on_resize(self, _=None):
        if getattr(self.owner, "_тянут_окно", False):
            return
        self._reflow()

    def _reflow(self):
        if self.winfo_width() == self._width:
            return
        top, bottom = self.yview()
        self.render()
        self.yview("moveto", 1.0 if bottom >= 0.999 else top)

    def _line_height(self, item, y):
        box = self.bbox(item)
        return (box[3] if box else y + 16) + 4

    def _draw_line(self, line, tag, stamp, y):
        """Рисует одну строку журнала. Возвращает Y следующей строки."""
        owner = self.owner
        C = owner.C
        width = max(self.winfo_width(), 100)
        wrap = max(80, width - self.pad_x * 2)
        if getattr(owner, "dialog_mode", False):
            if line.startswith(("СЛУШАЮ:", "Вы:")):
                author = "ВЫ" if tag == "user" else "АРСЕНАЛ"
                color = C["accent" if tag == "user" else "green"]
                x = self.pad_x + 12
                top = y + 6
                label = self.create_text(x, top, anchor="nw", text=author,
                                         fill=color, font=owner._ui(True, small=True))
                box = self.bbox(label)
                if stamp and box:
                    self.create_text(box[2] + 10, top, anchor="nw", text=stamp,
                                     fill=C["dim"], font=owner._ui(small=True))
                body = self.create_text(x, self._line_height(label, top), anchor="nw",
                                        text=line.partition(":")[2].strip(), fill=C["fg"],
                                        font=(owner._ui()[0], owner._mono()[1] + 1),
                                        width=max(60, wrap - 12))
                end = self._line_height(body, top)
                self.create_line(x - 10, top + 2, x - 10, end - 4, width=2, fill=color)
                return end + 9
            if line.startswith(("[Мозг] Ответ от ", "[Арсенал] Сборка окна управления",
                                "Система запущена. Ожидание")):
                return y
        font = owner._mono()
        bold = owner._mono(True)
        x = self.pad_x
        if stamp:
            item = self.create_text(x, y, text=stamp, anchor="nw",
                                    fill=C["dim"], font=font)
            box = self.bbox(item)
            x = ((box[2] if box else x) + 8)
        color = C.get(ROLE_COLORS.get(tag, "fg"), C["fg"])
        use = bold if tag in ("assistant", "user") else font
        item = self.create_text(x, y, text=line, anchor="nw", fill=color,
                                font=use, width=max(60, wrap - (x - self.pad_x)))
        return self._line_height(item, y)

    def _append_drawn(self, line, tag, stamp):
        """Быстрый путь: дописать одну строку в конец журнала."""
        start = self._next_y
        y = self._draw_line(line, tag, stamp, start)
        self._rows.append((start, y))
        self._next_y = y
        width = max(self.winfo_width(), 100)
        self.configure(scrollregion=(0, 0, width, y + self.pad_y))

    def render(self):
        self._width = self.winfo_width()
        self.delete("all")
        width = max(self.winfo_width(), 100)

        if self._wall is not None:
            # Обои держатся за окно, а не за текст: холст при прокрутке
            # сдвигает всё своё содержимое, поэтому картинку кладём по
            # текущему смещению - иначе фон уезжает вместе со строками.
            self._wall_item = self.create_image(0, self.canvasy(0),
                                                anchor="nw", image=self._wall)
        else:
            self._wall_item = None

        y = self.pad_y
        self._rows = []
        for line, tag, stamp in self.lines:
            start = y
            y = self._draw_line(line, tag, stamp, y)
            self._rows.append((start, y))

        self._next_y = y
        self._ready = True
        self.configure(scrollregion=(0, 0, width, y + self.pad_y))
        if self._query:
            self._hits = [i for i in range(len(self.lines)) if self._matches(i)]
            self._mark_hit()


# роль строки -> ключ цвета
ROLE_COLORS = {name: color for _prefix, name, color in ROLES}
ROLE_COLORS["plain"] = "fg"


# ------------------------- окно -------------------------

def _wall_same(box, rect, gen):
    """Та же карточка на том же месте и том же кадре фона? Тогда не пересобираем."""
    return (getattr(box, "_wall_rect", None) == tuple(rect)
            and getattr(box, "_wall_photo", None) is not None
            and getattr(box, "_wall_gen", None) == gen)


def _wall_note(box, rect, gen):
    """Запоминает, для какого места и кадра собрана подложка карточки."""
    box._wall_rect = tuple(rect)
    box._wall_gen = gen


def _windows_identity():
    """Вызвать до первого окна, чтобы Windows различала Арсенал и Python."""
    if sys.platform != "win32":
        return
    try:
        import ctypes as ct
        set_id = ct.windll.shell32.SetCurrentProcessExplicitAppUserModelID
        set_id.argtypes = [ct.c_wchar_p]
        set_id.restype = ct.c_long
        result = set_id("Arsenal.Desktop.VoiceAssistant")
        if result:
            raise OSError(f"HRESULT {result:#x}")
    except (AttributeError, OSError) as exc:
        print(f"[Окно] Не удалось задать идентификатор Арсенала: {exc}")


def _colorref(color):
    r, g, b = te.hex_to_rgb(color)
    return r | (g << 8) | (b << 16)


def _caption_colors(panel):
    # Слегка отделяем системную рамку от шапки приложения.
    surface = te.darken(panel, 0.06) if te.is_light(panel) else te.lighten(panel, 0.06)
    return surface, te.readable_on(surface)


def _apply_caption(root, panel):
    if sys.platform != "win32":
        return False
    import ctypes as ct
    from ctypes import wintypes as wt
    try:
        ancestor = ct.windll.user32.GetAncestor
        ancestor.argtypes, ancestor.restype = [wt.HWND, wt.UINT], wt.HWND
        hwnd = ancestor(root.winfo_id(), 2)
        if not hwnd:
            return False
        write = ct.windll.dwmapi.DwmSetWindowAttribute
        write.argtypes = [wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD]
        write.restype = ct.c_long

        def set_value(attr, value):
            data = wt.DWORD(value)
            return write(hwnd, attr, ct.byref(data), ct.sizeof(data)) == 0

        bg, fg = _caption_colors(panel)
        dark = int(not te.is_light(bg))
        if not set_value(20, dark):
            set_value(19, dark)
        # На старых сборках Windows остаётся доступный системный режим.
        if not set_value(35, _colorref(bg)):
            return False
        return set_value(36, _colorref(fg))
    except (OSError, AttributeError, tk.TclError):
        return False


class _TaskbarIcon:
    """Обновляет значки рамки и класса верхнеуровневых окон Tk в этом процессе."""
    def __init__(self, root, filename):
        import ctypes as ct
        from ctypes import wintypes as wt
        self.root, self.filename = root, filename
        self.handles = {}
        self.originals = {}
        self.hwnd = None
        self.api = ct.WinDLL("user32", use_last_error=True)
        for name, result, args in (
            ("GetAncestor", wt.HWND, [wt.HWND, wt.UINT]),
            ("GetSystemMetrics", ct.c_int, [ct.c_int]),
            ("LoadImageW", wt.HANDLE, [wt.HANDLE, wt.LPCWSTR, wt.UINT, ct.c_int, ct.c_int, wt.UINT]),
            ("SendMessageW", ct.c_ssize_t, [wt.HWND, wt.UINT, ct.c_size_t, ct.c_ssize_t]),
            ("DestroyIcon", wt.BOOL, [wt.HANDLE]),
        ):
            fn = getattr(self.api, name)
            fn.argtypes, fn.restype = args, result
        suffix = "LongPtrW" if ct.sizeof(ct.c_void_p) == 8 else "LongW"
        self.read_class = getattr(self.api, "GetClass" + suffix)
        self.write_class = getattr(self.api, "SetClass" + suffix)
        self.read_class.argtypes = [wt.HWND, ct.c_int]
        self.write_class.argtypes = [wt.HWND, ct.c_int, ct.c_size_t]
        self.read_class.restype = self.write_class.restype = ct.c_size_t
        root.bind("<Map>", self._mapped, add="+")
        root.bind("<Destroy>", self._release, add="+")
        root.after_idle(self.apply)
        # Tk может обновить рамку после первоначального показа.
        root.after(450, self.apply)

    def _mapped(self, event):
        if event.widget is self.root:
            self.root.after_idle(self.apply)

    def apply(self):
        if not self.root.winfo_exists():
            return False
        # GA_ROOT находит рамку Windows, а не дочерний холст Tk.
        hwnd = self.api.GetAncestor(self.root.winfo_id(), 2)
        if not hwnd:
            return False
        self.hwnd = hwnd
        ok = True
        for kind, metric, default in ((0, 49, 16), (1, 11, 32)):
            size = self.api.GetSystemMetrics(metric) or default
            if size not in self.handles:
                icon = self.api.LoadImageW(None, self.filename, 1, size, size, 0x10)
                if not icon:
                    ok = False
                    continue
                self.handles[size] = icon
            icon = self.handles[size]
            index = -34 if kind == 0 else -14  # GCLP_HICONSM / GCLP_HICON
            if self.read_class(hwnd, index) != icon:
                old = self.write_class(hwnd, index, icon)
                if self.read_class(hwnd, index) != icon:
                    ok = False
                else:
                    self.originals.setdefault(index, old)
            self.api.SendMessageW(hwnd, 0x80, kind, icon)  # WM_SETICON
            if self.api.SendMessageW(hwnd, 0x7F, kind, 0) != icon:  # WM_GETICON
                ok = False
        if not ok and not getattr(self, "_warned", False):
            self._warned = True
            print("[Окно] Не удалось подтвердить оба значка Windows. Проверьте arsenal.ico.")
        return ok

    def _release(self, event):
        if event.widget is self.root:
            retained = set()
            for index, old in self.originals.items():
                current = self.read_class(self.hwnd, index)
                if current in self.handles.values():
                    self.write_class(self.hwnd, index, old)
                    if self.read_class(self.hwnd, index) == current:
                        retained.add(current)
            for icon in self.handles.values():
                if icon not in retained:
                    self.api.DestroyIcon(icon)
            self.handles.clear()


def _install_icon(root):
    folder = os.path.dirname(os.path.abspath(__file__))
    ico = os.path.join(folder, "arsenal.ico")
    png = os.path.join(folder, "arsenal_icon.png")
    if sys.platform == "win32" and os.path.isfile(ico):
        installed = False
        try:
            root.iconbitmap(default=ico)
        except tk.TclError:
            pass
        try:
            root.iconbitmap(ico)
            installed = True
        except tk.TclError as exc:
            print(f"[Окно] Tk не загрузил ICO: {exc}")
        try:
            root._arsenal_icon = _TaskbarIcon(root, ico)
        except (OSError, AttributeError) as exc:
            print(f"[Окно] Недоступен значок Windows: {exc}")
        if installed:
            return
    if os.path.isfile(png):
        try:
            root._arsenal_photo = tk.PhotoImage(master=root, file=png)
            root.iconphoto(True, root._arsenal_photo)
        except tk.TclError as exc:
            print(f"[Окно] Не удалось загрузить PNG: {exc}")


def _saved_rect(value):
    if (isinstance(value, (list, tuple)) and len(value) == 4
            and all(type(i) is int and abs(i) < 100000 for i in value)
            and min(value[:2]) > 0):
        return tuple(value)
    return None


def _work_area(root, rect):
    """Рабочая область нужного монитора без панели задач."""
    if sys.platform == "win32":
        import ctypes as ct
        from ctypes import wintypes as wt

        class Info(ct.Structure):
            _fields_ = [("size", wt.DWORD), ("monitor", wt.RECT),
                        ("work", wt.RECT), ("flags", wt.DWORD)]
        try:
            api = ct.WinDLL("user32")
            api.MonitorFromRect.argtypes = [ct.POINTER(wt.RECT), wt.DWORD]
            api.MonitorFromRect.restype = wt.HANDLE
            api.GetMonitorInfoW.argtypes = [wt.HANDLE, ct.POINTER(Info)]
            api.GetMonitorInfoW.restype = wt.BOOL
            w, h, x, y = rect or (1, 1, 0, 0)
            bounds = wt.RECT(x, y, x + w, y + h)
            monitor = api.MonitorFromRect(ct.byref(bounds), 1)  # DEFAULTTOPRIMARY
            info = Info()
            info.size = ct.sizeof(info)
            if monitor and api.GetMonitorInfoW(monitor, ct.byref(info)):
                r = info.work
                return r.left, r.top, r.right, r.bottom
        except (AttributeError, OSError):
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def _fit_window(rect, area):
    left, top, right, bottom = area
    # Tk задаёт размер клиентской части, позицию — для всей рамки.
    max_w, max_h = max(1, right-left-20), max(1, bottom-top-54)
    minimum = min(850, max_w), min(520, max_h)
    w, h = rect[:2] if rect else (1080, 780)
    w, h = min(max_w, max(minimum[0], w)), min(max_h, max(minimum[1], h))
    if rect:
        x, y = rect[2:]
    if not rect or x >= right or y >= bottom or x+w <= left or y+h <= top:
        x, y = left+(max_w-w)//2, top+(max_h-h)//2
    x = max(left, min(x, left+max_w-w))
    y = max(top, min(y, top+max_h-h))
    return minimum, (w, h, x, y)


class ArsenalWindow:

    def __init__(self, on_command=None):
        self.on_command = on_command
        self.visible = True
        self._pending = queue.Queue()
        self._rounded = []
        self._flat_cards = []
        self._bg = te.Background()
        self._bg_label = None
        self._bg_photo = None
        self._bg_job = None
        self._glass = []            # контейнеры, сквозь которые видны обои
        self._tints = {}            # подобранный оттенок каждой карточки
        self._font_roles = {}       # какой шрифт у какого виджета
        self._buttons = []          # кнопки, нарисованные вручную
        self._slider_last = {}      # последнее значение каждого ползунка
        self._label_geom = {}       # размеры надписей до наложения обоев
        self._glass_ready = False   # размеры надписей уже измерены
        self._combos = []           # выпадающие списки
        self._glass_photos = {}     # ссылки на куски обоев (иначе сборщик мусора)
        self._stamps = {}           # что уже нарисовано: место + цвет + прозрачность
        self._view = (0, 0)         # видимая часть окна
        self._draft = ""
        self._thinking_since = None
        self._shown_status = None
        self._history = []
        self._history_pos = 0
        _sync_spacing()
        self.C = te.style()

        _windows_identity()
        self.root = tk.Tk()
        _install_icon(self.root)
        self.root.title("Арсенал - рабочее пространство")
        self._fullscreen = self._was_zoomed = False
        self._save_job = None
        from resize_preview import create_preview
        self._preview = create_preview()
        self.lock_var = tk.BooleanVar(master=self.root, value=bool(config.get("window_locked")))
        if self.lock_var.get():
            self.root.resizable(False, False)
        else:
            self.root.resizable(True, True)
        self.root.bind("<Destroy>", self._end_preview, add="+")
        self._restore_window()
        self.root.bind("<Map>", self._caption_on_map, add="+")

        self.style = ttk.Style(self.root)
        try:
            self.style.theme_use("clam")
        except Exception:
            pass

        self._build()
        self.apply_theme()
        # любое изменение стиля (в том числе из кода) перерисовывает окно
        te.on_change(lambda: self.call(self.apply_theme))
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        self.root.after(60, self._pump)
        self.root.after(1500, self._tick)

    # ---------- палитра ----------

    def _mono(self, bold=False):
        name = te.get("mono_font", "Consolas")
        size = int(te.get("font_size", 10))
        return (name, size, "bold") if bold else (name, size)

    def _ui(self, bold=False, small=False):
        name = te.get("ui_font", "Segoe UI")
        size = int(te.get("ui_size", 9))
        if small:
            size = max(7, size - 1)
        return (name, size, "bold") if bold else (name, size)

    def _init_style(self):
        C, style = self.C, self.style
        bg, panel, fg, dim = C["bg"], C["panel"], C["fg"], C["dim"]
        accent, field = C["accent"], C["field"]

        style.configure("TFrame", background=bg)
        style.configure("TLabel", background=bg, foreground=fg, font=UI_FONT)
        # ---- кнопки: вид зависит от выбранного стиля ----
        kind = te.get("button_style", "flat")
        height = int(te.get("button_height", 34))
        pad_y = max(3, (height - 18) // 2)
        pad_x = 12
        accent_text = C.get("accent_text", "#ffffff")
        accent_hi = te.lighten(accent, 0.16)

        if kind == "outline":
            base_bg, base_fg, relief_w = panel, fg, max(1, int(
                te.get("border_width", 1)))
            style.configure("TButton", background=base_bg, foreground=base_fg,
                            font=self._ui(), borderwidth=relief_w,
                            bordercolor=C["border"], relief="solid",
                            focuscolor=panel, padding=(pad_x, pad_y))
            style.map("TButton",
                      background=[("active", C["hover"]), ("pressed", field)],
                      bordercolor=[("active", accent)])
            style.configure("Accent.TButton", background=panel,
                            foreground=accent, font=self._ui(True),
                            borderwidth=max(1, relief_w), bordercolor=accent,
                            relief="solid", focuscolor=panel,
                            padding=(pad_x, pad_y))
            style.map("Accent.TButton",
                      background=[("active", te.mix(panel, accent, 0.18))])
        elif kind == "glass":
            glass = te.mix(panel, C["fg"], 0.10)
            style.configure("TButton", background=glass, foreground=fg,
                            font=self._ui(), borderwidth=0, focuscolor=panel,
                            padding=(pad_x, pad_y))
            style.map("TButton",
                      background=[("active", te.mix(panel, C["fg"], 0.18)),
                                  ("pressed", field)])
            style.configure("Accent.TButton",
                            background=te.mix(panel, accent, 0.55),
                            foreground=accent_text, font=self._ui(True),
                            borderwidth=0, focuscolor=panel,
                            padding=(pad_x, pad_y))
            style.map("Accent.TButton",
                      background=[("active", te.mix(panel, accent, 0.75))])
        elif kind == "gradient":
            style.configure("TButton", background=te.lighten(C["border"], 0.05),
                            foreground=fg, font=self._ui(), borderwidth=0,
                            focuscolor=panel, padding=(pad_x, pad_y))
            style.map("TButton",
                      background=[("active", C["hover"]), ("pressed", field)])
            style.configure("Accent.TButton", background=accent,
                            foreground=accent_text, font=self._ui(True),
                            borderwidth=0, focuscolor=panel,
                            padding=(pad_x, pad_y))
            style.map("Accent.TButton",
                      background=[("active", accent_hi),
                                  ("pressed", te.darken(accent, 0.15))])
        else:   # flat и pill - форму даёт скругление у своих виджетов
            style.configure("TButton", background=C["border"], foreground=fg,
                            font=self._ui(), borderwidth=0, focuscolor=panel,
                            padding=(pad_x, pad_y))
            style.map("TButton",
                      background=[("pressed", field), ("active", C["hover"])],
                      foreground=[("active", fg)])
            style.configure("Accent.TButton", background=accent,
                            foreground=accent_text, font=self._ui(True),
                            borderwidth=0, focuscolor=panel,
                            padding=(pad_x, pad_y))
            style.map("Accent.TButton",
                      background=[("pressed", te.darken(accent, 0.15)),
                                  ("active", accent_hi)])
        # Тема clam рисует рамки элементов светлыми (lightcolor/darkcolor):
        # именно они и выглядят как белые «полосы» поверх прозрачных панелей.
        style.configure("TCombobox", fieldbackground=field, background=field,
                        foreground=fg, arrowcolor=fg, borderwidth=0,
                        bordercolor=field, lightcolor=field, darkcolor=field,
                        selectbackground=field, selectforeground=fg, padding=5)
        style.map("TCombobox",
                  fieldbackground=[("readonly", field), ("disabled", field)],
                  foreground=[("readonly", fg), ("disabled", dim)],
                  background=[("readonly", field), ("active", panel)],
                  arrowcolor=[("active", accent)])
        self.root.option_add("*TCombobox*Listbox.background", field)
        self.root.option_add("*TCombobox*Listbox.foreground", fg)
        self.root.option_add("*TCombobox*Listbox.selectBackground", accent)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.root.option_add("*TCombobox*Listbox.font", UI_FONT)
        style.configure("TScale", background=panel, troughcolor=field,
                        borderwidth=0, sliderthickness=16, sliderlength=18,
                        bordercolor=field, lightcolor=panel, darkcolor=panel)
        style.configure("Horizontal.TScale", background=panel,
                        troughcolor=field, borderwidth=0,
                        bordercolor=field, lightcolor=panel, darkcolor=panel)
        style.configure("Vertical.TScrollbar", background=C["border"],
                        troughcolor=C["log_bg"], bordercolor=C["log_bg"],
                        lightcolor=C["border"], darkcolor=C["border"],
                        borderwidth=0, arrowsize=12, arrowcolor=dim, relief="flat")
        style.map("Vertical.TScrollbar",
                  background=[("active", dim), ("pressed", accent)])
        style.configure("TCheckbutton", background=panel, foreground=fg,
                        font=UI_FONT, indicatorcolor=field,
                        indicatorrelief="flat", focuscolor=panel, padding=2)
        style.map("TCheckbutton", background=[("active", panel)],
                  indicatorcolor=[("selected", C["green"]), ("!selected", C["border"])],
                  foreground=[("active", fg)])
        style.configure("TNotebook", background=bg, borderwidth=0,
                        tabmargins=(0, 0, 0, 0))
        style.configure("TNotebook.Tab", background=bg, foreground=dim,
                        font=UI_FONT, padding=(16, 9), borderwidth=0,
                        focuscolor=bg)
        style.map("TNotebook.Tab",
                  background=[("selected", panel), ("active", C["hover"])],
                  foreground=[("selected", fg), ("active", fg)])
        # активная вкладка не должна "подпрыгивать" и ломать ряд
        try:
            style.layout("TNotebook.Tab", [
                ("Notebook.tab", {"sticky": "nswe", "children": [
                    ("Notebook.padding", {"side": "top", "sticky": "nswe",
                                          "children": [
                        ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
        except Exception:
            pass
        style.configure("TEntry", fieldbackground=field, foreground=fg,
                        insertcolor=fg, borderwidth=0, padding=5,
                        bordercolor=field, lightcolor=field, darkcolor=field)
        style.configure("TCheckbutton", bordercolor=panel,
                        lightcolor=panel, darkcolor=panel)

    def _caption_on_map(self, event):
        if event.widget is self.root:
            self.root.after_idle(lambda: _apply_caption(self.root, self.C["panel"]))

    def apply_theme(self):
        """Перекрашивает всё окно под текущую тему. Работает на лету."""
        _sync_spacing()
        self.C = te.style()
        # панель может подмешивать тон фона (эффект полупрозрачности)
        self.C["panel"] = te.effective_panel(self.C)
        C = self.C
        self._init_style()

        self.root.configure(bg=C["bg"])
        for widget, key in self._painted:
            try:
                kind = widget.winfo_class()
                if kind in ("Frame", "Labelframe", "Canvas"):
                    widget.configure(bg=C[key])
                elif kind == "Label":
                    widget.configure(bg=C[key[0]], fg=C[key[1]])
            except Exception:
                pass

        # лог
        self.text.configure(bg=C["log_bg"])
        self.log_inner.configure(bg=C["log_bg"])
        try:
            # ползунок невидим: и при смене темы остаётся цвета журнала
            self.log_scroll.configure(bg=C["log_bg"], troughcolor=C["log_bg"],
                                      activebackground=C["log_bg"])
        except Exception:
            pass
        self.text.render()

        # поле ввода
        # само поле ввода красим цветом «Поля ввода», а не фоном карточки
        self.entry.configure(bg=C["field"], fg=C["fg"], font=self._mono(),
                             insertbackground=C["accent"])
        self.entry_row.configure(bg=C["field"])
        self.entry_hint.configure(bg=C["field"], fg=C["dim"], font=self._ui())
        self._update_input()

        # поля ввода и списки: красим здесь, иначе при смене темы
        # они остаются белыми
        for entry in getattr(self, "_entries", []):
            try:
                entry.configure(bg=C["field"], fg=C["fg"],
                                insertbackground=C["accent"],
                                highlightthickness=1,
                                highlightbackground=C["border"],
                                highlightcolor=C["accent"], font=self._mono())
            except Exception:
                pass
        for listbox in getattr(self, "_listboxes", []):
            try:
                listbox.configure(bg=C["field"], fg=C["fg"],
                                  selectbackground=C["accent"],
                                  selectforeground="#ffffff",
                                  highlightthickness=1,
                                  highlightbackground=C["border"],
                                  font=self._mono())
            except Exception:
                pass

        # подписи галочек: обычные метки, красим их вместе с остальными
        for holder, label, _box in getattr(self, "_checks", []):
            try:
                holder.configure(bg=C["panel"])
                label.configure(bg=C["panel"], fg=C["fg"],
                                font=self._ui(),
                                wraplength=self._wrap_width())
            except Exception:
                pass

        # скруглённые карточки перерисовываем вручную
        for box in getattr(self, "_rounded", []):
            try:
                box.recolor(fill=C["panel"], outline=C["border"], bg=C["bg"],
                            radius=int(te.get("card_radius", 10)))
            except Exception:
                pass

        self._resync_fonts()

        # Ширина боковой панели и переносы подсказок зависят от шрифта.
        # Ширину ставим по заявке, а перенос считаем по ФАКТУ - см.
        # _panel_width(): иначе текст уезжает за край и обрезается.
        try:
            self._apply_panel_ratio()
            self.root.update_idletasks()
            self._fit_labels()
            self._fit_buttons()
        except Exception:
            pass

        # кнопки нарисованы вручную - обновляем форму, высоту и цвет
        for button in getattr(self, "_buttons", []):
            try:
                if button.winfo_exists():
                    нужно = getattr(button, "min_height", None) \
                        or int(te.get("button_height", 34))
                    button.configure(height=нужно)
                    button.redraw()
            except Exception:
                pass

        self._paint_tabs()
        if getattr(self, "_style_widgets", None):
            self._refresh_style_tab()
        self._shown_status = None
        self._sync_status()
        for section in self._sections.values():
            section.section_header.configure(highlightbackground=C["panel"],
                                             highlightcolor=C["accent"])
        self._apply_window_flags()
        _apply_caption(self.root, C["panel"])
        self._setup_background()

    # ---------- фон окна ----------

    def _setup_background(self):
        """Готовит слой фона под интерфейсом."""
        mode = te.get("bg_mode", "color")
        path = te.get("bg_path", "")

        if self._bg_job:
            try:
                self.root.after_cancel(self._bg_job)
            except Exception:
                pass
            self._bg_job = None
        self._bg.close()

        if mode == "color" or not path:
            self._clear_glass()
            if self._bg_label is not None:
                self._bg_label.destroy()
                self._bg_label = None
            return

        size = (max(self.root.winfo_width(), 200),
                max(self.root.winfo_height(), 200))
        if not self._bg.load(mode, path, size):
            if self._bg.error:
                print(f"[Стиль] Фон не загружен: {self._bg.error}")
            self._clear_glass()
            if self._bg_label is not None:
                self._bg_label.destroy()
                self._bg_label = None
            return

        if self._bg_label is None:
            self._bg_label = tk.Label(self._surface, bd=0, highlightthickness=0)
            self._bg_label.place(x=0, y=0, relwidth=1, relheight=1)
        self._bg_label.lower()
        self._draw_background()

    def _fit_changed(self):
        """Изменился ли размер окна или режим вписывания."""
        state = (self.root.winfo_width(), self.root.winfo_height(),
                 te.get("bg_fit", "fill"))
        changed = state != getattr(self, "_fit_state", None)
        self._fit_state = state
        return changed

    def _draw_background(self):
        """Рисует очередной кадр фона."""
        if self._bg_label is None:
            return
        if getattr(self, "_тянут_окно", False):
            return  # Последний кадр остаётся видимым. Новую отрисовку запустит _finish_resize.
        width = max(self.root.winfo_width(), 1)
        height = max(self.root.winfo_height(), 1)
        photo = self._bg.frame((width, height),
                               fit=te.get("bg_fit", "fill"),
                               blur=int(te.get("bg_blur", 0)),
                               dim=int(te.get("bg_dim", 35)),
                               быстро=False)
        if photo is not None:
            self._bg_photo = photo          # ссылку держим, иначе сборщик съест
            self._bg_label.configure(image=photo)
            # новый кадр - старые куски обоев больше не годятся
            self._bg_gen = getattr(self, "_bg_gen", 0) + 1
            # при анимации пересобираем «стекло» не чаще двух раз в секунду:
            # иначе каждый кадр создаёт десятки картинок и окно тормозит
            now = time.time()
            if not self._bg.animated or now - getattr(self, "_glass_at", 0) > 0.5:
                self._glass_at = now
                self._paint_glass()

        if self._bg.animated:
            fps = max(4, min(30, int(te.get("bg_fps", 20))))
            self._bg_job = self.root.after(int(1000 / fps),
                                           self._draw_background)

    def _tint_tree(self, widget, color, old, image=None, base=None,
                   alpha=100, origin=None):
        """
        Перекрашивает карточку и всё, что внутри неё. Если передана картинка
        обоев, каждый элемент берёт свой оттенок - тогда сквозь панель
        проступает сам рисунок, а не ровная заливка.
        """
        try:
            kind = widget.winfo_class()
            if kind in ("Frame", "Label", "Canvas"):
                current = str(widget.cget("bg"))
                if current in old:
                    tint = color
                    if image is not None and origin is not None:
                        width = widget.winfo_width()
                        height = widget.winfo_height()
                        if width > 3 and height > 3:
                            rect = (widget.winfo_rootx() - origin[0],
                                    widget.winfo_rooty() - origin[1],
                                    width, height)
                            tone = te.region_tone(image, rect,
                                                  getattr(self, "_bg_gen", 0))
                            if tone:
                                tint = te.mix(tone, base or color,
                                              alpha / 100.0)
                    widget.configure(bg=tint)
        except Exception:
            pass
        for child in widget.winfo_children():
            self._tint_tree(child, color, old, image, base, alpha, origin)

    def _resync_fonts(self):
        """
        Перебирает все виджеты и заново назначает шрифты. Иначе метки,
        созданные с константами UI_FONT/UI_SMALL, не реагируют на настройки.
        """
        title_size = max(12, int(te.get("ui_size", 9)) + 7)
        title_font = (te.get("ui_font", "Segoe UI"), title_size, "bold")

        def walk(widget):
            try:
                spec = widget.cget("font")
            except Exception:
                spec = None
            if spec:
                role = self._font_roles.get(str(widget))
                if role is None:
                    role = self._classify_font(widget, spec)
                    self._font_roles[str(widget)] = role
                try:
                    if role == "title":
                        widget.configure(font=title_font)
                    elif role == "mono":
                        widget.configure(font=self._mono())
                    elif role == "mono_bold":
                        widget.configure(font=self._mono(True))
                    elif role == "ui_bold":
                        widget.configure(font=self._ui(True))
                    elif role == "ui_small_bold":
                        widget.configure(font=self._ui(True, small=True))
                    elif role == "ui_small":
                        widget.configure(font=self._ui(small=True))
                    elif role == "ui":
                        widget.configure(font=self._ui())
                except Exception:
                    pass
            for child in widget.winfo_children():
                walk(child)

        walk(self.root)

    def _classify_font(self, widget, spec):
        """Определяет, какую роль играет шрифт виджета (один раз на виджет)."""
        text = " ".join(str(part) for part in
                        (spec if isinstance(spec, (list, tuple)) else [spec]))
        low = text.lower()
        bold = "bold" in low
        mono = any(name in low for name in
                   ("consolas", "cascadia", "courier", "mono", "dejavu sans mono"))
        try:
            size = int([p for p in text.replace("{", " ").replace("}", " ").split()
                        if p.lstrip("-").isdigit()][0])
        except Exception:
            size = 9
        # Раньше заголовком считалась любая метка с размером 14 и больше.
        # Но 14 - это ещё и обычный размер шрифта окна, если пользователь
        # увеличил текст: тогда ВСЕ подписи становились заголовками и
        # вырастали до 21 пункта жирным («Поверх других окон» во всю панель).
        # Заголовок - это только то, что заметно крупнее шрифта окна.
        ui_size = int(te.get("ui_size", 9))
        if widget is getattr(self, "title_label", None) or size >= ui_size + 5:
            return "title"
        if mono:
            return "mono_bold" if bold else "mono"
        if size <= 8:
            return "ui_small_bold" if bold else "ui_small"
        return "ui_bold" if bold else "ui"

    def _alpha(self, key):
        """Непрозрачность 0-100. При сплошном цвете фона всегда 100."""
        if te.get("bg_mode", "color") == "color" or not te.get("bg_path"):
            return 100
        return max(0, min(100, int(te.get(key, 100))))

    def _glass_tree(self, widget, base, alpha, image, origin, old):
        """
        Вложенные рамки непрозрачны и закрывают обои, поэтому каждой
        выдаётся свой кусок картинки, вырезанный ровно по её месту в окне.
        Надписи получают тот же кусок фоном, а текст рисуется поверх.
        """
        try:
            if not widget.winfo_exists() or not widget.winfo_ismapped():
                return
            kind = widget.winfo_class()
            rect = self._widget_rect(widget, origin)
            width, height = rect[2], rect[3]
            top = rect[1]
            view_h = getattr(self, "_view", (0, 0))[1]
            if view_h and (top + height < 0 or top > view_h):
                return          # элемент прокручен за край окна - пропускаем
            if kind in ("Frame", "Label") and width > 3 and height > 3:
                current = str(widget.cget("bg"))
                if current in old:
                    if kind == "Frame":
                        self._underlay(widget, base, alpha, image, rect)
                    elif not widget.cget("image") or str(widget) in self._glass_photos:
                        self._glass_label(widget, base, alpha, image, rect)
        except Exception:
            pass
        for child in widget.winfo_children():
            self._glass_tree(child, base, alpha, image, origin, old)

    def _glass_label(self, widget, color, alpha, image, rect):
        """
        Надпись поверх обоев, без цветной плашки под текстом.
        Размер метки запоминается ДО того, как в неё положили картинку:
        иначе метка растёт от собственной картинки и раскладка «плывёт».
        """
        try:
            key = str(widget)
            size = self._label_geom.get(key)
            if size is None:
                size = (rect[2], rect[3])
                self._label_geom[key] = size
            rect = (rect[0], rect[1], size[0], size[1])
            slot = self._glass_photos.get(key)
            reuse = slot[1] if slot and slot[0] is widget else None
            photo = te.blend_crop(image, rect, color, alpha, reuse,
                                  gen=getattr(self, "_bg_gen", 0))
            if photo is None:
                return
            self._glass_photos[key] = [widget, photo]
            # width/height у метки с картинкой считаются в пикселях
            widget.configure(image=photo, compound="center",
                             width=size[0], height=size[1])
        except Exception:
            pass

    def _underlay(self, widget, color, alpha, image, rect):
        """Кладёт под виджет картинку-подложку нужной прозрачности."""
        try:
            key = str(widget)
            slot = self._glass_photos.get(key)
            exists = slot is not None and slot[0].winfo_exists()
            # Если кусок обоев для этого места уже готов и ничего не менялось,
            # второй раз его не считаем: при прокрутке это главная экономия.
            stamp = (rect, color, alpha, getattr(self, "_bg_gen", 0))
            if exists and self._stamps.get(key) == stamp:
                return
            self._stamps[key] = stamp
            # картинку готовим ДО создания метки: если её сделать не удалось,
            # пустая метка осталась бы светлой плашкой - это и есть «полосы»
            photo = te.blend_crop(image, rect, color, alpha,
                                  slot[1] if exists else None,
                                  gen=getattr(self, "_bg_gen", 0))
            if photo is None:
                return
            fresh = not exists
            if fresh:
                # цвет метки заранее совпадает с панелью: даже если картинка
                # почему-то не встанет, светлой полосы не будет
                back = tk.Label(widget, bd=0, highlightthickness=0,
                                bg=color, fg=color)
                self._tag_panel_wheel(back)
                back.place(x=0, y=0, relwidth=1, relheight=1)
                slot = [back, None]
                self._glass_photos[key] = slot
            same = photo is slot[1]
            slot[1] = photo                 # держим ссылку
            if not same:
                slot[0].configure(image=photo)
            if fresh:
                slot[0].lower()
        except Exception:
            pass

    def _keep_scrollable_wall(self, frame, color, alpha, image, origin):
        """Держит подложку вкладки неподвижной, как LogView.keep_wall().

        Метка фона лежит внутри прокручиваемого Frame, но на каждом сдвиге
        переносится на canvas.canvasy(0), компенсируя прокрутку Canvas.
        Её PhotoImage — один фиксированный вырез из обоев окна.
        """
        try:
            canvas = frame.master
            if not isinstance(canvas, tk.Canvas) or not getattr(canvas, "_scrollable", False):
                return
            root_x, root_y = origin
            rect = (canvas.winfo_rootx() - root_x,
                    canvas.winfo_rooty() - root_y,
                    canvas.winfo_width(), canvas.winfo_height())
            key = "scroll-wall:" + str(frame)
            slot = self._glass_photos.get(key)
            exists = slot is not None and slot[0].winfo_exists()
            stamp = (rect, color, alpha, getattr(self, "_bg_gen", 0))
            if not exists or self._stamps.get(key) != stamp:
                photo = te.blend_crop(
                    image, rect, color, alpha,
                    slot[1] if exists else None,
                    gen=getattr(self, "_bg_gen", 0))
                if photo is None:
                    return
                if not exists:
                    back = tk.Label(frame, bd=0, highlightthickness=0,
                                    bg=color, fg=color)
                    self._tag_panel_wheel(back)
                    self._glass_photos[key] = [back, photo]
                else:
                    back = slot[0]
                    slot[1] = photo
                    back.configure(image=photo)
                self._stamps[key] = stamp
            else:
                back = slot[0]

            window = getattr(canvas, "_content_window", None)
            wx, wy = canvas.coords(window) if window else (0, 0)
            # inner Frame is itself a Canvas window. Move its backdrop down
            # by the scroll offset so its screen coordinate stays constant.
            back.place(x=canvas.canvasx(0) - wx,
                       y=canvas.canvasy(0) - wy,
                       width=canvas.winfo_width(),
                       height=canvas.winfo_height())
            back.lower()
        except Exception:
            pass

    def _paint_scroll_glass(self, canvas):
        """Лёгкое обновление только скроллируемой вкладки на кадре анимации."""
        if getattr(self, "_тянут_окно", False):
            return
        image = getattr(self._bg, "last_pil", None)
        if image is None or canvas is None:
            return
        try:
            if not canvas.winfo_exists() or not canvas.winfo_ismapped():
                return
            root_x, root_y = self.root.winfo_rootx(), self.root.winfo_rooty()
            view = (canvas.winfo_rootx() - root_x,
                    canvas.winfo_rooty() - root_y,
                    canvas.winfo_width(), canvas.winfo_height())
            view_right, view_bottom = view[0] + view[2], view[1] + view[3]
            self._view = (self.root.winfo_width(), self.root.winfo_height())
            frame = getattr(canvas, "_content_frame", None)
            if frame is None:
                return
            C = self.C
            side_alpha = self._alpha("side_alpha")
            panel_alpha = self._alpha("panel_alpha")
            self._keep_scrollable_wall(frame, C["bg"], side_alpha,
                                       image, (root_x, root_y))
            bg_gen = getattr(self, "_bg_gen", 0)
            tint_stamp = (bg_gen, panel_alpha, C["panel"], view)
            if getattr(canvas, "_panel_tint_stamp", None) != tint_stamp:
                # Неподвижный фон и та же область - тон уже известен.
                # Считаем один раз на кадр, а не на каждое движение колеса.
                tone_stamp = (bg_gen, view)
                if getattr(canvas, "_panel_tone_stamp", None) == tone_stamp:
                    tone = getattr(canvas, "_panel_tone", None)
                else:
                    tone = te.region_tone(image, view, bg_gen)
                    canvas._panel_tone = tone
                    canvas._panel_tone_stamp = tone_stamp
                canvas._panel_tint = te.blend_panel(tone, C, panel_alpha)
                canvas._panel_tint_stamp = tint_stamp
            panel_tint = getattr(canvas, "_panel_tint", C["panel"])

            def visible(rect):
                return not (rect[0] + rect[2] <= view[0]
                            or rect[0] >= view_right
                            or rect[1] + rect[3] <= view[1]
                            or rect[1] >= view_bottom)

            for box in getattr(self, "_rounded", []):
                try:
                    if (self._scroll_canvas_for(box) is not canvas
                            or not box.winfo_exists() or not box.winfo_ismapped()):
                        continue
                    rect = self._widget_rect(box, (root_x, root_y))
                    if not visible(rect) or rect[2] < 4 or rect[3] < 4:
                        continue
                    # уехавшая за край карточка почти не меняется на экране -
                    # не пересобираем её картинку, пока она не сдвинулась
                    if _wall_same(box, rect, bg_gen):
                        continue
                    photo = te.crop_photo(image, rect, reuse=box._wall_photo)
                    _wall_note(box, rect, bg_gen)
                    box.set_wall(photo)
                    tint = panel_tint
                    old = {str(box.fill), C["panel"],
                           str(self._tints.get(str(box), ""))}
                    if box.fill != tint or box.alpha != panel_alpha:
                        box.recolor(fill=tint, alpha=panel_alpha)
                    if panel_alpha >= 99:
                        self._tint_tree(box.body, tint, old)
                    else:
                        self._underlay(box.body, C["panel"], panel_alpha,
                                       image, self._widget_rect(box.body, (root_x, root_y)))
                        self._glass_tree(box.body, C["panel"], panel_alpha,
                                         image, (root_x, root_y), old | {tint})
                    self._tints[str(box)] = tint
                except Exception:
                    pass

            for wrap, inner in getattr(self, "_flat_cards", []):
                try:
                    if (self._scroll_canvas_for(wrap) is not canvas
                            or not wrap.winfo_exists() or not wrap.winfo_ismapped()):
                        continue
                    rect = self._widget_rect(wrap, (root_x, root_y))
                    if not visible(rect) or rect[2] < 4 or rect[3] < 4:
                        continue
                    tint = panel_tint
                    old = {str(inner.cget("bg")), C["panel"],
                           str(self._tints.get(str(wrap), ""))}
                    if panel_alpha >= 99:
                        self._tint_tree(inner, tint, old)
                    else:
                        self._underlay(wrap, C["border"], panel_alpha,
                                       image, rect)
                        self._underlay(inner, C["panel"], panel_alpha,
                                       image, self._widget_rect(inner, (root_x, root_y)))
                        self._glass_tree(inner, C["panel"], panel_alpha,
                                         image, (root_x, root_y), old | {tint})
                    self._tints[str(wrap)] = tint
                except Exception:
                    pass
        except Exception:
            pass

    def _paint_glass(self, again=True):
        """
        Настоящей прозрачности у виджетов Tk нет: под каждую область
        подкладывается кусок обоев, смешанный с её цветом по ползунку.
        """
        if getattr(self, "_тянут_окно", False):
            return
        image = getattr(self._bg, "last_pil", None)
        if image is None:
            return
        root_x = self.root.winfo_rootx()
        root_y = self.root.winfo_rooty()
        C = self.C
        win_w = self.root.winfo_width()
        win_h = self.root.winfo_height()
        self._view = (win_w, win_h)

        def rect_of(widget):
            return self._widget_rect(widget, (root_x, root_y))

        def underlay(widget, color, alpha):
            try:
                if not widget.winfo_exists() or not widget.winfo_ismapped():
                    return
                if widget.winfo_width() < 4 or widget.winfo_height() < 4:
                    return
                rect = rect_of(widget)
                # прокрученное за край окна не видно - не тратим на него время
                if rect[1] + rect[3] < 0 or rect[1] > win_h:
                    return
                self._underlay(widget, color, alpha, image, rect)
            except Exception:
                pass

        side_alpha = self._alpha("side_alpha")
        log_alpha = self._alpha("log_alpha")
        panel_alpha = self._alpha("panel_alpha")

        # общие рамки - всегда полностью прозрачные
        for widget in getattr(self, "_glass", []):
            underlay(widget, C["bg"], 0)

        # Правая панель и ряд вкладок: обои рисуются с привязкой к координатам
        # окна, а не к содержимому Canvas. Положение подложки обновляется при
        # каждом изменении прокрутки (yscrollcommand и обработчик yview).
        underlay(self.tab_holder, C["border"], side_alpha)
        for _label, frame in getattr(self, "_tabs", []):
            underlay(frame.holder, C["bg"], side_alpha)
            self._keep_scrollable_wall(frame, C["bg"], side_alpha,
                                      image, (root_x, root_y))
        # цвет самой рамки тоже подгоняем, иначе по краям видна старая полоса
        try:
            tone = te.region_tone(image, rect_of(self.tab_holder),
                                  getattr(self, "_bg_gen", 0))
            if tone:
                self.tab_holder.configure(
                    bg=te.mix(tone, C["border"], side_alpha / 100.0))
        except Exception:
            pass

        # окно вывода: сам tk.Text прозрачным не бывает, поэтому под него
        # кладём обои, а текст рисуем поверх на подобранном тоне
        try:
            log_tint = te.mix(te.region_tone(image, rect_of(self.text),
                                             getattr(self, "_bg_gen", 0))
                              or C["log_bg"], C["log_bg"], log_alpha / 100.0)
            self.log_inner.configure(bg=log_tint)
            self.text.configure(bg=log_tint)
            if log_alpha < 99:
                # журнал на холсте - обои кладём прямо в него
                slot = self._glass_photos.get("logview")
                photo = te.blend_crop(image, rect_of(self.text), C["log_bg"],
                                      log_alpha,
                                      slot[1] if slot else None,
                                      gen=getattr(self, "_bg_gen", 0))
                if photo is not None:
                    self._glass_photos["logview"] = [self.text, photo]
                    self.text.set_wall(photo)
            else:
                self._glass_photos.pop("logview", None)
                self.text.set_wall(None)
        except Exception:
            pass

        # карточки: скруглённые рисуем на холсте, чтобы углы остались углами
        for box_widget in getattr(self, "_rounded", []):
            try:
                if not box_widget.winfo_exists() or not box_widget.winfo_ismapped():
                    continue
                if box_widget.winfo_width() < 4:
                    continue
                scroll_canvas = self._scroll_canvas_for(box_widget)
                if scroll_canvas is not None:
                    # Для прозрачной карточки берём именно тот фрагмент
                    # обоев, который сейчас находится за её экранными bounds.
                    # Координату Canvas считаем напрямую, а PhotoImage внутри
                    # body переиспользуем — это сохраняет стекло без скачков.
                    rect = rect_of(box_widget)
                    if rect[1] + rect[3] < 0 or rect[1] > win_h:
                        continue
                    bg_gen = getattr(self, "_bg_gen", 0)
                    if not _wall_same(box_widget, rect, bg_gen):
                        box_widget.set_wall(te.crop_photo(
                            image, rect, reuse=box_widget._wall_photo))
                        _wall_note(box_widget, rect, bg_gen)
                    tone = te.region_tone(image, rect, bg_gen)
                    tint = te.blend_panel(tone, C, panel_alpha)
                    old = {str(box_widget.fill), C["panel"],
                           str(self._tints.get(str(box_widget), ""))}
                    box_widget.recolor(fill=tint, alpha=panel_alpha)
                    if panel_alpha >= 99:
                        self._tint_tree(box_widget.body, tint, old)
                    else:
                        self._underlay(box_widget.body, C["panel"], panel_alpha,
                                       image, rect_of(box_widget.body))
                        self._glass_tree(box_widget.body, C["panel"], panel_alpha,
                                         image, (root_x, root_y), old | {tint})
                    self._tints[str(box_widget)] = tint
                    continue
                rect = rect_of(box_widget)
                if rect[1] + rect[3] < 0 or rect[1] > win_h:
                    continue        # карточка прокручена за край окна
                bg_gen = getattr(self, "_bg_gen", 0)
                if not _wall_same(box_widget, rect, bg_gen):
                    box_widget.set_wall(te.crop_photo(
                        image, rect, reuse=box_widget._wall_photo))
                    _wall_note(box_widget, rect, bg_gen)
                tone = te.region_tone(image, rect, bg_gen)
                tint = te.blend_panel(tone, C, panel_alpha)
                old = {str(box_widget.fill), C["panel"],
                       str(self._tints.get(str(box_widget), ""))}
                box_widget.recolor(fill=tint, alpha=panel_alpha)
                if panel_alpha >= 99:
                    self._tint_tree(box_widget.body, tint, old)
                else:
                    self._underlay(box_widget.body, C["panel"], panel_alpha,
                                   image, rect_of(box_widget.body))
                    self._glass_tree(box_widget.body, C["panel"], panel_alpha,
                                     image, (root_x, root_y), old | {tint})
                self._tints[str(box_widget)] = tint
            except Exception:
                pass

        # карточки с прямыми углами
        for wrap, inner in getattr(self, "_flat_cards", []):
            try:
                if not wrap.winfo_exists() or not wrap.winfo_ismapped():
                    continue
                if wrap.winfo_width() < 4:
                    continue
                scroll_canvas = self._scroll_canvas_for(wrap)
                if scroll_canvas is not None:
                    card_rect = rect_of(wrap)
                    if card_rect[1] + card_rect[3] < 0 or card_rect[1] > win_h:
                        continue
                    tone = te.region_tone(image, card_rect,
                                          getattr(self, "_bg_gen", 0))
                    tint = te.blend_panel(tone, C, panel_alpha)
                    old = {str(inner.cget("bg")), C["panel"],
                           str(self._tints.get(str(wrap), ""))}
                    if panel_alpha >= 99:
                        self._tint_tree(inner, tint, old)
                    else:
                        underlay(wrap, C["border"], panel_alpha)
                        underlay(inner, C["panel"], panel_alpha)
                        self._glass_tree(inner, C["panel"], panel_alpha,
                                         image, (root_x, root_y), old | {tint})
                    self._tints[str(wrap)] = tint
                    continue
                card_rect = rect_of(wrap)
                if card_rect[1] + card_rect[3] < 0 or card_rect[1] > win_h:
                    continue        # карточка прокручена за край окна
                tone = te.region_tone(image, card_rect,
                                      getattr(self, "_bg_gen", 0))
                tint = te.blend_panel(tone, C, panel_alpha)
                old = {str(inner.cget("bg")), C["panel"],
                       str(self._tints.get(str(wrap), ""))}
                if panel_alpha >= 99:
                    self._tint_tree(inner, tint, old)
                else:
                    underlay(wrap, C["border"], panel_alpha)
                    underlay(inner, C["panel"], panel_alpha)
                    self._glass_tree(inner, C["panel"], panel_alpha,
                                     image, (root_x, root_y), old | {tint})
                self._tints[str(wrap)] = tint
            except Exception:
                pass

        # кнопки поверх прозрачных панелей перерисовываем последними
        for button in getattr(self, "_buttons", []):
            try:
                if button.winfo_exists() and button.winfo_ismapped():
                    button.redraw()
            except Exception:
                pass

        # После первого прохода метки меняют размер под картинку, поэтому
        # один раз повторяем - но только пока размеры ещё не измерены.
        if again and not self._glass_ready:
            try:
                self.root.update_idletasks()
                self._paint_glass(again=False)
                self._glass_ready = True
            except Exception:
                pass

    def _clear_glass(self):
        """Убирает подложки, когда фон снова сплошной цвет."""
        for key, entry in list(self._glass_photos.items()):
            widget = entry[0]
            try:
                if key == "logview":
                    widget.set_wall(None)          # журнал на холсте
                elif widget.winfo_class() == "Label" and \
                        widget.cget("compound") == "center":
                    widget.configure(image="", compound="none",
                                     width=0, height=0)
                else:
                    widget.destroy()
            except Exception:
                pass
        self._glass_photos.clear()
        self._stamps.clear()
        self._label_geom.clear()
        self._glass_ready = False
        for box_widget in getattr(self, "_rounded", []):
            try:
                box_widget.set_wall(None)
                old = {str(box_widget.fill),
                       str(self._tints.get(str(box_widget), ""))}
                box_widget.recolor(fill=self.C["panel"])
                self._tint_tree(box_widget.body, self.C["panel"], old)
            except Exception:
                pass
        for wrap, inner in getattr(self, "_flat_cards", []):
            try:
                self._tint_tree(inner, self.C["panel"],
                                {str(inner.cget("bg"))})
                wrap.configure(bg=self.C["border"])
            except Exception:
                pass
        self._tints.clear()
        try:
            self.log_inner.configure(bg=self.C["log_bg"])
            self.text.configure(bg=self.C["log_bg"])
            self.text.set_wall(None)
        except Exception:
            pass

    def _apply_window_flags(self):
        try:
            self.root.attributes("-alpha", float(config.get("opacity") or 1.0))
        except Exception:
            pass
        try:
            self.root.attributes("-topmost", bool(config.get("always_on_top")))
        except Exception:
            pass
        self._layout_panel(bool(config.get("compact")))

    def _layout_panel(self, hidden):
        # Панель всегда упаковывается первой, иначе диалог забирает её место.
        if hidden:
            self.right.pack_forget()
        elif self.right.winfo_manager() != "pack":
            self.right.pack(before=self._left, side="right", fill="y", padx=(EDGE, 0))
        self.panel_btn.configure_text("Настройки" if hidden else "Скрыть настройки")

    def _toggle_panel(self, event=None):
        hidden = not bool(config.get("compact"))
        top, bottom = self.text.yview()
        config.set_value("compact", hidden, notify=False)
        self._layout_panel(hidden)
        if hidden:
            self.entry.focus_set()
        self._label_geom.clear()
        self._glass_ready = False
        self.root.update_idletasks()
        if not hidden:
            self._fit_labels()
            self._fit_buttons()
        self.text.yview("moveto", 1.0 if bottom >= 0.999 else top)
        self._refresh_glass()
        return "break"

    def _open_tab(self, index):
        if config.get("compact"):
            self._toggle_panel()
        self._select_tab(index)
        return "break"

    # ---------- конструктор виджетов ----------

    def _card(self, parent, title):
        """Карточка. При ненулевом скруглении рисуется на холсте."""
        C = self.C
        radius = int(te.get("card_radius", 10))
        width = int(te.get("border_width", 1))

        if radius >= 3:
            wrap = RoundBox(parent, radius=radius,
                            fill=C["panel"], outline=C["border"],
                            border=width, bg=C["bg"])
            wrap.pack(fill="x", pady=(0, CARD_GAP))
            inner = wrap.body
            self._rounded.append(wrap)
        else:
            wrap = tk.Frame(parent, bg=C["border"] if width else C["panel"])
            wrap.pack(fill="x", pady=(0, CARD_GAP))
            inner = tk.Frame(wrap, bg=C["panel"], bd=0)
            inner.pack(fill="both", expand=True, padx=width, pady=width)
            self._painted.append((wrap, "border"))
            self._painted.append((inner, "panel"))
            # без скругления карточка - обычная рамка; её тоже нужно
            # делать прозрачной, иначе фон под ней не виден
            self._flat_cards.append((wrap, inner))
        if parent is self.tab_main and title:
            name = title.capitalize().replace("яндекс музыки", "Яндекс Музыки")
            header = tk.Label(inner, bg=C["panel"], fg=C["fg"], anchor="w",
                              cursor="hand2", font=self._ui(True), takefocus=True,
                              highlightthickness=1, highlightbackground=C["panel"],
                              highlightcolor=C["accent"], bd=0)
            header.pack(fill="x", padx=PAD, pady=GAP)
            self._painted.append((header, ("panel", "fg")))
            body = tk.Frame(inner, bg=C["panel"])
            self._painted.append((body, "panel"))
            wrap.section_body = body
            wrap.section_header = header
            wrap.section_name = name
            for seq in ("<Button-1>", "<Return>", "<space>"):
                header.bind(seq, lambda e, card=wrap: self._toggle_section(card))
            self._set_section(wrap, not self._sections)
            self._sections[name] = wrap
            inner = body
        elif title:
            label = tk.Label(inner, text=title, bg=C["panel"], fg=C["dim"],
                             font=self._ui(True, small=True))
            label.pack(anchor="w", padx=PAD, pady=(PAD, GAP))
            self._painted.append((label, ("panel", "dim")))
        # нижний отступ карточки - один раз здесь, а не у каждого элемента
        spacer = tk.Frame(inner, bg=C["panel"], height=PAD - GAP)
        spacer.pack(side="bottom", fill="x")
        self._painted.append((spacer, "panel"))
        return inner

    def _row(self, parent, text="", width=10):
        """
        Строка настройки: подпись слева, поле справа.

        Раньше подпись имела жёсткую ширину в знаках, и длинные названия
        обрывались («Размер локаль…», «Нейросеть» ещё влезала, а «Размер
        локальной модели» - уже нет). Теперь ширины нет: подпись занимает
        столько места, сколько нужно тексту, а перенос включается только
        если она всё равно не влезает в панель.
        """
        C = self.C
        row = tk.Frame(parent, bg=C["panel"])
        row.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._painted.append((row, "panel"))
        if text:
            # Ширины в знаках больше нет: раньше width=10 обрезал подпись
            # («Размер локаль…»). Если подпись всё равно длинная, она
            # переносится на вторую строку - это лучше обрезки.
            # Перенос - по целым СЛОВАМ: если слово шире отведённого места,
            # Tk рвёт его посередине («Обращени/е», «Прозрачн/.»). Такое
            # слово уходит на свою строку с разрешением чуть шире остатка.
            label = tk.Label(row, text=text, bg=C["panel"], fg=C["dim"],
                             font=UI_FONT, anchor="w", justify="left",
                             wraplength=max(140, int(self._wrap_width() * 0.62)))
            label.configure(wraplength=max(int(label.cget("wraplength")),
                                           self._слово_целиком(label) + 2))
            label.pack(side="left", anchor="w")
            self._painted.append((label, ("panel", "dim")))
            # Подпись делить пополам от ширины панели нельзя: при крупном
            # шрифте половина меньше самого слова, и оно обрезается
            # («Прозрачн.» без конца). Считаем по месту, которое реально
            # осталось в строке после поля ввода.
            self._fit_row_label(row, label)
        return row

    def _fit_row_label(self, row, label):
        """
        Перенос подписи строки - по остатку места в этой строке.

        В строке уже может стоять поле ввода справа, поэтому ширину берём
        не у панели, а у самой строки минус то, что заняли соседи.
        """
        def подогнать(event=None):
            try:
                ширина = getattr(event, "width", 0) or row.winfo_width()
                if not ширина or ширина <= 1:
                    return
                занято = 0
                for сосед in row.winfo_children():
                    if сосед is label:
                        continue
                    if сосед.winfo_ismapped() or сосед.winfo_reqwidth():
                        занято += сосед.winfo_reqwidth() + 8
                доступно = max(110, ширина - занято - 4)
                доступно = max(доступно, self._слово_целиком(label) + 2)
                if int(label.cget("wraplength") or 0) != доступно:
                    label.configure(wraplength=доступно)
            except Exception:
                pass

        try:
            row.bind("<Configure>", подогнать, add="+")
            подогнать()
        except Exception:
            pass
        return label

    def _panel_width(self):
        """
        Настоящая ширина правой панели в пикселях.

        Раньше здесь читалось cget("width"), а это ЗАЯВКА на ширину: она
        остаётся 560, даже когда панель на экране всего 396 пикселей.
        Из-за этого ширина переноса текста считалась на 100 с лишним
        пикселей больше нужной, строки уезжали за край панели, и подписи
        обрезались на полуслове («...Нужен интернет и ключ» без начала).
        Берём фактическую ширину, а заявку - только пока окно не нарисовано.
        """
        try:
            факт = int(self.right.winfo_width())
        except Exception:
            факт = 0
        if факт > 50:
            return факт
        try:
            return max(180, min(факт or SIDE_W, int(self.right.cget("width"))))
        except Exception:
            return SIDE_W

    def _wrap_width(self):
        """
        Сколько пикселей реально отведено тексту в правой панели.

        Считаем от ФАКТИЧЕСКОЙ ширины: карточка внутри панели съедает
        отступы и скругление (PAD с двух сторон + внутренний отступ
        RoundBox), поэтому запас делаем с избытком - лучше текст
        перенесётся на строку раньше, чем упрётся в край и обрежется.
        """
        ширина = self._panel_width() - PAD * 2 - 24
        return max(150, ширина)

    def _в_правой_панели(self, widget):
        """Метка лежит внутри правой панели? Только их и подгоняем."""
        try:
            сейчас = widget
            while сейчас is not None:
                if сейчас is self.right:
                    return True
                сейчас = сейчас.master
        except Exception:
            pass
        return False

    def _fit_labels(self):
        """
        Подгоняет перенос у подписей правой панели под её настоящую ширину.

        Вызывается после изменения размера окна и после смены шрифта:
        иначе метки, созданные при старой ширине, остаются с прежним
        переносом. Метки вне правой панели (подсказка внизу окна) не
        трогаем - у них своя, широкая полоса.
        """
        ширина = self._wrap_width()
        for widget, _key in list(getattr(self, "_painted", [])):
            try:
                if not widget.winfo_exists():
                    continue
                if widget.winfo_class() != "Label":
                    continue
                if int(widget.cget("wraplength") or 0) <= 0:
                    continue
                if not self._в_правой_панели(widget):
                    continue
                своё = max(ширина, self._слово_целиком(widget) + 2)
                widget.configure(wraplength=своё)
            except Exception:
                pass
        # подписи галочек живут в отдельном списке
        for _holder, label, _box in list(getattr(self, "_checks", [])):
            try:
                if self._в_правой_панели(label):
                    label.configure(wraplength=ширина)
            except Exception:
                pass

    def _on_right_resized(self, event=None):
        """
        Панель поменяла ширину - поправить перенос подписей.

        Сравниваем с прошлой шириной, чтобы не гонять пересчёт на каждый
        пиксель: <Configure> приходит и при обычной перерисовке.
        """
        if getattr(self, "_тянут_окно", False):
            return
        ширина = getattr(event, "width", 0) or 0
        if not ширина:
            return
        if abs(ширина - getattr(self, "_last_panel_w", 0)) < 8:
            return
        self._last_panel_w = ширина
        try:
            self._fit_labels()
            self._fit_buttons()
        except Exception:
            pass

    def _слово_целиком(self, label):
        """
        Ширина самого длинного слова подписи в пикселях.

        Нужна, чтобы перенос никогда не был УЖЕ одного слова: иначе Tk
        рвёт слово посередине - «Обращени/е», «Прозрачн/.». Лучше пусть
        слово займёт свою строку целиком.
        """
        try:
            from tkinter import font as tkfont
            шрифт = tkfont.Font(font=label.cget("font"))
            слова = str(label.cget("text") or "").split()
            return max([шрифт.measure(с) for с in слова] or [0])
        except Exception:
            return 0

    def _self_wrap(self, label, margin=14):
        """
        Держит перенос подписи равным НАСТОЯЩЕЙ ширине её контейнера.

        Формула «ширина панели минус отступы» не годится: отступы внутри
        карточки зависят от скругления и от размера шрифта, и при крупном
        шрифте посчитанная ширина оказывалась больше реального места. Тогда
        Tk ставит метку шире родителя и центрует её - подпись обрезается
        с обеих сторон («айден, связь е» вместо «GigaChat: ключ найден,
        связь ещё не проверена»). Здесь ширина берётся у самого контейнера
        при каждой его перерисовке, поэтому обрезки нет ни при каком шрифте.
        """
        def подогнать(event=None):
            try:
                ширина = getattr(event, "width", 0) or label.master.winfo_width()
            except Exception:
                return
            if not ширина or ширина <= 1:
                return
            отступы = 0
            try:
                инфо = label.pack_info()
                padx = инфо.get("padx", 0)
                if isinstance(padx, str):
                    части = [int(ч) for ч in padx.split() if ч.strip().lstrip("-").isdigit()]
                    отступы = sum(части) if части else 0
                else:
                    отступы = int(padx) * 2
            except Exception:
                отступы = 0
            # Соседи по строке тоже занимают место: слева от подписи галочки
            # стоит сама галочка, справа от подписи строки - поле ввода.
            # Без этого счёта подпись просит больше, чем ей дали, и её
            # последняя буква уезжает за край («источника/м»).
            try:
                # Считаем только тех соседей, кто стоит В ТОЙ ЖЕ СТРОКЕ:
                # у вертикально сложенных рамок ширина вообще ни при чём,
                # и вычитать её нельзя - подпись сжалась бы в столбик.
                свой_бок = "left"
                try:
                    свой_бок = str(label.pack_info().get("side", "top"))
                except Exception:
                    pass
                for сосед in label.master.winfo_children():
                    if сосед is label:
                        continue
                    try:
                        бок = str(сосед.pack_info().get("side", "top"))
                    except Exception:
                        continue
                    if бок in ("left", "right") and свой_бок in ("left", "right"):
                        отступы += сосед.winfo_reqwidth() + 6
            except Exception:
                pass
            предел_снизу = int(ширина * 0.55)
            доступно = max(120, предел_снизу, ширина - отступы - margin)
            доступно = max(доступно, self._слово_целиком(label) + 2)
            try:
                if int(label.cget("wraplength") or 0) != доступно:
                    label.configure(wraplength=доступно)
            except Exception:
                pass

        try:
            label.master.bind("<Configure>", подогнать, add="+")
            подогнать()
        except Exception:
            pass
        return label

    def _hint(self, parent, text=""):
        C = self.C
        label = tk.Label(parent, text=text, bg=C["panel"], fg=C["dim"],
                         font=self._ui(small=True),
                         wraplength=self._wrap_width(),
                         justify="left")
        label.pack(fill="x", anchor="w", padx=PAD, pady=(0, GAP))
        self._painted.append((label, ("panel", "dim")))
        self._self_wrap(label, margin=PAD)
        return label

    def _check(self, parent, text, variable, command=None):
        """
        Галочка с переносом длинного текста.

        Раньше длинные подписи вроде «Проверять ответы по источникам, и
        если подтверждения нет - отвечать выбранной моделью» не влезали в
        правую панель и обрывались на полуслове: обычный ttk.Checkbutton не переносит строки, а обрезает
        их. Поэтому подпись - отдельная метка с переносом, а сама галочка
        стоит слева без текста.
        """
        holder = tk.Frame(parent, bg=self.C["panel"])
        holder.pack(fill="x", padx=PAD, pady=2)
        self._painted.append((holder, "panel"))
        box = ttk.Checkbutton(holder, text="", variable=variable,
                              command=command, takefocus=0)
        box.pack(side="left", anchor="n")
        label = tk.Label(holder, text=text, bg=self.C["panel"],
                         fg=self.C["fg"], font=self._ui(), justify="left",
                         anchor="w", wraplength=self._wrap_width())
        label.pack(side="left", fill="x", expand=True, padx=(4, 0))
        self._self_wrap(label, margin=8)
        self._painted.append((label, ("panel", "fg")))
        label.bind("<Button-1>", lambda _e: (variable.set(not variable.get()),
                                            command and command()))
        label.configure(cursor="hand2")
        self._checks.append((holder, label, box))
        return box

    def _button_height(self, text):
        """
        Высота кнопки: обычная, а для двухстрочной подписи - вдвое больше.

        Иначе перенесённый текст просто не поместится в нарисованную кнопку
        и обрежется уже по высоте.
        """
        база = int(te.get("button_height", 34))
        строк = str(text).count("\n") + 1
        if строк == 1:
            return база
        # Раньше на любую многострочную подпись добавлялось ровно 18
        # пикселей - хватало на две строки при обычном шрифте. При крупном
        # шрифте строк бывает три, и хвост подписи обрезался по высоте
        # («Перейти к настройкам стиля» без последнего слова).
        размер = int(te.get("ui_size", 9))
        высота_строки = int(размер * 1.7) + 2
        return max(база + 18, строк * высота_строки + 10)

    def _soft_wrap(self, text, запас=26):
        """
        Переносит длинную подпись кнопки на две строки - по СЛОВАМ.

        Ширину кнопки заранее не измерить (шрифт настраивается), поэтому
        считаем по числу знаков. Знаков на строку должно быть меньше при
        крупном шрифте: иначе широкое слово всё равно не влезает, и Tk
        рвёт его посередине («Обращени/е»). Однобуквенные хвосты не
        оставляем - переносим слово целиком.
        """
        try:
            ширина = self._wrap_width()
        except Exception:
            ширина = SIDE_W - PAD * 2
        # средняя ширина знака растёт вместе со шрифтом: 9 px на размере 9,
        # около 14 px на размере 14
        размер = int(te.get("ui_size", 9))
        ширина_знака = max(6, int(9 + (размер - 9) * 1.0))
        предел = max(12, int(ширина / ширина_знака))
        if len(text) <= предел:
            return text
        слова, строки, строка = text.split(), [], ""
        for слово in слова:
            if строка and len(строка) + 1 + len(слово) > предел:
                строки.append(строка)
                строка = слово
            else:
                строка = f"{строка} {слово}".strip()
        if строка:
            строки.append(строка)
        return "\n".join(строки)

    def _button(self, parent, text, command, accent=False):
        """
        Кнопка одинаковой высоты и с ровными отступами.

        Длинную подпись переносим на две строки: обрезанное на полуслове
        «Проверить связь с облачным GigaC…» ничего не объясняет.
        """
        полный = text
        text = self._soft_wrap(полный)
        button = ShapeButton(parent, text, command=command, accent=accent,
                             owner=self, height=self._button_height(text))
        # Полную подпись запоминаем: при сборке окна ширина панели ещё не
        # известна, поэтому перенос считается наугад. Как только панель
        # получила настоящую ширину, _fit_buttons() пересчитает заново.
        button.full_text = полный
        button.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._buttons.append(button)
        return button

    def _fit_buttons(self):
        """Пересчитывает перенос подписей кнопок по настоящей ширине панели."""
        for button in list(getattr(self, "_buttons", [])):
            полный = getattr(button, "full_text", None)
            if not полный:
                continue
            try:
                if not button.winfo_exists():
                    continue
                нужно = self._soft_wrap(полный)
                if нужно != getattr(button, "text", None):
                    button.configure_text(нужно)
                высота = self._button_height(нужно)
                button.min_height = высота
                button.configure(height=высота)
                button.redraw()
            except Exception:
                pass

    def _small_button(self, parent, text, command, width=44, accent=False):
        """Узкая кнопка в строку (OK, +)."""
        button = ShapeButton(parent, text, command=command, accent=accent,
                             owner=self, width=width)
        self._buttons.append(button)
        return button

    def _combo(self, parent, variable, values, width=14, readonly=True,
               on_select=None):
        """Выпадающий список. Колесо мыши значение не меняет."""
        box = ttk.Combobox(parent, textvariable=variable, values=values,
                           font=self._ui(), width=width,
                           state="readonly" if readonly else "normal")
        box.pack(side="left", fill="x", expand=True, padx=(6, 0))
        if on_select is not None:
            box.bind("<<ComboboxSelected>>", on_select)
        self._no_wheel(box)
        self._combos.append(box)
        return box

    def _tag_panel_wheel(self, widget):
        """Своя метка обрабатывает колесо раньше стандартных обработчиков Tk."""
        if not getattr(self, "_panel_wheel_tag", None):
            return
        if self._scroll_canvas_for(widget) is None:
            return
        # Список вариантов имеет собственную прокрутку: иначе нельзя добраться
        # до скрытых вариантов при большом их количестве.
        if widget.winfo_class() == "Listbox":
            return
        tags = widget.bindtags()
        if self._panel_wheel_tag not in tags:
            widget.bindtags((self._panel_wheel_tag,) + tags)

    def _install_panel_wheel(self):
        """Прокрутка действует над всеми виджетами панелей, без bind_all/Leave."""
        self._panel_wheel_tag = "ArsenalPanelWheel"
        def wheel(event):
            widget = event.widget
            # Windows иногда адресует колесо виджету с фокусом. Если курсор
            # над другой панелью, прокручиваем именно то, что под курсором.
            try:
                under = self.root.winfo_containing(event.x_root, event.y_root)
                if under is not None and self._scroll_canvas_for(under) is not None:
                    widget = under
            except (AttributeError, tk.TclError):
                pass
            canvas = self._scroll_canvas_for(widget)
            if canvas is None:
                return
            num = getattr(event, "num", None)
            delta = getattr(event, "delta", 0) or 0
            if num == 4:
                amount = -1.0
            elif num == 5:
                amount = 1.0
            elif delta:
                # Windows передаёт 120 на щелчок, тачпады могут давать дробь.
                # В macOS величина события обычно равна одному шагу.
                system = self.root.tk.call("tk", "windowingsystem")
                amount = -float(delta) / (1.0 if system == "aqua" else 120.0)
            else:
                return "break"
            self._wheel_scroll(canvas, amount)
            return "break"  # не вращаем combobox и не двигаем ползунок

        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.root.bind_class(self._panel_wheel_tag, sequence, wheel)
        def attach(widget):
            self._tag_panel_wheel(widget)
            for child in widget.winfo_children():
                attach(child)
        for _title, frame in self._tabs:
            attach(frame.master)

    def _no_wheel(self, widget):
        """
        Запрещает менять значение колесом мыши: список выбирается только
        шторкой, а ползунок - перетаскиванием. Прокрутка панели при этом
        продолжает работать.
        """
        def block(event):
            try:
                canvas = self._scroll_canvas_for(widget)
                if canvas is not None:
                    step = -1 if getattr(event, "delta", 0) > 0 \
                        or getattr(event, "num", 0) == 4 else 1
                    self._wheel_scroll(canvas, step)
            except Exception:
                pass
            return "break"

        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            widget.bind(sequence, block)
        return widget

    def _scroll_canvas_for(self, widget):
        """Находит прокручиваемую панель, внутри которой лежит виджет."""
        node = widget
        while node is not None:
            if isinstance(node, tk.Canvas) and getattr(node, "_scrollable", False):
                return node
            node = getattr(node, "master", None)
        return None

    def _widget_rect(self, widget, origin=None):
        """Координаты виджета в окне с учётом текущего смещения Canvas.

        На Windows `winfo_rooty()` у вложенных Tk-виджетов иногда обновляется
        позже самого Canvas. Для прокручиваемого содержимого вычисляем экранную
        позицию из canvas.canvasy(0), чтобы подложка обоев была привязана к окну.
        """
        try:
            root_x, root_y = origin or (self.root.winfo_rootx(), self.root.winfo_rooty())
            canvas = self._scroll_canvas_for(widget)
            if canvas is not None:
                node = widget
                local_x = local_y = 0
                while getattr(node, "master", None) is not canvas:
                    local_x += node.winfo_x()
                    local_y += node.winfo_y()
                    node = node.master
                window = getattr(canvas, "_content_window", None)
                window_x, window_y = canvas.coords(window) if window else (0, 0)
                x = (canvas.winfo_rootx() - root_x + window_x
                     - canvas.canvasx(0) + local_x)
                y = (canvas.winfo_rooty() - root_y + window_y
                     - canvas.canvasy(0) + local_y)
                return (int(round(x)), int(round(y)),
                        widget.winfo_width(), widget.winfo_height())
            return (widget.winfo_rootx() - root_x,
                    widget.winfo_rooty() - root_y,
                    widget.winfo_width(), widget.winfo_height())
        except Exception:
            root_x, root_y = origin or (self.root.winfo_rootx(), self.root.winfo_rooty())
            return (widget.winfo_rootx() - root_x,
                    widget.winfo_rooty() - root_y,
                    widget.winfo_width(), widget.winfo_height())

    def _glide_log(self, direction):
        """
        Плавная прокрутка журнала. Обои под текстом при этом остаются
        на месте: холст двигает всё своё содержимое, поэтому картинку
        приходится переставлять на каждом шаге.
        """
        view = self.text
        # Шаг в те же 90 пикселей, что и у остальных прокруток окна: одна
        # скорость и одно ощущение. Раньше журнал еле полз: 60 пикселей
        # делились ещё на шаги, и за прокрутку колеса он сдвигался на 5-12
        # пикселей вместо трёх строк.
        view._want = getattr(view, "_want", 0) + direction * 90
        if getattr(view, "_gliding", False):
            return

        def step():
            want = getattr(view, "_want", 0)
            if not want:
                view._gliding = False
                return
            view._gliding = True
            # Двигаем крупными шагами: 1/3 остатка, но не меньше 12 пикселей
            # (раньше было 1/5 и минимум 5 - отсюда «ползёт»).
            move = max(12, int(abs(want) / 3))
            move = min(move, abs(want))
            move = move if want > 0 else -move
            view._want = want - move
            try:
                # Предел прокрутки берём из scrollregion - это ровно то, что
                # использует сама Tk. Раньше считали по bbox("all"), а обои
                # висят на высоте окна и в bbox не попадают, поэтому внизу
                # допустимый предел выходил меньше реального: журнал
                # «застревал» и колесо вверх не срабатывало.
                область = view.cget("scrollregion")
                if область:
                    части = [float(x) for x in str(область).split()]
                    высота_содержимого = части[3] - части[1]
                else:
                    area = view.bbox("all")
                    высота_содержимого = (area[3] - area[1]) if area else 1
                maximum = max(0.0, высота_содержимого - view.winfo_height())
                top = view.canvasy(0) + move
                top = max(0.0, min(top, maximum))
                if высота_содержимого > 0:
                    view.yview_moveto(top / высота_содержимого)
                view.keep_wall()       # обои остаются на месте
            except Exception:
                view._want = 0
            view.after(16, step)

        step()

    def _wheel_scroll(self, canvas, direction):
        """Пиксельная прокрутка с временной интерполяцией и кадром 60 Гц."""
        interval = 1.0 / 60.0
        try:
            area = canvas.bbox("all")
            total = max(1, area[3] - area[1]) if area else 1
            maximum = max(0, total - canvas.winfo_height())
            current = canvas.canvasy(0)
            target = getattr(canvas, "_scroll_target", current)
            target = max(0.0, min(float(maximum), target + direction * 90.0))
            canvas._scroll_target = target
            if getattr(canvas, "_gliding", False):
                return
            if abs(target - current) < 0.5:
                return
            canvas._gliding = True
            canvas._scroll_from = current
            canvas._scroll_started = time.perf_counter()
            canvas._scroll_frame_due = canvas._scroll_started
        except Exception:
            return

        duration = 0.16

        def step():
            try:
                if not canvas.winfo_exists():
                    return
                now = time.perf_counter()
                progress = min(1.0, (now - canvas._scroll_started) / duration)
                eased = 1.0 - (1.0 - progress) ** 3
                start = canvas._scroll_from
                end = canvas._scroll_target
                top = start + (end - start) * eased
                area = canvas.bbox("all")
                total = max(1, area[3] - area[1]) if area else 1
                maximum = max(0, total - canvas.winfo_height())
                top = max(0.0, min(float(maximum), top))
                # Вызов общего yview проходит через точечный обработчик фона.
                canvas.yview("moveto", top / total)
                if progress >= 1.0:
                    canvas._gliding = False
                    canvas._scroll_target = top
                    return
                canvas._scroll_frame_due += interval
                wait_ms = max(1, int((canvas._scroll_frame_due - time.perf_counter()) * 1000))
                canvas.after(wait_ms, step)
            except Exception:
                canvas._gliding = False

        step()

    def _schedule_panel_repaint(self, canvas=None):
        """Коалесцирует внешние прокрутки в одно целевое обновление."""
        if getattr(self, "_тянут_окно", False):
            return
        if getattr(self, "_bg_label", None) is None:
            return
        if canvas is not None:
            pending = getattr(self, "_panel_repaint_canvases", None)
            if pending is None:
                pending = self._panel_repaint_canvases = set()
            pending.add(canvas)
        if getattr(self, "_panel_repaint_job", None) is not None:
            return
        try:
            self._panel_repaint_job = self.root.after_idle(self._flush_panel_repaint)
        except Exception:
            self._panel_repaint_job = None

    def _flush_panel_repaint(self):
        self._panel_repaint_job = None
        pending = list(getattr(self, "_panel_repaint_canvases", ()))
        getattr(self, "_panel_repaint_canvases", set()).clear()
        for canvas in pending:
            self._paint_scroll_glass(canvas)

    def _repaint_now(self, canvas=None):
        """Сразу обновляет только слои стекла, принадлежащие этому Canvas."""
        if getattr(self, "_bg_label", None) is None:
            return
        if canvas is not None:
            self._paint_scroll_glass(canvas)
        else:
            self._paint_glass(again=False)

    def _scrolled(self):
        """
        Панель прокрутилась - виджеты уехали, а подложки остались на месте.
        Пересчитываем их, иначе рисунок «съезжает» вместе с настройками.
        """
        if getattr(self, "_bg_label", None) is None:
            return
        # Важно перерисовать подложки в том же такте, что и сдвиг виджетов.
        # Если сделать это «чуть позже», глаз успевает увидеть кадр, где
        # настройки уже уехали, а обои под ними ещё старые - это и есть рывок.
        try:
            self._paint_glass(again=False)
        except Exception:
            pass

    def _refresh_glass(self, delay=60):
        """Просит перерисовать подложки чуть позже, когда виджеты уже уложены."""
        if getattr(self, "_bg_label", None) is None:
            return
        try:
            self.root.after(delay, self._paint_glass)
        except Exception:
            pass

    def _restore_window(self, reset=False):
        if reset:
            if self._fullscreen:
                self._toggle_fullscreen()
            self.root.state("normal")
        rect = None if reset else _saved_rect(config.get("window_rect"))
        minimum, (w, h, x, y) = _fit_window(rect, _work_area(self.root, rect))
        self.root.minsize(*minimum)
        # Отрицательные абсолютные координаты второго монитора — «+-…».
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _save_window(self):
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
            self._save_job = None
        if self._fullscreen or self.root.state() != "normal":
            return
        w, h = self.root.winfo_width(), self.root.winfo_height()
        x, y = self.root.winfo_x(), self.root.winfo_y()
        if w > 100 and h > 100 and min(x, y) > -30000:
            config.set_value("window_rect", [w, h, x, y], notify=False)

    def _toggle_fullscreen(self, event=None):
        entering = not self._fullscreen
        if entering:
            self._save_window()
            self._was_zoomed = self.root.state() == "zoomed"
        self._fullscreen = entering
        try:
            self.root.attributes("-fullscreen", entering)
        except tk.TclError as exc:
            self._fullscreen = not entering
            print(f"[Ошибка окна] Полный экран недоступен. {exc}")
            return "break"
        if not entering and self._was_zoomed:
            self.root.state("zoomed")
        self.full_button.configure_text("Выйти из полного экрана  ·  F11" if entering
                                        else "На весь экран  ·  F11")
        self.full_button.full_text = self.full_button.text
        self.root.after_idle(lambda: _apply_caption(self.root, self.C["panel"]))
        return "break"

    def _escape_window(self, event):
        if self._fullscreen:
            return self._toggle_fullscreen()
        if event.widget is self.entry:
            return self._clear_input()

    ДОЛЯ_ПАНЕЛИ = 0.35

    def _apply_panel_ratio(self, width=None):
        width = width or self.root.winfo_width()
        if width <= 1:
            return
        target = min(500, max(350, round(width * self.ДОЛЯ_ПАНЕЛИ)))
        if getattr(self, "_panel_want", None) != target:
            self._panel_want = target
            self.right.configure(width=target)

    def _set_size_lock(self):
        locked = bool(self.lock_var.get())
        if self._fullscreen:
            self._toggle_fullscreen()
        if locked and self.root.state() == "zoomed":
            self.root.state("normal")
            self.root.update_idletasks()
        self._save_window()
        self.root.resizable(not locked, not locked)
        config.set_value("window_locked", locked, notify=False)
        self.root.after_idle(self._restore_frame_style)

    def _restore_frame_style(self):
        _apply_caption(self.root, self.C["panel"])
        icon = getattr(self.root, "_arsenal_icon", None)
        if icon is not None:
            icon.apply()

    def _end_preview(self, event=None):
        if event is not None and event.widget is not self.root:
            return
        if self._preview is not None:
            self._preview.close()

    def _show_preview(self, size):
        preview = self._preview
        if preview is None or self._fullscreen:
            return False
        try:
            if not preview.overlay:
                if not preview.dragging():
                    return False
                width = self._surface.winfo_width()
                height = self._surface.winfo_height()
                if not preview.begin(self.root.winfo_id(), min(width, size[0]), min(height, size[1])):
                    return False
                # Пока движется рамка, не запускаем pack для сотен дочерних виджетов.
                self._surface.place_configure(relwidth=0, relheight=0, width=width, height=height)
            if preview.draw(*size):
                return True
        except (OSError, tk.TclError):
            pass
        self._end_preview()
        self._surface.place_configure(relwidth=1, relheight=1, width=0, height=0)
        return False

    def _on_resize(self, event):
        if event.widget is not self.root or min(event.width, event.height) <= 1:
            return
        size = (event.width, event.height)
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
            self._save_job = None
        if size == self._last_size:
            if not self._тянут_окно:
                self._save_job = self.root.after(500, self._save_window)
            return
        self._last_size = size
        if not self._тянут_окно:
            self._тянут_окно = True
            if self._bg_job:
                self.root.after_cancel(self._bg_job)
                self._bg_job = None
        if self._show_preview(size):
            if self._resize_job is None:
                self._resize_job = self.root.after(20, self._finish_resize)
            return
        if self._resize_job is not None:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(85, self._finish_resize)

    def _finish_resize(self):
        self._resize_job = None
        preview = self._preview
        if preview is not None and preview.overlay and preview.dragging():
            self._resize_job = self.root.after(20, self._finish_resize)
            return
        try:
            if preview is not None and preview.overlay:
                self._surface.place_configure(relwidth=1, relheight=1, width=0, height=0)
            previous = getattr(self, "_panel_want", None)
            self._apply_panel_ratio(self._last_size[0])
            self.root.update_idletasks()
            if self._panel_want != previous:
                self._label_geom.clear()
                self._fit_labels()
                self._fit_buttons()
                self.root.update_idletasks()
            if self._resize_job is not None:
                return
            self._тянут_окно = False
            self.text._reflow()
            if self._bg_label is not None:
                self._glass_at = 0
                self._draw_background()
        finally:
            if self._resize_job is None:
                self._тянут_окно = False
                self._end_preview()
                if self._save_job is None:
                    self._save_job = self.root.after(350, self._save_window)

    def _switch_log(self, dialog):
        if self.dialog_mode == dialog:
            return
        self.dialog_mode = dialog
        for mode, button in self._mode_buttons.items():
            button.accent = mode == dialog
            button.redraw()
        self.text.render()
        if getattr(self.text, "_query", ""):
            self.text._mark_hit(scroll=True)
        else:
            self.text.see_end()

    def _open_find(self, event=None):
        if not self.find_bar.winfo_manager():
            self.find_bar.pack(before=self._log_wrap, fill="x", pady=(0, 6))
        self.find_entry.focus_set()
        self.find_entry.selection_range(0, "end")
        return "break"

    def _close_find(self, event=None):
        self.find_var.set("")
        self.find_bar.pack_forget()
        self.entry.focus_set()
        return "break"

    def _move_find(self, step):
        self.text.find_message(self.find_var.get(), step)
        self.find_entry.focus_set()
        return "break"

    def _build_find(self, left, bar):
        C = self.C
        btn = self._small_button(bar, "Поиск", self._open_find, width=74)
        btn.pack(side="right", pady=3)
        row = self.find_bar = tk.Frame(left, bg=C["panel"])
        self._painted.append((row, "panel"))
        for title, action in (("×", self._close_find), ("↓", lambda: self._move_find(1)),
                              ("↑", lambda: self._move_find(-1))):
            self._small_button(row, title, action, width=36).pack(side="right", padx=2, pady=3)
        self.find_count = tk.Label(row, text="Поиск", bg=C["panel"], fg=C["dim"], font=self._ui())
        self.find_count.pack(side="right", padx=8)
        self._painted.append((self.find_count, ("panel", "dim")))
        self.find_var = tk.StringVar()
        field = self.find_entry = tk.Entry(row, textvariable=self.find_var, width=6, bd=0)
        field.pack(side="left", fill="x", expand=True, padx=6, ipady=5)
        self._entries.append(field)
        self.find_var.trace_add("write", lambda *_: self.text.find_message(self.find_var.get()))
        field.bind("<Return>", lambda e: self._move_find(-1))
        field.bind("<Shift-Return>", lambda e: self._move_find(1))
        field.bind("<Escape>", self._close_find)
        self.root.bind("<Control-f>", self._open_find)

    def _copy_reply(self):
        reply = next((line.partition(":")[2].strip() for line, _, _ in reversed(self.text.lines)
                      if line.startswith("СЛУШАЮ:")), "")
        message = "Нет ответа"
        if reply:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(reply)
                message = "Скопировано"
            except tk.TclError:
                message = "Буфер занят"
        self.copy_btn.configure_text(message)
        if getattr(self, "_copy_timer", None):
            self.root.after_cancel(self._copy_timer)
        self._copy_timer = self.root.after(1400, lambda: self.copy_btn.configure_text("Копировать ответ"))

    @staticmethod
    def _set_section(card, opened):
        # Меняем только раскладку. Значения и обработчики живут в тех же виджетах.
        if opened:
            card.section_body.pack(fill="x")
        else:
            card.section_body.pack_forget()
        card.section_open = opened
        card.section_header.configure(text=("▼   " if opened else "▶   ") + card.section_name)

    def _section_caption(self):
        opened = any(card.section_open for card in self._sections.values())
        self._fold_button.configure_text("Свернуть всё" if opened else "Раскрыть всё")

    def _position_section(self, card=None):
        self._section_caption()
        # Координаты меняются после pack/pack_forget. Сначала завершаем раскладку.
        self.tab_main.update_idletasks()
        canvas = self.tab_main.master
        height = max(1, self.tab_main.winfo_height())
        target = card.winfo_y() if card is not None else 0
        canvas.yview("moveto", target / height if height > canvas.winfo_height() else 0)
        self._refresh_glass()

    def _toggle_section(self, card):
        card.section_header.focus_set()
        self._set_section(card, not card.section_open)
        self._position_section(card)
        return "break"

    def _toggle_sections(self):
        expand = not any(card.section_open for card in self._sections.values())
        for card in self._sections.values():
            if card.section_open != expand:
                self._set_section(card, expand)
        self._position_section()

    def _jump_section(self, event):
        card = self._sections.get(event.widget.get())
        event.widget.set("Перейти к разделу…")
        if card is not None:
            if not card.section_open:
                self._set_section(card, True)
            self._position_section(card)

    def _select_tab(self, index):
        """Показывает выбранную вкладку."""
        if index == 4:
            self._refresh_apps()
            self._refresh_names()
        self._active_tab = index
        for position, (_label, frame) in enumerate(self._tabs):
            holder = frame.holder
            if position == index:
                holder.pack(fill="both", expand=True, padx=1, pady=1)
            else:
                holder.pack_forget()
        self._paint_tabs()
        self._refresh_glass()

    def _hover_tab(self, index, entered):
        if index == self._active_tab:
            return
        button = self._tab_buttons[index]
        button.configure(bg=self.C["hover"] if entered else self.C["bg"],
                         fg=self.C["fg"] if entered else self.C["dim"])

    def _paint_tabs(self):
        """Красит полоску вкладок под текущую тему."""
        C = self.C
        for index, button in enumerate(getattr(self, "_tab_buttons", [])):
            if index == self._active_tab:
                button.configure(bg=C["panel"], fg=C["fg"], font=UI_BOLD)
            else:
                button.configure(bg=C["bg"], fg=C["dim"], font=UI_FONT)

    def _scrollable(self, parent, navigation=False):
        """Вкладка с колесом мыши: содержимое не обрезается на низких экранах."""
        C = self.C
        holder = tk.Frame(parent, bg=C["bg"])
        if navigation:
            self._sections = {}
            row = tk.Frame(holder, bg=C["bg"])
            row.pack(side="top", fill="x", padx=4, pady=6)
            self._painted.append((row, "bg"))
            self._section_var = tk.StringVar(value="Перейти к разделу…")
            self._fold_button = self._small_button(row, "Свернуть всё", self._toggle_sections,
                                                   width=128)
            self._fold_button.pack(side="right", padx=(6, 0))
            self._section_box = self._combo(row, self._section_var, (), width=10,
                                            on_select=self._jump_section)
        canvas = tk.Canvas(holder, bg=C["bg"], highlightthickness=0, bd=0)
        canvas._scrollable = True
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=C["bg"])
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas._content_window = window
        canvas._content_frame = inner
        self._painted += [(holder, "bg"), (canvas, "bg"), (inner, "bg")]

        def on_configure(_=None):
            width = canvas.winfo_width()
            if width != getattr(canvas, "_last_content_width", None):
                canvas._last_content_width = width
                canvas.itemconfigure(window, width=width)
            region = canvas.bbox(window)
            if region != getattr(canvas, "_last_region", None):
                canvas._last_region = region
                canvas.configure(scrollregion=region)

        inner.bind("<Configure>", on_configure)
        canvas.bind("<Configure>", on_configure)
        # Этот callback вызывается самим Tcl/Tk при любом изменении yview,
        # включая колесо мыши, клавиши и возможные будущие полосы прокрутки.
        # Перерисовка ставится в after_idle: геометрия Canvas к этому моменту
        # уже окончательная, поэтому фон не отстаёт и не уезжает с содержимым.
        def on_yview(*_args, c=canvas):
            if not getattr(c, "_programmatic_scroll", False):
                self._schedule_panel_repaint(c)
        canvas.configure(yscrollcommand=on_yview)

        # Любая прокрутка - колесом, полосой, клавишами - должна ставить
        # обои на место. Перехватываем сам yview: это общая точка для всех
        # способов, поэтому ни один из них не остаётся без перерисовки.
        plain_yview = canvas.yview

        def yview(*args):
            canvas._programmatic_scroll = bool(args)
            try:
                result = plain_yview(*args)
            finally:
                canvas._programmatic_scroll = False
            if args:
                self._repaint_now(canvas)
            return result

        canvas.yview = yview

        inner.holder = holder     # .master у inner - это canvas, храним отдельно
        return inner

    # ---------- разметка ----------

    def _build(self):
        C = self.C
        self._painted = []          # (виджет, ключ палитры) для перекраски
        self._rounded = []          # скруглённые карточки
        self._flat_cards = []       # карточки с прямыми углами
        self._style_widgets = {}    # ползунки вкладки «Стиль»
        self._color_buttons = {}    # образцы цветов
        self._entries = []          # поля ввода
        self._listboxes = []        # списки
        self._checks = []           # галочки с переносом текста

        self._surface = tk.Frame(self.root, bg=C["bg"], bd=0)
        self._surface.place(x=0, y=0, relwidth=1, relheight=1)
        self._painted.append((self._surface, "bg"))

        # ===== шапка =====
        header = tk.Frame(self._surface, bg=C["panel"])
        header.pack(fill="x", padx=EDGE, pady=(EDGE, 8))
        self._painted.append((header, "panel"))

        title = tk.Label(header, text="АРСЕНАЛ", bg=C["panel"], fg=C["fg"],
                         font=TITLE_FONT)
        title.pack(side="left", padx=(12, 0), pady=5)
        self._painted.append((title, ("panel", "fg")))
        self.title_label = title

        self.dot = tk.Canvas(header, width=11, height=11, bg=C["panel"],
                             highlightthickness=0)
        self.dot.pack(side="left", padx=(14, 6))
        self._dot_id = self.dot.create_oval(1, 1, 10, 10, fill=C["green"], outline="")
        self._painted.append((self.dot, "panel"))

        self.status_label = tk.Label(header, text="Слушаю", bg=C["panel"],
                                     fg=C["fg"], font=UI_BOLD)
        self.status_label.pack(side="left")
        self._painted.append((self.status_label, ("panel", "fg")))

        self.panel_btn = self._small_button(header, "Скрыть настройки", self._toggle_panel,
                                            width=170)
        self.panel_btn.pack(side="right", padx=(14, 6), pady=5)
        self.root.bind("<F2>", self._toggle_panel)

        self.tokens_label = tk.Label(header, text="", bg=C["panel"], fg=C["dim"],
                                     font=UI_FONT)
        self.tokens_label.pack(side="right")
        self.tokens_label.configure(cursor="hand2")
        self.tokens_label.bind("<Button-1>", lambda e: self._refresh_tokens_label(force=True))
        self._balance_pending = False
        self._balance_spent = None
        self._balance_amount = None
        self._painted.append((self.tokens_label, ("panel", "dim")))
        self.wave_var = tk.BooleanVar(value=bool(config.get("voice_wave")))
        self.wave = VoiceWave(header, C["panel"])
        self._painted.append((self.wave, "panel"))
        if self.wave_var.get():
            self.wave.pack(side="left", padx=(14, 4))

        # ===== тело =====
        body = tk.Frame(self._surface, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=EDGE)
        self._painted.append((body, "bg"))

        self._left = left = tk.Frame(body, bg=C["bg"])
        # pack делаем позже, после правой панели: иначе левая колонка
        # забирает место и боковые настройки обрезаются
        self._painted.append((left, "bg"))

        bar = tk.Frame(left, bg=C["panel"])
        bar.pack(fill="x", pady=(0, 6))
        self._painted.append((bar, "panel"))
        self.dialog_mode = True
        self._mode_buttons = {}
        for mode, caption in ((True, "Диалог"), (False, "Журнал")):
            button = self._small_button(bar, caption, lambda value=mode: self._switch_log(value),
                                        width=92, accent=mode)
            button.pack(side="left", padx=(4, 0), pady=3)
            self._mode_buttons[mode] = button
        self.copy_btn = self._small_button(bar, "Копировать ответ", self._copy_reply, width=160)
        self.copy_btn.pack(side="right", padx=4, pady=3)
        self._build_find(left, bar)
        self._log_wrap = log_wrap = tk.Frame(left, bg=C["border"])
        log_wrap.pack(fill="both", expand=True)
        self._painted.append((log_wrap, "border"))
        self.log_inner = tk.Frame(log_wrap, bg=C["log_bg"])
        self.log_inner.pack(fill="both", expand=True, padx=1, pady=1)

        self.text = LogView(self.log_inner, self, bg=C["log_bg"])
        # Полосу прокрутки НЕ показываем: на тёмной теме она выглядела белой
        # полосой поперёк журнала, а стандартную дорожку Tk не перекрасить
        # полностью. Сам виджет оставлен: через него журнал листается
        # колесом мыши и клавишами.
        scroll = tk.Scrollbar(self.log_inner, orient="vertical",
                              command=self.text.yview, width=1, bd=0,
                              highlightthickness=0, relief="flat",
                              bg=C["log_bg"], troughcolor=C["log_bg"],
                              activebackground=C["log_bg"],
                              elementborderwidth=0)
        self.text.configure(yscrollcommand=scroll.set)
        self.log_scroll = scroll
        self.text.pack(side="left", fill="both", expand=True)

        def log_wheel(event):
            step = -1 if getattr(event, "delta", 0) > 0 \
                or getattr(event, "num", 0) == 4 else 1
            self._glide_log(step)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.text.bind(seq, log_wheel)
        # Ползунка не видно, поэтому журнал листается и с клавиатуры.
        for seq, шаг in (("<Prior>", -1), ("<Next>", 1)):
            self.text.bind(seq, lambda _e, s=шаг: self._glide_log(s * 6))

        # строка ввода
        entry_wrap = tk.Frame(left, bg=C["border"])
        entry_wrap.pack(fill="x", pady=(12, 0))
        self._painted.append((entry_wrap, "border"))
        self.entry_border = entry_wrap
        self.entry_row = tk.Frame(entry_wrap, bg=C["field"])
        self.entry_row.pack(fill="x", padx=1, pady=1)
        self.command_var = tk.StringVar()
        self.entry = tk.Entry(self.entry_row, textvariable=self.command_var,
                              width=8, bd=0, highlightthickness=0)
        self.entry.pack(side="left", fill="x", expand=True, padx=(14, 4), ipady=8)
        # Отдельная метка поверх поля никогда не попадает в отправляемый текст.
        self.entry_hint = tk.Label(self.entry, text="Введите команду или вопрос…",
                                   bg=C["field"], fg=C["dim"], font=self._ui(),
                                   anchor="w", cursor="xterm", bd=0)
        self.entry_hint.bind("<Button-1>", lambda e: self.entry.focus_set())
        self.command_var.trace_add("write", self._update_input)
        self.entry.bind("<FocusIn>", self._update_input)
        self.entry.bind("<FocusOut>", self._update_input)
        self.entry.bind("<Escape>", self._escape_window)
        self.entry.bind("<Return>", self._send)
        self.entry.bind("<Up>", self._history_up)
        self.entry.bind("<Down>", self._history_down)
        # Ширина кнопки раньше была ровно 118 пикселей. При крупном шрифте
        # слово «Отправить» в них не влезало и рвалось на «Отправи/ть».
        # Считаем ширину по размеру шрифта.
        размер = int(te.get("ui_size", 9))
        ширина_кнопки = max(118, int(118 + (размер - 9) * 13))
        send = ShapeButton(self.entry_row, "Отправить", command=self._send,
                           accent=True, owner=self, width=ширина_кнопки)
        send.pack(side="right", padx=6, pady=6)
        self._buttons.append(send)

        # ===== правая панель с вкладками =====
        self.right = tk.Frame(body, bg=C["bg"], width=SIDE_W)
        self.right.pack_propagate(False)
        self.right.pack(side="right", fill="y", padx=(EDGE, 0))
        left.pack(side="left", fill="both", expand=True)
        self._painted.append((self.right, "bg"))
        # Панель ещё не нарисована, и перенос подписей сначала считается по
        # заявке. Как только у неё появилась настоящая ширина - пересчитываем.
        self.right.bind("<Configure>", self._on_right_resized, add="+")

        # Свои кнопки-вкладки вместо ttk.Notebook: у стандартного виджета
        # активная вкладка "подпрыгивает" и ломает ровный ряд.
        self.tab_bar = tk.Frame(self.right, bg=C["bg"])
        self.tab_bar.pack(fill="x", pady=(0, 1))
        self._painted.append((self.tab_bar, "bg"))

        self.tab_holder = tk.Frame(self.right, bg=C["border"])
        self.tab_holder.pack(fill="both", expand=True)
        self._painted.append((self.tab_holder, "border"))

        self.tab_main = self._scrollable(self.tab_holder, navigation=True)
        self.tab_view = self._scrollable(self.tab_holder)
        self.tab_words = self._scrollable(self.tab_holder)
        self.tab_style = self._scrollable(self.tab_holder)

        self.tab_names = self._scrollable(self.tab_holder)
        self._tabs = [
            ("Основное", self.tab_main),
            ("Вид", self.tab_view),
            ("Слова", self.tab_words),
            ("Стиль", self.tab_style),
            ("Ярлыки", self.tab_names),
        ]
        self._tab_buttons = []
        for index, (label, _frame) in enumerate(self._tabs):
            button = tk.Label(self.tab_bar, text=label, font=UI_FONT,
                              bg=C["bg"], fg=C["dim"], padx=3, pady=9,
                              cursor="hand2")
            button.pack(side="left", fill="x", expand=True)
            button.bind("<Button-1>", lambda e, i=index: self._select_tab(i))
            button.bind("<Enter>", lambda e, i=index: self._hover_tab(i, True))
            button.bind("<Leave>", lambda e, i=index: self._hover_tab(i, False))
            self._tab_buttons.append(button)
        self._active_tab = 0

        self._build_main_tab()
        self._section_box.configure(values=tuple(self._sections))
        self._build_names_tab()
        self.root.bind("<Control-l>", lambda e: self.entry.focus_set())
        for i in range(len(self._tabs)):
            self.root.bind(f"<Control-Key-{i+1}>", lambda e, tab=i: self._open_tab(tab))
        self._build_view_tab()
        self._build_words_tab()
        self._build_style_tab()
        self._install_panel_wheel()
        self._select_tab(0)
        try:
            self.root.update_idletasks()
            self._fit_labels()
            self._fit_buttons()
        except Exception:
            pass
        try:
            self.root.update_idletasks()
            self._apply_panel_ratio()
        except Exception:
            pass

        # ===== низ =====
        foot = tk.Frame(self._surface, bg=C["bg"])
        foot.pack(fill="x", padx=EDGE, pady=(10, 14))
        self._painted.append((foot, "bg"))
        hint = tk.Label(foot, bg=C["bg"], fg=C["dim"], font=UI_SMALL,
                        justify="left", anchor="w",
                        wraplength=900,
                        text="F11 — полный экран   ·   F2 — настройки   ·   Ctrl+L — ввод   ·   ↑ ↓ — история   ·   Вернуть окно — «открой консоль».")
        hint.pack(side="left", fill="x", expand=True)
        self.foot_hint = hint
        self._painted.append((hint, ("bg", "dim")))

        # сквозь эти рамки должен просвечивать фон окна
        self._glass = [body, left, self.right, self.tab_bar, foot]
        self._last_size = None
        self._resize_job = None
        self._тянут_окно = False
        # Отдельный тег только у корня — перемещения дочерних окон не попадают в Python.
        resize_tag = "ArsenalRootResize"
        self.root.bindtags((resize_tag,) + self.root.bindtags())
        self.root.bind_class(resize_tag, "<Configure>", self._on_resize)
        self.root.bind("<F11>", self._toggle_fullscreen)
        self.root.bind("<Escape>", self._escape_window)

    # ---------- вкладка «Основное» ----------

    def _build_names_tab(self):
        def field(parent, var):
            entry = tk.Entry(parent, textvariable=var, bd=0, width=12)
            entry.pack(fill="x", padx=PAD, pady=(0, GAP), ipady=5)
            self._entries.append(entry)
            return entry

        def choices(parent, height):
            box = tk.Listbox(parent, height=height, width=12, bd=0,
                             exportselection=False, activestyle="none")
            box.pack(fill="x", padx=PAD, pady=(0, GAP))
            self._listboxes.append(box)
            return box

        card = self._card(self.tab_names, "НОВЫЙ ЯРЛЫК")
        self._hint(card, "Найдите программу и выберите её в списке.")
        self.app_query = tk.StringVar()
        field(card, self.app_query)
        self.app_list = choices(card, 5)
        self._apps = ()
        self.app_query.trace_add("write", self._filter_apps)
        self.app_info = self._hint(card)

        # Свой ярлык на любой файл: бат, тхт, документ, картинка, папка.
        # Кнопки открывают обычный выбор файла Windows, путь можно и вписать.
        # Если что-то в этом блоке не получится (например, окно выбора файлов
        # запрещено политикой), вкладка всё равно должна открыться - поэтому
        # блок под защитой, а не роняет весь раздел.
        self.file_var = tk.StringVar()
        try:
            self._hint(card, "Или свой файл или папка: бат, тхт, документ, "
                             "картинка - что угодно. Путь можно вписать руками.")
            file_row = self._row(card, "", width=0)
            файл_поле = tk.Entry(file_row, textvariable=self.file_var, bd=0)
            файл_поле.pack(side="left", fill="x", expand=True, ipady=5)
            self._entries.append(файл_поле)
            self._small_button(file_row, "Файл…", self._pick_file,
                               width=78).pack(side="left", padx=(GAP, 0))
            self._small_button(file_row, "Папка…", self._pick_folder,
                               width=86).pack(side="left", padx=(GAP, 0))
            self.file_info = self._hint(card, "Кнопка «Сохранить ярлык» ниже "
                                              "запомнит и файл, и программу.")
        except Exception as сбой:
            print(f"[Ярлыки] Поле для файла не построилось: {сбой}")
            self.file_info = self._hint(card, "Ярлык на файл можно задать "
                                              "командой «запомни программу "
                                              "<путь> как <имя>».")

        self._hint(card, "Имя для команды «открой», например «черновик»")
        self.alias_var = tk.StringVar()
        field(card, self.alias_var).bind("<Return>", self._save_name)
        self._button(card, "Сохранить ярлык", self._save_name, accent=True)
        self.name_info = self._hint(card)
        card = self._card(self.tab_names, "МОИ ЯРЛЫКИ")
        self.name_list = choices(card, 4)
        self._button(card, "Удалить выбранный ярлык", self._remove_name)
        self.remove_info = self._hint(card, "Программа останется на компьютере.")

    def _refresh_apps(self):
        import indexer
        with indexer._db_lock:
            keys = set(indexer.apps_db)
        self._apps = sorted(keys.union(indexer.BUILTIN_APPS))
        self._filter_apps()

    def _filter_apps(self, *_):
        import indexer
        query = indexer.normalize(self.app_query.get()).replace(" ", "")
        hits = [key for key in self._apps if query in key.replace(" ", "")]
        self.app_list.delete(0, "end")
        if hits:
            self.app_list.insert("end", *hits)
            info = f"Найдено программ — {len(hits)}"
        else:
            info = "Нет совпадений. Скажите «обнови базу» и снова откройте вкладку."
        self.app_info.configure(text=info)

    @staticmethod
    def _короткая_цель(цель, предел=42):
        """Длинный путь в списке обрезаем с начала: видно конец, не начало."""
        цель = цель or ""
        if len(цель) <= предел:
            return цель
        return "…" + цель[-(предел - 1):]

    def _refresh_names(self):
        pairs = sorted(config.app_nicknames().items())
        self._name_keys = [key for key, _ in pairs]
        self.name_list.delete(0, "end")
        for key, ref in pairs:
            цель = self._короткая_цель(ref.partition(":")[2])
            self.name_list.insert("end", f"{key}  →  {цель}")

    def _pick_file(self):
        """Любой файл: .bat, .cmd, .txt, .docx, .pdf, картинка, .lnk."""
        path = filedialog.askopenfilename(
            title="Свой ярлык: выберите файл", parent=self.root,
            filetypes=[("Все файлы", "*.*"),
                       ("Запускаемые", "*.exe *.bat *.cmd *.com *.lnk"),
                       ("Тексты и документы", "*.txt *.md *.rtf *.docx *.pdf"),
                       ("Картинки", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"),
                       ("Музыка и видео", "*.mp3 *.wav *.flac *.mp4 *.mkv")])
        if not path:
            return
        self.file_var.set(path)
        self.file_info.configure(text="Выбран файл: " + os.path.basename(path))

    def _pick_folder(self):
        """Папка тоже годится: «открой проекты» откроет её в проводнике."""
        path = filedialog.askdirectory(title="Свой ярлык: выберите папку",
                                       parent=self.root)
        if not path:
            return
        self.file_var.set(path)
        self.file_info.configure(text="Выбрана папка: " + os.path.basename(path))

    def _save_name(self, event=None):
        import indexer
        key = indexer.normalize(self.alias_var.get())
        путь = self.file_var.get().strip() if hasattr(self, "file_var") else ""
        if путь:
            # Выбран или вписан файл - он и есть цель ярлыка.
            message = indexer.save_file_nickname(путь, key)
            self.name_info.configure(text=message)
            self._refresh_names()
            if message.startswith("Запомнил"):
                self.file_var.set("")
                self.file_info.configure(text="Ярлык сохранён. Можно добавить следующий.")
            return
        selection = self.app_list.curselection()
        if not selection:
            self.name_info.configure(text="Выберите программу из списка "
                                          "или укажите файл кнопкой «Файл…».")
            return
        target = self.app_list.get(selection[0])
        message = indexer.save_nickname(target, key)
        self.name_info.configure(text=message)
        self._refresh_names()

    def _remove_name(self):
        import indexer
        from tkinter import messagebox
        selection = self.name_list.curselection()
        if not selection:
            self.remove_info.configure(text="Выберите ярлык в списке.")
            return
        key = self._name_keys[selection[0]]
        if messagebox.askyesno("Ярлыки", f"Удалить ярлык «{key}»?", parent=self.root):
            result = indexer.nickname_request("забудь ярлык " + key)
            self.remove_info.configure(text=result)
            self.name_info.configure(text="")
            self._refresh_names()


    def _build_main_tab(self):
        parent = self.tab_main

        card = self._card(parent, "СЛОВО АКТИВАЦИИ")
        row = self._row(card, "", width=0)
        self.wake_var = tk.StringVar(value=config.get("wake_word"))
        self.wake_box = self._combo(row, self.wake_var, config.all_words(),
                                    readonly=False,
                                    on_select=lambda e: self._apply_wake())
        self.wake_box.bind("<Return>", lambda e: self._apply_wake())
        self._small_button(row, "OK", self._apply_wake, width=46).pack(
            side="right", padx=(GAP, 0))
        self.wake_hint = self._hint(card)

        card = self._card(parent, "ГОЛОС")
        row = self._row(card, "Диктор")
        # в списке показываем понятные подписи, а храним имя диктора
        self._voice_titles = VOICE_TITLES
        self._voice_by_title = {title: name
                                for name, title in VOICE_TITLES.items()}
        current = config.get("speaker")
        self.speaker_var = tk.StringVar(
            value=VOICE_TITLES.get(current, current))
        self._combo(row, self.speaker_var, list(self._voice_by_title),
                    width=30, on_select=self._apply_speaker)

        self._address_titles = {"Сэр": "sir", "Мэм": "maam", "Без обращения": "none"}
        address = config.get("address_style") or "sir"
        self.address_var = tk.StringVar(value=next((title for title, value in self._address_titles.items()
                                                    if value == address), "Сэр"))
        row = self._row(card, "Обращение")
        self._combo(row, self.address_var, list(self._address_titles),
                    width=18, on_select=self._apply_address)

        row = self._row(card, "Скорость")
        self.rate_var = tk.StringVar(value=config.get("rate"))
        self._combo(row, self.rate_var,
                    ["x-slow", "slow", "medium", "fast", "x-fast"],
                    width=10, on_select=self._apply_rate)

        row = self._row(card, "Тонко")
        self.speed_label = tk.Label(row, text="x1.00", bg=self.C["panel"],
                                    fg=self.C["fg"], font=self._mono())
        self.speed_label.pack(side="right")
        self._painted.append((self.speed_label, ("panel", "fg")))
        self.speed_scale = ttk.Scale(card, from_=0.85, to=1.30,
                                     command=self._on_speed)
        self.speed_scale.set(float(config.get("speed") or 1.0))
        self.speed_scale.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._no_wheel(self.speed_scale)
        self.speed_label.config(text=f"x{float(config.get('speed') or 1.0):.2f}")

        row = self._row(card, "Громкость")
        self.vol_label = tk.Label(row, text="100%", bg=self.C["panel"],
                                  fg=self.C["fg"], font=self._mono())
        self.vol_label.pack(side="right")
        self._painted.append((self.vol_label, ("panel", "fg")))
        self.vol_scale = ttk.Scale(card, from_=0.2, to=1.0,
                                   command=self._on_volume)
        self.vol_scale.set(float(config.get("volume") or 1.0))
        self.vol_scale.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._no_wheel(self.vol_scale)
        self.vol_label.config(text=f"{int(float(config.get('volume') or 1) * 100)}%")

        self._button(card, "Проверить голос", self._test_voice)
        # Честно показываем, работают ли эти голоса на самом деле:
        # все пять - голоса Silero, и без скачанной модели их нет.
        self.voice_status = self._hint(card, "проверяю голос...")
        self.voice_button = self._button(card, "Скачать голоса",
                                         self._download_voices)

        # --- распознавание речи: онлайн, офлайн, автоматически ---
        # Раньше распознаватель был один - Google, и без интернета Арсенал
        # глох совсем. Теперь человек выбирает сам, а режим «автоматически»
        # переключается без его участия: есть сеть - Google, нет - офлайн.
        card = self._card(parent, "РАСПОЗНАВАНИЕ РЕЧИ")
        row = self._row(card, "Слух")
        # Переключатель ручной: два пункта, автоматического режима нет.
        self._speech_by_title = {
            "Google (нужен интернет)": "google",
            "Офлайн (без интернета)": "offline",
        }
        сейчас = str(config.get("speech_engine") or "google")
        if сейчас == "auto":
            # значение из прошлой сборки: автоматику убрали, считаем Google
            сейчас = "google"
            try:
                config.set_value("speech_engine", "google")
            except Exception:
                pass
        self.speech_var = tk.StringVar(
            value=next((t for t, v in self._speech_by_title.items()
                        if v == сейчас), list(self._speech_by_title)[0]))
        self._combo(row, self.speech_var, list(self._speech_by_title),
                    width=34, on_select=self._apply_speech_engine)
        options = config.PAUSE_OPTIONS
        current = config.phrase_pause()
        self.pause_var = tk.StringVar(value=next(k for k, v in options.items() if v == current))
        self._combo(self._row(card, "Пауза"), self.pause_var, list(options), width=20,
                    on_select=lambda e: config.set_value("phrase_pause", options[self.pause_var.get()]))
        self._hint(card, "Если конец фразы обрезается, увеличьте паузу.")
        self.timing_var = tk.BooleanVar(value=bool(config.get("speech_timing")))
        self._check(card, "Показывать замеры речи в журнале", self.timing_var,
                    lambda: config.set_value("speech_timing", self.timing_var.get()))
        self.speech_status = self._hint(card, "проверяю распознаватель...")
        self.speech_button = self._button(
            card, "Подготовить офлайн-распознаватель",
            self._подготовить_офлайн)
        self._hint(card, "Без интернета офлайн-режим работает полностью для команд ПК. Погода и GigaChat требуют сети.")
        self._refresh_speech_status()

        card = self._card(parent, "МОЗГ")
        # Локальную нейросеть Qwen убрали целиком: она висела в памяти
        # отдельным сервером и грузила процессор и видеокарту постоянно, а
        # не только во время вопроса. Остался один облачный GigaChat - он
        # ничего не считает на этом компьютере.
        _в_консоль("[Настройки] Нейросеть: облачный GigaChat. Локальная Qwen "
                   "убрана, чтобы не грузить компьютер в фоне.")
        for key, value in (("ai_provider", "gigachat"), ("use_gigachat", True)):
            try:
                if config.get(key) != value:
                    config.set_value(key, value)
            except Exception:
                pass
        # Эти поля нужны остальному коду окна: они есть, но на экран не
        # выводятся (переключать больше нечего - нейросеть одна).
        self._ai_titles = {"GigaChat": "gigachat"}
        self.ai_var = tk.StringVar(value="GigaChat")
        self.local_model_titles = {"16 ГБ ОЗУ — Qwen3-8B (5,0 ГБ)": "16gb",
                                   "32 ГБ ОЗУ — Qwen3-14B (9,0 ГБ)": "32gb"}
        self.local_model_var = tk.StringVar(value=next(iter(self.local_model_titles)))
        self.thinking_var = tk.BooleanVar(value=False)
        # Пустые подписи-заглушки на экран не выводятся: раньше здесь висела
        # лишняя кнопка-заглушка, а она ничего не делает и только
        # занимает место в блоке «МОЗГ». Объекты оставлены для совместимости -
        # старые методы обращаются к ним через hasattr.
        self.local_model_test_status = None
        self.local_download_button = None
        self.local_model_hint = None
        self.verified_var = tk.BooleanVar(
            value=bool(config.get("verified_answers", True)))
        self._check(card, "Проверять ответы по источникам",
                    self.verified_var, self._apply_verified_answers)
        self.verified_hint = self._hint(card, "")
        self._refresh_verified_hint()
        self.brain_status = self._hint(card, "проверяю...")
        self._button(card, "Открыть файл ключа", self._open_ai_key)
        self._button(card, "Проверить связь с GigaChat", self._test_ai)
        self._button(card, "Обновить баланс токенов", lambda: self._refresh_tokens_label(force=True))
        self.balance_hint = self._hint(card, "")
        self._hint(card, "Для ответов через облачный GigaChat нужны ключ и интернет.")

        # --- выбор клиента Яндекс Музыки ---
        card = self._card(parent, "ВЫБОР ЯНДЕКС МУЗЫКИ")
        self._music_titles = {"Солнышко": "sun", "Стандарт": "standard"}
        try:
            import music as music_module
            текущий = music_module.chosen_app()
        except Exception:
            текущий = config.get("music_app") or "standard"
        self.music_var = tk.StringVar(value=текущий if текущий in ("sun", "standard")
                                      else "standard")
        self.music_choice_buttons = {}
        choices = tk.Frame(card, bg=self.C["panel"])
        choices.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._painted.append((choices, "panel"))
        # Ровные колонки: обе кнопки получают одинаковую ширину независимо
        # от длины подписи, иначе «Стандарт» сжимался вдвое.
        choices.columnconfigure(0, weight=1, uniform="music")
        choices.columnconfigure(1, weight=1, uniform="music")
        for index, (title, kind) in enumerate(self._music_titles.items()):
            # Обе кнопки одинаковые: выбор показывает галочка и цвет текста,
            # а не заливка акцентом - иначе кнопки выглядят разного размера.
            button = ShapeButton(
                choices,
                text=("✓ " if kind == self.music_var.get() else "") + title,
                command=lambda selected=kind: self._apply_music_app(selected),
                accent=False, owner=self)
            button.marked = (kind == self.music_var.get())
            button.grid(row=0, column=index, sticky="ew",
                        padx=(0 if index == 0 else GAP, GAP if index == 0 else 0),
                        pady=2)
            self._buttons.append(button)
            self.music_choice_buttons[kind] = button
        self._hint(card, "Выбор плеера сохраняется сразу.")
        self.music_hint = self._hint(card, "")
        self.music_status_labels = {
            kind: self._hint(card, f"{title}: проверяю...")
            for title, kind in self._music_titles.items()
        }
        self._button(card, "Обновить статус приложений",
                     lambda: self._refresh_music_hint(fresh=True))
        self._button(card, "Привязать открытую сейчас программу",
                     self._assign_music_app)
        self._button(card, "Проверить режим музыки", self._check_music)
        self._button(card, "Сохранить отчёт в файл", self._save_music_report)

        card = self._card(parent, "МИКРОФОН")
        # Пункта «Как в Windows» больше нет: он означал «следуй за системным
        # микрофоном», то есть Арсенал сам переключал вход, когда Windows
        # меняла устройство. Теперь вход всегда тот, что выбран здесь.
        self._mic_choices = {}
        self.mic_var = tk.StringVar(value="")
        row = self._row(card, "Вход")
        self.mic_box = self._combo(row, self.mic_var, list(self._mic_choices),
                                   width=18, on_select=self._apply_mic_choice)
        self.mic_status = self._hint(card, "")
        self._button(card, "Обновить список микрофонов", self._refresh_mic_list)
        self._button(card, "Проверить выбранный вход · 3 сек",
                     self._быстрая_проверка_входа)
        self._button(card, "Проверить, какой микрофон слышит",
                     self._check_mic_hearing)
        self.mic_hearing = self._hint(card, "")
        self._hint(card, "Если микрофон отключится, Арсенал дождётся его подключения.")
        self._refresh_mic_list()

        card = self._card(parent, "ПОИСК ПРОГРАММ")
        modes = {"Обычный": "normal", "Строгий": "strict"}
        current = "Строгий" if config.get("app_match_mode") == "strict" else "Обычный"
        self.match_var = tk.StringVar(value=current)
        self._combo(self._row(card, "Режим"), self.match_var, list(modes),
                    on_select=lambda e: config.set_value(
                        "app_match_mode", modes[self.match_var.get()]))
        self._hint(card, "Открывается похожая программа? Включите строгий режим.")

        card = self._card(parent, "ДЕЙСТВИЯ")
        self._button(card, "Свернуть в фон", self.hide)
        self._button(card, "Сохранить журнал…", self._export_log)
        self._button(card, "Очистить журнал…", self._clear)
        self._button(card, "Перезапустить Арсенал", self._restart_app)

        self._refresh_music_hint()
        # При запуске сразу приводим «Стандарт» в порядок: убираем мусор
        # из настроек и запоминаем идентификатор магазинного приложения.
        # Делаем это после отрисовки окна, чтобы запуск не задерживался.
        try:
            self.root.after(200, self._print_version)
        except Exception:
            pass
        try:
            self.root.after(600, self._prepare_music)
        except Exception:
            pass
        # Прогрев локальной модели убран вместе с самой моделью: раньше при
        # каждом запуске Арсенал в фоне поднимал llama-server с Qwen, и
        # компьютер грузился, даже когда помощнику ничего не говорили.
        # Теперь в простое не работает ничего - ни сервера, ни счёта на GPU.

        self._refresh_wake_hint()

    # ---------- вкладка «Вид» ----------

    def _build_view_tab(self):
        parent = self.tab_view

        # цвета, шрифты и форма переехали на вкладку «Стиль»,
        # чтобы одна и та же настройка не жила в двух местах
        card = self._card(parent, "ОФОРМЛЕНИЕ")
        self._hint(card, "Тема, цвета, шрифты, форма и фон окна - "
                         "на вкладке «Стиль».")
        self._button(card, "Перейти к настройкам стиля",
                     lambda: self._select_tab(3))

        card = self._card(parent, "ОКНО")
        self._check(card, "Зафиксировать размер окна", self.lock_var, self._set_size_lock)
        self._check(card, "Показывать звуковую волну", self.wave_var, self._toggle_wave)
        self.full_button = self._button(card, "На весь экран  ·  F11", self._toggle_fullscreen)
        self._button(card, "Вернуть исходный размер и положение",
                     lambda: self._restore_window(reset=True))
        row = self._row(card, "Прозрачн.")
        self.opacity_label = tk.Label(row, text="100%", bg=self.C["panel"],
                                      fg=self.C["fg"], font=self._mono())
        self.opacity_label.pack(side="right")
        self._painted.append((self.opacity_label, ("panel", "fg")))
        self.opacity_scale = ttk.Scale(card, from_=0.6, to=1.0,
                                       command=self._on_opacity)
        self.opacity_scale.set(float(config.get("opacity") or 1.0))
        self.opacity_scale.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._no_wheel(self.opacity_scale)

        self.top_var = tk.BooleanVar(value=bool(config.get("always_on_top")))
        self._check(card, "Поверх других окон", self.top_var,
                    self._apply_top)
        self.time_var = tk.BooleanVar(value=bool(config.get("show_time")))
        self._check(card, "Показывать время", self.time_var,
                    lambda: config.set_value(
                        "show_time", bool(self.time_var.get())))
        self.start_var = tk.BooleanVar(value=bool(config.get("show_window_on_start")))
        self._check(card, "Открывать при запуске", self.start_var,
                    lambda: config.set_value(
                        "show_window_on_start", bool(self.start_var.get())))

        card = self._card(parent, "ЗАПУСК С WINDOWS")
        self.auto_var = tk.BooleanVar(value=self._autostart_on())
        self._check(card, "Включать вместе с компьютером", self.auto_var,
                    self._apply_autostart)
        self._button(card, "Создать ярлык на рабочем столе",
                     self._make_shortcut)

    # ---------- вкладка «Слова» ----------

    def _build_words_tab(self):
        parent = self.tab_words

        card = self._card(parent, "СВОЁ СЛОВО АКТИВАЦИИ")
        row = self._row(card, "", width=0)
        self.new_word = tk.Entry(row, bd=0, highlightthickness=1)
        self.new_word.pack(side="left", fill="x", expand=True, ipady=5)
        self.new_word.bind("<Return>", lambda e: self._add_word())
        self._entries.append(self.new_word)
        self._small_button(row, "+", self._add_word, width=40).pack(
            side="right", padx=(GAP, 0))
        self._hint(card, "Например: «сократ». Варианты произношения "
                         "подберутся автоматически.")

        card = self._card(parent, "ВАРИАНТЫ ТЕКУЩЕГО СЛОВА")
        self.var_list = tk.Listbox(card, height=8, bd=0, highlightthickness=1,
                                   activestyle="none", font=self._mono())
        self.var_list.pack(fill="both", expand=True, padx=PAD, pady=(0, GAP))
        self._listboxes.append(self.var_list)
        row = self._row(card, "", width=0)
        self.new_variant = tk.Entry(row, bd=0, highlightthickness=1)
        self.new_variant.pack(side="left", fill="x", expand=True, ipady=5)
        self.new_variant.bind("<Return>", lambda e: self._add_variant())
        self._entries.append(self.new_variant)
        self._small_button(row, "+", self._add_variant, width=40).pack(
            side="right", padx=(GAP, 0))
        self._button(card, "Удалить вариант", self._del_variant)
        self._button(card, "Удалить слово целиком", self._del_word)
        self.words_hint = self._hint(card)

        self._refresh_words()

    # ---------- вкладка «Стиль» ----------

    def _build_style_tab(self):
        parent = self.tab_style
        C = self.C

        # --- готовые темы ---
        card = self._card(parent, "ГОТОВАЯ ТЕМА")
        row = self._row(card, "", width=0)
        self._preset_names = te.all_presets()
        self._preset_by_title = {v: k for k, v in self._preset_names.items()}
        current = self._preset_names.get(te.get("preset", "night"), "Ночная")
        self.preset_var = tk.StringVar(value=current)
        self.preset_box = self._combo(row, self.preset_var,
                                      sorted(self._preset_by_title), width=18,
                                      on_select=self._apply_preset)
        self._button(card, "Сохранить как свою тему", self._save_preset)
        self._button(card, "Удалить свою тему", self._delete_preset)

        # --- фон окна ---
        card = self._card(parent, "ФОН ОКНА")
        row = self._row(card, "Тип")
        self.bgmode_var = tk.StringVar(
            value=te.BG_MODES.get(te.get("bg_mode", "color"), "Цвет"))
        self._combo(row, self.bgmode_var, list(te.BG_MODES.values()),
                    width=12, on_select=self._apply_bg_mode)

        self._button(card, "Выбрать файл...", self._pick_background)
        self.bg_hint = self._hint(card)

        row = self._row(card, "Вписать")
        self.bgfit_var = tk.StringVar(
            value=te.FIT_MODES.get(te.get("bg_fit", "fill"), "Заполнить"))
        self._combo(row, self.bgfit_var, list(te.FIT_MODES.values()),
                    width=12,
                    on_select=lambda e: self._apply_token_choice(
                        "bg_fit", te.FIT_MODES, self.bgfit_var.get()))

        self._slider(card, "Размытие", "bg_blur", 0, 20)
        self._slider(card, "Затемнение", "bg_dim", 0, 85, suffix="%")
        self._slider(card, "Кадров/с", "bg_fps", 5, 30)

        # --- прозрачность (работает только поверх картинки/GIF/видео) ---
        card = self._card(parent, "ПРОЗРАЧНОСТЬ")
        for label, key, low, high in te.ALPHA_FIELDS:
            self._slider(card, label, key, low, high, suffix="%")
        self.alpha_hint = self._hint(
            card, "0% - насквозь видно фон, 100% - сплошной цвет.")

        # --- цвета ---
        card = self._card(parent, "ЦВЕТА")
        self._color_buttons = {}
        grid = tk.Frame(card, bg=C["panel"])
        grid.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._painted.append((grid, "panel"))
        for index, (label, key) in enumerate(te.COLOR_FIELDS):
            line = tk.Frame(grid, bg=C["panel"])
            line.pack(fill="x", pady=1)
            self._painted.append((line, "panel"))
            swatch = tk.Canvas(line, width=22, height=16, bd=0,
                               highlightthickness=1, cursor="hand2")
            swatch.pack(side="left", padx=(0, GAP))
            swatch.bind("<Button-1>", lambda e, k=key: self._pick_color(k))
            name = tk.Label(line, text=label, bg=C["panel"], fg=C["dim"],
                            font=self._ui(), anchor="w", cursor="hand2")
            name.pack(side="left", fill="x", expand=True)
            name.bind("<Button-1>", lambda e, k=key: self._pick_color(k))
            self._painted.append((name, ("panel", "dim")))
            self._color_buttons[key] = swatch

        # --- форма ---
        card = self._card(parent, "ФОРМА")
        row = self._row(card, "Кнопки")
        self.btnstyle_var = tk.StringVar(
            value=te.BUTTON_STYLES.get(te.get("button_style", "flat"),
                                       "Плоские"))
        self._combo(row, self.btnstyle_var, list(te.BUTTON_STYLES.values()),
                    width=14,
                    on_select=lambda e: self._apply_token_choice(
                        "button_style", te.BUTTON_STYLES,
                        self.btnstyle_var.get()))
        for label, key, low, high in te.SHAPE_FIELDS:
            self._slider(card, label, key, low, high)

        # --- шрифты ---
        card = self._card(parent, "ШРИФТЫ")
        row = self._row(card, "Интерфейс")
        self.uifont_var = tk.StringVar(value=te.get("ui_font", "Segoe UI"))
        self._combo(row, self.uifont_var, te.FONT_CHOICES, width=14,
                    on_select=lambda e: self._set_token(
                        "ui_font", self.uifont_var.get()))
        row = self._row(card, "Журнал")
        self.monofont_var = tk.StringVar(value=te.get("mono_font", "Consolas"))
        self._combo(row, self.monofont_var, te.MONO_CHOICES, width=14,
                    on_select=lambda e: self._set_token(
                        "mono_font", self.monofont_var.get()))
        self._slider(card, "Размер текста", "ui_size", 8, 14)
        self._slider(card, "Размер в логе", "font_size", 8, 18)

        # --- отступы ---
        card = self._card(parent, "ОТСТУПЫ")
        for label, key, low, high in te.SPACING_FIELDS:
            self._slider(card, label, key, low, high)

        card = self._card(parent, "СБРОС")
        self._button(card, "Вернуть стандартный вид", self._reset_style)
        self._hint(card, f"Оформление, сборка {te.VERSION}. "
                         f"Если настройки не действуют - значит, "
                         f"скопированы не все файлы.")

        self._refresh_style_tab()

    # ---------- вспомогательное для вкладки «Стиль» ----------

    def _slider(self, card, label, key, low, high, suffix=""):
        """Ползунок, привязанный к свойству стиля."""
        C = self.C
        # подпись без фиксированной ширины: при крупном шрифте текст
        # иначе обрезается на середине слова
        row = self._row(card, "", width=0)
        name = tk.Label(row, text=label, bg=C["panel"], fg=C["dim"],
                        font=self._ui(), anchor="w")
        name.pack(side="left")
        self._painted.append((name, ("panel", "dim")))
        value = int(te.get(key, low))
        readout = tk.Label(row, text=f"{value}{suffix}", bg=C["panel"],
                           fg=C["fg"], font=self._mono(), width=5, anchor="e")
        readout.pack(side="right")
        self._painted.append((readout, ("panel", "fg")))
        scale = ttk.Scale(card, from_=low, to=high)
        scale.set(value)
        scale.pack(fill="x", padx=PAD, pady=(0, GAP))
        self._no_wheel(scale)
        scale.configure(command=lambda v, k=key, r=readout, sfx=suffix:
                        self._on_slider(k, v, r, sfx))
        self._style_widgets[key] = (scale, readout, suffix)
        return scale

    # Эти свойства не меняют раскладку окна - их можно применять сразу,
    # на каждое движение ползунка. Остальные требуют пересборки, поэтому
    # применяются с короткой паузой, чтобы окно не дёргалось.
    LIGHT_KEYS = {"panel_alpha", "side_alpha", "log_alpha",
                  "bg_blur", "bg_dim", "bg_fps"}

    def _on_slider(self, key, value, readout, suffix):
        value = int(round(float(value)))
        if value == getattr(self, "_slider_last", {}).get(key):
            return
        self._slider_last[key] = value
        readout.config(text=f"{value}{suffix}")

        if key in self.LIGHT_KEYS:
            # применяем мгновенно: перерисовываем только фон и подложки
            te.set_token(key, value, notify=False)
            self._smooth(key, self._refresh_background)
        else:
            self._smooth(f"style_{key}",
                         lambda k=key, v=value: self._set_token(k, v))

    def _smooth(self, key, action, delay=16):
        """
        Склеивает частые события в одно: пока ползунок движется, работа
        выполняется не чаще одного раза за кадр - плавно и без рывков.
        """
        attr = f"_smooth_{key}"
        old = getattr(self, attr, None)
        if old:
            try:
                self.root.after_cancel(old)
            except Exception:
                pass

        def run():
            setattr(self, attr, None)
            try:
                action()
            except Exception as exc:
                print(f"[Стиль] {exc}")

        setattr(self, attr, self.root.after(delay, run))

    def _refresh_background(self):
        """
        Быстрое обновление: только перерисовка кадра и подложек.
        Файл фона НЕ перечитывается - иначе каждое движение ползунка
        лезет на диск и настройка «прыгает» рывками.
        """
        if self._bg_label is None:
            self._setup_background()
            return
        self._bg.reset_cache(resize_too=self._fit_changed())
        self._draw_background()

    def _set_token(self, key, value):
        if te.set_token(key, value):
            self.apply_theme()

    def _apply_token_choice(self, key, mapping, title):
        for code, label in mapping.items():
            if label == title:
                self._set_token(key, code)
                return

    def _pick_color(self, key):
        try:
            _rgb, value = colorchooser.askcolor(
                color=te.get(key, "#000000"),
                title="Выберите цвет", parent=self.root)
        except Exception:
            value = None
        if value:
            self._set_token(key, value)

    def _apply_preset(self, _=None):
        key = self._preset_by_title.get(self.preset_var.get())
        if key and te.apply_preset(key):
            print(f"[Стиль] Тема: {self.preset_var.get()}")
            self.apply_theme()

    def _save_preset(self):
        window = tk.Toplevel(self.root)
        window.title("Своя тема")
        window.configure(bg=self.C["bg"])
        window.geometry("320x130")
        window.resizable(False, False)
        window.transient(self.root)
        tk.Label(window, text="Название темы:", bg=self.C["bg"],
                 fg=self.C["fg"], font=self._ui()).pack(pady=(16, 6))
        entry = tk.Entry(window, bg=self.C["field"], fg=self.C["fg"],
                         insertbackground=self.C["accent"], bd=0,
                         highlightthickness=1,
                         highlightbackground=self.C["border"],
                         font=self._mono())
        entry.pack(fill="x", padx=20, ipady=6)
        entry.focus_set()

        def confirm(_=None):
            ok, message = te.save_preset(entry.get())
            print(f"[Стиль] {message}")
            if ok:
                self._reload_presets()
                window.destroy()

        entry.bind("<Return>", confirm)
        ShapeButton(window, "Сохранить", command=confirm, accent=True,
                    owner=self).pack(pady=12, padx=20, fill="x")

    def _delete_preset(self):
        key = self._preset_by_title.get(self.preset_var.get())
        ok, message = te.delete_preset(key)
        print(f"[Стиль] {message}")
        if ok:
            self._reload_presets()

    def _reload_presets(self):
        self._preset_names = te.all_presets()
        self._preset_by_title = {v: k for k, v in self._preset_names.items()}
        self.preset_box.configure(values=sorted(self._preset_by_title))

    def _apply_bg_mode(self, _=None):
        mapping = {label: code for code, label in te.BG_MODES.items()}
        mode = mapping.get(self.bgmode_var.get(), "color")
        if mode != "color" and not te.get("bg_path"):
            self._pick_background(mode)
            return
        self._set_token("bg_mode", mode)
        self._refresh_style_tab()

    def _pick_background(self, mode=None):
        types = [("Все поддерживаемые",
                  "*.png *.jpg *.jpeg *.bmp *.webp *.gif *.mp4 *.avi *.mkv "
                  "*.mov *.webm"),
                 ("Картинки", "*.png *.jpg *.jpeg *.bmp *.webp"),
                 ("Анимация", "*.gif"),
                 ("Видео", "*.mp4 *.avi *.mkv *.mov *.webm"),
                 ("Все файлы", "*.*")]
        try:
            path = filedialog.askopenfilename(title="Фон окна",
                                              filetypes=types,
                                              parent=self.root)
        except Exception:
            path = ""
        if not path:
            return
        detected = mode or te.detect_mode(path)
        caps = te.capabilities()
        if detected == "video" and not caps["video"]:
            print("[Стиль] Для видео нужна библиотека: pip install opencv-python")
            return
        if not caps["pillow"]:
            print("[Стиль] Для фонов нужна библиотека: pip install pillow")
            return
        te.update({"bg_path": path, "bg_mode": detected})
        self.bgmode_var.set(te.BG_MODES.get(detected, "Картинка"))
        print(f"[Стиль] Фон: {os.path.basename(path)}")
        self.apply_theme()
        self._refresh_style_tab()

    def _reset_style(self):
        te.reset()
        self.apply_theme()
        self._refresh_style_tab()
        print("[Стиль] Возвращён стандартный вид.")

    def _refresh_style_tab(self):
        """Обновляет образцы цветов, подписи и положение ползунков."""
        C = self.C
        for key, swatch in getattr(self, "_color_buttons", {}).items():
            try:
                swatch.configure(bg=te.get(key, "#000000"),
                                 highlightbackground=C["border"])
            except Exception:
                pass
        for key, (scale, readout, suffix) in getattr(
                self, "_style_widgets", {}).items():
            try:
                value = int(te.get(key, 0))
                scale.set(value)
                readout.config(text=f"{value}{suffix}")
            except Exception:
                pass
        # выпадающие списки: тема могла поменять стиль кнопок, шрифты и фон
        for var_name, key, mapping in (
                ("btnstyle_var", "button_style", te.BUTTON_STYLES),
                ("bgmode_var", "bg_mode", te.BG_MODES),
                ("bgfit_var", "bg_fit", te.FIT_MODES)):
            widget = getattr(self, var_name, None)
            if widget is not None:
                try:
                    widget.set(mapping.get(te.get(key), ""))
                except Exception:
                    pass
        for var_name, key in (("uifont_var", "ui_font"),
                              ("monofont_var", "mono_font")):
            widget = getattr(self, var_name, None)
            if widget is not None:
                try:
                    widget.set(te.get(key, ""))
                except Exception:
                    pass

        try:
            mode = te.get("bg_mode", "color")
            path = te.get("bg_path", "")
            caps = te.capabilities()
            if mode == "color":
                text = "Сплошной цвет фона."
            elif path:
                text = f"Файл: {os.path.basename(path)}"
                if self._bg.error:
                    text += f"\nОшибка: {self._bg.error}"
            else:
                text = "Файл не выбран."
            if not caps["pillow"]:
                text += "\nДля картинок: pip install pillow"
            elif not caps["opencv"]:
                text += "\nДля видео: pip install opencv-python"
            self.bg_hint.config(text=text)
        except Exception:
            pass

    # ---------- обработчики: основное ----------

    # ---------- Яндекс Музыка: выбор программы ----------

    def _apply_music_app(self, kind=None):
        """Сохраняет выбранный клиент одним нажатием."""
        if kind is None:
            value = self.music_var.get()
            kind = self._music_titles.get(value, value)
        if kind not in ("sun", "standard"):
            kind = "standard"
        self.music_var.set(kind)
        for option, button in getattr(self, "music_choice_buttons", {}).items():
            title = "Солнышко" if option == "sun" else "Стандарт"
            selected = option == kind
            button.accent = selected
            button.configure_text(("✓ " if selected else "") + title)
        try:
            import music
            music.set_app(kind)
            title = music.APP_TITLES[kind]
        except Exception:
            config.set_value("music_app", kind)
            title = "Солнышко" if kind == "sun" else "Стандарт"
        print(f"[Настройки] Музыка: выбран клиент «{title}».")
        self._refresh_music_hint()

    def _refresh_music_hint(self, fresh=False):
        """
        Кратко показывает статус двух клиентов и активный выбор.

        fresh=True - проверить компьютер заново (кнопка «Обновить статус»),
        иначе берётся свежий ответ из короткого кэша music.py: окно
        обновляет статус после каждого нажатия, а обход процессов и окон
        не бесплатный.
        """
        try:
            import music
            выбран = music.chosen_app()
            if fresh:
                music.forget_detect_cache()
            apps = music.detect_apps(use_cache=not fresh)
            title = music.APP_TITLES.get(выбран, "Стандарт")
            self.music_var.set(выбран)
            self.music_hint.config(text=f"Для команд выбран клиент: {title}.")
            for kind, label in getattr(self, "music_status_labels", {}).items():
                found = [app for app in apps if app.get("kind") == kind]
                if found:
                    names = ", ".join(os.path.basename(
                        app.get("exe") or app.get("name") or "Яндекс Музыка")
                        for app in found[:2])
                    text = f"Запущено: {names}"
                    if kind == выбран:
                        text = "✓ Выбран · " + text
                else:
                    text = "Не запущено"
                    if any(not app.get("kind") for app in apps):
                        text += " · есть нераспознанное окно; можно привязать активное"
                label.config(text=f"{music.APP_TITLES[kind]}: {text}")
            self._apply_music_choice_appearance(выбран)
            # Если запущен другой клиент - честно предупреждаем: команды
            # уйдут только выбранному, и они пропадут.
            чужие = [app for app in apps if app.get("kind") and app.get("kind") != выбран]
            if чужие and not any(app.get("kind") == выбран for app in apps):
                имя = music.APP_TITLES.get(чужие[0]["kind"], "другой клиент")
                self.music_hint.config(
                    text=f"Сейчас запущен «{имя}», а выбран «{title}». "
                         f"Команды уйдут только выбранному клиенту - "
                         f"переключите выбор или запустите его.")
        except Exception as exc:
            try:
                self.music_hint.config(text=f"Не удалось проверить приложения: {exc}")
            except Exception:
                pass

    def _apply_music_choice_appearance(self, selected):
        """Обновляет отметку на двух одинаковых кнопках клиента."""
        for kind, button in getattr(self, "music_choice_buttons", {}).items():
            title = "Солнышко" if kind == "sun" else "Стандарт"
            active = kind == selected
            button.accent = False        # заливка акцентом делала кнопку шире
            button.marked = active
            button.configure_text(("✓ " if active else "") + title)

    def _assign_music_app(self):
        """
        Закрепляет открытую сейчас Яндекс Музыку за выбранным названием.
        Выручает, когда доработанный клиент стоит поверх обычного
        приложения и по пути их не различить.
        """
        value = self.music_var.get()
        kind = self._music_titles.get(value, value)
        if kind not in ("sun", "standard"):
            kind = "standard"
        try:
            import music
            ok, сообщение = music.assign_running(kind)
            print(f"[Настройки] Музыка: {сообщение}")
        except Exception as exc:
            print(f"[Настройки] Музыка: {exc}")
        self._refresh_music_hint()

    def _full_qwen_check(self):
        """
        Проверка локальной Qwen больше не нужна: модели нет.

        Кнопку убрали из окна. Если старая сборка всё же вызовет метод,
        человек увидит понятную строку в журнале, а не ошибку.
        """
        print("[Мозг] Локальная Qwen из Арсенала убрана: отвечает облачный "
              "GigaChat. Проверять нечего.")
        # Заглушки на экране больше нет - писать в неё некуда.

    def _warm_up_local_ai(self):
        """
        Ничего не делает: локальной модели в Арсенале больше нет.

        Раньше здесь в фоне поднимался llama-server с Qwen3-8B и оставался
        в памяти навсегда - отсюда постоянная нагрузка на процессор и
        видеокарту. По решению пользователя остался только облачный
        GigaChat, поэтому прогревать нечего. Метод оставлен, чтобы старые
        сборки и проверки не падали.
        """
        return False

    # Версия окна управления: печатается в журнал при запуске. По ней сразу
    # видно, заменился ли файл console_ui.py - самая частая беда при
    # копировании (Windows не заменяет файл, если Арсенал запущен).
    ВЕРСИЯ = "2026-08-25-net-41"

    def _print_version(self):
        """
        Пишет в журнал ТОЛЬКО версию окна управления.

        По ней сразу видно, заменился ли файл console_ui.py: это самая
        частая беда при копировании (Windows не заменяет файл, если
        Арсенал запущен). Остальные служебные строки при запуске убраны
        из журнала: в окне должно быть три строки, а не десять.
        """
        print(f"[Арсенал] Сборка окна управления: {self.ВЕРСИЯ}")
        # Проверок видеокарты, драйвера и движка здесь больше нет: локальную
        # нейросеть убрали, считать на этом компьютере нечего. Сообщение о
        # GigaChat тоже не печатаем - про облако и так написано в карточке
        # «МОЗГ», а в журнале оно только мешало при запуске.

    def _prepare_music(self):
        """Тихо готовит настройки музыки при запуске Арсенала."""
        try:
            import music
            # Версия видна в журнале: сразу понятно, обновился ли файл.
            # Версию пишем только в консоль разработчика, в журнал окна -
            # нет: при запуске в окне должно быть три строки.
            _в_консоль(f"[Музыка] Сборка music.py: {getattr(music, 'ВЕРСИЯ', '?')}")
            if not hasattr(music, "close"):
                print("[Музыка] ВНИМАНИЕ: music.py устарел - в нём нет "
                      "закрытия музыки. Скопируйте music.py из архива "
                      "с заменой и перезапустите Арсенал.")
            for строка in music.обеспечить_стандарт():
                print(f"[Музыка] {строка}")
        except Exception as exc:
            print(f"[Музыка] {exc}")
        self._refresh_music_hint(fresh=True)

    def _check_music(self):
        """
        Показывает в журнале, что именно видит Windows: путь, версия
        (обычная или из магазина), идентификатор приложения, запущена
        ли программа и не висит ли она на заставке.

        Нужно, чтобы не гадать, почему «Стандарт» не открывается.
        """
        try:
            import music
            отчёт = music.check_report()
        except Exception as exc:
            отчёт = f"Не удалось проверить музыку: {exc}"
        print("[Проверка] Музыка:")
        for строка in str(отчёт).splitlines():
            print("    " + строка)
        self._refresh_music_hint(fresh=True)

    def _save_music_report(self):
        """
        Сохраняет отчёт о музыке в MUSIC_REPORT.txt рядом с Арсеналом.

        Нужно, чтобы не возиться с bat-файлами: нажали кнопку - получили
        готовый файл, который можно просто переслать.
        """
        try:
            import music
            файл = music.записать_отчёт()
        except Exception as exc:
            файл = ""
            print(f"[Проверка] Не удалось собрать отчёт: {exc}")
        if файл:
            print(f"[Проверка] Файл готов: {файл}")
            print("[Проверка] Пришлите его разработчику - по нему видно, "
                  "какой идентификатор приложения нужен.")
            try:
                # сразу открываем папку с файлом, чтобы его было легко найти
                import os
                os.startfile(os.path.dirname(файл))
            except Exception:
                pass

    def _apply_wake(self):
        ok, message = config.set_wake_word(self.wake_var.get())
        print(f"[Настройки] {message}")
        if not ok:
            self.wake_var.set(config.get("wake_word"))
        self._refresh_wake_hint()
        self._refresh_words()

    def _refresh_wake_hint(self):
        word = config.get("wake_word")
        total = len(config.wake_variants())
        if word in config.KNOWN_WAKE_VARIANTS:
            mark = "точная настройка"
        elif word in config.custom_words():
            mark = "своё слово"
        else:
            mark = "автоварианты"
        self.wake_hint.config(text=f"Скажите: «{word}, открой браузер»\n"
                                   f"{total} вариантов произношения ({mark})")
        self.wake_box.configure(values=config.all_words())

    def _apply_speaker(self, _=None):
        title = self.speaker_var.get()
        name = self._voice_by_title.get(title, title)
        config.set_value("speaker", name)
        print(f"[Настройки] Голос: {title}")
        # Сразу даём послушать выбранного диктора - так видно,
        # что голос действительно сменился, а не только в настройках.
        короткое = title.split(" - ")[0]
        threading.Thread(
            target=self._speak_async,
            args=(f"{короткое} на связи, сэр.",), daemon=True).start()
        self._refresh_voice_status()

    def _apply_address(self, _=None):
        value = self._address_titles.get(self.address_var.get(), "sir")
        config.set_value("address_style", value)
        print(f"[Настройки] Обращение: {self.address_var.get()}")

    def _apply_rate(self, _=None):
        config.set_value("rate", self.rate_var.get())
        print(f"[Настройки] Скорость речи: {self.rate_var.get()}")

    def _on_speed(self, value):
        value = round(float(value), 2)
        self.speed_label.config(text=f"x{value:.2f}")
        self._debounce("speed", value)

    def _on_volume(self, value):
        value = round(float(value), 2)
        self.vol_label.config(text=f"{int(value * 100)}%")
        self._debounce("volume", value)

    def _debounce(self, key, value, after=None):
        attr = f"_timer_{key}"
        old = getattr(self, attr, None)
        if old:
            try:
                self.root.after_cancel(old)
            except Exception:
                pass

        def commit():
            config.set_value(key, value)
            if after:
                after()

        setattr(self, attr, self.root.after(300, commit))

    def _apply_local_thinking(self):
        """Рассуждений модели больше нет: локальную Qwen убрали."""
        print("[Мозг] Локальная Qwen убрана - рассуждения не настраиваются.")
    def _apply_verified_answers(self):
        enabled = bool(self.verified_var.get()) if hasattr(self, "verified_var") else True
        config.set_value("verified_answers", enabled)
        self._refresh_verified_hint()
        if enabled:
            print("[Мозг] Проверка ответов по источникам включена.")
        else:
            print("[Мозг] Проверка по источникам выключена; ответы модели могут быть неточными.")

    def _refresh_verified_hint(self):
        if not hasattr(self, "verified_hint"):
            return
        if self.verified_var.get():
            text = "Сначала ищу подтверждение в источниках; если его нет, отвечаю выбранной нейросетью."
        else:
            text = "Проверка выключена: выбранная нейросеть отвечает напрямую; возможны ошибки."
        self.verified_hint.configure(text=text)

    def _local_model_hint_text(self):
        """Подсказка про локальную модель: её больше нет."""
        return "Локальная модель не используется: компьютер не нагружается."
    def _local_download_label(self):
        """Подпись кнопки установки: качать больше нечего."""
        return "Локальная модель не используется"
    def _apply_local_model_tier(self, _event=None):
        """Профилей локальной модели больше нет."""
        print("[Мозг] Локальная Qwen убрана: профиль модели не переключается.")
    def _apply_ai_provider(self, _event=None):
        """Нейросеть одна: облачный GigaChat. Переключать нечего."""
        self._ai_result = None
        config.set_value("ai_provider", "gigachat")
        config.set_value("use_gigachat", True)
        print("[Настройки] Нейросеть: облачный GigaChat.")
        self._refresh_brain_status()

    def _open_text_config(self, filename):
        import subprocess
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
        try:
            if not os.path.exists(path):
                with open(path, "x", encoding="utf-8"):
                    pass
            if os.name != "nt":
                raise RuntimeError("Кнопка открытия файла рассчитана на Windows")
            subprocess.Popen(["notepad.exe", path])
            print(f"[Настройки] Открыт файл {filename}. Сохраните его в Блокноте.")
        except Exception as exc:
            print(f"[Настройки] Не удалось открыть {filename}: {exc}")

    def _open_ai_key(self):
        self._ai_result = None
        provider = config.get("ai_provider") or "gigachat"
        if provider == "local":
            print("[Мозг] Локальной нейросети ключ не нужен.")
            return
        self._open_text_config("gigachat_key.txt")

    def _install_local_ai(self):
        """
        Установка локальной модели убрана: качать больше нечего.

        Раньше эта кнопка тянула 5 ГБ модели и 22 МБ движка. Теперь
        локальной нейросети нет, поэтому метод только объясняет это.
        """
        print("[Мозг] Локальная Qwen из Арсенала убрана: скачивать нечего. "
              "Отвечает облачный GigaChat.")
        if hasattr(self, "brain_status"):
            self.brain_status.config(
                text="Отвечает облачный GigaChat: скачивать нечего.")

    def _test_local_model(self):
        """Проверка локальной модели убрана вместе с моделью."""
        print("[Мозг] Локальная Qwen из Арсенала убрана: проверять нечего.")
        # Заглушки на экране больше нет - писать в неё некуда.

    def _test_ai(self):
        """Проверяет связь с облачным GigaChat. Ничего не считает на ПК."""
        self._ai_result = ("gigachat", "Проверяю связь с GigaChat...")
        print("[Мозг] Проверяю GigaChat. Облачный запрос может тарифицироваться.")
        self.brain_status.config(text="Проверяю связь с GigaChat...")

        def work():
            try:
                import gigachat_api
                answer = gigachat_api.ask(
                    [{"role": "user", "content": "Ответь кратко: связь работает?"}])
                if not answer:
                    raise RuntimeError("сервис не вернул ответ; проверьте журнал")
                result = "Связь проверена: " + answer
                print(f"[Мозг] gigachat: {result}")
            except Exception as exc:
                result = "Проверка не удалась: " + str(exc)
                print(f"[Мозг] gigachat: {result}")

            def show():
                self._ai_result = ("gigachat", result)
                self.brain_status.config(text=result)

            self.call(show)

        threading.Thread(target=work, name="ai-test", daemon=True).start()

    def _refresh_brain_status(self):
        """Показывает состояние единственной нейросети - облачного GigaChat."""
        self._refresh_tokens_label()
        result = getattr(self, "_ai_result", None)
        if result and result[0] == "gigachat":
            self.brain_status.config(text=result[1])
            return
        if not config.get("use_gigachat", True):
            self.brain_status.config(text="GigaChat выключен в настройках.")
            return
        try:
            import gigachat_api
            if gigachat_api.available():
                self.brain_status.config(
                    text="GigaChat: ключ найден, связь ещё не проверена.")
            else:
                self.brain_status.config(
                    text="GigaChat: нет ключа. Нажмите «Открыть файл ключа» "
                         "и вставьте ключ.")
        except Exception as exc:
            self.brain_status.config(text="GigaChat недоступен: " + str(exc))

    def _refresh_mic_status(self):
        identity = config.get("microphone_lock") or {}
        if identity:
            # Показываем ТО ЖЕ название, что человек видит в параметрах Windows.
            имя = identity.get("name", "?")
            подпись = (getattr(self, "_mic_titles", {}) or {}).get(имя, имя)
            self.mic_status.config(text="Выбран для Арсенала: " + подпись +
                                   ". Арсенал слышит только его.")
        else:
            self.mic_status.config(text="Микрофон ещё не закреплён. Выберите вход "
                                   "в списке выше - Арсенал будет слушать только "
                                   "его и сам менять не станет.")

    def _refresh_mic_list(self):
        """
        Заполняет список микрофонов.

        Пункта «как в Windows» здесь нет намеренно: он означал «переключайся
        за системой», а это ровно то, чего быть не должно. Первый вход в
        списке выбирается сразу, если раньше ничего не было выбрано.
        """
        self._reset_meter_label()
        saved = config.get("microphone_lock") or {}
        selected = {k: saved.get(k, "") for k in ("name", "hostapi")} if saved else {}
        choices = {}
        try:
            import listener
            if not callable(getattr(listener, "list_microphones", None)):
                raise RuntimeError("Старая версия listener.py: замените её и полностью перезапустите Арсенал. " +
                                   str(getattr(listener, "__file__", "")))
            version = getattr(listener, "MIC_VERSION", "без номера")
            if getattr(self, "_mic_reported_version", None) != version:
                self._mic_reported_version = version
                _в_консоль("[Слух] Сборка микрофона: " + str(version))
            devices = list(listener.list_microphones())
            # В списке Windows оставляем одну строку на устройство. Закреплённый
            # вход может работать через другой интерфейс или отсутствовать в
            # сокращённом списке. Проверяем его тем же способом, что и при записи.
            if selected:
                matches = listener._matching_microphones(selected)
                devices = [d for d in devices if not (
                    d["name"] == selected["name"] and d["hostapi"] == selected["hostapi"])]
                if len(matches) == 1:
                    title = selected["name"] + " — " + selected["hostapi"]
                    devices.insert(0, dict(selected, index=matches[0], title=title))
            # Список уже собран как в параметрах Windows: по одной строке на
            # устройство, без служебных заглушек (Sound Mapper и подобных).
            # Совпадающие подписи всё равно различаем справа, чтобы человек
            # никогда не видел две неотличимые строки.
            self._mic_titles = {}
            for item in devices:
                заголовок = item.get("title") or item["name"]
                label = заголовок
                if label in choices:
                    label = заголовок + "  (" + item["hostapi"] + ")"
                if label in choices:
                    label = заголовок + "  (" + item["hostapi"] + ", " + \
                        item["name"] + ")"
                if label in choices:
                    label += " [" + str(item["index"]) + "]"
                choices[label] = {"name": item["name"], "hostapi": item["hostapi"]}
                self._mic_titles[label] = заголовок
            if selected and selected not in choices.values():
                reason = "Несколько совпадений" if matches else "Недоступен"
                label = reason + " — " + selected["name"] + " — " + selected["hostapi"]
                choices[label] = selected
            if not choices:
                self._mic_choices = {}
                self.mic_box.configure(values=[])
                self.mic_var.set("")
                self.mic_status.config(
                    text="Микрофонов не видно. Подключите устройство и нажмите "
                         "«Обновить список микрофонов». Другой вход Арсенал "
                         "сам не возьмёт.")
                return
            self._mic_choices = choices
            self.mic_box.configure(values=list(choices))
            метка = next((label for label, value in choices.items()
                          if value == selected), "")
            if not метка and len(choices) == 1:
                # Ровно один вход - закрепляем его молча, без самодеятельности.
                метка = next(iter(choices))
                try:
                    import listener
                    listener.select_microphone(choices[метка])
                    print("[Слух] Единственный микрофон закреплён: " + метка +
                          ". Дальше Арсенал его не меняет.")
                except Exception as exc:
                    print(f"[Слух] Не удалось закрепить микрофон: {exc}")
            elif not метка:
                # Несколько входов и ничего не выбрано: НИЧЕГО не закрепляем.
                # Прошлая сборка брала "первый попавшийся" - а им оказывался
                # виртуальный Sound Mapper, после чего слух молчал совсем.
                # Пусть человек сам выберет: чужой выбор хуже, чем никакой.
                self.mic_var.set("")
                self.mic_status.config(
                    text="Микрофон не выбран. Выберите вход в списке выше - "
                         "Арсенал будет слушать только его и сам менять не "
                         "станет.")
                return
            self.mic_var.set(метка)
            self._refresh_mic_status()
            if selected and not any(selected == {"name": i["name"], "hostapi": i["hostapi"]}
                                    for i in devices):
                self.mic_status.config(text=(
                    "Найдено несколько одинаковых входов. Уточните выбор."
                    if matches else "Выбранный микрофон недоступен. Подключите его или выберите другой."))
        except Exception as exc:
            self.mic_status.config(text="Не удалось получить список микрофонов: " + str(exc))
            print(f"[Слух] Не удалось получить список микрофонов: {exc}")

    def _reset_meter_label(self):
        self._meter_generation = getattr(self, "_meter_generation", 0) + 1
        if hasattr(self, "mic_hearing"):
            self.mic_hearing.config(text="")

    def _быстрая_проверка_входа(self):
        label = self.mic_var.get()
        identity = self._mic_choices.get(label)
        if not identity:
            self.mic_hearing.config(text="Сначала выберите вход из списка.")
            return
        self._start_meter(identity, label)

    def _check_mic_hearing(self):
        """Проверить все входы по очереди, сохраняя выбор пользователя."""
        self._start_meter(None, "")

    def _start_meter(self, identity, label):
        if getattr(self, "_meter_busy", False):
            return
        self._meter_busy = True
        generation = getattr(self, "_meter_generation", 0)
        self.mic_hearing.config(text=(
            "Говорите сейчас в течение трёх секунд…"
            if identity else "Говорите до конца проверки. На каждый вход отведена секунда…"))

        def finish(summary, lines, available):
            self._meter_busy = False
            if generation != getattr(self, "_meter_generation", 0):
                return
            if available and identity and label.startswith(("Недоступен", "Несколько совпадений")):
                self._refresh_mic_list()
            stamp = time.strftime("%H:%M:%S")
            self.mic_hearing.config(text=f"{stamp} • {summary}")
            for line in lines:
                print("[Замер] " + line)

        def worker():
            lines = []
            available = False
            try:
                import listener
                if identity:
                    records = [dict(listener.замер_входа(identity, длительность=3.0),
                                    title=identity["name"] + " — " + identity["hostapi"])]
                    available = bool(records[0].get("открылся"))
                else:
                    records = listener.проверить_все_входы(длительность=1.0)
                signals = []
                errors = 0
                for item in records:
                    title = item.get("title") or item.get("name") or "Вход"
                    if item.get("беда"):
                        errors += 1
                        detail = "Ошибка замера. " + str(item["беда"])
                    else:
                        state = "Есть сигнал" if item.get("слышит") else "Сигнал ниже порога"
                        detail = f"{state}. Пик {item['пик']:.1f}, средний уровень {item['уровень']:.1f}."
                        if item.get("слышит"):
                            signals.append(title)
                    lines.append(f"{title} — {detail}")
                if identity:
                    summary = detail
                elif not records:
                    summary = "Входы не найдены. Обновите список."
                elif signals:
                    summary = f"Сигнал есть на {len(signals)} из {len(records)} входов. Подробности в журнале."
                elif errors == len(records):
                    summary = "Не удалось измерить сигнал. Причины в журнале."
                else:
                    summary = "За время проверки сигнал не обнаружен. Выберите вход и повторите замер с голосом."
            except Exception as exc:
                summary = "Ошибка проверки микрофона. " + str(exc)
                lines.append(summary)
            self.call(lambda: finish(summary, lines, available))

        threading.Thread(target=worker, daemon=True, name="mic-meter").start()

    def _apply_mic_choice(self, _event=None):
        self._reset_meter_label()
        choice = self.mic_var.get()
        if choice not in self._mic_choices:
            return
        try:
            import listener
            identity = self._mic_choices[choice]
            # Режима «как в Windows» больше нет: выбирается только конкретный
            # вход, и он остаётся выбранным, что бы ни происходило в системе.
            listener.select_microphone(identity)
            print("[Слух] Для Арсенала выбран микрофон: " + identity["name"] +
                  " — " + identity["hostapi"] + ". Сам он его не сменит.")
            self._refresh_mic_status()
        except Exception as exc:
            print(f"[Слух] Не удалось выбрать микрофон: {exc}")
            self._refresh_mic_list()
            self.mic_status.config(text=f"Выбор не применён: {exc}")

    def _restart_app(self):
        """Помощник ждёт закрытия текущего процесса и только затем запускает новую копию.
        Иначе новая копия упрётся в mutex единственного экземпляра.
        """
        self._save_window()
        import subprocess
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
        if not os.path.isfile(script):
            print("[Запуск] Перезапуск невозможен: main.py не найден.")
            return
        helper = r"""
import os, subprocess, sys, time
pid = int(sys.argv[1])
if os.name == 'nt':
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.OpenProcess(0x00100000, False, pid)
    if h:
        k.WaitForSingleObject(h, 30000)
        k.CloseHandle(h)
else:
    for _ in range(300):
        try: os.kill(pid, 0)
        except ProcessLookupError: break
        time.sleep(0.1)
subprocess.Popen([sys.executable, sys.argv[2]] + sys.argv[3:], cwd=os.path.dirname(sys.argv[2]), close_fds=True)
"""
        try:
            subprocess.Popen([sys.executable, "-c", helper, str(os.getpid()), script] + sys.argv[1:],
                             cwd=os.path.dirname(script), close_fds=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            print(f"[Запуск] Не удалось начать перезапуск: {exc}")
            return
        print("[Запуск] Перезапускаю Арсенал...")
        os._exit(0)

    def _test_voice(self):
        phrase = (f"Проверка связи. Меня зовут {config.get('wake_word')}. "
                  f"К работе готов, сэр.")
        threading.Thread(target=self._speak_async, args=(phrase,),
                         daemon=True).start()

    def _speak_async(self, phrase):
        try:
            import listener
            listener.speak(phrase)
        except Exception as exc:
            print(f"[Голос] Проверка не удалась: {exc}")

    def _export_log(self):
        from tkinter import messagebox
        if not self.text.lines:
            messagebox.showinfo("Арсенал", "Журнал пока пуст.", parent=self.root)
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Сохранить журнал с текстом команд",
            initialfile=time.strftime("Arsenal_%Y%m%d_%H%M%S.txt"),
            defaultextension=".txt", filetypes=[("Текст", "*.txt")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8-sig") as out:
                for line, _, stamp in self.text.lines:
                    prefix = f"[{stamp}] " if stamp else ""
                    out.write(prefix + str(line) + "\n")
        except OSError as exc:
            messagebox.showerror("Арсенал", f"Не удалось сохранить журнал. {exc}",
                                 parent=self.root)

    def _clear(self):
        from tkinter import messagebox
        if self.text.lines and messagebox.askyesno(
                "Очистить журнал?", "Удалить все сообщения из диалога и журнала?",
                parent=self.root, default="no"):
            self.text.clear()

    # ---------- обработчики: вид ----------

    def _on_opacity(self, value):
        value = round(float(value), 2)
        self.opacity_label.config(text=f"{int(value * 100)}%")
        try:
            self.root.attributes("-alpha", value)
        except Exception:
            pass
        self._debounce("opacity", value)

    def _apply_top(self):
        state = bool(self.top_var.get())
        config.set_value("always_on_top", state)
        try:
            self.root.attributes("-topmost", state)
        except Exception:
            pass

    def _shortcut_module(self):
        import importlib.util
        import os as _os
        path = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                             "создать_ярлык.py")
        if not _os.path.isfile(path):
            return None
        spec = importlib.util.spec_from_file_location("_mkshortcut", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _autostart_on(self):
        try:
            import os as _os
            module = self._shortcut_module()
            if module is None:
                return False
            return _os.path.isfile(_os.path.join(module._startup_folder(),
                                                 "Арсенал.lnk"))
        except Exception:
            return False

    def _apply_autostart(self):
        try:
            module = self._shortcut_module()
            if module is None:
                print("[Настройки] Файл создать_ярлык.py не найден.")
                return
            if self.auto_var.get():
                ok = module.enable_autostart()
                print("[Настройки] Арсенал будет запускаться с Windows."
                      if ok else "[Настройки] Не удалось включить автозапуск.")
            else:
                module.disable_autostart()
                print("[Настройки] Автозапуск выключен.")
        except Exception as exc:
            print(f"[Настройки] Автозапуск: {exc}")
        self.auto_var.set(self._autostart_on())

    def _make_shortcut(self):
        try:
            module = self._shortcut_module()
            if module is None:
                print("[Настройки] Файл создать_ярлык.py не найден.")
                return
            path = module.make_shortcut(module._desktop())
            print(f"[Настройки] Ярлык создан: {path}" if path
                  else "[Настройки] Не удалось создать ярлык.")
        except Exception as exc:
            print(f"[Настройки] Ярлык: {exc}")

    # ---------- обработчики: слова ----------

    def _add_word(self):
        word = self.new_word.get().strip()
        if not word:
            return
        ok, message = config.add_custom_word(word, make_active=False)
        print(f"[Настройки] {message}")
        if ok:
            self.new_word.delete(0, "end")
            self.wake_box.configure(values=config.all_words())
            self._refresh_words()

    def _add_variant(self):
        variant = self.new_variant.get().strip()
        if not variant:
            return
        ok, message = config.add_variant(config.get("wake_word"), variant)
        print(f"[Настройки] {message}")
        if ok:
            self.new_variant.delete(0, "end")
            self._refresh_words()
            self._refresh_wake_hint()

    def _del_variant(self):
        selection = self.var_list.curselection()
        if not selection:
            print("[Настройки] Выберите вариант в списке - "
                  "щёлкните по нему мышкой.")
            return
        item = self.var_list.get(selection[0]).strip()
        # в списке свои варианты помечены звёздочкой - её надо убрать,
        # иначе удаление искало бы вариант вместе со значком
        if item.endswith("*"):
            item = item[:-1].strip()
        ok, message = config.remove_variant(config.get("wake_word"), item)
        print(f"[Настройки] {message}")
        if ok:
            self._refresh_words()
            self._refresh_wake_hint()

    def _del_word(self):
        """
        Удаляет своё слово активации. Если удаляют то, которым
        пользуются сейчас, Арсенал вернётся к обычному «арсенал».
        """
        слово = config.get("wake_word")
        ok, message = config.remove_custom_word(слово)
        print(f"[Настройки] {message}")
        if ok:
            self.wake_box.configure(values=config.all_words())
            self.wake_var.set(config.get("wake_word"))
            self._refresh_words()
            self._refresh_wake_hint()

    def _refresh_words(self):
        word = config.get("wake_word")
        own = set(config.custom_words().get(word, []))
        try:
            self.var_list.delete(0, "end")
            for item in config.variants_for(word):
                mark = " *" if item in own else ""
                self.var_list.insert("end", f" {item}{mark}")
            своё = word in config.custom_words()
            kind = "своё" if своё else "встроенное"
            подсказка = (f"Слово «{word}» ({kind}). Звёздочкой отмечены "
                         f"добавленные вами варианты. Удалить можно любой "
                         f"из списка, кроме самого слова.")
            if своё:
                подсказка += ("\nКнопка «Удалить слово целиком» уберёт его "
                              "вместе с вариантами, и я вернусь к «арсенал».")
            else:
                подсказка += ("\nВстроенное слово удалить нельзя - "
                              "можно только выбрать другое.")
            self.words_hint.config(text=подсказка)
        except Exception:
            pass

    # ---------- ввод команды ----------

    def _update_input(self, *_):
        focused = self.root.focus_get() == self.entry
        self.entry_border.configure(bg=self.C["accent" if focused else "border"])
        if self.command_var.get():
            self.entry_hint.place_forget()
        else:
            self.entry_hint.place(x=6, rely=0.5, anchor="w", relwidth=1, width=-8)

    def _clear_input(self, _=None):
        self._history_pos = len(self._history)
        self._draft = ""
        self.command_var.set("")
        return "break"

    def _send(self, _=None):
        line = self.entry.get().strip()
        if not line:
            return
        if not self.on_command:
            print("[Ошибка команды] Ввод недоступен: обработчик команд не подключён.")
            return
        if not self._history or self._history[-1] != line:
            self._history.append(line)
            del self._history[:-100]
        self._clear_input()
        self.entry.focus_set()
        if self.on_command:
            threading.Thread(target=self._run_command, args=(line,),
                             daemon=True).start()

    def _run_command(self, line):
        try:
            self.on_command(line)
        except Exception as exc:
            print(f"[Ошибка команды] {exc}")

    def _history_up(self, _=None):
        if self._history_pos > 0:
            if self._history_pos == len(self._history):
                self._draft = self.command_var.get()
            self._history_pos -= 1
            self.command_var.set(self._history[self._history_pos])
            self.entry.icursor("end")
            self.entry.xview_moveto(1)
        return "break"

    def _history_down(self, _=None):
        if self._history_pos < len(self._history):
            self._history_pos += 1
            self.command_var.set(self._draft if self._history_pos == len(self._history)
                                 else self._history[self._history_pos])
            self.entry.icursor("end")
            self.entry.xview_moveto(1)
        return "break"

    # ---------- лог ----------

    def _append(self, line):
        # В окне - только важное; в консоли (если открыта) остаётся всё.
        if not _важная_строка(line):
            return
        tag = "plain"
        for prefix, name, _color in ROLES:
            if line.startswith(prefix):
                tag = name
                break
        stamp = time.strftime("%H:%M") if config.get("show_time") else ""
        self.text.append(line, tag, stamp)

        if tag == "think":
            self._thinking_since = time.monotonic()
        elif tag in ("user", "err") or line.startswith("СЛУШАЮ:"):
            self._thinking_since = None
            if line.startswith("СЛУШАЮ:") and hasattr(self, "balance_hint"):
                self._refresh_tokens_label()

    def _toggle_wave(self):
        enabled = bool(self.wave_var.get())
        config.set_value("voice_wave", enabled, notify=False)
        if enabled:
            self.wave.pack(side="left", padx=(14, 4))
        else:
            self.wave.pack_forget()
            self._update_wave()

    def _update_wave(self):
        audio = sys.modules.get("listener")
        if not hasattr(audio, "set_wave_enabled"):
            return
        active = bool(self.visible and not getattr(self, "_тянут_окно", False)
                      and self.wave_var.get() and self.wave.winfo_viewable())
        if active != getattr(self, "_wave_active", None):
            audio.set_wave_enabled(active)
            self._wave_active = active
            self.wave.mode = None
        if active:
            mode = self._shown_status[1]
            self.wave.draw(mode, self.C[mode], audio.wave_level(mode == "cyan"))

    def _sync_status(self):
        # SPEAKING включается ещё до получения текста от модели.
        module = sys.modules.get("listener")
        flag = getattr(module, "SPEAKING", None)
        busy = bool(flag and flag.is_set())
        if self._thinking_since is not None:
            if not busy and time.monotonic() - self._thinking_since > 1:
                self._thinking_since = None
        if self._thinking_since is not None:
            state = ("Думаю", "yellow")
        elif busy:
            state = ("Говорю", "cyan")
        else:
            state = ("Слушаю", "green")
        if state != self._shown_status:
            self._set_status(state[0], self.C[state[1]])
            self._shown_status = state

    def _set_status(self, text, color):
        self.status_label.config(text=text)
        self.dot.itemconfig(self._dot_id, fill=color)

    # ---------- служебное ----------

    def _pump(self):
        for _ in range(200):
            try:
                line = _log_queue.get_nowait()
            except queue.Empty:
                break
            try:
                self._append(line)
            except Exception:
                pass
        while True:
            try:
                action = self._pending.get_nowait()
            except queue.Empty:
                break
            try:
                action()
            except Exception:
                pass
        self._sync_status()
        try:
            self._update_wave()
        except tk.TclError:
            pass
        self.root.after(60, self._pump)

    def _tick(self):
        self._refresh_brain_status()
        self._refresh_voice_status()
        # пока модель качается - обновляем проценты чаще
        try:
            import silero_voice
            быстро = silero_voice.состояние()[0] in ("качаю", "гружу")
        except Exception:
            быстро = False
        self.root.after(2000 if быстро else 20000, self._tick)

    # ---------- состояние голосов Silero ----------

    def _refresh_voice_status(self):
        """Пишем правду: работают ли выбранные голоса или говорит Windows."""
        try:
            import silero_voice
        except Exception:
            self.voice_status.config(
                text="Файл silero_voice.py не найден - голоса недоступны.",
                fg=self.C["red"])
            self._show_voice_button(False)
            return

        try:
            __import__("torch")     # только проверка: есть ли движок голоса
        except Exception:
            self.voice_status.config(
                text="Нет движка torch - все пять голосов недоступны, "
                     "говорит стандартный голос Windows. "
                     "Нажмите кнопку ниже: откроется окно установки.",
                fg=self.C["red"])
            self.voice_button.configure_text("Установить голос")
            self._show_voice_button(True)
            return

        состояние_голоса = getattr(silero_voice, "состояние", None)
        if not callable(состояние_голоса):
            путь = getattr(silero_voice, "__file__", "неизвестен")
            self.voice_status.config(
                text="Несовместимая версия silero_voice.py. Замените файл и "
                     "полностью перезапустите Арсенал. Путь: " + str(путь),
                fg=self.C["red"])
            self._show_voice_button(False)
            if getattr(self, "_old_voice_warned", None) != путь:
                self._old_voice_warned = путь
                print("[Голос] У загруженного silero_voice.py нет функции состояние. "
                      "Замените файл и полностью перезапустите Арсенал. "
                      "Загруженный файл: " + str(путь))
            return
        self._old_voice_warned = None
        состояние, процент = состояние_голоса()
        файл = getattr(silero_voice, "MODEL_FILE", "")
        есть_файл = bool(файл) and os.path.isfile(файл)

        if состояние == "качаю":
            self.voice_status.config(
                text=f"Скачиваю голоса: {процент:.0f}%. "
                     f"Пока говорит голос Windows.",
                fg=self.C["dim"])
            self._show_voice_button(False)
        elif состояние == "гружу":
            self.voice_status.config(text="Запускаю голоса, секунду...",
                                     fg=self.C["dim"])
            self._show_voice_button(False)
        elif состояние == "готов":
            имя = self._voice_titles.get(silero_voice.SPEAKER,
                                         silero_voice.SPEAKER)
            self.voice_status.config(text=f"Голоса работают. Сейчас: {имя}.",
                                     fg=self.C["dim"])
            self._show_voice_button(False)
        elif есть_файл:
            self.voice_status.config(
                text="Голоса скачаны, но ещё не включались. "
                     "Нажмите «Проверить голос».",
                fg=self.C["dim"])
            self._show_voice_button(False)
        else:
            беда = ""
            try:
                беда = silero_voice.последняя_беда()
            except Exception:
                pass
            self.voice_status.config(
                text="Голоса не скачаны (нужен файл 145 МБ, разово). "
                     "Сейчас говорит стандартный голос Windows."
                     + (f" Прошлая ошибка: {беда}" if беда else ""),
                fg=self.C["red"])
            self.voice_button.configure_text("Скачать голоса")
            self._show_voice_button(True)

    def _show_voice_button(self, видна):
        """Кнопка скачивания нужна только тогда, когда голосов нет."""
        try:
            if видна:
                if not self.voice_button.winfo_manager():
                    self.voice_button.pack(fill="x", padx=PAD, pady=(0, GAP))
            else:
                if self.voice_button.winfo_manager():
                    self.voice_button.pack_forget()
        except Exception:
            pass

    # ---------------- распознавание речи ----------------

    def _apply_speech_engine(self, _event=None):
        """Запоминает выбранный режим распознавания речи."""
        режим = self._speech_by_title.get(self.speech_var.get(), "google")
        try:
            config.set_value("speech_engine", режим)
        except Exception as сбой:
            self.speech_status.config(text="Не удалось сохранить выбор: " +
                                           str(сбой))
            return
        _в_консоль("[Слух] Распознавание речи: " +
                   self.speech_var.get() + ". Применяется сразу, "
                   "перезапуск не нужен.")
        self._refresh_speech_status()

    def _refresh_speech_status(self):
        """
        Пишет под списком, что сейчас на самом деле работает.

        Честно, без обещаний: интернет есть или нет, готов ли офлайн-
        распознаватель, каким движком Арсенал слушает прямо сейчас.
        """
        if not hasattr(self, "speech_status"):
            return
        self.speech_status.config(text="Проверяю распознаватель...",
                                  fg=self.C["dim"])

        def работа():
            try:
                import listener as речевой
            except Exception as сбой:
                self.call(lambda: self.speech_status.config(
                    text="Слух недоступен: " + str(сбой), fg=self.C["red"]))
                return
            try:
                сеть = bool(речевой._интернет_есть())
            except Exception:
                сеть = False
            try:
                готов, причина = речевой.офлайн_готов()
            except Exception as сбой:
                готов, причина = False, str(сбой)
            try:
                готов_англ, _п2 = речевой.офлайн_готов_англ()
            except Exception:
                готов_англ = False
            try:
                режим = речевой.режим_распознавания()
                активен = речевой.текущий_распознаватель()
            except Exception:
                режим, активен = "google", "google"

            if режим == "offline":
                if готов and готов_англ:
                    текст = ("Офлайн готов: русская и английская модели. "
                             "Слушаю без интернета.")
                    цвет = self.C["fg"]
                elif готов:
                    текст = ("Офлайн готов, но нет английской модели - "
                             "названия программ будут путаться. Нажмите "
                             "кнопку ниже.")
                    цвет = self.C["red"]
                else:
                    текст = ("Офлайн не готов: " + причина +
                             ". Нажмите кнопку ниже - это разово.")
                    цвет = self.C["red"]
            else:
                if сеть:
                    текст = "Google, интернет есть. Слушаю онлайн."
                    цвет = self.C["fg"]
                else:
                    текст = ("Google выбран, но интернета нет. Переключите "
                             "на «Офлайн (без интернета)».")
                    цвет = self.C["red"]
            self.call(lambda: self.speech_status.config(text=текст, fg=цвет))

        threading.Thread(target=работа, name="speech-status", daemon=True).start()

    def _подготовить_офлайн(self):
        """
        Ставит офлайн-распознаватель: библиотеку vosk и модель русского.

        Всё делает отдельный файл ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py: в окне только
        ход работы, чтобы не замораживать кнопку и не гадать, что происходит.
        """
        if not hasattr(self, "speech_button"):
            return
        путь = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py")
        if not os.path.isfile(путь):
            self.speech_status.config(
                text="Рядом с программой нет файла ОФЛАЙН_РАСПОЗНАВАТЕЛЬ.py. "
                     "Скопируйте его из архива и попробуйте снова.",
                fg=self.C["red"])
            return
        try:
            import listener as речевой
            готов, _причина = речевой.офлайн_готов()
        except Exception:
            готов = False
        if готов:
            self.speech_status.config(
                text="Офлайн-распознаватель уже готов, скачивать нечего.",
                fg=self.C["fg"])
            return
        self.speech_status.config(
            text="Готовлю офлайн-распознаватель: скачается около 45 МБ. "
                 "Ход работы - в журнале слева.",
            fg=self.C["dim"])
        self._show_speech_button(False)

        def работа():
            try:
                import subprocess
                import sys as _sys
                # Строки скрипта показываем в журнале: человек должен видеть,
                # что происходит (ставится библиотека, качается модель), а не
                # смотреть на замершую кнопку.
                окружение = dict(os.environ)
                # Без этого русский текст в журнале превращался в ромбики:
                # окно читало вывод в UTF-8, а Python писал в кодировке
                # консоли Windows.
                окружение["PYTHONIOENCODING"] = "utf-8"
                окружение["PYTHONUTF8"] = "1"
                процесс = subprocess.Popen(
                    [_sys.executable, "-u", путь],
                    cwd=os.path.dirname(путь), stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, bufsize=1,
                    encoding="utf-8", errors="replace", env=окружение)
                последняя = ""
                for строка in процесс.stdout:
                    строка = (строка or "").strip()
                    if not строка or "скачано:" in строка:
                        continue
                    print("[Офлайн] " + строка)
                    if строка.startswith("==>") or строка.startswith("ОШИБКА"):
                        последняя = строка
                        self.call(lambda т=строка[:120]:
                                  self.speech_status.config(text=т))
                процесс.wait()
                if процесс.returncode == 0:
                    print("[Слух] Офлайн-распознаватель готов. Выберите "
                          "«Офлайн (без интернета)» в настройках.")
                elif последняя:
                    print("[Слух] Офлайн-распознаватель не установился. "
                          "Последняя строка: " + последняя)
            except Exception as сбой:
                print(f"[Слух] Офлайн-распознаватель: {сбой}")
            finally:
                self.call(self._показать_кнопку_речи)
                self.call(self._refresh_speech_status)

        threading.Thread(target=работа, name="offline-speech-setup",
                         daemon=True).start()

    def _show_speech_button(self, show):
        try:
            if show:
                self.speech_button.pack(fill="x", padx=PAD, pady=(0, GAP))
            else:
                self.speech_button.pack_forget()
        except Exception:
            pass

    def _показать_кнопку_речи(self):
        self._show_speech_button(True)

    def _download_voices(self):
        """Нет движка - открываем окно установки; нет модели - качаем сами."""
        try:
            __import__("torch")     # только проверка: есть ли движок голоса
        except Exception:
            self._открыть_установку_голоса()
            return

        def работа():
            try:
                import silero_voice
                silero_voice.сбросить_ошибку()
                pcm, _ = silero_voice.synthesize_pcm(
                    "Голоса загружены. Теперь я говорю своим голосом.")
                if pcm:
                    import listener
                    listener.speak("Голоса загружены. "
                                   "Теперь я говорю своим голосом, сэр.")
            except Exception as сбой:
                print(f"[Голос] Не удалось скачать голоса: {сбой}")
            finally:
                self.call(self._refresh_voice_status)

        self.voice_status.config(text="Начинаю скачивание, это разово...",
                                 fg=self.C["dim"])
        self._show_voice_button(False)
        threading.Thread(target=работа, name="voice-download",
                         daemon=True).start()

    def _открыть_установку_голоса(self):
        """Движок ставится в отдельном окне: там видно ход установки
        и текст ошибки, если что-то пойдёт не так."""
        import subprocess
        папка = os.path.dirname(os.path.abspath(__file__))
        установщик = os.path.join(папка, "install_voice.py")
        if not os.path.isfile(установщик):
            self.voice_status.config(
                text="Рядом нет файла install_voice.py - "
                     "запустите ГОЛОС.bat из папки программы.",
                fg=self.C["red"])
            return
        self.voice_status.config(
            text="Открыл окно установки голоса. Дождитесь, пока оно "
                 "напишет «ГОТОВО», и перезапустите Арсенал.",
            fg=self.C["dim"])
        self._show_voice_button(False)
        try:
            флаги = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            subprocess.Popen([sys.executable, установщик], cwd=папка,
                             creationflags=флаги)
        except Exception as сбой:
            self.voice_status.config(
                text=f"Не удалось открыть установку: {сбой}. "
                     f"Запустите ГОЛОС.bat вручную.",
                fg=self.C["red"])

    def _refresh_tokens_label(self, force=False):
        if not hasattr(self, "tokens_label") or self._balance_pending:
            return
        try:
            import gigachat_api
            import arsenal_balance as counter
        except ImportError as exc:
            missing = getattr(exc, "name", None)
            module = (missing + ".py") if missing in ("gigachat_api", "arsenal_balance") else "модуль GigaChat"
            self.tokens_label.config(text="GigaChat  ·  ошибка модуля", fg=self.C["red"])
            self.balance_hint.config(text=f"Не загрузился {module}. Проверьте файлы рядом с main.py и перезапустите Арсенал.")
            self._balance_spent = None
            return
        if not hasattr(counter, "spent_total"):
            self.tokens_label.config(text="GigaChat  ·  обновите модуль", fg=self.C["red"])
            self.balance_hint.config(text="Замените arsenal_balance.py из того же архива и перезапустите Арсенал.")
            return
        spent = counter.spent_total()
        # Локальная статистика нужна только для отслеживания новых запросов.
        marker = (gigachat_api.MODEL, spent)
        if not config.get("use_gigachat", True) or not gigachat_api.AUTH_KEY:
            self._balance_spent = None
            self.tokens_label.config(text="GigaChat  ·  " + (
                "выключен" if not config.get("use_gigachat", True) else "нет ключа"), fg=self.C["dim"])
            self.balance_hint.config(text="")
            return
        if not force and marker == self._balance_spent:
            return
        self._balance_pending = True
        self.tokens_label.config(text="GigaChat  ·  проверяю баланс…", fg=self.C["dim"])

        def finish(amount, note):
            self._balance_pending = False
            if not config.get("use_gigachat", True):
                self._refresh_tokens_label()
                return
            current = counter.spent_total()
            if current != spent:
                self._balance_spent = None
                self._refresh_tokens_label()
                return
            self._balance_spent = marker
            self._balance_amount = amount
            caption = counter.label(amount, spent) if amount is not None else "GigaChat  ·  остаток неизвестен"
            self.tokens_label.config(text=caption, fg=self.C["red" if amount == 0 else "dim"])
            if amount is None:
                if spent is None or counter._started is None:
                    detail = note + " Проверьте локальный счётчик gigachat_usage.json."
                else:
                    used = max(0, spent - counter._started)
                    detail = note + f" Расход за запуск {used} ток."
            else:
                detail = f"{gigachat_api.MODEL} · Остаток по API на {time.strftime('%H:%M:%S')}."
            self.balance_hint.config(text=detail)

        def work():
            try:
                result = counter.read(force=force)
            except Exception:
                result = (None, "Не удалось проверить баланс.")
            self.call(lambda: finish(*result))
        threading.Thread(target=work, daemon=True, name="GigaBalance").start()

    def call(self, function):
        self._pending.put(function)

    def sync_from_config(self):
        """Подтягивает значения, изменённые голосом или из другого места."""
        def action():
            try:
                self.wake_var.set(config.get("wake_word"))
                self.rate_var.set(config.get("rate"))
                self.speaker_var.set(config.get("speaker"))
                self._refresh_wake_hint()
                self._refresh_words()
                # режим распознавания могли сменить голосом или из другого
                # места - список должен показывать правду
                if hasattr(self, "speech_var"):
                    сейчас = str(config.get("speech_engine") or "auto")
                    подпись = next((t for t, v in self._speech_by_title.items()
                                    if v == сейчас), None)
                    if подпись and self.speech_var.get() != подпись:
                        self.speech_var.set(подпись)
                    self._refresh_speech_status()
            except Exception:
                pass
        self.call(action)

    def show(self):
        def action():
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)
            if not config.get("always_on_top"):
                self.root.after(300,
                                lambda: self.root.attributes("-topmost", False))
            self.entry.focus_set()
            self.visible = True
        self.call(action)

    def hide(self):
        self._save_window()
        self.root.withdraw()
        self.visible = False
        print("[Настройки] Окно свёрнуто. Скажите «открой консоль», чтобы вернуть.")

    def run(self):
        self.root.mainloop()


# ------------------------- внешний интерфейс -------------------------

def start(on_command=None, visible=True):
    global _ui
    if not TK_OK:
        print("[Окно] tkinter недоступен - работаю без окна.")
        return None
    if _ui is not None:
        return _ui
    _ui = ArsenalWindow(on_command=on_command)
    if not visible:
        _ui.root.withdraw()
        _ui.visible = False
    return _ui


def show():
    if _ui is None:
        return False
    _ui.show()
    return True


def hide():
    if _ui is None:
        return False
    _ui.call(_ui.hide)
    return True


def sync():
    """Обновить окно после изменения настроек голосом."""
    if _ui is not None:
        _ui.sync_from_config()


def is_open():
    return _ui is not None and _ui.visible


def exists():
    return _ui is not None


def run():
    if _ui is not None:
        _ui.run()

