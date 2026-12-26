# -*- coding: utf-8 -*-
"""
============================================================
 ТЕЛЕМОСТ - управление онлайн-звонками
============================================================

Задача: когда звонят в Discord, MAX, Лолке, Telegram, WhatsApp, Skype,
Zoom, Teams, VK или в веб-версии в браузере - можно было просто сказать:

    «возьми трубку»          - принять входящий
    «отклони»                - отклонить входящий
    «положи трубку»          - завершить разговор
    «выключи микрофон»       - замьютить себя
    «включи микрофон»        - вернуть себя в разговор
    «включи камеру»          - показать себя
    «покажи экран»           - начать демонстрацию экрана
    «перестань показывать»   - закончить демонстрацию
    «кто звонит»             - назвать звонящего

КАК ЭТО СДЕЛАНО (важно понимать, почему работает в любом приложении):

  1. КНОПКИ НА ЭКРАНЕ (UI Automation).
     У Windows есть штатный способ «прочитать» любые кнопки в любом окне -
     включая веб-страницы в браузере. Мы ищем кнопку с надписью «Принять»,
     «Ответить», «Accept», «Answer», «Присоединиться» и нажимаем её.
     Именно так «взять трубку» работает там, где нет горячих клавиш:
     в MAX, Лолке, Telegram, Discord и в звонках прямо в браузере.

  2. ГОРЯЧИЕ КЛАВИШИ ПРИЛОЖЕНИЯ.
     Если кнопку прочитать не удалось, нажимаем родную комбинацию
     приложения (у Discord это Ctrl+Shift+M для микрофона и т.д.).

  3. СИСТЕМНЫЙ МИКРОФОН.
     «Выключи микрофон» гасит микрофон на уровне Windows через pycaw.
     Это срабатывает В ЛЮБОЙ программе сразу и не зависит от того,
     знает ли приложение горячие клавиши.

Отдельно: входящий звонок определяется по самой кнопке «Принять» в окне -
это надёжнее, чем угадывать по названию окна, потому что мессенджеры часто
не меняют заголовок окна во время звонка.

Проверка из консоли:
    python calls.py                 - что видно: окна, кнопки, звонки
    python calls.py принять         - принять входящий
    python calls.py микрофон off    - выключить микрофон
"""

import os
import re
import sys
import time

IS_WINDOWS = os.name == "nt"

try:
    import ctypes
    from ctypes import wintypes
except Exception:
    ctypes = None
    wintypes = None

try:
    import psutil
except Exception:
    psutil = None


# ==================== ПРИЛОЖЕНИЯ ЗВОНКОВ ====================

# Общее для всех: как узнать приложение (по процессу и по названию окна),
# и какие горячие клавиши у него родные. Если клавиши нет - ставим None,
# тогда работаем только через кнопку на экране.
ЗВОНКОВЫЕ = {
    "discord": {
        "название": "Discord",
        "процессы": ("discord.exe", "discordptb.exe", "discordcanary.exe",
                     "goofcord.exe", "discord"),
        "окна": ("discord", "дискорд", "goofcord"),
        "микрофон": ("ctrl", "shift", "m"),
        "звук": ("ctrl", "shift", "d"),
        "камера": ("ctrl", "shift", "e"),
        "экран": None,
        "положить": None,
    },
    "max": {
        "название": "MAX",
        "процессы": ("max.exe", "макс.exe", "max messenger.exe"),
        "окна": ("max", "макс"),
        "микрофон": None,
        "звук": None,
        "камера": None,
        "экран": None,
        "положить": None,
    },
    "lolka": {
        "название": "Лолка",
        "процессы": ("lolka.exe", "lolkax.exe", "com.lolka.exe", "lolka x.exe",
                     "lolka_x.exe"),
        "окна": ("lolka", "лолка"),
        "микрофон": None,
        "звук": None,
        "камера": None,
        "экран": None,
        "положить": None,
    },
    "telegram": {
        "название": "Telegram",
        "процессы": ("telegram.exe", "telegram desktop.exe"),
        "окна": ("telegram", "телеграм"),
        "микрофон": ("ctrl", "shift", "m"),
        "звук": None,
        "камера": ("ctrl", "shift", "v"),
        "экран": None,
        "положить": None,
    },
    "whatsapp": {
        "название": "WhatsApp",
        "процессы": ("whatsapp.exe", "whatsapp desktop.exe"),
        "окна": ("whatsapp", "вотсап", "ватсап"),
        "микрофон": ("ctrl", "shift", "m"),
        "звук": None,
        "камера": None,
        "экран": None,
        "положить": None,
    },
    "vk": {
        "название": "ВКонтакте",
        "процессы": ("vk.exe", "vkmessenger.exe"),
        "окна": ("вконтакте", "vk ", "vkмессенджер"),
        "микрофон": None,
        "звук": None,
        "камера": None,
        "экран": None,
        "положить": None,
    },
    "skype": {
        "название": "Skype",
        "процессы": ("skype.exe", "skypeapp.exe"),
        "окна": ("skype", "скайп"),
        "микрофон": ("ctrl", "m"),
        "звук": None,
        "камера": ("ctrl", "k"),
        "экран": None,
        "положить": ("ctrl", "e"),
    },
    "zoom": {
        "название": "Zoom",
        "процессы": ("zoom.exe", "cptnode.exe"),
        "окна": ("zoom", "зум"),
        "микрофон": ("alt", "a"),
        "звук": None,
        "камера": ("alt", "v"),
        "экран": ("alt", "s"),
        "положить": ("alt", "q"),
    },
    "teams": {
        "название": "Teams",
        "процессы": ("teams.exe", "ms-teams.exe"),
        "окна": ("microsoft teams", "тимс", "teams"),
        "микрофон": ("ctrl", "shift", "m"),
        "звук": None,
        "камера": ("ctrl", "shift", "o"),
        "экран": ("ctrl", "shift", "e"),
        "положить": ("ctrl", "shift", "h"),
    },
    "signal": {
        "название": "Signal",
        "процессы": ("signal.exe", "signal desktop.exe"),
        "окна": ("signal", "сигнал"),
        "микрофон": ("ctrl", "shift", "m"),
        "звук": None,
        "камера": ("ctrl", "shift", "v"),
        "экран": None,
        "положить": None,
    },
    "viber": {
        "название": "Viber",
        "процессы": ("viber.exe",),
        "окна": ("viber", "вайбер"),
        "микрофон": ("ctrl", "shift", "m"),
        "звук": None,
        "камера": None,
        "экран": None,
        "положить": None,
    },
    "браузер": {
        "название": "браузер",
        "процессы": ("chrome.exe", "msedge.exe", "firefox.exe", "opera.exe",
                     "opera_gx.exe", "brave.exe", "vivaldi.exe", "yandex.exe",
                     "browser.exe", "arc.exe", "chromium.exe", "thorium.exe"),
        # В браузере звонок бывает только на своём сайте, поэтому здесь
        # перечислены ИМЕННО сервисы звонков, а не любые слова.
        # Раньше хватало слова «discord» в названии окна, и звонковым
        # считался проводник с папкой «zapret-discord-youtube», а также
        # любая страница с кнопкой «Answer» - это давало ложные срабатывания.
        "окна": ("meet.google", "google meet", "zoom.us", "zoom meeting",
                 "teams.microsoft", "teams.live", "discord.com", "discord |",
                 "web.whatsapp", "web.telegram", "telemost", "яндекс теле",
                 "звонки вконтакте", "vk.com/звонк", "max.ru", "lolka",
                 "max", "макс"),
        "микрофон": ("ctrl", "d"),
        "звук": None,
        "камера": ("ctrl", "e"),
        "экран": None,
        "положить": None,
    },
}

