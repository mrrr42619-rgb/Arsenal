# -*- coding: utf-8 -*-
"""
main.py - голосовая программа "Арсенал". Точка входа и маршрутизатор команд.
"""

import functools
import warnings
# Отключаем спам от внутреннего бага библиотеки g4f (coroutine was never awaited)
warnings.filterwarnings("ignore", message="coroutine '.*' was never awaited")
warnings.filterwarnings("ignore", message="Enable tracemalloc to get object allocation traceback")

import os
import queue
import re
import sys
import time
import concurrent.futures
import threading

import indexer
import brain
if getattr(brain, "gigachat_api", None) is not None:
    try:
        import arsenal_balance  # начало локального учёта до первого ответа
    except ImportError:
        pass  # окно подскажет, какой модуль отсутствует
import skills
import config
try:
    import video          # управление видео в браузере (отдельный модуль)
except Exception:
    video = None
try:
    import calls          # телемост: управление онлайн-звонками
except Exception:
    calls = None
import console_ui
import windows_actions
from brain import (ask_llm_stream, try_math, _conversation_reply, _math_reply, _spoken_math_numbers,
                   начать_отсчёт)
from listener import (listen_command, speak as voice_speak,
                      speak_stream as voice_speak_stream,
                      wait_speech_complete, stop_speaking,
                      reset_microphone, arm_listen_banner)

try:
    from thefuzz import fuzz

    def _similar(left, right):
        return fuzz.ratio(left, right)
except Exception:
    import difflib

    def _similar(left, right):
        return int(difflib.SequenceMatcher(None, left, right).ratio() * 100)

DONE = "Сделано, сэр."

# Слово активации берётся из настроек и меняется на лету из окна управления
WAKE_WORD = config.get("wake_word")
WAKE_VARIANTS = config.wake_variants()


def _on_setting_changed(key, value):
    """Применяет настройки из окна сразу, без перезапуска программы."""
    global WAKE_WORD, WAKE_VARIANTS
    if key == "wake_word":
        WAKE_WORD = value
        WAKE_VARIANTS = config.wake_variants()
    elif key == "wake_variants":
        WAKE_VARIANTS = config.wake_variants()
    elif key == "speaker":
        try:
            import silero_voice
            silero_voice.set_speaker(value)
        except Exception as exc:
            print(f"[Настройки] Диктор не сменился: {exc}")
    elif key == "rate":
        try:
            import silero_voice
            silero_voice.set_rate(value)
        except Exception as exc:
            print(f"[Настройки] Скорость не сменилась: {exc}")
    elif key == "speed":
        try:
            import silero_voice
            silero_voice.set_speed(value)
        except Exception:
            pass
    elif key == "volume":
        try:
            import listener as _lst
            _lst.set_volume(value)
        except Exception:
            pass
    elif key == "use_gigachat":
        try:
            import brain
            brain.set_gigachat_enabled(bool(value))
        except Exception:
            pass
    # окно показывает актуальные значения, даже если их сменили голосом
    if key in ("wake_word", "rate", "speaker", "custom_words"):
        try:
            console_ui.sync()
        except Exception:
            pass


config.on_change(_on_setting_changed)


def _apply_all_settings():
    """Раскатывает сохранённые настройки на модули при запуске."""
    for key in ("speaker", "rate", "speed", "volume", "use_gigachat"):
        try:
            _on_setting_changed(key, config.get(key))
        except Exception:
            pass
FOLLOWUP_WINDOW = 12.0

AUTOMATION_MODE = False
pending_confirmation = None
# Отдельное подтверждение: нельзя путать действие Windows и команду питания.
_pending_windows = None
_pending_windows_lock = threading.Lock()

_REPLY_BUFFER = []
_REPLY_COUNTER = [0]


def _say(text):
    if text and str(text).strip():
        _REPLY_BUFFER.append(str(text).strip())


def _flush_replies():
    global _REPLY_BUFFER
    if not _REPLY_BUFFER:
        return
    unique = list(dict.fromkeys(_REPLY_BUFFER))
    _REPLY_BUFFER = []
    _REPLY_COUNTER[0] += 1
    if all(x == DONE for x in unique):
        voice_speak(DONE)
    elif len(unique) == 1:
        voice_speak(unique[0])
    elif any(x == DONE for x in unique):
        voice_speak(DONE)
    else:
        voice_speak(unique[-1])


followup_until = 0.0

_llm_pool = concurrent.futures.ThreadPoolExecutor(max_workers=3, thread_name_prefix="llm")

_command_lock = threading.RLock()


def _serialized(func):
    # Окно запускает отдельный поток на каждую строку. Не смешиваем ответы
    # и не даём двум потокам использовать одно подтверждение.
    @functools.wraps(func)
    def run(*args, **kwargs):
        with _command_lock:
            return func(*args, **kwargs)
    return run


POWER_ACTIONS = (
    (r"перезагруз|перезапусти компьютер|рестарт", "restart", "Перезагрузить компьютер?"),
    (r"спящ|в сон\b|усыпи|гибернац", "sleep", "Перейти в спящий режим?"),
    (r"заблокируй|блокировк", "lock", "Заблокировать компьютер?"),
    (r"(выключ|заверш|отключ).*(компьютер|комп\b|пк\b|систем|ноутбук)", "shutdown", "Выключить компьютер?"),
)

OPEN_VERBS = ("открой", "открыть", "запусти", "запустить", "включи", "включить",
              "старт", "стартуй", "покажи")
CLOSE_VERBS = ("закрой", "закрыть", "останови", "остановить", "заверши",
               "завершить", "убей", "вырубить", "сверни")

MUSIC_CONTEXT = re.compile(
    r"музык\w*|яндекс\s+музык\w*|трек\w*|песн\w*|композиц\w*|"
    r"music|yandex\s+music|track|song",
    re.IGNORECASE,
)

MUSIC_PAUSE = re.compile(
    r"(?:пауза|паузу|на\s+паузу|поставь\s+на\s+паузу|поставить\s+на\s+паузу|"
    r"останови\w*|остановить|стоп|stop|pause|выключи\w*|прекрати\w*|"
    r"приостанови\w*|приостановить)", re.IGNORECASE,
)
MUSIC_PLAY = re.compile(
    r"(?:плей|плеи|плейй|play|играй|играть|включи\w*|включить|"
    r"запусти\w*|запустить|воспроизведи\w*|воспроизводи\w*|"
    r"продолжи\w*|продолжить|возобнови\w*|возобновить|сними\s+с\s+паузы|resume)",
    re.IGNORECASE,
)
MUSIC_NEXT = re.compile(
    r"(?:следующ\w*|следущ\w*|следуйщ\w*|следуш\w*|следуюший\w*|"
    r"дальше|впер[её]д|некст|next|next\s+track|новый\s+трек|"
    r"друг\w*\s+(?:песн\w*|трек\w*|музык\w*|композиц\w*)|"
    r"переключи\w*(?:\s+на)?\s*(?:следующ\w*|дальше)?|"
    r"включи\w*\s+следующ\w*)", re.IGNORECASE,
)
MUSIC_PREV = re.compile(
    r"(?:предыдущ\w*|предидущ\w*|предущ\w*|прошл\w*|назад|верни\w*\s+назад|"
    r"верни\w*|previous|prev|previous\s+track|старый\s+трек|"
    r"переключи\w*\s+назад|включи\w*\s+предыдущ\w*)", re.IGNORECASE,
)

