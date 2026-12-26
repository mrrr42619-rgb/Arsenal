# -*- coding: utf-8 -*-
"""Прокрутка вкладки «Стиль»: подложки должны оставаться на месте."""
import sys, os, time, threading
sys.path.insert(0, '/home/user')
import config, theme_engine as te, console_ui
console_ui.capture_output()
w = console_ui.start(visible=True)


def snap(name):
    os.system(f"import -window root /home/user/тест/{name}.png 2>/dev/null")


def drive():
    time.sleep(1.8)
    print("[Арсенал] К работе готов, сэр.")
    w.call(lambda: te.update({"bg_mode": "image", "bg_path": "/home/user/тест/bg.jpg",
                              "bg_fit": "fill", "bg_blur": 0, "bg_dim": 0, "bg_fps": 5,
                              "side_alpha": 30, "log_alpha": 30, "panel_alpha": 30,
                              "card_radius": 0}))
    time.sleep(2.0)
    w.call(lambda: w._select_tab(3))
    time.sleep(1.5)
    snap("sc0")
    canvas = [c for c in w.tab_style.holder.winfo_children()
              if c.winfo_class() == "Canvas"][0]
    w.call(lambda: canvas.event_generate("<Enter>"))
    time.sleep(0.2)
    for _ in range(6):
        w.call(lambda: w._wheel_scroll(canvas, 1))
        time.sleep(0.30)
    time.sleep(1.2)          # ждём, пока плавная прокрутка доедет
    time.sleep(1.5)
    snap("sc1")
    print("подложек:", len(w._glass_photos))

    # сверяем: подложка карточки должна совпадать с фоном под ней
    import PIL.Image as I
    img = getattr(w._bg, "last_pil", None)
    rx, ry = w.root.winfo_rootx(), w.root.winfo_rooty()
    bad = 0
    checked = 0
    win_h = w.root.winfo_height()
    for wrap, inner in w._flat_cards:
        if not wrap.winfo_ismapped() or wrap.winfo_width() < 4:
            continue
        top = wrap.winfo_rooty() - ry
        if top < 0 or top + wrap.winfo_height() > win_h:
            continue        # карточка за краем окна - её не видно
        checked += 1
        slot = w._glass_photos.get(str(wrap))
        if slot is None:
            bad += 1
            print("нет подложки у", wrap)
            continue
        x = wrap.winfo_rootx() - rx
        y = wrap.winfo_rooty() - ry
        want = te.blend_pil(img, (x, y, wrap.winfo_width(), wrap.winfo_height()),
                            w.C["border"], 30)
        got = slot[1]
        if (got.width(), got.height()) != want.size:
            bad += 1
            print("размер не совпал", wrap)
    print(f"карточек проверено: {checked}, ошибок: {bad}")
    time.sleep(0.3)
    w.root.quit()


threading.Thread(target=drive, daemon=True).start()
console_ui.run()
print("DONE")