# Надписи на кнопках. Регистр не важен, ищем вхождение.
# Только эти надписи означают ВХОДЯЩИЙ звонок. «Присоединиться» и «Join»
# сюда не входят: такие кнопки есть на обычных сайтах, и из-за них Арсенал
# принимал за звонок страницу «Арена | Оцените и сравните лучшие модели».
ИМЕНА_ПРИНЯТЬ = ("принять", "ответить", "accept", "answer", "взять трубку")
# А это - присоединиться к конференции. Годится по прямой просьбе, но не
# как признак входящего звонка.
ИМЕНА_ПРИСОЕДИНИТЬСЯ = ("присоединиться", "join", "подключиться",
                         "войти в звонок", "присоединиться к звонку")
# Если в окне есть «принять», но нет ничего из этого - это не звонок,
# а обычная кнопка на странице.
# Кнопки, которые бывают ТОЛЬКО во время разговора. Кнопку завершения сюда
# не ставим: она сама по себе ничего не говорит о том, идёт ли звонок.
ПРИЗНАКИ_РАЗГОВОРА = ("микрофон", "mute", "камера", "camera", "демонстрац",
                      "share screen", "поднять руку", "настройки звонка",
                      "громкость", "динамик", "speaker", "шумоподавл")
ИМЕНА_ОТКЛОНИТЬ = ("отклонить", "decline", "reject", "не отвечать", "сбросить")
# «Сильные» надписи: только они означают, что разговор идёт прямо сейчас.
# Короткие «завершить», «выйти», «leave» сюда НЕ входят: такие кнопки есть
# в любом окне (закрыть, свернуть, выйти из аккаунта), и из-за них Арсенал
# объявлял «идёт разговор в Telegram», когда никакого звонка не было.
ИМЕНА_ПОЛОЖИТЬ = ("завершить звонок", "закончить звонок", "завершить вызов",
                  "закончить вызов", "завершить встречу", "закончить встречу",
                  "положить трубку", "повесить трубку", "end call", "hang up",
                  "hangup", "выйти из звонка", "покинуть звонок", "покинуть встречу",
                  "leave call", "leave meeting", "leave the call",
                  "отключиться от звонка")
# Эти годимся, когда человек прямо сказал «положи трубку»: тут можно нажать
# и короткую кнопку «Завершить» или «Выйти».
ИМЕНА_ПОЛОЖИТЬ_ЯВНО = ИМЕНА_ПОЛОЖИТЬ + ("завершить", "закончить", "выйти",
                                         "покинуть", "leave", "отключиться",
                                         "end", "закончить разговор")
ИМЕНА_МИКРОФОН = ("микрофон", "mute", "микро", "mikro")
ИМЕНА_КАМЕРА = ("камера", "camera", "видео", "video")
ИМЕНА_ЭКРАН = ("поделиться экраном", "демонстрация", "share screen",
               "показ экрана", "демонстрацию", "экран")
ИМЕНА_ВЫКЛ_МИКРОФОН = ("выключить микрофон", "отключить микрофон", "mute",
                       "mute microphone", "микрофон выключить")
ИМЕНА_ВКЛ_МИКРОФОН = ("включить микрофон", "unmute", "вернуть микрофон")
ИМЕНА_ВЫКЛ_КАМЕРА = ("выключить камеру", "отключить камеру", "stop video",
                     "stop camera")
ИМЕНА_ВКЛ_КАМЕРА = ("включить камеру", "start video", "start camera",
                    "включить видео")
ИМЕНА_СТОП_ЭКРАН = ("остановить демонстрацию", "прекратить показ",
                    "stop sharing", "stop presenting", "остановить показ")

# Признаки входящего звонка в заголовке окна - дополнительная подсказка,
# когда кнопку прочитать не удалось.
ПРИЗНАКИ_ВХОДЯЩЕГО = ("входящий", "incoming", "звонит", "is calling",
                      "calling you", "ringing", "вызов от", "звонок от")

# Telegram Desktop, MAX и Лолка рисуют интерфейс сами, и UI Automation
# не видит у них кнопок. Зато видит НАДПИСИ - по ним и узнаём звонок.
# Именно из-за этого 23.08.2026 Арсенал сказал «Входящих звонков не вижу»,
# когда в Telegram звонил Григорий.
НАДПИСИ_ВХОДЯЩЕГО = ("входящий звонок", "входящий видеозвонок", "входящий вызов",
                     "входящий видеовызов", "принимает вызов", "incoming call",
                     "incoming video call", "is calling you", "звонит вам")
# Надписи, которые бывают в обычном окне чата (в переписке тоже пишут
# «пропущенный звонок»). Если они есть - это чат, а не звонок.
НАДПИСИ_ЧАТА = ("пропущенн", "missed", "написать сообщение", "прикрепить",
                "вложени", "attach", "отправить сообщение")
# Окно входящего звонка всегда небольшое. Большое окно с тем же текстом -
# это переписка, где просто написано «входящий звонок».
МАКС_ШИРИНА_ОКНА_ЗВОНКА = 720
МАКС_ВЫСОТА_ОКНА_ЗВОНКА = 600
# Окно звонка в Telegram Desktop совсем небольшое - меньше вынесенного окна
# чата. Если окно больше, это чат, и щёлкать по нему нельзя.
СПУТНИК_ШИРИНА = 560
СПУТНИК_ВЫСОТА = 360


# ==================== ОКНА ====================

def _окна():
    """
    Все видимые окна: [(hwnd, pid, заголовок)].

    Берём готовую функцию из indexer: она уже проверена и не тянет
    сторонних библиотек. Если indexer недоступен, читаем сами.
    """
    try:
        import indexer
        return indexer.видимые_окна()
    except Exception:
        pass
    if not IS_WINDOWS or ctypes is None:
        return []
    итог = []
    try:
        user32 = ctypes.windll.user32
        тип = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def обойти(hwnd, _):
            try:
                if not user32.IsWindowVisible(hwnd):
                    return True
                длина = user32.GetWindowTextLengthW(hwnd)
                if длина <= 0:
                    return True
                буфер = ctypes.create_unicode_buffer(длина + 1)
                user32.GetWindowTextW(hwnd, буфер, длина + 1)
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                итог.append((int(hwnd), int(pid.value), буфер.value))
            except Exception:
                pass
            return True

        user32.EnumWindows(тип(обойти), 0)
    except Exception:
        return итог
    return итог


# Имя процесса по номеру. Спрашивать Windows про каждый процесс заново
# дорого: окон на экране десятки, а команда должна выполняться быстро.
_ИМЕНА_ПРОЦЕССОВ = {}
_ИМЕНА_ЖИЗНЬ = 60.0


def _имя_процесса(pid):
    if psutil is None or not pid:
        return ""
    сохранённое = _ИМЕНА_ПРОЦЕССОВ.get(pid)
    сейчас = time.monotonic()
    if сохранённое and сейчас - сохранённое[1] < _ИМЕНА_ЖИЗНЬ:
        return сохранённое[0]
    try:
        имя = str(psutil.Process(pid).name() or "").lower()
    except Exception:
        имя = ""
    _ИМЕНА_ПРОЦЕССОВ[pid] = (имя, сейчас)
    return имя


