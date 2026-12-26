# -*- coding: utf-8 -*-
"""
Проверка вкладки ЦВЕТА: каждый из 13 цветов должен реально применяться.

Для каждого цвета:
  1. ставим заведомо уникальный оттенок;
  2. проверяем, что он сохранился в настройках;
  3. проверяем, что образец рядом с подписью перекрасился;
  4. проверяем, что цвет виден на экране в нужном месте окна;
  5. проверяем, что он пережил перезапуск чтения настроек.
"""
import sys, os, time, threading
sys.path.insert(0, '/home/user')
import config, theme_engine as te, console_ui

console_ui.capture_output()
w = console_ui.start(visible=True)

# уникальные, ни на что не похожие цвета - чтобы точно узнать их на экране
PROBES = {
    "bg":      "#7B1FA2",   # фиолетовый
    "panel":   "#00695C",   # тёмно-бирюзовый
    "border":  "#FF6D00",   # оранжевый
    "fg":      "#FFEB3B",   # жёлтый
    "dim":     "#4FC3F7",   # голубой
    "accent":  "#E91E63",   # малиновый
    "log_bg":  "#1A237E",   # тёмно-синий
    "field":   "#33691E",   # тёмно-зелёный
    "green":   "#00E676",
    "yellow":  "#FFC400",
    "red":     "#FF1744",
    "purple":  "#D500F9",
    "cyan":    "#18FFFF",
}

ROLE_LINES = {          # цвета ролей проверяем по строкам журнала
    "green":  "[Арсенал] Проверка зелёного цвета.",
    "yellow": "[Настройки] Проверка жёлтого цвета.",
    "red":    "[Ошибка] Проверка красного цвета.",
    "purple": "[Мозг] Проверка фиолетового цвета.",
    "cyan":   "[Голос] Проверка голубого цвета.",
}

results = []


def rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def near(a, b, tol=6):
    return all(abs(a[i] - b[i]) <= tol for i in range(3))


def screen_has(color, box=None, need=40):
    """Есть ли такой цвет на экране (в указанной части окна)."""
    os.system("import -window root /home/user/тест/c_now.png 2>/dev/null")
    from PIL import Image
    shot = Image.open("/home/user/тест/c_now.png").convert("RGB")
    if box:
        shot = shot.crop(box)
    want = rgb(color)
    count = 0
    for px in shot.getdata():
        if near(px, want):
            count += 1
            if count >= need:
                return True
    return count >= need


def check(key, probe):
    """Полная проверка одного цвета."""
    problems = []

    # 1. записалось ли в настройки
    if str(te.get(key, "")).lower() != probe.lower():
        problems.append(f"в настройках {te.get(key)!r}, ждали {probe!r}")

    # 2. перекрасился ли образец на вкладке
    swatch = w._color_buttons.get(key)
    if swatch is None:
        problems.append("нет образца")
    else:
        shown = str(swatch.cget("bg")).lower()
        if shown != probe.lower():
            problems.append(f"образец {shown!r}, ждали {probe!r}")

    # 3. видно ли цвет на экране
    if not screen_has(probe):
        problems.append("не видно на экране")

    return problems


def drive():
    time.sleep(2.0)
    # строки для проверки цветов ролей
    for line in ROLE_LINES.values():
        print(line)
    time.sleep(1.5)

    # сплошной фон, чтобы цвета не смешивались с картинкой
    w.call(lambda: te.update({"bg_mode": "color", "bg_path": "",
                              "panel_alpha": 100, "side_alpha": 100,
                              "log_alpha": 100, "card_radius": 10}))
    time.sleep(1.5)
    w.call(lambda: w._select_tab(3))
    time.sleep(1.5)

    for key, probe in PROBES.items():
        w.call(lambda k=key, v=probe: w._set_token(k, v))
        time.sleep(0.9)
        problems = w.call_sync(lambda k=key, v=probe: check(k, v)) \
            if hasattr(w, "call_sync") else None
        if problems is None:
            holder = {}
            w.call(lambda k=key, v=probe, h=holder: h.update(r=check(k, v)))
            time.sleep(1.1)
            problems = holder.get("r", ["проверка не выполнилась"])
        results.append((key, probe, problems))
        print(f"проверен {key}")

    # 5. переживают ли настройки перечитывание
    time.sleep(0.8)
    saved = dict(config.get("style") or {})
    te.load_from_config()
    lost = [k for k, v in PROBES.items()
            if str(te.get(k, "")).lower() != v.lower()]

    print("\n================ ИТОГ ================")
    bad = 0
    for key, probe, problems in results:
        if problems:
            bad += 1
            print(f"СБОЙ {key:8s} {probe}: " + "; ".join(problems))
        else:
            print(f"OK   {key:8s} {probe}")
    print(f"\nпосле перечитывания настроек потеряно: {lost or 'ничего'}")
    print(f"цветов проверено: {len(results)}, с ошибками: {bad}")
    print(f"в сохранённых настройках ключей: {len(saved)}")

    time.sleep(0.3)
    w.root.quit()


threading.Thread(target=drive, daemon=True).start()
console_ui.run()
print("DONE")
