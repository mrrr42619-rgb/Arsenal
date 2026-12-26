# -*- coding: utf-8 -*-
"""Безопасный набор сочетаний Windows для Арсенала.

Нейросеть может только предложить код из ACTIONS; код, текст команд,
названия файлов и параметры от неё никогда не исполняются.
"""
import ctypes
import os
import re
import time
import skills

# code: (комбинация, что сделать, уведомление, нужно подтверждение, активное окно)
ACTIONS = {
    'DESKTOP': (('win', 'm'), 'свернуть окна и показать рабочий стол', 'Отправил Windows команду сворачивания окон.', False, False),
    'EXPLORER': (('win', 'e'), 'открыть проводник', 'Отправил Windows команду открытия проводника.', False, False),
    'SETTINGS': (('win', 'i'), 'открыть настройки Windows', 'Отправил Windows команду открытия настроек.', False, False),
    'TASK_VIEW': (('win', 'tab'), 'показать открытые окна', 'Отправил Windows команду показа открытых окон.', False, False),
    'TASK_MANAGER': (('ctrl', 'shift', 'esc'), 'открыть диспетчер задач', 'Отправил Windows команду открытия диспетчера задач.', False, False),
    'SEARCH': (('win', 's'), 'открыть поиск Windows', 'Отправил Windows команду открытия поиска.', False, False),
    'RUN': (('win', 'r'), 'открыть окно Выполнить', 'Отправил Windows команду открытия окна Выполнить.', False, False),
    'NOTIFICATIONS': (('win', 'n'), 'открыть уведомления Windows', 'Отправил Windows команду открытия уведомлений.', False, False),
    'QUICK_SETTINGS': (('win', 'a'), 'открыть быстрые настройки', 'Отправил Windows команду открытия быстрых настроек.', False, False),
    'CLIPBOARD': (('win', 'v'), 'открыть журнал буфера обмена', 'Отправил команду открытия журнала буфера обмена. Если он выключен, Windows предложит его включить.', False, False),
    'SCREENSHOT': (('win', 'shift', 's'), 'открыть инструмент снимка экрана', 'Отправил команду снимка экрана. Выберите область; автоматическое сохранение зависит от настроек Windows.', False, False),
    'SWITCH_WINDOW': (('alt', 'tab'), 'переключить активное окно', 'Отправил Windows команду переключения окна.', False, False),
    'MINIMIZE': (('win', 'down'), 'свернуть активное окно', 'Отправил Windows команду сворачивания активного окна.', False, True),
    'MAXIMIZE': (('win', 'up'), 'развернуть активное окно', 'Отправил Windows команду разворачивания активного окна.', False, True),
    'SNAP_LEFT': (('win', 'left'), 'поместить активное окно слева', 'Отправил Windows команду расположения активного окна слева.', False, True),
    'SNAP_RIGHT': (('win', 'right'), 'поместить активное окно справа', 'Отправил Windows команду расположения активного окна справа.', False, True),
    'CLOSE_WINDOW': (('alt', 'f4'), 'закрыть активное окно', 'Отправил активному окну команду закрытия.', True, True),
    'LOCK': (('win', 'l'), 'заблокировать компьютер', 'Отправил Windows команду блокировки.', True, False),
    'VOLUME_UP': (('vol_up',), 'увеличить системную громкость на один шаг', 'Отправил клавишу увеличения системной громкости.', False, False),
    'VOLUME_DOWN': (('vol_down',), 'уменьшить системную громкость на один шаг', 'Отправил клавишу уменьшения системной громкости.', False, False),
    'MUTE': (('mute',), 'отключить системный звук', 'Системный звук отключён. Голос Арсенала тоже не будет слышен.', False, False),
    'UNMUTE': (('mute',), 'включить системный звук', 'Системный звук включён.', False, False),
}


def _normal(text):
    text = re.sub(r'\s+', ' ', (text or '').lower().replace('ё', 'е')).strip(' .?!,')
    text = re.sub(r'^(?:пожалуйста\s+|можешь\s+|не мог бы ты\s+)', '', text)
    text = re.sub(r'\s+пожалуйста$', '', text)
    return text.strip()


def _forbidden(text):
    # Вопрос или отрицание не превращаем в выполнение. Не отнимаем команды
    # музыки, видео, браузера, микрофона, файлов и питания у других навыков.
    return bool(re.search(r'\b(?:не|нельзя|никогда|без|что|как|почему|кто|когда|зачем|какой|какая|сколько|если)\b', text)
                or re.search(r'музык|видео|ролик|песн|микрофон|браузер|корзин|перезагруз|выключ\w*\s+комп|удали|форматир|голос|говори', text))