# Процессы, окна которых звонками быть не могут. Проводник с папкой
# «zapret-discord-youtube» раньше считался Discord только из-за названия.
НЕ_ЗВОНКОВЫЕ = {
    "explorer.exe", "pycharm64.exe", "pycharm.exe", "code.exe", "notepad.exe",
    "cmd.exe", "powershell.exe", "windowsterminal.exe", "conhost.exe",
    "python.exe", "pythonw.exe", "winrar.exe", "7zfm.exe", "totalcmd.exe",
    "taskmgr.exe", "control.exe", "searchapp.exe", "startmenuexperiencehost.exe",
}


def _есть_маркер(заголовок, слово):
    """
    Есть ли слово в заголовке окна.

    Короткие названия («max», «макс») ищем как отдельные слова: иначе
    «MAX» находился бы в слове «maximum», а «макс» - в «максимальный».
    """
    if len(слово) <= 4:
        return bool(re.search(r"(?<![\w])" + re.escape(слово) + r"(?![\w])",
                              заголовок))
    return слово in заголовок


def _браузерное_имя(имя):
    return any(имя == пр or имя.startswith(пр)
               for пр in ЗВОНКОВЫЕ["браузер"]["процессы"])


def приложение_окна(pid, заголовок):
    """
    Какое звонковое приложение у этого окна.

    Порядок проверок важен:
      1) имя процесса - самый надёжный признак (discord.exe, telegram.exe);
      2) браузер - только если в заголовке есть настоящий сервис звонков
         (Meet, Zoom, Teams, Discord, WhatsApp, Телемост...), а не любое
         слово вроде «youtube»;
      3) заведомо не звонковые программы (проводник, PyCharm) отсекаем;
      4) остальным верим по названию окна - так находится Лолка и подобные
         приложения, чьи процессы называются неочевидно.

    Возвращает ключ из ЗВОНКОВЫЕ или пустую строку.
    """
    имя = _имя_процесса(pid)
    низ = (заголовок or "").lower()

    for ключ, данные in ЗВОНКОВЫЕ.items():
        if ключ == "браузер":
            continue
        if имя and any(имя == пр or имя.startswith(пр)
                       for пр in данные["процессы"]):
            return ключ

    if имя and _браузерное_имя(имя):
        if any(_есть_маркер(низ, слово)
               for слово in ЗВОНКОВЫЕ["браузер"]["окна"]):
            # Веб-версия конкретного мессенджера: называем её по имени,
            # чтобы ответ был понятным («взял трубку в MAX»), а не «в браузере».
            for ключ, данные in ЗВОНКОВЫЕ.items():
                if ключ == "браузер":
                    continue
                if any(_есть_маркер(низ, слово) for слово in данные["окна"]):
                    return ключ
            return "браузер"
        return ""

    if имя in НЕ_ЗВОНКОВЫЕ:
        return ""

    for ключ, данные in ЗВОНКОВЫЕ.items():
        if ключ == "браузер":
            continue
        if any(слово in низ for слово in данные["окна"]):
            return ключ
    return ""


def окна_звонков():
    """Окна приложений, где вообще бывают звонки: [(hwnd, pid, заголовок, ключ)]."""
    итог = []
    for hwnd, pid, заголовок in _окна():
        ключ = приложение_окна(pid, заголовок)
        if ключ:
            итог.append((hwnd, pid, заголовок, ключ))
    return итог


def название_приложения(ключ):
    return ЗВОНКОВЫЕ.get(ключ, {}).get("название", ключ or "приложение")


# Как правильно сказать «в ...». Без этого выходило «взял трубку в Лолка».
ПАДЕЖИ = {
    "discord": "Дискорде", "max": "MAX", "lolka": "Лолке",
    "telegram": "Телеграме", "whatsapp": "Ватсапе", "vk": "ВКонтакте",
    "skype": "Скайпе", "zoom": "Zoom", "teams": "Teams", "signal": "Signal",
    "viber": "Viber", "браузер": "браузере",
}


def в_приложении(ключ):
    """«в Лолке», «в Дискорде», «в браузере» - для человеческой фразы."""
    if not ключ:
        return ""
    return "в " + ПАДЕЖИ.get(ключ, название_приложения(ключ))


# ==================== UI AUTOMATION (кнопки на экране) ====================

_UIA = None
_UIA_НЕТ = "нет"
_UIA_ОБЪЕКТ = None


def _uia():
    """Модуль UI Automation из Windows (через comtypes). None - недоступен."""
    global _UIA
    if _UIA is not None:
        return None if _UIA is _UIA_НЕТ else _UIA
    if not IS_WINDOWS:
        _UIA = _UIA_НЕТ
        return None
    try:
        import comtypes.client
        try:
            comtypes.client.GetModule("UIAutomationCore.dll")
        except Exception:
            pass
        from comtypes.gen import UIAutomationClient as UIA
        _UIA = UIA
    except Exception:
        _UIA = _UIA_НЕТ
    return None if _UIA is _UIA_НЕТ else _UIA


def _uia_объект():
    """Рабочий объект UI Automation. Держим один на всю программу."""
    global _UIA_ОБЪЕКТ
    UIA = _uia()
    if UIA is None:
        return None
    if _UIA_ОБЪЕКТ is None:
        try:
            import comtypes.client
            _UIA_ОБЪЕКТ = comtypes.client.CreateObject(
                UIA.CUIAutomation, interface=UIA.IUIAutomation)
        except Exception:
            return None
    return _UIA_ОБЪЕКТ


def кнопки_окна(hwnd, uia=None, все_элементы=False, предел=600):
    """
    Все кнопки окна: [(элемент, надпись)]. Пустой список - прочитать не вышло.

    все_элементы=True - брать любые элементы с надписью, а не только кнопки.
    Это нужно для Discord и подобных программ на Electron: там кнопки
    звонка часто описаны не как «кнопка», и обычный обход их не видит.
    """
    uia = uia or _uia_объект()
    UIA = _uia()
    if uia is None or UIA is None or not hwnd:
        return []
    try:
        окно = uia.ElementFromHandle(hwnd)
        if все_элементы:
            условие = uia.CreateTrueCondition()
        else:
            условие = uia.CreatePropertyCondition(UIA.UIA_ControlTypePropertyId,
                                                  UIA.UIA_ButtonControlTypeId)
        найдено = окно.FindAll(UIA.TreeScope_Descendants, условие)
        итог = []
        for номер in range(min(найдено.Length, предел)):
            try:
                элемент = найдено.GetElement(номер)
                надпись = (элемент.CurrentName or "").strip()
                if надпись:
                    итог.append((элемент, надпись))
            except Exception:
                continue
        return итог
    except Exception:
        return []


def надписи_окна(hwnd, uia=None):
    """
    Кнопки окна, а если их не видно - все элементы с надписями.

    Так находятся кнопки звонка в Discord: обычный обход кнопок там пуст,
    и раньше модуль честно писал «прочитать не удалось» и сразу переходил
    к горячим клавишам.
    """
    кнопки = кнопки_окна(hwnd, uia=uia)
    if кнопки:
        return кнопки
    return кнопки_окна(hwnd, uia=uia, все_элементы=True)


def _прямоугольник_окна(hwnd):
    """(лево, верх, право, низ) окна на экране или None."""
    if not IS_WINDOWS or ctypes is None or not hwnd:
        return None
    try:
        прямо = wintypes.RECT()
        if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(прямо)):
            return None
        return (прямо.left, прямо.top, прямо.right, прямо.bottom)
    except Exception:
        return None


