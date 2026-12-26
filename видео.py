# -*- coding: utf-8 -*-
"""
Проверка модуля video.py на макете Windows.

Настоящую Windows тут не запустить, поэтому подменяем систему:
делаем вид, что открыты браузеры, играет звук и работает лента
воспроизведения. Так можно проверить всю логику до последней ветки.
"""
import sys, types, time
sys.path.insert(0, '/home/user')
import video

video.IS_WINDOWS = True
video.time = types.SimpleNamespace(sleep=lambda s: None)

мир = {}


def сброс(**kwargs):
    мир.clear()
    мир.update({
        "лента": [],          # записи ленты воспроизведения
        "звук": set(),        # процессы, выводящие звук
        "окна": [],           # (hwnd, pid, заголовок, активное)
        "семьи": {},          # главный процесс -> все его процессы
        "команды": [],        # что нажали
        "пробел": 0,
        "принимает_appcommand": True,
        "только_toggle": False,
    })
    мир.update(kwargs)


class ФейкСессия:
    def __init__(self, ключ):
        self.ключ = ключ

    def _переключить(self, во_что):
        for item in мир["лента"]:
            if item["session"] is self:
                item["playing"] = во_что
                item["status"] = 4 if во_что else 5
        return True


def _лента():
    return list(мир["лента"])


def _команда_ленты(session, action):
    мир["команды"].append(("лента", action))
    if action == "pause":
        return session._переключить(False)
    if action == "play":
        return session._переключить(True)
    сейчас = next(i["playing"] for i in мир["лента"] if i["session"] is session)
    return session._переключить(not сейчас)


def _окна():
    return list(мир["окна"])


def _семьи():
    return dict(мир["семьи"])


def _звук():
    return set(мир["звук"])


def _appcommand(hwnd, cmd):
    мир["команды"].append(("окно", cmd))
    if not мир["принимает_appcommand"]:
        return False
    toggle = cmd == video.APPCOMMAND_PLAY_PAUSE
    if мир["только_toggle"] and not toggle:
        return True          # отправили, но браузер проигнорирует
    for item in мир["лента"]:
        if toggle:
            item["playing"] = not item["playing"]
        else:
            item["playing"] = (cmd == video.APPCOMMAND_PLAY)
    if not мир["лента"]:
        if toggle:
            мир["звук"] = set() if мир["звук"] else {2}
        elif cmd == video.APPCOMMAND_PAUSE:
            мир["звук"] = set()
        else:
            мир["звук"] = {2}
    return True


def _пробел(hwnd):
    мир["пробел"] += 1
    for item in мир["лента"]:
        item["playing"] = not item["playing"]
    if not мир["лента"]:
        мир["звук"] = set() if мир["звук"] else {2}
    return True


video._smtc_sessions = _лента
video._smtc_command = _команда_ленты
video._browser_windows = _окна
video._browser_families = _семьи
video._sounding_pids = _звук
video._send_appcommand = _appcommand
video._press_space = _пробел

итоги = []


def проверка(название, условие, подробности=""):
    итоги.append((название, condition := bool(условие), подробности))
    print(f"{'OK  ' if condition else 'СБОЙ'} {название}"
          + (f" - {подробности}" if подробности and not condition else ""))


# ---------------------------------------------------------------
print("=== 1. Определение состояния ===")

# лента говорит «играет»
сброс(лента=[{"app": "chrome.exe", "playing": True, "status": 4,
              "title": "Клип - YouTube", "session": ФейкСессия("a")}],
      окна=[(11, 100, "Клип - YouTube - Google Chrome", True)],
      семьи={100: {100, 101, 102}})
info = video.find_video()
проверка("лента: видео играет",
         info["found"] and info["playing"] and info["source"] == "лента", str(info))

# лента говорит «пауза»
мир["лента"][0].update(playing=False, status=5)
проверка("лента: видео на паузе", video.state() == "paused", video.state())

# главный сбой прошлой версии: звук идёт из дочернего процесса
сброс(звук={102},                       # звук в служебном процессе
      окна=[(11, 100, "Ролик - YouTube - Chrome", True)],
      семьи={100: {100, 101, 102}})     # окно у главного, 102 - его ребёнок
info = video.find_video()
проверка("звук из дочернего процесса засчитан",
         info["found"] and info["playing"] and info["source"] == "звук", str(info))

# звук чужой программы не должен считаться
сброс(звук={777}, окна=[(11, 100, "Ролик - YouTube", True)],
      семьи={100: {100, 101}})
info = video.find_video()
проверка("чужой звук не путает", info["found"] and not info["playing"], str(info))

# видео на паузе, звука нет - узнаём по заголовку
for заголовок in ("Смешное видео — VK Видео", "Сериал — Rutube",
                  "Стрим — Twitch", "Фильм (1:23:45) — Кинопоиск",
                  "Обзор 12:30 / 40:00 — Дзен"):
    сброс(окна=[(11, 100, заголовок, True)], семьи={100: {100}})
    info = video.find_video()
    проверка(f"по заголовку: {заголовок[:32]}",
             info["found"] and info["source"] == "заголовок", str(info))

