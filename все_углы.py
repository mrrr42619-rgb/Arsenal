# -*- coding: utf-8 -*-
"""Прозрачность должна работать при любом скруглении и любом фоне."""
import sys, os, time, threading
sys.path.insert(0,'/home/user')
import config, theme_engine as te, console_ui
console_ui.capture_output()
w = console_ui.start(visible=True)
ok=[]
def check(name):
    time.sleep(1.6)
    # считаем, сколько виджетов реально получили картинку-подложку
    n = len(w._glass_photos)
    ok.append((name, n > 25, n))
def drive():
    time.sleep(2.0); print("[Арсенал] Готов.")
    for r in (0, 2, 3, 10, 28):
        w.call(lambda v=r: te.update({"bg_mode":"image","bg_path":"/home/user/тест/bg.jpg",
            "card_radius":v,"side_alpha":0,"log_alpha":0,"panel_alpha":0}))
        check(f"скругление {r:2d}")
    for mode, path in (("gif","/home/user/тест/bg.gif"), ("video","/home/user/тест/bg.mp4")):
        w.call(lambda m=mode,p=path: te.update({"bg_mode":m,"bg_path":p,"card_radius":0}))
        check(f"{mode} + прямые углы")
    for name, good, n in ok:
        print(("OK   " if good else "СБОЙ ")+f"{name}: подложек {n}")
    time.sleep(0.3); w.root.quit()
threading.Thread(target=drive,daemon=True).start()
console_ui.run(); print("DONE")