def размер_окна(hwnd):
    """Ширина и высота окна в точках или None, если Windows не ответила."""
    прямо = _прямоугольник_окна(hwnd)
    if прямо is None:
        return None
    лево, верх, право, низ = прямо
    return (право - лево, низ - верх)


def клик_в_окне(hwnd, доля_x=0.5, доля_y=0.5):
    """
    Щёлкает мышью внутри окна по относительным координатам.

    Зачем это нужно: в Telegram Desktop, MAX и Лолке кнопки нарисованы,
    а не созданы как элементы, поэтому UI Automation их не видит - нажать
    «Принять» можно только мышью. Координаты берём от самого окна, так что
    это работает при любом размере окна и любом масштабе экрана.
    """
    if not IS_WINDOWS or ctypes is None:
        return False
    прямо = _прямоугольник_окна(hwnd)
    if прямо is None:
        return False
    лево, верх, право, низ = прямо
    ширина, высота = право - лево, низ - верх
    if ширина < 40 or высота < 40:
        return False
    x = лево + int(ширина * доля_x)
    y = верх + int(высота * доля_y)
    try:
        user32 = ctypes.windll.user32
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
        user32.SetCursorPos(x, y)
        time.sleep(0.05)
        user32.mouse_event(0x0002, 0, 0, 0, 0)   # нажали левую кнопку
        time.sleep(0.05)
        user32.mouse_event(0x0004, 0, 0, 0, 0)   # отпустили
        return True
    except Exception:
        return False


def нажать_элемент(элемент):
    """Нажимает кнопку любым доступным способом (вызов, переключатель, доступ)."""
    UIA = _uia()
    if UIA is None or элемент is None:
        return False
    шаблоны = (
        (UIA.UIA_InvokePatternId, "IUIAutomationInvokePattern", "Invoke"),
        (UIA.UIA_TogglePatternId, "IUIAutomationTogglePattern", "Toggle"),
        (UIA.UIA_LegacyIAccessiblePatternId, "IUIAutomationLegacyIAccessiblePattern",
         "DoDefaultAction"),
    )
    for номер, имя_интерфейса, метод in шаблоны:
        try:
            узор = элемент.GetCurrentPattern(номер)
            интерфейс = getattr(UIA, имя_интерфейса)
            getattr(узор.QueryInterface(интерфейс), метод)()
            return True
        except Exception:
            continue
    return False


def _поиск_кнопки(hwnd, слова, uia=None):
    """Первая кнопка в окне, в надписи которой есть одно из слов."""
    for элемент, надпись in надписи_окна(hwnd, uia=uia):
        низ = надпись.lower()
        if any(слово in низ for слово in слова):
            return элемент, надпись
    return None, ""


def _нажать_в(окна, слова, исключить=()):
    """
    Ищем кнопку по словам в списке окон и нажимаем.

    исключить - слова, которых в надписи быть НЕ должно (чтобы «включить
    микрофон» не нажало «выключить микрофон»).
    """
    uia = _uia_объект()
    if uia is None:
        return "", ""
    for hwnd, _pid, _заголовок, ключ in окна:
        for элемент, надпись in надписи_окна(hwnd, uia=uia):
            низ = надпись.lower()
            if not any(слово in низ for слово in слова):
                continue
            if any(плохое in низ for плохое in исключить):
                continue
            if нажать_элемент(элемент):
                return надпись, ключ
    return "", ""


def _горячие(окна, действие):
    """Нажимаем родную комбинацию приложения. True, если нажали."""
    try:
        import skills
    except Exception:
        return False
    for hwnd, _pid, _заголовок, ключ in окна:
        клавиши = (ЗВОНКОВЫЕ.get(ключ) or {}).get(действие)
        if not клавиши:
            continue
        try:
            skills.focus_window((ЗВОНКОВЫЕ[ключ]["окна"]))
            time.sleep(0.15)
        except Exception:
            pass
        if skills.hotkey(*клавиши):
            return True
    return False


# ==================== СИСТЕМНЫЙ МИКРОФОН ====================

# Почему микрофон не открылся - для честной диагностики. Раньше на любую
# беду писалось «нет пакета pycaw», даже когда пакет стоял.
_ПРИЧИНА_МИКРОФОНА = ""


def _импорт_звука():
    """
    Подключает pycaw и comtypes.

    Возвращает (AudioUtilities или None, причина_ошибки).
    """
    try:
        from comtypes import CoInitialize
    except Exception as сбой:
        return None, "comtypes не импортируется: {}".format(сбой)
    try:
        from pycaw.pycaw import AudioUtilities
    except Exception as сбой:
        return None, "pycaw не импортируется: {}".format(сбой)
    try:
        CoInitialize()
    except Exception:
        pass
    return AudioUtilities, ""


def _устройства_записи(AudioUtilities):
    """
    Все устройства записи (микрофоны), какие видит Windows.

    Нужно, потому что AudioUtilities.GetMicrophone() возвращает None, если
    в Windows не выбрано устройство записи «по умолчанию». Микрофон при этом
    есть - раньше в этом случае он считался недоступным.

    В новых версиях pycaw можно попросить сразу только устройства записи
    (EDataFlow.eCapture), в старых - перебираем все и смотрим по названию.
    """
    итог = []
    устройства = []
    try:
        from pycaw.constants import EDataFlow
        устройства = AudioUtilities.GetAllDevices(
            data_flow=EDataFlow.eCapture.value) or []
    except Exception:
        try:
            устройства = AudioUtilities.GetAllDevices() or []
        except Exception:
            return итог
    for устройство in устройства:
        try:
            имя = str(getattr(устройство, "FriendlyName", "") or "")
        except Exception:
            имя = ""
        громкость = _громкость_устройства(устройство)
        if громкость is not None:
            итог.append((имя or "устройство записи", громкость))
    return итог


def _громкость_устройства(устройство):
    """Достаёт IAudioEndpointVolume из устройства pycaw (разные версии)."""
    try:
        if getattr(устройство, "EndpointVolume", None) is not None:
            return устройство.EndpointVolume
    except Exception:
        pass
    try:
        from pycaw.api.endpointvolume import IAudioEndpointVolume
        внутреннее = getattr(устройство, "_dev", None)
        if внутреннее is None:
            внутреннее = getattr(устройство, "_device", None)
        if внутреннее is not None:
            return внутреннее.Activate(IAudioEndpointVolume._iid_, 0, None
                                       ).QueryInterface(IAudioEndpointVolume)
    except Exception:
        pass
    return None


def _громкость_из_устройства(устройство, AudioUtilities=None):
    """
    Достаёт «громкость микрофона» из того, что вернул pycaw.

    Важная разница версий:
      * старый pycaw (2023) возвращал готовый IAudioEndpointVolume -
        у него сразу есть GetMute/SetMute;
      * новый pycaw (2024-2025) возвращает устройство IMMDevice, у которого
        таких методов НЕТ. Его надо обернуть (CreateDevice) или активировать
        интерфейс вручную. Именно из-за этого «выключи микрофон» не работал,
        хотя пакет стоял.
    """
    if устройство is None:
        return None
    if hasattr(устройство, "SetMute"):
        return устройство
    обёртка = None
    try:
        if AudioUtilities is not None and hasattr(AudioUtilities, "CreateDevice"):
            обёртка = AudioUtilities.CreateDevice(устройство)
            if обёртка is not None and getattr(обёртка, "EndpointVolume", None):
                return обёртка.EndpointVolume
    except Exception:
        обёртка = None
    try:
        import comtypes
        from pycaw.api.endpointvolume import IAudioEndpointVolume
        внутреннее = getattr(устройство, "_dev", None) or устройство
        интерфейс = внутреннее.Activate(IAudioEndpointVolume._iid_,
                                        comtypes.CLSCTX_ALL, None)
        return интерфейс.QueryInterface(IAudioEndpointVolume)
    except Exception:
        return None


