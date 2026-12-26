# -*- coding: utf-8 -*-
"""Проверка переключателя двух Яндекс Музык (Солнышко / Стандарт).

Запуск:  python тест/музыка.py
"""
import os
import sys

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


def хвост(путь):
    """Имя файла из windows-пути (работает и на Linux)."""
    return путь.replace("\\", "/").rsplit("/", 1)[-1]


def сохранить_настройки():
    return {
        "music_app": config.get("music_app"),
        "music_exe_sun": config.get("music_exe_sun"),
        "music_exe_standard": config.get("music_exe_standard"),
        "music_hard_sun": config.get("music_hard_sun"),
        "music_hard_standard": config.get("music_hard_standard"),
    }


def вернуть_настройки(снимок):
    for ключ, значение in снимок.items():
        config.set_value(ключ, значение, notify=False)


снимок = сохранить_настройки()

try:
    # --- названия и значения по умолчанию ---
    проверка("две программы с нужными названиями",
             music.APP_TITLES == {"sun": "Солнышко", "standard": "Стандарт"},
             str(music.APP_TITLES))
    проверка("первое название - Солнышко",
             list(music.APP_TITLES.values())[0] == "Солнышко")

    # --- выбор программы ---
    config.set_value("music_app", "standard", notify=False)
    проверка("по умолчанию выбран Стандарт", music.chosen_app() == "standard",
             music.chosen_app())
    проверка("можно выбрать Солнышко", music.set_app("sun") is True)
    проверка("выбор запомнился", music.chosen_app() == "sun", music.chosen_app())
    проверка("выбор записан в настройки", config.get("music_app") == "sun",
             str(config.get("music_app")))
    проверка("мусорное значение отклонено", music.set_app("ерунда") is False)
    проверка("после отказа выбор цел", music.chosen_app() == "sun",
             music.chosen_app())
    проверка("можно вернуться к Стандарту",
             music.set_app("standard") and music.chosen_app() == "standard")

    # --- раскладка по приметам пути ---
    приметы_солнышка = [
        r"C:\Users\Я\AppData\Local\Programs\PulseSync\PulseSync.exe",
        r"C:\Mods\YandexMusicModClient\Яндекс Музыка.exe",
        r"D:\Luna\Яндекс Музыка.exe",
    ]
    for путь in приметы_солнышка:
        проверка(f"как Солнышко: {хвост(путь)}",
                 music._looks_like_sun(путь.lower()), путь)

    приметы_стандарта = [
        r"C:\Users\Я\AppData\Local\Programs\YandexMusic\Яндекс Музыка.exe",
        r"C:\Program Files\WindowsApps\YandexMusic_1.0\Яндекс Музыка.exe",
    ]
    for путь in приметы_стандарта:
        проверка(f"как Стандарт: {хвост(путь)}",
                 music._looks_like_standard(путь.lower()), путь)

    проверка("обычный путь ни к чему не привязан",
             not music._looks_like_sun(r"d:\music\player.exe")
             and not music._looks_like_standard(r"d:\music\player.exe"))

    # --- раскладка пары программ ---
    пара = [
        {"pid": 1, "exe": r"C:\Users\Я\AppData\Local\Programs\YandexMusic\Яндекс Музыка.exe"},
        {"pid": 2, "exe": r"C:\Users\Я\AppData\Local\Programs\PulseSync\PulseSync.exe"},
    ]
    config.set_value("music_exe_sun", "", notify=False)
    config.set_value("music_exe_standard", "", notify=False)
    разложено = music._assign_kinds([dict(п) for п in пара])
    вид = {п["kind"]: хвост(п["exe"]) for п in разложено}
    проверка("мод опознан как Солнышко", вид.get("sun") == "PulseSync.exe", str(вид))
    проверка("обычный клиент опознан как Стандарт",
             вид.get("standard") == "Яндекс Музыка.exe", str(вид))
    проверка("пути запомнились",
             "pulsesync" in (config.get("music_exe_sun") or "").lower(),
             str(config.get("music_exe_sun")))

    # --- запомненный путь важнее примет ---
    config.set_value("music_exe_sun",
                     r"C:\Users\Я\AppData\Local\Programs\YandexMusic\Яндекс Музыка.exe",
                     notify=False)
    config.set_value("music_exe_standard",
                     r"C:\Users\Я\AppData\Local\Programs\PulseSync\PulseSync.exe",
                     notify=False)
    разложено = music._assign_kinds([dict(п) for п in пара])
    вид = {п["kind"]: хвост(п["exe"]) for п in разложено}
    проверка("запомненный путь важнее примет",
             вид.get("sun") == "Яндекс Музыка.exe" and вид.get("standard") == "PulseSync.exe",
             str(вид))

    # --- кнопка «Поменять местами» ---
    config.set_value("music_exe_sun", "c:/a/sun.exe", notify=False)
    config.set_value("music_exe_standard", "c:/b/std.exe", notify=False)
    music.swap_apps()
    проверка("смена мест переставляет пути",
             config.get("music_exe_sun") == "c:/b/std.exe"
             and config.get("music_exe_standard") == "c:/a/sun.exe",
             f"{config.get('music_exe_sun')} / {config.get('music_exe_standard')}")
    music.swap_apps()
    проверка("двойная смена возвращает как было",
             config.get("music_exe_sun") == "c:/a/sun.exe",
             str(config.get("music_exe_sun")))

    # --- поведение, когда музыка не запущена ---
    config.set_value("music_exe_sun", "", notify=False)
    config.set_value("music_exe_standard", "", notify=False)
    if not music.detect_apps():
        проверка("без запущенной музыки программа не найдена",
                 music.find_app() is None)
        проверка("понятная подсказка вместо ошибки",
                 "не запущена" in music.describe().lower(), music.describe())
        проверка("команда честно сообщает о неудаче",
                 music.control("next") is False)
        проверка("is_running говорит «нет»", music.is_running() is False)
    else:
        print("ИНФО музыка запущена - проверки «пустого» случая пропущены")

    # --- команды управления ---
    for команда in ("play_pause", "next", "prev", "stop"):
        проверка(f"команда «{команда}» известна модулю",
                 команда in music.APPCOMMANDS, str(sorted(music.APPCOMMANDS)))
    проверка("неизвестная команда отклонена", music.control("лететь") is False)

    # --- диагностика не падает ---
    import io
    import contextlib

    буфер = io.StringIO()
    try:
        with contextlib.redirect_stdout(буфер):
            music.diagnose()
        проверка("диагностика печатает отчёт без ошибок",
                 "ЯНДЕКС МУЗЫКА" in буфер.getvalue(), буфер.getvalue()[:80])
    except Exception as ошибка:  # pragma: no cover
        проверка("диагностика печатает отчёт без ошибок", False, str(ошибка))

    # --- команда НЕ уходит в чужую программу ---
    только_солнышко = [
        {"pid": 111, "name": "Яндекс Музыка.exe", "exe": r"C:\\Programs\\PulseSync\\PulseSync.exe",
         "hwnd": 1001, "title": "Яндекс Музыка", "kind": "sun", "web": False},
    ]
    настоящий_поиск = music.detect_apps
    настоящая_система = music.IS_WINDOWS
    music.detect_apps = lambda: [dict(п) for п in только_солнышко]
    music.IS_WINDOWS = True          # проверяем логику выбора, а не Windows
    try:
        music.set_app("standard")
        проверка("выбран Стандарт, запущено Солнышко - команда не уходит",
                 music.control("next") is False)
        проверка("и объяснено почему",
                 "не запущена" in music.last_reason().lower()
                 and "Стандарт" in music.last_reason(), music.last_reason())
        проверка("совет про «Поменять местами» виден",
                 "Поменять местами" in music.last_reason(), music.last_reason())
        проверка("музыка в принципе найдена", music.anything_running() is True)
        проверка("в подсказке окна есть предупреждение",
                 "ВНИМАНИЕ" in music.describe(), music.describe())
    finally:
        music.detect_apps = настоящий_поиск
        music.IS_WINDOWS = настоящая_система

    # --- приложение, открытое в браузере, считается обычной версией ---
    пара_с_браузером = [
        {"pid": 1, "name": "browser.exe", "exe": r"C:\\Yandex\\YandexBrowser\\browser.exe",
         "hwnd": 10, "title": "Яндекс.Музыка", "web": True},
        {"pid": 2, "name": "Яндекс Музыка.exe", "exe": r"D:\\PulseSync\\Яндекс Музыка.exe",
         "hwnd": 20, "title": "Яндекс Музыка", "web": False},
    ]
    config.set_value("music_exe_sun", "", notify=False)
    config.set_value("music_exe_standard", "", notify=False)
    разложено = music._assign_kinds([dict(п) for п in пара_с_браузером])
    вид = {п["kind"]: хвост(п["exe"]) for п in разложено}
    проверка("музыка в браузере - это Стандарт",
             вид.get("standard") == "browser.exe", str(вид))
    проверка("а отдельный клиент - Солнышко",
             вид.get("sun") == "Яндекс Музыка.exe", str(вид))

    # --- обнаружение программ: кэш и подсказка «приложение в браузере» ---
    music.forget_detect_cache()
    вызовов = {"процессы": 0, "окна": 0}
    настоящие_процессы = music._music_processes
    настоящие_окна = music._all_windows

    def считающие_процессы():
        вызовов["процессы"] += 1
        return {7: ("яндекс музыка.exe", r"d:\apps\яндекс музыка.exe")}

    def считающие_окна():
        вызовов["окна"] += 1
        return [(70, 7, "Яндекс Музыка")]

    music._music_processes = считающие_процессы
    music._all_windows = считающие_окна
    try:
        первый = music.detect_apps()
        второй = music.detect_apps(use_cache=True)
        проверка("повторный запрос берёт готовый ответ",
                 вызовов["процессы"] == 1 and вызовов["окна"] == 1,
                 str(вызовов))
        проверка("готовый ответ не пустой", bool(первый) and bool(второй),
                 str(второй))
        проверка("готовый ответ - копия, а не тот же список",
                 второй is not первый and второй[0] is not первый[0])
        music.forget_detect_cache()
        music.detect_apps(use_cache=True)
        проверка("после сброса кэша программы ищутся заново",
                 вызовов["процессы"] == 2, str(вызовов))
        запуск_кэш = music.detect_apps(use_cache=True)
        music.anything_running()
        проверка("обычные вызовы идут мимо кэша",
                 вызовов["процессы"] == 3, str(вызовов))
        проверка("после обычного вызова ответ тот же", bool(запуск_кэш))
    finally:
        music._music_processes = настоящие_процессы
        music._all_windows = настоящие_окна
        music.forget_detect_cache()

    # --- открытое в браузере окно помогает узнать «Стандарт» ---
    пара_браузер = [
        {"pid": 1, "name": "browser.exe", "exe": r"C:\Yandex\browser.exe"},
        {"pid": 2, "name": "Яндекс Музыка.exe", "exe": r"D:\PulseSync\Яндекс Музыка.exe"},
    ]
    processes = {1: ("browser.exe", r"c:\yandex\browser.exe"),
                 2: ("яндекс музыка.exe", r"d:\pulsesync\яндекс музыка.exe")}
    windows = [(11, 1, "Яндекс.Музыка"), (22, 2, "Яндекс Музыка")]
    настоящие_инфо = music._proc_info
    настоящие_корень = music._family_root
    настоящие_список = music._music_processes
    настоящие_окна2 = music._all_windows
    настоящая_система = music.IS_WINDOWS
    music._music_processes = lambda: dict(processes)
    music._all_windows = lambda: list(windows)
    music._proc_info = lambda pid: processes.get(pid, ("", ""))
    music._family_root = lambda pid, все: pid
    music.IS_WINDOWS = True
    try:
        найдено = music.detect_apps()
    finally:
        music._proc_info = настоящие_инфо
        music._family_root = настоящие_корень
        music._music_processes = настоящие_список
        music._all_windows = настоящие_окна2
        music.IS_WINDOWS = настоящая_система
        music.forget_detect_cache()
    веб = [п for п in найдено if п.get("pid") == 1]
    проверка("окно браузера попало в список программ", len(веб) == 1, str(найдено))
    проверка("и помечено как приложение в браузере",
             bool(веб) and веб[0].get("web") is True, str(веб))
    проверка("приложение в браузере - это Стандарт",
             bool(веб) and веб[0].get("kind") == "standard", str(веб))
    проверка("а отдельный клиент рядом - Солнышко",
             any(п.get("pid") == 2 and п.get("kind") == "sun" for п in найдено),
             str(найдено))

    # --- «пауза» не должна уходить кодом, который программа не понимает ---
    пара = [
        {"pid": 111, "name": "Яндекс Музыка.exe", "exe": r"C:\\PulseSync\\Я.exe",
         "hwnd": 1001, "title": "Яндекс Музыка", "kind": "sun", "web": False},
        {"pid": 222, "name": "Яндекс Музыка.exe", "exe": r"C:\\YandexMusic\\Я.exe",
         "hwnd": 2002, "title": "Яндекс.Музыка", "kind": "standard", "web": False},
    ]
    настоящий_поиск = music.detect_apps
    настоящие_окна = music._windows_of
    настоящая_система = music.IS_WINDOWS
    настоящее_состояние = music._audio_state
    отправленное = []
    настоящая_отправка = music._send
    настоящий_фокус = music._focus_and_key

    music.detect_apps = lambda: [dict(п) for п in пара]
    music._windows_of = lambda pid: [
        (1001 if pid == 111 else 2002, True, "окно"),
        (9000 + pid, False, ""),            # служебное окно той же программы
    ]
    music.IS_WINDOWS = True
    music._send = lambda hwnd, действие: (отправленное.append((hwnd, действие))
                                          or True)
    try:
        music.set_app("standard")

        # «пауза» и «продолжи» - это одно и то же нажатие кнопки
        music._audio_state = lambda pid, длительность=0.45: None
        отправленное.clear()
        music.control("pause")
        проверка("«пауза» нажимает кнопку «играть/пауза», а не код 47",
                 [д for _, д in отправленное] == ["play_pause"],
                 str(отправленное))
        проверка("и только одно нажатие - иначе пауза сработала бы дважды",
                 len(отправленное) == 1, str(отправленное))
        проверка("нажатие уходит в окно Стандарта",
                 отправленное[0][0] == 2002, str(отправленное))

        отправленное.clear()
        music.control("play")
        проверка("«продолжи» нажимает ту же кнопку",
                 [д for _, д in отправленное] == ["play_pause"],
                 str(отправленное))

        # даже если программа кажется играющей - нажатие всё равно будет
        music._audio_state = lambda pid, длительность=0.45: True
        отправленное.clear()
        проверка("«продолжи» нажимает кнопку, что бы ни показывал микшер",
                 music.control("play") is True and len(отправленное) == 1,
                 str(отправленное))
        проверка("в отчёте сказано про нажатие",
                 "нажал" in music.last_report(), music.last_report())

        music._audio_state = lambda pid, длительность=0.45: False
        отправленное.clear()
        проверка("«пауза» нажимает кнопку, даже если микшер молчит",
                 music.control("pause") is True and len(отправленное) == 1,
                 str(отправленное))

        music._audio_state = lambda pid, длительность=0.45: None

        # соседняя программа не должна получать ничего
        music._audio_state = lambda pid, длительность=0.45: None
        отправленное.clear()
        music.set_app("sun")
        music.control("next")
        проверка("в режиме «Солнышко» команда уходит только в его окно",
                 [h for h, _ in отправленное] == [1001], str(отправленное))
        music.set_app("standard")
        отправленное.clear()
        music.control("next")
        проверка("в режиме «Стандарт» - только в его окно",
                 [h for h, _ in отправленное] == [2002], str(отправленное))
    finally:
        music.detect_apps = настоящий_поиск
        music._windows_of = настоящие_окна
        music.IS_WINDOWS = настоящая_система
        music._audio_state = настоящее_состояние
        music._send = настоящая_отправка
        music._focus_and_key = настоящий_фокус

    # --- «Это и есть выбранная»: доработанный клиент стоит по обычному пути ---
    поверх = [
        {"pid": 777, "name": "яндекс музыка.exe",
         "exe": r"C:\\Users\\Я\\AppData\\Local\\Programs\\YandexMusic\\Яндекс Музыка.exe",
         "hwnd": 7001, "title": "Яндекс Музыка", "kind": "standard", "web": False},
    ]
    настоящий_поиск = music.detect_apps
    music.detect_apps = lambda: [dict(п) for п in поверх]
    config.set_value("music_exe_sun", "", notify=False)
    config.set_value("music_exe_standard",
                     поверх[0]["exe"].lower(), notify=False)
    try:
        music.set_app("sun")
        проверка("по пути мод в папке обычного приложения считается Стандартом",
                 music.find_app("sun") is None)
        ок, сообщение = music.assign_running("sun")
        проверка("кнопка «Это и есть выбранная» закрепляет программу", ок,
                 сообщение)
        проверка("путь записан за Солнышком",
                 config.get("music_exe_sun") == поверх[0]["exe"].lower(),
                 str(config.get("music_exe_sun")))
        проверка("и освобождён у Стандарта",
                 not config.get("music_exe_standard"),
                 str(config.get("music_exe_standard")))
        # теперь та же программа должна опознаваться как Солнышко
        поверх[0].pop("kind", None)
        разложено = music._assign_kinds([dict(п) for п in поверх])
        проверка("после закрепления программа - это Солнышко",
                 разложено[0]["kind"] == "sun", разложено[0]["kind"])
    finally:
        music.detect_apps = настоящий_поиск

    config.set_value("music_exe_sun", "", notify=False)
    config.set_value("music_exe_standard", "", notify=False)
    ок, сообщение = music.assign_running("sun")
    проверка("без запущенной музыки кнопка честно объясняет",
             ок is False and "не вижу" in сообщение.lower(), сообщение)

    # --- запуск нужной программы ---
    config.set_value("music_exe_standard", "", notify=False)
    config.set_value("music_exe_sun", "", notify=False)
    music.set_app("sun")
    проверка("без запомненного пути запуск честно отказывается",
             music.launch(wait=False) is False)
    проверка("и подсказывает, что делать",
             "откройте программу" in music.last_reason().lower(),
             music.last_reason())
    проверка("путь к программе берётся из памяти",
             music.app_path("sun") == "", music.app_path("sun"))

    # --- жёсткий режим и сброс распознавания ---
    проверка("жёсткий режим по умолчанию выключен",
             music.hard_mode("standard") is False)
    music.set_hard_mode(True, "standard")
    проверка("жёсткий режим включается", music.hard_mode("standard") is True)
    проверка("он свой у каждой программы",
             music.hard_mode("sun") is False)
    music.set_hard_mode(False, "standard")
    проверка("и выключается", music.hard_mode("standard") is False)

    config.set_value("music_exe_sun", "c:/a.exe", notify=False)
    config.set_value("music_exe_standard", "c:/b.exe", notify=False)
    music.forget_apps()
    проверка("«Определить заново» стирает запомненные пути",
             not config.get("music_exe_sun") and not config.get("music_exe_standard"),
             f"{config.get('music_exe_sun')} / {config.get('music_exe_standard')}")

    проверка("медиа-клавиши заданы для всех команд",
             all(к in music.MEDIA_KEYS for к in
                 ("play_pause", "next", "prev", "stop")),
             str(sorted(music.MEDIA_KEYS)))

    # --- связка с файлом yandex_music.py (громкость, поиск, что играет) ---
    import yandex_music

    подделка = [
        {"pid": 111, "name": "Яндекс Музыка.exe", "exe": r"C:\\Programs\\PulseSync\\PulseSync.exe",
         "hwnd": 1001, "title": "Солнечный клиент", "kind": "sun"},
        {"pid": 222, "name": "Яндекс Музыка.exe", "exe": r"C:\\Programs\\YandexMusic\\Яндекс Музыка.exe",
         "hwnd": 2002, "title": "Яндекс.Музыка", "kind": "standard"},
    ]
    настоящий = music.detect_apps
    music.detect_apps = lambda: [dict(п) for п in подделка]
    try:
        music.set_app("sun")
        проверка("yandex_music знает выбранное название",
                 yandex_music.current_app_title() == "Солнышко",
                 yandex_music.current_app_title())
        проверка("yandex_music берёт окно Солнышка",
                 yandex_music._chosen_hwnd() == 1001,
                 str(yandex_music._chosen_hwnd()))
        проверка("и его процесс", yandex_music._chosen_pid() == 111,
                 str(yandex_music._chosen_pid()))

        music.set_app("standard")
        проверка("после переключения - окно Стандарта",
                 yandex_music._chosen_hwnd() == 2002,
                 str(yandex_music._chosen_hwnd()))
        проверка("и его процесс", yandex_music._chosen_pid() == 222,
                 str(yandex_music._chosen_pid()))

        # Если открыт только другой клиент, он не принимается за выбранный.
        music.set_app("standard")
        music.detect_apps = lambda: [dict(подделка[0])]
        проверка("один чужой клиент не принимается за выбранный",
                 yandex_music._chosen_app() is None,
                 str(yandex_music._chosen_app()))
        проверка("PID-ы чужого клиента не используются",
                 yandex_music._pids() == set(), str(yandex_music._pids()))

        # Запуск идёт только через music.launch; fallback на общие пути
        # стандартного приложения больше не срабатывает.
        вызовы = []
        настоящее_открытие = music.launch
        music.launch = lambda wait=True: вызовы.append(wait) or False
        try:
            проверка("yandex_music не подменяет выбранный клиент при запуске",
                     yandex_music.launch(wait=False) is False
                     and вызовы == [False], str(вызовы))
        finally:
            music.launch = настоящее_открытие
    finally:
        music.detect_apps = настоящий

    # --- музыкальные команды и запуск не озвучивают подтверждения ---
    import main
    настоящий_управление = main.skills.control_yandex_music
    настоящий_запуск = music.launch
    настоящий_fallback = main.indexer.open_yandex_music_app
    настоящее_действие = music.control
    настоящий_any_running = music.anything_running
    настоящий_поиск_окна = main.skills._find_yandex_music_hwnd
    настоящий_сайт_впереди = main.skills._music_site_is_foreground
    буфер_ответов = list(main._REPLY_BUFFER)
    вызовы_управления = []
    fallback_вызван = []
    try:
        main._REPLY_BUFFER.clear()
        main.skills.control_yandex_music = lambda action: вызовы_управления.append(action) or True
        проверка("команда паузы музыки обрабатывается", main._handle_media_or_music("пауза музыки"))
        проверка("пауза не добавляет голосовой ответ",
                 main._REPLY_BUFFER == [] and вызовы_управления == ["pause"],
                 str(main._REPLY_BUFFER))

        общий_fallback = []
        music.control = lambda action: False
        music.anything_running = lambda: общий_fallback.append("any-running") or False
        main.skills._find_yandex_music_hwnd = lambda: общий_fallback.append("window") or 123
        main.skills._music_site_is_foreground = lambda: общий_fallback.append("web") or True
        проверка("ошибка выбранного клиента не включает общий поиск по окнам",
                 настоящий_управление("next") is False
                 and общий_fallback == [], str(общий_fallback))

        music.launch = lambda: False
        main.indexer.open_yandex_music_app = lambda: fallback_вызван.append(True) or True
        проверка("открытие музыки завершается даже при ошибке запуска",
                 main._handle_open("открой музыку"))
        проверка("запуск не переходит на общий fallback и не говорит вслух",
                 fallback_вызван == [] and main._REPLY_BUFFER == [],
                 f"fallback={fallback_вызван}, ответы={main._REPLY_BUFFER}")
    finally:
        main.skills.control_yandex_music = настоящий_управление
        music.launch = настоящий_запуск
        main.indexer.open_yandex_music_app = настоящий_fallback
        music.control = настоящее_действие
        music.anything_running = настоящий_any_running
        main.skills._find_yandex_music_hwnd = настоящий_поиск_окна
        main.skills._music_site_is_foreground = настоящий_сайт_впереди
        main._REPLY_BUFFER[:] = буфер_ответов

finally:
    вернуть_настройки(снимок)

print()
print(f"Проверок: {всего}, ошибок: {ошибок}")
sys.exit(1 if ошибок else 0)