def parse_rule(query):
    text = _normal(query)
    if not text or _forbidden(text):
        return None
    patterns = (
        (r'(?:покажи|открой|показать|открыть|хочу увидеть) (?:мне )?(?:рабочий стол|рабочего стола)', 'DESKTOP'),
        (r'(?:сверни|скрой) все окна', 'DESKTOP'),
        (r'(?:открой|открыть|запусти|покажи) (?:мне )?(?:проводник|проводник windows|окно проводника|файловый менеджер|мои файлы)', 'EXPLORER'),
        (r'(?:открой|открыть|запусти|покажи) (?:мне )?(?:настройки|настройки windows|параметры|параметры windows|настройки компьютера)', 'SETTINGS'),
        (r'(?:покажи|открой|показать) (?:мне )?(?:все окна|открытые окна|список окон|представление задач)', 'TASK_VIEW'),
        (r'(?:открой|запусти|покажи) (?:мне )?диспетчер задач', 'TASK_MANAGER'),
        (r'(?:открой|запусти|покажи) (?:мне )?(?:поиск windows|системный поиск)', 'SEARCH'),
        (r'(?:открой|запусти|покажи) (?:мне )?(?:окно выполнить|окно запуска|выполнить)', 'RUN'),
        (r'(?:открой|покажи) (?:мне )?(?:уведомления|центр уведомлений)', 'NOTIFICATIONS'),
        (r'(?:открой|покажи) (?:мне )?(?:быстрые настройки|быстрые параметры)', 'QUICK_SETTINGS'),
        (r'(?:открой|покажи) (?:мне )?(?:буфер обмена|журнал буфера обмена|историю буфера обмена)', 'CLIPBOARD'),
        (r'(?:(?:сделай|сделать|открой|создай) )?(?:скриншот|снимок экрана|снимок экрана windows)', 'SCREENSHOT'),
        (r'(?:переключи|поменяй) (?:на )?(?:другое окно|окно|между окнами)', 'SWITCH_WINDOW'),
        (r'(?:сверни|уменьши) (?:активное|текущее|это) окно', 'MINIMIZE'),
        (r'(?:разверни|увеличь) (?:активное|текущее|это) окно', 'MAXIMIZE'),
        (r'(?:закрой|закрыть) (?:активное|текущее|это) окно', 'CLOSE_WINDOW'),
        (r'(?:помести|придвинь|перемести) (?:активное|текущее|это) окно (?:влево|слева)', 'SNAP_LEFT'),
        (r'(?:помести|придвинь|перемести) (?:активное|текущее|это) окно (?:вправо|справа)', 'SNAP_RIGHT'),
        (r'(?:заблокируй|заблокировать) (?:компьютер|комп|пк)', 'LOCK'),
        (r'(?:увеличь|прибавь|подними) (?:системную )?(?:громкость|звук)(?: компьютера)?', 'VOLUME_UP'),
        (r'(?:уменьши|убавь|понизь) (?:системную )?(?:громкость|звук)(?: компьютера)?', 'VOLUME_DOWN'),
        (r'сделай (?:системный )?звук громче', 'VOLUME_UP'),
        (r'сделай (?:системный )?звук тише', 'VOLUME_DOWN'),
        (r'(?:выключи|отключи|заглуши) (?:системный )?звук(?: компьютера)?', 'MUTE'),
        (r'(?:включи|верни) (?:системный )?звук(?: компьютера)?', 'UNMUTE'),
    )
    for pattern, action in patterns:
        if re.fullmatch(pattern, text):
            return action
    return None


def looks_like_windows_request(query):
    text = _normal(query)
    if not text or len(text) > 200 or _forbidden(text):
        return False
    # Нужно и намерение выполнить действие, и конкретный контекст Windows.
    intent = re.search(r'\b(?:покаж\w*|откро\w*|откры\w*|запуст\w*|сдела\w*|сверн\w*|'
                       r'разверн\w*|переключ\w*|перемест\w*|прибав\w*|убав\w*|'
                       r'повыс\w*|уменьш\w*|увелич\w*|заблокир\w*|хочу|вывед\w*)\b', text)
    target = re.search(r'рабоч\w* стол|проводник|файлов\w* менеджер|диспетчер задач|'
                       r'активн\w* окно|текущ\w* окно|\bокн\w*|буфер обмена|уведомлен\w*|'
                       r'снимок экрана|скриншот|настройк\w* windows|параметр\w* windows|'
                       r'быстр\w* настройк|поиск windows|окно выполнить|системн\w* громкост|звук компьютера', text)
    return bool(intent and target)