def _микрофон():
    """
    Объект громкости микрофона Windows (pycaw) или None.

    Пробуем три пути: штатный GetMicrophone(), перебор устройств записи,
    затем устройство «по умолчанию для связи». Причина неудачи запоминается
    в _ПРИЧИНА_МИКРОФОНА, чтобы диагностика говорила правду, а не
    «нет пакета pycaw», когда пакет на месте.
    """
    global _ПРИЧИНА_МИКРОФОНА
    if not IS_WINDOWS:
        _ПРИЧИНА_МИКРОФОНА = "это не Windows"
        return None
    AudioUtilities, причина = _импорт_звука()
    if AudioUtilities is None:
        _ПРИЧИНА_МИКРОФОНА = причина
        return None

    try:
        микро = _громкость_из_устройства(AudioUtilities.GetMicrophone(),
                                         AudioUtilities)
        if микро is not None:
            _ПРИЧИНА_МИКРОФОНА = ""
            return микро
    except Exception as сбой:
        _ПРИЧИНА_МИКРОФОНА = "GetMicrophone() не сработал: {}".format(сбой)

    записи = _устройства_записи(AudioUtilities)
    if записи:
        _ПРИЧИНА_МИКРОФОНА = ""
        return записи[0][1]

    if not _ПРИЧИНА_МИКРОФОНА:
        _ПРИЧИНА_МИКРОФОНА = ("Windows не отдала ни одного устройства записи. "
                              "Проверьте, что микрофон включён в настройках звука.")
    return None


def диагностика_микрофона():
    """
    Подробный отчёт про микрофон: пакеты, штатный способ, перебор устройств.

    Возвращает список строк - чтобы одинаково печатали и calls.py,
    и УСТАНОВИ_МИКРОФОН.py.
    """
    строки = []
    AudioUtilities, причина = _импорт_звука()
    if not IS_WINDOWS:
        return ["это не Windows - микрофон Windows здесь недоступен"]
    try:
        import comtypes
        строки.append("comtypes: есть (версия {})".format(
            getattr(comtypes, "__version__", "неизвестна")))
    except Exception:
        строки.append("comtypes: НЕТ")
    try:
        import pycaw
        строки.append("pycaw: есть (версия {})".format(
            getattr(pycaw, "__version__", "неизвестна")))
    except Exception:
        строки.append("pycaw: НЕТ")
    if AudioUtilities is None:
        строки.append("подключение: " + причина)
        return строки

    try:
        сырое = AudioUtilities.GetMicrophone()
        if сырое is None:
            строки.append("GetMicrophone(): вернул None (в Windows не выбрано "
                          "устройство записи по умолчанию)")
        else:
            готовое = _громкость_из_устройства(сырое, AudioUtilities)
            if готовое is None:
                строки.append("GetMicrophone(): устройство есть, но громкость "
                              "не открылась")
            else:
                состояние = "выключен" if готовое.GetMute() else "включён"
                строки.append("GetMicrophone(): работает, микрофон " + состояние)
    except Exception as сбой:
        строки.append("GetMicrophone(): ошибка - {}".format(сбой))

    try:
        записи = _устройства_записи(AudioUtilities)
        if записи:
            строки.append("устройства записи найдены: " + ", ".join(
                имя for имя, _г in записи))
        else:
            строки.append("устройства записи: не найдено ни одного")
    except Exception as сбой:
        строки.append("перебор устройств: ошибка - {}".format(сбой))

    строки.append("итог: " + ("микрофон доступен" if _микрофон() is not None
                               else "микрофон недоступен - " + _ПРИЧИНА_МИКРОФОНА))
    return строки


def микрофон_выключен():
    """True - микрофон выключен в Windows. None - узнать не удалось."""
    микро = _микрофон()
    if микро is None:
        return None
    try:
        return bool(микро.GetMute())
    except Exception:
        return None


def поставить_микрофон(выключить=True):
    """
    Гасит или включает микрофон на уровне Windows.

    Это работает в любом приложении: мессенджеру всё равно, кто именно
    замьютил микрофон - он просто получает тишину.
    """
    микро = _микрофон()
    if микро is None:
        return False
    try:
        микро.SetMute(1 if выключить else 0, None)
        return True
    except Exception:
        return False


# ==================== ЧТО ЗВОНИТ ====================

def входящий():
    """
    Ищет входящий звонок.

    Возвращает словарь:
        found   - есть входящий
        hwnd    - окно с кнопкой «Принять»
        app     - ключ приложения
        кто     - название окна (обычно имя звонящего)
        source  - \"кнопка\" (нашли кнопку) или \"заголовок\"
    """
    пусто = {"found": False, "hwnd": None, "app": "", "кто": "", "source": ""}
    окна = окна_звонков()
    if not окна:
        return пусто

    # 1. Самый точный признак - на экране есть кнопка «Принять/Ответить»
    #    И рядом кнопки разговора (микрофон, камера, завершить). Одной
    #    кнопки мало: на обычных сайтах тоже встречаются «Answer»/«Принять»,
    #    из-за этого Арсенал принимал за звонок страницу «Арена».
    uia = _uia_объект()
    if uia is not None:
        for hwnd, _pid, заголовок, ключ in окна[:6]:
            надписи = [надпись.lower() for _э, надпись in
                       надписи_окна(hwnd, uia=uia)]
            есть_принять = any(имя in надпись for надпись in надписи
                               for имя in ИМЕНА_ПРИНЯТЬ)
            if not есть_принять:
                continue
            есть_разговор = any(признак in надпись for надпись in надписи
                                for признак in ПРИЗНАКИ_РАЗГОВОРА)
            низ_окна = (заголовок or "").lower()
            есть_в_заголовке = any(слово in низ_окна
                                   for слово in ПРИЗНАКИ_ВХОДЯЩЕГО)
            if есть_разговор or есть_в_заголовке:
                return {"found": True, "hwnd": hwnd, "app": ключ,
                        "кто": _звонящий(заголовок), "source": "кнопка"}

    # 1.5 Кнопки нарисованы, а не созданы (Telegram Desktop, MAX, Лолка).
    #     Тогда смотрим надписи окна: «Входящий звонок».
    if uia is not None:
        for hwnd, _pid, заголовок, ключ in окна[:8]:
            кто = окно_входящего(hwnd, заголовок, uia=uia)
            if кто:
                return {"found": True, "hwnd": hwnd, "app": ключ,
                        "кто": кто, "source": "надписи"}

    # 1.6 Окно-спутник. У Telegram Desktop рядом с главным окном («Telegram»)
    #     висит маленькое окно с именем человека - это и есть звонок. Так
    #     находится звонок даже в том случае, когда UI Automation не отдаёт
    #     из него ни кнопок, ни надписей.
    названия = {}
    for _hwnd, pid, заголовок, ключ in окна:
        низ = (заголовок or "").lower()
        if any(слово in низ for слово in ЗВОНКОВЫЕ.get(ключ, {}).get("окна", ())):
            названия[pid] = True
    for hwnd, pid, заголовок, ключ in окна:
        if not названия.get(pid):
            continue
        низ = (заголовок or "").lower()
        if not низ or any(слово in низ
                          for слово in ЗВОНКОВЫЕ.get(ключ, {}).get("окна", ())):
            continue
        размер = размер_окна(hwnd)
        if not размер:
            continue
        ширина, высота = размер
        if ширина > СПУТНИК_ШИРИНА or высота > СПУТНИК_ВЫСОТА:
            continue
        return {"found": True, "hwnd": hwnd, "app": ключ,
                "кто": _звонящий(заголовок) or заголовок,
                "source": "окно-спутник"}

    # 2. Признаки в заголовке окна.
    for hwnd, _pid, заголовок, ключ in окна:
        низ = (заголовок or "").lower()
        if any(слово in низ for слово in ПРИЗНАКИ_ВХОДЯЩЕГО):
            return {"found": True, "hwnd": hwnd, "app": ключ,
                    "кто": _звонящий(заголовок), "source": "заголовок"}
    return пусто