# О каком видео речь: и слово «видео», и названия сайтов, и «фильм/серия».
VIDEO_CONTEXT = re.compile(
    r"видео|ролик|видосик|видос|фильм\w*|сериал\w*|сери[юя]\b|мультик\w*|"
    r"трансляц\w*|стрим\w*|ютуб\w*|youtube|youtu\.be|"
    r"вк\s*видео|vk\s*видео|vk\s*video|vkvideo|"
    r"рутуб\w*|rutube|твич\w*|twitch|"
    r"кинопоиск\w*|kinopoisk|окко\b|okko|иви\b|ivi\b|"
    r"premier|wink|netflix|нетфликс|дзен\b|dzen|плеер\w*|player",
    re.IGNORECASE,
)
VIDEO_PAUSE = re.compile(
    r"пауз\w*|на\s+паузу|останов\w*|приостанов\w*|стоп\b|стопни\w*|"
    r"выключи\w*|отключи\w*|притормози\w*|тормозни\w*|замор[оа]з\w*|"
    r"поставь\s+на\s+паузу|пауз[аун]\w*|pause|stop",
    re.IGNORECASE,
)
VIDEO_PLAY = re.compile(
    r"включи\w*|включить|запусти\w*|запустить|продолж\w*|возобнов\w*|"
    r"играй|проигр\w*|воспроизв\w*|сними\s+с\s+паузы|разморозь|"
    r"плей\b|play|resume|дальше\s+смотр\w*",
    re.IGNORECASE,
)

SPLIT_RE = re.compile(r"\s*,\s*|\s+(?:и|а также|также|потом|затем|плюс)\s+")
NO_SPLIT = re.compile(r"таймер|погод|градус|врем|созда|напиши|найди|песн|плейлист|"
                      r"вопрос|расскажи|сколько|почему|зачем|как\b|в браузере|в интернете|в инете|загугли|поищи")
QUESTION_MARKERS = re.compile(
    r"^(что|кто|где|когда|почему|зачем|как|какой|какая|какое|какие|сколько|можно|"
    r"правда|правда ли|объясни|расскажи|рассказывай|поведай|переведи|назови|"
    r"перечисли|стоит ли|верно|уточни|добавь|дополни|давай подробнее|"
    r"поподробнее|подробнее)\b"
)


