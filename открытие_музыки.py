# -*- coding: utf-8 -*-
"""
Открытие музыки не должно вешать Арсенал.

Раньше голосовая команда «открой музыку» ждала появления окна клиента
до 15 секунд, а слух в это время стоял - со стороны это выглядело как
зависание. Здесь проверяем, что команда возвращается сразу и что
запуск защищён от двойного нажатия.
Запуск:  python тест/открытие_музыки.py
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
import music

всего = 0
ошибок = 0


def проверка(название, условие, подробно=""):
    global всего, ошибок
    всего += 1
    if условие:
        print(f"OK   {название}")
    else:
        ошибок += 1
        print(f"СБОЙ {название}" + (f" - {подробно}" if подробно else ""))


путь_программы = r"C:\Apps\Яндекс Музыка.exe"
запуски = []

music.app_path = lambda kind=None: путь_программы
настоящий_isfile = os.path.isfile
os.path.isfile = lambda p: True if p == путь_программы else настоящий_isfile(p)

# музыка не запущена - окна нет
music.find_app = lambda kind=None: None
music._открыть_программу = lambda путь: (запуски.append(путь), True)[1]

# --- без ожидания: команда возвращается сразу ---
начало = time.perf_counter()
итог = music.launch(wait=False)
длилось = time.perf_counter() - начало
проверка("запуск без ожидания вернул успех", итог is True)
проверка("запуск без ожидания не ждёт окна", длилось < 0.5,
         f"{длилось*1000:.0f} мс")
проверка("программа действительно запущена", запуски == [путь_программы],
         str(запуски))

# --- повторный запуск не запускает вторую копию ---
запуски.clear()
music.launch(wait=False)
music.launch(wait=False)
проверка("две команды подряд не открывают два клиента", len(запуски) == 2,
         str(запуски))

# --- если музыка уже открыта, ничего не запускаем и окно не трогаем ---
запуски.clear()
поднятий = []
music.find_app = lambda kind=None: {"kind": "standard", "pid": 5,
                                    "exe": путь_программы, "hwnd": 1}
music._raise_window = lambda hwnd: поднятий.append(hwnd) or True
проверка("уже открытая музыка - успех", music.launch() is True)
проверка("второй клиент не запускается", запуски == [])
проверка("окно музыки не прыгает на передний план", поднятий == [],
         str(поднятий))

# --- неизвестный путь: честная причина, без ожидания ---
music.find_app = lambda kind=None: None
music.app_path = lambda kind=None: ""
начало = time.perf_counter()
итог = music.launch(wait=False)
длилось = time.perf_counter() - начало
проверка("без известного пути запуск отказывает", итог is False)
проверка("и объясняет причину", bool(music.last_reason()),
         music.last_reason())
проверка("отказ тоже мгновенный", длилось < 0.5, f"{длилось*1000:.0f} мс")

# --- голосовая команда открытия музыки не блокирует слух ---
import main
music.app_path = lambda kind=None: путь_программы
запуски.clear()
начало = time.perf_counter()
main._handle_open("арсенал открой яндекс музыку")
длилось = time.perf_counter() - начало
проверка("команда «открой музыку» возвращается сразу", длилось < 0.5,
         f"{длилось*1000:.0f} мс")
проверка("и при этом запускает клиент", len(запуски) == 1, str(запуски))

# --- когда путь неизвестен, пробуем открыть музыку средствами Windows ---
попыток = []
music.app_path = lambda kind=None: ""
music.find_app = lambda kind=None: None
music._открыть_через_windows = lambda: (попыток.append(1), True)[1]
проверка("без известного пути пробуем открыть через Windows",
         music.launch(wait=False) is True and попыток == [1], str(попыток))

попыток.clear()
music._открыть_через_windows = lambda: (попыток.append(1), False)[1]
проверка("если и Windows не смог - честный отказ",
         music.launch(wait=False) is False and попыток == [1])
проверка("и причина называет выбранную программу",
         music.APP_TITLES[music.chosen_app()] in music.last_reason(),
         music.last_reason())

# --- индекс установленных программ тоже источник пути ---
import indexer
настоящий_резолв = indexer.resolve_app
indexer.resolve_app = lambda target, threshold=72: (
    {"target": путь_программы, "kind": "file", "priority": 80}, 90)
from importlib import reload
try:
    reload(music)                    # начинаем с чистого модуля
    настоящая_настройка = music._cfg_get
    # os.path.isfile подменён выше только для нашего пути, поэтому
    # обычные папки установки отдают пусто
    music._cfg_get = lambda key, default="": ""
    music.STANDARD_PLACES = (("LOCALAPPDATA", "нет\\такого.exe"),)
    music.SUN_PLACES = (("LOCALAPPDATA", "нет\\такого.exe"),)
    найденный = music._путь_из_индексатора()
    найденный_полный = music.app_path("standard")
    проверка("путь берётся из списка установленных программ",
             найденный == путь_программы, repr(найденный))
    проверка("app_path тоже доходит до индекса",
             найденный_полный == путь_программы, repr(найденный_полный))
finally:
    indexer.resolve_app = настоящий_резолв
    reload(music)                    # возвращаем модуль как был

# ==================== СТАНДАРТ ИЗ MICROSOFT STORE ====================
# Магазинное приложение лежит в WindowsApps и по пути НЕ открывается:
# Windows отвечает «Это приложение не может быть открыто». Именно так
# «Стандарт» и не открывался. Открывать нужно по идентификатору.
reload(music)
путь_магазина = (r"C:\Program Files\WindowsApps\YandexMusic.YandexMusicMusicApp"
                 r"_1.0.0.0_x64__8wekyb3d8bbwe\y.music.exe")
print()
проверка("магазинное приложение узнаётся по пути",
         music._путь_в_магазине(путь_магазина) is True)
проверка("обычное приложение магазинным не считается",
         music._путь_в_магазине(r"C:\Users\Me\AppData\Local\Programs"
                                r"\YandexMusic\Яндекс Музыка.exe") is False)

запомнено = {}
music.IS_WINDOWS = True          # проверяем путь Windows-логики
music._cfg_get = lambda key, default="": {
    "music_app": "standard",
    "music_exe_standard": путь_магазина,
    "music_aumid_standard": "",
}.get(key, default)
music._cfg_set = lambda key, value: запомнено.__setitem__(key, value)
проверка("выбранный «Стандарт» определяется как магазинный",
         music.is_store_app("standard") is True)

открытия = []
music._shell_execute = lambda адрес: (открытия.append(адрес), True)[1]
music._powershell = lambda скрипт, ждать=15: (
    "YandexMusic.YandexMusicMusicApp_8wekyb3d8bbwe!App")
итог = music._запустить_магазинную()
проверка("магазинная музыка открывается по идентификатору", итог is True)
проверка("идентификатор подставлен правильно",
         открытия == ["shell:AppsFolder\\"
                      "YandexMusic.YandexMusicMusicApp_8wekyb3d8bbwe!App"],
         str(открытия))
проверка("идентификатор запомнен",
         запомнено.get("music_aumid_standard")
         == "YandexMusic.YandexMusicMusicApp_8wekyb3d8bbwe!App",
         str(запомнено))

# если Windows не дала открыть первым способом - пробуем следующий
reload(music)
music.IS_WINDOWS = True
music._cfg_get = lambda key, default="": {
    "music_app": "standard",
    "music_aumid_standard": "Семья!App",
}.get(key, default)
music._cfg_set = lambda key, value: None
music._shell_execute = lambda адрес: False
запуски_проводника = []
import subprocess as _sub

class _ФейкPopen:
    def __init__(self, cmd, **kwargs):
        запуски_проводника.append(cmd)


_настоящий_popen = _sub.Popen
_sub.Popen = _ФейкPopen
try:
    проверка("если первый способ отказал - открываем через проводник",
             music._запустить_магазинную() is True
             and запуски_проводника
             and "shell:AppsFolder\\Семья!App" in запуски_проводника[0],
             str(запуски_проводника))
finally:
    _sub.Popen = _настоящий_popen

# и самое главное: голосовая команда «открой яндекс музыку» на магазинной
# версии не пытается открывать файл из WindowsApps
reload(music)
import main as _main
reload(_main)
сказано = []
_main._say = lambda text: сказано.append(text)
музыка_music = sys.modules["music"]
музыка_music.IS_WINDOWS = True
музыка_music.app_path = lambda kind=None: путь_магазина
музыка_music.find_app = lambda kind=None: None
музыка_music.chosen_app = lambda: "standard"
открытия.clear()
музыка_music._shell_execute = lambda адрес: (открытия.append(адрес), True)[1]
музыка_music._powershell = lambda скрипт, ждать=15: "Семья!App"
# main импортирует music внутри обработчика, поэтому кладём подмену в
# sys.modules - её возьмёт обычный import.
настоящий_модуль = sys.modules["music"]
try:
    sys.modules["music"] = музыка_music
    _main._handle_open("открой яндекс музыку")
finally:
    sys.modules["music"] = настоящий_модуль
проверка("команда на магазинной версии открывает её по идентификатору",
         открытия == ["shell:AppsFolder\\Семья!App"], str(открытия))
проверка("и говорит «Сделано, сэр.»", сказано == [_main.DONE], str(сказано))

# --- имя пакета из пути и лаунчер ---
reload(music)
проверка("имя пакета берётся из пути",
         music._пакет_магазина(
             r"C:\Program Files\WindowsApps\A025C540.Yandex.Music_4.54.8517.0"
             r"_x64__vfvw9svesycw6\Y.Music.exe")
         == "A025C540.Yandex.Music_4.54.8517.0_x64__vfvw9svesycw6",
         music._пакет_магазина(
             r"C:\Program Files\WindowsApps\A025C540.Yandex.Music_4.54.8517.0"
             r"_x64__vfvw9svesycw6\Y.Music.exe"))
проверка("у обычной программы имени пакета нет",
         music._пакет_магазина(r"C:\Apps\Яндекс Музыка.exe") == "")

# --- заставка «загрузка» не считается открытой программой ---
проверка("окно «Загрузка» - это заставка",
         music.is_splash({"title": "Загрузка"}) is True)
проверка("английская заставка тоже узнаётся",
         music.is_splash({"title": "Loading..."}) is True)
проверка("работающая музыка заставкой не считается",
         music.is_splash({"title": "Яндекс Музыка — Моя волна"}) is False)
проверка("«Загрузка трека» - это уже работа",
         music.is_splash({"title": "Загрузка трека"}) is False)
проверка("пустое окно заставкой не считается",
         music.is_splash({"title": ""}) is False)

# --- самое важное: застрявшая заставка не блокирует запуск ---
reload(music)
music.IS_WINDOWS = True
запусков_магазина = []
music._запустить_магазинную = lambda: (запусков_магазина.append(1), True)[1]
music.find_app = lambda kind=None: {"kind": "standard", "pid": 1, "hwnd": 2,
                                    "exe": путь_магазина, "title": "Загрузка"}
music.chosen_app = lambda: "standard"
проверка("если висит заставка - запускаем заново, а не молчим",
         music.launch(kind="standard", wait=False) is True
         and запусков_магазина == [1], str(запусков_магазина))

запусков_магазина.clear()
music.find_app = lambda kind=None: {"kind": "standard", "pid": 1, "hwnd": 2,
                                    "exe": путь_магазина,
                                    "title": "Яндекс Музыка"}
проверка("работающую музыку повторно не запускаем",
         music.launch(kind="standard", wait=False) is True
         and запусков_магазина == [], str(запусков_магазина))

# --- отчёт для кнопки «Проверить режим музыки» ---
reload(music)
music.IS_WINDOWS = False
music._cfg_set = lambda key, value: None      # чтобы не писать в настройки
проверка("имя пакета берётся из полного пути (ещё раз, после reload)",
         music._пакет_магазина(путь_магазина).startswith("YandexMusic."),
         repr(music._пакет_магазина(путь_магазина)))
music._cfg_get = lambda key, default="": {
    "music_app": "standard",
    "music_exe_standard": путь_магазина,
}.get(key, default)
music.detect_apps = lambda: []
отчёт = music.check_report("standard")
проверка("отчёт называет версию из магазина",
         "Microsoft Store" in отчёт, отчёт.replace("\n", " | ")[:140])
проверка("отчёт называет имя пакета",
         "YandexMusic.YandexMusicMusicApp" in отчёт, отчёт.replace("\n", " | "))
проверка("отчёт говорит про идентификатор приложения",
         "Идентификатор приложения" in отчёт)
проверка("отчёт говорит, что программа не запущена",
         "не запущена" in отчёт)

# ============ «ОТКРОЙ МУЗЫКУ», КОГДА ОНА УЖЕ РАБОТАЕТ ============
# Главное требование: если Яндекс Музыка уже запущена, команда должна
# показать её окно. Раньше в этом случае Арсенал молча ничего не делал.
reload(music)
music.IS_WINDOWS = True
music._cfg_get = lambda key, default="": {
    "music_app": "standard",
    "music_exe_standard": путь_магазина,
}.get(key, default)
music._cfg_set = lambda key, value: None

работает = {"kind": "standard", "pid": 10, "hwnd": 500,
            "exe": путь_магазина, "name": "y.music.exe",
            "title": "Яндекс.Музыка", "web": False}
music.find_app = lambda kind=None: dict(работает)
поднятые_окна = []
music._raise_window = lambda hwnd: (поднятые_окна.append(hwnd), True)[1]
активаций = []
music._активировать_магазинную = lambda: (активаций.append(1), True)[1]

проверка("команда «открой музыку» поднимает окно уже работающей программы",
         music.launch(wait=False, activate=True) is True)
проверка("для магазинной версии окно поднимает Windows",
         активаций == [1] and поднятые_окна == [],
         f"активаций={активаций}, окон={поднятые_окна}")

# обычная программа (Солнышко) - поднимаем окно напрямую
поднятые_окна.clear()
активаций.clear()
music.find_app = lambda kind=None: dict(работает, kind="sun", exe="",
                                       name="PulseSync.exe")
проверка("у обычной программы окно поднимается напрямую",
         music.launch(kind="sun", wait=False, activate=True) is True
         and поднятые_окна == [500], f"окон={поднятые_окна}")

# а обычный вызов (проверка статуса) окно не трогает
поднятые_окна.clear()
активаций.clear()
music.find_app = lambda kind=None: dict(работает, kind="sun", exe="",
                                       name="PulseSync.exe")
проверка("без просьбы окно не выдёргивается",
         music.launch(kind="sun", wait=False) is True
         and поднятые_окна == [] and активаций == [],
         f"окон={поднятые_окна}, активаций={активаций}")

# окно находим и по заголовку - если процесс опознать не удалось
reload(music)
music.IS_WINDOWS = True
music._cfg_get = lambda key, default="": {"music_app": "standard"}.get(key, default)
music._cfg_set = lambda key, value: None
music.find_app = lambda kind=None: None
music._all_windows = lambda: [(777, 42, "Яндекс.Музыка")]
music._proc_info = lambda pid: ("y.music.exe",
                                r"C:\Program Files\WindowsApps\A025C540."
                                r"Yandex.Music_1.0_x64__vfvw9svesycw6\Y.Music.exe")
поднятые_окна.clear()
music._raise_window = lambda hwnd: (поднятые_окна.append(hwnd), True)[1]
проверка("окно музыки находится по заголовку «Яндекс.Музыка»",
         music.activate("standard") is True and поднятые_окна == [777],
         f"окон={поднятые_окна}")

# чужой клиент не трогаем: выбрано «Солнышко», а открыт «Стандарт»
reload(music)
music.IS_WINDOWS = True
music._cfg_get = lambda key, default="": {"music_app": "sun"}.get(key, default)
music._cfg_set = lambda key, value: None
music.find_app = lambda kind=None: None
music._all_windows = lambda: [(888, 43, "Яндекс.Музыка")]
music._proc_info = lambda pid: ("y.music.exe",
                                r"C:\Program Files\WindowsApps\A025C540."
                                r"Yandex.Music_1.0_x64__vfvw9svesycw6\Y.Music.exe")
поднятые_окна.clear()
music._raise_window = lambda hwnd: (поднятые_окна.append(hwnd), True)[1]
music.activate("sun")
проверка("выбрано «Солнышко» - окно «Стандарта» не поднимаем",
         поднятые_окна == [], f"окон={поднятые_окна}")

# если поднять не удалось - честная причина, а не тишина
reload(music)
music.IS_WINDOWS = True
music.find_app = lambda kind=None: None
music._all_windows = lambda: []
music._активировать_магазинную = lambda: False
music._aumid_магазинной = lambda: ""
проверка("нечем поднимать окно - возвращаем отказ",
         music.activate("standard") is False)
проверка("и объясняем причину", bool(music.last_reason()),
         music.last_reason())

os.path.isfile = настоящий_isfile
print(f"\nПроверок: {всего}, ошибок: {ошибок}")
sys.exit(1 if ошибок else 0)
