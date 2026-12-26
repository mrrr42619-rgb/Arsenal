# -*- coding: utf-8 -*-
"""
Строгая проверка цветов: цвет должен появляться ИМЕННО ТАМ, где положено,
а не только на образце внутри вкладки настроек.

Правая панель (где стоят сами образцы) из проверки вырезается.
"""
import sys, os, time, threading
sys.path.insert(0, '/home/user')
import config, theme_engine as te, console_ui
from PIL import Image

console_ui.capture_output()
w = console_ui.start(visible=True)

PROBES = {
    "bg":     "#7B1FA2", "panel": "#00695C", "border": "#FF6D00",
    "fg":     "#FFEB3B", "dim":   "#4FC3F7", "accent": "#E91E63",
    "log_bg": "#1A237E", "field": "#33691E", "green":  "#00E676",
    "yellow": "#FFC400", "red":   "#FF1744", "purple": "#D500F9",
    "cyan":   "#18FFFF",
}

# где именно ждём цвет: log - область журнала, win - окно без правой панели
ZONE = {
    "bg": "win", "panel": "win", "border": "win", "fg": "win",
    "dim": "log", "accent": "win", "log_bg": "log", "field": "win",
    "green": "log", "yellow": "log", "red": "log", "purple": "log",
    "cyan": "log",
}

LINES = [
    "[Арсенал] Проверка зелёного цвета журнала.",
    "[Настройки] Проверка жёлтого цвета журнала.",
    "[Ошибка] Проверка красного цвета журнала.",
    "[Мозг] Проверка фиолетового цвета журнала.",
    "[Голос] Проверка голубого цвета журнала.",
    "[Индексатор] Проверка приглушённого цвета.",
    "Вы: проверка цвета акцента.",
]

SHOT = "/home/user/тест/строго.png"
results = []


def rgb(v):
    v = v.lstrip("#")
    return tuple(int(v[i:i + 2], 16) for i in (0, 2, 4))


def near(a, b, tol=8):
    return all(abs(a[i] - b[i]) <= tol for i in range(3))


def geom():
    """Координаты окна, журнала и правой панели на экране."""
    w.root.update_idletasks()
    return {
        "win":  (w.root.winfo_rootx(), w.root.winfo_rooty(),
                 w.root.winfo_width(), w.root.winfo_height()),
        "log":  (w.text.winfo_rootx(), w.text.winfo_rooty(),
                 w.text.winfo_width(), w.text.winfo_height()),
        "side": (w.right.winfo_rootx(), w.right.winfo_rooty(),
                 w.right.winfo_width(), w.right.winfo_height()),
    }


def count_in(color, zone, g):
    """Сколько точек нужного цвета в зоне (правая панель исключена)."""
    os.system(f"import -window root {SHOT} 2>/dev/null")
    shot = Image.open(SHOT).convert("RGB")
    x, y, cw, ch = g[zone]
    part = shot.crop((x, y, x + cw, y + ch))
    sx, sy, sw, sh = g["side"]
    want = rgb(color)
    hits = 0
    px = part.load()
    for j in range(0, part.height, 2):
        for i in range(0, part.width, 2):
            gx, gy = x + i, y + j
            if sx <= gx < sx + sw and sy <= gy < sy + sh:
                continue          # это правая панель с образцами - пропускаем
            if near(px[i, j], want):
                hits += 1
    return hits


def drive():
    time.sleep(2.0)
    for line in LINES:
        print(line)
    time.sleep(1.2)
    w.call(lambda: te.update({"bg_mode": "color", "bg_path": "",
                              "panel_alpha": 100, "side_alpha": 100,
                              "log_alpha": 100}))
    time.sleep(1.5)
    w.call(lambda: w._select_tab(0))     # уводим взгляд с вкладки образцов
    time.sleep(1.2)

    for key, probe in PROBES.items():
        w.call(lambda k=key, v=probe: w._set_token(k, v))
        time.sleep(0.9)
        box = {}
        w.call(lambda h=box: h.update(g=geom()))
        time.sleep(0.5)
        hits = count_in(probe, ZONE[key], box["g"])
        results.append((key, probe, ZONE[key], hits))
        print(f"{key}: точек {hits}")

    print("\n================ ИТОГ ================")
    bad = 0
    for key, probe, zone, hits in results:
        need = 8 if zone == "log" else 20     # текст занимает меньше места
        ok = hits >= need
        if not ok:
            bad += 1
        where = "журнал" if zone == "log" else "окно"
        print(f"{'OK  ' if ok else 'СБОЙ'} {key:8s} {probe} "
              f"в зоне «{where}»: {hits} точек (нужно от {need})")
    print(f"\nцветов {len(results)}, ошибок {bad}")
    time.sleep(0.3)
    w.root.quit()


threading.Thread(target=drive, daemon=True).start()
console_ui.run()
print("DONE")