def normalize(text):
    text = (text or "").lower().replace("ё", "е")
    # Не теряем знаки арифметики в письменных и голосовых запросах.
    text = re.sub(r"[^\w\s\-\.\+\*/\^%(),:×÷√]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# ============================ КЛЮЧЕВОЕ СЛОВО ============================


def strip_wake(text):
    words = normalize(text).split()
    for index, word in enumerate(words):
        if word in WAKE_VARIANTS or (len(word) >= 4 and _similar(WAKE_WORD, word) >= 70):
            return True, " ".join(words[index + 1:]).strip()
    joined = "".join(words)
    if WAKE_WORD in joined:
        position = joined.index(WAKE_WORD) + len(WAKE_WORD)
        rebuilt, cursor = [], 0
        for word in words:
            cursor += len(word)
            if cursor > position:
                rebuilt.append(word)
        return True, " ".join(rebuilt).strip()
    return False, normalize(text)


# ============================ РАЗБИЕНИЕ НА ДВА ДЕЙСТВИЯ ============================


def split_commands(cmd):
    if NO_SPLIT.search(cmd):
        return [cmd]
    first_verb = next((verb for verb in OPEN_VERBS + CLOSE_VERBS if cmd.startswith(verb)), None)
    if not first_verb:
        return [cmd]
    parts = [part.strip() for part in SPLIT_RE.split(cmd) if part and part.strip()]
    if len(parts) < 2 or len(parts) > 4:
        return [cmd]
    commands, verb = [], first_verb
    for part in parts:
        found = next((v for v in OPEN_VERBS + CLOSE_VERBS if part.startswith(v)), None)
        if found:
            verb = found
            commands.append(part)
        else:
            if len(part) < 2:
                return [cmd]
            commands.append(f"{verb} {part}")
    return commands


# ============================ ОБРАБОТЧИКИ ============================


_pending_app = None


def _app_command(text):
    # Английское обращение разрешено только для стандартного имени.
    if WAKE_WORD == "арсенал":
        text = re.sub(r"^arsenal[, ]+(?=(?:please )?(?:open|launch|start|close|quit|открой|закрой|запусти)\s)", "арсенал ", text)
    match = re.fullmatch(r"(?:please )?(open|launch|start|close|quit)\s+(.+)",text)
    if not match:
        return text
    verb,name=match.groups()
    name = re.sub(r"[, ]+please$","",name).strip(" .")
    if re.search(r"\b(?:not|never|don|dont|cancel|не|нет|отмена)\b",name):
        return "отмена"
    return ("закрой " if verb in ("close","quit") else "открой ")+name


def _run_app_choice(key,entry,closing,raw,ещё=()):
    if not indexer.local_allowed(entry,raw):
        _say("Нашёл только ссылку или неподходящий ярлык. Назовите установленную программу.")
    elif closing:
        # Ответ короткий, как и на все остальные действия: «Сделано, сэр.»
        _say(DONE if indexer.close_application(key) else indexer.window_message())
    else:
        # Запасные записи того же приложения: если прямой exe сразу завершится
        # с ошибкой, Арсенал сам попробует открыть программу ярлыком AppsFolder.
        запуск = dict(entry)
        запуск["запасные"] = tuple(ещё or ())
        _say(DONE if indexer._launch(запуск) else f"Не удалось запустить {key}.")


def _choose_app(cmd,closing):
    """
    Открывает (или закрывает) самую похожую программу - без вопросов.

    Название сравнивается по написанию и по русскому звучанию («wi-fi dead
    control» = fifine Control Deck, «медиа гет» = mediaget), поэтому берётся
    именно самое близкое. Спрашиваем только в одном случае: если ближайшее
    совпадение совсем слабое - тогда решает обычный поиск по базе.
    """
    global _pending_app
    choices=indexer.близкие_приложения(cmd)
    if closing and not choices and len(indexer.window_target(cmd))>=4:
        choices=indexer.близкие_приложения(cmd,running=indexer.running_names())
    if not choices or choices[0]["score"] < 50:
        return False
    raw=indexer.window_target(cmd)
    for пункт in choices:
        if indexer.local_allowed(пункт["entry"],raw):
            _run_app_choice(пункт["key"],пункт["entry"],closing,raw,пункт.get("ещё") or ())
            return True
    _say("Нашёл только ссылку или неподходящий ярлык. Назовите установленную программу.")
    return True


def _confirm_app(cmd):
    global _pending_app
    key,entry,closing,raw,deadline=_pending_app
    _pending_app=None
    _,answer=strip_wake(cmd)
    if answer.strip(" .,")!="подтверждаю":
        _say("Отменено.")
        return
    if closing and entry.get("running"):
        unchanged=indexer.running_names().get(key)==entry
    else:
        with indexer._db_lock:
            unchanged=indexer.apps_db.get(key)==entry
    if not unchanged or time.monotonic()>deadline:
        _say("Повторите команду с названием программы.")
        return
    _run_app_choice(key,entry,closing,raw)


def _windows_pending_exists():
    global _pending_app
    if _pending_app and time.monotonic()>_pending_app[-1]:
        _pending_app=None
    if _pending_app:
        return True
    with _pending_windows_lock:
        return _pending_windows is not None


def _suggest_windows_action(action, from_model=False):
    global _pending_windows
    if action not in windows_actions.ACTIONS:
        return False
    if not skills.IS_WINDOWS:
        _say("Эта команда работает только в Windows.")
        return True
    keys, label, _message, needs_confirm, needs_window = windows_actions.ACTIONS[action]
    target = windows_actions.snapshot_for(action) if needs_window else None
    if needs_window and target is None:
        _say("Выберите нужное окно и повторите команду голосом: нельзя управлять окном Арсенала.")
        return True
    if from_model or needs_confirm:
        with _pending_windows_lock:
            _pending_windows = (action, target, time.monotonic() + 30.0)
        _say("Правильно понял: " + label + "? Скажите подтвердить или отмена.")
        return True
    ok, message = windows_actions.execute(action, target)
    # Подробную фразу движка не произносим: на действие Арсенал отвечает
    # коротко - «Сделано, сэр.». Она уходит в журнал, чтобы при сбое было
    # что разбирать.
    if indexer.ПОДРОБНО:
        print("[Команды] " + message)
    если_мало = len(message) > 40 or "Отправил" in message
    _say(DONE if ok and если_мало else message)
    return True


def _handle_windows_confirmation(cmd):
    global _pending_windows
    with _pending_windows_lock:
        pending = _pending_windows
        if pending is None:
            return False
        _pending_windows = None
    action, target, deadline = pending
    cmd = re.sub(r"\s+", " ", cmd.replace(",", " ")).strip()
    if time.monotonic() > deadline:
        _say("Время подтверждения истекло. Повторите команду.")
        return True
    cmd = cmd.strip(" .")
    if action in ("LOCK", "CLOSE_WINDOW") and cmd not in ("подтверждаю", "подтвердить"):
        _say("Действие отменено.")
        return
    if re.fullmatch(r"(?:подтверждаю|подтверждаю сэр|подтверждаю мэм|подтверди|подтвердить|да|да сэр|да мэм|выполняй)", cmd):
        ok, message = windows_actions.execute(action, target)
        # Как и на любую другую команду: вслух - короткое «Сделано, сэр.»,
        # подробная фраза движка - в журнал.
        if indexer.ПОДРОБНО:
            print("[Команды] " + message)
        _say(DONE if ok else message)
    elif re.fullmatch(r"(?:отмена|отменить|отмени|нет|не надо|отбой)", cmd):
        _say("Отменил.")
    else:
        _say("Не распознал подтверждение, действие отменено. Повторите команду.")
    return True


def _ask_confirmation(action, question):
    global pending_confirmation
    pending_confirmation = (action, time.monotonic() + 30)
    _say(question + " Скажите «подтверждаю» или «отмена».")


def _handle_power(cmd):
    for pattern, action, question in POWER_ACTIONS:
        if re.search(pattern, cmd):
            _ask_confirmation(action, question)
            return True
    return False


def _confirm_sensitive(cmd):
    global pending_confirmation
    action, deadline = pending_confirmation
    pending_confirmation = None
    if time.monotonic() >= deadline:
        _say("Время подтверждения истекло. Повторите команду.")
        return
    if cmd.strip(" .,!?:") not in ("подтверждаю", "подтвердить"):
        _say("Действие отменено, сэр.")
        return
    if action == "empty_bin":
        ok = skills.empty_recycle_bin()
    else:
        ok = skills.manage_power(action)
    _say(DONE if ok else "Не удалось выполнить действие, сэр.")


# «открой ...» в начале фразы: человек просит ПРОГРАММУ, а не нажатие play.
ПРОСЬБА_ОТКРЫТЬ = re.compile(
    r"^\s*(?:арсенал[,\s]*|сэр[,\s]*)*"
    r"(?:открой|откройте|открыть|запусти|запустите|запустить|"
    r"закрой|закройте|закрыть|заверши|завершите)\b", re.IGNORECASE)


def _просит_открыть_программу(cmd):
    """
    Есть ли в начале фразы команда открыть/закрыть и название программы.

    Нужно, чтобы «открой windows media player legacy» открывало программу, а
    не искало видео в браузере: слово «player» раньше перехватывало команду,
    и Арсенал отвечал «Не нашёл видео в браузере».
    """
    if not cmd or not ПРОСЬБА_ОТКРЫТЬ.search(cmd):
        return False
    try:
        имя, схожесть = indexer.подсказать_приложение(cmd, порог=60)
    except Exception:
        return False
    return bool(имя) and схожесть >= 80


def _видео_не_отозвалось():
    """
    Честный ответ, когда видео есть, но команда до него не дошла.

    Отдельный случай: играет музыка. Тогда «глобальную» мультимедийную
    кнопку Арсенал не жмёт (она остановила бы музыку, а не ролик), и ролик
    может не отозваться. Врать «не нашёл видео» в этом случае неправильно.
    """
    try:
        было = video.последнее() if video is not None else {}
    except Exception:
        было = {}
    if было.get("found"):
        return "Видео нашёл, но браузер не отозвался, сэр."
    return "Не нашёл видео в браузере, сэр."


def _handle_media_or_music(cmd):
    stripped = cmd.strip()

    # «открой <программа>» - это запуск программы, даже если в названии есть
    # слова «media», «player», «music».
    if _просит_открыть_программу(stripped):
        return False

    if VIDEO_CONTEXT.search(stripped):
        pause = bool(VIDEO_PAUSE.search(stripped))
        play = bool(VIDEO_PLAY.search(stripped))
        # «включи видео» - это и «включи», и «видео»: считаем просьбой
        # запустить. Если ролик уже играет, модуль сам ничего не тронет.
        if pause and play:
            pause = False
        if pause or play:
            action = "pause" if pause else "play"
            done = (video.control(action) if video is not None
                    else skills.control_browser_video(action))
            _say(DONE if done else _видео_не_отозвалось())
            return True

    if not MUSIC_CONTEXT.search(stripped):
        return False

    if MUSIC_NEXT.search(stripped):
        действие = "next"
    elif MUSIC_PREV.search(stripped):
        действие = "prev"
    elif MUSIC_PAUSE.search(stripped):
        действие = "pause"
    elif MUSIC_PLAY.search(stripped):
        действие = "play"
    else:
        return False

    # Музыкальные команды выполняются бесшумно: без голосового
    # подтверждения и без озвучивания ошибки.
    сделано = skills.control_yandex_music(действие)

    # «Включи музыку», а программа не запущена - открываем её и говорим
    # «Сделано, сэр.»: иначе команда выглядела бы как проигнорированная.
    if not сделано and действие == "play":
        try:
            import music
            if not music.anything_running() and music.launch(
                    wait=False, activate=True):
                _say(DONE)
        except Exception as exc:
            print(f"[Музыка] {exc}")
    return True


def _handle_social(cmd):
    if not re.search(r"позвони|набери|вызови|созвонись|ответь на звонок|прими звонок|"
                     r"отклони|сбрось|положи трубку|трансл|демонстрац|подели\w* экран|"
                     r"покажи экран|микрофон", cmd):
        return False
    if "экран" in cmd and re.search(r"^(открой|запусти)", cmd):
        return False
    response = skills.social_action(cmd)
    if not response:
        return False
    _say(response)
    return True


def _handle_music_request(cmd):
    """
    Открыть Яндекс Музыку, если о ней просят не с самого начала фразы.

    Ловим только просьбы об открытии - «поставь на паузу музыку»,
    «следующий трек» и прочее управление сюда не попадает, им
    занимается _handle_media_or_music.
    """
    if "музык" not in cmd:
        return False
    if re.search(r"закрой|закрыть|останови|остановить|выключи|выруби", cmd):
        return False
    if re.search(r"открой|открыть|запусти|запустить|включи|включить|"
                 r"покажи|старт|верни|свернут", cmd):
        return _handle_open(cmd)
    # «яндекс музыка» без глагола - тоже просьба открыть, если во фразе
    # нет другого действия (трек, пауза, громкость).
    if len(cmd.split()) > 3 or re.search(
            r"пауза|трек|песн|громкост|тише|громче|выключ", cmd):
        return False
    return _handle_open(cmd)


def _handle_open(cmd):
    target = re.sub(r"^\S+\s*", "", cmd) if cmd.split() else cmd
    if not target.strip():
        _say("Что открыть, сэр?")
        return True

    if "музык" in target.lower():
        # Только выбранный клиент; общий fallback здесь недопустим.
        # Запуск музыки, как и остальные музыкальные команды, бесшумный.
        #
        # ВАЖНО: ждать появления окна здесь нельзя. Клиент запускается
        # 5-15 секунд, и всё это время Арсенал не слышал бы следующие
        # команды - со стороны это и выглядело как зависание.
        try:
            import music
            # activate=True - значит «покажи мне музыку»: если она уже
            # работает, окно поднимается на передний план. Иначе команда
            # «открой» молча ничего не делала бы.
            if music.launch(wait=False, activate=True):
                # Открытие музыки подтверждаем вслух: иначе непонятно,
                # сработала ли команда. Сами команды (пауза, трек) при
                # этом остаются бесшумными.
                _say(DONE)
            else:
                # Не вышло - говорим почему, а не молчим.
                причина = music.last_reason()
                if причина:
                    print(f"[Музыка] {причина}")
                _say("Не смог открыть Яндекс Музыку, сэр.")
        except Exception as exc:
            print(f"[Музыка] {exc}")
            _say("Не смог открыть Яндекс Музыку, сэр.")
        return True

    про_сайт = bool(re.search(r"\b(?:сайт|в браузере|в интернете|в инете)\b",cmd)
                    or target in ("браузер","интернет","инет")
                    or re.fullmatch(r"[\w.-]+\.(?:ru|com|net|org|io|рф)",target))
    if про_сайт:
        _say(DONE if indexer.search_web(cmd) else "Не удалось открыть сайт.")
        return True
    # Знакомые программы Windows (блокнот, калькулятор, paint, корзина,
    # диспетчер задач) открываем сразу, без перебора базы ярлыков: это и
    # правильный ответ, и на сотни миллисекунд быстрее.
    системная = indexer.быстрое_открытие(cmd)
    if системная is not None:
        if системная:
            _say(DONE)
        else:
            _say("Не смог открыть " + target + ", сэр.")
        return True
    if _choose_app(cmd,False):
        return True
    if indexer.open_application(cmd,allow_sites=про_сайт):
        _say(DONE)
    else:
        _say(f"Не нашёл {target} на компьютере. Уточните название программы.")
    return True


def _handle_music_close_request(cmd):
    """
    Закрыть Яндекс Музыку, если об этом просят словами «выключи»,
    «останови», «заверши», «убей».

    Отличаем от паузы так: если во фразе есть «музык» и нет слов про
    трек («пауза», «трек», «песня», «играть»), то это закрытие.
    """
    if "музык" not in cmd:
        return False
    if not re.search(r"^(выключи|выключить|останови|остановить|заверши|"
                     r"завершить|убей|прибей|погаси)\b", cmd):
        return False
    if re.search(r"пауз|трек|песн|играй|играть|громкост|следующ|предыдущ",
                 cmd):
        return False
    return _handle_close(cmd)


def _закрыть_музыку_напрямую():
    """
    Запасное закрытие музыки на случай старого music.py.

    Ищем процессы по именам, которые встречаются у Яндекс Музыки, и
    завершаем их. Служебные процессы Windows не трогаем.
    """
    try:
        import psutil
    except Exception:
        return False, "нет библиотеки psutil: pip install psutil"

    имена = {"y.music.exe", "yandex.music.exe", "музыка.exe",
             "яндекс музыка.exe", "yandexmusic.exe"}
    служебные = {"applicationframehost.exe", "explorer.exe", "dllhost.exe",
                 "runtimebroker.exe", "windowstinput.exe"}
    закрыто = 0
    try:
        for proc in psutil.process_iter(["pid", "name"]):
            имя = (proc.info.get("name") or "").strip().lower()
            if имя in служебные or not имя:
                continue
            if имя not in имена:
                continue
            try:
                proc.terminate()
                закрыто += 1
            except Exception:
                continue
    except Exception as exc:
        return False, str(exc)
    return (True, "Закрыл Яндекс Музыку.") if закрыто else (
        False, "Нечего закрывать: Яндекс Музыка не запущена.")


def _handle_close(cmd):
    if re.search(r"компьютер|комп\b|пк\b|систем|ноутбук", cmd):
        return False

    # Яндекс Музыка закрывается своим путём: у магазинной версии процесс
    # называется y.music.exe, и обычный поиск по слову «музыка» его не
    # находит - Арсенал отвечал «такое приложение не запущено».
    if "музык" in cmd:
        try:
            import music
            if not hasattr(music, "close"):
                # Старый music.py рядом с новым main.py: закрытия в нём
                # ещё нет. Говорим прямо, что нужно обновить файл, и
                # всё равно пробуем закрыть своими силами.
                print("[Музыка] music.py устарел: в нём нет закрытия. "
                      "Скопируйте music.py из архива с заменой.")
                получилось, причина = _закрыть_музыку_напрямую()
            else:
                получилось, причина = music.close()
            if получилось:
                _say(DONE)
            else:
                print(f"[Музыка] {причина}")
                _say("Не смог закрыть Яндекс Музыку, сэр. " + причина)
        except Exception as exc:
            print(f"[Музыка] {exc}")
            _say("Не смог закрыть Яндекс Музыку, сэр.")
        return True

    if _choose_app(cmd,True):
        return True
    if indexer.close_application(cmd):
        _say(DONE)
    else:
        _say(indexer.window_message())
    return True


# В памяти одна тема и последняя пара реплик. После смены темы запоздавший
# ответ из фонового потока не должен занять место нового.
_dialog_lock = threading.Lock()
_dialog_id = 0
_dialog = None
DIALOG_TTL = 120.0


def _begin_turn(cmd):
    global _dialog, _dialog_id
    kind = brain.followup_kind(cmd)
    with _dialog_lock:
        _dialog_id += 1
        if not kind or kind == "reset" or (_dialog and time.monotonic() >= _dialog[0]):
            _dialog = None
            brain._последний_вопрос[0] = ""
        return kind, _dialog


def _record_answer(cmd, previous, ticket):
    global _dialog
    with _dialog_lock:
        if ticket != _dialog_id:
            return
    parts = []
    for part in _answer_stream(cmd, previous=previous):
        parts.append(part)
        yield part
    answer = "".join(parts).strip()
    if not answer or answer.startswith(("Не удалось", "Не знаю", "Пока нечего", "Не нашёл",
                                         "Ответ не удалось", "Интернета нет")):
        return
    topic = previous[1] if previous else cmd
    if not previous and brain.просят_подробнее(cmd):
        topic = brain.тема_для_подробного(cmd, "") or cmd
    with _dialog_lock:
        if ticket == _dialog_id:
            _dialog = (time.monotonic() + DIALOG_TTL, topic[:350], cmd[:350], answer[:3500])


def _answer_stream(cmd, first_timeout=10.0, idle_timeout=10.0, previous=None):
    """Отдаёт ответ кусками: голос стартует до конца генерации."""
    box = queue.Queue()
    # Ответ может ожидать интернет-источник; неподтверждённый fallback отключён.
    first_timeout = max(first_timeout, 55.0)
    idle_timeout = max(idle_timeout, 55.0)

    def producer():
        try:
            if previous and brain.followup_kind(cmd) == "follow":
                box.put(brain.followup_answer(cmd, *previous[1:]))
            else:
                question = ("расскажи подробнее про " + previous[1]) if previous else cmd
                for piece in ask_llm_stream(question):
                    box.put(piece)
        except Exception as exc:
            print(f"[Мозг] {exc}")
        finally:
            box.put(None)

    _llm_pool.submit(producer)

    spoken = False
    timeout = first_timeout
    while True:
        try:
            piece = box.get(timeout=timeout)
        except queue.Empty:
            print("[Мозг] Превышен лимит времени.")
            break
        if piece is None:
            break
        spoken = True
        timeout = idle_timeout
        yield piece

    if not spoken:
        yield "Не удалось найти ответ, сэр."


# Что выбросить из фразы, чтобы остался только поисковый запрос.
_ПОИСК_МУСОР = re.compile(
    r"\b(арсенал|пожалуйста|будь добр|мне|нам|это|сам|быстро)\b|"
    r"\b(найди|найти|поищи|поискать|ищи|искать|загугли|погугли|гугли|"
    r"посмотри|проверь|открой|покажи|смотри)\b|"
    r"\b(в|во|на)\s+(браузере|интернете|инете|сети|вебе|гугле|яндексе)\b|"
    r"\b(браузере|интернете|инете|сети|вебе|гугле|яндексе)\b",
    re.IGNORECASE)


def _поисковый_запрос(cmd):
    """Очищает фразу от «найди в браузере» и оставляет суть запроса."""
    запрос = _ПОИСК_МУСОР.sub(" ", cmd or "")
    запрос = re.sub(r"\s+", " ", запрос).strip(" ?!.,")
    return запрос


def _handle_web_search(cmd):
    """
    Ищет в браузере по умолчанию. Возвращает None, если это не просьба о
    поиске, и True, если поиск выполнен (или чётко объяснено, почему нет).

    Всегда пробуем открыть именно браузер по умолчанию: либо готовый сайт
    (если запрос совпал с известным), либо страницу поиска.
    """
    # «Арсенал расскажи подробнее» - это просьба продолжить прошлый ответ, а
    # не поиск. Раньше такая фраза открывала браузер: в ней нет слова
    # «браузер», но её разбирал поиск по совпадению слов.
    try:
        import brain as _brain
        if _brain.просят_подробнее(cmd):
            return None
    except Exception:
        pass
    запрос = _поисковый_запрос(cmd)
    признак = re.search(r"(в браузере|в интернете|в инете|в сети|загугли|"
                        r"погугли|поищи|ищи в|найди в|посмотри в|"
                        r"что такое|кто такой)", cmd)
    if not признак:
        return None
    if not запрос:
        # «найди в браузере» без темы - открываем поиск, а не молчим.
        ok = indexer.открыть_в_браузере("https://ya.ru")
        _say(DONE if ok else "Не смог открыть браузер, сэр.")
        return True
    try:
        ok = indexer.search_web(запрос)
    except Exception as exc:
        print(f"[Браузер] Поиск не удался: {exc}")
        ok = False
    if ok:
        _say(DONE)
    else:
        _say("Не смог открыть браузер, сэр.")
    return True


# Короткий контекст калькулятора, только в памяти текущего процесса.
_math_context = None
_NUMBER = r"-?\d{1,15}(?:[.,]\d{1,10})?"
_OPERATIONS = {
    "плюс": "+", "прибавь": "+", "прибавить": "+",
    "минус": "-", "вычти": "-", "вычесть": "-",
    "умножь": "*", "умножить": "*", "раздели": "/", "разделить": "/",
    "подели": "/", "поделить": "/", "в степени": "**",
}


def _math_tail(text):
    """Возвращает только арифметику. Никаких свободных команд без обращения."""
    if len(text) > 90:
        return None
    text = re.sub(r"^(?:а |и )?(?:теперь |еще )?", "", text.strip(" .,!?:"))
    text = _spoken_math_numbers(text)
    if text in ("в квадрате", "в квадрат", "возведи в квадрат", "квадрат"):
        return "**2"
    if text in ("в кубе", "в куб", "возведи в куб", "куб"):
        return "**3"
    if text in ("корень", "квадратный корень", "извлеки корень"):
        return "sqrt"
    match = re.fullmatch(r"(" + "|".join(_OPERATIONS) + r")(?: на)? (" + _NUMBER + r")", text)
    if match:
        return _OPERATIONS[match[1]] + match[2]
    return None


def _math_active():
    return _math_context is not None and time.monotonic() < _math_context[1]


def _remember_number(value, waiting=False):
    global _math_context
    _math_context = None
    if isinstance(value, str) and re.fullmatch(_NUMBER, value):
        _math_context = (value, time.monotonic() + 20, waiting)


def _continue_math(cmd):
    global _math_context
    previous = _math_context[0] if _math_active() else None
    _math_context = None
    if previous is not None:
        if cmd.strip(" .,!?:") in ("отмена", "отмени", "не надо", "забудь"):
            _say("Отменил.")
            return True
        op = _math_tail(cmd)
        if op:
            expression = ("корень из " + previous if op == "sqrt"
                          else "(" + previous + ")" + op)
            if _answer_local(expression):
                return True
            _say("Не удалось вычислить.")
            return True
    if len(cmd) <= 48:
        number = _spoken_math_numbers(cmd.strip(" .!?"))
        if re.fullmatch(_NUMBER, number):
            _remember_number(number, waiting=True)
            _say(f"Что сделать с числом {number}?")
            return True
    return False


def _answer_local(cmd):
    value = try_math(cmd)
    if value is not None:
        _remember_number(value)
    answer = _math_reply(value) if value is not None else _conversation_reply(cmd)
    if answer is None:
        return False
    _flush_replies()
    _REPLY_COUNTER[0] += 1
    voice_speak_stream(iter((answer,)))
    return True


def _handle_question(cmd, previous=None):
    # Без интернета облачный GigaChat недоступен. Раньше Арсенал в этом
    # случае молчал почти минуту, а потом всё равно ничего не отвечал.
    # Теперь сразу говорим как есть - и напоминаем, что команды на
    # компьютере работают и без сети: открыть программу, файл, папку.
    try:
        import listener as _слух
        проверка = getattr(_слух, "_интернет_есть", None)
        if callable(проверка) and not проверка():
            _say("Интернета нет, сэр. Отвечать на вопросы я сейчас не могу, "
                 "но команды на компьютере работают: скажите «открой» и "
                 "название программы, файла или папки.")
            return True
    except Exception:
        pass
    # Отмечаем время вопроса: в журнале будет видно, сколько секунд ждали.
    try:
        начать_отсчёт()
    except Exception:
        pass
    print("Думаю...")
    _flush_replies()
    _REPLY_COUNTER[0] += 1
    voice_speak_stream(_record_answer(cmd, previous, _dialog_id))
    return True


# ============================ МАРШРУТИЗАТОР ============================


def route(cmd):
    global AUTOMATION_MODE, pending_confirmation
    cmd = normalize(cmd)
    if not cmd:
        return

    if _handle_windows_confirmation(cmd):
        return

    if pending_confirmation:
        _confirm_sensitive(cmd)
        return
    if _pending_app:
        _confirm_app(cmd)
        return
    cmd = _app_command(cmd)

    if re.search(r"^(замолчи|тихо|молчи|хватит|заткнись)\b", cmd):
        stop_speaking()
        return

    # Отрицание не должно случайно запустить приложение через нечёткий поиск.
    if re.search(r"\bне\s+(?:(?:надо|нужно)\s+)?(?:выключи|выключать|выключить|перезагрузи|перезагружать|перезагрузить|очищать|очисти|очистить|закрой|открой|открывай|открыть|открывайте|запускай|запустить|"
                 r"закрывай|закрыть|сворачивай|сверни|включай|выключай|"
                 r"перезагружай|блокируй|удаляй|очищай|делай)\b", cmd):
        _say("Хорошо, не буду выполнять это действие.")
        return

    # Сохраняем действие и название, убираем только вежливое обрамление.
    if re.match(r"^(?:пожалуйста[, ]+)?(?:закрой(?:те)?|закрыть|открой(?:те)?|запусти|сверни(?:те)?)\b", cmd):
        cmd = re.sub(r"^пожалуйста[, ]+", "", cmd)
        cmd = re.sub(r"[, ]+пожалуйста[.!]*$", "", cmd)
        cmd = re.sub(r"^(закрой|открой|сверни)те\b", r"\1", cmd)
        cmd = re.sub(r"^(закрой|открой|сверни|запусти)[, ]+пожалуйста[, ]+", r"\1 ", cmd)
        cmd = cmd.strip(" .!,")
        if re.search(r"\b(?:не|отмена|отмени)\b", cmd):
            _say("Отменено.")
            return
    nickname = indexer.nickname_request(cmd)
    if nickname is not None:
        _say(nickname)
        return

    if skills.is_clock_request(cmd):
        _say(skills.get_time_and_date(cmd))
        return

    # Вопросы не должны вызывать действия из-за совпадения слов, например
    # «что такое микрофон» не должно переключать микрофон в мессенджере.
    # Время, погода и баланс оставлены специальным штатным навыкам.
    if QUESTION_MARKERS.match(cmd):
        builtin_question = (re.search(
            r"^(?:какая|какая сейчас|какая сегодня|что с)\s+погод|"
            r"на улице|за окном|сколько градусов на улице|"
            r"(остал|скольк).*(токен|лимит)", cmd))
        if not builtin_question:
            if not _answer_local(cmd):
                _handle_question(cmd)
            return

    # Однозначные сочетания Windows проверяем раньше, чем общие слова
    # «окно» и «открой»: они не должны открывать консоль или PyCharm.
    win_action = windows_actions.parse_rule(cmd)
    if win_action and _suggest_windows_action(win_action):
        return

    # «Закрой окно Стима» относится к программе, «закрой окно» — к Арсеналу.
    cmd = re.sub(r"^(закрой|закрыть|сверни|открой) окно (?!арсенал|консол|управлен|интерфейс)(?=\S)", r"\1 ", cmd)
    # --- окно управления ---
    if re.search(r"\b(открой|покажи|верни|разверни|вызови)\b.*"
                 r"\b(консол|рабоч(ее|ую) простр|окно\b|панел|интерфейс)", cmd):
        if console_ui.show():
            _say(DONE)
        else:
            _say("Окно недоступно, сэр.")
        return
    if re.search(r"\b(закрой|скрой|сверни|спрячь|убери)\b.*"
                 r"\b(консол|рабоч(ее|ую) простр|окно\b|панел|интерфейс)", cmd):
        if console_ui.hide():
            _say("Свернул, сэр.")
        else:
            _say("Окно и так закрыто, сэр.")
        return

    # --- добавить своё слово активации (проверяем до смены слова) ---
    match = re.search(r"(?:добавь|запомни|создай)\s+(?:новое\s+)?"
                      r"(?:слово|имя|обращение)(?:\s+активации|\s+отклика)?"
                      r"\s+(?:на\s+)?([а-яa-z]+)", cmd)
    if match:
        ok, message = config.add_custom_word(match.group(1))
        _say(f"Добавил слово {match.group(1)}, сэр." if ok
             else "Не получилось, сэр. " + message)
        return

    # --- смена слова активации голосом ---
    match = re.search(r"(?:смени|поменяй|измени|новое)\s+(?:слово|имя|обращение)"
                      r"(?:\s+активации|\s+отклика)?\s+(?:на\s+)?([а-яa-z]+)", cmd)
    if match:
        ok, message = config.set_wake_word(match.group(1))
        if ok:
            _say(f"Теперь меня зовут {config.get('wake_word')}, сэр.")
        else:
            _say("Не подходит, сэр. " + message)
        return

    # --- смена темы голосом ---
    match = (re.search(r"(?:смени|поменяй|измени|поставь|включи|сделай)\s+тему"
                       r"(?:\s+(?:на|оформления))?\s*([а-я]+)?", cmd)
             or re.search(r"(?:смени|поменяй|измени|поставь|включи|сделай)\s+"
                          r"(?:на\s+)?([а-я]+)\s+тему", cmd))
    if match:
        import config as _cfg
        name = (match.group(1) or "").strip()
        titles = {_cfg.THEMES[key]["title"].lower(): key for key in _cfg.THEMES}
        aliases = {"ночную": "night", "ночная": "night", "тёмную": "night",
                   "темную": "night", "графит": "graphite", "графитовую": "graphite",
                   "чёрную": "amoled", "черную": "amoled", "матрицу": "matrix",
                   "матрица": "matrix", "океан": "ocean", "терминал": "amber",
                   "светлую": "light", "светлая": "light", "янтарную": "amber"}
        key = aliases.get(name) or titles.get(name)
        if key:
            _cfg.set_value("theme", key)
            if console_ui.exists():
                console_ui._ui.call(console_ui._ui.apply_theme)
            _say("Готово, сэр.")
        else:
            names = ", ".join(_cfg.THEMES[k]["title"] for k in _cfg.THEMES)
            _say(f"Не знаю такой темы, сэр. Есть: {names}.")
        return

    # --- скорость речи голосом ---
    if re.search(r"(говори|читай|озвуч\w*)\s+(быстрее|побыстрее)", cmd):
        order = ["x-slow", "slow", "medium", "fast", "x-fast"]
        now = config.get("rate")
        index = min(order.index(now) + 1 if now in order else 3, len(order) - 1)
        config.set_value("rate", order[index])
        _say("Готово, сэр.")
        return
    if re.search(r"(говори|читай|озвуч\w*)\s+(медленнее|помедленнее)", cmd):
        order = ["x-slow", "slow", "medium", "fast", "x-fast"]
        now = config.get("rate")
        index = max(order.index(now) - 1 if now in order else 1, 0)
        config.set_value("rate", order[index])
        _say("Готово, сэр.")
        return

    # "сколько осталось токенов" - проверка остатка нейросети
    if re.search(r"(остал|скольк).*(токен|лимит)|токен.*остал", cmd):
        try:
            from brain import gigachat_api as _giga
            if _giga is None:
                _say("Нейросеть не подключена, сэр.")
            else:
                import arsenal_balance
                if not config.get("use_gigachat", True):
                    _say("GigaChat выключен в настройках.")
                elif not _giga.AUTH_KEY:
                    _say("Ключ GigaChat не настроен.")
                else:
                    _say(arsenal_balance.voice())
        except Exception:
            _say("Не удалось проверить остаток, сэр.")
        return

    if "автоматизац" in cmd:
        if re.search(r"включ|запус|(?<!де)актив", cmd):
            AUTOMATION_MODE = True
            _say("Автоматизация включена, слушаю все команды, сэр.")
            return
        if re.search(r"выключ|отключ|стоп|деактив|прекрат", cmd):
            AUTOMATION_MODE = False
            _say("Автоматизация выключена, ожидаю слова.")
            return

    if _handle_power(cmd):
        return

    if "корзин" in cmd and re.search(r"очист|опустош|удали|почист", cmd):
        _ask_confirmation("empty_bin", "Очистить корзину без возможности восстановления?")
        return

    if re.search(r"^созда", cmd) and re.search(r"папк|текстов|документ|файл|заметк", cmd):
        _say(skills.create_desktop_item(cmd))
        return

    if "таймер" in cmd and re.search(r"\b(?:отмени|отменить|отмена|выключи|сбрось|останови|удали)\b", cmd):
        _say(skills.cancel_timers())
        return
    if "таймер" in cmd or "будильник" in cmd or re.search(r"(засеки|поставь|поставить)\s+\d", cmd):
        _say(skills.set_timer(cmd))
        return

    if re.search(r"(обнови|пересканируй|перескан|заново)\s*(базу|приложен|компьютер|список)", cmd):
        indexer.rescan_now()
        _say("Начал сканирование компьютера, сэр.")
        return

    if cmd == "сверни":
        _say("Какое окно свернуть?")
        return
    if cmd.startswith("сверни "):
        ok = indexer.minimize_application(cmd.split(" ", 1)[1])
        _say(DONE if ok else "Не нашёл одно подходящее окно. Уточните название.")
        return

    # Закрытие музыки проверяем до управления треком.
    if _handle_music_close_request(cmd):
        return

    if _handle_media_or_music(cmd):
        return

    # Телемост: «возьми трубку», «положи трубку», «выключи микрофон»,
    # «включи камеру», «покажи экран», «кто звонит». Стоит ДО общего блока
    # мессенджеров: там те же слова приводят к нажатию горячих клавиш
    # наугад, а здесь мы сначала ищем настоящую кнопку на экране.
    if calls is not None:
        ответ_звонка = calls.request(cmd)
        if ответ_звонка:
            _say(ответ_звонка)
            return

    if _handle_social(cmd):
        return

    # ВАЖНО: просьбу «найди/поищи в браузере» проверяем ПЕРВОЙ. Иначе фраза
    # «найди в браузере погода» попадала в погоду: Арсенал сообщал погоду
    # Сургута (город по умолчанию) и ничего не открывал.
    поиск_в_браузере = _handle_web_search(cmd)
    if поиск_в_браузере is not None:
        return

    if (re.search(r"погод|температур|сколько градус|на улице холодно|тепло на улице", cmd)
            and not re.search(r"браузер|интернет|инет|сайт|загугли|поищи", cmd)):
        _say(skills.get_weather(cmd))
        return

    # Свободные формулировки про Windows — только разрешённый код из списка
    # и только после явного подтверждения пользователя. Локальной модели
    # больше нет, поэтому разбор идёт простыми правилами.
    if windows_actions.looks_like_windows_request(cmd):
        action = windows_actions.classify_with_model(cmd)
        if action:
            _suggest_windows_action(action, from_model=True)
        else:
            _say("Не понял действие Windows. Уточните, что открыть или как изменить окно.")
        return

    if any(cmd.startswith(verb) for verb in CLOSE_VERBS):
        if _handle_close(cmd):
            return

    if any(cmd.startswith(verb) for verb in OPEN_VERBS):
        if _handle_open(cmd):
            return

    # «Запусти яндекс музыку», «включи музыку», «яндекс музыка» - те же
    # просьбы открыть, только глагол не в начале фразы или его нет вовсе.
    # Без этого Арсенал отвечал «не понял» на вполне обычные слова.
    if _handle_music_request(cmd):
        return

    if re.search(r"параметр|настройк", cmd) and indexer.open_settings(cmd):
        _say(DONE)
        return

    # Сначала калькулятор: иначе короткое «2 + 2» может быть ошибочно
    # принято поиском приложений за название программы и что-то запустить.
    if _answer_local(cmd):
        return

    # Голое имя приложения допускаем только при точном совпадении в базе
    # или точном алиасе; нечёткий поиск превращал короткие вопросы в запуск.
    if len(cmd.split()) == 1:
        name = indexer.normalize(cmd)
        alias = indexer.ALIASES.get(name, name)
        with indexer._db_lock:
            exact = name in indexer.apps_db or indexer.normalize(alias) in indexer.apps_db
        if exact:
            ok = indexer.open_application(cmd,allow_sites=False)
            _say(DONE if ok else "Не удалось открыть приложение.")
            return

    _handle_question(cmd)


@_serialized
def process_command(text):
    cmd = normalize(text)
    if not cmd:
        return
    try:
        pending = pending_confirmation or _windows_pending_exists()
        kind, previous = _begin_turn("" if pending else cmd)
        if pending:
            _remember_number(None)
            route(cmd)
        elif kind:
            _remember_number(None)
            if kind == "reset":
                _say("Тему сбросил.")
            elif not previous:
                _say("Уточните тему вопроса, сэр.")
            elif kind == "repeat":
                _say(previous[3])
            else:
                _handle_question(cmd, previous=previous)
        elif not _continue_math(cmd):
            for part in split_commands(cmd):
                route(part)
                # Подтверждение принимается только следующим сообщением.
                if pending_confirmation or _windows_pending_exists():
                    _REPLY_BUFFER[:] = _REPLY_BUFFER[-1:]
                    break
        _flush_replies()
    finally:
        _REPLY_BUFFER.clear()


# ============================ ЦИКЛ ============================


@_serialized
def handle_input(text):
    global followup_until
    if not text or not text.strip():
        return
    lowered = _app_command(normalize(text))

    if pending_confirmation or _windows_pending_exists():
        print(f"Вы: {text}")
        process_command(lowered)
        return

    if _math_active() and _math_context[2] and (
            lowered.strip(" .,!?:") in ("отмена", "отмени", "не надо", "забудь")
            or _math_tail(lowered)):
        print(f"Вы: {text}")
        process_command(lowered)
        return

    if AUTOMATION_MODE:
        found, rest = strip_wake(lowered)
        command = rest if found else lowered
        if not command:
            return
        print(f"Вы (авто): {text}")
        process_command(command)
        return

    if followup_until > time.time():
        followup_until = 0.0
        print(f"Вы: {text}")
        first, _, tail = lowered.partition(" ")
        process_command(tail if first.strip(".,:") in WAKE_VARIANTS else lowered)
        return

    found, rest = strip_wake(lowered)
    if not found:
        return
    print(f"Вы: {text}")
    if not rest:
        _say("Слушаю, сэр.")
        _flush_replies()
        followup_until = time.time() + FOLLOWUP_WINDOW
        return
    process_command(rest)


@_serialized
def handle_text_input(text):
    """В окне письменная команда не требует слова активации."""
    global followup_until
    if not text or not text.strip():
        return
    command = _app_command(normalize(text))
    first = command.split()[0] if command.split() else ""
    if first.strip(".,:") in WAKE_VARIANTS:
        command = command[len(first):].strip()
    print(f"Вы: {text}")
    followup_until = 0.0
    if not command:
        _say("Слушаю, сэр.")
        _flush_replies()
        return
    process_command(command)


def _single_instance():
    """
    Не даём запустить вторую копию: иначе два Арсенала дерутся за микрофон.
    Если копия уже есть - показываем её окно и выходим.
    """
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW(None, False, "Arsenal_Assistant_Mutex")
        if kernel32.GetLastError() == 183:      # ERROR_ALREADY_EXISTS
            user32 = ctypes.windll.user32
            hwnd = user32.FindWindowW(None, "Арсенал - рабочее пространство")
            if hwnd:
                user32.ShowWindow(hwnd, 9)      # SW_RESTORE
                user32.SetForegroundWindow(hwnd)
            return False
    except Exception:
        pass
    return True


def _log_crash(exc):
    """Записывает ошибку в файл: под ярлыком консоли нет, иначе не увидеть."""
    try:
        import traceback
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "ошибка.log")
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("\n" + "=" * 60 + "\n")
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
            handle.write("".join(traceback.format_exception(
                type(exc), exc, exc.__traceback__)))
        return path
    except Exception:
        return ""


