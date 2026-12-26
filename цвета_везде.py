# -*- coding: utf-8 -*-
"""
Цвета должны работать в любых условиях:
  - на всех готовых темах;
  - при картинке на фоне и полупрозрачных панелях;
  - при переключении вкладок;
  - после сброса к стандартному виду.
"""
import sys, os, time, threading
sys.path.insert(0, '/home/user')
import config, theme_engine as te, console_ui
from PIL import Image

console_ui.capture_output()
w = console_ui.start(visible=True)

SHOT = "/home/user/тест/везде.png"
PROBE_KEYS = ["bg", "panel", "field", "accent", "log_bg", "green", "red"]
PROBES = {"bg": "#7B1FA2", "panel": "#00695C", "field": "#33691E",
          "accent": "#E91E63", "log_bg": "#1A237E",
          "green": "#00E676", "red": "#FF1744"}
report = []


def rgb(v):
    v = v.lstrip("#")
    return tuple(int(v[i:i+2], 16) for i in (0, 2, 4))


def near(a, b, tol=8):
    return all(abs(a[i]-b[i]) <= tol for i in range(3))


def seen(color, tol=8):
    os.system(f"import -window root {SHOT} 2>/dev/null")
    shot = Image.open(SHOT).convert("RGB")
    want = rgb(color)
    n = 0
    for px in shot.getdata():
        if near(px, want, tol):
            n += 1
            if n > 25:
                return True
    return False


def stamp(title):
    """Ставим все пробные цвета и смотрим, что все видны."""
    for k in PROBE_KEYS:
        w.call(lambda k=k: w._set_token(k, PROBES[k]))
        time.sleep(0.35)
    time.sleep(1.2)
    missing = [k for k in PROBE_KEYS if not seen(PROBES[k])]
    report.append((title, missing))
    print(f"{title}: {'все видны' if not missing else 'нет ' + str(missing)}")


def drive():
    time.sleep(2.0)
    for line in ("[Арсенал] Готов.", "[Ошибка] Пример ошибки.",
                 "Вы: привет", "[Мозг] думаю"):
        print(line)
    time.sleep(1.0)

    # 1. на каждой готовой теме
    presets = list(getattr(te, "PRESETS", {}).keys())
    for name in presets:
        w.call(lambda n=name: te.apply_preset(n))
        time.sleep(0.6)
        w.call(lambda: te.update({"bg_mode": "color", "bg_path": ""}))
        time.sleep(0.6)
        stamp(f"тема «{name}»")

    # 2. с картинкой на фоне и прозрачностью
    pic = "/home/user/тест/bg.jpg"
    if os.path.exists(pic):
        w.call(lambda: te.update({"bg_mode": "image", "bg_path": pic,
                                  "bg_fit": "cover", "panel_alpha": 70,
                                  "log_alpha": 70, "side_alpha": 70}))
        time.sleep(2.0)
        # при прозрачности цвет смешан с обоями - допуск шире
        for k in ("green", "red", "accent"):
            w.call(lambda k=k: w._set_token(k, PROBES[k]))
            time.sleep(0.4)
        time.sleep(1.5)
        missing = [k for k in ("green", "red", "accent")
                   if not seen(PROBES[k], tol=14)]
        report.append(("картинка на фоне + прозрачность", missing))
        print(f"картинка на фоне: {'все видны' if not missing else missing}")
        w.call(lambda: te.update({"bg_mode": "color", "bg_path": "",
                                  "panel_alpha": 100, "log_alpha": 100,
                                  "side_alpha": 100}))
        time.sleep(1.5)

    # 3. цвет держится при переходах по вкладкам
    w.call(lambda: w._set_token("accent", "#E91E63"))
    time.sleep(0.6)
    ok_tabs = True
    for tab in range(4):
        w.call(lambda t=tab: w._select_tab(t))
        time.sleep(0.7)
        if not seen("#E91E63"):
            ok_tabs = False
    report.append(("акцент на всех вкладках", [] if ok_tabs else ["accent"]))
    print(f"вкладки: {'ok' if ok_tabs else 'СБОЙ'}")

    # 4. сброс возвращает стандартные цвета
    w.call(lambda: w._reset_style())
    time.sleep(1.5)
    default = te.DEFAULT_STYLE
    wrong = [k for k in te.DEFAULT_STYLE
             if k in dict((v, k2) for k2, v in []) or False]
    wrong = [k for k, _ in te.COLOR_FIELDS and
             [(kk, None) for _, kk in te.COLOR_FIELDS]
             if str(te.get(k, "")).lower() != str(default[k]).lower()]
    report.append(("сброс к стандартным цветам", wrong))
    print(f"сброс: {'ok' if not wrong else wrong}")

    print("\n================ ИТОГ ================")
    bad = 0
    for title, missing in report:
        if missing:
            bad += 1
            print(f"СБОЙ {title}: не применилось {missing}")
        else:
            print(f"OK   {title}")
    print(f"\nпроверок {len(report)}, ошибок {bad}")
    time.sleep(0.3)
    w.root.quit()


threading.Thread(target=drive, daemon=True).start()
console_ui.run()
print("DONE")
