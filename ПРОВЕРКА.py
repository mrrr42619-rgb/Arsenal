# -*- coding: utf-8 -*-
"""
ПРОВЕРКА.py - показывает, какие файлы обновлены, а какие остались старыми.
Положите рядом с main.py и запустите:  python ПРОВЕРКА.py
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# файл -> строка-маркер, которая есть ТОЛЬКО в новой версии
CHECKS = [
    ("gigachat_api.py", "BUILTIN_KEY", "нейросеть GigaChat"),
    ("brain.py", "_ask_gigachat", "подключение нейросети + быстрые факты"),
    ("brain.py", "_FAST_FACTS", "база мгновенных ответов"),
    ("brain.py", "_shorten", "краткие ответы"),
    ("silero_voice.py", "russian_text", "числа словами в голосе"),
    ("russian_text.py", "гот+ов", "ударения"),
    ("listener.py", "arm_listen_banner", "одна надпись 'Слушаю...'"),
    ("listener.py", "_speak_silero", "мужской офлайн-голос"),
    ("main.py", "arm_listen_banner", "цикл без спама в консоль"),
    ("main.py", "_REPLY_COUNTER", "счётчик ответов"),
    ("config.py", "KNOWN_WAKE_VARIANTS", "настройки и слово активации"),
    ("config.py", "THEMES", "темы оформления"),
    ("config.py", "add_custom_word", "свои слова активации"),
    ("console_ui.py", "ArsenalWindow", "окно управления"),
    ("console_ui.py", "_build_words_tab", "вкладки Вид и Слова"),
    ("main.py", "console_ui", "запуск окна"),
    ("indexer.py", "_quiet", "чужие логи не лезут в консоль"),
    ("console_ui.py", "_select_tab", "ровные вкладки"),
    ("theme_engine.py", "DEFAULT_STYLE", "движок оформления"),
    ("theme_engine.py", "class Background", "фон картинкой, GIF и видео"),
    ("theme_engine.py", "PRESETS", "готовые темы"),
    ("console_ui.py", "_build_style_tab", "вкладка «Стиль»"),
    ("console_ui.py", "class RoundBox", "скруглённые карточки"),
    ("console_ui.py", "_paint_glass", "полупрозрачные панели поверх фона"),
    ("console_ui.py", "class ShapeButton", "кнопки нужной формы и высоты"),
    ("console_ui.py", "_no_wheel", "колесо мыши не сбивает настройки"),
    ("theme_engine.py", "ALPHA_FIELDS", "прозрачность панели и журнала"),
    ("console_ui.py", "class LogView", "журнал, сквозь который виден фон"),
    ("console_ui.py", "_smooth", "плавная настройка без рывков"),
    ("theme_engine.py", "def blend_pil", "быстрая отрисовка прозрачности"),
    ("console_ui.py", "_flat_cards", "прозрачность при прямых углах"),
    ("console_ui.py", "_scrolled", "фон не съезжает при прокрутке"),
    ("console_ui.py", "lightcolor=field", "без светлых полос у ttk"),
    ("console_ui.py", "_wheel_scroll", "плавная прокрутка колесом"),
    ("theme_engine.py", "layer_for", "быстрая перерисовка при прокрутке"),
    ("console_ui.py", "keep_wall", "фон журнала не съезжает"),
    ("console_ui.py", "_repaint_now", "фон правой панели не съезжает"),
    ("indexer.py", "_launch_as_admin", "запуск программ от администратора"),
    ("silero_voice.py", "VOICE_TITLES", "выбор из пяти голосов"),
    ("config.py", '"style"', "хранение своего оформления"),
]

print("=" * 60)
print("  ПРОВЕРКА ФАЙЛОВ АРСЕНАЛА")
print("=" * 60)
print(f"Папка: {HERE}\n")

missing_files = []
old_files = set()
ok = 0

for filename, marker, what in CHECKS:
    path = os.path.join(HERE, filename)
    if not os.path.exists(path):
        print(f"[НЕТ ФАЙЛА] {filename:<18} - {what}")
        missing_files.append(filename)
        continue
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as handle:
            text = handle.read()
    except Exception as exc:
        print(f"[ОШИБКА]    {filename:<18} - {exc}")
        continue
    if marker in text:
        print(f"[ОК]        {filename:<18} - {what}")
        ok += 1
    else:
        print(f"[СТАРЫЙ]    {filename:<18} - НЕТ: {what}")
        old_files.add(filename)

print("\n" + "=" * 60)

if old_files or missing_files:
    print("  НУЖНО ЗАМЕНИТЬ ФАЙЛЫ:")
    for name in sorted(old_files | set(missing_files)):
        print(f"     - {name}")
    print("\n  Скачайте их заново и положите в эту папку,")
    print("  заменив старые (согласиться на замену).")
else:
    print(f"  ВСЁ ОБНОВЛЕНО ({ok} проверок пройдено)")

# --- что доступно для фона окна ---
print("=" * 60)
print("\nВозможности оформления...")
sys.path.insert(0, HERE)
try:
    import theme_engine
    print(f"  Сборка оформления:   {getattr(theme_engine, 'VERSION', '1 (старая!)')}")
    caps = theme_engine.capabilities()
    print("  Картинки и GIF: " + ("да" if caps["gif"]
                                  else "нет - выполните: pip install pillow"))
    print("  Видео на фоне:  " + ("да" if caps["video"]
                                  else "нет - выполните: pip install opencv-python"))
    print(f"  Настроек оформления: {len(theme_engine.DEFAULT_STYLE)}")
    print(f"  Стилей кнопок:       {len(theme_engine.BUTTON_STYLES)}")
    print(f"  Тем (включая свои):  {len(theme_engine.all_presets())}")
except Exception as exc:
    print(f"  theme_engine.py не работает: {exc}")

# --- живая проверка нейросети ---
print("=" * 60)
print("\nПроверяю нейросеть...")
sys.path.insert(0, HERE)
try:
    import gigachat_api
    if not gigachat_api.available():
        print("  Ключ не найден или квота исчерпана.")
    else:
        answer = gigachat_api.ask([
            {"role": "system", "content": "Отвечай одним коротким предложением."},
            {"role": "user", "content": "Чему равна сумма углов треугольника?"},
        ])
        if answer:
            print(f"  РАБОТАЕТ. Ответ: {answer}")
            report = gigachat_api.usage_report()
            print(f"  Токенов израсходовано: {report['spent']}, "
                  f"осталось ~{report['left']}")
        else:
            print("  Нейросеть не ответила (проверьте интернет).")
except Exception as exc:
    print(f"  gigachat_api.py не работает: {exc}")

# --- погода и свежесть файлов ---
print("=" * 60)
print("\nПроверяю погоду...")
try:
    import weather

    # Сначала смотрим, не остался ли старый skills.py: он не знает
    # про модуль погоды, и тогда ответ всегда будет «не удалось».
    try:
        with open(os.path.join(HERE, "skills.py"), encoding="utf-8") as f:
            skills_text = f.read()
        if "import weather" not in skills_text:
            print("  ВНИМАНИЕ: skills.py старый - он не знает про weather.py.")
            print("  Скопируйте файл skills.py заново, иначе погода")
            print("  работать не будет.")
        else:
            print("  skills.py связан с модулем погоды: да")
    except Exception:
        pass

    print(f"  Городов России в памяти: {len(weather.RU_CITIES)}")

    работают = []
    lat, lon = weather.RU_CITIES[weather.DEFAULT_CITY]
    for название, вызов in (
            ("Open-Meteo", lambda: weather._from_open_meteo(lat, lon)),
            ("Met.no", lambda: weather._from_metno(lat, lon)),
            ("wttr.in", lambda: weather._from_wttr(weather.DEFAULT_CITY))):
        try:
            вызов()
            работают.append(название)
        except Exception as exc:
            print(f"  не отвечает {название}: {type(exc).__name__}")
    if работают:
        print(f"  Источники погоды на связи: {', '.join(работают)}")
        print("  Ответ:", weather.describe())
    else:
        print("  НИ ОДИН источник погоды недоступен.")
        print("  Проверьте интернет или брандмауэр: программа обращается")
        print("  к api.open-meteo.com, api.met.no и wttr.in")
except Exception as exc:
    print(f"  weather.py не работает: {exc}")

print("\nГотово.")