# обычная вкладка без видео
сброс(окна=[(11, 100, "Поиск — Google Chrome", True)], семьи={100: {100}})
проверка("обычная вкладка не считается видео", video.state() == "", video.state())

# браузер закрыт
сброс()
проверка("браузера нет - ничего не нашли", not video.find_video()["found"])

print("\n=== 2. Нажатия ===")

def сцена_лента(играет=True):
    сброс(лента=[{"app": "chrome.exe", "playing": играет,
                  "status": 4 if играет else 5, "title": "Ролик — YouTube",
                  "session": ФейкСессия("a")}],
          окна=[(11, 100, "Ролик — YouTube", True)], семьи={100: {100}})

сцена_лента(True)
ok = video.pause()
проверка("пауза, когда играет", ok and not мир["лента"][0]["playing"])

сцена_лента(False)
ok = video.play()
проверка("играть, когда на паузе", ok and мир["лента"][0]["playing"])

сцена_лента(False)
ok = video.pause()
проверка("пауза, когда уже пауза (ничего не жмём)",
         ok and not мир["команды"], str(мир["команды"]))

сцена_лента(True)
ok = video.play()
проверка("играть, когда уже играет (ничего не жмём)",
         ok and not мир["команды"], str(мир["команды"]))

сцена_лента(True)
ok = video.toggle()
проверка("переключить из игры", ok and not мир["лента"][0]["playing"])

сцена_лента(False)
ok = video.toggle()
проверка("переключить из паузы", ok and мир["лента"][0]["playing"])

# ленты нет - работаем через окно
сброс(звук={102}, окна=[(11, 100, "Ролик — YouTube", True)],
      семьи={100: {100, 102}})
ok = video.pause()
проверка("без ленты: пауза через окно", ok and not мир["звук"], str(мир["команды"]))

# браузер понимает только переключатель
сброс(звук={102}, окна=[(11, 100, "Ролик — YouTube", True)],
      семьи={100: {100, 102}}, только_toggle=True)
ok = video.pause()
проверка("браузер принимает только переключатель",
         ok and not мир["звук"], str(мир["команды"]))

# браузер игнорирует медиакнопки - остаётся пробел
сброс(звук={102}, окна=[(11, 100, "Ролик — YouTube", True)],
      семьи={100: {100, 102}}, принимает_appcommand=False)
ok = video.pause()
проверка("запасной путь - пробел", ok and мир["пробел"] == 1,
         f"пробел нажат {мир['пробел']} раз")

# видео нет - честный отказ
сброс()
проверка("нет видео - отказ", video.pause() is False and video.play() is False)

# неизвестное действие
сцена_лента(True)
проверка("неизвестная команда отклонена", video.control("вперёд") is False)

print("\n=== 2б. Состояние неизвестно (видео на сайте, звука нет) ===")
# Именно этот случай не работал: Rutube во вкладке, лента молчит,
# звука нет. Раньше модуль решал «уже на паузе» и молча отвечал
# «готово», ничего не нажав.

сброс(окна=[(11, 100, "Hailuo AI – Бесплатное создание Видео - Яндекс", True)],
      семьи={100: {100}})
info = video.find_video()
проверка("состояние честно помечено как неизвестное",
         info["found"] and info.get("sure") is False, str(info))

сброс(окна=[(11, 100, "Ролик — Rutube", True)], семьи={100: {100}})
ok = video.pause()
проверка("«останови» при неизвестном состоянии реально нажимает",
         ok and (мир["команды"] or мир["пробел"]),
         f"команды={мир['команды']} пробел={мир['пробел']}")

сброс(окна=[(11, 100, "Ролик — Rutube", True)], семьи={100: {100}})
ok = video.play()
проверка("«продолжи» при неизвестном состоянии реально нажимает",
         ok and (мир["команды"] or мир["пробел"]),
         f"команды={мир['команды']} пробел={мир['пробел']}")

# браузер не отвечает на медиакнопки - должен дойти до пробела
сброс(окна=[(11, 100, "Ролик — Rutube", True)], семьи={100: {100}},
      принимает_appcommand=False)
ok = video.pause()
проверка("сайт без медиакнопок: доходит до пробела",
         ok and мир["пробел"] == 1, f"пробел={мир['пробел']}")

# а вот когда состояние ТОЧНО известно - лишний раз не жмём
сцена_лента(False)
ok = video.pause()
проверка("состояние известно: лишнего нажатия нет",
         ok and not мир["команды"] and мир["пробел"] == 0,
         f"команды={мир['команды']}")

print("\n=== 2в. Мультимедийная кнопка (сайты вроде Rutube) ===")
# Плеер не отвечает на команду в окно, но слушает настоящую кнопку
# «пауза» на клавиатуре. Фокус при этом переводить не нужно.
мир_медиа = {"нажато": 0}