def окно_входящего(hwnd, заголовок, uia=None):
    """
    Это окно входящего звонка? Возвращает имя звонящего или пустую строку.

    Нужно для программ, которые рисуют интерфейс сами - Telegram Desktop,
    MAX, Лолка. Кнопок «Принять» UI Automation там не видит, зато видит
    надписи, и по надписи «Входящий звонок» звонок узнаётся точно.

    Осторожность важна: в переписке тоже бывает текст «Пропущенный звонок»,
    поэтому окно чата (большое, с полем ввода) звонком не считается.
    """
    надписи = [надпись.lower() for _э, надпись in надписи_окна(hwnd, uia=uia)]
    if not надписи:
        return ""
    if not any(слово in надпись for надпись in надписи
               for слово in НАДПИСИ_ВХОДЯЩЕГО):
        return ""
    if any(слово in надпись for надпись in надписи for слово in НАДПИСИ_ЧАТА):
        return ""
    размер = размер_окна(hwnd)
    if размер:
        ширина, высота = размер
        if ширина > МАКС_ШИРИНА_ОКНА_ЗВОНКА or высота > МАКС_ВЫСОТА_ОКНА_ЗВОНКА:
            return ""
    имя = _звонящий(заголовок)
    if имя:
        return имя
    for надпись in надписи:
        if any(слово in надпись for слово in НАДПИСИ_ВХОДЯЩЕГО):
            continue
        if len(надпись) >= 2:
            return надпись[:60]
    return ""


def _звонящий(заголовок):
    """Из названия окна достаём, кто звонит."""
    текст = (заголовок or "").strip()
    for слово in ("входящий вызов", "входящий звонок", "incoming call",
                  "входящий", "звонок от", "вызов от"):
        текст = re.sub(re.escape(слово), "", текст, flags=re.IGNORECASE)
    текст = текст.strip(" -—|·:,.")
    for разделитель in (" | ", " — ", " - ", " · "):
        if разделитель in текст:
            части = [часть.strip() for часть in текст.split(разделитель)]
            части = [часть for часть in части if часть]
            if части:
                текст = части[0]
                break
    return текст[:60]


def активный_звонок():
    """
    Идёт ли сейчас разговор.

    Признаков нужно ДВА: кнопка завершения звонка и рядом кнопки разговора
    (микрофон, камера, демонстрация). Одной кнопки мало - «Завершить»,
    «Выйти» и «Закрыть» есть в любом окне, и из-за них Арсенал сообщал
    «идёт разговор в Telegram», когда звонка не было вовсе.

    Возвращает (есть_ли, hwnd, ключ_приложения).
    """
    uia = _uia_объект()
    окна = окна_звонков()
    if uia is None:
        return False, None, ""
    for hwnd, _pid, _заголовок, ключ in окна[:6]:
        надписи = [надпись.lower() for _э, надпись in надписи_окна(hwnd, uia=uia)]
        есть_завершение = any(имя in надпись for надпись in надписи
                              for имя in ИМЕНА_ПОЛОЖИТЬ)
        if not есть_завершение:
            continue
        есть_разговор = any(признак in надпись for надпись in надписи
                            for признак in ПРИЗНАКИ_РАЗГОВОРА)
        if есть_разговор:
            return True, hwnd, ключ
    return False, None, ""


# ==================== ДЕЙСТВИЯ ====================

def принять():
    """
    Взять трубку. Возвращает (сделано, что_сказать).
    """
    звонок = входящий()
    окна = окна_звонков()
    if not окна:
        return False, "Не вижу ни одного мессенджера с звонками, сэр."
    порядок = окна
    if звонок["found"] and звонок["hwnd"]:
        порядок = [о for о in окна if о[0] == звонок["hwnd"]] + \
                  [о for о in окна if о[0] != звонок["hwnd"]]
    надпись, ключ = _нажать_в(порядок, ИМЕНА_ПРИНЯТЬ + ИМЕНА_ПРИСОЕДИНИТЬСЯ)
    if надпись:
        return True, "Взял трубку {}, сэр.".format(
            в_приложении(ключ or звонок["app"]))

    # Кнопка нарисована (Telegram Desktop, MAX, Лолка) - жмём по её месту
    # в окне звонка. Сначала пробуем правую нижнюю четверть окна: там
    # у таких программ зелёная кнопка «Принять».
    if звонок["found"] and звонок["hwnd"]:
        спутник = звонок["source"] == "окно-спутник"
        # Точки - только в правой нижней части окна: там у Telegram Desktop
        # зелёная кнопка «Принять». Левее красная «Отклонить», по ней
        # щёлкать нельзя ни в каком случае.
        точки = ((0.90, 0.80),) if спутник else ((0.90, 0.80), (0.92, 0.72),
                                                (0.86, 0.88))
        for доля_x, доля_y in точки:
            if not клик_в_окне(звонок["hwnd"], доля_x, доля_y):
                break
            time.sleep(0.7)
            if not входящий()["found"]:
                return True, "Взял трубку {}, сэр.".format(
                    в_приложении(звонок["app"]))
        if спутник:
            # Окно звонка осталось на экране (в Telegram оно живёт весь
            # разговор), поэтому проверить приём нельзя. Говорим как есть:
            # кнопку нажали, но ручаться за результат не можем.
            return True, ("Нажал «Принять» {}, сэр. Если звонок не поднялся - "
                          "скажите «возьми трубку» ещё раз.".format(
                              в_приложении(звонок["app"])))

    if _горячие(порядок, "принять"):
        return True, "Взял трубку, сэр."
    if звонок["found"]:
        return False, ("Вижу входящий звонок{}, но кнопку «Принять» прочитать "
                       "не удалось, сэр. Нажмите её сами один раз.".format(
                           (" от " + звонок["кто"]) if звонок["кто"] else ""))
    return False, "Входящих звонков не вижу, сэр."


def отклонить():
    """Отклонить входящий звонок."""
    окна = окна_звонков()
    if not окна:
        return False, "Не вижу ни одного мессенджера с звонками, сэр."
    надпись, ключ = _нажать_в(окна, ИМЕНА_ОТКЛОНИТЬ)
    if надпись:
        return True, "Отклонил звонок{}, сэр.".format(
            (" " + в_приложении(ключ)) if ключ else "")
    if _горячие(окна, "отклонить"):
        return True, "Отклонил звонок, сэр."
    return False, "Не нашёл, что нажать для отказа, сэр."