def main():
    text_mode = "--text" in sys.argv
    indexer.scan_drives_background(force="--rescan" in sys.argv)

    if text_mode:
        print("Текстовый режим. Пишите команды. Ctrl+C - выход.")
        global AUTOMATION_MODE
        AUTOMATION_MODE = True
        while True:
            try:
                line = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            if line in ("выход", "exit", "quit"):
                break
            handle_input(line)
            wait_speech_complete(timeout=30)
        return

    # ---- обычный режим: окно управления + слух в фоне ----
    # Если Арсенал запущен из Арсенал.bat или из командной строки (python.exe),
    # у него есть своя консоль, и она висит поверх окон всю сессию - это
    # выглядит как «Арсенал открывает чёрную командную строку». Прячем её:
    # интерфейс - окно программы, а не консоль. Консоль PyCharm не трогаем.
    indexer.спрятать_свою_консоль()

    no_window = "--no-window" in sys.argv or not console_ui.TK_OK

    if no_window:
        _assistant_loop()
        return

    # Печать дублируется в окно; настоящая консоль тоже продолжает работать
    console_ui.capture_output()
    _apply_all_settings()

    window = console_ui.start(on_command=handle_text_input,
                              visible=bool(config.get("show_window_on_start", True)))
    if window is None:
        _assistant_loop()
        return

    worker = threading.Thread(target=_assistant_loop, daemon=True)
    worker.start()

    try:
        console_ui.run()          # окно держит главный поток
    except KeyboardInterrupt:
        pass
    finally:
        # окно закрыли насовсем - гасим ассистента
        _stop_flag.set()
        try:
            stop_speaking()
        except Exception:
            pass