def classify_with_model(query):
    """
    Разбор свободной формулировки про окна без локальной модели.

    Раньше здесь спрашивали Qwen3 - она держала модель в памяти и грузила
    компьютер. Теперь локальной модели нет, поэтому свободные формулировки
    разбираются простыми правилами, а непонятные честно отклоняются: лучше
    попросить уточнить, чем сделать не то.
    """
    if not looks_like_windows_request(query):
        return None
    текст = str(query or "").lower().replace("ё", "е")
    правила = (
        ("MINIMIZE", r"сверн|свернуть|убрать окно|спрятать окно"),
        ("MAXIMIZE", r"разверн|увеличь окно|на весь экран"),
        ("RESTORE", r"восстанов|верни окно|обычный размер"),
        ("CLOSE", r"закрой окно|закрыть окно"),
        ("TASK_VIEW", r"все мои открытые окна|все окна|список окон|"
                      r"представление задач"),
        ("SWITCH", r"переключ|следующее окно|другое окно"),
        ("DESKTOP", r"рабочий стол|сверни все"),
    )
    for код, шаблон in правила:
        if re.search(шаблон, текст):
            return код
    print("[Команды] Свободную формулировку про окна разобрать не удалось: "
          "локальной модели больше нет.")
    return None


def foreground():
    """Окно и процесс под фокусом; на не-Windows безопасно недоступно."""
    if not skills.IS_WINDOWS:
        return None
    try:
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        hwnd = user32.GetForegroundWindow()
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not hwnd or not pid.value:
            return None
        return (int(hwnd), int(pid.value))
    except Exception as exc:
        print(f'[Команды] Не удалось определить активное окно: {exc}')
        return None


def snapshot_for(action):
    """Нельзя управлять своим интерфейсом вместо целевого приложения."""
    if action not in ACTIONS or not ACTIONS[action][4]:
        return None
    target = foreground()
    if not target or target[1] == os.getpid():
        return None
    return target


def _mute_state():
    """Читаем состояние устройства вывода, не меняем микрофон."""
    import pythoncom
    from pycaw.pycaw import AudioUtilities
    pythoncom.CoInitialize()
    try:
        device = AudioUtilities.GetSpeakers()
        if device is None:
            raise RuntimeError("системное устройство вывода не найдено")
        volume = getattr(device, "EndpointVolume", None)
        if volume is None:
            # Совместимость со старыми версиями pycaw.
            from ctypes import cast, POINTER
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioEndpointVolume
            interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
        value = bool(volume.GetMute())
        volume = None
        device = None
        return value
    finally:
        pythoncom.CoUninitialize()


def _set_mute_with_hotkey(muted):
    try:
        before = _mute_state()
        if before != muted:
            if not skills.tap('mute'):
                return False, 'Не удалось отправить клавишу отключения звука.'
            time.sleep(0.15)
            if _mute_state() != muted:
                return False, 'Не удалось подтвердить изменение системного звука.'
        return True, ('Системный звук отключён. Голос Арсенала тоже не будет слышен.'
                      if muted else 'Системный звук включён.')
    except Exception as exc:
        print('[Команды] Не удалось проверить звук Windows: ' + str(exc))
        return False, 'Не удалось проверить системный звук, поэтому не переключаю его.'


def execute(action, target=None):
    if action not in ACTIONS:
        return False, 'Неизвестная команда Windows; ничего не выполнено.'
    if not skills.IS_WINDOWS:
        return False, 'Эта команда работает только в Windows.'
    keys, _label, message, _confirm, needs_window = ACTIONS[action]
    if action in ('MUTE', 'UNMUTE'):
        return _set_mute_with_hotkey(action == 'MUTE')
    if needs_window:
        current = foreground()
        if not target or current != target or current[1] == os.getpid():
            return False, 'Активное окно изменилось или выбрано окно Арсенала. Выберите нужное окно и повторите команду.'
    # Win+Down из развёрнутого окна лишь восстанавливает его; отправляем
    # комбинацию дважды с короткой паузой, не подменяя подтверждение результата.
    if len(keys) == 1:
        ok = skills.tap(keys[0])
    else:
        # key F4 есть на всех Windows; используем существующий WinAPI helper.
        if 'f4' in keys:
            skills.VK.setdefault('f4', 0x73)
        ok = skills.hotkey(*keys)
        if ok and action == 'MINIMIZE':
            time.sleep(0.15)
            if foreground() == target:
                ok = skills.hotkey(*keys)
    if not ok:
        return False, 'Не удалось отправить сочетание клавиш Windows.'
    return True, message