def _медиа(code=video.VK_MEDIA_PLAY_PAUSE):
    мир_медиа["нажато"] += 1
    for item in мир["лента"]:
        item["playing"] = not item["playing"]
    if not мир["лента"]:
        мир["звук"] = set() if мир["звук"] else {2}
    return True


video._tap_media_key = _медиа

сброс(звук={102}, окна=[(11, 100, "Ролик — Rutube", True)],
      семьи={100: {100, 102}}, принимает_appcommand=False)
мир_медиа["нажато"] = 0
ok = video.pause()
проверка("медиакнопка останавливает то, что играет",
         ok and мир_медиа["нажато"] >= 1 and not мир["звук"],
         f"медиакнопка={мир_медиа['нажато']} звук={мир['звук']}")

проверка("до пробела дело не дошло - фокус не трогали",
         мир["пробел"] == 0, f"пробел={мир['пробел']}")

# если и медиакнопка не помогла - остаётся пробел
video._tap_media_key = lambda code=0: False
сброс(окна=[(11, 100, "Ролик — Rutube", True)], семьи={100: {100}},
      принимает_appcommand=False)
ok = video.pause()
проверка("когда не помогло ничего - жмём пробел",
         ok and мир["пробел"] == 1, f"пробел={мир['пробел']}")
video._tap_media_key = _медиа

print("\n=== 3. Несколько окон ===")
# играет во второй, свёрнутой вкладке, а активна другая
сброс(звук={202},
      окна=[(11, 100, "Почта — Chrome", True),
            (22, 200, "Клип — YouTube", False)],
      семьи={100: {100}, 200: {200, 202}})
info = video.find_video()
проверка("видео в неактивном окне найдено",
         info["found"] and info["playing"] and info["hwnd"] == 22, str(info))

# играющая запись важнее стоящей на паузе
сброс(лента=[{"app": "firefox.exe", "playing": False, "status": 5,
              "title": "Пауза", "session": ФейкСессия("a")},
             {"app": "chrome.exe", "playing": True, "status": 4,
              "title": "Играет", "session": ФейкСессия("b")}],
      окна=[(11, 100, "Играет", True)], семьи={100: {100}})
info = video.find_video()
проверка("выбрана играющая запись, а не стоящая",
         info["playing"] and info["title"] == "Играет", str(info))

print("\n=== 4. Имена приложений в ленте ===")
# Браузеры сообщают о себе кодами, а не понятными именами.
# Раньше такие записи отсеивались, и Яндекс Браузер терялся.
import asyncio


class ФейкИнфо:
    def __init__(self, status): self.playback_status = status


class ФейкЗапись:
    def __init__(self, имя, статус=4):
        self.source_app_user_model_id = имя
        self._статус = статус
    def get_playback_info(self): return ФейкИнфо(self._статус)
    async def try_get_media_properties_async(self):
        return types.SimpleNamespace(title="Ролик")


class ФейкМенеджер:
    записи = []
    @classmethod
    async def request_async(cls): return cls
    @classmethod
    def get_sessions(cls): return cls.записи


def выбрать(имена):
    ФейкМенеджер.записи = [ФейкЗапись(n) for n in имена]
    video._load_smtc = lambda: ФейкМенеджер
    return [s["app"] for s in video._smtc_sessions.__wrapped__()] \
        if hasattr(video._smtc_sessions, "__wrapped__") else None


# возвращаем настоящую функцию чтения ленты
import importlib
настоящий_модуль = importlib.reload(importlib.import_module("video"))
настоящий_модуль._load_smtc = lambda: ФейкМенеджер

ФейкМенеджер.записи = [
    ФейкЗапись("Chrome.AI6Y5TE6AH3DDYXV66D2XOWVLA"),   # Chrome, код
    ФейкЗапись("308046B0AF4A39CB"),                    # Firefox, код
    ФейкЗапись("YandexBrowser.exe"),                   # Яндекс
    ФейкЗапись("Spotify.exe"),                         # музыка - мимо
    ФейкЗапись("MSEdge"),
]
найдено = [s["app"] for s in настоящий_модуль._smtc_sessions()]
проверка("код Chrome не отсеян",
         any("ai6y5te6" in a for a in найдено), str(найдено))
проверка("код Firefox не отсеян",
         any("308046b0" in a for a in найдено), str(найдено))
проверка("Яндекс Браузер не отсеян",
         any("yandexbrowser" in a for a in найдено), str(найдено))
проверка("Spotify отсеян",
         not any("spotify" in a for a in найдено), str(найдено))

print("\n=== 5. Музыкальные плееры в списке отсева ===")
for плеер in ("spotify", "yandexmusic", "vlc", "aimp", "potplayer", "vkmusic"):
    проверка(f"{плеер} не считается видео", плеер in video.SMTC_SKIP)

print("\n" + "=" * 50)
плохо = sum(1 for _, ok, _ in итоги if not ok)
print(f"проверок {len(итоги)}, ошибок {плохо}")