def положить():
    """Завершить текущий разговор."""
    окна = окна_звонков()
    if not окна:
        return False, "Не вижу ни одного мессенджера с звонками, сэр."
    # Сначала то окно, где точно идёт разговор.
    есть, hwnd, _ключ = активный_звонок()
    порядок = окна
    if есть and hwnd:
        порядок = [о for о in окна if о[0] == hwnd] + \
                  [о for о in окна if о[0] != hwnd]
    надпись, ключ = _нажать_в(порядок, ИМЕНА_ПОЛОЖИТЬ_ЯВНО,
                              исключить=ИМЕНА_ОТКЛОНИТЬ)
    if надпись:
        return True, "Положил трубку, сэр."
    if _горячие(порядок, "положить"):
        return True, "Положил трубку, сэр."
    return False, "Не нашёл кнопку завершения звонка, сэр."


def микрофон(выключить=True):
    """
    Выключить или включить микрофон.

    Сначала пробуем системно - это мгновенно и работает в любом
    приложении. Если не получилось, нажимаем родную клавишу приложения.
    """
    микро = _микрофон()
    if микро is not None:
        if поставить_микрофон(выключить):
            # Если в приложении есть своя кнопка микрофона, состояние
            # значков может разойтись - поэтому ещё и родную клавишу жмём,
            # но только когда состояние приложения точно известно.
            return (True, "Микрофон выключен, сэр." if выключить
                    else "Микрофон включён, сэр.")
    окна = окна_звонков()
    if _горячие(окна, "микрофон"):
        return True, ("Микрофон переключил, сэр." if not окна
                      else "Микрофон переключил {}, сэр.".format(
                          в_приложении(окна[0][3])))
    # Говорим настоящую причину: раньше на любую беду отвечали «нужен pycaw»,
    # даже когда пакет стоял и дело было в отключённом микрофоне.
    причина = _ПРИЧИНА_МИКРОФОНА
    if причина and "pycaw" in причина:
        подсказка = ("Нужен пакет pycaw: python -m pip install pycaw comtypes "
                     "(или запустите УСТАНОВИ_МИКРОФОН.bat).")
    elif причина:
        подсказка = "Причина: " + причина.strip(" .") + "."
    else:
        подсказка = "Причину узнать не удалось."
    return False, "Не смог добраться до микрофона, сэр. " + подсказка


def камера(включить=True):
    """Включить или выключить камеру."""
    окна = окна_звонков()
    слова = ИМЕНА_ВКЛ_КАМЕРА if включить else ИМЕНА_ВЫКЛ_КАМЕРА
    плохие = ИМЕНА_ВЫКЛ_КАМЕРА if включить else ИМЕНА_ВКЛ_КАМЕРА
    надпись, ключ = _нажать_в(окна, слова + ИМЕНА_КАМЕРА, исключить=плохие)
    if надпись:
        return True, ("Камера включена, сэр." if включить
                      else "Камера выключена, сэр.")
    if _горячие(окна, "камера"):
        return True, ("Камеру включил, сэр." if включить
                      else "Камеру выключил, сэр.")
    return False, ("Не нашёл кнопку камеры, сэр. Назовите приложение: "
                   "«включи камеру в дискорде».")


def демонстрация(включить=True):
    """Начать или закончить показ экрана."""
    окна = окна_звонков()
    if включить:
        надпись, ключ = _нажать_в(окна, ИМЕНА_ЭКРАН)
        if надпись:
            return True, "Включил демонстрацию экрана, сэр."
        if _горячие(окна, "экран"):
            return True, "Включил демонстрацию экрана, сэр."
        return False, ("Кнопку показа экрана не нашёл, сэр. Скажите так: "
                       "«покажи экран в дискорде».")
    надпись, ключ = _нажать_в(окна, ИМЕНА_СТОП_ЭКРАН)
    if надпись:
        return True, "Остановил демонстрацию, сэр."
    надпись, ключ = _нажать_в(окна, ИМЕНА_ЭКРАН)
    if надпись:
        return True, "Остановил демонстрацию, сэр."
    return False, "Не нашёл кнопку остановки показа, сэр."


def кто_звонит():
    звонок = входящий()
    if not звонок["found"]:
        есть, _hwnd, ключ = активный_звонок()
        if есть:
            return True, "Сейчас идёт разговор {}, сэр.".format(
                в_приложении(ключ))
        return False, "Входящих звонков не вижу, сэр."
    текст = "Входящий звонок"
    if звонок["кто"]:
        текст += ": " + звонок["кто"]
    if звонок["app"]:
        текст += " ({})".format(название_приложения(звонок["app"]))
    return True, текст + ", сэр."


# ==================== РАСПОЗНАВАНИЕ КОМАНД ====================

_ПРИНЯТЬ = re.compile(
    # «возьми трубку», «возьми телефон», «подними трубку», «хватай трубку»
    r"(?:возьми|подними|взять|поднять|хватай|бери)\s+(?:трубку|телефон|трубу)|"
    r"(?:ответь|ответить|прими)\s+на\s+(?:звонок|вызов)|"
    r"(?:прими|принять|ответь\s+на|ответить\s+на)\s+(?:входящий\s+)?"
    r"(?:звонок|вызов)|"
    r"(?:прими|ответь)(?:\s+пожалуйста)?$")
_ОТКЛОНИТЬ = re.compile(
    r"отклони|отклонить|отбой|сбрось\s+(?:звонок|вызов)|"
    r"не\s+отвечай|откажись\s+от\s+звонка")
_ПОЛОЖИТЬ = re.compile(
    r"положи\s+трубку|повесь\s+трубку|заверши\s+(?:звонок|вызов)|"
    r"закончи\s+(?:звонок|вызов)|завершить\s+(?:звонок|вызов)|"
    r"выйти\s+из\s+звонка")
_МИКРОФОН = re.compile(r"микрофон|замьють|размьють|\bмьют\b|mute")
_КАМЕРА = re.compile(r"камер|вебк?амер")
_ЭКРАН = re.compile(r"экран|демонстрац|трансляц|показ\s+экрана")
_КТО = re.compile(r"кто\s+(?:мне\s+)?звонит|кто\s+на\s+связи|кто\s+это\s+звонит")
_ВЫКЛЮЧИТЬ = re.compile(r"выключ|отключ|заглуш|убери|перестань|останови|"
                        r"прекрат|скрой|stop|off|убрать")
_ВКЛЮЧИТЬ = re.compile(r"включ|верни|покажи|запусти|start|on|дай")


def _упомянутое_приложение(cmd):
    """Если человек назвал приложение («в дискорде»), запоминаем его."""
    низ = (cmd or "").lower()
    for ключ, данные in ЗВОНКОВЫЕ.items():
        if any(слово in низ for слово in данные["окна"]):
            return ключ
    return ""


def _сузить(окна, ключ):
    if not ключ:
        return окна
    только = [о for о in окна if о[3] == ключ]
    return только or окна