_stop_flag = threading.Event()
# Когда слух последний раз отдавал управление. Нужно сторожу слуха, чтобы
# заметить: цикл слуха перестал двигаться.
_слух_отвечал = [0.0]


def _сторож_слуха():
    """
    Держит слух живым всё время работы.

    Раз в 10 секунд смотрит, двигается ли цикл слуха. Если он молчит дольше
    двух минут (раньше это выглядело как «перестал слышать до перезапуска»),
    просит переоткрыть тот же микрофон и при необходимости поднимает
    постоянный читатель заново. Устройство не меняется никогда.
    """
    import time as _time
    while not _stop_flag.is_set():
        _time.sleep(10)
        try:
            отметка = _слух_отвечал[0]
            if not отметка or _time.monotonic() - отметка < 120:
                continue
            print("[Слух] Слух не отвечает дольше двух минут - оживляю "
                  "тот же микрофон.")
            import listener as _l
            _l._просьба_обновить.set()
            читатель = getattr(_l, "_mic_reader", None)
            if читатель is None or not читатель.жив():
                _l._стартовать_читателя()
            _слух_отвечал[0] = _time.monotonic()
        except Exception:
            continue


def _assistant_loop():
    """Основной цикл слуха. Работает в фоновом потоке, когда открыто окно."""
    # Пока ассистент здоровается, в фоне узнаём погоду: тогда первый
    # же вопрос о ней получит ответ сразу, без ожидания интернета.
    try:
        import weather
        weather.warm_up()
    except Exception:
        pass
    # Сторож микрофона: держит слух живым всё время работы. Без него поток
    # PortAudio на Windows иногда умирает молча, и Арсенал «перестаёт
    # слышать» до перезапуска программы. Устройство сторож не меняет -
    # только оживляет поток ТОГО ЖЕ микрофона.
    try:
        import listener as _listener
        _listener.watch_microphone()
        print("[Слух] Сторож микрофона запущен: слух проверяется каждые "
              "2 секунды.")
    except Exception as exc:
        print(f"[Слух] Сторож микрофона не запустился: {exc}")

    # Постоянный читатель: микрофон читается всегда, даже во время
    # распознавания и ответа. Без этого через время поток переполнялся и
    # слух пропадал до перезапуска программы.
    try:
        _listener._стартовать_читателя()
    except Exception as exc:
        print(f"[Слух] Постоянное чтение микрофона не поднялось: {exc}")

    # Сторож самого слуха: если цикл слуха замолчал надолго (например,
    # залипло чтение), он оживляет поток принудительно.
    threading.Thread(target=_сторож_слуха, name="hear-watchdog",
                     daemon=True).start()

    print("Система запущена. Ожидание ключевого слова...")
    voice_speak("К работе готов, сэр.")
    wait_speech_complete(timeout=15)

    idle_errors = 0
    while not _stop_flag.is_set():
        try:
            heard = listen_command()
            _слух_отвечал[0] = time.monotonic()
            if not heard:
                continue
            idle_errors = 0
            spoke_before = _REPLY_COUNTER[0]
            handle_input(heard)
            # Ответ теперь всегда от облачного GigaChat: ждать минутами нечего.
            wait_speech_complete(timeout=60)
            # баннер обновляем только если ассистент действительно ответил,
            # иначе фоновая речь плодила бы "Слушаю..." без конца
            if _REPLY_COUNTER[0] != spoke_before:
                arm_listen_banner()
        except KeyboardInterrupt:
            print("\nВыключение...")
            stop_speaking()
            _stop_flag.set()
            break
        except Exception as exc:
            idle_errors += 1
            if idle_errors <= 3:
                print(f"[Ошибка цикла] {exc}")
            elif idle_errors % 20 == 0:
                print(f"[Ошибка цикла x{idle_errors}] {exc}")
            if idle_errors >= 5 and idle_errors % 5 == 0:
                # Цепочка сбоев подряд. Перезапускаем звук и ОБНОВЛЯЕМ поток
                # микрофона - тем же самым устройством, что выбрано в
                # настройках. Другой вход Арсенал не берёт.
                try:
                    stop_speaking()
                    import listener as _listener
                    _listener.обновить_поток_микрофона("подряд идут ошибки слуха")
                except Exception:
                    pass
            time.sleep(0.5)


if __name__ == "__main__":
    if not _single_instance():
        sys.exit(0)
    try:
        main()
    except SystemExit:
        raise
    except Exception as _exc:
        _path = _log_crash(_exc)
        try:
            import tkinter.messagebox as _mb
            import tkinter as _tk
            _root = _tk.Tk(); _root.withdraw()
            _mb.showerror("Арсенал - ошибка",
                          f"Программа не смогла запуститься.\n\n{_exc}\n\n"
                          f"Подробности: {_path or 'ошибка.log'}")
        except Exception:
            pass
        raise