def request(cmd):
    """
    Понимает команды звонков. Возвращает:
        None   - это не про звонки, пусть решает обычный маршрутизатор;
        строка - что сказать человеку.
    """
    текст = (cmd or "").strip().lower()
    if not текст:
        return None

    # вопросы «кто звонит» и «идёт ли звонок» разбираем первыми
    if _КТО.search(текст):
        _ок, ответ = кто_звонит()
        return ответ

    говорим_о_звонке = bool(_МИКРОФОН.search(текст) or _КАМЕРА.search(текст)
                            or _ЭКРАН.search(текст))
    команда_звонка = bool(_ПРИНЯТЬ.search(текст) or _ОТКЛОНИТЬ.search(текст)
                          or _ПОЛОЖИТЬ.search(текст))
    if not (говорим_о_звонке or команда_звонка):
        return None

    # «покажи экран» без слова «звонок» - это может быть просьба открыть
    # рабочий стол, поэтому требуем либо наличие окна звонков, либо слово
    # «звонок/созвон/демонстрация».
    окна = окна_звонков()
    if not окна and not _ПРИНЯТЬ.search(текст) and not _ОТКЛОНИТЬ.search(текст) \
            and not _ПОЛОЖИТЬ.search(текст):
        if not re.search(r"звонк|созвон|демонстрац|трансляц|микрофон|камер", текст):
            return None

    ключ = _упомянутое_приложение(текст)
    окна = _сузить(окна, ключ)

    if _ПРИНЯТЬ.search(текст):
        # Голого «ответь»/«прими» без слова «звонок» касаемся только когда
        # звонок действительно есть: иначе это просьба ответить на сообщение,
        # и перехватывать её нельзя.
        if re.fullmatch(r"(?:прими|ответь)(?:\s+пожалуйста)?", текст) \
                and not входящий()["found"]:
            return None
        _ок, ответ = принять()
        return ответ
    if _ОТКЛОНИТЬ.search(текст):
        _ок, ответ = отклонить()
        return ответ
    if _ПОЛОЖИТЬ.search(текст):
        _ок, ответ = положить()
        return ответ

    if _МИКРОФОН.search(текст):
        # «выключи микрофон» и «включи микрофон»; по умолчанию - переключить
        if _ВЫКЛЮЧИТЬ.search(текст) and not _ВКЛЮЧИТЬ.search(текст):
            _ок, ответ = микрофон(True)
        elif _ВКЛЮЧИТЬ.search(текст) and not _ВЫКЛЮЧИТЬ.search(текст):
            _ок, ответ = микрофон(False)
        else:
            состояние = микрофон_выключен()
            _ок, ответ = микрофон(not состояние if состояние is not None else True)
        return ответ

    if _КАМЕРА.search(текст):
        if _ВЫКЛЮЧИТЬ.search(текст) and not _ВКЛЮЧИТЬ.search(текст):
            _ок, ответ = камера(False)
        else:
            _ок, ответ = камера(True)
        return ответ

    if _ЭКРАН.search(текст):
        if _ВЫКЛЮЧИТЬ.search(текст) and not _ВКЛЮЧИТЬ.search(текст):
            _ок, ответ = демонстрация(False)
        else:
            _ок, ответ = демонстрация(True)
        return ответ

    return None


# ==================== ПРОВЕРКА ИЗ КОНСОЛИ ====================

def диагностика():
    print("=" * 62)
    print("  ТЕЛЕМОСТ: что видно прямо сейчас")
    print("=" * 62)
    print("Windows:", "да" if IS_WINDOWS else "нет (модуль работает только в Windows)")

    print("\n1. Чтение кнопок на экране (UI Automation)")
    print("   ", "доступно" if _uia() is not None
          else "НЕДОСТУПНО. Нужен пакет comtypes: pip install comtypes")

    print("\n2. Системный микрофон")
    состояние = микрофон_выключен()
    for строка in диагностика_микрофона():
        print("   " + строка)
    if состояние is None:
        print("   ИТОГ: микрофон недоступен - " + (_ПРИЧИНА_МИКРОФОНА or "причина неясна"))
        print("   Если выше написано, что пакетов нет - запустите")
        print("   УСТАНОВИ_МИКРОФОН.bat (или python УСТАНОВИ_МИКРОФОН.py).")
        print("   Пока микрофон недоступен, он переключается горячей клавишей")
        print("   приложения (если она у него есть).")
    else:
        print("   сейчас", "ВЫКЛЮЧЕН" if состояние else "включён")

    print("\n3. Окна приложений со звонками")
    окна = окна_звонков()
    if not окна:
        print("   не найдено ни одного окна Discord/MAX/Лолки/Telegram/браузера")
    for hwnd, pid, заголовок, ключ in окна:
        print(f"   [{название_приложения(ключ):10}] {заголовок[:48]}")
        print(f"        процесс: {_имя_процесса(pid) or 'неизвестен'}")

    print("\n4. Кнопки в этих окнах и признаки звонка")
    for hwnd, _pid, заголовок, ключ in окна[:6]:
        размер = размер_окна(hwnd)
        print("   [{}] {}  размер: {}".format(
            название_приложения(ключ), (заголовок or "")[:38],
            "{}x{}".format(*размер) if размер else "неизвестен"))
        кнопки = [надпись for _э, надпись in надписи_окна(hwnd)]
        if кнопки:
            print(f"   {заголовок[:34]}: {', '.join(кнопки[:30])}")
        else:
            print(f"   {заголовок[:34]}: прочитать не удалось")
        низ = [надпись.lower() for надпись in кнопки]
        принять = [имя for имя in ИМЕНА_ПРИНЯТЬ if any(имя in н for н in низ)]
        завершить = [имя for имя in ИМЕНА_ПОЛОЖИТЬ if any(имя in н for н in низ)]
        разговор = [п for п in ПРИЗНАКИ_РАЗГОВОРА if any(п in н for н in низ)]
        print("        принять: {}   завершить: {}   разговор: {}".format(
            ", ".join(принять) or "нет",
            ", ".join(завершить) or "нет",
            ", ".join(разговор[:6]) or "нет"))
        входящее = окно_входящего(hwnd, заголовок)
        print("        окно входящего звонка:", входящее or "нет")

    print("\nИТОГ")
    звонок = входящий()
    if звонок["found"]:
        print("   ВХОДЯЩИЙ звонок:", звонок["кто"] or "без имени",
              "| приложение:", название_приложения(звонок["app"]),
              "| определено по:", звонок["source"])
    else:
        есть, _hwnd, ключ = активный_звонок()
        print("   идёт разговор в " + название_приложения(ключ)
              if есть else "   звонков не видно")
        print("   Если звонок идёт, а тут «не видно» - пришлите весь этот")
        print("   текст: по нему видно, как называется окно звонка у вас.")
    print("=" * 62)


if __name__ == "__main__":
    аргумент = " ".join(__import__("sys").argv[1:]).strip().lower()
    if not аргумент:
        диагностика()
    elif аргумент in ("принять", "возьми трубку", "ответить"):
        print(принять()[1])
    elif аргумент in ("отклонить", "отбой"):
        print(отклонить()[1])
    elif аргумент in ("положить", "завершить"):
        print(положить()[1])
    elif аргумент.startswith("микрофон"):
        print(микрофон("off" not in аргумент and "выкл" not in аргумент)[1])
    elif аргумент.startswith("камера"):
        print(камера("off" not in аргумент and "выкл" not in аргумент)[1])
    elif аргумент.startswith("экран"):
        print(демонстрация("off" not in аргумент and "выкл" not in аргумент)[1])
    else:
        print("Как пользоваться: python calls.py "
              "[принять|отклонить|положить|микрофон off|камера on|экран on]")
